"""Check delay windows without pausing a live service."""
from concurrent.futures import Future
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

# Load the same sibling scripts as the CLI, without installing the HTTP client in bootstrap.
with patch("sys.path", [str(Path(__file__).resolve().parent), *sys.path]), patch.dict(sys.modules, httpx2=MagicMock()):
    import metastability as delay


class DelayTest(unittest.TestCase):
    def test_first_ten_recovery_probes_follow_rollback(self):
        lock = Future()
        now = 0.0

        def advance(seconds):
            nonlocal now
            now += seconds
            if now >= 8.52 and not lock.done():
                lock.set_result(None)

        def submit(fn, *args):
            if fn is delay.slow_db:
                return lock
            result = Future()
            result.set_result((3, 1) if fn is delay.connections else ("200", now))
            return result

        with patch.object(delay, "time") as clock:
            clock.monotonic.side_effect = lambda: now
            clock.sleep.side_effect = advance
            rows = delay.sample(Mock(submit=submit), dict.fromkeys(delay.ROUTES), "postgres")
        sent = [when for _, when in rows["postgres"]]
        self.assertAlmostEqual(sent[-11], 8.4)
        self.assertAlmostEqual(sent[-10], 8.8)
        self.assertAlmostEqual(sent[-1], 12.4)
