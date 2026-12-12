"""Check the repository's original policies and routes alongside each PoC scenario."""
import httpx2


def active_config(client, resource):
    response = client.get("http://127.0.0.1:19001/config_dump", params={"resource": resource})
    return response.raise_for_status().json()["configs"]


def verify_base_routes(tls):
    with httpx2.Client(verify=tls, trust_env=False, timeout=5) as client:
        https = "https://httpbun.poc.localhost"
        for base in ("http://localhost", https):
            host = {"Host": "unlisted.example.test"}
            health = client.get(base + "/.internal/proxy/health", headers=host)
            assert health.status_code == 200 and "x-envoy-upstream-healthchecked-cluster" in health.headers
            robots = client.get(base + "/robots.txt", headers=host)
            assert robots.status_code == 200 and robots.text == "User-agent: *\nDisallow: /\n"
            missing = client.get(base + "/missing", headers=host)
            scheme = httpx2.URL(base).scheme
            assert missing.status_code == 404 and missing.text == f"Not found: {scheme}://unlisted.example.test/missing\n"
            assert missing.headers["x-robots-tag"] == "noindex, nofollow"

        naver = client.get(https + "/robots.txt", headers={"Host": "naver.com"})
        assert naver.status_code == 500 and naver.text.startswith("Proxy connection error: ")

        httpbun = client.get(https + "/get", headers={"Host": "httpbun.poc.localhost:8443"})
        assert httpbun.raise_for_status().json()["headers"]["Host"] == "httpbun.poc.localhost"

        configs = active_config(client, "dynamic_route_configs")
        routes = {c["route_config"]["name"]: c["route_config"] for c in configs}
        for name in ("http-80", "poc/example/https"):
            assert routes[name]["ignore_path_parameters_in_path_matching"], name
        hosts = routes["poc/example/https"]["virtual_hosts"]
        # HTTP/2 may reuse the app connection for IdP redirects and HTTPbun.
        domains = {domain for v in hosts for domain in v["domains"]}
        assert {"app.poc.localhost", "idp.poc.localhost", "httpbun.poc.localhost"} <= domains
        assert "load.poc.localhost" not in domains
        host = next(v for v in hosts if "httpbun.poc.localhost" in v["domains"])
        route = next(r["route"] for r in host["routes"] if r["name"].startswith("httproute/poc/httpbun/"))
        assert route["retry_policy"]["retriable_status_codes"] == [408, 500, 502, 503, 504]
        configs = active_config(client, "dynamic_active_clusters")
        clusters = {c["cluster"]["name"]: c["cluster"] for c in configs}
        for name in (
            "httproute/poc/httpbun/rule/0",
            "httproute/poc/app-ingest/rule/0",
            "httproute/poc/app-profile/rule/0",
            "httproute/poc/local-idp/rule/0",
            "securitypolicy/poc/app-identity/oidc/0",
            "securitypolicy/poc/app-identity/jwt/0",
            "ratelimit_cluster",
        ):
            dns = clusters[name]["cluster_type"]["typed_config"]
            assert dns["dns_refresh_rate"] == "1s" and not dns.get("respect_dns_ttl", False), name
        cluster = clusters["httproute/poc/httpbun/rule/0"]
        limits = cluster["circuit_breakers"]["thresholds"][0]
        assert limits["max_requests"] == 8
        assert limits["max_pending_requests"] == 4
        assert limits["max_retries"] == 2
        endpoint = cluster["load_assignment"]["endpoints"][0]["lb_endpoints"][0]["endpoint"]
        address = endpoint["address"]["socket_address"]
        assert (address["address"], address["port_value"]) == ("httpbun.poc.svc.cluster.local", 80)
        assert cluster["connect_timeout"] == "2s"
        assert cluster["upstream_connection_options"]["tcp_keepalive"] == {
            "keepalive_time": 180, "keepalive_interval": 17, "keepalive_probes": 5,
        }
    print("Base policies: CTP health, HTTP/HTTPS wildcard 200/404, HTTPbun retry/keepalive, Naver local 500", flush=True)
