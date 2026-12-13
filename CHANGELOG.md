# Changelog

## 0.1.0 (unreleased)

First release.

- Keywords to configure a test search: SUT (Robot keyword or Python), input and output
  features, an STL requirement, a search strategy and a budget. `Set Search Strategy` takes a
  random model (`Uniform`, `LHS`, `Halton`) or a generator (`OGAN`, `WOGAN`, `Diffusion`) that
  explores first: `Set Search Strategy    OGAN    exploration=0.2`.
- `Run Test` runs the SUT once on hand-picked inputs and checks the requirement, for
  example-based test cases next to test searches.
- `Run Test Search    seed=n` runs the search, named after the test, then clears the
  configuration so a test can run several searches. It fails the test with the counterexample when stgem finds a violation, and
  logs a summary table and a robustness plot.
- `tests.csv` and `campaign.json` written per test under `${OUTPUT DIR}/stgem/`.
- Requires stgem 2.1.4 or later 2.x, installed from PyPI.
