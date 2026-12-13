"""SUT side: stgem features from FeatureSpecs, and the Keyword SUT adapter."""

from __future__ import annotations

import copy
import time
from typing import Any, Callable, Mapping

import numpy as np

from stgem.features import (FeatureVector, PiecewiseConstantSignal, PiecewiseLinearSignal, Real,
                            RealVector, Signal, SignalRepresentation)
from stgem.sut import SystemUnderTest

from .spec import FeatureSpec


def build_feature(spec: FeatureSpec, output: bool = False):
    """Map one FeatureSpec to the stgem feature class it names.

    Output reals are clipped to their range: the range is used for robustness
    scaling, and an out-of-range observation must not be treated as an error.
    """

    if spec.kind == "real":
        return Real(spec.name, spec.min, spec.max, clip=output)
    if spec.kind == "vector":
        return RealVector(spec.dimension, min_value=spec.min, max_value=spec.max, name=spec.name)
    if spec.kind == "signal_constant":
        return PiecewiseConstantSignal(spec.piece_durations, sampling_period=spec.sampling_period,
                                       min_value=spec.min, max_value=spec.max, name=spec.name)
    if spec.kind == "signal_linear":
        return PiecewiseLinearSignal(spec.piece_durations, sampling_period=spec.sampling_period,
                                     min_value=spec.min, max_value=spec.max, name=spec.name)
    if spec.kind == "signal":
        return Signal(spec.name, spec.min, spec.max, sampling_period=spec.sampling_period)
    raise ValueError(f"Unknown feature kind '{spec.kind}'.")


def _to_plain(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    return value


class RobotSUT(SystemUnderTest):
    """A stgem SystemUnderTest that runs one Robot keyword per test.

    The keyword gets one argument, a dictionary keyed by input name, and must
    return a dictionary keyed by output name.

    Args:
        keyword: Name of the Robot keyword to run.
        inputs, outputs: Feature specs from the Define keywords.
        runner: Callable ``runner(keyword, inputs_dict) -> outputs``. Defaults
            to ``BuiltIn().run_keyword``; injectable for unit tests.
        dict_factory: Builds the dictionaries given to the keyword. Defaults to
            Robot's DotDict so ``${inputs.slope}`` works.
    """

    def __init__(self, keyword: str, inputs: list[FeatureSpec], outputs: list[FeatureSpec],
                 runner: Callable[[str, Any], Any] | None = None,
                 dict_factory: Callable[..., Mapping] | None = None):
        super().__init__()
        self.keyword = keyword
        self.input_specs = inputs
        self.output_specs = outputs
        self._input_template = FeatureVector(name="inputs", features=[build_feature(s) for s in inputs])
        self._output_template = FeatureVector(name="outputs", features=[build_feature(s, output=True) for s in outputs])
        if runner is None:
            from robot.libraries.BuiltIn import BuiltIn

            def runner(name, arg):
                return BuiltIn().run_keyword(name, arg)
        if dict_factory is None:
            from robot.utils import DotDict
            dict_factory = DotDict
        self._runner = runner
        self._dict = dict_factory

    def new_ifv(self) -> FeatureVector:
        return FeatureVector(name="inputs", features=copy.deepcopy(self._input_template.features))

    def new_ofv(self) -> FeatureVector:
        return FeatureVector(name="outputs", features=copy.deepcopy(self._output_template.features))

    def from_ifv_to_testinput(self, input_fv: FeatureVector):
        values = {}
        for feature in input_fv.features:
            if isinstance(feature, SignalRepresentation):
                t, v = feature.synthesize_signal()
                values[feature.name] = self._dict(timestamps=_to_plain(t), values=_to_plain(v),
                                                  control_points=_to_plain(feature.get()))
            else:
                values[feature.name] = _to_plain(feature.get())
        return self._dict(values)

    def execute_test(self, test_input):
        start = time.perf_counter()
        output = self._runner(self.keyword, test_input)
        return output, {"execution_time": time.perf_counter() - start}

    def from_testouput_to_ofv(self, output) -> FeatureVector:
        if not isinstance(output, Mapping):
            raise TypeError(f"Keyword '{self.keyword}' must return a dictionary of outputs, "
                            f"got {type(output).__name__}.")
        missing = [s.name for s in self.output_specs if s.name not in output]
        if missing:
            raise KeyError(f"Keyword '{self.keyword}' did not return output(s): {', '.join(missing)}.")
        ofv = self.new_ofv()
        values = []
        for spec in self.output_specs:
            value = output[spec.name]
            if spec.kind == "signal":
                if isinstance(value, Mapping):
                    value = [list(value["timestamps"]), list(value["values"])]
            elif spec.kind == "real":
                value = float(value)
            values.append(value)
        return ofv.set(values)
