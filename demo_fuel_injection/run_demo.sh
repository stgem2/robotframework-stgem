#!/usr/bin/env bash
# Runs the fuel injection demo. results/demo_fuel_injection/{log,report}.html
# show the real statuses: the OGAN test FAILS (red) with a counterexample.
#
# Afterwards robotstatuschecker verifies, on a separate copy of the output, that
# each test ended with the status in its [Documentation]. Exit code 0 means the
# demo behaved as expected.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-.venv/bin/python}
# All output goes under $RESULTS (default: results/ in the repository, git-ignored).
OUT=${RESULTS:-results}/demo_fuel_injection

"$PY" -m robot --pythonpath demo_fuel_injection --outputdir "$OUT" --nostatusrc \
    demo_fuel_injection/fuel_injection.robot

cp "$OUT/output.xml" "$OUT/output-checked.xml"
"$PY" -m robotstatuschecker "$OUT/output-checked.xml" >/dev/null || true   # the summary below reports mismatches
"$PY" - "$OUT/output-checked.xml" <<'EOF'
import sys
from robot.api import ExecutionResult
result = ExecutionResult(sys.argv[1])
bad = [t for t in result.suite.all_tests if t.status != "PASS"]
for t in bad:
    print(f"UNEXPECTED: {t.name}: {t.message}")
print(f"Demo check: {len(result.suite.tests) - len(bad)}/{len(result.suite.tests)} tests ended as expected.")
sys.exit(1 if bad else 0)
EOF
