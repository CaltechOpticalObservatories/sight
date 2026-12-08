#!/bin/bash
# Run every software check: the driver's own suite (fake SDK) and the harness's tests
# and linters. Needs no SDK and no hardware. Output also goes to logs/check_<utc>.out
set -uo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
export PATH=${SIGHT_VENV:-/opt/sight/venv}/bin:$PATH
mkdir -p "$here/logs"
exec > >(tee "$here/logs/check_$(date -u +%Y%m%dT%H%M%SZ).out") 2>&1
driver=$(cd "$here/../src/sight/driver/bmc_dm" && pwd)
echo "check.sh: driver $(git -C "$driver" describe --always --dirty)"

failed=()
step() {
    echo "== $*"
    "$@" || failed+=("$*")
}

driver_files=(bmc_dm.py test_bmc_dm.py)
cd "$driver"
step pytest -q -p no:cacheprovider "${driver_files[@]}"
# The driver sits inside the sight package tree, which mypy would otherwise name it from
step mypy --cache-dir=/dev/null --explicit-package-bases "${driver_files[@]}"
step pylint --no-docstring-rgx='^$' "${driver_files[@]}"
step ruff check --no-cache "${driver_files[@]}"
step ruff format --no-cache --check "${driver_files[@]}"

cd "$here"
# mypy cannot follow the editable install, so it reads the driver from the repository root;
# daemon_check.py reads the daemon's shape and guard code from daemons/sgdm
daemon=$here/../daemons/sgdm
export PYTHONPATH=$here/scripts:$here/tests:$daemon MYPYPATH=$here/scripts:$here/tests:$driver:$daemon
step pytest -q
step mypy --cache-dir=/dev/null scripts tests
step pylint --no-docstring-rgx='^$' scripts/*.py tests/*.py
step ruff check --no-cache scripts tests
step ruff format --no-cache --check scripts tests
shell_scripts=("$here"/*.sh "$here"/tools/*.sh)
for script in "${shell_scripts[@]}"; do
    step bash -n "$script"
done
if command -v shellcheck >/dev/null; then
    step shellcheck "${shell_scripts[@]}"
else
    echo "== shellcheck not installed; skipped"
fi

if ((${#failed[@]})); then
    printf 'check.sh: FAILED: %s\n' "${failed[@]}"
    exit 1
fi
echo "check.sh: all passed"
