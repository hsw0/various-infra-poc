"""Run inside toolbox. Keep codes and tokens out of logs, files and command arguments."""
import base64
import hashlib
import secrets
import ssl
import subprocess
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2

ISSUER = "https://sso.poc.localhost:8443/realms/world"
OIDC = ISSUER + "/protocol/openid-connect"
CALLBACK = "/.proxy/oauth2/callback"
HEADLAMP_BINDING = "apis/rbac.authorization.k8s.io/v1/clusterrolebindings/poc-headlamp-view"


def assert_headlamp_view(binding):
    rbac = "rbac.authorization.k8s.io"
    assert binding["roleRef"] == {"apiGroup": rbac, "kind": "ClusterRole", "name": "poc-headlamp-view"}
    assert binding["subjects"] == [
        {"apiGroup": rbac, "kind": "User", "name": "idp:alice"},
        {"apiGroup": rbac, "kind": "User", "name": "idp:bob"},
    ]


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


def login(user, client, redirect):
    ctx = ssl.create_default_context(cafile="/run/configmaps/trust/gateway.pem")
    state = secrets.token_urlsafe()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")

    def local_only(request):
        assert request.url.scheme == "https" and request.url.host == "sso.poc.localhost"
        assert request.url.port == 8443
        request.url = request.url.copy_with(port=443)

    with httpx2.Client(verify=ctx, trust_env=False, event_hooks={"request": [local_only]}, timeout=12) as browser:
        page = browser.get(OIDC + "/auth", params={
            "client_id": client, "response_type": "code", "scope": "openid profile",
            "redirect_uri": redirect, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        })
        result = password_login(browser, page, user, "/var/lib/poc/credentials/demo-accounts", follow_redirects=False)
        assert result.status_code in (302, 303), result.status_code
        location = result.headers["location"]
        assert location.startswith(redirect + "?")
        query = parse_qs(urlsplit(location).query)
        assert query["state"] == [state]
        form = {
            "grant_type": "authorization_code", "code": query["code"][0], "code_verifier": verifier,
            "redirect_uri": redirect, "client_id": client,
        }
        if client == "shedding-client":
            value = subprocess.check_output([
                "kubectl", "-n", "poc-gateway", "get", "secret/local-oidc-client", "-o", "jsonpath={.data.client-secret}"
            ])
            form["client_secret"] = base64.b64decode(value, validate=True).decode()
        response = browser.post(OIDC + "/token", data=form)
        assert response.status_code == 200, response.status_code
        return response.json()["id_token"]


def check(token, resource, expected, retry=False, *, body=None):
    ctx = ssl.create_default_context(cafile="/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")
    deadline = time.monotonic() + 45
    with httpx2.Client(base_url="https://kubernetes.default.svc",
                       verify=ctx, trust_env=False, timeout=10,
                       headers={"Authorization": "Bearer " + token}) as client:
        while True:
            response = client.get("/" + resource) if body is None else client.post("/" + resource, json=body)
            # The node starts before the issuer and retries discovery asynchronously.
            if not retry or response.status_code != 401 or time.monotonic() >= deadline:
                break
            time.sleep(2)
    data = response.json()
    assert response.status_code == expected, (response.status_code, data.get("message"))
    if body is None:
        print(resource, response.status_code)
    return data


def allowed(token, verb, resource, group=""):
    # Ask the authorizer without reading Secret values or changing the cluster.
    name, _, subresource = resource.partition("/")
    review = {
        "apiVersion": "authorization.k8s.io/v1",
        "kind": "SelfSubjectAccessReview",
        "spec": {"resourceAttributes": {
            "verb": verb, "group": group, "resource": name, "subresource": subresource,
        }},
    }
    result = check(token, "apis/authorization.k8s.io/v1/selfsubjectaccessreviews", 201, body=review)
    return result["status"]["allowed"]


def main():
    routes = "apis/gateway.networking.k8s.io/v1/namespaces/poc-gateway/httproutes"
    # Use both kubelogin callbacks. The browser stops at Location before the loopback redirect.
    for user, port in (("alice", 8000), ("bob", 18000)):
        token = login(user, "kubernetes", f"http://localhost:{port}")
        assert check(token, routes, 200, retry=True)["items"]
        namespaces = check(token, "api/v1/namespaces", 200)
        assert {"poc-gateway", "headlamp", "keycloak", "portal"} <= {ns["metadata"]["name"] for ns in namespaces["items"]}
        quotas = check(token, "api/v1/namespaces/kube-system/resourcequotas", 200)
        assert quotas["kind"] == "ResourceQuotaList"
        assert_headlamp_view(check(token, HEADLAMP_BINDING, 200))
        assert allowed(token, "list", "nodes", "metrics.k8s.io")
        assert allowed(token, "get", "secrets")
        assert not allowed(token, "patch", "deployments", "apps")
        assert not allowed(token, "delete", "secrets")
        assert not allowed(token, "create", "pods/exec")
        assert not allowed(token, "get", "nodes/proxy")
        print(user, "has read access to Secrets and node metrics but cannot patch Deployments or exec into Pods")
    check(login("bob", "shedding-client", "https://app.poc.localhost:8443" + CALLBACK), routes, 401)


if __name__ == "__main__":
    main()
