"""Run inside toolbox against the local PoC. Restore the ConfigMap after the probe."""
import http.client
import json
import ssl
import subprocess
import time


def kubectl(*args, body=None):
    result = subprocess.run(["kubectl", "-n", "poc", *args, "-o", "json"],
                            input=body, stdout=subprocess.PIPE, check=True)
    return json.loads(result.stdout)


def update(version, source):
    # A concurrent edit must win over this test, even during cleanup.
    # Use the same field manager and apply operation as bootstrap/kcp.sh.
    config = {
        "apiVersion": "v1", "kind": "ConfigMap",
        "metadata": {"name": "gateway-errors", "resourceVersion": version},
        "data": {"errors.lua": source},
    }
    return kubectl("apply", "--server-side", "-f", "-", body=json.dumps(config).encode())


def wait_for_title(title):
    tls = ssl.create_default_context(cafile="/resources/ca.pem")
    end = time.monotonic() + 20
    while time.monotonic() < end:
        # LDS updates drain old connections. Observe the active listener each time.
        conn = http.client.HTTPSConnection("app.poc.localhost", context=tls, timeout=3)
        try:
            conn.request("GET", "/missing")
            response = conn.getresponse()
            assert response.status == 404, response.status
            if json.load(response)["title"] == title:
                return
        finally:
            conn.close()
        time.sleep(0.25)
    raise AssertionError(f"listener did not return {title!r}")


def verify_reload():
    original = kubectl("get", "configmap", "gateway-errors")
    source = original["data"]["errors.lua"]
    marker = 'Reload "probe" \\ test\n두 번째 줄'
    assert source.count('"Not Found"') == 1
    wait_for_title("Not Found")
    modified = update(original["metadata"]["resourceVersion"],
                      source.replace('"Not Found"', json.dumps(marker, ensure_ascii=False)))
    try:
        wait_for_title(marker)
    finally:
        update(modified["metadata"]["resourceVersion"], source)
        wait_for_title("Not Found")
    print("GatewayErrorPolicy: ConfigMap update and restore reached the listener")


if __name__ == "__main__":
    verify_reload()
