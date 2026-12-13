"""Robot Framework keywords. They only build a CampaignSpec and hand it to the
engine, which runs a RobotTestSuiteGenerator."""

from __future__ import annotations

import ast
import math
import re
from pathlib import Path

from robot.api import logger
from robot.api.deco import keyword, library
from robot.libraries.BuiltIn import BuiltIn

from . import __version__
from .spec import CampaignError, CampaignSpec, FeatureSpec, parse_durations


@library(scope="TEST", version=__version__, auto_keywords=False)
class STGEMLibrary:
    """Requirement falsification with [https://github.com/stgem2/stgem|stgem] from Robot Framework.

    A test sets a system under test (SUT), its input and output features and
    one STL requirement. `Run Test` then checks one hand-picked input, or,
    after a search strategy and a budget, `Run Test Search` searches for a
    violating input with a ``RobotTestSuiteGenerator``. Both fail the test
    when the requirement is violated.

    | Use Python SUT         | sut_functions.f1 |
    | Set Requirement        | result > 0 |
    | Set Search Strategy    | OGAN | exploration=0.2 |
    | Set Budget             | executions=300 |
    | Run Test Search        | seed=0 |

    `Run Test Search` clears the configuration after it runs, so a test can
    configure and run several searches one after the other.

    Library arguments:
    - ``output_dir``: where artifacts go; defaults to ``${OUTPUT DIR}/stgem``.
    - ``log_executions``: how many executions are logged at INFO level (default 20); the rest at DEBUG.
    - ``default_seed``: seed used when `Run Test Search` gets none.

    Environment variables ``STGEM_SEED`` and ``STGEM_MAX_EXECUTIONS`` override the seed and cap the
    number of executions without editing tests.
    """

    def __init__(self, output_dir: str | None = None, log_executions: int = 20,
                 default_seed: int | None = None):
        self.output_dir = output_dir
        self.log_executions = log_executions
        self.default_seed = default_seed
        self._spec: CampaignSpec | None = None
        self._python_sut = None
        self._searches = 0
        self.last_result = None

    # -- campaign and SUT ------------------------------------------------
    @keyword("Use Python SUT")
    def use_python_sut(self, target: str, **params):
        """Uses a stgem SUT given as ``module.attribute``.

        ``target`` may name a ``SystemUnderTest`` subclass (instantiated with
        ``params``), an instance, or a function whose arguments and return
        value are annotated with stgem features. Inputs and outputs come from
        the SUT, so no Define keywords are used.
        """

        from .engine import resolve_python_sut

        spec = self._campaign
        if spec.inputs or spec.outputs:
            raise CampaignError("Define keywords were used; a Python SUT defines its own features.")
        self._python_sut = resolve_python_sut(target, params)
        spec.sut_kind, spec.sut_target, spec.sut_params = "python", target, dict(params)

    @keyword("Use Keyword SUT")
    def use_keyword_sut(self, keyword_name: str, on_sut_error: str = "fail"):
        """Uses a Robot keyword as the SUT.

        The keyword gets one argument, ``${inputs}``, a dictionary keyed by
        input name, and must return a dictionary keyed by output name. Signal
        inputs arrive as ``{timestamps, values, control_points}``; signal
        outputs are returned as ``{timestamps, values}`` or a list of samples.

        ``on_sut_error`` is ``fail`` (stop and fail the test), ``skip`` (record
        the error and continue) or ``retry=N``.
        """

        from .generator import parse_error_policy

        parse_error_policy(on_sut_error)
        spec = self._campaign
        spec.sut_kind, spec.sut_target, spec.on_sut_error = "keyword", keyword_name, on_sut_error

    # -- features --------------------------------------------------------
    @keyword
    def define_real_input(self, name: str, min: float, max: float):
        """Adds a real-valued input (stgem ``Real``)."""
        self._campaign.add_feature(FeatureSpec(name, "real", min, max), output=False)

    @keyword
    def define_vector_input(self, name: str, dimension: int, min: float, max: float):
        """Adds a vector input (stgem ``RealVector``)."""
        self._campaign.add_feature(FeatureSpec(name, "vector", min, max, dimension=dimension), output=False)

    @keyword
    def define_signal_input(self, name: str, min: float, max: float, piece_durations=None,
                            pieces: int | None = None, horizon: float | None = None,
                            sampling_period: float = 1.0, shape: str = "constant"):
        """Adds a signal input defined by control points.

        Give ``piece_durations`` (e.g. ``5,5,5,5,5,5`` or a list), or
        ``pieces`` and ``horizon`` for equal pieces. The horizon is the sum of
        the durations. ``shape=constant`` gives a ``PiecewiseConstantSignal``
        (one control point per piece); ``shape=linear`` a
        ``PiecewiseLinearSignal`` (pieces + 1 control points).
        ``sampling_period`` is the time step of the synthesised signal.
        """

        shape = shape.lower()
        if shape not in ("constant", "linear"):
            raise CampaignError("shape must be 'constant' or 'linear'.")
        durations = parse_durations(piece_durations, pieces, horizon)
        self._campaign.add_feature(FeatureSpec(name, f"signal_{shape}", min, max, piece_durations=durations,
                                               sampling_period=sampling_period), output=False)

    @keyword
    def define_real_output(self, name: str, min: float, max: float):
        """Adds a real-valued output. Its range scales the robustness; values outside it are clipped."""
        self._campaign.add_feature(FeatureSpec(name, "real", min, max), output=True)

    @keyword
    def define_signal_output(self, name: str, min: float, max: float, sampling_period: float = 1.0):
        """Adds a signal output (stgem ``Signal``)."""
        self._campaign.add_feature(FeatureSpec(name, "signal", min, max, sampling_period=sampling_period),
                                   output=True)

    # -- requirement, search, budget -------------------------------------
    @keyword
    def set_requirement(self, stl: str, sampling_period: float | None = None,
                        strict_horizon_check: bool = True, scale: bool = True):
        """Sets the STL requirement. One formula per test: a second call fails.

        Example: ``always[0,30](SPEED < 120)``. With ``scale=True`` robustness
        is scaled to [0, 1] using the feature ranges.
        """

        spec = self._campaign
        spec.set_requirement(stl)
        spec.sampling_period, spec.strict_horizon_check, spec.scale = sampling_period, strict_horizon_check, scale

    @keyword
    def set_search_strategy(self, strategy: str = "OGAN", explore: str = "Uniform", exploration: float = 0.2):
        """Chooses how the test search generates inputs.

        ``strategy`` is either a random model, ``Uniform``, ``LHS`` or
        ``Halton``, for a pure random search, or a model-based generator,
        ``OGAN``, ``WOGAN``, ``Diffusion`` or a class path. A generator first
        explores with the random model ``explore`` (default ``Uniform``) for
        the share ``exploration`` of the budget, then generates the tests.

        | Set Search Strategy | Uniform |
        | Set Search Strategy | LHS |
        | Set Search Strategy | OGAN | exploration=0.2 |
        | Set Search Strategy | WOGAN | explore=LHS | exploration=0.3 |
        """

        spec = self._campaign
        name = str(strategy)
        if name.upper() in _RANDOM_MODELS:
            spec.exploit, spec.explore = None, name
        elif name.upper() in ("NONE", ""):
            spec.exploit, spec.explore = None, explore
        else:
            spec.exploit, spec.explore = name, explore
        spec.exploration = exploration

    @keyword
    def set_budget(self, executions: int | None = None, seconds: float | None = None):
        """Sets the budget: at most ``executions`` SUT runs and/or ``seconds`` of wall time."""

        if executions is None and seconds is None:
            raise CampaignError("Give executions and/or seconds.")
        spec = self._campaign
        spec.executions, spec.seconds = executions, seconds

    # -- running ---------------------------------------------------------
    @keyword
    def run_test_search(self, seed: int | None = None, stop_at_first: bool = True,
                        checkpoint: bool = False):
        """Searches for an input that violates the requirement and returns the result.

        ``seed`` makes the search repeatable; without it the library's
        ``default_seed`` is used, or a random one. ``STGEM_SEED`` overrides both.

        Fails the test when a test input falsifies the requirement or the SUT
        fails. To also require a margin, use `Robustness Should Be Above`.
        ``stop_at_first=False`` spends the whole budget to collect several
        counterexamples. ``checkpoint=True`` lets a rerun resume an
        interrupted search. The result is also stored as ``${STGEM_RESULT}``.

        Afterwards the configuration is cleared, so the next keywords set up a
        new search. A second search in the same test writes its artifacts to
        ``<test>-2``, a third to ``<test>-3``.
        """

        from .engine import run_campaign
        from .reporting import robustness_plot_html, summary_html

        spec = self._campaign
        try:
            sut = self._sut()
            spec.seed = seed if seed is not None else self.default_seed
            self._searches += 1
            suffix = f"-{self._searches}" if self._searches > 1 else ""
            spec.name += suffix
            strategy = f"explore={spec.explore} ({spec.exploration:.0%}), exploit={spec.exploit}"
            logger.info(f"Falsifying '{spec.requirement}' with {strategy}.")
            result = run_campaign(spec, sut, listener=self._log_step, stop_at_first=stop_at_first,
                                  artifact_dir=self._artifact_dir(spec.name) + suffix,
                                  checkpoint=checkpoint)
        finally:
            self._spec, self._python_sut = None, None
        self.last_result = result
        logger.info(summary_html(result, strategy), html=True)
        plot = robustness_plot_html(result)
        if plot:
            logger.info(plot, html=True)

        builtin = BuiltIn()
        builtin.set_test_variable("${STGEM_RESULT}", result)
        builtin.set_tags({"falsified": "falsified", "held": "held"}.get(result.outcome, "stgem-error"))
        builtin.set_test_message(result.message)
        if result.outcome in ("falsified", "sut-error", "interrupted"):
            details = ""
            if result.outcome == "falsified":
                details = "\nCounterexample: " + _format_row(result.row(result.summary.first_critical_index),
                                                            result.input_names)
            raise AssertionError(result.message + details)
        return result

    @keyword
    def run_test(self, **inputs) -> dict:
        """Runs the SUT once on hand-picked inputs and checks the requirement.

        Give one ``NAME=value`` argument per input: a number for a real input,
        the control points for a signal input, a list for a vector input, e.g.
        ``Run Test    THROTTLE=[20, 20, 40, 40]    ENGINE_SPEED=1000``.
        Needs a SUT and a requirement, but no search strategy or budget.

        Fails the test when the requirement is violated (robustness 0 or
        below). Returns a dictionary with ``robustness``, ``inputs`` and
        ``outputs``.
        """

        from .engine import _format_inputs, run_single_test

        spec = self._campaign
        values = {name: _literal(value) for name, value in inputs.items()}
        result = run_single_test(spec, self._sut(), values)
        robustness = result["robustness"]
        logger.info(f"Inputs: {_format_inputs(result['inputs'])}")
        logger.info(f"Robustness of '{spec.requirement}': {robustness:.4g}")
        builtin = BuiltIn()
        if robustness <= 0:
            builtin.set_tags("falsified")
            raise AssertionError(f"Requirement falsified (robustness {robustness:.4g}). "
                                 f"Inputs: {_format_inputs(result['inputs'])}")
        builtin.set_tags("held")
        builtin.set_test_message(f"Requirement held (robustness {robustness:.4g}).")
        return result

    @keyword
    def get_best_test(self, result=None) -> dict:
        """Returns the lowest-robustness test as a dictionary (index, robustness, inputs, outputs)."""
        return self._result(result).best()

    @keyword
    def replay_test(self, result=None, index: int | None = None) -> dict:
        """Re-executes one stored test input on the SUT and returns its outputs.

        Defaults to the lowest-robustness test.
        """

        from .engine import replay

        result = self._result(result)
        if index is None:
            index = int(result.best()["idx"])
        return replay(result, index)

    @keyword
    def robustness_should_be_above(self, result=None, threshold: float = 0.0):
        """Fails unless the minimum robustness of the campaign is above ``threshold``."""

        result = self._result(result)
        if not result.min_robustness > threshold:
            raise AssertionError(f"Minimum robustness {result.min_robustness:.4g} (test "
                                 f"{result.summary.best_index}) is not above {threshold}.")

    @keyword
    def falsify_requirement(self, sut: str, requirement: str, executions: int | None = 100,
                            seconds: float | None = None, strategy: str = "OGAN", explore: str = "Uniform",
                            exploration: float = 0.2, seed: int | None = None):
        """One-line test search for a Python SUT: configure and run."""

        self._spec = self._python_sut = None
        self.use_python_sut(sut)
        self.set_requirement(requirement)
        self.set_search_strategy(strategy, explore, exploration)
        self.set_budget(executions, seconds)
        return self.run_test_search(seed)

    @keyword
    def get_artifact_directory(self, test_name: str | None = None) -> str:
        """Returns the folder with ``campaign.json`` and ``tests.csv`` for a test
        in the current suite (default: the current test)."""

        return self._artifact_dir(test_name or "campaign", test_name)

    # -- internals -------------------------------------------------------
    @property
    def _campaign(self) -> CampaignSpec:
        if self._spec is None:
            name = BuiltIn().get_variable_value("${TEST NAME}", "search")
            self._spec = CampaignSpec(name=name, seed=self.default_seed)
        return self._spec

    def _sut(self):
        from .sut import RobotSUT

        spec = self._campaign
        if spec.sut_kind is None:
            raise CampaignError("No SUT. Use 'Use Python SUT' or 'Use Keyword SUT'.")
        if spec.sut_kind == "python":
            return self._python_sut
        return RobotSUT(spec.sut_target, spec.inputs, spec.outputs)

    def _result(self, result):
        result = result if result not in (None, "") else self.last_result
        if result is None:
            raise CampaignError("No test search result. Run 'Run Test Search' first.")
        return result

    def _artifact_dir(self, name: str, test: str | None = None) -> str:
        builtin = BuiltIn()
        base = self.output_dir or str(Path(builtin.get_variable_value("${OUTPUT DIR}", ".")) / "stgem")
        suite = builtin.get_variable_value("${SUITE NAME}", "suite")
        test = test or builtin.get_variable_value("${TEST NAME}", name)
        return str(Path(base) / _safe(suite) / _safe(test))

    def _log_step(self, index: int, row: dict, data) -> None:
        robustness = row.get("robustness")
        if robustness is None or (isinstance(robustness, float) and math.isnan(robustness)):
            text = f"Test {index} [{row.get('generator')}]: SUT error: {row.get('error')}"
        else:
            text = f"Test {index} [{row.get('generator')}]: robustness {robustness:.4g}"
        if index <= self.log_executions:
            logger.info(text)
        else:
            logger.debug(text)


_RANDOM_MODELS = ("UNIFORM", "LHS", "HALTON")


def _literal(value):
    """Robot passes ``[20, 20]`` or ``1000`` as strings: read them as Python literals."""

    if isinstance(value, str):
        try:
            return ast.literal_eval(value)
        except (ValueError, SyntaxError):
            return value
    return value


def _safe(name: str) -> str:
    return re.sub(r"[^\w.-]+", "_", str(name)).strip("_") or "x"


def _format_row(row: dict, names: list[str]) -> str:
    from .engine import _format_inputs
    return _format_inputs({n: row[n] for n in names if n in row})
