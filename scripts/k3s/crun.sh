#!/bin/sh
# Codex Cloud does not delegate a cgroup subtree for Pod processes.
exec /opt/poc/crun --cgroup-manager=disabled "$@"
