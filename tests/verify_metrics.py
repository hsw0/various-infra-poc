"""Exercise the adaptive RLS with mock PodMetrics served by the Kubernetes aggregation layer."""
from contextlib import ExitStack
import logging
from pathlib import Path
import ssl
import sys

from cryptography.hazmat.primitives import serialization
import httpx2

from .verify import GATEWAY_CA, KEYS, eventually, start_experiment, start_origin, token

METRICS = "/apis/metrics.k8s.io/v1beta1/namespaces/mock-metrics/pods"


def api_client(stack):
    # Receive a short-lived CPU reader token via stdin. No Gateway credentials are mounted.
    bearer = sys.stdin.readline().strip()
    assert bearer
    tls = ssl.create_default_context(cafile=str(KEYS / "api.crt"))
    return stack.enter_context(httpx2.Client(
        base_url="https://kubernetes.default.svc",
        headers={"Authorization": "Bearer " + bearer}, verify=tls, trust_env=False, timeout=2))


def verify():
    with ExitStack() as stack:
        reader = api_client(stack)
        pods = reader.get("/api/v1/namespaces/mock-metrics/pods", params={
            "labelSelector": "app.kubernetes.io/name=shedding-origin",
        }).raise_for_status().json()["items"]
        origins = {p["metadata"]["labels"]["app.kubernetes.io/instance"]: p["metadata"]
                   for p in pods if not p["metadata"].get("deletionTimestamp")}
        assert set(origins) == {"origin-a", "origin-b"}
        metrics = reader.get(METRICS).raise_for_status().json()
        assert {m["metadata"]["name"]: m["metadata"]["uid"] for m in metrics["items"]} == {
            pod["name"]: pod["uid"] for pod in origins.values()
        }

        # Select a scenario without granting write access to the Metrics API.
        load = Path("/metrics/load")
        stack.callback(load.unlink, missing_ok=True)

        def scenario(mode):
            pending = load.with_suffix(".tmp")
            pending.write_text(mode)
            pending.replace(load)

        assert reader.patch(METRICS + "/" + origins["origin-a"]["name"], json={},
                            headers={"Content-Type": "application/merge-patch+json"}).status_code == 403
        start_origin(stack)
        _, snapshot = start_experiment(stack, "pod-cpu")
        key = serialization.load_pem_private_key((KEYS / "jwt.pem").read_bytes(), password=None)
        client = stack.enter_context(httpx2.Client(
            base_url="https://load.poc.localhost", trust_env=False,
            verify=ssl.create_default_context(cafile=GATEWAY_CA),
            headers={"Authorization": "Bearer " + token(key, "flash")}))

        def status():
            return client.get("/ingest").status_code

        # The first gateway request starts the collector. Publish the single
        # reading first so a slow origin cannot seed the moving average with 0.
        scenario("frozen")  # 90% weighted, 85% unweighted
        eventually(lambda: status() == 200, 20)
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
