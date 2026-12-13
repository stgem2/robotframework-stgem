# robotframework-stgem

A Robot Framework keyword library for testing requirements of cyber-physical systems with
[stgem](https://github.com/stgem2/stgem). A test names a system under test (SUT) and one
requirement in signal temporal logic (STL). It then either runs hand-picked inputs, or lets stgem
search for an input that violates the requirement, with random sampling or a generative model
such as OGAN. A violation fails the test, with the counterexample in the message.

Keyword reference: [STGEMLibrary](https://stgem2.github.io/robotframework-stgem/STGEMLibrary.html).
Demo: [validating a fuel injection controller](https://stgem2.github.io/robotframework-stgem/demo/).

```robot
*** Settings ***
Library    STGEMLibrary

*** Test Cases ***
Test Case: Tip-In And Tip-Out
    Use Python SUT     fuel_injection.fuel_injection
    Set Requirement    always[11,50](|AFR - 14.7| < 0.455)
    Run Test           THROTTLE=[15, 15, 15, 40, 40, 40, 15, 15, 15, 15]    ENGINE_SPEED=1000

Validate the Air-Fuel Ratio Requirement using OGAN
    Use Python SUT         fuel_injection.fuel_injection
    Set Requirement        always[11,50](|AFR - 14.7| < 0.455)
    Set Budget             executions=300    seconds=900
    Set Search Strategy    OGAN    exploration=0.2
    Run Test Search        seed=0
```

- `Run Test` executes the SUT once on the given inputs and checks the requirement.
- `Run Test Search` searches for a violating input. `Set Search Strategy    Uniform` (or `LHS`,
  `Halton`) gives a random search; `Set Search Strategy    OGAN    exploration=0.2` samples at
  random for 20 % of the budget, then lets OGAN generate the tests. The log gets a summary table
  and a robustness plot, and `tests.csv` and `campaign.json` are written to
  `${OUTPUT DIR}/stgem/<suite>/<test>/`.

## Systems under test

- **Python SUT:** `Use Python SUT    module.attribute` takes a stgem `SystemUnderTest` subclass or
  a function whose argument and return annotations are stgem features. The features come from
  the SUT.
- **Keyword SUT:** `Use Keyword SUT    My Rig Keyword` calls a Robot keyword, for example one that
  drives a test rig. Its features are declared with `Define Real Input`, `Define Vector Input`,
  `Define Signal Input`, `Define Real Output` and `Define Signal Output`. The keyword gets a
  dictionary of inputs and returns a dictionary of outputs.

```robot
Cruise Control Respects Speed Limit
    Use Keyword SUT        Run Cruise Control Scenario
    Define Signal Input    THROTTLE    0    100    piece_durations=5,5,5,5,5,5    sampling_period=0.5
    Define Real Input      SLOPE       -6    6
    Define Signal Output   SPEED       0    200    sampling_period=0.1
    Set Requirement        always[0,30](SPEED < 120)
    Set Search Strategy    Uniform
    Set Budget             executions=100    seconds=300
    Run Test Search        seed=1
```

## Install

Needs Python 3.11+. Installs stgem 2.1.4 or a later 2.x release from PyPI, which pulls in
PyTorch and TensorFlow.

```sh
pip install robotframework-stgem
```

For development, from a clone of the repository:

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[test]"
```

## Demo: validating a fuel injection controller

```sh
./demo_fuel_injection/run_demo.sh
open results/demo_fuel_injection/log.html
```

The SUT is a Python model of an engine's port fuel injection system with a miscalibrated
controller. Three hand-picked test cases and 300 random simulations all keep the air-fuel ratio in
its band; OGAN breaks the requirement at its 72nd simulation. See
[demo_fuel_injection/README.md](https://github.com/stgem2/robotframework-stgem/blob/main/demo_fuel_injection/README.md);
the results are also a web page in `website/`.

## Tests

```sh
.venv/bin/python -m pytest             # unit tests (utest/)
./demo_fuel_injection/run_demo.sh      # end-to-end: each test must end with its documented status
```

## Layout

| Module | Role |
| --- | --- |
| `library.py` | The Robot keywords |
| `spec.py` | `CampaignSpec`, plain data and validation built by the setup keywords |
| `engine.py` | All stgem calls: builds the SUT, `STLRobustness` goal, generators and `Limit`, calls `run()`, maps the outcome, writes artifacts |
| `generator.py` | `RobotTestSuiteGenerator`, the stgem `TestSuiteGenerator` subclass: explore/exploit, per-test listener, SUT error policies, summary |
| `sut.py` | `RobotSUT` (Keyword SUT adapter) and the mapping from Define keywords to stgem features |
| `reporting.py` | HTML summary and robustness plot for the log |

## Notes and limitations

- **Scaled robustness is clipped to 0** on a violation, so failure messages say "robustness 0"
  rather than a negative margin.
- **Output reals are clipped** to their declared range, because stgem raises on out-of-range
  values. Make sure the range covers the requirement's threshold.
- **Signal values in Robot** need item access: `${inputs}[THROTTLE][values]`.
  `${inputs.THROTTLE.values}` returns the dictionary's `values` method.
- **SUT errors:** `Use Keyword SUT` takes `on_sut_error=fail` (default), `skip` or `retry=N`.
  When `retry=N` runs out of retries, the test fails, as with `fail`.
- **Environment variables:** `STGEM_SEED` overrides the seed and `STGEM_MAX_EXECUTIONS` caps the
  number of executions, without editing tests.
- **Not implemented yet:** a Process SUT (a Robot keyword that uses `Run Process` already covers
  it); writing executions after the first N at TRACE level (only the per-test progress lines
  respect `log_executions`).

## License

MIT. Releases are described in
[RELEASING.md](https://github.com/stgem2/robotframework-stgem/blob/main/RELEASING.md).
