#!/bin/bash
# Run one bring-up script with the sight environment, which holds the nuvu driver
# usage: run.sh SCRIPT.py [ARGS...]   (output is also saved to logs/SCRIPT_<utc>.out)
# SIGHT_PYTHON overrides the interpreter, e.g. for a checkout with its own environment
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
python=${SIGHT_PYTHON:-/opt/sight/venv/bin/python3}
script=${1:?usage: run.sh SCRIPT.py [ARGS...]}
shift
mkdir -p "$here/logs"
out="$here/logs/${script%.py}_$(date -u +%Y%m%dT%H%M%SZ).out"
driver=$("$python" -c 'import nuvu, pathlib; print(pathlib.Path(nuvu.__file__).parent)')
version=$(git -C "$driver" log -1 --format='%h %cs' 2>/dev/null || echo "not a git checkout")
echo "run.sh: $script $* ($(uname -r), driver $version)" | tee "$out"
set +e
"$python" -B -u "$here/scripts/$script" "$@" 2>&1 | tee -a "$out"
status=${PIPESTATUS[0]}
echo "run.sh: exit $status" | tee -a "$out"
exit "$status"
