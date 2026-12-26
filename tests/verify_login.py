"""Exercise the OIDC code flow, reference RLS and shared-IP quota."""
from base64 import urlsafe_b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import ssl
import time

import httpx2

from .base_routes import BROWSER_ACCEPT, HTTPBUN_CLUSTER, assert_forwarded, assert_html, assert_problem
from .verify import GATEWAY_CA, eventually
from .verify_oidc import CALLBACK, HEADLAMP_BINDING, ISSUER, OIDC, LoginPage, assert_headlamp_view, password_login

APP = "https://app.poc.localhost:8443"
ASPIRE = "https://aspire.poc.localhost:8443"
HEADLAMP = "https://headlamp.poc.localhost:8443"
AUTH_PREFIX = "__Host-GatewayAuth-"


def browser(ctx):
    def local_only(request):
        url = request.url
        hosts = {"app.poc.localhost", "sso.poc.localhost", "aspire.poc.localhost", "headlamp.poc.localhost"}
        # Headlamp ends the code flow with a relative redirect on the mapped HTTPS listener.
        completion = url.host == "headlamp.poc.localhost" and url.path == "/auth" and url.port is None
        if url.scheme != "https" or url.host not in hosts or (url.port != 8443 and not completion):
            raise AssertionError(f"unexpected OIDC destination: {url.host}:{url.port}")
        # Inside this cluster, the host's published port maps to 443.
        request.url = url.copy_with(port=443)
    return httpx2.Client(base_url=APP, verify=ctx, follow_redirects=True, trust_env=False,
                         event_hooks={"request": [local_only]}, timeout=12)


def demo_login(client, page, user):
    link = LoginPage(page).demo
    assert link
    picker = client.get(page.url.copy_with(port=8443).join(link))
    assert picker.url.path == "/mockidp/authorize" and picker.status_code == 200, picker.status_code
    assert picker.url.params["client_id"] == "world-broker"
    assert picker.url.params["code_challenge_method"] == "S256"
    select = picker.url.copy_with(port=8443, path="/mockidp/select/" + user)
    return client.post(select, content=b"")


def verify_dashboard(ctx):
    with browser(ctx) as client:
        page = client.get(ASPIRE + "/structuredlogs")
        # Aspire uses pushed authorization requests when Keycloak advertises PAR.
        auth = next((r.url for r in [*page.history, page] if r.url.path.endswith("/openid-connect/auth")), None)
        assert auth is not None, f"Aspire did not redirect to Keycloak (HTTP {page.status_code})"
        assert auth.host == "sso.poc.localhost" and auth.params["client_id"] == "aspire-dashboard"
        if "request_uri" not in auth.params:
            assert auth.params["redirect_uri"] == ASPIRE + "/"
            assert auth.params["response_mode"] == "form_post"
        form = LoginPage(demo_login(client, page, "alice"))
        assert form.action == ASPIRE + "/"
        assert form.fields["code"] and form.fields["state"]
        result = client.post(ASPIRE + "/", data=form.fields, follow_redirects=False)
        assert result.status_code == 302 and result.headers["location"] == "/structuredlogs"
        assert any(c.secure and c.name.startswith(".Aspire.Dashboard.Auth.") for c in client.cookies.jar)
        assert client.get(ASPIRE + "/traces", follow_redirects=False).status_code == 200


def verify_headlamp(ctx):
    cluster = HEADLAMP + "/clusters/main"
    forged = {"proxy-identity-subject": "admin", "proxy-identity-id-token": "forged",
              "X-Forwarded-User": "admin", "X-Forwarded-Id-Token": "forged",
              "Authorization": "Bearer forged"}
    for user in ("alice", "bob"):
        with browser(ctx) as client:
            home = client.get(HEADLAMP + "/", follow_redirects=False)
            assert home.status_code == 200 and not home.history
            page = client.get(HEADLAMP + "/oidc?cluster=main", headers=forged)
            assert page.url.host == "sso.poc.localhost" and page.url.path == "/realms/world/protocol/openid-connect/auth"
            assert page.url.params["client_id"] == "kubernetes"
            assert page.url.params["redirect_uri"] == HEADLAMP + "/oidc-callback"
            assert page.url.params["code_challenge_method"] == "S256"
            ui = demo_login(client, page, user)
            assert ui.url.host == "headlamp.poc.localhost" and ui.status_code == 200, ui.status_code
            assert ui.url.path == "/auth" and ui.url.params["cluster"] == "main"
            assert not any(cookie.name.startswith("__Host-Headlamp-") for cookie in client.cookies.jar)
            routes = client.get(cluster + "/apis/gateway.networking.k8s.io/v1/namespaces/poc-gateway/httproutes",
                                headers=forged)
            assert routes.status_code == 200, routes.status_code
            assert any(r["metadata"]["name"] == "headlamp" for r in routes.json()["items"])
            for resource, kind in (("nodes", "NodeList"), ("events", "EventList")):
                response = client.get(f"{cluster}/api/v1/{resource}?limit=1")
                assert response.status_code == 200, (user, resource, response.status_code)
                assert response.json()["kind"] == kind
            binding = client.get(cluster + "/" + HEADLAMP_BINDING)
            assert binding.status_code == 200, binding.status_code
            assert_headlamp_view(binding.json())

            encoded = urlsafe_b64encode(ui.url.params["cluster"].encode()).decode().rstrip("=")
            path = f"/encoded-clusters/{encoded}"
            logout = client.post(HEADLAMP + path + "/oidc-logout", json={}, headers={"Accept": "application/json"})
            assert logout.status_code == 200, logout.status_code
            landing = client.get(httpx2.URL(HEADLAMP).join(logout.json()["redirectURL"]))
            assert landing.status_code == 200, landing.status_code
            assert any(r.url.path == "/realms/world/protocol/openid-connect/logout" for r in landing.history)
            assert landing.url.host == "headlamp.poc.localhost" and landing.url.path == path + "/login"
    print("Headlamp: Alice and Bob listed nodes, events and routes, then signed out", flush=True)


def verify_callback(ctx):
    with httpx2.Client(base_url="https://app.poc.localhost", verify=ctx, trust_env=False) as client:
        # A direct HTTPS request has no published port in its authority.
        start = client.get("/profile", headers={"X-Forwarded-Proto": "http"})
        assert start.status_code == 302
        assert httpx2.URL(start.headers["location"]).params["redirect_uri"] == "https://app.poc.localhost" + CALLBACK
        assert client.get(CALLBACK).status_code == 401
        assert client.get(CALLBACK + "/extra").status_code == 404


def login(client, user, path):
    page = client.get(path)
    assert page.status_code == 200 and page.url.host == "sso.poc.localhost" and page.url.path == "/realms/world/protocol/openid-connect/auth", page.status_code
    assert page.url.params["redirect_uri"] == APP + CALLBACK
    assert page.url.params["client_id"] == "shedding-client"
    for base in ("OauthNonce-app", "CodeVerifier-app"):
        assert any(c.name.startswith(base) and c.path == CALLBACK for c in client.cookies.jar), base
    if user in ("alice", "bob", "seojin.yun"):
        response = demo_login(client, page, user)
    else:
        response = password_login(client, page, user, "/run/secrets/tests/demo-accounts")
    assert any(r.url.path == CALLBACK and "code" in r.url.params for r in response.history)
    assert response.status_code == 200 and response.url.path == path, response.status_code
    session = {c.name.removeprefix(AUTH_PREFIX): c for c in client.cookies.jar if c.name.startswith(AUTH_PREFIX)}
    assert {"AccessToken", "IdToken", "HMAC", "Expires"} <= session.keys()
    for name, cookie in session.items():
        assert cookie.secure and cookie.path == "/" and not cookie.domain_specified, name
    return user, response


def verify_profile(subject, response, expected_cookies=()):
    assert response.status_code == 200, response.status_code
    assert response.headers["cache-control"] == "no-store"
    headers = {k.lower(): v for k, v in response.json()["headers"].items()}
    assert_forwarded(headers, response.request.headers["host"])
    assert headers["proxy-identity-subject"] == subject
    assert headers["proxy-identity-tenant"] == "tenant-" + subject
    assert headers["proxy-identity-id-token"].count(".") == 2
    assert "proxy-identity-extra" not in headers
    sent = response.request.headers["cookie"]
    assert all(AUTH_PREFIX + name + "=" in sent for name in ("IdToken", "AccessToken"))
    if expected_cookies:
        assert sorted(headers["cookie"].split("; ")) == sorted(expected_cookies)
    else:
        assert "cookie" not in headers
    return headers


def verify_shared_bulkhead(ctx, app):
    paths = ("/ingest", "/profile")
    with httpx2.Client(base_url="https://httpbun.poc.localhost", verify=ctx, trust_env=False) as origin:
        def saturated():
            name = f"cluster.{HTTPBUN_CLUSTER}.upstream_rq_active"
            stats = origin.get("http://gateway.poc-gateway.svc.cluster.local:19001/stats", params={"filter": f"^{name}$"})
            return stats.text.strip() == f"{name}: 64"

        # Stagger TLS handshakes. Only the direct HTTPbun host fills the shared pool.
        with ThreadPoolExecutor(max_workers=96) as pool:
            requests = []
            for group in range(6):
                if group:
                    time.sleep(0.05)
                requests.extend(pool.submit(origin.get, "/delay/2") for _ in range(16))
            eventually(saturated, 2, interval=0.02)
            probes = [app.get(path, follow_redirects=False) for path in paths]
            responses = [request.result() for request in requests]
        rejected = [r for r in responses if r.status_code == 503]
        assert rejected and any(r.status_code == 200 for r in responses)
        assert all(r.status_code in (200, 503) for r in responses)
        for response in rejected + probes:
            assert_problem(response, 503)
            assert "UO" in response.json()["envoy"]["response_flags"]
        assert origin.get("/get").status_code == 200
        for path in paths:
            assert app.get(path, follow_redirects=False).status_code == 200
        print(f"HTTPbun: {len(rejected)}/96 rejected, authenticated /ingest and /profile 503 UO then 200", flush=True)


def verify_static(client, admin):
    def accepted():
        name = f"cluster.{HTTPBUN_CLUSTER}.ratelimit.ok"
        stats = admin.get("http://gateway.poc-gateway.svc.cluster.local:19001/stats", params={"filter": name}).text
        return int(stats.split(":")[-1]) if stats.strip() else 0

    before = accepted()
    invalid = {"Cookie": AUTH_PREFIX + "IdToken=bad.token.signature"}
    for path, status in (("/robots.txt", 200), ("/favicon.ico", 404), ("/static/site.css", 404)):
        response = client.get(path, headers=invalid, follow_redirects=False)
        assert response.status_code == status, path
        assert response.headers["content-type"].startswith("text/plain")
    for path in ("/robots.txt/extra", "/favicon.ico/extra", "/static-other"):
        response = client.get(path, follow_redirects=False)
        assert_problem(response, 404)
    assert accepted() == before + 3


def verify_quota(stack, ctx, other):
    anonymous = stack.enter_context(browser(ctx))
    team = []
    for index, member in enumerate(("minji.kim", "daniel.cho", "hana.lee", "jisoo.han")):
        session = stack.enter_context(browser(ctx))
        # Split callbacks across both routes to stay below their existing 3/s tenant quotas.
        login(session, member, "/profile" if index < 2 else "/ingest")
        team.append(session)

    def check(session, expected, headers=None):
        response = session.get("/quota", headers=headers, follow_redirects=False)
        assert response.status_code == expected, (expected, response.status_code)
        if expected == 429:
            assert_problem(response, 429)
            assert response.headers["retry-after"] == "1"

    forged = {"proxy-identity-tenant": "other", "proxy-identity-subject": "other"}
    invalid = {"Cookie": AUTH_PREFIX + "IdToken=bad.token.signature"}
    time.sleep(1.05 - time.time() % 1)
    check(anonymous, 302, invalid)
    for _ in range(3):
        check(team[0], 200)
    check(team[0], 429, forged)
    # Only accepted requests consumed IP slots. The remaining two go to guests.
    check(anonymous, 200)
    check(anonymous, 200)
    check(anonymous, 429, forged)
    for session in team[1:3]:
        for _ in range(3):
            check(session, 200)
    check(team[3], 200)
    check(team[3], 429)  # The team has used ten slots, this member only one.
    check(other, 200)
    time.sleep(1.05 - time.time() % 1)
    check(anonymous, 200)
    check(team[0], 200)
    print("Shared IP: guest 5/s, tenant 10/s, subject 3/s, no charge on rejection", flush=True)


def verify_sso_routes(client):
    origin = "https://sso.poc.localhost:8443"
    for method, path in (
        ("GET", "/admin/"),
        ("GET", "/realms/master/.well-known/openid-configuration"),
        ("GET", "/mockidp/jwks"),
        ("POST", "/mockidp/token"),
        ("POST", "/mockidp/authorize"),
    ):
        response = client.request(method, origin + path, follow_redirects=False)
        assert response.status_code == 404, (method, path, response.status_code)
    print("Public SSO keeps the admin console and internal mock endpoints separate", flush=True)


def verify_login():
    ctx = ssl.create_default_context(cafile=GATEWAY_CA)
    with ExitStack() as stack:
        a = stack.enter_context(browser(ctx))
        rls_admin = stack.enter_context(httpx2.Client(base_url="http://rls.envoygateway-system.svc.cluster.local", trust_env=False, timeout=2))
        def ready():
            healthy = rls_admin.get("http://gateway.poc-gateway.svc.cluster.local:19001/stats?filter=ratelimit_cluster.membership_healthy").text
            if "ratelimit_cluster.membership_healthy: 1" not in healthy:
                return None
            config = rls_admin.get("/rlconfig").text
            if "poc-gateway/example/https.httproute/poc-gateway/app-ingest/" in config:
                discovery = a.get(ISSUER + "/.well-known/openid-configuration")
                if discovery.status_code == 200:
                    return discovery.json()
        metadata = eventually(ready, 35)
        assert metadata["issuer"] == ISSUER and metadata["authorization_endpoint"] == OIDC + "/auth"
        assert metadata["token_endpoint"] == OIDC + "/token" and metadata["jwks_uri"] == OIDC + "/certs"
        verify_sso_routes(a)
        verify_callback(ctx)
        verify_dashboard(ctx)
        verify_headlamp(ctx)
        verify_static(a, rls_admin)
        # The contractor has no Employee membership and the gateway client has no signin role.
        with browser(ctx) as contractor:
            login(contractor, "seojin.yun", "/ingest")
        alice, _ = login(a, "alice", "/ingest")
        b = stack.enter_context(browser(ctx))
        bob, profile = login(b, "bob", "/profile")
        verify_profile(bob, profile)
        verify_shared_bulkhead(ctx, a)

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
            "proxy-identity-id-token": "forged",
            "proxy-identity-extra": "forged",
            "proxy-identity-subject": "forged",
            "proxy-identity-tenant": "forged",
            "authorization": "Bearer forged",
            "proxy-authorization": "Basic forged",
        }
        a.cookies.set("theme", "dark", domain="app.poc.localhost")
        a.cookies.set("prefs", "a=b", domain="app.poc.localhost")
        a.cookies.set("IdToken-display", "compact", domain="app.poc.localhost")
        for name in (AUTH_PREFIX + "Extra", AUTH_PREFIX + "IdToken_1"):
            a.cookies.set(name, "unused", domain="app.poc.localhost")
        echoed = verify_profile(alice, a.get("/profile", headers=forged, follow_redirects=False),
                                expected_cookies=("theme=dark", "prefs=a=b", "IdToken-display=compact"))
        assert echoed["authorization"] == forged["authorization"]
        assert echoed["proxy-authorization"] == forged["proxy-authorization"]
        time.sleep(1.05 - time.time() % 1)
        assert a.get("/ingest", follow_redirects=False).status_code == 200
        print("OIDC: A /ingest 200,200,200,429 then 200 next second; B /ingest and both /profile 200", flush=True)
        verify_quota(stack, ctx, a)


if __name__ == "__main__":
    verify_login()
