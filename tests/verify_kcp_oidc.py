"""Run inside toolbox. Keep codes and tokens out of logs, files and command arguments."""
import secrets
import ssl
import time
from urllib.parse import parse_qs, urlsplit

import httpx2


def login(user, client="kubernetes"):
    ctx = ssl.create_default_context(cafile="/resources/ca.pem")
    redirect = "https://headlamp.poc.localhost:8443/.proxy/oauth2/callback"
    state = secrets.token_urlsafe()
    params = dict(client_id=client, response_type="code", scope="openid", redirect_uri=redirect, state=state)
    with httpx2.Client(base_url="https://idp.poc.localhost", verify=ctx, trust_env=False, timeout=10) as browser:
        response = browser.post("/poc/authorize", params=params, data={"username": user})
        assert response.status_code in (302, 303), response.status_code
        location = response.headers["location"]
        assert location.startswith(redirect + "?")
        query = parse_qs(urlsplit(location).query)
        assert query["state"] == [state]
        response = browser.post("/poc/token", data=dict(grant_type="authorization_code", code=query["code"][0],
                                                       redirect_uri=redirect, client_id=client, client_secret="mock"))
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
    alice = login("alice")
    result = check(alice, routes, 200, retry=True)
    assert result["items"]
    namespaces = check(alice, "api/v1/namespaces", 200)
    assert any(ns["metadata"]["name"] == "poc" for ns in namespaces["items"])
    quotas = check(alice, "api/v1/namespaces/kube-system/resourcequotas", 200)
    assert quotas["kind"] == "ResourceQuotaList"
    denied = check(login("bob"), routes, 403)
    assert "mock:bob" in denied["message"]
    check(login("alice", "shedding-client"), routes, 401)


if __name__ == "__main__":
    main()
