#!/bin/sh
# Read back one staged artifact under the project lock. Never switch a release.
set -eu
test "$(hostname -s)" = cml3
test "$(id -u)" = 0
test "$SUDO_USER" = cml3-dev
test "$#" = 2
case "$1" in
    /home/cml3-dev/KajovoHotelMCP.??????????/artifact) ;;
    *) exit 2 ;;
esac
test -f "$1" && test ! -L "$1" || exit 3
test "$(stat -c %U "$1")" = cml3-dev
# Hash as the uploader so a symlink change cannot read privileged data.
actual=$(runuser -u cml3-dev -- sha256sum -- "$1")
test "${actual%% *}" = "$2"
echo 'Verified staged artifact'
