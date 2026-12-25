"""Render portal policies and keep the last deployment until Grouper accepts a change."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

import yaml

from . import permissions, roster, scim, tool_clients, tool_routes
from .kube import oidc_secret

CONFIG = Path("/run/configmaps/portal")
STATE = Path("/var/lib/poc/kube")
KEYCLOAK = Path("/opt/poc/keycloak")
GROUPER = Path("/opt/poc/grouper")
OUTPUTS = ("applications.yaml", "tools.yaml", "components.yaml", "notifications.json",
           "provisioning.properties", "permissions.json")


def read_components(source: str):
    manifest = CONFIG / "permissions.yaml"
    if source == "file":
        # Fail on duplicate YAML keys before kubectl converts the manifests to JSON.
        expected = permissions.load(manifest)
        roster.validate_catalog(expected)
        subprocess.run(["kubectl", "apply", "--server-side", "--validate=strict",
                        "-f", CONFIG / "components.yaml", "-f", CONFIG / "scim-connections.yaml", "-f", manifest], check=True)
    elif source != "cluster":
        raise ValueError("PORTAL_CATALOG_SOURCE must be file or cluster")
    response = subprocess.check_output([
        "kubectl", "-n", "portal", "get",
        "components.portal.syscall.io,accesspolicies.portal.syscall.io,scimconnections.portal.syscall.io", "-o", "json",
    ])
    resources = json.loads(response)["items"]
    if source == "file":
        # Never import an unrelated object from the namespace or silently omit a requested component.
        indexed = {(obj["kind"], obj["metadata"]["name"]): obj for obj in resources}
        resources = [indexed[(kind, name)] for kind, group in permissions.CATALOG_KINDS.items()
                     for name in expected[group]]
    return permissions.catalog(resources)


def publish(path, text):
    pending = path.with_suffix(".tmp")
    pending.write_text(text, encoding="utf-8")
    pending.replace(path)


def provisioning(directories: dict, root: Path) -> str:
    targets = (root / "scim-targets.properties").read_text().splitlines(keepends=True)
    template = (root / "scim-provisioner.properties").read_text()
    jobs = (root / "scim-jobs.properties").read_text()
    generic = (root / "scim-generic.properties").read_text()
    # Workflows grant memberships at 0/15 seconds. A full sync starting before
    # commit can miss the grant and cause the incremental job to skip its event.
    interval = permissions.SCIM_INCREMENTAL_INTERVAL
    schedule = {target: entry["syncSchedule"] for target, entry in directories.items() if "syncSchedule" in entry}
    # Place full syncs between workflow runs. Spread them across the minute
    # before reusing a slot, keeping the remaining offsets for incremental work.
    occupied = {offset % interval for tasks in schedule.values() for _, offset in tasks.values()}
    full_offsets = set(permissions.SCIM_FULL_SYNC_OFFSETS) - occupied or set(permissions.SCIM_FULL_SYNC_OFFSETS)
    full_slots = [second for second in range(60) if second % interval in full_offsets]
    incremental_slots = sorted(set(range(1, interval)) - occupied - full_offsets)
    for i, target in enumerate(sorted(directories.keys() - schedule.keys())):
        full = full_slots[i % len(full_slots)]
        steps = [step for step in incremental_slots if step != full % interval] or [
            step for step in range(1, interval) if step != full % interval]
        schedule[target] = {"full": (permissions.SCIM_FULL_INTERVAL, full),
                            "incremental": (interval, steps[i % len(steps)])}
    result = []
    for target, directory in directories.items():
        prefix = f"provisioner.{target}."
        service = directory["service"]
        full_interval, full_offset = schedule[target]["full"]
        incremental_interval, incremental_offset = schedule[target]["incremental"]
        hour, within_hour = divmod(full_offset, 3600)
        minute, second = divmod(within_hour, 60)
        full_minutes, full_hours = str(minute), "*"
        if full_interval < 3600:
            full_minutes = f"{minute}/{full_interval // 60}"
        elif full_interval > 3600:
            full_hours = str(hour) if full_interval == 86400 else f"{hour}/{full_interval // 3600}"
        incremental_seconds = (str(incremental_offset) if incremental_interval == 60
                               else f"{incremental_offset}/{incremental_interval}")
        url = directory.get("url") or permissions.sandbox_scim_url(directory["workspace"])
        result.append(jobs.format(target=target, service=service, url=url,
                                  config=service.replace("-", "_"), full=f"{second} {full_minutes} {full_hours}",
                                  incremental=incremental_seconds))
        profile = directory.get("profile", "standard")
        profile_prefix = profile + "."
        overrides = "".join(line.removeprefix(profile_prefix) for line in targets if line.startswith(profile_prefix))
        if profile == "awsIdentityCenter":
            result.append(f"grouper.wsBearerToken.{service.replace('-', '_')}.scimAwsIdentityCenter = true\n")
        defaults = "" if profile == "awsIdentityCenter" else generic
        result.append(re.sub(r"^(?=[a-zA-Z])", prefix, defaults + template + overrides, flags=re.M))
        # Grouper stores id separately. The portal needs active even with no optional profile fields.
        attrs = [{"name": "userName"}, {"name": "externalId"}, {"name": "active", "type": "boolean"}]
        for field in directory["attributes"]:
            attrs.append({k: field[k] for k in ("name", "path") if k in field})
        result.append(prefix + "nativeAttributesEntities = " + json.dumps(attrs) + "\n")
    return "\n".join(result)


def membership_filter(groups):
    # Application IDs passed the catalog's alphanumeric identifier check.
    return " or ".join(f"event.groupName eq '{group}'" for group in groups) or "false"


def render(data: dict) -> dict[str, str]:
    apps = data["applications"]
    clients = tool_clients.render(apps, KEYCLOAK)
    gateway_apps = {name: app for name, app in apps.items() if app["client"] not in tool_clients.NATIVE_CLIENTS}
    tools = tool_routes.render(gateway_apps, data["directories"], CONFIG)
    scim = provisioning(data["directories"], GROUPER)
    groups = data["slackGroups"]
    applications = sorted(name for name, request in data["requests"].items() if "client" in request)
    return {
        "applications.yaml": yaml.safe_dump(clients),
        "tools.yaml": yaml.safe_dump_all(tools, allow_unicode=True),
        "components.yaml": yaml.safe_dump_all(permissions.backstage(data), allow_unicode=True),
        "notifications.json": json.dumps(groups),
        "provisioning.properties": (
            scim + f"\nportal.slack.groups = {membership_filter(groups)}\n"
            f"portal.rabbitmq.groups = {membership_filter(applications)}\n"
        ),
        "permissions.json": json.dumps(permissions.render(data), ensure_ascii=False),
    }


def discard(candidate: Path):
    if candidate.is_dir():
        for name in OUTPUTS:
            (candidate / name).unlink(missing_ok=True)
        candidate.rmdir()


def promote():
    candidate = STATE / "candidate"
    if not candidate.is_dir():
        return
    # Never reread the cluster here. Publish exactly the files checked by this seed run.
    files = {name: (candidate / name).read_text(encoding="utf-8") for name in OUTPUTS}
    for name, contents in files.items():
        publish(STATE / name, contents)
    discard(candidate)


def sync():
    candidate = STATE / "candidate"
    discard(candidate)
    deployed = STATE / "permissions.json"
    active = json.loads(deployed.read_bytes()) if deployed.exists() else None
    approved_apps = {row["name"]: row for row in active["requests"].values() if "client" in row} if active else {}
    clients = {app["client"] for app in approved_apps.values()}
    if active is not None and os.environ.get("POC_GROUPER") != "true":
        # A core or SSO restart cannot check pending requests or unreturned grants.
        roster.validate_catalog(active)
        for client in clients - {"rabbitmq"}:
            oidc_secret(client)
        # Update client settings for approved apps while keeping their role and group bindings.
        path = STATE / "applications.yaml"
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        updated = tool_clients.render(approved_apps, KEYCLOAK)["clients"]
        if document["clients"] != updated:
            document["clients"] = updated
            publish(path, yaml.safe_dump(document))
        print("Keeping deployed access policies until the next Grouper startup")
        return

    data = read_components(os.environ.get("PORTAL_CATALOG_SOURCE", "file"))
    # The server may include reviewers managed outside the local manifests.
    roster.validate_catalog(data)
    for directory in data["directories"].values():
        if "secretRef" in directory:
            scim.bearer_token(directory)
    files = render(data)
    # Reject invalid routes before they can become the active catalog on disk.
    if active is None or (STATE / "tools.yaml").read_text(encoding="utf-8") != files["tools.yaml"]:
        subprocess.run(["kubectl", "apply", "--server-side", "--dry-run=server", "--validate=strict", "-f", "-"],
                       input=files["tools.yaml"].encode(), stdout=subprocess.DEVNULL, check=True)
    for client in (clients | {app["client"] for app in data["applications"].values()}) - {"rabbitmq"}:
        oidc_secret(client)
    if active is None:
        # An initial installation has no existing grants or routes to preserve.
        for name, contents in files.items():
            publish(STATE / name, contents)
    elif any((STATE / name).read_text(encoding="utf-8") != contents for name, contents in files.items()):
        candidate.mkdir()
        for name, contents in files.items():
            (candidate / name).write_text(contents, encoding="utf-8")
        print("Staged updated access policies for Grouper validation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--promote", action="store_true", help="Publish the candidate after a successful Grouper seed")
    if parser.parse_args().promote:
        promote()
    else:
        sync()
