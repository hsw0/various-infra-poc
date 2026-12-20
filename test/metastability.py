"""Measure recovery under constant, bounded traffic against the local demo stack."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import math
import os
import ssl
import subprocess
import time

import httpx2

from poc_runtime import root, runtime
from recovery import check_running, stack_pods

POD_EXEC = [os.environ.get("CONTAINER_ENGINE", "./scripts/k8s/engine.py"), "exec", "-T"]
ROUTES = {
    "valkey": ("app.poc.localhost", "/quota"),
    "postgres": ("scim.poc.localhost", "/ws/c3c2b806-418b-4e41-8643-02427334327c/scim/v2/Users?count=1"),
    "control": ("httpbun.poc.localhost", "/get"),
}
PERIOD = 0.4
SAMPLES = 20
TRANSITION = 10


def execute(*args):
    return subprocess.check_output([*POD_EXEC, *args], cwd=root, text=True, timeout=15).strip()


def sql(query):
    return execute("postgres", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "scim", "-c", query)


def connections():
    row = sql("""SELECT count(*), count(*) FILTER (WHERE wait_event_type = 'Lock')
                 FROM pg_stat_activity WHERE datname = 'scim' AND usename = 'svc_scim'""")
    return tuple(map(int, row.split("|")))


def slow_db():
    # PostgreSQL releases this read barrier even if the test process disappears.
    sql("""BEGIN;
           SET LOCAL lock_timeout = '1s';
           SET LOCAL statement_timeout = '10s';
           LOCK TABLE scim.scim_users IN ACCESS EXCLUSIVE MODE;
           SELECT pg_sleep(8);
           ROLLBACK;""")


def request(client, name):
    host, path = ROUTES[name]
    start = time.monotonic()
    try:
        response = client.get(path, extensions={"sni_hostname": host})
        status = str(response.status_code)
        if name == "postgres" and status == "200" and "totalResults" not in response.json():
            raise RuntimeError("Unexpected SCIM response")
    except httpx2.TransportError as error:
        status = type(error).__name__
    return status, (time.monotonic() - start) * 1000


def p95(rows):
    return sorted(ms for _, ms in rows)[math.ceil(.95 * len(rows)) - 1]


def evaluate(label, rows, baseline=None, fault=None):
    print(label, flush=True)
    for name, series in rows.items():
        statuses = Counter(code for code, _ in series)
        latency = p95(series)
        print(f"  {name}: {dict(statuses)} p95={latency:.1f}ms", flush=True)
        if name == fault:
            if statuses["200"] == len(series) and latency < 500:
                raise RuntimeError(f"No visible effect on {name}")
        else:
            if statuses["200"] != len(series):
                raise RuntimeError(f"{name} failed during {label}")
            if baseline and latency > max(250, 3 * p95(baseline[name])):
                raise RuntimeError(f"{name} latency remains high during {label}")


def sample(pool, clients, fault=None):
    # Schedule by wall time so a blocked route cannot starve the control probes.
    futures = {name: [] for name in ROUTES}
    lock = pool.submit(slow_db) if fault == "postgres" else None
    remaining = TRANSITION if fault else 0
    start = time.monotonic()
    tick = 0
    while tick < SAMPLES or remaining:
        time.sleep(max(0, start + tick * PERIOD - time.monotonic()))
        # Keep probing during kubectl/psql startup. Count only probes sent after ROLLBACK.
        if tick >= SAMPLES and (lock is None or lock.done()):
            remaining -= 1
        for name, series in futures.items():
            series.append(pool.submit(request, clients[name], name))
        if fault and tick == 10:
            during = pool.submit(connections)
        tick += 1
    if lock is not None:
        lock.result()
    rows = {name: [f.result() for f in series] for name, series in futures.items()}
    if fault:
        total, waiting = during.result()
        print(f"  SCIM connections={total}, lock waiters={waiting}", flush=True)
        if fault == "postgres" and not waiting:
            raise RuntimeError("No SCIM query waited on the test lock")
    return rows


def main():
    ids = stack_pods()
    tls = ssl.create_default_context(cadata=runtime("gateway-ca").decode())
    with ExitStack() as stack, ThreadPoolExecutor(16) as pool:
        clients = {}
        # Pin the local listener and keep separate TLS pools for the three hosts.
        for name, (host, _) in ROUTES.items():
            clients[name] = stack.enter_context(httpx2.Client(
                base_url="https://127.0.0.1:8443", headers={"Host": host + ":8443"},
                verify=tls, trust_env=False, timeout=1.6))
        clients["postgres"].headers["Authorization"] = "Bearer " + runtime("scim-aws-token").decode().strip()
        baseline = sample(pool, clients)
        evaluate("Baseline", baseline)
        print("SCIM connections, waiters:", connections(), flush=True)
        for cycle in (1, 2):
            for fault in ("valkey", "postgres"):
                print(f"Cycle {cycle}, delaying {fault} for 8s", flush=True)
                if fault == "valkey":
                    pause = 'VALKEYCLI_AUTH=$(cat /valkey/fault) valkey-cli -h valkey.poc-gateway.svc.cluster.local -e --user fault CLIENT PAUSE 8000 ALL'
                    if execute("toolbox", "sh", "-ec", pause) != "OK":
                        raise RuntimeError("CLIENT PAUSE failed")
                rows = sample(pool, clients, fault)
                # Discard the first second for fault activation. Observe the
                # transition separately from the sustained recovery check.
                evaluate("During delay", {k: v[3:19] for k, v in rows.items()}, baseline, fault)
                print("  First 4s after delay:", dict(Counter(c for c, _ in rows[fault][-TRANSITION:])), flush=True)
                settled = sample(pool, clients)
                evaluate("After recovery", settled, baseline)
                total, waiting = connections()
                print(f"  SCIM connections={total}, lock waiters={waiting}", flush=True)
                if waiting or total > 5:
                    raise RuntimeError("SCIM connection pool did not settle")
    check_running(ids)
    print("All repeated delays recovered without a restart")


if __name__ == "__main__":
    main()
