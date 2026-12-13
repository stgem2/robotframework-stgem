"""RobotTestSuiteGenerator: the stgem test suite generator behind the library.

It follows the explore-then-exploit model of stgem's ExploreExploitOneGoal and
adds what a Robot test needs: a listener called after every executed test, SUT
error policies, and a summary used to decide the Robot outcome.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

import pandas as pd

from stgem.limit import Limit
from stgem.monitor import Monitor
from stgem.sut import SystemUnderTest
from stgem.testgenerator import TestGenerator
from stgem.testsuitegenerator import TestSuiteGenerator


class CampaignInterrupted(Exception):
    """Raised by a listener to stop the search between executions."""


class SUTExecutionError(Exception):
    """The SUT failed to execute a test (not a falsification)."""

    def __init__(self, message: str, inputs: dict, index: int):
        super().__init__(message)
        self.inputs = inputs
        self.index = index


class StepListener(Protocol):
    def __call__(self, index: int, row: dict, data: pd.DataFrame) -> None: ...


@dataclass
class CampaignSummary:
    executions: int = 0
    errors: int = 0
    min_robustness: float = math.inf
    best_index: int | None = None
    critical: int = 0
    first_critical_index: int | None = None
    elapsed: float = 0.0
    error_messages: list[str] = field(default_factory=list)


def _stops_execution(exc: Exception) -> bool:
    """True for Robot control-flow failures that must never be retried or
    skipped: a test timeout, a syntax error, or a fatal error / exit."""

    return bool(getattr(exc, "test_timeout", False) or getattr(exc, "syntax", False)
                or getattr(exc, "exit", False))


def parse_error_policy(policy: str) -> tuple[str, int]:
    policy = (policy or "fail").strip().lower()
    if policy in ("fail", "skip"):
        return policy, 0
    if policy.startswith("retry"):
        _, _, n = policy.partition("=")
        try:
            retries = int(n)
        except ValueError as exc:
            raise ValueError(f"Invalid on_sut_error '{policy}'; use fail, skip or retry=N.") from exc
        return "retry", retries
    raise ValueError(f"Invalid on_sut_error '{policy}'; use fail, skip or retry=N.")


class RobotTestSuiteGenerator(TestSuiteGenerator):
    """Explore-then-exploit falsification of one requirement, observable from Robot.

    Args:
        explore_generator: Generator for the exploration phase (random sampling).
        exploit_generator: Generator for the exploitation phase, or None for
            pure exploration.
        resources_for_exploration: Share of the budget spent exploring.
        resources_for_training: Share of the budget during which the exploit
            generator is trained (as in ExploreExploitOneGoal).
        robustness_threshold: A test with robustness at or below this value
            is critical, i.e. falsifies the requirement.
        listener: Called after every executed test with (index, row, data).
        on_sut_error: "fail", "skip" or "retry=N".
    """

    __test__ = False

    def __init__(self,
                 explore_generator: TestGenerator,
                 exploit_generator: TestGenerator | None = None,
                 resources_for_exploration: float = 0.2,
                 resources_for_training: float = 1.0,
                 robustness_threshold: float = 0.0,
                 listener: StepListener | None = None,
                 on_sut_error: str = "fail",
                 sut: SystemUnderTest | None = None,
                 goal: Monitor | None = None,
                 limit: Limit | None = None):
        super().__init__(sut=sut, goal=goal, limit=limit)
        self.explore_generator = explore_generator
        self.exploit_generator = exploit_generator
        self.resources_for_exploration = resources_for_exploration if exploit_generator else 1.0
        self.resources_for_training = resources_for_training
        self.robustness_threshold = robustness_threshold
        self.listener = listener
        self.error_policy, self.retries = parse_error_policy(on_sut_error)
        self.summary = CampaignSummary()
        self.last_data: pd.DataFrame = pd.DataFrame()
        self._start = None

    def __str__(self):
        return f"RobotTestSuiteGenerator({self.explore_generator}, {self.exploit_generator})"

    # -- stgem TestSuiteGenerator interface ------------------------------
    def initialize(self):
        if self.has_been_initialized:
            return
        super().initialize()
        if self.search_space is None:
            raise RuntimeError("Search space not set up: call setup(sut=...) first.")
        self.explore_generator.setup(search_space=self.search_space)
        if self.exploit_generator is not None:
            self.exploit_generator.setup(search_space=self.search_space)
        self._start = time.perf_counter()

    def select_generator(self) -> TestGenerator:
        remaining = self.limit.resources_remaining()
        if self.exploit_generator is None or remaining > 1 - self.resources_for_exploration:
            return self.explore_generator
        return self.exploit_generator

    def train_generator(self, generator: TestGenerator) -> dict:
        remaining = self.limit.resources_remaining()
        if generator is self.exploit_generator and remaining > 1 - self.resources_for_training:
            return generator.train_on_search_space(remaining=remaining)
        return {}

    def step(self) -> dict:
        index = self.summary.executions + self.summary.errors + 1
        generator = self.select_generator()

        performance = self.train_generator(generator)
        if "training_time" in performance:
            self.limit.add("training_time", performance["training_time"])

        input_fv, estimate, performance = generator.generate_next(remaining=self.limit.remaining())
        if "generation_time" in performance:
            self.limit.add("generation_time", performance["generation_time"])

        output_fv, features, error = self._execute(input_fv, index)
        self.limit.add("executed_tests")

        row = {"generator": generator.__class__.__name__ if generator is self.exploit_generator
               else f"{generator.__class__.__name__}:explore"}
        if error is not None:
            # Errored test (policy skip): recorded, but not given to the search.
            self.summary.errors += 1
            self.summary.error_messages.append(error)
            row |= {"robustness": math.nan, "estimated_robustness": estimate, "error": error}
            return row | input_fv.to_dict()

        if "execution_time" in features:
            self.limit.add("execution_time", features["execution_time"])

        robustness = float(self.goal(input_fv | output_fv))
        self.search_space.record(input_fv, robustness)

        self.summary.executions += 1
        if robustness < self.summary.min_robustness:
            self.summary.min_robustness = robustness
            self.summary.best_index = index
        if robustness <= self.robustness_threshold:
            self.limit.add("critical_test_count")
            self.summary.critical += 1
            if self.summary.first_critical_index is None:
                self.summary.first_critical_index = index

        row |= {"robustness": robustness, "estimated_robustness": estimate, "error": ""}
        return row | input_fv.to_dict() | output_fv.to_dict()

    def finalize_step(self, data: pd.DataFrame, step_result: dict):
        self.last_data = data
        if self.listener is not None:
            index = int(data.shape[0])
            self.listener(index, step_result, data)

    def finalize_run(self, data: pd.DataFrame):
        self.last_data = data
        if self._start is not None:
            self.summary.elapsed = time.perf_counter() - self._start

    # -- helpers -----------------------------------------------------------
    def _execute(self, input_fv, index):
        attempts = 1 + (self.retries if self.error_policy == "retry" else 0)
        message = ""
        for _ in range(attempts):
            try:
                output_fv, features = self.sut.execute_test_fv(input_fv)
                return output_fv, features, None
            except (CampaignInterrupted, KeyboardInterrupt):
                raise
            except Exception as exc:  # the SUT failed, not the requirement
                if _stops_execution(exc):
                    raise
                message = f"{type(exc).__name__}: {exc}"
        if self.error_policy == "skip":
            return None, {}, message
        raise SUTExecutionError(message, input_fv.to_dict(), index)
