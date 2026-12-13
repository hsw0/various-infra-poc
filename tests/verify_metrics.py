"""Exercise the adaptive RLS with mock PodMetrics served by kcp."""
from contextlib import ExitStack
import logging
import os
from pathlib import Path
import ssl
import sys
import time

from cryptography.hazmat.primitives import serialization
import httpx2

from .verify import GATEWAY_CA, KEYS, eventually, start_process, start_experiment, token

METRICS = "/apis/metrics.k8s.io/v1beta1/namespaces/poc/pods"


def kcp(stack):
    bearer = (KEYS / "cpu-reader.token").read_text().strip()
    tls = ssl.create_default_context(cafile=str(KEYS / "kcp.crt"))
    return stack.enter_context(httpx2.Client(
        base_url="https://kcp.poc.svc.cluster.local/clusters/root:gateway",
        headers={"Authorization": "Bearer " + bearer}, verify=tls, trust_env=False, timeout=2))


def verify():
    with ExitStack() as stack:
        reader = kcp(stack)
        # kcp's generated serving certificate has a localhost SAN.
        sni = {"sni_hostname": "localhost"}

        # Select a scenario without granting write access to the Metrics API.
        load = Path("/metrics/load")
        stack.callback(load.unlink, missing_ok=True)

        def scenario(mode):
            pending = load.with_suffix(".tmp")
            pending.write_text(mode)
            if mode == "frozen":
                # PodMetrics timestamps have second precision. Use a later stamp
                # than the last idle sample so the collector can accept this one.
                next_second = (time.time_ns() // 1_000_000_000 + 1) * 1_000_000_000
                os.utime(pending, ns=(next_second, next_second))
            pending.replace(load)

        assert reader.patch(METRICS + "/origin-a", extensions=sni, json={},
                            headers={"Content-Type": "application/merge-patch+json"}).status_code == 403
        start_process(stack, [sys.executable, "-m", "tests.verify", "--origin"])
        _, snapshot = start_experiment(stack, "pod-cpu")
        key = serialization.load_pem_private_key((KEYS / "jwt.pem").read_bytes(), password=None)
        client = stack.enter_context(httpx2.Client(
            base_url="https://load.poc.localhost", trust_env=False,
            verify=ssl.create_default_context(cafile=GATEWAY_CA),
            headers={"Authorization": "Bearer " + token(key, "flash")}))

        def status():
            return client.get("/ingest").status_code

        eventually(lambda: status() == 200, 20)
        scenario("frozen")  # 90% weighted, 85% unweighted
        eventually(lambda: status() == 429, 4)
        assert client.get("/profile").status_code == 200
        assert client.get("/ingest", headers={"Authorization": "Bearer " + token(key, "steady")}).status_code == 200
        print("Pod CPU 90%: (ingest, flash) 429, other keys 200", flush=True)
        # Neither repeated reads nor ORCA completion reports may extend this block.
        eventually(lambda: status() == 200, 7)
        assert snapshot()["cpu"] is None
        print("Expired PodMetrics: (ingest, flash) 200", flush=True)
        scenario("full")
        eventually(lambda: status() == 429, 4)
        load.unlink()
        def cooled():
            cpu = snapshot()["cpu"]
            return cpu is not None and cpu < 1
        eventually(cooled, 3)
        assert status() == 429
        eventually(lambda: status() == 200, 3)
        print("Recovered Pod CPU: (ingest, flash) 200", flush=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    verify()
