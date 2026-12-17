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
    applications = permissions.load(ROOT / "config/permissions.yaml")["applications"]
    cls.tools = {spec["client"]: name for name, spec in applications.items()}
    cls.generated = tool_clients.render(applications, MOUNTS)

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
    for idp in settings("idp-demo.yaml")["identityProviders"]:
      self.assertTrue(flows[idp["firstBrokerLoginFlowAlias"]]["topLevel"])
    for flow in flows.values():
      for step in flow["authenticationExecutions"]:
        if step["authenticatorFlow"]:
          self.assertFalse(flows[step["flowAlias"]]["topLevel"])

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
    self.assertLess(imports.index("$world/clients/*.yaml"), scopes)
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
