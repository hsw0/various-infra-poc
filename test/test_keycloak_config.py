"""Validate the world realm's cross-file references without starting Keycloak."""

from pathlib import Path
import unittest
from urllib.parse import urlsplit

import yaml

from bootstrap import permissions, tool_clients


ROOT = Path(__file__).resolve().parents[1]
MOUNTS = ROOT / "keycloak/mounts"
WORLD = MOUNTS / "realms/world"


def settings(path):
  return yaml.safe_load((WORLD / path).read_text(encoding="utf-8"))


class KeycloakConfig(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.applications = permissions.load(ROOT / "portal/config/permissions.yaml")["applications"]
    cls.tools = {spec["client"]: name for name, spec in cls.applications.items()}
    cls.generated = tool_clients.render(cls.applications, MOUNTS)

  def test_profile_enabled_in_same_import(self):
    profile = settings("profile.yaml")
    self.assertEqual(profile["attributes"]["userProfileEnabled"], "true")
    self.assertEqual(profile["userProfile"]["unmanagedAttributePolicy"], "ADMIN_EDIT")
    (immutable,) = (a for a in profile["userProfile"]["attributes"] if a["name"] == "mS-DS-ConsistencyGuid")
    self.assertEqual(immutable["permissions"]["edit"], [])
    self.assertIn("admin", immutable["permissions"]["view"])
    for path in WORLD.glob("*.yaml"):
      document = settings(path.name)
      if document.get("realm") == "world" and path.name != "profile.yaml":
        self.assertNotIn("attributes", document, path.name)

  def test_login_flows(self):
    auth = settings("authentication.yaml")
    flows = {flow["alias"]: flow for flow in auth["authenticationFlows"]}
    self.assertTrue(flows[auth["browserFlow"]]["topLevel"])
    for idp in settings("identity-providers.yaml")["identityProviders"]:
      if idp["providerId"] == "kubernetes":
        self.assertTrue(idp["hideOnLogin"])
        continue
      self.assertTrue(flows[idp["firstBrokerLoginFlowAlias"]]["topLevel"])
    for flow in flows.values():
      for step in flow["authenticationExecutions"]:
        if step["authenticatorFlow"]:
          self.assertFalse(flows[step["flowAlias"]]["topLevel"])

  def test_headlamp_uses_keycloak_directly_and_preserves_user_rbac(self):
    (client,) = settings("clients/kubernetes.yaml")["clients"]
    self.assertTrue(client["publicClient"])
    self.assertNotIn("secret", client)
    (auth,) = yaml.safe_load((ROOT / "k8s/config/authentication.yaml").read_bytes())["jwt"]
    self.assertEqual(auth["issuer"]["audiences"], [client["clientId"]])
    self.assertIn({"claim": "azp", "requiredValue": client["clientId"]}, auth["claimValidationRules"])
    oidc = yaml.safe_load((ROOT / "headlamp/config/values.yaml").read_bytes())["config"]["oidc"]
    self.assertEqual(oidc["clientID"], client["clientId"])
    endpoints = settings(ROOT / "k8s/config/endpoints.yaml")
    self.assertEqual(oidc["issuerURL"], "${OIDC_ISSUER}")
    self.assertEqual(endpoints["OIDC_ISSUER"], settings("profile.yaml")["attributes"]["frontendUrl"] + "/realms/world")
    self.assertCountEqual(client["redirectUris"], [oidc["callbackURL"], "http://localhost"])
    self.assertTrue(oidc["usePKCE"] and oidc["autoLogin"])
    self.assertNotIn("clientSecret", oidc)
    route = (ROOT / "gateway/config/observability/headlamp.yml").read_text()
    self.assertNotIn("kind: SecurityPolicy", route)
    self.assertNotIn("Cookie", route)

  def test_vaultwarden_links_use_personal_sso(self):
    client = next(c for c in self.generated["clients"] if c["clientId"] == "vaultwarden")
    components = yaml.safe_load_all((ROOT / "portal/config/components.yaml").read_text())
    component = next(c for c in components if c["metadata"]["name"] == "vaultwarden")
    self.assertEqual(client["baseUrl"], component["spec"]["url"])
    self.assertEqual(urlsplit(client["baseUrl"]).fragment,
                     "/sso?identifier=00000000-01DC-01DC-01DC-000000000000")

  def test_service_account_and_client_assertion_bindings(self):
    providers = settings("identity-providers.yaml")["identityProviders"]
    (idp,) = (p for p in providers if p["providerId"] == "kubernetes")
    self.assertTrue(idp["enabled"] and idp["hideOnLogin"])
    self.assertEqual(idp["config"]["issuer"], "https://kubernetes.default.svc.cluster.local")
    api, probe, notifications = settings("workloads.yaml")["clients"]
    self.assertTrue(api["bearerOnly"])
    self.assertEqual(probe["protocolMappers"][0]["config"]["included.client.audience"], api["clientId"])
    (access,) = settings(ROOT / "backstage/mounts/app-config.backend.yaml")["backend"]["auth"]["externalAccess"]
    self.assertEqual(notifications["protocolMappers"][0]["config"]["included.custom.audience"],
                     access["options"]["audience"])
    self.assertEqual(access["options"]["claims"]["azp"], notifications["clientId"])
    self.assertEqual(access["accessRestrictions"], [{"plugin": "notifications"}])
    for client, service, manifest in [(probe, "tests", "deployment.yaml"),
                                      (notifications, "slack-relay", "deployment.yaml")]:
      self.assertTrue(client["serviceAccountsEnabled"])
      self.assertFalse(client["standardFlowEnabled"] or client["directAccessGrantsEnabled"] or client["fullScopeAllowed"])
      self.assertNotIn("secret", client)
      self.assertEqual(client["clientAuthenticatorType"], "federated-jwt")
      self.assertEqual(client["attributes"]["jwt.credential.issuer"], idp["alias"])
      self.assertEqual(client["attributes"]["access.token.lifespan"], "120")
      directory = ROOT / service / "config"
      account = yaml.safe_load((directory / "service-account.yaml").read_bytes())["metadata"]
      self.assertEqual(client["attributes"]["jwt.credential.sub"],
                       "system:serviceaccount:{namespace}:{name}".format(**account))
      pod = yaml.safe_load((directory / manifest).read_bytes())["spec"]["template"]["spec"]
      self.assertEqual(pod["serviceAccountName"], account["name"])
      self.assertFalse(pod["automountServiceAccountToken"])
      (token,) = (s["serviceAccountToken"] for v in pod["volumes"] for s in v.get("projected", {}).get("sources", [])
                  if "serviceAccountToken" in s)
      self.assertEqual(token["audience"], access["options"]["issuer"])
      self.assertEqual(token["expirationSeconds"], 600)

  def test_client_logins(self):
    configs = [self.generated]
    for path in sorted(WORLD.parent.rglob("*.yaml")):
      config = settings(path)
      if config.get("clients") and path.name not in ("api-scopes.yaml", "workloads.yaml"):
        self.assertEqual(path.parent, WORLD / "clients")
        self.assertEqual(len(config["clients"]), 1)
        configs.append(config)
    registered = set()
    for config in configs:
      self.assertEqual(config["realm"], "world")
      restricted = {c["clientId"] for c in config["clients"]} - {"shedding-client"}
      roles = {name: [{"name": "signin"}] for name in restricted}
      for client in roles.keys() & {"rabbitmq", "openbao"}:
        roles[client].append({"name": "administrator"})
      self.assertEqual(config.get("roles", {}).get("client", {}), roles)
      for client in config["clients"]:
        name = client["clientId"]
        self.assertNotIn(name, registered)
        registered.add(name)
        self.assertEqual(client.get("protocol", "openid-connect"), "openid-connect")
        self.assertIs(client["alwaysDisplayInConsole"], True)
        self.assertIs(client["fullScopeAllowed"], False)
        # Either list overrides both realm defaults when Keycloak creates a client.
        self.assertNotIn("defaultClientScopes", client)
        self.assertNotIn("optionalClientScopes", client)
        self.assertTrue(client["name"].strip())
        self.assertTrue(client["redirectUris"])
        home = urlsplit(client["baseUrl"])
        self.assertEqual(home.scheme, "https")
        self.assertEqual(home.netloc, urlsplit(client["redirectUris"][0]).netloc)
        self.assertNotIn("directGrantsOnly", client)
        # Keycloak 26.8 runs setupClientDefaults only for an explicit protocol.
        self.assertIs(client.get("directAccessGrantsEnabled", "protocol" in client), False)
        for field in ("implicitFlowEnabled", "serviceAccountsEnabled"):
          self.assertIs(client.get(field, False), False, field)
        if name != "openbao":
          self.assertEqual(client["attributes"]["pkce.code.challenge.method"], "S256")
        for uri in client["redirectUris"]:
          if uri == "http://localhost":
            self.assertEqual(name, "kubernetes")
          elif uri == "http://localhost:8250/oidc/callback":
            self.assertEqual(name, "openbao")
          else:
            self.assertTrue(uri.startswith("https://"), uri)
          self.assertNotIn("*", uri)
        if client.get("publicClient"):
          self.assertNotIn("secret", client)
        else:
          self.assertRegex(client["secret"], r"^\$\{vault\.[a-z0-9-]+\}$")

    def group_roles(config):
      (ldap,) = config["groups"]
      self.assertEqual(ldap["name"], "ldap")
      roles = {group["name"]: group["clientRoles"] for group in ldap["subGroups"]}
      self.assertEqual(len(roles), len(ldap["subGroups"]))
      return roles

    employee_apps = {"backstage", "grouper", "kubernetes", "aspire-dashboard"}
    self.assertEqual(registered, employee_apps | {"scim-ui", "shedding-client"} | self.tools.keys())
    self.assertEqual(group_roles(settings("groups.yaml")), {
      "Employee": {name: ["signin"] for name in employee_apps},
      "KC Realm Admin": {"realm-management": ["realm-admin"], "scim-ui": ["signin"]},
    })
    self.assertEqual(group_roles(self.generated), {
      **{"Portal-" + name: {app: ["signin"]} for app, name in self.tools.items()},
      "RabbitMQ Administrators": {"rabbitmq": ["signin", "administrator"]},
      "OpenBao Administrators": {"openbao": ["signin", "administrator"]},
    })

  def test_signin_policy(self):
    role_key = "KC_SPI_RESTRICT_CLIENT_AUTH_ACCESS_PROVIDER__CLIENT_ROLE__CLIENT_ROLE_NAME"
    dockerfile = (ROOT / "keycloak/image/Dockerfile").read_text(encoding="utf-8")
    self.assertIn(f"ENV {role_key}=signin", dockerfile.splitlines())
    deploy = yaml.safe_load((ROOT / "keycloak/config/deployment.yaml").read_bytes())
    container, = deploy["spec"]["template"]["spec"]["containers"]
    self.assertNotIn(role_key, {var["name"] for var in container["env"]})
    realm = settings("realm.yaml")
    (policy,) = realm["clientPolicies"]["policies"]
    (profile,) = realm["clientProfiles"]["profiles"]
    self.assertTrue(policy["enabled"])
    self.assertEqual(policy["conditions"], [{"condition": "any-client", "configuration": {}}])
    self.assertIn(profile["name"], policy["profiles"])
    self.assertIn("restrict-client-auth-enforce", {rule["executor"] for rule in profile["executors"]})

  def test_tool_clients(self):
    clients = {client["clientId"]: client for client in self.generated["clients"]}
    self.assertEqual(clients.keys(), self.tools.keys())
    self.assertEqual(settings("realm.yaml")["accessTokenLifespan"], 300)
    for app, name in self.tools.items():
      with self.subTest(client=app):
        client = clients[app]
        self.assertEqual((client["clientId"], client["name"]), (app, name))
        origin = f"https://{app}.poc.localhost:8443"
        landing = self.applications[name]["url"]
        self.assertEqual(client["baseUrl"], landing)
        self.assertIs(client["standardFlowEnabled"], True)
        if app != "openbao":
          self.assertEqual(client["attributes"]["pkce.code.challenge.method"], "S256")
        if app == "rabbitmq":
          self.assertEqual(client["attributes"]["access.token.lifespan"], "300")
          self.assertEqual(client["redirectUris"], [origin + "/js/oidc-oauth/login-callback.html"])
          self.assertEqual(client["webOrigins"], [origin])
          self.assertIs(client["publicClient"], True)
          self.assertNotIn("secret", client)
          self.assertIn("rabbitmq", [m["config"].get("included.client.audience") for m in client["protocolMappers"]])
        else:
          self.assertIs(client["publicClient"], False)
          self.assertEqual(client["secret"], "${vault." + app + "-oidc}")
          if app == "vaultwarden":
            self.assertEqual(client["redirectUris"], [origin + "/identity/connect/oidc-signin"])
            self.assertEqual(client["attributes"]["access.token.lifespan"], "600")
          elif app == "openbao":
            self.assertEqual(client["redirectUris"], [origin + "/ui/vault/auth/oidc/oidc/callback",
                                                      "http://localhost:8250/oidc/callback"])
            self.assertFalse(client["directAccessGrantsEnabled"])
            self.assertEqual(client["protocolMappers"][0]["config"]["claim.name"], "openbao_roles")
          else:
            self.assertEqual(client["redirectUris"], [origin + "/.proxy/oauth2/callback"])
            self.assertEqual(client["attributes"]["access.token.lifespan"], "60")
            self.assertEqual(client["attributes"]["post.logout.redirect.uris"], origin + "/signed-out")
            self.assertEqual(client["webOrigins"], [])

  def test_new_application_needs_no_individual_realm_file(self):
    generated = tool_clients.render({"StaffWiki": {"client": "staff-wiki"}}, MOUNTS)
    (client,) = generated["clients"]
    self.assertEqual(client["name"], "StaffWiki")
    self.assertEqual(client["secret"], "${vault.staff-wiki-oidc}")
    self.assertEqual(generated["roles"]["client"], {"staff-wiki": [{"name": "signin"}]})
    self.assertEqual(generated["groups"], [{"name": "ldap", "subGroups": [
      {"name": "Portal-StaffWiki", "clientRoles": {"staff-wiki": ["signin"]}},
    ]}])

  def test_rabbitmq_maps_client_roles_to_broker_permissions(self):
    client = next(client for client in self.generated["clients"] if client["clientId"] == "rabbitmq")
    mapper, = [m for m in client["protocolMappers"] if m["config"].get("claim.name") == "rabbitmq_permissions"]
    self.assertEqual(mapper["protocolMapper"], "oidc-usermodel-client-role-mapper")
    self.assertEqual(mapper["config"]["usermodel.clientRoleMapping.clientId"], "rabbitmq")
    self.assertEqual(mapper["config"]["multivalued"], "true")
    cluster = yaml.safe_load((ROOT / "rabbitmq/config/cluster.yaml").read_bytes())
    settings = dict(line.split(" = ", 1) for line in cluster["spec"]["rabbitmq"]["additionalConfig"].splitlines()
                    if line.strip() and not line.lstrip().startswith("#"))
    self.assertEqual(settings["auth_oauth2.additional_scopes_key"], mapper["config"]["claim.name"])
    aliases = {value: settings[key.removesuffix(".alias") + ".scope"].split()
               for key, value in settings.items() if key.startswith("auth_oauth2.scope_aliases.") and key.endswith(".alias")}
    prefix = mapper["config"]["usermodel.clientRoleMapping.rolePrefix"]
    self.assertEqual(aliases, {
      prefix + "signin": ["rabbitmq.tag:monitoring"],
      prefix + "administrator": ["rabbitmq.tag:administrator", "rabbitmq.configure:*/*",
                                 "rabbitmq.write:*/*/*", "rabbitmq.read:*/*/*"],
    })

  def test_read_only_ldap_groups(self):
    components = settings("federation.yaml")["components"]
    (provider,) = components["org.keycloak.storage.UserStorageProvider"]
    self.assertEqual(provider["config"]["editMode"], ["READ_ONLY"])
    self.assertEqual(provider["config"]["cachePolicy"], ["NO_CACHE"])
    mappers = provider["subComponents"]["org.keycloak.storage.ldap.mappers.LDAPStorageMapper"]
    (groups,) = (item["config"] for item in mappers if item["providerId"] == "group-ldap-mapper")
    self.assertEqual(groups["mode"], ["READ_ONLY"])
    self.assertEqual(groups["groups.path"], ["/ldap"])
    self.assertEqual(groups["groups.ldap.filter"], ["(mS-DS-ConsistencyGuid=*)"])
    self.assertEqual(groups["user.roles.retrieve.strategy"], ["LOAD_GROUPS_BY_MEMBER_ATTRIBUTE"])

  def test_immutable_ldap_id(self):
    (provider,) = settings("federation.yaml")["components"]["org.keycloak.storage.UserStorageProvider"]
    config = provider["config"]
    self.assertEqual(config["importEnabled"], ["true"])
    self.assertEqual(config["syncRegistrations"], ["false"])
    self.assertEqual(config["uuidLDAPAttribute"], ["mS-DS-ConsistencyGuid"])
    self.assertEqual(config["customUserSearchFilter"], ["(mS-DS-ConsistencyGuid=*)"])
    mappers = provider["subComponents"]["org.keycloak.storage.ldap.mappers.LDAPStorageMapper"]
    (mapper,) = (m for m in mappers if m["config"].get("user.model.attribute") == config["uuidLDAPAttribute"])
    self.assertEqual(mapper["name"], "mS-DS-ConsistencyGuid")
    self.assertEqual(mapper["providerId"], "user-attribute-ldap-mapper")
    self.assertEqual(mapper["config"]["ldap.attribute"], config["uuidLDAPAttribute"])
    self.assertEqual(mapper["config"]["binary.attribute.decoder"], ["uuid"])
    for key in ("read.only", "always.read.value.from.ldap", "is.binary.attribute"):
      self.assertEqual(mapper["config"][key], ["true"], key)

  def test_immutable_subject(self):
    realm = settings("realm.yaml")
    self.assertCountEqual(realm["defaultDefaultClientScopes"], [
      "acr", "subject-from-ConsistencyGuid", "basic", "email", "profile", "roles", "web-origins",
      "AuthnContextClassRef", "role_list", "saml_organization",
    ])
    self.assertEqual(realm["defaultOptionalClientScopes"], [])
    scopes = realm["clientScopes"]
    (scope,) = (s for s in scopes if s["name"] == "subject-from-ConsistencyGuid")
    (mapper,) = scope["protocolMappers"]
    self.assertEqual(mapper["name"], "mS-DS-ConsistencyGuid")
    self.assertEqual(mapper["protocolMapper"], "oidc-usermodel-attribute-mapper")
    config = mapper["config"]
    self.assertEqual(config["user.attribute"], "mS-DS-ConsistencyGuid")
    self.assertEqual(config["claim.name"], "sub")
    self.assertEqual(config["jsonType.label"], "String")
    self.assertEqual(config["multivalued"], "false")
    for key in ("id.token.claim", "access.token.claim", "userinfo.token.claim",
                "introspection.token.claim", "lightweight.claim"):
      self.assertEqual(config[key], "true", key)

    # Keycloak's user attribute mapper falls back to a group when the user has no value.
    def check_groups(groups):
      for group in groups:
        self.assertNotIn("mS-DS-ConsistencyGuid", group.get("attributes", {}), group["name"])
        check_groups(group.get("subGroups", []))

    check_groups(self.generated["groups"])
    for path in WORLD.rglob("*.yaml"):
      check_groups(settings(path).get("groups", []))

  def test_backstage_token_exchange(self):
    config = settings("clients/backstage.yaml")
    (client,) = config["clients"]
    self.assertEqual(client["redirectUris"], ["https://backstage.poc.localhost:8443/api/auth/oidc/handler/frame"])
    self.assertEqual(client["attributes"]["standard.token.exchange.enabled"], "true")
    self.assertEqual(config["clientScopeMappings"], {
      "realm-management": [{"client": "backstage", "roles": ["realm-admin"]}],
    })

  def test_grouper_api_audience_is_optional(self):
    imports = (MOUNTS / "reconcile.sh").read_text(encoding="utf-8")
    scopes = imports.index("$world/api-scopes.yaml")
    self.assertLess(imports.index("/run/configmaps/clients/*.yaml"), scopes)
    self.assertLess(imports.index("/run/configmaps/catalog/applications.yaml"), scopes)
    self.assertEqual(settings("api-scopes.yaml"), {
      "realm": "world",
      "clients": [
        {"clientId": "backstage", "optionalClientScopes": ["kc-admin-api", "grouper-ws"]},
        {"clientId": "grouper", "optionalClientScopes": ["grouper-ws"]},
      ],
    })
    (scope,) = (item for item in settings("realm.yaml")["clientScopes"] if item["name"] == "grouper-ws")
    (mapper,) = scope["protocolMappers"]
    self.assertEqual(mapper["config"]["included.client.audience"], "grouper")
    self.assertEqual(mapper["config"]["access.token.claim"], "true")
    self.assertEqual(mapper["config"]["id.token.claim"], "false")
