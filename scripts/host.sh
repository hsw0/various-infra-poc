#!/usr/bin/env bash
# The BSD sha256sum in macOS 26 does not accept --check --quiet.
if [[ $OSTYPE == darwin* ]]; then
    sha256sum() { shasum -a 256 "$@"; }
fi

lock_fd() {
    # The calling shell holds the open file description until it exits.
    python3 - "$@" <<'PY'
import fcntl
import sys

try:
    fcntl.flock(int(sys.argv[1]), fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit(sys.argv[2])
PY
}
