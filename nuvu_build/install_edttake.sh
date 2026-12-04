#!/bin/bash
# Build SCExAO's hwacq-edttake from its private checkout in /opt/scexao/src into /opt/scexao/bin
#   ./install_edttake.sh            (as the daemons' user; no sudo)
# The source is private and never enters this repository. The one-time setup of /opt/scexao
# and the clone are in README.rst, section 5. Rerun after pulling the checkout; a running
# edttake keeps its old binary until the grabber restarts.
set -euo pipefail

readonly ROOT=/opt/scexao
readonly SOURCE=$ROOT/src
readonly BIN=$ROOT/bin
readonly EXECUTABLE=hwacq-edttake
readonly MILK_INSTALLDIR=/usr/local/milk
readonly MILK_ROOT=${MILK_ROOT:-$HOME/new_cacao/milk}

die() { echo "install_edttake: $*" >&2; exit 1; }
run() { echo "+ $*"; "$@"; }

preflight() {
    # The daemons run as this user and the checkout is theirs, as /opt/sight/app is
    ((EUID != 0)) || die "run as the daemons' user, not root"
    [[ -w $ROOT ]] || die "$ROOT is missing or not writable by $(id -un); see README.rst, section 5"
    [[ -x $SOURCE/interfaces/edt/install.sh ]] || die "no SCExAO checkout in $SOURCE"
    [[ -f $MILK_INSTALLDIR/lib/libImageStreamIO.so ]] || die "no MILK in $MILK_INSTALLDIR"
    [[ -d $MILK_ROOT ]] || die "no MILK source in $MILK_ROOT; set MILK_ROOT"
}

build() {
    cd "$SOURCE/interfaces/edt"
    run env SCEXAO_HW="$SOURCE" MILK_ROOT="$MILK_ROOT" MILK_INSTALLDIR="$MILK_INSTALLDIR" ./install.sh
    [[ -x $SOURCE/bin/$EXECUTABLE ]] || die "the build made no $SOURCE/bin/$EXECUTABLE"
}

install_executable() {
    # Replace by rename, so a grabber that is running keeps a whole file
    run install -D -m 755 "$SOURCE/bin/$EXECUTABLE" "$BIN/$EXECUTABLE.new"
    run mv -f "$BIN/$EXECUTABLE.new" "$BIN/$EXECUTABLE"
    git -C "$SOURCE" describe --always --dirty --tags >"$BIN/$EXECUTABLE.source"
}

check_libraries() {
    # The unit sets no LD_LIBRARY_PATH, so neither may this check
    local libraries
    libraries=$(env -u LD_LIBRARY_PATH ldd "$SOURCE/bin/$EXECUTABLE")
    if grep "not found" <<<"$libraries"; then
        die "$EXECUTABLE needs libraries the daemon cannot find"
    fi
    grep -q "libImageStreamIO.so.* => $MILK_INSTALLDIR/" <<<"$libraries" \
        || die "$EXECUTABLE does not use $MILK_INSTALLDIR's ImageStreamIO, which the daemon reads with"
}

preflight
build
check_libraries
install_executable
echo "installed $BIN/$EXECUTABLE from $SOURCE at $(cat "$BIN/$EXECUTABLE.source")"
