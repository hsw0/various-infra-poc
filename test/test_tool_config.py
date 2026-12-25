"""Check the path from an approved Grouper request to its Gateway application."""

from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.parse import urljoin, urlsplit
from uuid import NAMESPACE_URL, uuid5

import yaml

from bootstrap import permissions, sync_access, tool_clients, tool_routes


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "portal/config"
KEYCLOAK = ROOT / "keycloak/mounts"
WORLD = KEYCLOAK / "realms/world"


def route_ref(name):
  return {"group": "gateway.networking.k8s.io", "kind": "HTTPRoute", "name": name}


class ToolConfig(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    catalog = permissions.load(CONFIG / "permissions.yaml")
    cls.apps = catalog["applications"]
    cls.requests = permissions.render(catalog)["requests"]
    with patch.multiple(sync_access, CONFIG=CONFIG, KEYCLOAK=KEYCLOAK, GROUPER=ROOT / "grouper/templates"):
      rendered = sync_access.render(catalog)
    cls.keycloak = yaml.safe_load(rendered["applications.yaml"])
    cls.provisioning = rendered["provisioning.properties"]
    resources = {"HTTPRoute": {}, "SecurityPolicy": {}, "EnvoyExtensionPolicy": {}}
    for obj in yaml.safe_load_all(rendered["tools.yaml"]):
      configs = resources[obj["kind"]]
      name = obj["metadata"]["name"]
      if obj["metadata"]["namespace"] != "poc-gateway" or name in configs:
        raise AssertionError(f"Unexpected namespace or duplicate {obj['kind']} {name}")
      configs[name] = obj["spec"]
    cls.routes = resources["HTTPRoute"]
    cls.scim = cls.routes.pop("scim")
    cls.policies = resources["SecurityPolicy"]
    (cls.pages,) = resources["EnvoyExtensionPolicy"].values()
    cls.lua = cls.pages["lua"][0]["inline"]
    realm = yaml.safe_load((WORLD / "profile.yaml").read_bytes())
    cls.issuer = realm["attributes"]["frontendUrl"] + "/realms/" + realm["realm"]

  def assert_local_route(self, name, *paths):
    route = self.routes[name]
    self.assertEqual(route["parentRefs"], [{"name": "example", "sectionName": "https"}])
    (rule,) = route["rules"]
    self.assertFalse(rule.get("backendRefs"))
    self.assertCountEqual(rule["matches"], [{"path": {"type": "Exact", "value": path}} for path in paths])

  def test_approved_groups_open_their_own_app(self):
    (ldap,) = self.keycloak["groups"]
    self.assertEqual(ldap["name"], "ldap")
    roles = {g["name"]: g["clientRoles"] for g in ldap["subGroups"]}
    clients = {client["clientId"]: client for client in self.keycloak["clients"]}
    grants = {group: row["directoryGroup"] for group, row in self.requests.items() if "directoryGroup" in row}
    self.assertCountEqual(grants, ["access:" + name for name in self.apps])
    self.assertCountEqual(roles, [*grants.values(), *tool_clients.ADMIN_GROUPS.values()])
    self.assertCountEqual(clients, [app["client"] for app in self.apps.values()])
    self.assertEqual(len(self.policies), len(self.apps) - len(tool_clients.NATIVE_CLIENTS))
    for name, spec in self.apps.items():
      with self.subTest(application=name):
        app = spec["client"]
        directory = grants["access:" + name]
        self.assertEqual(directory, "Portal-" + name)
        self.assertEqual(roles[directory], {app: ["signin"]})
        client_roles = [{"name": "signin"}]
        if app in tool_clients.ADMIN_GROUPS:
          client_roles.append({"name": "administrator"})
          self.assertEqual(roles[tool_clients.ADMIN_GROUPS[app]], {app: ["signin", "administrator"]})
        self.assertEqual(self.keycloak["roles"]["client"][app], client_roles)
        client = clients[app]
        self.assertEqual(name, client["name"])
        self.assertEqual(client["baseUrl"], spec["url"])
        home = urlsplit(client["baseUrl"])
        route = "tool-" + app
        if app in tool_clients.NATIVE_CLIENTS:
          self.assertNotIn(route, self.policies)
          self.assertNotIn(route, self.routes)
          continue
        self.assertEqual(self.routes[route]["hostnames"], [home.hostname])
        policy = self.policies[route]
        self.assertEqual(policy["targetRefs"], [route_ref(route)])
        oidc = policy["oidc"]
        self.assertEqual(oidc["clientID"], client["clientId"])
        self.assertEqual(client["attributes"]["access.token.lifespan"], "60")
        self.assertIs(oidc["refreshToken"], False)
        vault_key = client["secret"].removeprefix("${vault.").removesuffix("}")
        self.assertEqual(oidc["clientSecret"], {"name": vault_key + "-client"})
        self.assertEqual([oidc["redirectURL"]], client["redirectUris"])
        self.assert_local_route(route, home.path, urlsplit(oidc["redirectURL"]).path, oidc["logoutPath"])
        self.assertIn(f'href="{oidc["logoutPath"]}"', self.lua)
        landing = urljoin(client["baseUrl"], "/signed-out")
        self.assertEqual(client["attributes"]["post.logout.redirect.uris"], landing)
        self.assertEqual(self.routes["signed-out-" + app]["hostnames"], [home.hostname])

  def test_gateway_serves_every_scim_target(self):
    route = self.scim
    self.assertCountEqual([ref["sectionName"] for ref in route["parentRefs"]], ["https", "internal"])
    *rules, deny = route["rules"]
    self.assertEqual(deny["matches"], [{"path": {"type": "PathPrefix", "value": "/ws"}}])
    self.assertNotIn("backendRefs", deny)
    self.assertEqual(deny["filters"][0]["extensionRef"]["name"], "catch-all-response")
    for rule in rules:
      self.assertEqual([ref["name"] for ref in rule["backendRefs"]], ["scim"])
      self.assertIn("Cookie", rule["filters"][0]["requestHeaderModifier"]["remove"])
    paths = [match["path"] for rule in rules for match in rule["matches"]]
    endpoints = [urlsplit(line.split("=", 1)[1].strip()) for line in self.provisioning.splitlines() if ".endpoint =" in line]
    self.assertTrue(endpoints)
    self.assertCountEqual(route["hostnames"], {url.hostname for url in endpoints})
    self.assertCountEqual(paths, [{"type": "PathPrefix", "value": url.path} for url in endpoints])

  def test_only_the_ui_catchall_is_static(self):
    resources = yaml.safe_load_all((ROOT / "gateway/config/routes/grouper.yml").read_bytes())
    routes = {obj["metadata"]["name"]: obj["spec"] for obj in resources if obj["kind"] == "HTTPRoute"}
    self.assertNotIn("scim", routes)
    ui = routes["scim-ui"]
    self.assertEqual(ui["hostnames"], self.scim["hostnames"])
    self.assertEqual(ui["parentRefs"], [{"name": "example", "sectionName": "https"}])
    (rule,) = ui["rules"]
    self.assertNotIn("matches", rule)
    self.assertEqual([ref["name"] for ref in rule["backendRefs"]], ["scim-ui"])

  def test_only_registered_workspaces_are_routed_even_without_tool_apps(self):
    def directories(count):
      return {str(i): {"workspace": str(uuid5(NAMESPACE_URL, f"test-{i}"))} for i in range(count)}

    for count, batches in [(0, []), (1, [1]), (64, [64]), (65, [64, 1]), (127, [64, 63])]:
      with self.subTest(workspaces=count):
        registered = directories(count)
        (route,) = tool_routes.render({}, registered, CONFIG)
        *rules, deny = route["spec"]["rules"]
        self.assertEqual(deny, self.scim["rules"][-1])
        self.assertEqual([len(rule["matches"]) for rule in rules], batches)
        self.assertCountEqual([match["path"] for rule in rules for match in rule["matches"]],
                              [{"type": "PathPrefix", "value": f"/ws/{d['workspace']}/scim/v2"}
                               for d in registered.values()])
    with self.assertRaisesRegex(ValueError, "127"):
      tool_routes.render({}, directories(128), CONFIG)

  def test_id_token_and_local_session(self):
    # Envoy supplies S256 automatically. test/tool-access.ts checks the actual authorization redirect.
    for name, policy in self.policies.items():
      with self.subTest(policy=name):
        oidc = policy["oidc"]
        provider = oidc["provider"]
        self.assertEqual(provider["issuer"], self.issuer)
        endpoints = self.issuer + "/protocol/openid-connect/"
        self.assertEqual(provider["authorizationEndpoint"], endpoints + "auth")
        self.assertEqual(provider["tokenEndpoint"], endpoints + "token")
        self.assertNotIn("endSessionEndpoint", provider)
        self.assertNotIn("cookieDomain", oidc)
        keys = ("accessToken", "idToken", "oauthHmac", "oauthExpires")
        cookies = {oidc["cookieNames"][key] for key in keys}
        self.assertEqual(len(cookies), len(keys))
        self.assertTrue(all(cookie.startswith("__Host-") for cookie in cookies))
        self.assertIn("profile", oidc["scopes"])
        self.assertFalse(oidc["passThroughAuthHeader"])
        (jwt,) = policy["jwt"]["providers"]
        self.assertEqual(jwt["issuer"], self.issuer)
        self.assertEqual(jwt["audiences"], [oidc["clientID"]])
        self.assertEqual(jwt["remoteJWKS"]["uri"], endpoints + "certs")
        self.assertEqual(jwt["remoteJWKS"]["backendRefs"], provider["backendRefs"])
        self.assertEqual(jwt["extractFrom"], {"headers": [{"name": oidc["forwardIDToken"]["header"]}]})
        (claim,) = jwt["claimToHeaders"]
        self.assertEqual(claim["claim"], "preferred_username")
        self.assertIn(f'request:get("{claim["header"]}")', self.lua)

  def test_signed_out_page_does_not_restart_login(self):
    landings = ["signed-out-" + app["client"] for app in self.apps.values()
                if app["client"] not in tool_clients.NATIVE_CLIENTS]
    self.assertCountEqual(self.routes, [*self.policies, *landings])
    for name in landings:
      self.assert_local_route(name, "/signed-out")
    self.assertCountEqual(self.pages["targetRefs"], [route_ref(name) for name in self.routes])
    (backstage,) = yaml.safe_load((WORLD / "clients/backstage.yaml").read_bytes())["clients"]
    self.assertIn(f'href="{backstage["baseUrl"]}"', self.lua)
    self.assertRegex(self.lua, r'\["cache-control"\]\s*=\s*"no-store"')

  def test_more_than_sixteen_apps_have_distinct_logout_routes(self):
    apps = {f"app{i}": {"client": f"app{i}", "title": str(i)} for i in range(17)}
    *resources, pages, _ = tool_routes.render(apps, {}, CONFIG)
    routes = {r["metadata"]["name"]: r["spec"] for r in resources if r["kind"] == "HTTPRoute"}
    self.assertCountEqual(pages["spec"]["targetRefs"], [route_ref(name) for name in routes])
    for app in apps:
      self.assertEqual(routes["signed-out-" + app]["hostnames"], [app + ".poc.localhost"])

  def test_application_replacement_and_escaped_title(self):
    app = {"client": "support-desk", "title": '고객 "지원" & <상담>\\처리\n$tools'}
    route, landing, policy, pages, scim = tool_routes.render({"Support": app}, {}, CONFIG)
    self.assertEqual(route["spec"]["hostnames"], ["support-desk.poc.localhost"])
    self.assertEqual(landing["spec"]["hostnames"], route["spec"]["hostnames"])
    self.assertEqual(policy["spec"]["targetRefs"], [route_ref("tool-support-desk")])
    self.assertEqual(pages["spec"]["targetRefs"],
                     [route_ref("tool-support-desk"), route_ref("signed-out-support-desk")])
    lua = pages["spec"]["lua"][0]["inline"]
    self.assertIn(r'["support-desk.poc.localhost"] = {id = "support-desk", '
                  r'title = "고객 &quot;지원&quot; &amp; &lt;상담&gt;\\처리\n$tools"}', lua)
    self.assertNotIn("<상담>", lua)
    self.assertEqual(scim["spec"]["rules"], [self.scim["rules"][-1]])
