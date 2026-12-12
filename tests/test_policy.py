import unittest

from loadshed.rls import Policy, reported_cpu


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.clock = 0
        self.p = Policy(window=60, now=lambda: self.clock)

    def test_byte_growth_and_largest_fallback(self):
        big, spike = ("ingest", "steady"), ("ingest", "spike")
        self.clock = 20
        self.p.record(big, requests=100, received=10_000)
        self.p.record(spike, requests=2, received=10)
        self.clock = 80
        self.p.record(big, requests=100, received=10_000)
        self.p.record(spike, requests=2, received=1_000)
        self.assertEqual(self.p.candidates(self.clock), [big, spike])
        self.clock = 121
        self.assertEqual(self.p.candidates(self.clock), [spike, big])
        self.clock = 201
        self.assertEqual(self.p.candidates(self.clock), [])

    def test_widen_hold_and_release(self):
        for n in range(9):
            self.p.record(("route", str(n)), requests=n + 1)
        for t in range(22):
            self.clock = t
            self.p.sample(1)
            self.assertEqual(len(self.p.blocked), 2 ** (t // 7))
        self.clock = 22
        self.p.sample(0.3)  # EWMA 0.755
        self.assertEqual(len(self.p.blocked), 8)
        self.clock += 1
        self.p.sample(0.3)  # EWMA 0.596
        self.assertFalse(self.p.blocked)
        self.assertEqual(self.p.next_count, 1)

    def test_reports_at_request_rate_and_silence(self):
        self.p.record(("route", "tenant"), requests=1)
        self.p.sample(1)
        self.clock = 0.2
        for _ in range(100):
            self.p.sample(0)
        self.assertEqual(self.p.cpu, 1)
        self.p.expire(5)
        self.assertTrue(self.p.blocked)
        self.clock = 5.2
        self.p.expire(self.clock)
        self.assertFalse(self.p.blocked)
        self.assertIsNone(self.p.cpu)
        self.p.sample(0.1)
        self.assertEqual(self.p.cpu, 0.1)

    def test_orca_cpu(self):
        for value in ('0', '0.85', '1'):
            self.assertEqual(reported_cpu('JSON {"cpu_utilization":' + value + '}'), float(value))
        for value in ('true', '"0.5"', '-1', '1.01', 'NaN', 'null'):
            self.assertIsNone(reported_cpu('JSON {"cpu_utilization":' + value + '}'))
        for header in ('', 'JSON []', 'JSON {', 'JSON {"rps_fractional":1}', 'TEXT cpu_utilization=1'):
            self.assertIsNone(reported_cpu(header))


if __name__ == "__main__":
    unittest.main()
