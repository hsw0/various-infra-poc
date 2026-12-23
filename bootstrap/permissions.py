"""Validate the staff access catalog and derive Grouper's deployment input."""
from pathlib import Path
import re
import uuid
from urllib.parse import urlsplit

import yaml

from .roster import valid_login

# Keep the built-in service contracts while allowing additional SCIM directories.
REQUIRED_POLICIES = {
    "aws": {"permissions"}, "chatgpt": {"seats"}, "figma": {"permissions", "seats"}, "slack": {"accountProvisioningGroup"},
}
BUILTIN_SEATS = {"chatgpt": {"Enterprise"}, "figma": {"View", "Collab", "Dev", "Full"}}
SCIM_VENDOR_BINDINGS = {"aws": "awsIamIdC", "slack": "slackDirectory"}
APPLICATION_NOTIFICATIONS = {("MembershipChanged", "Slack")}
SCIM_INCREMENTAL_INTERVAL = 15
SCIM_FULL_SYNC_OFFSETS = range(4, 12)
SEAT_CODE = re.compile(r"[A-Za-z][A-Za-z0-9]{0,31}")
IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9]{0,47}")
COMPONENT_NAME = re.compile(r"[a-z][a-z0-9-]{0,45}[a-z0-9]")
WORKSPACE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# AccessPolicy metadata follows the Kubernetes DNS subdomain rule. Only Component names become hosts.
POLICY_NAME = re.compile(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*")
ORG_GROUP = re.compile(r"access:org:(division|department|team)-[\w.-]{1,48}")
RESERVED = {
    "account", "account-console", "admin-cli", "app", "aspire", "aspire-dashboard", "backstage",
    "broker", "client", "gateway", "grouper", "grouper-notifications", "headlamp", "httpbun", "idp", "jwks", "kubernetes",
    "load", "local", "mail", "realm-management", "scim", "scim-ui", "security-admin-console",
    "shedding-client", "signed-out", "sso", "sso-admin", "pages", "workload-api", "workload-probe",
}


class CatalogLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value) or not all(isinstance(key, str) for key in result):
            raise ValueError(f"Duplicate or non-text permission key near line {node.start_mark.line + 1}")
        return result


def fields(obj, path, required, optional=()):
    if not isinstance(obj, dict) or set(required) - obj.keys() or obj.keys() - set(required) - set(optional):
        raise ValueError(f"{path}: expected {sorted(required)}, optional {sorted(optional)}")


def check_ids(values, path):
    if (not isinstance(values, list) or not values or not all(map(valid_login, values))
            or len(values) != len(set(values))):
        raise ValueError(f"{path}: expected distinct AD login IDs")


def check_text(value, path):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value) > 500 or any(
        s in value for s in ("${", "<", ">")
    ):
        raise ValueError(f"{path}: expected a single line of plain text")


def text_fields(row, path, keys):
    for key in keys:
        check_text(row[key], f"{path}.{key}")


def check_component(name, spec):
    common = {"title", "description", "owner", "type", "lifecycle"}
    fields(spec, name, common, ("providesApis", "keywords", "placeholder", "icon", "url", "scim"))
    text_fields(spec, name, common | ({"placeholder", "icon"} & spec.keys()))
    if len(spec["owner"]) > 63 or not re.fullmatch(r"[A-Za-z0-9]+([._-][A-Za-z0-9]+)*", spec["owner"]):
        raise ValueError(f"{name}: invalid owner")
    if "icon" in spec and not re.fullmatch(r"[a-z0-9-]+", spec["icon"]):
        raise ValueError(f"{name}: invalid icon")
    if "url" in spec:
        url = spec["url"]
        check_text(url, f"{name}.url")
        try:
            link = urlsplit(url)
            valid = (url.startswith("https://") and link.hostname and link.username is None and
                     (link.port is None or link.port > 0) and
                     not any(c.isspace() or c == "\\" for c in url))
        except ValueError:
            valid = False
        if not valid:
            raise ValueError(f"{name}.url: expected an absolute HTTPS URL without credentials")
    for field in ("keywords", "providesApis"):
        values = spec.get(field, [])
        if not isinstance(values, list):
            raise ValueError(f"{name}.{field}: expected a list of strings")
        for i, value in enumerate(values):
            check_text(value, f"{name}.{field}[{i}]")
        if len(set(values)) != len(values):
            raise ValueError(f"{name}.{field}: duplicate entry")


def scim_directories(systems):
    """Resolve a distinct connector, local workspace and profile for each service."""
    directories = {}
    provisioners = {"membershipbudget"}
    workspaces = set()
    labels = set()
    reserved = {"id", "username", "externalid", "active", "password"}
    for name, component in systems.items():
        spec = component["spec"]
        if "scim" not in spec:
            if name in REQUIRED_POLICIES:
                raise ValueError(f"{name}: missing SCIM directory")
            continue
        config = spec["scim"]
        fields(config, name, ("provisioner",), ("workspace", "directory", "attributes", "syncSchedule"))
        target = config["provisioner"]
        if not isinstance(target, str) or not IDENTIFIER.fullmatch(target) or target.lower() in provisioners:
            raise ValueError(f"{name}: invalid, reserved or duplicate provisioner")
        vendor = SCIM_VENDOR_BINDINGS.get(name)
        if vendor and target != vendor:
            raise ValueError(f"{name}: expected vendor provisioner {vendor}")
        provisioners.add(target.lower())
        workspace = config.get("workspace", str(uuid.uuid5(uuid.NAMESPACE_URL, "https://scim.poc.localhost/" + name)))
        if not isinstance(workspace, str) or not WORKSPACE.fullmatch(workspace) or workspace in workspaces:
            raise ValueError(f"{name}: invalid or duplicate SCIM workspace")
        workspaces.add(workspace)
        directory = config.get("directory", spec["title"])
        check_text(directory, f"{name}.directory")
        if len(directory) > 255:
            raise ValueError(f"{name}: SCIM directory name must fit in 255 characters")
        label = directory.strip().casefold()
        if label in labels:
            raise ValueError(f"{name}: duplicate SCIM directory name")
        labels.add(label)
        attrs = config.get("attributes", [])
        if not isinstance(attrs, list):
            raise ValueError(f"{name}: expected a list of SCIM attributes")
        seen = reserved.copy()
        for field in attrs:
            fields(field, name, ("name", "label"), ("path",))
            text_fields(field, name, ("name", "label"))
            key = field["name"]
            path = field.get("path", "/" + key)
            if (not IDENTIFIER.fullmatch(key) or key.lower() in seen
                    or not isinstance(path, str) or not re.fullmatch(r"(/[A-Za-z0-9_.:-]+)+", path)
                    or path.split("/")[1].lower() in reserved):
                raise ValueError(f"{name}: invalid or duplicate SCIM attribute {key}")
            seen.add(key.lower())
        directories[target] = dict(service=name, workspace=workspace, name=spec["title"],
                                   directory=directory, attributes=attrs)
        if "syncSchedule" in config:
            schedule = config["syncSchedule"]
            fields(schedule, f"{name}.scim.syncSchedule", ("fullSecond", "incrementalOffset"))
            full, incremental = schedule["fullSecond"], schedule["incrementalOffset"]
            if (type(full) is not int or not 0 <= full < 60
                    or full % SCIM_INCREMENTAL_INTERVAL not in SCIM_FULL_SYNC_OFFSETS
                    or type(incremental) is not int or incremental not in range(SCIM_INCREMENTAL_INTERVAL)
                    or full % SCIM_INCREMENTAL_INTERVAL == incremental):
                raise ValueError(f"{name}.scim.syncSchedule: expected separate full and incremental sync slots")
            directories[target]["syncSchedule"] = schedule
    return directories


def load(path: Path) -> dict:
    files = (path.with_name("components.yaml"), path)
    return catalog([doc for file in files for doc in yaml.load_all(file.read_bytes(), Loader=CatalogLoader)])


def index_resources(resources):
    kinds = {"Component": {}, "AccessPolicy": {}}
    for resource in resources:
        if not isinstance(resource, dict) or not isinstance(resource.get("metadata"), dict) or not isinstance(
            resource.get("spec"), dict
        ):
            raise ValueError("Expected a catalog resource with metadata and spec")
        kind = resource.get("kind")
        meta = resource["metadata"]
        name = meta.get("name")
        if (resource.get("apiVersion") != "portal.syscall.io/v1alpha1" or kind not in ("Component", "AccessPolicy")
                or meta.get("namespace") != "portal" or not isinstance(name, str)
                or (kind == "Component" and not COMPONENT_NAME.fullmatch(name))
                or (kind == "AccessPolicy" and (len(name) > 253 or not POLICY_NAME.fullmatch(name)))
                or name in kinds[kind]):
            raise ValueError(f"Unexpected or duplicate {kind}: {name}")
        kinds[kind][name] = resource
    return kinds["Component"], kinds["AccessPolicy"]


def bind_policies(systems, policies):
    """Resolve same-namespace references; reject overlapping grants instead of picking a winner."""
    bindings = {name: {} for name in systems}
    for key, policy in policies.items():
        spec = policy["spec"]
        ref = spec.get("targetRef", {})
        name = ref.get("name") if isinstance(ref, dict) else None
        if (not isinstance(name, str) or name not in systems
                or ref != {"kind": "Component", "group": "portal.syscall.io", "name": name}
                or len(spec) != 2):
            raise ValueError(f"{key}: expected one policy and a local Component targetRef")
        field = next(k for k in spec if k != "targetRef")
        value = spec[field]
        if field == "permissions":
            if not isinstance(value, list) or not value:
                raise ValueError(f"{key}: expected a nonempty permission list")
            bindings[name].setdefault(field, []).extend(value)
        elif field in bindings[name]:
            raise ValueError(f"{key}: duplicate {field} policy for {name}")
        else:
            bindings[name][field] = value
    return bindings


def request_rules(request, path, *, seat=False):
    fields(request, path, ("approvers",), () if seat else ("eligible",))
    check_ids(request["approvers"], path)
    if "eligible" in request and not ORG_GROUP.fullmatch(str(request["eligible"])):
        raise ValueError(f"{path}: expected an organizational group for eligible")
    return request


def seat_settings(name, seats):
    fields(seats, name, ("fulfillment", "request", "options"))
    fulfillment = seats["fulfillment"]
    expected = "manual" if name == "figma" else "groupBudget"
    if fulfillment != expected:
        raise ValueError(f"{name}: expected {expected} seat fulfillment")
    rules = request_rules(seats["request"], name, seat=True)
    options = {}
    if not isinstance(seats["options"], list) or not seats["options"]:
        raise ValueError(f"{name}: expected a nonempty list of seats")
    for seat in seats["options"]:
        fields(seat, name, ("code", "label", "description", "budget"))
        code = seat["code"]
        budget = seat["budget"]
        text_fields(seat, name, ("label", "description"))
        if (not isinstance(code, str) or not SEAT_CODE.fullmatch(code) or code.lower() in {"return", "review"}
                or code in options):
            raise ValueError(f"{name}: invalid or duplicate seat code {code}")
        if (type(budget) is not int or not 0 <= budget <= 21474836
                or (fulfillment == "manual" and code == "View" and budget)):
            raise ValueError(f"{name}: invalid budget for {code}")
        options[code] = {k: seat[k] for k in ("label", "description", "budget")}
    if name in BUILTIN_SEATS and set(options) != BUILTIN_SEATS[name]:
        raise ValueError(f"{name}: expected {sorted(BUILTIN_SEATS[name])} seat codes")
    return dict(group=f"app:{name}:users", fulfillment=fulfillment, seats=options, **rules)


def component_display(spec: dict) -> dict:
    return dict(description=spec["description"], icon=spec.get("icon", "application"), url=spec.get("url"),
                keywords=spec.get("keywords", []),
                placeholder=spec.get("placeholder", "어떤 업무에 필요한지 알려 주세요."))


def catalog(resources: list[dict]) -> dict:
    """Check cross-resource invariants before updating credentials or reviewer groups."""
    systems, policies = index_resources(resources)
    bindings = bind_policies(systems, policies)
    missing = (REQUIRED_POLICIES.keys() | {"grouper"}) - systems.keys()
    if missing:
        raise ValueError(f"Missing required components: {sorted(missing)}")
    for name, resource in systems.items():
        check_component(name, resource["spec"])
    directories = scim_directories(systems)
    services = {name for name, access in bindings.items() if "permissions" in access or "seats" in access}
    reserved = {"org", "directoryloader", "examples", "custom"}
    applications = {}
    slack_groups = []
    products = []
    automatic_services = []
    requests = {}
    for name, resource in systems.items():
        spec = resource["spec"]
        display = component_display(spec)
        access = bindings[name]
        if name in REQUIRED_POLICIES:
            fields(access, name, REQUIRED_POLICIES[name])
        if name == "grouper":
            fields(access, name, ("licenseOperators",))
            check_ids(access["licenseOperators"], name)
        elif "accountProvisioningGroup" in access:
            fields(access, name, ("accountProvisioningGroup",))
            group = access["accountProvisioningGroup"]
            if group != "access:org:Employee" and not ORG_GROUP.fullmatch(str(group)):
                raise ValueError(f"{name}: automatic access must follow an AD organization group")
            if name in reserved or "scim" not in spec:
                raise ValueError(f"{name}: automatic access requires a distinct SCIM directory")
            automatic_services.append(dict(id=name, name=spec["title"], **display, accountProvisioningGroup=group))
        elif name in services:
            if name in reserved or "scim" not in spec:
                raise ValueError(f"{name}: seats and permissions require a distinct SCIM directory")
            if name not in REQUIRED_POLICIES:
                fields(access, name, (), ("seats", "permissions"))
            item = dict(id=name, name=spec["title"], **display)
            if "seats" in access:
                if name == "approvers":
                    raise ValueError("app:approvers is reserved for approval groups")
                item.update(seat_settings(name, access["seats"]))
            products.append(item)
            for row in access.get("permissions", []):
                fields(row, name, ("id", "title", "description", "request"))
                text_fields(row, name, ("title", "description"))
                key = row["id"]
                if (not isinstance(key, str) or not IDENTIFIER.fullmatch(key) or key.lower() == "seats"
                        or f"access:{name}:{key}" in requests):
                    raise ValueError(f"{name}: reserved or duplicate permission ID {key}")
                requests[f"access:{name}:{key}"] = dict(
                    service=name, form=name + key, targets=[spec["scim"]["provisioner"]], title=row["title"],
                    description=row["description"], **request_rules(row["request"], key))
        elif access:
            fields(access, name, ("application",))
            app = access["application"]
            fields(app, name, ("name", "request"), ("notifySlack", "notifications"))
            key = app["name"]
            if (not isinstance(key, str) or not IDENTIFIER.fullmatch(key)
                    or key.lower() in reserved | services
                    or name in RESERVED or key in applications):
                raise ValueError(f"{name}: reserved client or repeated application name")
            applications[key] = dict(client=name, title=spec["title"], **display, **request_rules(app["request"], name))
            group = f"access:{key}"
            requests[group] = dict(**applications[key], name=key, directoryGroup=f"Portal-{key}",
                                   form="request" + key, targets=[])
            if not isinstance(app.get("notifySlack", False), bool):
                raise ValueError(f"{name}: notifySlack must be a boolean")
            notifications = app.get("notifications", [])
            if not isinstance(notifications, list) or ("notifications" in app and "notifySlack" in app):
                raise ValueError(f"{name}: use one application notification field")
            destinations = set()
            for row in notifications:
                fields(row, f"{name}.notifications", ("event", "provider"))
                text_fields(row, f"{name}.notifications", ("event", "provider"))
                destination = (row["event"], row["provider"])
                if destination not in APPLICATION_NOTIFICATIONS or destination in destinations:
                    raise ValueError(f"{name}: expected distinct supported application notifications")
                destinations.add(destination)
            if ("MembershipChanged", "Slack") in destinations or app.get("notifySlack"):
                slack_groups.append(group)

    if len({group.lower() for group in requests}) != len(requests):
        raise ValueError("Group identifiers must be distinct ignoring case")
    forms = [r["form"] for r in requests.values()] + [p["id"] + "Seats" for p in products if "seats" in p]
    if len({form.lower() for form in forms}) != len(forms):
        raise ValueError("Each request needs its own approval group")
    return dict(systems=systems, policies=policies, applications=applications, requests=requests, products=products,
                licenseOperators=bindings["grouper"]["licenseOperators"], directories=directories,
                slackGroups=sorted(slack_groups), automaticServices=automatic_services)


def render(data: dict) -> dict:
    return {key: data[key] for key in ("products", "requests", "licenseOperators", "automaticServices", "directories")}


def backstage(data: dict) -> list[dict]:
    """Only the public Component metadata is published to Backstage's built-in catalog."""
    entities = []
    linked = {policy["spec"]["targetRef"]["name"] for policy in data["policies"].values()}
    for name, resource in data["systems"].items():
        spec = resource["spec"]
        annotations = {"portal.syscall.io/component": f"portal/{name}"}
        allowed = {"github.com/project-slug", "backstage.io/source-location", "backstage.io/view-url",
                   "backstage.io/edit-url"}
        annotations.update({key: value for key, value in resource["metadata"].get("annotations", {}).items()
                            if key in allowed})
        link = {"url": f"https://backstage.poc.localhost:8443/grouper?system={name}", "title": "업무 도구에서 보기"}
        entities.append({
            "apiVersion": "backstage.io/v1alpha1", "kind": "Component",
            "metadata": dict(name=name, title=spec["title"], description=spec["description"],
                             annotations=annotations, links=[link] if name in linked else []),
            "spec": {k: spec[k] for k in ("owner", "type", "lifecycle", "providesApis") if k in spec},
        })
    return entities
