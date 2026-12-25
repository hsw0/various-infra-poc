"""Run inside toolbox. Keep codes and tokens out of logs, files and command arguments."""
import base64
import hashlib
import secrets
import ssl
import subprocess
import sys
import time
import uuid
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
    return submit_password(browser, page, email, password, follow_redirects=follow_redirects)


def submit_password(browser, page, email, password, *, follow_redirects=False):
    form = LoginPage(page)
    step = browser.post(form.action, data={**form.fields, "username": email})
    form = LoginPage(step)
    return browser.post(form.action, data={**form.fields, "password": password},
                        follow_redirects=follow_redirects)


def authorization_params(client, redirect, scope):
    state = secrets.token_urlsafe()
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return {
        "client_id": client, "response_type": "code", "scope": scope,
        "redirect_uri": redirect, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    }, verifier


def gateway_browser(*hosts):
    ctx = ssl.create_default_context(cafile="/run/configmaps/trust/gateway.pem")

    def local_only(request):
        assert request.url.scheme == "https" and request.url.host in hosts
        assert request.url.port == 8443
        request.url = request.url.copy_with(port=443)

    return httpx2.Client(verify=ctx, trust_env=False, event_hooks={"request": [local_only]}, timeout=12)


def authorization_code(result, redirect, state):
    assert result.status_code in (302, 303, 307), result.status_code
    location = result.headers["location"]
    assert location.startswith(redirect + "?")
    query = parse_qs(urlsplit(location).query)
    assert query["state"] == [state]
    assert "error" not in query, query.get("error")
    return query["code"][0]


def admin_credentials():
    user, password = Path("/var/lib/poc/credentials/samba-admin").read_text().split()
    return user + "@example.org", password


def login(user, client, redirect):
    params, verifier = authorization_params(client, redirect, "openid profile")
    with gateway_browser("sso.poc.localhost") as browser:
        page = browser.get(OIDC + "/auth", params=params)
        if user == "admin":
            result = submit_password(browser, page, *admin_credentials())
        else:
            result = password_login(browser, page, user, "/var/lib/poc/credentials/demo-accounts", follow_redirects=False)
        form = {
            "grant_type": "authorization_code", "code": authorization_code(result, redirect, params["state"]),
            "code_verifier": verifier,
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


def verify_native_apps():
    email, password = admin_credentials()
    vault = "https://vaultwarden.poc.localhost:8443"
    rabbit = "https://rabbitmq.poc.localhost:8443"
    with gateway_browser("sso.poc.localhost", "vaultwarden.poc.localhost", "rabbitmq.poc.localhost") as browser:
        version = browser.get(vault + "/version.json")
        assert version.status_code == 200, version.status_code
        redirect = vault + "/sso-connector.html"
        # The browser-to-vault scopes are separate from the scopes requested from Keycloak.
        params, verifier = authorization_params("web", redirect, "api offline_access")
        start = browser.get(vault + "/identity/connect/authorize", params=params)
        assert start.status_code in (302, 303, 307), start.status_code
        page = browser.get(start.headers["location"])
        result = submit_password(browser, page, email, password)
        assert result.status_code in (302, 303), result.status_code
        assert result.headers["location"].startswith(vault + "/identity/connect/oidc-signin?")
        callback = browser.get(result.headers["location"])
        code = authorization_code(callback, redirect, params["state"])
        token = browser.post(vault + "/identity/connect/token", data={
            "grant_type": "authorization_code", "client_id": "web", "code": code, "code_verifier": verifier,
            "scope": params["scope"], "deviceIdentifier": str(uuid.uuid4()), "deviceName": "CI", "deviceType": "10",
        }, headers={"Bitwarden-Client-Version": version.json()["version"]})
        assert token.status_code == 200, token.status_code
        assert token.json().get("refresh_token"), "Vaultwarden did not return a refresh token"
        print("Vaultwarden accepted the Keycloak login and returned a vault session")

        browser.cookies.clear()
        redirect = rabbit + "/js/oidc-oauth/login-callback.html"
        params, verifier = authorization_params("rabbitmq", redirect, "openid profile")
        page = browser.get(OIDC + "/auth", params=params)
        result = submit_password(browser, page, email, password)
        code = authorization_code(result, redirect, params["state"])
        token = browser.post(OIDC + "/token", data={
            "grant_type": "authorization_code", "client_id": "rabbitmq", "code": code,
            "code_verifier": verifier, "redirect_uri": redirect,
        })
        assert token.status_code == 200, token.status_code
        auth = {"Authorization": "Bearer " + token.json()["access_token"]}
        profile = browser.get(OIDC + "/userinfo", headers=auth)
        assert profile.status_code == 200, profile.status_code
        identity = browser.get(rabbit + "/api/whoami", headers=auth)
        assert identity.status_code == 200, identity.status_code
        assert identity.json()["name"] == profile.json()["preferred_username"]
        assert "monitoring" in identity.json()["tags"]
        overview = browser.get(rabbit + "/api/overview", headers=auth)
        assert overview.status_code == 200, overview.status_code
        print("RabbitMQ accepted the Keycloak token and granted management monitoring")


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
        # Flux Overview reads the distribution version and bootstrap owner from this CRD.
        crds = "apis/apiextensions.k8s.io/v1/customresourcedefinitions"
        labels = check(token, f"{crds}/gitrepositories.source.toolkit.fluxcd.io", 200)["metadata"]["labels"]
        assert labels["app.kubernetes.io/version"]
        assert labels["kustomize.toolkit.fluxcd.io/name"] == "flux-system"
        assert labels["kustomize.toolkit.fluxcd.io/namespace"] == "flux-system"
        for api, resource in (
            ("source.toolkit.fluxcd.io/v1", "gitrepositories"),
            ("source.extensions.fluxcd.io/v1beta1", "artifactgenerators"),
            ("kustomize.toolkit.fluxcd.io/v1", "kustomizations"),
            ("helm.toolkit.fluxcd.io/v2", "helmreleases"),
        ):
            assert check(token, f"apis/{api}/{resource}", 200)["items"]
            assert not allowed(token, "patch", resource, api.split("/")[0])
        assert allowed(token, "list", "nodes", "metrics.k8s.io")
        for verb in ("get", "list", "watch"):
            assert allowed(token, verb, "providers", "notification.toolkit.fluxcd.io")
            assert not allowed(token, verb, "secrets")
        assert not allowed(token, "patch", "deployments", "apps")
        assert not allowed(token, "patch", "providers", "notification.toolkit.fluxcd.io")
        assert not allowed(token, "delete", "secrets")
        assert not allowed(token, "create", "pods/exec")
        assert not allowed(token, "get", "nodes/proxy")
        print(user, "can inspect Flux and node metrics without access to Secrets, writes or Pod exec")
    admin = login("admin", "kubernetes", "http://localhost:8000")
    assert allowed(admin, "*", "*", "*")
    print("Kubernetes grants admin cluster-wide access")
    check(login("bob", "shedding-client", "https://app.poc.localhost:8443" + CALLBACK), routes, 401)


if __name__ == "__main__":
    if sys.argv[1:] == ["--native-apps"]:
        verify_native_apps()
    else:
        main()
