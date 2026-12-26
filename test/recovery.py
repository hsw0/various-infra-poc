"""Restart an initialized Infra PoC one service at a time or as a whole stack."""

import argparse
import json
import os
import random
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
engine = os.environ.get("CONTAINER_ENGINE", str(root / "scripts/k8s/engine.py"))
from scripts.k8s.engine import WORKLOADS
from scripts.k8s.manifests import NAMESPACES, by_namespace, workload_name, workload_ref

kube = [engine, "kubectl"]
toolbox = [engine, "exec", "toolbox"]


def read(*cmd):
    return subprocess.check_output(cmd, text=True, timeout=15).strip()


def check(*cmd):
    return (
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=False).returncode
        == 0
    )


def probe(ca, host, path, timeout=5):
    result = read(
        "curl",
        "-s",
        "--noproxy",
        "*",
        "--cacert",
        ca,
        "--max-time",
        str(timeout),
        "--resolve",
        f"{host}.poc.localhost:8443:127.0.0.1",
        "-o",
        os.devnull,
        "-w",
        "%{http_code} %{redirect_url}",
        f"https://{host}.poc.localhost:8443/{path}",
    )
    code, _, redirect = result.partition(" ")
    return code, redirect


def pods():
    items = json.loads(read(*kube, "get", "pods", "-A", "-o", "json"))["items"]
    result = {}
    for item in items:
        meta, status = item["metadata"], item["status"]
        if (
            "deletionTimestamp" in meta
            or any(ref["kind"] == "Job" for ref in meta.get("ownerReferences", []))
            or status["phase"] != "Running"
        ):
            continue
        containers = status.get("containerStatuses", [])
        if containers and all(c["ready"] for c in containers):
            for container in item["spec"]["containers"]:
                name = workload_name(container["name"])
                if name in WORKLOADS and meta["namespace"] == NAMESPACES[name]:
                    result[name] = (meta["uid"], sum(c["restartCount"] for c in containers))
                    break
    return result


def stack_pods():
    ids = pods()
    missing = sorted(WORKLOADS - ids.keys())
    if missing:
        raise SystemExit("Start the complete stack first. Missing " + ", ".join(missing))
    return ids


def rollout(name):
    ref = workload_ref(name)
    subprocess.run([*kube, "-n", NAMESPACES[name], "rollout", "restart", ref], check=True)
    subprocess.run([*kube, "-n", NAMESPACES[name], "rollout", "status", ref, "--timeout=240s"], check=True)
    return pods()[name]


def ready(name, cid, ca):
    if pods().get(name) != cid:
        return False
    if name == "mock-idp":
        return check(
            *toolbox,
            "curl",
            "-fsS",
            "--max-time",
            "5",
            "--noproxy",
            "*",
            "--connect-to",
            ":8443:gateway.poc-gateway.svc.cluster.local:8443",
            "--cacert",
            "/run/configmaps/trust/gateway.pem",
            "https://sso.poc.localhost:8443/mockidp/jwks",
        )
    if name == "relay":
        return check(*toolbox, "kubectl", "-n", "portal", "rollout", "status", "deployment/relay", "--timeout=5s")
    if name in {"toolbox", "mock-metrics"}:
        if not check(*toolbox, "kubectl", "--request-timeout=5s", "-n", "poc-gateway", "get", "httproute", "keycloak"):
            return False
        if not check(
            *toolbox,
            "kubectl",
            "--request-timeout=5s",
            "get",
            "--raw",
            "/apis/metrics.k8s.io/v1beta1/namespaces/mock-metrics/pods",
        ):
            return False
    paths = {
        "envoy-gateway": "httpbun/get",
        "envoy": "httpbun/get",
        "custom-extension": "httpbun/get",
        "httpbun": "httpbun/get",
        "rls": "app/quota",
        "valkey": "app/quota",
        "mailpit": "mail/",
        "aspire-dashboard": "aspire/structuredlogs",
        "headlamp": "headlamp/oidc?cluster=main",
        "scim-server-ui-spring": "scim/oauth2/authorization/auth0",
        "grouper-web": "grouper/grouper/",
        "ad": "sso/realms/world/.well-known/openid-configuration",
        "keycloak": "sso/realms/world/.well-known/openid-configuration",
        # Discovery can succeed with stale connections in the Keycloak pool.
        # Aspire first pushes an authorization request to Keycloak (PAR).
        "postgres": "aspire/structuredlogs",
        "backstage": "backstage/api/auth/oidc/start?env=production",
    }
    if name in paths:
        host, path = paths[name].split("/", 1)
        if name == "backstage" and probe(ca, host, ".backstage/health/v1/readiness")[0] != "200":
            return False
        code, redirect = probe(ca, host, path)
        if name in {"postgres", "aspire-dashboard", "scim-server-ui-spring", "grouper-web", "backstage", "headlamp"}:
            return code in {"302", "303"} and redirect.startswith(
                "https://sso.poc.localhost:8443/realms/world/protocol/openid-connect/auth?"
            )
        return code == "200"
    return True


def wait_for(name, cid, ca, consecutive=1):
    started = time.monotonic()
    good = 0
    while time.monotonic() - started < 240:
        try:
            good = good + 1 if ready(name, cid, ca) else 0
            if good >= consecutive:
                return
        except (subprocess.SubprocessError, OSError):
            good = 0
        time.sleep(2)
    raise SystemExit(f"Timed out waiting for {name}")


def check_running(ids):
    # A later planned restart must not mask an earlier crash of a dependent.
    statuses = pods()
    failed = [name for name, cid in ids.items() if statuses.get(name) != cid]
    if failed:
        raise SystemExit("Unexpected Pod replacement, restart or failure: " + ", ".join(failed))


def late_keycloak(ids, ca):
    try:
        subprocess.run([engine, "stop", "keycloak"], check=True)
        ids["backstage"] = rollout("backstage")
        subprocess.run([*toolbox, "poc-runtime", "wait-backstage"], check=True)
        code, _ = probe(ca, "backstage", "api/auth/oidc/start?env=production", timeout=12)
        if not code.startswith("5"):
            raise SystemExit(f"Expected failed OIDC discovery, received {code}")
        print("Backstage started and login failed while Keycloak was down", flush=True)
    finally:
        resume(["keycloak"], ids)
    wait_for("keycloak", ids["keycloak"], ca)
    wait_for("backstage", ids["backstage"], ca)
    check_running(ids)
    print("Login redirects recovered without restarting Backstage", flush=True)


def resume(names, ids):
    subprocess.run([engine, "start", *names], check=True)
    for ns, group in by_namespace(names).items():
        subprocess.run(
            [*kube, "-n", ns, "rollout", "status", *(workload_ref(n) for n in group), "--timeout=240s"], check=True
        )
    statuses = pods()
    ids.update({name: statuses[name] for name in names})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=secrets.randbits(32))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--only", type=workload_name, help="Restart just one service but verify the full stack")
    mode.add_argument("--stack", action="store_true", help="Scale all application workloads down and back up")
    mode.add_argument("--late-keycloak", action="store_true", help="Start Backstage while Keycloak is down")
    args = parser.parse_args()

    ids = stack_pods()
    services = sorted(ids)
    if args.only is not None and args.only not in ids:
        parser.error(f"Unknown service {args.only}")
    order = []
    if not args.stack and not args.late_keycloak:
        random.Random(args.seed).shuffle(services)
        order = [args.only] if args.only else services
        print("Seed", args.seed, "order", *order, flush=True)
    with tempfile.NamedTemporaryFile(mode="w") as ca:
        ca.write(read(*toolbox, "poc-runtime", "gateway-ca") + "\n")
        ca.flush()
        ssl.create_default_context(cafile=ca.name)
        for name in services:
            wait_for(name, ids[name], ca.name)
        print("All services ready", flush=True)
        if args.late_keycloak:
            late_keycloak(ids, ca.name)
        elif args.stack:
            check_running(ids)
            print("Stopping and starting application workloads", flush=True)
            try:
                subprocess.run([engine, "pause", *services], check=True)
            finally:
                resume(services, ids)
            for namespace, sources in (
                ("rabbitmq", ["rabbitmqsource/grouper-slack", "rabbitmqsource/grouper-portal", "rabbitmqsource/grouper-memberships"]),
                ("portal", ["pingsource/portal-notifications"]),
            ):
                subprocess.run([*kube, "-n", namespace, "wait", *sources, "--for=condition=Ready", "--timeout=240s"], check=True)
        for name in order:
            check_running(ids)
            start = time.monotonic()
            print("Restarting", name, flush=True)
            ids[name] = rollout(name)
            wait_for(name, ids[name], ca.name, consecutive=3 if name == "postgres" else 1)
            print(f"{name} ready in {time.monotonic() - start:.1f}s", flush=True)
        for name in services:
            wait_for(name, ids[name], ca.name)
        check_running(ids)
        print("All services recovered without running bootstrap", flush=True)


if __name__ == "__main__":
    main()
