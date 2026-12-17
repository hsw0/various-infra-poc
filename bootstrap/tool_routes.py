"""Render the local Gateway applications from the validated permissions catalog."""
from copy import deepcopy
from html import escape
from itertools import batched
import json
from pathlib import Path
from string import Template

import yaml


def route_ref(route):
    return {"group": "gateway.networking.k8s.io", "kind": "HTTPRoute", "name": route["metadata"]["name"]}


def render(applications: dict, directories: dict, root: Path) -> list[dict]:
    templates = yaml.safe_load((root / "tool-routes.yaml").read_bytes())
    scim = templates["scim"]
    api, deny = scim["spec"]["rules"]
    workspaces = sorted(directory["workspace"] for directory in directories.values())
    # Gateway API v1.6.3 permits 64 matches per rule and 128 per HTTPRoute.
    # Always reserve one match for /ws, even if no workspace is registered.
    if len(workspaces) > 127:
        raise ValueError("The SCIM HTTPRoute supports at most 127 workspaces")
    rules = []
    for batch in batched(workspaces, 64):
        matches = [{"path": {"type": "PathPrefix", "value": f"/ws/{uid}/scim/v2"}} for uid in batch]
        rules.append(dict(deepcopy(api), matches=matches))
    scim["spec"]["rules"] = [*rules, deny]
    if not applications:
        return [scim]

    routes, policies, tools = [], [], []
    for app in applications.values():
        client = app["client"]
        host = f"{client}.poc.localhost"
        route = deepcopy(templates["route"])
        policy = deepcopy(templates["policy"])
        route["metadata"]["name"] = policy["metadata"]["name"] = f"tool-{client}"
        route["spec"]["hostnames"] = [host]
        policy["spec"]["targetRefs"] = [route_ref(route)]
        policy["spec"]["oidc"].update(
            clientID=client, clientSecret={"name": f"{client}-oidc-client"},
            redirectURL=f"https://{host}:8443/.proxy/oauth2/callback",
        )
        policy["spec"]["jwt"]["providers"][0].update(name=client, audiences=[client])
        routes.append(route)
        policies.append(policy)
        # Escape the HTML text first, then quote it for the Lua source. Keep UTF-8 literal.
        title = json.dumps(escape(app["title"]), ensure_ascii=False)
        tools.append(f'  [{json.dumps(host)}] = {{id = {json.dumps(client)}, title = {title}}},')

    landing = templates["signedOut"]
    landing["spec"]["hostnames"] = [route["spec"]["hostnames"][0] for route in routes]
    routes.append(landing)
    pages = templates["pages"]
    pages["spec"]["targetRefs"] = [route_ref(route) for route in routes]
    lua = pages["spec"]["lua"][0]
    lua["inline"] = Template(lua["inline"]).substitute(tools="\n".join(tools))
    return [*routes, *policies, pages, scim]
