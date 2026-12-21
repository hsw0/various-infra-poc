import os
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def runtime(name, *args, timeout=None):
  engine = os.environ.get("CONTAINER_ENGINE", "./scripts/k8s/engine.py")
  return subprocess.check_output(
    [engine, "exec", "-T", "toolbox", "poc-runtime", name, *args],
    cwd=root,
    timeout=timeout,
  )
