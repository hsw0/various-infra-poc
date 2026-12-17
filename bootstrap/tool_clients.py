"""Render the world realm fragment for applications in config/permissions.yaml."""

from pathlib import Path
from string import Template

import yaml


def render(applications: dict, root: Path) -> dict:
    """Use the validated application names and client IDs from the permissions catalog."""
    template = Template((root / "realms/world/application.yaml").read_text(encoding="utf-8"))
    clients, roles, groups = [], {}, []
    for name, application in applications.items():
        client = application["client"]
        clients.append(yaml.safe_load(template.substitute(name=name, client=client)))
        roles[client] = [{"name": "restricted-access"}]
        groups.append({"name": "Portal-" + name, "clientRoles": {client: ["restricted-access"]}})
    return {
        "realm": "world",
        "clients": clients,
        "roles": {"client": roles},
        "groups": [{"name": "ldap", "subGroups": groups}],
    }
