# Releasing robotframework-stgem

## One-time setup

1. Create the GitHub repository (assumed: `stgem2/robotframework-stgem`; if it lives elsewhere,
   update `[project.urls]` in `pyproject.toml`) and push this project to it.
2. In the repository settings, create the environments `pypi` and `testpypi`. GitHub Pages is
   already set to deploy from GitHub Actions: `pages.yml` publishes the keyword docs and the demo
   page on every push to `main`.
3. On [pypi.org](https://pypi.org/manage/account/publishing/) and
   [test.pypi.org](https://test.pypi.org/manage/account/publishing/), add a *pending trusted
   publisher* for project `robotframework-stgem`: owner and repository as above, workflow
   `release.yml`, environment `pypi` (or `testpypi`). No API token is needed.

## Each release

1. Set the version in `src/STGEMLibrary/__init__.py` and move the `CHANGELOG.md` entry from
   "unreleased" to the release date.
2. Check locally:

   ```sh
   .venv/bin/python -m pytest
   ./atest/run_atest.sh
   ./demo_fuel_injection/run_demo.sh
   rm -rf dist && uv build && uvx twine check --strict dist/*
   ```

3. Dry run: Actions > Release > Run workflow. It tests, builds and publishes to TestPyPI. Try it:

   ```sh
   uv venv /tmp/try && uv pip install --python /tmp/try/bin/python \
       --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ \
       robotframework-stgem
   ```

4. Commit, tag and push:

   ```sh
   git tag v0.1.0 && git push origin main v0.1.0
   ```

   The tag runs the tests, checks it matches the package version and publishes to PyPI.

## What is in the package

The wheel contains only `src/STGEMLibrary`. The sdist adds `utest/`, the README, LICENSE and
CHANGELOG (see `[tool.hatch.build.targets.sdist]` in `pyproject.toml`). `demo_fuel_injection/`,
`website/` and `docs/` stay in the repository.
