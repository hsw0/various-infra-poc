"""Run inside toolbox. Keep codes and tokens out of logs, files and command arguments."""
import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import secrets
import ssl
import time
from urllib.parse import parse_qs, urlsplit

import httpx2

ISSUER = "https://sso.poc.localhost:8443/realms/world"
OIDC = ISSUER + "/protocol/openid-connect"
CALLBACK = "/.proxy/oauth2/callback"
BINDINGS = "apis/rbac.authorization.k8s.io/v1/clusterrolebindings/"
HEADLAMP_BINDING = BINDINGS + "keycloak-headlamp-admin"


def assert_headlamp_admin(binding):
    rbac = "rbac.authorization.k8s.io"
    assert binding["roleRef"] == {"apiGroup": rbac, "kind": "ClusterRole", "name": "cluster-admin"}
    assert binding["subjects"] == [{"apiGroup": rbac, "kind": "User", "name": "keycloak:bob"}]


class LoginPage(HTMLParser):
    def __init__(self, response):
        super().__init__()
        assert response.status_code == 200, response.status_code
        assert response.url.host == "sso.poc.localhost"
        self.demo = self.action = None
        self.fields = {}
        self.feed(response.text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and attrs.get("method", "").lower() == "post":
            self.action = attrs["action"]
        if tag == "a" and "/broker/demo/login" in attrs.get("href", ""):
            self.demo = attrs["href"]
        if tag == "input" and attrs.get("type", "").lower() == "hidden" and "name" in attrs:
            self.fields[attrs["name"]] = attrs.get("value", "")


def password_login(browser, page, user, accounts, *, follow_redirects=True):
    email = user + "@example.org"
    password = dict(line.split() for line in Path(accounts).read_text().splitlines())[email]
    form = LoginPage(page)
    step = browser.post(form.action, data={**form.fields, "username": email})
    form = LoginPage(step)
    return browser.post(form.action, data={**form.fields, "password": password},
                        follow_redirects=follow_redirects)


def login(user, client="kubernetes"):
    ctx = ssl.create_default_context(cafile="/resources/ca.pem")
    app = client == "shedding-client"
    redirect = ("https://app.poc.localhost:8443" if app else "https://headlamp.poc.localhost:8443") + CALLBACK
    secret = Path("/var/lib/poc/credentials", "client-oidc" if app else "headlamp-oidc").read_text()
    state = secrets.token_urlsafe()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")

    def local_only(request):
        assert request.url.scheme == "https" and request.url.host == "sso.poc.localhost"
        assert request.url.port == 8443
        request.url = request.url.copy_with(port=443)

    with httpx2.Client(verify=ctx, trust_env=False, event_hooks={"request": [local_only]}, timeout=12) as browser:
        page = browser.get(OIDC + "/auth", params=dict(client_id=client, response_type="code",
                           scope="openid profile", redirect_uri=redirect, state=state,
                           code_challenge=challenge, code_challenge_method="S256"))
        result = password_login(browser, page, user, "/client/demo-accounts", follow_redirects=False)
        assert result.status_code in (302, 303), result.status_code
        location = result.headers["location"]
        assert location.startswith(redirect + "?")
        query = parse_qs(urlsplit(location).query)
        assert query["state"] == [state]
        response = browser.post(OIDC + "/token", data=dict(grant_type="authorization_code",
                                code=query["code"][0], code_verifier=verifier, redirect_uri=redirect,
                                client_id=client, client_secret=secret))
        assert response.status_code == 200, response.status_code
        return response.json()["id_token"]


def check(token, resource, expected, retry=False):
    ctx = ssl.create_default_context(cafile="/extension-keys/ca.crt")
    deadline = time.monotonic() + 45
    with httpx2.Client(base_url="https://kcp.poc.svc.cluster.local/clusters/root:gateway",
                       verify=ctx, trust_env=False, timeout=10,
                       headers={"Authorization": "Bearer " + token, "Host": "localhost"}) as client:
        while True:
            # Same TLS server name as the toolbox kubeconfig.
            response = client.get("/" + resource, extensions={"sni_hostname": "localhost"})
            # kcp starts before the issuer and retries discovery asynchronously.
            if not retry or response.status_code != 401 or time.monotonic() >= deadline:
                break
            time.sleep(2)
    data = response.json()
    assert response.status_code == expected, (response.status_code, data.get("message"))
    print(resource, response.status_code)
    return data


def main():
    routes = "apis/gateway.networking.k8s.io/v1/namespaces/poc/httproutes"
    bob = login("bob")
    result = check(bob, routes, 200, retry=True)
    assert result["items"]
    namespaces = check(bob, "api/v1/namespaces", 200)
    assert any(ns["metadata"]["name"] == "poc" for ns in namespaces["items"])
    quotas = check(bob, "api/v1/namespaces/kube-system/resourcequotas", 200)
    assert quotas["kind"] == "ResourceQuotaList"
    assert_headlamp_admin(check(bob, HEADLAMP_BINDING, 200))
    for old_name in ("keycloak-alice-admin", "mock-alice-admin"):
        check(bob, BINDINGS + old_name, 404)
    denied = check(login("alice"), routes, 403)
    assert "keycloak:alice" in denied["message"]
    check(login("bob", "shedding-client"), routes, 401)


if __name__ == "__main__":
    main()
