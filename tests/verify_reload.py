"""Run inside toolbox against the local PoC. Restore the ConfigMap after the probe."""
import json
import ssl
import subprocess
import time

import httpx2


def kubectl(*args, body=None):
    result = subprocess.run(["kubectl", "-n", "poc-gateway", *args, "-o", "json"],
                            input=body, stdout=subprocess.PIPE, check=True)
    return json.loads(result.stdout)


def update(version, source):
    # A concurrent edit must win over this test, even during cleanup.
    # Flux owns this field. Use the resource version to avoid overwriting another edit.
    config = {
        "apiVersion": "v1", "kind": "ConfigMap",
        "metadata": {"name": "gateway-errors", "resourceVersion": version},
        "data": {"errors.lua": source},
    }
    return kubectl("apply", "--server-side", "--force-conflicts", "-f", "-", body=json.dumps(config).encode())


def wait_for_title(title):
    tls = ssl.create_default_context(cafile="/run/configmaps/trust/gateway.pem")
    end = time.monotonic() + 20
    while time.monotonic() < end:
        # LDS updates drain old connections. Observe the active listener each time.
        response = httpx2.get("https://app.poc.localhost/missing", verify=tls, trust_env=False, timeout=3)
        assert response.status_code == 404, response.status_code
        if response.json()["title"] == title:
            return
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
