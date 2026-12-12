from pathlib import Path
import ssl
import time

import httpx2

from .base_routes import verify_base_routes

KEYS = Path("/run/secrets")


def eventually(check, seconds, interval=0.15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if result := check():
                return result
        except (OSError, httpx2.TransportError):
            pass
        time.sleep(interval)
    raise AssertionError(f"timed out after {seconds}s: {check.__name__}")


if __name__ == "__main__":
    tls = ssl.create_default_context(cafile=str(KEYS / "ca.pem"))
    with httpx2.Client(verify=tls, trust_env=False, timeout=2) as client:
        eventually(lambda: client.get("https://httpbun.poc.localhost/get").status_code == 200, 35)
        issuer = "https://idp.poc.localhost:8443/poc"
        discovery = "https://idp.poc.localhost/poc/.well-known/openid-configuration"
        eventually(lambda: client.get(discovery).status_code == 200, 35)
        assert client.get(discovery).json()["issuer"] == issuer
    verify_base_routes(tls)
