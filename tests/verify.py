"""Exercise Envoy Gateway with kcp, Host Envoy, RLS and a local origin."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import logging
import os
from pathlib import Path
import signal
import ssl
import subprocess
import sys
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
import httpx2
import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from .base_routes import BROWSER_ACCEPT, active_config, assert_html, assert_problem, verify_base_routes

KEYS = Path("/run/secrets")
GATEWAY_CA = "/run/gateway-ca/ca.pem"
ISSUER = "https://id.example.test"
AUDIENCE = "shedding-api"


def b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def token(key, tenant=None, **extra):
    payload = {"iss": ISSUER, "aud": AUDIENCE, "sub": "user", "exp": int(time.time()) + 600}
    if tenant is not None:
        payload["tenant_id"] = tenant
    payload.update(extra)
    signing_input = ".".join(b64(json.dumps(v).encode()) for v in (
        {"alg": "RS256", "kid": "demo"}, payload)).encode()
    return signing_input.decode() + "." + b64(key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256()))


async def echo(request):
    await request.body()
    if request.url.path == "/ingest/upstream-429":
        return PlainTextResponse("Origin limit", status_code=429,
                                 headers={"x-origin": "poc", "retry-after": "17", "vary": "Origin"})
    return PlainTextResponse("OK", headers={"x-origin": "poc"})


def cpu_work(request):
    # A synchronous endpoint runs off the event loop so cheap requests still complete.
    end = time.monotonic() + 9
    while time.monotonic() < end:
        sum(range(2000))
    return PlainTextResponse("OK")


class OriginLoadReport(BaseHTTPMiddleware):
    """Report this one-worker origin's CPU (one core) and completed requests/s."""
    def __init__(self, app):
        super().__init__(app)
        self.wall = time.monotonic()
        self.process = time.process_time()
        self.completed = 0
        self.report = None

    async def dispatch(self, request, call_next):
        response = await call_next(request)
        self.completed += 1
        now = time.monotonic()
        elapsed = now - self.wall
        if elapsed >= 1:
            process = time.process_time()
            self.report = "JSON " + json.dumps({
                "cpu_utilization": min(1.0, (process - self.process) / elapsed),
                "rps_fractional": self.completed / elapsed,
            })
            self.wall, self.process, self.completed = now, process, 0
        if self.report and request.url.path != "/ingest/no-report":
            response.headers["endpoint-load-metrics"] = self.report
        return response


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


def start_process(stack, command, **kwargs):
    p = subprocess.Popen(command, start_new_session=True, **kwargs)
    def stop():
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGTERM)
            try:
                p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
    stack.callback(stop)
    return p


def start_experiment(stack, mode):
    transport = httpx2.HTTPTransport(uds="/metrics/rls.sock")
    admin = stack.enter_context(httpx2.Client(transport=transport, base_url="http://rls", timeout=2))
    eventually(lambda: admin.put("/" + mode).raise_for_status(), 20)

    def stop():
        admin.delete("/").raise_for_status()

    def snapshot():
        return admin.get("/").raise_for_status().json()

    cleanup = ExitStack()
    cleanup.callback(stop)
    stack.enter_context(cleanup)
    return cleanup.close, snapshot


def verify_httpbun_breaker(client):
    base = "https://httpbun.poc.localhost"
    # Saturate the upstream without relying on exact scheduling across Envoy workers.
    # Spread TLS handshakes over 250 ms while the one-second requests overlap.
    with ThreadPoolExecutor(max_workers=96) as pool:
        requests = []
        for group in range(6):
            if group:
                time.sleep(0.05)
            requests.extend(pool.submit(client.get, base + "/delay/1") for _ in range(16))
        responses = [request.result() for request in requests]
    rejected = [r for r in responses if r.status_code == 503]
    assert rejected and any(r.status_code == 200 for r in responses), [r.status_code for r in responses]
    assert all(r.status_code in (200, 503) for r in responses)
    for response in rejected:
        assert_problem(response, 503)
        assert "UO" in response.json()["envoy"]["response_flags"]
    assert client.get(base + "/get").status_code == 200
    print(f"HTTPbun: {len(rejected)}/{len(responses)} rejected with 503 UO, then /get 200", flush=True)


def verify_access_logs(scope):
    logs = scope["access_log"]
    assert [log["name"] for log in logs] == ["envoy.access_loggers.open_telemetry"]
    config = logs[0]["typed_config"]
    assert config["common_config"]["buffer_size_bytes"] == 65536
    assert "%REQ_WITHOUT_QUERY(:PATH)%" in config["body"]["string_value"]
    tags = {t["tag"]: t["value"] for t in config["custom_tags"]}
    assert len(tags) == len(config["custom_tags"]) == 33
    assert tags["envoy.request.id"] == "%REQ(X-REQUEST-ID)%"
    for header in ("x-client-request-id", "content-type", "accept", "accept-language",
                   "sec-fetch-mode", "sec-fetch-user", "sec-fetch-site", "origin"):
        assert tags[f"http.request.header.{header}"] == f"%REQ({header.upper()})%"
    for header in ("x-request-id", "content-type"):
        assert tags[f"http.response.header.{header}"] == f"%RESP({header.upper()})%"
    for header in ("idempotency-key", "cache-control", "via", "range", "repr-digest", "content-digest",
                   "if-match", "if-none-match", "if-modified-since", "if-unmodified-since"):
        assert tags[f"http.request.header.{header}"] == f'%CEL(request.headers["{header}"])%'
    for header in ("forwarded", "x-forwarded-for"):
        assert tags[f"http.request.header.{header}"] == f"%DYNAMIC_METADATA(access-log:{header})%"
    for header in ("cache-control", "etag", "via", "www-authenticate", "content-disposition",
                   "content-range", "server-timing"):
        assert tags[f"http.response.header.{header}"] == f'%CEL(response.headers["{header}"])%'
    for header in ("location", "content-location"):
        assert f're.capture(response.headers["{header}"], "^([^?#]*)' in tags[f"http.response.header.{header}"]
    if "http_filters" in scope:
        capture = next(f for f in scope["http_filters"] if f["name"] == "original-forwarding-headers")
        rules = capture["typed_config"]["request_rules"]
        assert rules == [
            {"header": f"proxy-private-original-{header}", "remove": True,
             "on_header_present": {"metadata_namespace": "access-log", "key": header}}
            for header in ("forwarded", "x-forwarded-for")
        ]
    assert tags["error.type"] == '%CEL(response.code >= 400 && response.code < 600 ? response.code_details : "")%'

    attrs = {a["key"]: a["value"]["string_value"] for a in config["attributes"]["values"]}
    assert tags.keys().isdisjoint(attrs)
    assert attrs["http.response.status_code"] == "%TYPED_CEL(response.code)%"
    assert attrs["url.path"] == "%CEL(request.url_path)%"
    assert {"http.request.method", "client.address", "server.address", "server.port",
            "network.peer.address", "network.local.port", "network.protocol.version",
            "network.transport", "network.type"} <= attrs.keys()
    assert not {"url.query", "url.full", "http.request.header.authorization",
                "http.request.header.cookie"} & attrs.keys()


def verify():
    key = serialization.load_pem_private_key((KEYS / "jwt.pem").read_bytes(), password=None)
    steady, flash = token(key, "steady"), token(key, "flash")
    with ExitStack() as stack:
        tls = ssl.create_default_context(cafile=GATEWAY_CA)
        client = stack.enter_context(httpx2.Client(base_url="https://load.poc.localhost",
                                                  verify=tls, trust_env=False, timeout=14))
        http_ingest = "http://load.poc.localhost/ingest"

        def request(path, bearer=None, headers=None, body=None):
            h = dict(headers or {})
            if bearer:
                h["Authorization"] = "Bearer " + bearer
            response = client.request("POST" if body is not None else "GET", path, content=body, headers=h)
            if response.status_code in (401, 403, 429, 503):
                assert_problem(response, response.status_code)
            return response.status_code, response.headers

        start_process(stack, [sys.executable, "-m", "tests.verify", "--origin"])
        stop, snapshot = start_experiment(stack, "orca")
        def ready():
            return client.get("http://127.0.0.1:19001/ready").status_code == 200 and request("/ingest", steady)[0] == 200
        eventually(ready, 40)
        verify_base_routes(tls)
        dump = client.get("http://127.0.0.1:19001/config_dump", params={"mask": "bootstrap.stats_sinks"})
        bootstrap = dump.raise_for_status().json()["configs"][0]["bootstrap"]
        assert any(s["name"] == "envoy.stat_sinks.open_telemetry" for s in bootstrap["stats_sinks"])
        runtime = client.get("http://127.0.0.1:19001/runtime").raise_for_status().json()["entries"]
        assert runtime["tracing.opentelemetry.min_flush_spans"]["final_value"] == "64"
        assert runtime["tracing.opentelemetry.flush_interval_ms"]["final_value"] == "1000"
        verify_httpbun_breaker(client)
        upstream = client.get("/ingest/upstream-429", headers={"Authorization": "Bearer " + steady,
                                                               "Accept": BROWSER_ACCEPT})
        assert upstream.status_code == 429 and upstream.text == "Origin limit"
        assert upstream.headers["content-type"].startswith("text/plain")
        assert upstream.headers["vary"] == "Origin"
        assert "cache-control" not in upstream.headers and "x-robots-tag" not in upstream.headers
        assert "x-content-type-options" not in upstream.headers
        assert upstream.headers["x-origin"] == "poc" and upstream.headers["retry-after"] == "17"
        # Starlette rejects PUT on this route. Preserve its 405 and Allow header.
        method_error = client.put("/ingest", headers={"Authorization": "Bearer " + steady})
        assert method_error.status_code == 405 and method_error.text == "Method Not Allowed"
        assert "GET" in method_error.headers["allow"]
        listeners = {item["name"]: item["active_state"]["listener"]
                     for item in active_config(client, "dynamic_listeners") if "active_state" in item}
        assert "udp-8443" not in listeners
        for protocol, port in (("TCP", 80), ("TCP", 443), ("UDP", 443), ("TCP", 8443)):
            name = f"{protocol.lower()}-{port}"
            verify_access_logs(listeners[name])
            address = listeners[name]["address"]["socket_address"]
            assert address["port_value"] == port and address.get("protocol", "TCP") == protocol, name
        for name in ("tcp-443", "udp-443"):
            chains = {c["name"]: c for c in listeners[name]["filter_chains"]}
            for section in ("https", "load"):
                chain = chains[f"poc/example/{section}"]
                if name == "tcp-443":
                    tls_config = chain["transport_socket"]["typed_config"]["common_tls_context"]
                    assert "h2" in tls_config["alpn_protocols"], section
                manager = next(f["typed_config"] for f in chain["filters"]
                               if f["name"] == "envoy.filters.network.http_connection_manager")
                verify_access_logs(manager)
                assert manager["tracing"]["provider"]["name"] == "envoy.tracers.opentelemetry"
                assert manager["tracing"]["overall_sampling"]["value"] == 100
                assert manager["tracing"]["random_sampling"]["value"] == 100
                assert manager["rds"]["route_config_name"] == chain["name"], name
                filters = manager["http_filters"]
                names = [f["name"] for f in filters]
                assert names[:2] == ["envoy.filters.http.header_to_metadata", "gateway-errors"]
                assert names.count("gateway-errors") == 1
                renderer = filters[1]["typed_config"]
                assert renderer["@type"].endswith(".ExtensionWithMatcher")
                lua = renderer["extension_config"]["typed_config"]
                assert "function envoy_on_response" in lua["default_source_code"]["inline_string"]
                assert lua["shared_vm_id"] == "gateway-errors"
                assert "HttpResponseLocalReplyMatchInput" in json.dumps(renderer["xds_matcher"])
                rls_name = "envoy.filters.http.ratelimit"
                assert names.count(rls_name) == 1 and names.index("envoy.filters.http.jwt_authn") < names.index(rls_name)
                config = filters[names.index(rls_name)]["typed_config"]
                grpc_service = config["rate_limit_service"]["grpc_service"]
                assert grpc_service["envoy_grpc"]["cluster_name"] == "ratelimit_cluster"
                assert config["status_on_error"]["code"] == "ServiceUnavailable"
                if section == "https":
                    continue
                orca = filters[names.index("envoy.filters.http.lua/0")]["typed_config"]
                assert orca["@type"].endswith(".Lua")
            print(f"{name}: one RLS cluster for load and https", flush=True)
        clusters = [item["cluster"] for item in active_config(client, "dynamic_active_clusters")]
        for route in ("ingest", "profile"):
            assert any(route in c["name"] and "client_side_weighted_round_robin" in
                       json.dumps(c.get("load_balancing_policy")) for c in clusters), route
        def seen(k):
            return sum(t["Requests"] for t in snapshot()["traffic"] if (t["Route"], t["Tenant"]) == k)
        # A successful upstream response alone cannot prove that a patch matched.
        assert seen(("ingest", "steady")) > 0
        assert request("/profile", steady)[0] == 200 and seen(("profile", "steady")) == 1
        def volume():
            return sum(t["Requests"] for t in snapshot()["traffic"])
        before = volume()
        wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        for case, invalid in {"missing": None, "bad signature": token(wrong_key, "flash"),
                              "expired": token(key, "flash", exp=1),
                              "wrong issuer": token(key, "flash", iss="https://other.example"),
                              "wrong audience": token(key, "flash", aud="other")}.items():
            status = request("/ingest", invalid)[0]
            print(f"JWT {case}: {status}", flush=True)
            assert status == (403 if case == "wrong audience" else 401)
        assert request("/ingest", token(key), {"proxy-identity-tenant": "steady"})[0] == 403
        assert volume() == before
        print("Missing claim with client header: 403; zero RLS checks for invalid requests", flush=True)
        def received_bytes():
            return sum(t["Bytes"] for t in snapshot()["traffic"]
                       if (t["Route"], t["Tenant"]) == ("ingest", "flash"))
        assert request("/ingest", flash, body=b"x" * 8192)[0] == 200
        eventually(lambda: received_bytes() == 8192, 2)
        assert request(http_ingest, flash, body=b"x" * 31)[0] == 200
        eventually(lambda: received_bytes() == 8192 + 31, 2)
        print("Shared completion counter: HTTPS 8192 bytes + HTTP 31 bytes", flush=True)
        def report_seen():
            code, headers = request("/ingest", steady)
            assert code == 200 and "endpoint-load-metrics" not in headers
            return snapshot()["cpu"] is not None
        eventually(report_seen, 4)
        assert request("/ingest/no-report", steady, {"endpoint-load-metrics": 'JSON {"cpu_utilization":1}'},
                       body=b"x" * 37)[0] == 200
        eventually(lambda: any(t["Bytes"] == 37 and t["Tenant"] == "steady" for t in snapshot()["traffic"]), 2)
        route_id = "httproute/poc/ingest/rule/0/match/0/load_poc_localhost"
        assert snapshot()["completion"] == [[route_id, route_id], ["rule-0-match-0", "steady"]]
        print("ORCA read from upstream response only; client header ignored", flush=True)
        # Place two equal traffic batches one window apart. At the hot sample the
        # larger steady tenant has zero growth, the smaller flash tenant has grown.
        time.sleep(10.3)
        for _ in range(22):
            assert request("/ingest", steady)[0] == 200
        time.sleep(10)
        for _ in range(22):
            assert request("/ingest", steady)[0] == 200
        for _ in range(7):
            assert request("/ingest", flash)[0] == 200
        with ThreadPoolExecutor(max_workers=1) as pool:
            busy = pool.submit(request, "/ingest/work", flash)
            def shedding():
                assert request("/profile", steady)[0] == 200
                return any(t["Blocked"] and (t["Route"], t["Tenant"]) == ("ingest", "flash")
                           for t in snapshot()["traffic"])
            eventually(shedding, 8.8, interval=1.05)
            # Same tenant via a different end user, with an untrusted header.
            code, headers = request("/ingest", token(key, "flash", sub="second-user"),
                                    {"proxy-identity-tenant": "steady"})
            assert code == 429 and headers["retry-after"] == "2" and "x-origin" not in headers
            assert request(http_ingest, flash)[0] == 429
            limited = client.get("/ingest", headers={"Authorization": "Bearer " + flash, "Accept": BROWSER_ACCEPT})
            assert_html(limited, 429)
            assert limited.headers["retry-after"] == "2" and "Too Many Requests" in limited.text
            assert request("/ingest", steady)[0] == 200
            assert request("/profile", flash)[0] == 200
            print("HOT: (ingest, flash) 429 Retry-After=2; (ingest, steady) and (profile, flash) 200", flush=True)
            assert busy.result()[0] == 200
        def recovered():
            assert request("/profile", steady)[0] == 200
            state = snapshot()
            return state["cpu"] is not None and state["cpu"] < 0.65 and not any(t["Blocked"] for t in state["traffic"])
        eventually(recovered, 6, interval=1.05)
        assert request("/ingest", flash)[0] == 200
        print("Recovered: (ingest, flash) 200", flush=True)
        stop()
        assert request("/ingest", steady)[0] == 503
        assert request("/ingest")[0] == 401
        print("Adaptive policy inactive: valid JWT 503; missing JWT 401", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--origin", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.origin:
        app = Starlette(middleware=[Middleware(OriginLoadReport)],
                        routes=[Route("/ingest/work", cpu_work),
                                Route("/{path:path}", echo, methods=["GET", "POST"])])
        uvicorn.run(app, host="127.0.0.1", port=19181, access_log=False, log_level="warning")
    else:
        logging.basicConfig(level=logging.INFO)
        verify()
