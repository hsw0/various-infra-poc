"""Exercise the OIDC code flow with two local sessions."""
from contextlib import ExitStack
import secrets
import ssl

import httpx2

from .base_routes import verify_base_routes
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
        def ready():
            discovery = a.get(ISSUER + "/.well-known/openid-configuration")
            if discovery.status_code == 200:
                return discovery.json()
        metadata = eventually(ready, 35)
        assert metadata["issuer"] == ISSUER and metadata["authorization_endpoint"] == ISSUER + "/authorize"
        assert metadata["token_endpoint"] == ISSUER + "/token" and metadata["jwks_uri"] == ISSUER + "/jwks"
        verify_base_routes(ctx)
        alice, _ = login(a, "alice", "/ingest")
        forged = {
            "x-poc-sub": "forged",
            "x-shed-tenant": "forged",
            "authorization": "Bearer forged",
            "proxy-authorization": "Basic forged",
        }
        echoed = verify_profile(alice, a.get("/profile", headers=forged, follow_redirects=False))
        assert echoed["authorization"] == forged["authorization"]
        assert echoed["proxy-authorization"] == forged["proxy-authorization"]
        with browser(ctx) as b:
            bob, profile = login(b, "bob", "/profile")
            verify_profile(bob, profile)
            assert b.get("/ingest", follow_redirects=False).status_code == 200
        print("OIDC: /ingest and /profile 200 with verified sub and tenant_id", flush=True)


if __name__ == "__main__":
    verify_login()
