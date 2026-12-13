#!/usr/bin/env bash
# Runs the acceptance tests and checks that each test ended with the status and
# message in its [Documentation] (robotstatuschecker). Exit code 0: all as expected.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-.venv/bin/python}
# All output goes under $RESULTS (default: results/ in the repository, git-ignored).
OUT=${RESULTS:-results}/atest
"$PY" -m robot --pythonpath atest --outputdir "$OUT" --nostatusrc atest
"$PY" -m robotstatuschecker "$OUT/output.xml"
"$PY" -m robot.rebot --outputdir "$OUT" --output output.xml "$OUT/output.xml"
