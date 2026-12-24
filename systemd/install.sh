#!/usr/bin/env bash
# Host setup for running the SIGHT daemons under systemd. For admins / IT.
# Run as root. Safe to re-run.
#
#   sudo ./systemd/install.sh                      # set the host up, asking its role once
#   sudo ./systemd/install.sh --host-role hesperus # ... naming the role instead
#   sudo ./systemd/install.sh alice bob            # ... and enrol two operators
#   sudo SIGHT_OPS_USERS="alice bob" ./systemd/install.sh   # same thing
#   sudo ./systemd/install.sh --extra dev          # ... with an optional extra
#   sudo ./systemd/install.sh --checkout main      # fetch and check out a branch or tag first
#
# By default it installs /opt/sight/app as it is, edits included, and runs no
# git command that changes it. --checkout fetches and checks out the ref, with
# its submodules, refusing a checkout with edits. The venv is synced from the
# checkout's uv.lock, so every git dependency is the exact commit it records.
#
# The role (hesperus, ...) is the SIGHT_HOST the instance files name. It is
# recorded in /etc/sight/host on the first run and read from there after; edit
# that file to change it. Extras are recorded in /etc/sight/extras, and every
# later run syncs them again.
#
# Re-run it to enrol operators, after a dependency change, or to repair a host.
# It is NOT part of adding a daemon: once a host is set up, operators do that
# themselves with `sight deploy <name>`, no root needed.
#
# Operators named here are added to sight-ops and systemd-journal, which is
# what lets them start/stop/restart daemons and read logs without a password.
#
# Everything past the virtualenv is `sight install`, which lives in
# instrumentctl and is shared with other instruments (HISPEC among them).

set -euo pipefail
ORIGINAL_ARGS=("$@")

REPO_DIR="${SIGHT_REPO_DIR:-/opt/sight/app}"
VENV_DIR="${SIGHT_VENV_DIR:-/opt/sight/venv}"
EXTRAS_FILE="${SIGHT_ETC_DIR:-/etc/sight}/extras"
HOST_FILE="${SIGHT_ETC_DIR:-/etc/sight}/host"
UV_VERSION="${SIGHT_UV_VERSION:-0.12.23}"
# Its own copy rather than whatever uv is on PATH, since a snap refreshes
# itself and would unpin the resolver
UV_BIN=/usr/local/bin/uv

# Keeps uv out of .venv and on the path every unit already references
export UV_PROJECT_ENVIRONMENT="$VENV_DIR"

# The daemons run as hespy, and this script runs as root, so a uv-managed
# interpreter would land under root's home where they could not read it. Use
# the system Python.
export UV_NO_MANAGED_PYTHON=1

if [[ $EUID -ne 0 ]]; then
    echo "Run as root (sudo)." >&2
    exit 1
fi

if [[ ! -d "$REPO_DIR" ]]; then
    echo "error: REPO_DIR $REPO_DIR does not exist." >&2
    echo "Clone the sight repo there first, with its driver submodules:" >&2
    echo "  git clone --recurse-submodules https://github.com/CaltechOpticalObservatories/sight.git $REPO_DIR" >&2
    exit 1
fi

# --extra and --checkout are ours; everything else goes to `sight install`
read -ra INSTALL_ARGS <<<"${SIGHT_OPS_USERS:-}"
EXTRAS=()
if [[ -f "$EXTRAS_FILE" ]]; then
    mapfile -t EXTRAS <"$EXTRAS_FILE"
fi
ROLE_ARG=""
CHECKOUT_REF=""
while (($#)); do
    case $1 in
        --extra) EXTRAS+=("$2"); shift 2 ;;
        --extra=*) EXTRAS+=("${1#*=}"); shift ;;
        --checkout) CHECKOUT_REF=$2; shift 2 ;;
        --checkout=*) CHECKOUT_REF=${1#*=}; shift ;;
        --host-role) ROLE_ARG=$2; INSTALL_ARGS+=("$1" "$2"); shift 2 ;;
        --host-role=*) ROLE_ARG=${1#*=}; INSTALL_ARGS+=("$1"); shift ;;
        *) INSTALL_ARGS+=("$1"); shift ;;
    esac
done

# Same precedence as `sight install`, which never overwrites a recorded role
ROLE=""
if [[ -f "$HOST_FILE" ]]; then
    ROLE=$(tr -d '[:space:]' <"$HOST_FILE")
    if [[ -n $ROLE_ARG && $ROLE_ARG != "$ROLE" ]]; then
        echo "warning: this host is recorded as '$ROLE' in $HOST_FILE, so --host-role $ROLE_ARG is ignored; edit that file to change it." >&2
    fi
fi
ROLE=${ROLE:-$ROLE_ARG}
if [[ -z $ROLE ]]; then
    mapfile -t KNOWN_ROLES < <(sed -n 's/^SIGHT_HOST=//p' "$REPO_DIR"/systemd/instances/*.env | sort -u)
    if [[ ! -t 0 || ${#KNOWN_ROLES[@]} -eq 0 ]]; then
        echo "error: no host role yet; pass --host-role <role>, one of: ${KNOWN_ROLES[*]}" >&2
        exit 1
    fi
    echo "Which role does this host play? It is recorded in $HOST_FILE."
    PS3="role: "
    select ROLE in "${KNOWN_ROLES[@]}"; do
        [[ -n $ROLE ]] && break
    done
    if [[ -z $ROLE ]]; then
        echo "error: no role chosen." >&2
        exit 1
    fi
fi
if [[ -z $ROLE_ARG ]]; then
    INSTALL_ARGS+=(--host-role "$ROLE")
fi

if ((${#EXTRAS[@]})); then
    mapfile -t EXTRAS < <(printf '%s\n' "${EXTRAS[@]}" | sort -u)
fi
EXTRA_FLAGS=()
for extra in "${EXTRAS[@]}"; do
    EXTRA_FLAGS+=(--extra "$extra")
done

if [[ -n $CHECKOUT_REF && -z ${SIGHT_INSTALL_CHECKED_OUT:-} ]]; then
    # Checking out over edits would carry them along or stop halfway
    if [[ -n $(git -C "$REPO_DIR" status --porcelain --untracked-files=no) ]]; then
        echo "error: $REPO_DIR has uncommitted edits, so --checkout will not move it:" >&2
        git -C "$REPO_DIR" status --short --untracked-files=no >&2
        echo 'Save them with: sight hotfix "what you fixed"   (or discard: sight hotfix --undo)' >&2
        exit 1
    fi
    git -C "$REPO_DIR" fetch --quiet --tags --force origin
    if git -C "$REPO_DIR" show-ref --verify --quiet "refs/remotes/origin/$CHECKOUT_REF"; then
        # A branch: follow its tip on origin, refusing rather than dropping local commits
        git -C "$REPO_DIR" checkout --quiet "$CHECKOUT_REF"
        git -C "$REPO_DIR" merge --quiet --ff-only "origin/$CHECKOUT_REF"
    else
        git -C "$REPO_DIR" checkout --quiet --detach "$CHECKOUT_REF"
    fi
    git -C "$REPO_DIR" submodule update --quiet --init --recursive
    # The checkout may have replaced this very script; carry on in its copy,
    # with the role so it is not asked twice
    SIGHT_INSTALL_CHECKED_OUT=1 exec "$REPO_DIR/systemd/install.sh" "${ORIGINAL_ARGS[@]}" \
        --host-role "$ROLE"
fi

# The drivers are submodules; without them the sync below has nothing to build
# grep reads a process substitution, not a pipe: under pipefail an early grep -q exit can
# fail the pipeline with SIGPIPE and skip this check
if grep -q '^-' < <(git -C "$REPO_DIR" submodule status); then
    echo "error: driver submodules are not checked out in $REPO_DIR:" >&2
    git -C "$REPO_DIR" submodule status | grep '^-' >&2
    echo "  git -C $REPO_DIR submodule update --init --recursive" >&2
    exit 1
fi

CHECKOUT_DESC=$(git -C "$REPO_DIR" symbolic-ref --short -q HEAD ||
    git -C "$REPO_DIR" rev-parse --short HEAD)
if [[ -n $(git -C "$REPO_DIR" status --porcelain --untracked-files=no) ]]; then
    CHECKOUT_DESC+=", modified"
fi
echo "installing $REPO_DIR ($CHECKOUT_DESC) as host role '$ROLE'"

# Pinned, so re-running the installer cannot resolve with a different uv
if [[ "$("$UV_BIN" --version 2>/dev/null)" != "uv $UV_VERSION"* ]]; then
    curl -LsSf "https://astral.sh/uv/$UV_VERSION/install.sh" |
        env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
    echo "installed uv $UV_VERSION at $UV_BIN"
fi

# The virtualenv has to exist before the rest, since `sight install` lives in
# it. --locked installs exactly the committed lock, and fails rather than
# re-resolving if the lock no longer matches pyproject.toml.
(
    cd "$REPO_DIR"
    # --all-packages installs the driver submodules too; plain sync covers only
    # the root project and leaves them and their dependencies out
    "$UV_BIN" sync --locked --all-packages "${EXTRA_FLAGS[@]}"
)

# Only once the sync accepted them, so a mistyped extra is not kept
if ((${#EXTRAS[@]})); then
    mkdir -p "$(dirname "$EXTRAS_FILE")"
    printf '%s\n' "${EXTRAS[@]}" >"$EXTRAS_FILE"
fi
exec "$VENV_DIR/bin/sight" install "${INSTALL_ARGS[@]}"
