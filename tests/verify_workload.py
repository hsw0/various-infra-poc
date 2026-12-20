"""Authenticate the tests Pod to Keycloak without a shared client secret."""

from pathlib import Path
import ssl

import httpx2

from .verify_oidc import OIDC

CLIENT = "workload-probe"
API = "https://app.poc.localhost:8443/workload"


def client_auth():
    # Read the projection on every request so kubelet can rotate it.
    return {
        "client_id": CLIENT,
        "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "client_assertion": Path("/run/secrets/keycloak/token").read_text().strip(),
    }


def main():
    tls = ssl.create_default_context(cafile="/run/configmaps/trust/gateway.pem")
    with httpx2.Client(verify=tls, trust_env=False, timeout=15) as client:
        response = client.post(OIDC + "/token", data={**client_auth(), "grant_type": "client_credentials"})
        assert response.status_code == 200, ("client credentials", response.status_code)
        grant = response.json()
        assert 0 < grant["expires_in"] <= 120
        assert "refresh_token" not in grant
        # The resource server checks the signature, issuer, audience and authorized party.
        anonymous = client.get(API)
        assert anonymous.status_code == 401, ("missing access token", anonymous.status_code)
        response = client.get(API, headers={"Authorization": "Bearer " + grant["access_token"]})
        assert response.status_code == 204, ("workload-api", response.status_code)
        print(f"Keycloak authenticated {CLIENT} via Kubernetes. workload-api returned 401 without a token and 204 with it.")


if __name__ == "__main__":
    main()
