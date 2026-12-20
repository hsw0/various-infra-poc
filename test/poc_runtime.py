import os
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def runtime(name):
  return subprocess.check_output(
    [os.environ.get("CONTAINER_ENGINE", "./scripts/k8s/engine.py"), "exec", "-T", "toolbox", "poc-runtime", name],
    cwd=root,
  )
