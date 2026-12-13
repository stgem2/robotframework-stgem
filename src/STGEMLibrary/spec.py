"""Campaign specification: plain data built by the setup keywords.

No stgem objects are created here, so a spec can be validated and serialised
before anything heavy is imported.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Any


class CampaignError(Exception):
    """Invalid campaign configuration."""

    ROBOT_SUPPRESS_NAME = True


@dataclass
class FeatureSpec:
    """One input or output feature, mapped 1:1 to a stgem feature class."""

    name: str
    kind: str  # real | vector | signal_constant | signal_linear | signal
    min: float
    max: float
    dimension: int | None = None
    piece_durations: list[float] | None = None
    sampling_period: float = 1.0

    @property
    def is_signal(self) -> bool:
        return self.kind.startswith("signal")

    @property
    def horizon(self) -> float | None:
        return sum(self.piece_durations) if self.piece_durations else None

    @property
    def control_points(self) -> int | None:
        if self.kind == "signal_constant":
            return len(self.piece_durations)
        if self.kind == "signal_linear":
            return len(self.piece_durations) + 1
        return None


@dataclass
class CampaignSpec:
    name: str
    seed: int | None = None
    sut_kind: str | None = None  # python | keyword
    sut_target: str | None = None
    sut_params: dict[str, Any] = field(default_factory=dict)
    on_sut_error: str = "fail"
    inputs: list[FeatureSpec] = field(default_factory=list)
    outputs: list[FeatureSpec] = field(default_factory=list)
    requirement: str | None = None
    sampling_period: float | None = None
    strict_horizon_check: bool = True
    scale: bool = True
    exploit: str | None = "OGAN"
    explore: str = "Uniform"
    exploration: float = 0.2
    executions: int | None = None
    seconds: float | None = None

    # -- mutation helpers used by the keywords ---------------------------
    def add_feature(self, feature: FeatureSpec, output: bool) -> None:
        if self.sut_kind == "python":
            raise CampaignError(
                "A Python SUT defines its own features; Define keywords are only for a Keyword SUT.")
        if feature.min >= feature.max:
            raise CampaignError(
                f"Feature '{feature.name}': min ({feature.min}) must be below max ({feature.max}).")
        names = {f.name for f in self.inputs + self.outputs}
        if feature.name in names:
            raise CampaignError(
                f"Feature name '{feature.name}' is already used. Input and output names must be unique.")
        (self.outputs if output else self.inputs).append(feature)

    def set_requirement(self, stl: str) -> None:
        if self.requirement is not None:
            raise CampaignError(
                "This campaign already has a requirement. One STL formula per test is supported.")
        if not stl.strip():
            raise CampaignError("The STL requirement is empty.")
        self.requirement = stl

    # -- validation before running ---------------------------------------
    def validate(self, available_names: list[str] | None = None, need_budget: bool = True) -> None:
        if self.sut_kind is None:
            raise CampaignError("No SUT. Use 'Use Python SUT' or 'Use Keyword SUT'.")
        if self.requirement is None:
            raise CampaignError("No requirement. Use 'Set Requirement'.")
        if need_budget and self.executions is None and self.seconds is None:
            raise CampaignError("No budget. Use 'Set Budget' with executions and/or seconds.")
        if not 0 <= self.exploration <= 1:
            raise CampaignError("exploration must be between 0 and 1.")
        if self.sut_kind == "keyword":
            if not self.inputs:
                raise CampaignError("A Keyword SUT needs at least one Define ... Input keyword.")
            if not self.outputs:
                raise CampaignError("A Keyword SUT needs at least one Define ... Output keyword.")
        if available_names is not None:
            unknown = [n for n in stl_identifiers(self.requirement) if n not in available_names]
            if unknown:
                raise CampaignError(
                    f"Requirement uses unknown signal(s) {', '.join(unknown)}. "
                    f"Known inputs and outputs: {', '.join(available_names)}.")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_STL_KEYWORDS = {
    "always", "eventually", "globally", "finally", "until", "since", "next", "not",
    "and", "or", "implies", "true", "false", "inf", "abs", "G", "F", "U", "X",
}


def stl_identifiers(formula: str) -> list[str]:
    """Best-effort list of variable names used in an STL formula."""

    names = []
    # The look-behind skips exponents such as the "e3" in "1e3".
    for token in re.findall(r"(?<![\w.])[A-Za-z_][A-Za-z0-9_]*", formula):
        if token in _STL_KEYWORDS:
            continue
        if token not in names:
            names.append(token)
    return names


def parse_durations(piece_durations=None, pieces=None, horizon=None) -> list[float]:
    """Resolve the signal duration arguments of 'Define Signal Input'."""

    if piece_durations not in (None, ""):
        if pieces not in (None, "") or horizon not in (None, ""):
            raise CampaignError("Give either piece_durations or pieces + horizon, not both.")
        if isinstance(piece_durations, str):
            items = [p for p in re.split(r"[,\s]+", piece_durations.strip()) if p]
        else:
            items = list(piece_durations)
        durations = [float(p) for p in items]
    elif pieces not in (None, "") and horizon not in (None, ""):
        n = int(pieces)
        if n < 1:
            raise CampaignError("pieces must be at least 1.")
        durations = [float(horizon) / n] * n
    else:
        raise CampaignError("A signal input needs piece_durations, or pieces and horizon.")
    if any(d <= 0 for d in durations):
        raise CampaignError("All piece durations must be positive.")
    return durations
