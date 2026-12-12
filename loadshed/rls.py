"""Adaptive Envoy v3 RateLimitService driven by backend ORCA reports."""
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
import logging
import json
import threading
import time

import grpc
from envoy.config.core.v3.base_pb2 import HeaderValue
from envoy.service.ratelimit.v3 import rls_pb2 as rls
from envoy.service.ratelimit.v3 import rls_pb2_grpc as rpc


def reported_cpu(header):
    if not header.startswith("JSON "):
        return None
    try:
        report = json.loads(header[5:])
    except (ValueError, RecursionError):
        return None
    value = report.get("cpu_utilization") if isinstance(report, dict) else None
    if type(value) in (int, float) and 0 <= value <= 1:
        return value
    return None


class Policy:
    def __init__(self, window=60, now=time.monotonic):
        self.window = window
        self.now = now
        self.start = now()
        self.buckets = deque()
        self.blocked = set()
        self.cpu = None
        self.last_report = None
        self.last_sample = None
        self.widen_at = 0
        self.next_count = 1

    def trim(self, sec):
        while self.buckets and self.buckets[0][0] <= sec - 2 * self.window:
            self.buckets.popleft()

    def record(self, key, requests=0, received=0):
        sec = int(self.now())
        self.trim(sec)
        if not self.buckets or self.buckets[-1][0] != sec:
            self.buckets.append((sec, Counter(), Counter()))
        _, counts, sizes = self.buckets[-1]
        counts[key] += requests
        sizes[key] += received

    def candidates(self, now):
        sec = int(now)
        self.trim(sec)
        current = [Counter(), Counter()]
        previous = [Counter(), Counter()]
        for t, counts, sizes in self.buckets:
            dest = current if t > sec - self.window else previous
            dest[0].update(counts)
            dest[1].update(sizes)
        keys = current[0].keys() - self.blocked

        def rank(metrics, candidates):
            # Compare shares of positive absolute changes within each metric.
            # This avoids comparing bytes numerically with request counts.
            totals = [sum(m[k] for k in candidates) or 1 for m in metrics]
            def order(k):
                a, b = (m[k] / total for m, total in zip(metrics, totals))
                return (-max(a, b), -(a + b), k)
            return sorted(candidates, key=order)

        growing = set()
        first = []
        if now - self.start >= 2 * self.window:
            delta = [c - p for c, p in zip(current, previous)]
            growing = {k for k in keys if any(d[k] > 0 for d in delta)}
            first = rank(delta, growing)
        return first + rank(current, keys - growing)

    def expire(self, now):
        if self.last_report is not None and now - self.last_report >= 5:
            self.cpu = self.last_report = self.last_sample = None
            self.blocked.clear()
            self.next_count, self.widen_at = 1, 0

    def sample(self, utilization):
        now = self.now()
        self.expire(now)
        self.last_report = now
        if self.last_sample is not None and now - self.last_sample < 1:
            return
        self.last_sample = now
        self.cpu = utilization if self.cpu is None else 0.65 * self.cpu + 0.35 * utilization
        if self.cpu < 0.65:
            if self.blocked:
                logging.info("release at cpu=%.3f", self.cpu)
            self.blocked.clear()
            self.next_count, self.widen_at = 1, 0
        elif self.cpu > 0.85 and now >= self.widen_at:
            additions = self.candidates(now)[:self.next_count]
            if additions:
                if self.blocked:
                    self.next_count *= 2
                self.blocked.update(additions)
                self.widen_at = now + 7
                logging.info("shed %s at cpu=%.3f", additions, self.cpu)


class RateLimiter(rpc.RateLimitServiceServicer):
    def __init__(self, window=60):
        self.policy = Policy(window)
        self.lock = threading.Lock()

    def ShouldRateLimit(self, request, context):
        if request.domain not in ("poc/example/load", "poc/example/http") or len(request.descriptors) != 1:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "unexpected domain or descriptors")
        d = request.descriptors[0]
        fields = [(entry.key, entry.value) for entry in d.entries]
        completion = d.HasField("hits_addend")
        if len(fields) not in (2, 3) or (len(fields) == 3 and (not completion or fields[2][0] != "orca")):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "unexpected descriptor entries")
        route_key, route_value = fields[0]
        route = route_value.split("/")
        if (route_key != route_value or len(route) < 4 or route[:2] != ["httproute", "poc"]
                or fields[1][0] != "rule-0-match-0"):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "unexpected EG route or selector")
        key = (route[2], fields[1][1])
        with self.lock:
            if completion:
                self.policy.record(key, received=d.hits_addend.value)
                if len(fields) == 3:
                    cpu = reported_cpu(fields[2][1])
                    if cpu is not None:
                        self.policy.sample(cpu)
                reject = False
            else:
                self.policy.expire(self.policy.now())
                self.policy.record(key, requests=1)
                reject = key in self.policy.blocked
        code = rls.RateLimitResponse.OVER_LIMIT if reject else rls.RateLimitResponse.OK
        return rls.RateLimitResponse(
            overall_code=code,
            statuses=[rls.RateLimitResponse.DescriptorStatus(code=code)],
            response_headers_to_add=[HeaderValue(key="retry-after", value="2")] if reject else [],
        )


def start_rls(service):
    server = grpc.server(ThreadPoolExecutor(max_workers=4))
    rpc.add_RateLimitServiceServicer_to_server(service, server)
    server.add_insecure_port("127.0.0.1:19182")
    server.start()
    return server


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    start_rls(RateLimiter()).wait_for_termination()
