from pathlib import Path
import time

import httpx2

KEYS = Path("/run/secrets")


def eventually(check, seconds, interval=0.15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if result := check():
                return result
        except (OSError, httpx2.TransportError):
            pass
        time.sleep(interval)
    raise AssertionError(f"timed out after {seconds}s: {check.__name__}")
