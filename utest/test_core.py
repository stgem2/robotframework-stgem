import math

import numpy as np
import pytest

from stgem.features import Real
from stgem.limit import CriticalTestCount, ExecutionCount
from stgem.monitor.stl import as_robustness_monitor
from stgem.sut import as_SystemUnderTest
from stgem.testgenerator.random import Random, Uniform
from stgem.testsuitegenerator import run

from STGEMLibrary.engine import CampaignResult, decide_outcome, run_campaign, write_tests_csv
from STGEMLibrary.generator import (CampaignSummary, RobotTestSuiteGenerator, SUTExecutionError,
                                    parse_error_policy)
from STGEMLibrary.spec import CampaignError, CampaignSpec, FeatureSpec, parse_durations, stl_identifiers
from STGEMLibrary.sut import RobotSUT, build_feature


def line(x: Real(min_value=0, max_value=1)) -> Real("y", min_value=-1, max_value=1):  # noqa: F821
    return 2 * x - 1


# -- spec -----------------------------------------------------------------
def test_parse_durations():
    assert parse_durations("5,5, 5") == [5.0, 5.0, 5.0]
    assert parse_durations(["2", 3]) == [2.0, 3.0]
    assert parse_durations(pieces=4, horizon=30) == [7.5] * 4
    with pytest.raises(CampaignError):
        parse_durations("5,5", pieces=2, horizon=10)
    with pytest.raises(CampaignError):
        parse_durations("5,0")
    with pytest.raises(CampaignError):
        parse_durations()


def test_stl_identifiers():
    assert stl_identifiers("always[0,30](SPEED < 120 and not RPM > 4e3)") == ["SPEED", "RPM"]
    assert stl_identifiers("G[0, 10] (x1 -> F[0,2] y)") == ["x1", "y"]


def test_spec_rules():
    spec = CampaignSpec("c")
    spec.add_feature(FeatureSpec("a", "real", 0, 1), output=False)
    with pytest.raises(CampaignError, match="already used"):
        spec.add_feature(FeatureSpec("a", "real", 0, 1), output=True)
    with pytest.raises(CampaignError, match="min"):
        spec.add_feature(FeatureSpec("b", "real", 1, 1), output=True)
    spec.set_requirement("a > 0")
    with pytest.raises(CampaignError, match="one STL formula per search"):
        spec.set_requirement("a > 1")
    spec.sut_kind = "keyword"
    spec.executions = 5
    with pytest.raises(CampaignError, match="Output"):
        spec.validate(["a"])
    spec.add_feature(FeatureSpec("b", "real", 0, 1), output=True)
    spec.requirement = "c > 0"
    with pytest.raises(CampaignError, match="unknown signal"):
        spec.validate(["a", "b"])


def test_feature_mapping():
    linear = FeatureSpec("s", "signal_linear", 0, 10, piece_durations=[1, 2], sampling_period=0.5)
    assert linear.control_points == 3 and linear.horizon == 3
    f = build_feature(linear)
    assert f.dimension == 3
    assert build_feature(FeatureSpec("v", "vector", 0, 1, dimension=4)).dimension == 4
    clipped = build_feature(FeatureSpec("r", "real", 0, 1), output=True)
    clipped.set(5)
    assert clipped.get() == 1


# -- outcome --------------------------------------------------------------
def test_decide_outcome():
    s = CampaignSummary(executions=10, min_robustness=0.0, critical=1, first_critical_index=4)
    assert decide_outcome(s)[0] == "falsified"
    # A narrow margin is still a plain pass.
    s = CampaignSummary(executions=10, min_robustness=0.005, best_index=3)
    assert decide_outcome(s) == ("held", "No violation in 10 executions; min robustness 0.005.")
    assert decide_outcome(CampaignSummary(errors=2))[0] == "sut-error"


def test_error_policy():
    assert parse_error_policy("fail") == ("fail", 0)
    assert parse_error_policy("Retry=3") == ("retry", 3)
    with pytest.raises(ValueError):
        parse_error_policy("ignore")


# -- RobotSUT ---------------------------------------------------------------
def _keyword_sut(runner):
    inputs = [FeatureSpec("u", "signal_constant", 0, 10, piece_durations=[5, 5], sampling_period=1),
              FeatureSpec("k", "real", -1, 1)]
    outputs = [FeatureSpec("y", "signal", 0, 100, sampling_period=1),
               FeatureSpec("z", "real", 0, 1)]
    return RobotSUT("Scenario", inputs, outputs, runner=runner, dict_factory=dict)


def test_robot_sut_conversion():
    seen = {}

    def runner(name, inputs):
        seen.update(name=name, inputs=inputs)
        u = inputs["u"]
        return {"y": {"timestamps": u["timestamps"], "values": [v * 2 for v in u["values"]]}, "z": 3}

    sut = _keyword_sut(runner)
    ifv = sut.new_ifv().set([[2, 4], 0.5])
    ofv, perf = sut.execute_test_fv(ifv)
    assert seen["name"] == "Scenario"
    assert seen["inputs"]["k"] == 0.5
    assert seen["inputs"]["u"]["timestamps"][-1] == 10
    assert seen["inputs"]["u"]["control_points"] == [2, 4]
    assert ofv.z == 1  # clipped to the output range
    assert ofv.y[1, 0] == 4 and "execution_time" in perf


def test_robot_sut_missing_output():
    sut = _keyword_sut(lambda name, inputs: {"y": [1, 2, 3]})
    with pytest.raises(KeyError, match="z"):
        sut.execute_test_fv(sut.new_ifv().set([[1, 1], 0]))


# -- RobotTestSuiteGenerator ---------------------------------------------------
def _tsg(sut, formula, n, **kwargs):
    tsg = RobotTestSuiteGenerator(Random(models=Uniform()), None, **kwargs)
    goal = as_robustness_monitor(formula, input_fv=sut.new_ifv())
    tsg.setup(sut=sut, goal=goal, limit=ExecutionCount(n) & CriticalTestCount(1))
    return tsg


def _silent_run(tsg, seed):
    import STGEMLibrary.engine as engine
    import stgem.logging as stgem_logging
    original = stgem_logging.info_bar
    stgem_logging.info_bar = lambda *a, **k: engine._SilentBar()
    try:
        return run(tsg, seed=seed)
    finally:
        stgem_logging.info_bar = original


def test_generator_finds_violation_and_calls_listener():
    calls = []
    tsg = _tsg(as_SystemUnderTest(line), "y > 0.5", 50, listener=lambda i, row, data: calls.append(i))
    data = _silent_run(tsg, seed=1)
    assert tsg.summary.critical == 1
    assert len(calls) == len(data) == tsg.summary.executions
    assert data["robustness"].min() <= 0


def test_generator_skip_and_fail_policies():
    def flaky(x: Real(min_value=0, max_value=1)) -> Real("y", min_value=-1, max_value=1):  # noqa: F821
        if x < 0.5:
            raise RuntimeError("rig offline")
        return x

    tsg = _tsg(as_SystemUnderTest(flaky), "y > -2", 20, on_sut_error="skip")
    data = _silent_run(tsg, seed=2)
    assert tsg.summary.errors > 0 and tsg.summary.executions > 0
    assert data["robustness"].astype(float).isna().sum() == tsg.summary.errors

    tsg = _tsg(as_SystemUnderTest(flaky), "y > -2", 20, on_sut_error="fail")
    with pytest.raises(SUTExecutionError, match="rig offline"):
        _silent_run(tsg, seed=2)


def test_run_campaign_is_deterministic(tmp_path):
    def campaign():
        spec = CampaignSpec("det", seed=7, sut_kind="python", requirement="y > 0.9", exploit=None,
                            executions=15)
        return run_campaign(spec, as_SystemUnderTest(line), artifact_dir=str(tmp_path))

    a, b = campaign(), campaign()
    assert a.outcome == b.outcome
    assert list(a.data["x"]) == list(b.data["x"])
    assert (tmp_path / "campaign.json").exists() and (tmp_path / "tests.csv").exists()
    best = a.best()
    assert best["robustness"] == min(a.data["robustness"])


def test_tests_csv_keeps_full_arrays(tmp_path):
    import pandas as pd
    data = pd.DataFrame({"idx": [1], "s": [[np.arange(2000.0)]]})
    write_tests_csv(tmp_path / "t.csv", data)
    text = (tmp_path / "t.csv").read_text()
    assert "1999.0" in text and "..." not in text
