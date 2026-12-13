"""Keyword SUTs with known behaviour for the acceptance tests."""

import time

from robot.api.deco import keyword, library


@library(scope="GLOBAL", auto_keywords=False)
class AtestSystems:
    def __init__(self):
        self.calls = 0

    @keyword
    def reset_call_count(self):
        self.calls = 0

    @keyword
    def get_call_count(self) -> int:
        return self.calls

    @keyword
    def echo_scenario(self, inputs):
        """y = mean of the linear signal's control points; v = sum of the vector."""
        self.calls += 1
        points = inputs["s"]["control_points"]
        return {"y": sum(points) / len(points), "v": sum(inputs["vec"])}

    @keyword
    def flaky_scenario(self, inputs):
        """Fails on every second call."""
        self.calls += 1
        if self.calls % 2 == 0:
            raise RuntimeError("rig connection lost")
        return {"y": inputs["x"]}

    @keyword
    def broken_scenario(self, inputs):
        self.calls += 1
        raise RuntimeError("rig offline")

    @keyword
    def slow_scenario(self, inputs):
        self.calls += 1
        time.sleep(0.2)
        return {"y": inputs["x"]}
