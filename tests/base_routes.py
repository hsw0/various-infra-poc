"""Check the repository's original policies and routes alongside each PoC scenario."""
from http import HTTPStatus
from ipaddress import ip_address

import httpx2

BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
HTTPBUN_CLUSTER = "service/httpbun/httpbun/80/http"


def assert_forwarded(headers, authority):
    assert headers["x-forwarded-for"]
    node, proto, host = headers["forwarded"].split(";")
    assert proto == "proto=https"
    assert host == f'host="{authority}"'
    assert node.startswith('for="') and node.endswith('"')
    address = ip_address(node[5:-1].strip("[]"))
    assert address not in (ip_address("192.0.2.1"), ip_address("203.0.113.42"))
    expected = f"[{address}]" if address.version == 6 else str(address)
    assert node == f'for="{expected}"'


def assert_error_headers(response, status, internal):
    assert response.status_code == status, response.status_code
    assert int(response.headers["content-length"]) == len(response.content)
    assert response.headers["vary"] == "Accept, Accept-Language"
    assert response.headers["x-robots-tag"] == "noindex, nofollow"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert not any(name.startswith("x-poc-error-") for name in response.headers)
    private = not internal and status != 429 and response.headers["content-type"] == "application/problem+json"
    expected_cache = "private, max-age=1" if private else "no-store"
    assert response.headers["cache-control"] == expected_cache, response.headers["cache-control"]


def assert_html(response, status, *, internal=True):
    assert_error_headers(response, status, internal)
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.headers["content-language"] == "en"
    assert '<html lang="en">' in response.text and f"HTTP {status}" in response.text
    assert ("Response code details" in response.text) == internal
    assert ("Envoy diagnostics" in response.text) == internal
    assert "<h2>Request details</h2>" in response.text
    assert response.text.count("<dt>Request ID</dt>") == 1
    assert "<dt>Client IP</dt>" in response.text and "<dt>URL</dt>" in response.text
    assert f"<dt>Method</dt><dd><code>{response.request.method}</code>" in response.text
    assert ("<dt>Protocol</dt>" in response.text) == internal
    if internal and status == 429:
        assert "<code>RL</code>" in response.text


def assert_problem(response, status, *, internal=True, client_request_id=None):
    assert_error_headers(response, status, internal)
    assert response.headers["content-type"] == "application/problem+json"
    problem = response.json()
    assert problem.pop("request_id")
    if client_request_id is not None:
        assert problem.pop("client_request_id") == client_request_id
    if internal:
        envoy = problem.pop("envoy")
        assert "detail" not in envoy and envoy["response_code_details"] not in ("", "-")
        if "response_flags" in envoy:
            flags = envoy["response_flags"]
            assert isinstance(flags, list) and flags
            assert all(isinstance(flag, str) and flag not in ("", "-") and "," not in flag for flag in flags)
        assert envoy["protocol"] in ("HTTP/1.1", "HTTP/2", "HTTP/3")
        assert "request_id" not in envoy
        assert all(value not in ("", "-") for value in envoy.values())
        if status == 429:
            assert envoy["response_flags"] == ["RL"]
        if status != 404:
            assert envoy["route"].startswith("httproute/poc-gateway/")
    assert problem == {"type": "about:blank", "title": HTTPStatus(status).phrase, "status": status}


def active_config(client, resource):
    response = client.get("http://gateway.poc-gateway.svc.cluster.local:19001/config_dump", params={"resource": resource})
    return response.raise_for_status().json()["configs"]


def verify_base_routes(tls):
    with httpx2.Client(verify=tls, trust_env=False, timeout=5) as client:
        https = "https://httpbun.poc.localhost"
        for base in ("http://gateway.poc-gateway.svc.cluster.local", https):
            # A valid app path on an unknown host selects the wildcard direct response.
            host = {"Host": "nxdomain.example.invalid"}
            health = client.get(base + "/.internal/proxy/health", headers=host)
            assert health.status_code == 200 and "proxy-envoy-upstream-healthchecked-cluster" in health.headers
            assert "x-envoy-upstream-healthchecked-cluster" not in health.headers
            robots = client.get(base + "/robots.txt", headers=host)
            assert robots.status_code == 200 and robots.text == "User-agent: *\nDisallow: /\n"
            missing = client.get(base + "/ingest", headers={**host, "Accept": BROWSER_ACCEPT})
            scheme = httpx2.URL(base).scheme
            assert missing.status_code == 404 and missing.text == f"Not found: {scheme}://nxdomain.example.invalid/ingest\n"
            assert missing.headers["content-type"].startswith("text/plain")
            assert "vary" not in missing.headers
            assert not any(name.startswith("x-poc-error-") for name in missing.headers)
            assert missing.headers["cache-control"] == "public, max-age=5"
            assert missing.headers["x-robots-tag"] == "noindex, nofollow"

        # This virtual host exists, but no route handles the requested path.
        unrouted = client.get(https + "/missing", headers={"Host": "app.poc.localhost"})
        assert_problem(unrouted, 404)
        envoy = unrouted.json()["envoy"]
        assert envoy["response_code_details"] == "route_not_found" and envoy["response_flags"] == ["NR"]
        assert "route" not in envoy and "upstream_cluster" not in envoy
        head = client.head(https + "/missing", headers={"Host": "app.poc.localhost"})
        assert head.status_code == 404 and not head.content
        assert "content-length" not in head.headers

        challenge = client.get("https://load.poc.localhost/ingest")
        assert_problem(challenge, 401)
        assert challenge.json()["envoy"]["response_code_details"].startswith("jwt_authn_access_denied")
        assert "response_flags" not in challenge.json()["envoy"]
        assert challenge.json()["envoy"]["upstream_cluster"].startswith("httproute/poc-gateway/ingest/")
        assert challenge.headers["www-authenticate"].startswith("Bearer ")

        naver = client.get(https + "/robots.txt", headers={"Host": "naver.com"})
        assert_problem(naver, 500)
        for accept in ("application/problem+json", "text/html;q=0,*/*", "application/json,text/html"):
            assert_problem(client.get(https + "/robots.txt", headers={"Host": "naver.com", "Accept": accept}), 500)
        browser = {"Accept": BROWSER_ACCEPT, "Accept-Language": "ko-KR"}
        assert_html(client.get(https + "/robots.txt", headers={**browser, "Host": "naver.com"}), 500)
        assert_html(client.get(https + "/missing", headers={**browser, "Host": "app.poc.localhost"}), 404)
        login = client.get("https://load.poc.localhost/ingest", headers=browser)
        assert_html(login, 401)
        assert "jwt_authn_access_denied" in login.text and "httproute/poc-gateway/ingest/" in login.text
        assert "<dt>Upstream cluster</dt>" in login.text
        assert login.headers["www-authenticate"].startswith("Bearer ")
        unsafe = client.get("https://load.poc.localhost/ingest", headers={"X-Request-ID": "<script>"})
        assert "request_id" not in unsafe.json() and "request_id" not in unsafe.json()["envoy"]
        assert_problem(client.get("https://load.poc.localhost/ingest", headers={"Accept": "text/html;q=0"}), 401)

        # With use_remote_address, a pre-existing XFF makes this an external request.
        # Reuse the same client to catch accidental connection-wide state.
        spoofed = {"X-Forwarded-For": "203.0.113.42", "X-Envoy-Internal": "true", "Proxy-Envoy-Internal": "true"}
        for path, status in (("https://load.poc.localhost/ingest", 401),
                             ("https://app.poc.localhost/missing", 404)):
            assert_problem(client.get(path, headers=spoofed), status, internal=False)
            external = client.get(path, headers={**browser, **spoofed})
            assert_html(external, status, internal=False)
            assert "httproute/" not in external.text and "Traceparent" not in external.text
            assert "203.0.113.42" not in external.text and f"<code>{path}</code>" in external.text

        trace = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
        url = "https://app.poc.localhost/missing"
        traced = client.post(url + "?page=2&sort=asc", headers={
            **browser, **spoofed, "traceparent": trace, "Host": "app.poc.localhost:8443",
            "Proxy-Envoy-Original-Path": "/forged", "Proxy-Envoy-Original-Host": "forged.example",
        })
        assert_html(traced, 404, internal=False)
        assert f"<code>{trace}</code>" in traced.text and "forged" not in traced.text
        assert "<code>https://app.poc.localhost:8443/missing?page=2&amp;sort=asc</code>" in traced.text
        same_path = client.get("https://load.poc.localhost/ingest/callback?page=2", headers=browser)
        assert_html(same_path, 401)
        assert "<code>https://load.poc.localhost/ingest/callback?page=2</code>" in same_path.text
        hidden = client.get(url + "?%63ode=secret", headers={
            **browser, "X-Request-ID": "check-123", "traceparent": "<script>",
        })
        assert_html(hidden, 404)
        assert "<code>check-123</code>" in hidden.text and "secret" not in hidden.text
        assert "Traceparent" not in hidden.text and "<script>" not in hidden.text
        client_id = {"X-Client-Request-ID": "client-456"}
        correlated = client.get(url, headers={**client_id, "X-Request-ID": "check-123", "traceparent": trace})
        assert_problem(correlated, 404, client_request_id="client-456")
        assert correlated.json()["request_id"] == "check-123" and trace not in correlated.text
        assert_problem(client.get(url, headers={**client_id, **spoofed}), 404,
                       internal=False, client_request_id="client-456")
        assert_problem(client.get(url, headers={"X-Client-Request-ID": "a" * 129}), 404)
        page = client.get(url, headers={**client_id, **browser})
        assert_html(page, 404)
        assert "client-456" not in page.text

        # The gateway keeps its internal decision even when HTTPbun must not receive the header.
        httpbun = client.get(https + "/get", headers=[
            ("Host", "httpbun.poc.localhost:8443"),
            ("Forwarded", 'for=192.0.2.1;proto=http;host="spoof.invalid"'),
            ("forwarded", "for=203.0.113.42"),
            ("X-Envoy-Internal", "true"), ("Proxy-Envoy-Internal", "true"),
            ("X-Envoy-Extra", "one"), ("x-EnVoY-ExTrA", "two"),
            ("Proxy-Envoy-Extra", "one"), ("pRoXy-EnVoY-ExTrA", "two"),
            ("Proxy-Identity-Tenant", "forged"),
            ("Proxy-Private-Original-Forwarded", "forged"), ("Proxy-Private-Original-X-Forwarded-For", "forged"),
            ("Proxy-Private-Extra", "one"), ("pRoXy-PrIvAtE-Extra", "two"),
            ("Proxy-Identity-Extra", "one"), ("pRoXy-IdEnTiTy-ExTrA", "two"),
            ("Sec-Fetch-Mode", "navigate"), ("Proxy-Identity", "keep"),
        ])
        received = httpbun.raise_for_status().json()["headers"]
        assert 'h3=":8443"' in httpbun.headers["alt-svc"]
        assert received["Host"] == "httpbun.poc.localhost"
        assert_forwarded({k.lower(): v for k, v in received.items()}, "httpbun.poc.localhost:8443")
        names = {name.lower() for name in received}
        assert "proxy-envoy-internal" not in names and "proxy-envoy-extra" not in names
        assert not any(n.startswith(("x-envoy-", "proxy-identity-", "proxy-private-")) for n in names)
        assert {"sec-fetch-mode", "proxy-identity"} <= names

        configs = active_config(client, "dynamic_route_configs")
        routes = {c["route_config"]["name"]: c["route_config"] for c in configs}
        for config in routes.values():
            for host in config["virtual_hosts"]:
                for route in host["routes"]:
                    per_filter = route.get("typed_per_filter_config", {})
                    assert "gateway-errors" not in per_filter
                    scripts = [v["source_code"]["inline_string"] for k, v in per_filter.items()
                               if k.startswith("envoy.filters.http.lua/")]
                    assert all("application/problem+json" not in script for script in scripts)
                    is_load = "load.poc.localhost" in host["domains"]
                    assert any("endpoint-load-metrics" in script for script in scripts) == is_load, route["name"]
                    limits = per_filter.get("envoy.filters.http.ratelimit", {}).get("rate_limits", [])
                    assert any(rule.get("apply_on_stream_done") for rule in limits) == is_load, route["name"]
        for name in ("http-80", "poc-gateway/example/https"):
            assert routes[name]["ignore_path_parameters_in_path_matching"], name
        hosts = routes["poc-gateway/example/https"]["virtual_hosts"]
        # HTTP/2 may reuse the app connection for IdP redirects and HTTPbun.
        domains = {domain for v in hosts for domain in v["domains"]}
        assert {"app.poc.localhost", "sso.poc.localhost", "grouper.poc.localhost",
                "sso-admin.poc.localhost", "backstage.poc.localhost", "scim.poc.localhost", "mail.poc.localhost", "httpbun.poc.localhost",
                "aspire.poc.localhost", "load.poc.localhost"} <= domains
        dashboard = next(v for v in hosts if "aspire.poc.localhost" in v["domains"])
        for rule in dashboard["routes"]:
            assert "overall_sampling" not in rule.get("tracing", {})
            assert "random_sampling" not in rule.get("tracing", {})
        for name in ("httpbun", "app-ingest", "app-profile", "app-quota", "app-static"):
            rules = [r["route"] for v in hosts for r in v["routes"]
                     if r["name"].startswith(f"httproute/poc-gateway/{name}/")]
            assert rules, name
            for rule in rules:
                assert rule["cluster"] == HTTPBUN_CLUSTER, name
                if name == "httpbun":
                    assert rule["retry_policy"]["retriable_status_codes"] == [408, 500, 502, 503, 504]
                else:
                    assert "retry_policy" not in rule, name
        configs = active_config(client, "dynamic_active_clusters")
        clusters = {c["cluster"]["name"]: c["cluster"] for c in configs}
        for name in (
            "securitypolicy/poc-gateway/app-identity/oidc/0",
            "securitypolicy/poc-gateway/app-identity/jwt/0",
        ):
            dns = clusters[name]["cluster_type"]["typed_config"]
            assert dns["dns_refresh_rate"] == "1s" and not dns.get("respect_dns_ttl", False), name
        # Services publish Pod IPs through controller-managed EndpointSlices.
        response = client.get("http://gateway.poc-gateway.svc.cluster.local:19001/config_dump?include_eds&resource=dynamic_endpoint_configs")
        assignments = [c["endpoint_config"] for c in response.raise_for_status().json()["configs"]]
        for name, port in (
            (HTTPBUN_CLUSTER, 80),
            ("service/keycloak/keycloak/8080/http", 8080),
            ("service/observability/aspire/8080/http", 8080),
            ("ratelimit_cluster", 8081),
        ):
            assert clusters[name]["type"] == "EDS", name
            (assignment,) = (item for item in assignments if item["cluster_name"] == name)
            (endpoint,) = (ep["endpoint"] for group in assignment["endpoints"] for ep in group["lb_endpoints"])
            address = endpoint["address"]["socket_address"]
            assert ip_address(address["address"]).is_private and address["port_value"] == port, name
        assert clusters["ratelimit_cluster"]["transport_socket"]["name"] == "envoy.transport_sockets.tls"
        cluster = clusters[HTTPBUN_CLUSTER]
        limits = cluster["circuit_breakers"]["thresholds"][0]
        assert limits["max_requests"] == 64
        assert limits["max_pending_requests"] == 64
        assert limits["max_retries"] == 2
        assert cluster["connect_timeout"] == "2s"
        assert cluster["upstream_connection_options"]["tcp_keepalive"] == {
            "keepalive_time": 180, "keepalive_interval": 17, "keepalive_probes": 5,
        }
    print("Base policies: CTP health, HTTP/HTTPS wildcard 200/404, HTTPbun retry/keepalive, Naver local 500", flush=True)
