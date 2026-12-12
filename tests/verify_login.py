"""Exercise the OIDC code flow and the reference RLS with two local sessions."""
from contextlib import ExitStack
import secrets
import ssl
import time

import httpx2

from .base_routes import BROWSER_ACCEPT, assert_html, assert_problem, verify_base_routes
from .verify import KEYS, eventually

APP = "https://app.poc.localhost:8443"
ISSUER = "https://idp.poc.localhost:8443/poc"


def browser(ctx):
    def local_only(request):
        url = request.url
        if url.scheme != "https" or url.host not in {"app.poc.localhost", "idp.poc.localhost"} or url.port != 8443:
            raise AssertionError(f"unexpected OIDC destination: {url.host}:{url.port}")
        # Inside the gateway namespace, the host's published port maps to 443.
        request.url = url.copy_with(port=443)
    return httpx2.Client(base_url=APP, verify=ctx, follow_redirects=True, trust_env=False,
                         event_hooks={"request": [local_only]}, timeout=5)


def login(client, user, path):
    page = client.get(path)
    assert page.status_code == 200 and page.url.host == "idp.poc.localhost" and page.url.path == "/poc/authorize", page.status_code
    assert page.url.params["redirect_uri"] == APP + "/ingest/callback"
    assert page.url.params["client_id"] == "shedding-client"
    # A fresh subject keeps repeated runs independent of earlier Valkey counters.
    subject = user + "-" + secrets.token_hex(6)
    response = client.post(page.url.copy_with(port=8443), data={"username": subject})
    assert any(r.url.path == "/ingest/callback" and "code" in r.url.params for r in response.history)
    assert response.status_code == 200 and response.url.path == path, response.status_code
    return subject, response


def verify_profile(subject, response):
    assert response.status_code == 200, response.status_code
    assert response.headers["cache-control"] == "no-store"
    headers = {k.lower(): v for k, v in response.json()["headers"].items()}
    assert headers["x-poc-sub"] == subject
    assert headers["x-shed-tenant"] == "tenant-" + subject
    assert headers["x-poc-id-token"].count(".") == 2
    assert "IdToken-" in headers["cookie"] and "AccessToken-" in headers["cookie"]
    return headers


def verify_login():
    ctx = ssl.create_default_context(cafile=str(KEYS / "ca.pem"))
    with ExitStack() as stack:
        a = stack.enter_context(browser(ctx))
        rls_admin = stack.enter_context(httpx2.Client(base_url="http://rls.poc.svc.cluster.local:6070", trust_env=False, timeout=2))
        def ready():
            healthy = rls_admin.get("http://127.0.0.1:19001/stats?filter=ratelimit_cluster.membership_healthy").text
            if "ratelimit_cluster.membership_healthy: 1" not in healthy:
                return None
            config = rls_admin.get("/rlconfig").text
            if "poc/example/https.httproute/poc/app-ingest/" in config:
                discovery = a.get(ISSUER + "/.well-known/openid-configuration")
                if discovery.status_code == 200:
                    return discovery.json()
        metadata = eventually(ready, 35)
        assert metadata["issuer"] == ISSUER and metadata["authorization_endpoint"] == ISSUER + "/authorize"
        assert metadata["token_endpoint"] == ISSUER + "/token" and metadata["jwks_uri"] == ISSUER + "/jwks"
        verify_base_routes(ctx)
        alice, _ = login(a, "alice", "/ingest")
        b = stack.enter_context(browser(ctx))
        bob, profile = login(b, "bob", "/profile")
        verify_profile(bob, profile)

        # Start a fresh wall-clock second after both OIDC flows have finished.
        time.sleep(1.05 - time.time() % 1)
        for _ in range(3):
            assert a.get("/ingest", follow_redirects=False).status_code == 200
        for accept, check in (("application/problem+json", assert_problem), (BROWSER_ACCEPT, assert_html)):
            limited = a.get("/ingest", headers={"Accept": accept}, follow_redirects=False)
            check(limited, 429)
            assert limited.headers["retry-after"] == "1"
        assert b.get("/ingest", follow_redirects=False).status_code == 200
        forged = {
            "x-poc-sub": "forged",
            "x-shed-tenant": "forged",
            "authorization": "Bearer forged",
            "proxy-authorization": "Basic forged",
        }
        echoed = verify_profile(alice, a.get("/profile", headers=forged, follow_redirects=False))
        assert echoed["authorization"] == forged["authorization"]
        assert echoed["proxy-authorization"] == forged["proxy-authorization"]
        time.sleep(1.05 - time.time() % 1)
        assert a.get("/ingest", follow_redirects=False).status_code == 200
        print("OIDC: A /ingest 200,200,200,429 then 200 next second; B /ingest and both /profile 200", flush=True)


if __name__ == "__main__":
    verify_login()
