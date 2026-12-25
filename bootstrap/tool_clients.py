"""Render the world realm fragment for applications in portal/config/permissions.yaml."""

from pathlib import Path
from string import Template

import yaml

NATIVE_CLIENTS = {"vaultwarden", "rabbitmq", "openbao"}
ADMIN_GROUPS = {"rabbitmq": "RabbitMQ Administrators", "openbao": "OpenBao Administrators"}


def render(applications: dict, root: Path) -> dict:
    """Use the validated application names and client IDs from the permissions catalog."""
    realm = root / "realms/world"
    gateway = Template((realm / "application.yaml").read_text(encoding="utf-8"))
    clients, roles, groups = [], {}, []
    for name, application in applications.items():
        client = application["client"]
        template = gateway
        if client in NATIVE_CLIENTS:
            template = Template((realm / f"application-{client}.yaml").read_text(encoding="utf-8"))
        clients.append(yaml.safe_load(template.substitute(name=name, client=client)))
        roles[client] = [{"name": "signin"}]
        groups.append({"name": "Portal-" + name, "clientRoles": {client: ["signin"]}})
        if client in ADMIN_GROUPS:
            roles[client].append({"name": "administrator"})
            groups.append({"name": ADMIN_GROUPS[client], "clientRoles": {client: ["signin", "administrator"]}})
    return {
        "realm": "world",
        "clients": clients,
        "roles": {"client": roles},
        "groups": [{"name": "ldap", "subGroups": groups}],
    }
