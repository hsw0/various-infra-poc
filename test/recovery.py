"""Restart an initialized Infra PoC one service at a time or as a whole stack."""
import argparse
import os
from pathlib import Path
import random
import secrets
import ssl
import subprocess
import tempfile
import time

os.chdir(Path(__file__).resolve().parents[1])
engine = os.environ.get("CONTAINER_ENGINE", "docker")
dc = [engine, "compose"]
toolbox = [*dc, "exec", "-T", "toolbox"]


def read(*cmd):
    return subprocess.check_output(cmd, text=True, timeout=15).strip()


def check(*cmd):
    return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15).returncode == 0


def probe(ca, host, path, timeout=5):
    result = read("curl", "-s", "--noproxy", "*", "--cacert", ca, "--max-time", str(timeout),
                  "--resolve", f"{host}.poc.localhost:8443:127.0.0.1", "-o", os.devnull,
                  "-w", "%{http_code} %{redirect_url}", f"https://{host}.poc.localhost:8443/{path}")
    code, _, redirect = result.partition(" ")
    return code, redirect


def ready(name, cid, ca):
    status = read(engine, "inspect", "--format",
                  "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}", cid)
    if status not in ("running", "running healthy"):
        return False
    if name == "mock-idp":
        return check(*toolbox, "curl", "-fsS", "--max-time", "5", "--noproxy", "*",
                     "--connect-to", ":8443:gateway:8443", "--cacert", "/poc-volumes/trust/gateway.pem",
                     "https://sso.poc.localhost:8443/mockidp/jwks")
    if name == "relay":
        return check(*toolbox, "python", "-c", "import socket; socket.create_connection(('relay', 8080), 3).close()")
    if name in {"toolbox", "kcp", "mock-metrics"}:
        if not check(*toolbox, "kubectl", "--request-timeout=5s", "-n", "poc", "get", "httproute", "keycloak"):
            return False
        if not check(*toolbox, "kubectl", "--request-timeout=5s", "get", "--raw",
                     "/apis/metrics.k8s.io/v1beta1/namespaces/poc/pods"):
            return False
    paths = {
        "gateway": "httpbun/get", "extension": "httpbun/get", "httpbun": "httpbun/get",
        "rls": "app/quota", "valkey": "app/quota", "mail": "mail/",
        "aspire": "aspire/structuredlogs", "headlamp": "headlamp/",
        "scim-ui": "scim/oauth2/authorization/auth0", "grouper-web": "grouper/grouper/",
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
        if name in {"postgres", "aspire", "scim-ui", "grouper-web", "backstage"}:
            return code in {"302", "303"} and redirect.startswith(
                "https://sso.poc.localhost:8443/realms/world/protocol/openid-connect/auth?")
        if name == "headlamp":
            return code in {"302", "303"}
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
    statuses = read(engine, "inspect", "--format", "{{.Name}} {{.State.Status}}", *ids.values())
    failed = [line for line in statuses.splitlines() if not line.endswith(" running")]
    if failed:
        raise SystemExit("Unexpected container state: " + ", ".join(failed))


def late_keycloak(ids, ca):
    backstage = ids["backstage"]
    keycloak = ids["keycloak"]
    try:
        subprocess.run([engine, "stop", keycloak], check=True)
        subprocess.run([engine, "restart", backstage], check=True)
        started = read(engine, "inspect", "--format", "{{.State.StartedAt}}", backstage)
        subprocess.run([*toolbox, "poc-runtime", "wait-backstage"], check=True)
        code, _ = probe(ca, "backstage", "api/auth/oidc/start?env=production", timeout=12)
        if not code.startswith("5"):
            raise SystemExit(f"Expected failed OIDC discovery, received {code}")
        print("Backstage started and login failed while Keycloak was down", flush=True)
    finally:
        subprocess.run([engine, "start", keycloak], check=True)
    wait_for("keycloak", keycloak, ca)
    wait_for("backstage", backstage, ca)
    if started != read(engine, "inspect", "--format", "{{.State.StartedAt}}", backstage):
        raise SystemExit("Backstage restarted during recovery")
    print("Login redirects recovered without restarting Backstage", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=secrets.randbits(32))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--only", help="Restart just one service but verify the full stack")
    mode.add_argument("--stack", action="store_true", help="Stop and start all containers in Compose dependency order")
    mode.add_argument("--late-keycloak", action="store_true", help="Start Backstage while Keycloak is down")
    args = parser.parse_args()
    # Compose does not guarantee a stable service order between invocations.
    services = sorted(read(*dc, "config", "--services").splitlines())
    ids = {name: read(*dc, "ps", "-q", name) for name in services}
    missing = [name for name, cid in ids.items() if not cid]
    if missing:
        raise SystemExit("Start the complete stack first. Missing " + ", ".join(missing))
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
            print("Stopping and starting the stack in dependency order", flush=True)
            subprocess.run([*dc, "stop", *services], check=True)
            subprocess.run([*dc, "start", *services], check=True)
        for name in order:
            check_running(ids)
            start = time.monotonic()
            print("Restarting", name, flush=True)
            subprocess.run([engine, "restart", "--time", "0", ids[name]], check=True, stdout=subprocess.DEVNULL)
            time.sleep(1)
            wait_for(name, ids[name], ca.name, consecutive=3 if name == "postgres" else 1)
            print(f"{name} ready in {time.monotonic() - start:.1f}s", flush=True)
        for name in services:
            wait_for(name, ids[name], ca.name)
        check_running(ids)
        print("All services recovered without running bootstrap", flush=True)


if __name__ == "__main__":
    main()
