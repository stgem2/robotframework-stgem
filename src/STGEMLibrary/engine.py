"""All calls into stgem live here, so an stgem upgrade touches one module."""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import math
import os
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

import stgem.logging as stgem_logging
from stgem.limit import CriticalTestCount, ExecutionCount, WallTime
from stgem.monitor.stl import as_robustness_monitor
from stgem.sut import SystemUnderTest, as_SystemUnderTest
from stgem.testgenerator.random import LHS, Halton, Random, Uniform
from stgem.testsuitegenerator import run

from .generator import CampaignInterrupted, CampaignSummary, RobotTestSuiteGenerator, SUTExecutionError
from .spec import CampaignError, CampaignSpec

try:
    STGEM_VERSION = importlib.metadata.version("stgem")
except importlib.metadata.PackageNotFoundError:  # stgem imported from a source tree
    STGEM_VERSION = "unknown"


@dataclass
class CampaignResult:
    """What 'Run Test Search' returns. Available in Robot as ${result}."""

    name: str
    outcome: str  # falsified | held | sut-error | interrupted
    message: str
    seed: int
    requirement: str
    summary: CampaignSummary
    data: pd.DataFrame
    input_names: list[str]
    output_names: list[str]
    artifact_dir: str | None = None
    sut: Any = field(default=None, repr=False)

    @property
    def executions(self) -> int:
        return self.summary.executions

    @property
    def min_robustness(self) -> float:
        return self.summary.min_robustness

    @property
    def falsified(self) -> bool:
        return self.outcome == "falsified"

    def row(self, index: int) -> dict:
        """Row by 1-based execution index, as plain Python values."""

        rows = self.data[self.data["idx"] == index]
        if rows.empty:
            raise IndexError(f"No test with index {index}; the campaign ran {len(self.data)} tests.")
        return {k: _plain(_cell(v)) for k, v in rows.iloc[0].to_dict().items()}

    def best(self) -> dict:
        if self.data.empty or "robustness" not in self.data:
            raise ValueError("No test executed successfully.")
        valid = self.data["robustness"].astype(float)
        if valid.isna().all():
            raise ValueError("No test executed successfully.")
        return self.row(int(self.data.loc[valid.idxmin(), "idx"]))

    def __str__(self):
        return f"<CampaignResult {self.name}: {self.outcome}, {self.message}>"


class _SilentBar:
    """Stands in for stgem's alive_progress bar on stgem 2.1.0 (cd43ff7)."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __call__(self, *args, **kwargs):
        pass

    def text(self, *args, **kwargs):
        pass


def _cell(value):
    """stgem's results DataFrame stores an array value as [array]; unwrap it."""

    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], np.ndarray):
        return value[0]
    return value


def _plain(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    return value


# -- SUT ---------------------------------------------------------------------
def resolve_python_sut(target: str | Any, params: dict) -> SystemUnderTest:
    """'module.attribute' of a SystemUnderTest class, instance, factory or
    annotated function, or such an object directly."""

    obj = target
    if isinstance(target, str):
        module_name, _, attr = target.rpartition(".")
        if not module_name:
            raise CampaignError(f"Python SUT '{target}' must be given as 'module.attribute'.")
        try:
            module = importlib.import_module(module_name)
            obj = getattr(module, attr)
        except (ImportError, AttributeError) as exc:
            raise CampaignError(f"Cannot import Python SUT '{target}': {exc}") from exc
    if isinstance(obj, type) and issubclass(obj, SystemUnderTest):
        obj = obj(**params)
    elif params:
        raise CampaignError("Parameters can only be given to a SystemUnderTest class.")
    try:
        return as_SystemUnderTest(obj)
    except (ValueError, AssertionError) as exc:
        raise CampaignError(f"'{target}' is not a SystemUnderTest or annotated function: {exc}") from exc


def feature_names(sut: SystemUnderTest) -> tuple[list[str], list[str]]:
    return ([f.name for f in sut.new_ifv().features], [f.name for f in sut.new_ofv().features])


# -- search strategy ---------------------------------------------------------
def build_explore_generator(name: str, executions: int | None, exploration: float):
    """Random generator with the named model. LHS draws a fixed design up
    front, so it is sized to the exploration budget (all of it with no exploit
    generator); with a time-only budget it gets 1000 samples."""

    match (name or "Uniform").upper():
        case "UNIFORM":
            model = Uniform()
        case "HALTON":
            model = Halton()
        case "LHS":
            samples = math.ceil(executions * exploration) + 1 if executions else 1000
            samples = max(2, samples)
            model = LHS(parameters={"samples": samples})
        case _:
            raise CampaignError(f"Unknown explore model '{name}'; use Uniform, LHS or Halton.")
    return Random(models=model)


def build_exploit_generator(name: str | None, sut: SystemUnderTest):
    if name is None or str(name).upper() in ("", "NONE"):
        return None
    if str(name).upper() in ("OGAN", "WOGAN", "DIFFUSION"):
        # Imported lazily: these pull in the neural network back ends.
        from stgem.task import as_Generator
        return as_Generator(str(name), sut)
    module_name, _, attr = str(name).rpartition(".")
    if not module_name:
        raise CampaignError(f"Unknown search strategy '{name}'; use Uniform, LHS, Halton, OGAN, WOGAN, "
                            f"Diffusion or a class path.")
    return getattr(importlib.import_module(module_name), attr)()


def build_limit(spec: CampaignSpec, stop_at_first: bool):
    executions = spec.executions
    override = os.environ.get("STGEM_MAX_EXECUTIONS")
    if override:
        executions = min(int(override), executions) if executions else int(override)
    parts = []
    if executions:
        parts.append(ExecutionCount(int(executions)))
    if spec.seconds:
        parts.append(WallTime(float(spec.seconds)))
    if not parts:
        raise CampaignError("No budget. Use 'Set Budget' with executions and/or seconds.")
    if stop_at_first:
        parts.append(CriticalTestCount(1))
    limit = parts[0]
    for part in parts[1:]:
        limit = limit & part
    return limit, executions


def resolve_seed(seed) -> int:
    if os.environ.get("STGEM_SEED"):
        return int(os.environ["STGEM_SEED"])
    if seed in (None, ""):
        return random.randint(0, 2**31 - 1)
    return int(seed)


# -- running -----------------------------------------------------------------
def build_goal(spec: CampaignSpec, sut: SystemUnderTest):
    """The STL robustness monitor of the requirement."""

    return as_robustness_monitor(spec.requirement, input_fv=sut.new_ifv(),
                                 sampling_period=spec.sampling_period, scale=spec.scale,
                                 strict_horizon_check=spec.strict_horizon_check)


def run_single_test(spec: CampaignSpec, sut: SystemUnderTest, inputs: dict) -> dict:
    """Execute the SUT once on the given input values and evaluate the requirement.

    ``inputs`` maps every input name to its value: a number for a real input,
    the control points for a signal input, a list for a vector input. Returns
    the robustness, the inputs and the outputs.
    """

    names, outputs = feature_names(sut)
    spec.validate(available_names=names + outputs, need_budget=False)
    missing = [n for n in names if n not in inputs]
    unknown = [n for n in inputs if n not in names]
    if missing or unknown:
        problems = ([f"missing {', '.join(missing)}"] if missing else []) + \
                   ([f"unknown {', '.join(unknown)}"] if unknown else [])
        raise CampaignError(f"Run Test needs a value for each input ({', '.join(names)}): {'; '.join(problems)}.")
    ifv = sut.new_ifv()
    try:
        ifv.set([inputs[n] for n in names])
    except ValueError as exc:
        raise CampaignError(f"Invalid input value: {exc}") from exc
    ofv, _ = sut.execute_test_fv(ifv)
    robustness = float(build_goal(spec, sut)(ifv | ofv))
    return {"robustness": robustness,
            "inputs": {k: _plain(v) for k, v in ifv.to_dict().items()},
            "outputs": {k: _plain(v) for k, v in ofv.to_dict().items()}}


def run_campaign(spec: CampaignSpec, sut: SystemUnderTest, listener=None, stop_at_first: bool = True,
                 artifact_dir: str | None = None,
                 checkpoint: bool = False) -> CampaignResult:
    inputs, outputs = feature_names(sut)
    spec.validate(available_names=inputs + outputs)

    seed = resolve_seed(spec.seed)
    limit, executions = build_limit(spec, stop_at_first)
    goal = build_goal(spec, sut)
    exploit = build_exploit_generator(spec.exploit, sut)
    tsg = RobotTestSuiteGenerator(
        explore_generator=build_explore_generator(spec.explore, executions,
                                                  spec.exploration if exploit else 1.0),
        exploit_generator=exploit,
        resources_for_exploration=spec.exploration,
        listener=listener,
        on_sut_error=spec.on_sut_error)
    tsg.setup(sut=sut, goal=goal, limit=limit)

    checkpoint_name = None
    if checkpoint and artifact_dir:
        Path(artifact_dir).mkdir(parents=True, exist_ok=True)
        checkpoint_name = str(Path(artifact_dir) / "checkpoint.pkl")

    outcome = message = None
    # A console progress bar would garble Robot's console output, so stgem
    # must run quietly. stgem versions with logging.NullBar support
    # run(quiet=True). In stgem 2.1.0 (cd43ff7) quiet=True crashes and the
    # dummy bar has no text() method, so there we swap in a silent bar.
    native_quiet = hasattr(stgem_logging, "NullBar")
    original_bar = stgem_logging.info_bar
    if not native_quiet:
        stgem_logging.info_bar = lambda *args, **kwargs: _SilentBar()
    try:
        data = run(tsg, seed=seed, quiet=native_quiet, checkpoint_name=checkpoint_name)
    except SUTExecutionError as exc:
        data = tsg.last_data
        outcome = "sut-error"
        message = f"SUT failed on test {exc.index}: {exc}. Inputs: {_format_inputs(exc.inputs)}"
    except CampaignInterrupted as exc:
        data = tsg.last_data
        outcome = "interrupted"
        message = f"Campaign interrupted after {tsg.summary.executions} executions: {exc}"
    except BaseException:
        # Robot timeout or Ctrl+C: keep what was collected, then let it propagate.
        _save_partial(spec, tsg, seed, artifact_dir)
        raise
    finally:
        stgem_logging.info_bar = original_bar

    summary = tsg.summary
    if outcome is None:
        outcome, message = decide_outcome(summary)

    result = CampaignResult(name=spec.name, outcome=outcome, message=message, seed=seed,
                            requirement=spec.requirement, summary=summary, data=data,
                            input_names=inputs, output_names=outputs, artifact_dir=artifact_dir, sut=sut)
    if artifact_dir:
        save_artifacts(result, spec)
    return result


def decide_outcome(summary: CampaignSummary) -> tuple[str, str]:
    n = summary.executions
    if summary.critical > 0:
        return ("falsified",
                f"Requirement falsified by test {summary.first_critical_index} after {n} executions "
                f"(robustness {summary.min_robustness:.4g}).")
    if n == 0:
        return "sut-error", f"No test executed successfully. Errors: {'; '.join(summary.error_messages[:3])}"
    errors = f" {summary.errors} executions errored and were skipped." if summary.errors else ""
    return "held", f"No violation in {n} executions; min robustness {summary.min_robustness:.4g}.{errors}"


def replay(result: CampaignResult, index: int) -> dict:
    """Re-execute one stored test input on the SUT and return its outputs."""

    row = result.row(index)
    ifv = result.sut.new_ifv()
    ifv.set([row[name] for name in result.input_names])
    ofv, _ = result.sut.execute_test_fv(ifv)
    return {k: _plain(v) for k, v in ofv.to_dict().items()}


# -- artifacts ---------------------------------------------------------------
def _format_inputs(inputs: dict) -> str:
    parts = []
    for k, v in inputs.items():
        v = _plain(_cell(v))
        if isinstance(v, list):
            v = "[" + ", ".join(f"{x:.4g}" if isinstance(x, float) else str(x) for x in v) + "]"
        elif isinstance(v, float):
            v = f"{v:.4g}"
        parts.append(f"{k}={v}")
    return ", ".join(parts)


def write_tests_csv(path: Path, data: pd.DataFrame) -> None:
    """One row per executed test; arrays and signals as JSON lists.

    stgem's own save_to_file is not used: in 2.1.0 (cd43ff7) it writes the
    [array] cells of its results DataFrame with numpy's truncated repr. JSON
    lists are also easier to read back than Python list literals.
    """

    def encode(value):
        value = _plain(_cell(value))
        return json.dumps(value) if isinstance(value, (list, dict)) else value

    data.map(encode).to_csv(path, index=False)


def campaign_metadata(spec: CampaignSpec, seed: int) -> dict:
    from . import __version__
    return {"spec": spec.to_dict(), "seed": seed, "stgem_version": STGEM_VERSION,
            "robotframework_stgem_version": __version__}


def save_artifacts(result: CampaignResult, spec: CampaignSpec) -> None:
    out = Path(result.artifact_dir)
    out.mkdir(parents=True, exist_ok=True)
    if not result.data.empty:
        write_tests_csv(out / "tests.csv", result.data)
    meta = campaign_metadata(spec, result.seed) | {
        "outcome": result.outcome, "message": result.message,
        "executions": result.executions, "errors": result.summary.errors,
        "min_robustness": None if math.isinf(result.min_robustness) else result.min_robustness,
        "best_index": result.summary.best_index,
        "first_critical_index": result.summary.first_critical_index,
        "elapsed_seconds": result.summary.elapsed,
    }
    (out / "campaign.json").write_text(json.dumps(meta, indent=2, default=str))


def _save_partial(spec, tsg, seed, artifact_dir):
    if not artifact_dir:
        return
    try:
        out = Path(artifact_dir)
        out.mkdir(parents=True, exist_ok=True)
        if not tsg.last_data.empty:
            write_tests_csv(out / "tests.csv", tsg.last_data)
        meta = campaign_metadata(spec, seed) | {"outcome": "interrupted",
                                               "executions": tsg.summary.executions}
        (out / "campaign.json").write_text(json.dumps(meta, indent=2, default=str))
    except Exception:
        pass
