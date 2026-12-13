# Demo: falsifying a fuel injection requirement with OGAN

```sh
./demo_fuel_injection/run_demo.sh
open results/demo_fuel_injection/log.html
```

## System under test

`fuel_injection.py` is a Python model of a spark-ignition engine's port fuel injection, loosely
based on the ARCH-COMP *abstract fuel control* benchmark. It needs no Simulink. It is used through
`Use Python SUT    fuel_injection.fuel_injection`.

| Part | Model |
| --- | --- |
| Throttle body | drive-by-wire, 20 deg/s slew-rate limit, 0.1 s lag |
| Air path | cubic throttle air-flow fit; intake manifold lag of 0.12 s × 1000 rpm / speed |
| Fuel path | x-tau wall-wetting: 30 % of the injected fuel wets the port wall and evaporates with τ = 0.45 s |
| Lambda sensor | 0.1 s transport delay, 0.05 s lag |
| Controller | manifold model + inverse wall-wetting feedforward, PI trim on the sensed air-fuel ratio |

The code keeps the plant and the controller apart:

| Code | Role |
| --- | --- |
| `EnginePlant` with `PlantParameters` | The physical engine: throttle body, manifold, wall film, combustion and lambda sensor. Each step it runs `move_throttle(pedal)` then `inject(fuel_cmd)`, and `sensors()` returns what the controller can measure. |
| `FuelController` with `ControllerCalibration` | The engine control unit's fuel software. `step(sensors)` returns the fuel command. The planted defect is in its calibration: `wall_wetting = 0.28`. |
| `simulate()` | The closed loop, one 10 ms step at a time: move the throttle, read the sensors, compute the fuel command, inject and burn. |
| `fuel_injection`, `fuel_injection_calibrated` | The stgem SUTs: annotated functions made by `fuel_injection_sut(x_hat)`. The arguments `THROTTLE` and `ENGINE_SPEED` and the returned `AFR` are stgem features, so no adapter class is needed. `THROTTLE` arrives as its 10 control points. |

| stgem feature | Range |
| --- | --- |
| `THROTTLE` input, `PiecewiseConstantSignal`, 10 pieces of 5 s | 8.8 to 70 deg |
| `ENGINE_SPEED` input, `Real` | 900 to 1100 rpm |
| `AFR` output, `Signal` sampled every 0.05 s for 50 s | 10 to 20 |

**Planted defect:** the controller's wall-wetting compensation is calibrated for 28 %, but the
port really wets 30 % of the fuel. Calibrated correctly (`fuel_injection_calibrated`, `x_hat=0.30`), the air-fuel ratio stays
at exactly 14.7. With the defect, every throttle change causes a short lean or rich excursion.

## Requirement

```
always[11,50](|AFR - 14.7| < 0.455)
```

After an 11 s warm-up, the air-fuel ratio stays within 0.455 of stoichiometric (about ±3 %). Most
driving keeps the excursions below that. Only some sequences of large throttle changes push them
over it, which makes the violation hard to hit by chance.

## Tests and results

The suite runs like a test session: three hand-picked test cases first, then 300 random
simulations, then OGAN. A hand-picked test case uses the same SUT and requirement as the
campaigns, and `Run Test` executes its one input:

```robot
Test Case: Tip-In And Tip-Out
    Use Python SUT     fuel_injection.fuel_injection
    Set Requirement    ${REQUIREMENT}
    Run Test           THROTTLE=[15, 15, 15, 40, 40, 40, 15, 15, 15, 15]    ENGINE_SPEED=1000
```

The campaigns use seed 0. Last run (robustness is scaled to 0–1; 0 is a violation):

| Test | Search | Status | Documented | Result |
| --- | --- | --- | --- | --- |
| Test Case: Steady Cruise | `Run Test`, 20 deg at 1000 rpm | PASS | PASS | robustness 1 |
| Test Case: Tip-In And Tip-Out | `Run Test`, 15 → 40 → 15 deg at 1000 rpm | PASS | PASS | robustness 0.3983 |
| Test Case: Full Throttle Then Idle | `Run Test`, 8.8 → 70 → 8.8 deg at 1000 rpm | PASS | PASS | robustness 0.0154 (deviation 0.448, just inside 0.455) |
| Validate the Air-Fuel Ratio Requirement using random testing | uniform random, 300 runs max | PASS | PASS | no violation in 300 runs; min robustness 0.0090 |
| Validate the Air-Fuel Ratio Requirement using OGAN | OGAN after 20 % uniform exploration, 300 runs max | **FAIL** | FAIL | falsified at test 72 |

The OGAN and random campaigns share their first 60 runs (same seed, uniform exploration).
From run 61 on, OGAN generates the tests, and its 12th one breaks the requirement.
The counterexample is the requested throttle `[38.6, 8.8, 8.8, 8.8, 70.0, 8.8, 8.8, 64.5, 8.8, 8.8]` deg at
1097 rpm. The air-fuel ratio peaks rich at 28.1 s, after the tip-out from
70.0 to 8.8 deg at 25 s, 0.4643 from 14.7 against a limit of 0.455.

While designing the demo, 300-run campaigns over seeds 1 to 6 broke the requirement 5 times out of
6 with OGAN and once out of 6 with random search.

## Web page

The whole example is also a web page: the SUT and its requirement, the Robot file, the results,
and Robot's own log and report. A standalone copy is in `website/` at the repo root; open
`website/index.html` in a browser. It works offline, except the Google fonts, which fall back to
system fonts. To rebuild it after a new run:

```sh
./demo_fuel_injection/run_demo.sh
.venv/bin/python demo_fuel_injection/site/extract_data.py
.venv/bin/python demo_fuel_injection/site/build.py       # writes website/

All run output goes under `results/` (or `$RESULTS`), which git ignores.
```
