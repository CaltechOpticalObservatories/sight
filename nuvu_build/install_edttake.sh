#!/bin/bash
# Build hwacq-edttake from its private source in /opt/edttake/src into /opt/edttake/bin
#   ./install_edttake.sh            (as the daemons' user; no sudo)
# hwacq-edttake is the SCExAO project's EDT frame grabber; its source is private and never
# enters this repository. The one-time setup of /opt/edttake and the copy of the source are
# in README.rst, section 5. Rerun after replacing the source; a running edttake keeps its old
# binary until the grabber restarts.
set -euo pipefail

readonly ROOT=/opt/edttake
readonly SOURCE=$ROOT/src
readonly INTERFACE=$SOURCE/interfaces/edt
readonly BIN=$ROOT/bin
readonly EXECUTABLE=hwacq-edttake
readonly MILK_INSTALLDIR=/usr/local/milk
readonly ISIO_HEADERS=$MILK_INSTALLDIR/include/ImageStreamIO
readonly EDT_STATIC_LIBRARY=/opt/EDTpdv/libpdv_static.a

die() { echo "install_edttake: $*" >&2; exit 1; }
run() { echo "+ $*"; "$@"; }

preflight() {
    # The daemons run as this user and the source is theirs, as /opt/sight/app is
    ((EUID != 0)) || die "run as the daemons' user, not root"
    [[ -w $ROOT ]] || die "$ROOT is missing or not writable by $(id -un); see README.rst, section 5"
    [[ -f $INTERFACE/install.sh && -f $INTERFACE/edttake.c ]] \
        || die "no hwacq-edttake source in $INTERFACE; see README.rst, section 5"
    [[ -f $MILK_INSTALLDIR/lib/libImageStreamIO.so ]] || die "no MILK in $MILK_INSTALLDIR"
    [[ -f $ISIO_HEADERS/ImageStreamIO.h ]] || die "no ImageStreamIO headers in $ISIO_HEADERS"
    [[ -f $EDT_STATIC_LIBRARY ]] || die "no $EDT_STATIC_LIBRARY; install EDT PDV first"
}

build() {
    # The source's install.sh takes headers from $MILK_ROOT/src/ImageStreamIO, where MILK's
    # source no longer keeps them; hand it the headers installed with the library the daemon
    # reads with, so the two always match. Global, so the exit trap still sees it
    milk_root=$(mktemp -d)
    trap 'rm -rf "$milk_root"' EXIT
    mkdir "$milk_root/src"
    ln -s "$ISIO_HEADERS" "$milk_root/src/ImageStreamIO"
    rm -f "$SOURCE/bin/$EXECUTABLE"
    # SCEXAO_HW is the source's own name for its root
    run env SCEXAO_HW="$SOURCE" MILK_ROOT="$milk_root" MILK_INSTALLDIR="$MILK_INSTALLDIR" \
        bash "$INTERFACE/install.sh"
    [[ -x $SOURCE/bin/$EXECUTABLE ]] || die "the build made no $SOURCE/bin/$EXECUTABLE"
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

install_executable() {
    # Replace by rename, so a grabber that is running keeps a whole file
    run install -D -m 755 "$SOURCE/bin/$EXECUTABLE" "$BIN/$EXECUTABLE.new"
    run mv -f "$BIN/$EXECUTABLE.new" "$BIN/$EXECUTABLE"
    # The source is not under version control, so its checksum names the build
    (cd "$INTERFACE" && sha256sum edttake.c install.sh) >"$BIN/$EXECUTABLE.source"
}

preflight
build
check_libraries
install_executable
echo "installed $BIN/$EXECUTABLE; source:"
cat "$BIN/$EXECUTABLE.source"
