"""Collect the page data from the last demo run -> $RESULTS/demo_fuel_injection/data.json.

Run after ./demo_fuel_injection/run_demo.sh, then build.py. $RESULTS defaults to
results/ in the repository, as in run_demo.sh.
Tests are read from Robot's output.xml; each one's role (OGAN, random,
calibrated) comes from its campaign.json, so test names can change freely.
Tests without a campaign.json are hand-picked scenarios.
"""
import json
import os
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from robot.api import ExecutionResult

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "demo_fuel_injection"))
import fuel_injection as fi  # noqa: E402

RESULTS = Path(os.environ.get("RESULTS", REPO / "results")) / "demo_fuel_injection"
safe = lambda name: re.sub(r"[^\w.-]+", "_", str(name)).strip("_") or "x"  # noqa: E731  (as STGEMLibrary)


def trace(row, x_hat):
    """Re-simulate one stored test to also record the throttle plate angle."""
    th = np.array(json.loads(row["THROTTLE"]))
    w = float(row["ENGINE_SPEED"])
    t = np.arange(0, 50.0001, 0.05)
    v = th[np.minimum((t // 5).astype(int), 9)]
    n = int(round(fi.HORIZON / fi.DT)) + 1
    pedal = np.interp(np.arange(n) * fi.DT, t, v)
    plant = fi.EnginePlant(w, pedal[0])
    ctl = fi.FuelController(plant.sensors(), fi.ControllerCalibration(wall_wetting=x_hat))
    afr, plate = np.empty(n), np.empty(n)
    for i in range(n):
        plant.move_throttle(pedal[i])
        plate[i] = plant.throttle_angle
        afr[i] = plant.inject(ctl.step(plant.sensors()))
    assert np.allclose(np.array(json.loads(row["AFR"]))[1], afr[::5]), "re-simulation differs from the stored AFR"
    ts, afs = np.arange(n)[::5] * fi.DT, afr[::5]
    checked = ts >= 11
    k = int(np.argmax(np.where(checked, np.abs(afs - 14.7), -1)))
    # the last throttle step at or before the peak
    steps = [(5 * i, th[i - 1], th[i]) for i in range(1, 10) if 5 * i <= ts[k] and abs(th[i] - th[i - 1]) > 1]
    step = steps[-1] if steps else None
    r = lambda a: [round(float(x), 4) for x in a]  # noqa: E731
    return {"pedal": r(th), "speed": round(w, 1), "t": r(ts), "afr": r(afs), "plate": r(plate[::5]),
            "robustness": float(row["robustness"]), "idx": int(row["idx"]),
            "peak": {"t": round(float(ts[k]), 2), "afr": round(float(afs[k]), 4),
                     "dev": round(float(abs(afs[k] - 14.7)), 4), "rich": bool(afs[k] < 14.7),
                     "step": None if step is None else {"t": step[0], "from": round(float(step[1]), 1),
                                                         "to": round(float(step[2]), 1)}}}


result = ExecutionResult(str(RESULTS / "output.xml"))
suite = result.suite
tests, roles = [], {}
for test in suite.tests:
    folder = RESULTS / "stgem" / safe(suite.name) / safe(test.name)
    expected = (test.doc.split() or ["PASS"])[0]
    if not (folder / "campaign.json").exists():  # a hand-picked test: one scenario, no stgem campaign
        tests.append({"name": test.name, "status": test.status, "expected": expected, "role": "hand-picked",
                      "search": "hand-picked input", "sut": "fuel_injection", "executions": 1,
                      "message": test.message})
        continue
    meta = json.loads((folder / "campaign.json").read_text())
    data = pd.read_csv(folder / "tests.csv")
    spec = meta["spec"]
    calibrated = str(spec["sut_target"]).endswith("calibrated")
    role = "calibrated" if calibrated else ("ogan" if str(spec["exploit"]).upper() == "OGAN" else "random")
    search = {"Uniform": "uniform random", "LHS": "Latin hypercube", "Halton": "Halton"}.get(spec["explore"], spec["explore"])
    if spec["exploit"]:
        search = f"{spec['exploit']} after {spec['exploration']:.0%} {search} exploration"
    tests.append({"name": test.name, "status": test.status, "expected": expected, "role": role, "search": search,
                  "sut": spec["sut_target"], "executions": meta["executions"], "message": meta["message"]})
    roles[role] = {"meta": meta, "data": data, "x_hat": 0.30 if calibrated else 0.28}

og, rd = roles["ogan"], roles["random"]
gens = list(og["data"]["generator"])
explore = next((i for i, g in enumerate(gens) if not g.endswith(":explore")), len(gens))
o, r = list(og["data"]["robustness"]), list(rd["data"]["robustness"])
shared = next((i for i in range(min(len(o), len(r))) if o[i] != r[i]), min(len(o), len(r)))
first = lambda d: d["meta"]["first_critical_index"]  # noqa: E731
row_at = lambda d, idx: d["data"][d["data"]["idx"] == idx].iloc[0]  # noqa: E731
best = lambda d: d["data"].loc[d["data"]["robustness"].astype(float).idxmin()]  # noqa: E731

out = {
    "requirement": og["meta"]["spec"]["requirement"], "tolerance": 0.455, "seed": og["meta"]["seed"],
    "budget": og["meta"]["spec"]["executions"], "tests": tests, "explore": explore, "shared": shared,
    "ogan": {"rob": [round(float(x), 5) for x in o], "first": first(og), "executions": og["meta"]["executions"]},
    "random": {"rob": [round(float(x), 5) for x in r], "first": first(rd), "executions": rd["meta"]["executions"],
               "best": int(best(rd)["idx"]), "violations": int(sum(x <= 0 for x in r))},
    "calibrated": {"executions": roles["calibrated"]["meta"]["executions"] if "calibrated" in roles else None,
                   "min": roles["calibrated"]["meta"]["min_robustness"] if "calibrated" in roles else None},
    "counterexample": trace(row_at(og, first(og)) if first(og) else best(og), 0.28),
}
(RESULTS / "data.json").write_text(json.dumps(out, separators=(",", ":")))
print("wrote data.json:", {k: out[k] for k in ("seed", "explore", "shared")}, "ogan first", out["ogan"]["first"],
      "| random first", out["random"]["first"], "best", out["random"]["best"],
      "| peak", out["counterexample"]["peak"])
