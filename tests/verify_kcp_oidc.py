"""Run inside toolbox. Keep codes and tokens out of logs, files and command arguments."""
from http.client import HTTPSConnection
import json
import secrets
import socket
import ssl
import time
from urllib.parse import parse_qs, urlencode, urlsplit


def login(user, client="kubernetes"):
    ctx = ssl.create_default_context(cafile="/resources/ca.pem")
    conn = HTTPSConnection("idp.poc.localhost", context=ctx, timeout=10)
    redirect = "https://headlamp.poc.localhost:8443/.proxy/oauth2/callback"
    state = secrets.token_urlsafe()
    params = urlencode(dict(client_id=client, response_type="code", scope="openid",
                            redirect_uri=redirect, state=state))
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    conn.request("POST", "/poc/authorize?" + params, urlencode(dict(username=user)), form)
    response = conn.getresponse()
    response.read()
    assert response.status in (302, 303), response.status
    location = response.getheader("Location")
    assert location.startswith(redirect + "?")
    query = parse_qs(urlsplit(location).query)
    assert query["state"] == [state]
    body = urlencode(dict(grant_type="authorization_code", code=query["code"][0],
                          redirect_uri=redirect, client_id=client, client_secret="mock"))
    conn.request("POST", "/poc/token", body, form)
    response = conn.getresponse()
    assert response.status == 200, response.status
    token = json.load(response)["id_token"]
    conn.close()
    return token


def check(token, resource, expected, retry=False):
    ctx = ssl.create_default_context(cafile="/extension-keys/ca.crt")
    # Same TLS server name as the toolbox kubeconfig.
    path = "/clusters/root:gateway/" + resource
    deadline = time.monotonic() + 45
    while True:
        conn = HTTPSConnection("localhost", context=ctx, timeout=10)
        sock = socket.create_connection(("kcp.poc.svc.cluster.local", 443), timeout=10)
        conn.sock = ctx.wrap_socket(sock, server_hostname="localhost")
        conn.request("GET", path, headers={"Authorization": "Bearer " + token})
        response = conn.getresponse()
        data = json.load(response)
        conn.close()
        # kcp starts before the issuer and retries discovery asynchronously.
        if not retry or response.status != 401 or time.monotonic() >= deadline:
            break
        time.sleep(2)
    assert response.status == expected, (response.status, data.get("message"))
    print(resource, response.status)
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
