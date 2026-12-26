"""Exercise shared-key distribution without reading or changing a live cluster."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from bootstrap import kube, scim
from scripts.k8s import engine, flux, manifests, plan


class SharedKeys(unittest.TestCase):
    def test_scim_uses_only_the_active_catalog_and_keeps_plaintext_out_of_state(self):
        with TemporaryDirectory() as root, patch.object(kube, "generated", return_value={"token": b"a" * 48}) as get:
            state, files = Path(root) / "state", Path(root) / "tmp"
            (state / "kube/candidate").mkdir(parents=True)
            (state / "credentials").mkdir()
            files.mkdir()
            entry = {"service": "test-forecast", "workspace": "id", "directory": "Forecast"}
            (state / "kube/permissions.json").write_text(json.dumps({"directories": {"Test": entry}}))
            (state / "kube/candidate/permissions.json").write_text('{"directories": {}}')
            scim.prepare(state, files)
            get.assert_called_once_with("scim-test-forecast-token")
            token = (files / "scim-test-forecast-token").read_bytes()
            self.assertEqual(token, b"a" * 48)
            (stored,) = (state / "credentials").iterdir()
            self.assertEqual(json.loads(stored.read_bytes()), [{
                "service": "test-forecast", "workspace_id": "id", "label": "Forecast",
                "token_hash": hashlib.sha256(token).hexdigest(),
            }])

    def test_scim_uses_the_referenced_secret_and_keeps_remote_credentials_out_of_sandbox(self):
        sources = {"scim-sandbox-slack": {"user-oauth-token": b"sandbox-example"},
                   "scim-forecast": {"api-token": b"opaque+/="}}
        with TemporaryDirectory() as root, patch.object(kube, "generated", side_effect=sources.__getitem__):
            state, files = Path(root) / "state", Path(root) / "tmp"
            (state / "kube").mkdir(parents=True)
            (state / "credentials").mkdir()
            files.mkdir()
            slack = {"service": "slack", "workspace": "slack-id", "directory": "Slack",
                     "secretRef": {"name": "scim-sandbox-slack", "key": "user-oauth-token"}}
            forecast = {"service": "forecast", "workspace": "forecast-id", "directory": "Forecast",
                        "usesSandbox": False, "secretRef": {"name": "scim-forecast", "key": "api-token"}}
            path = state / "kube/permissions.json"
            path.write_text(json.dumps({"directories": {"Slack": slack, "Forecast": forecast}}))
            scim.prepare(state, files)
            self.assertEqual((files / "scim-slack-token").read_bytes(), b"sandbox-example")
            self.assertEqual((files / "scim-forecast-token").read_bytes(), b"opaque+/=")
            rows = json.loads((state / "credentials/scim-directories.json").read_text())
            self.assertEqual([row["service"] for row in rows], ["slack"])
            forecast["secretRef"]["key"] = "missing"
            path.write_text(json.dumps({"directories": {"Forecast": forecast}}))
            with self.assertRaisesRegex(ValueError, "forecast: missing or invalid SCIM bearer credential"):
                scim.prepare(state, files)

    def test_valkey_chart_gets_only_its_users_and_rls_only_its_two_passwords(self):
        acl, rls = manifests.documents("valkey/config/credentials.yaml", "gateway/config/credentials.yaml")
        self.assertEqual(acl["data"], {name: "${VALKEY_" + name.upper() + "}"
                                       for name in ("default", "rls", "quota", "admin", "fault")})
        self.assertEqual(rls["data"], {"redis-auth": "${RLS_AUTH}", "quota": "${VALKEY_QUOTA}"})

    def test_runtime_credentials_have_a_matching_eso_source(self):
        passwords, keys, binding, *_ = manifests.documents("external-secrets/config/generators.yaml")
        source = set(passwords["spec"]["secretKeys"]) | set(keys["spec"]["secretKeys"])
        source.update(binding["spec"]["target"]["template"]["data"])
        users, _ = manifests.documents("rabbitmq/config/external-secrets.yaml")
        source.update(users["spec"]["secretKeys"])
        seal, _ = manifests.documents("vault/config/external-secrets.yaml")
        source.update(seal["spec"]["secretKeys"])
        refs = set()
        paths = list(flux.ROOT.glob("*/config/credentials.yaml")) + ["keycloak/config/vault.yaml"]
        for obj in manifests.documents(*paths):
            for ref in obj.get("data", {}).values():
                self.assertRegex(ref, r"^\${[A-Z][A-Z0-9_]*}$")
                refs.add(ref[2:-1])
        self.assertEqual(source, refs)

    def test_catalog_job_only_patches_preallocated_secrets(self):
        targets = {(obj["metadata"]["namespace"], obj["metadata"]["name"])
                   for obj in manifests.documents(*flux.ROOT.glob("*/config/credentials.yaml")) if not obj.get("data")}
        roles = [obj for obj in manifests.documents("toolbox/config/catalog-access.yaml") if obj["kind"] == "Role"]
        for role in roles:
            rule, = role["rules"]
            self.assertEqual(set(rule["verbs"]), {"get", "patch"})
            name, = rule["resourceNames"]
            targets.remove((role["metadata"]["namespace"], name))
        self.assertFalse(targets)

    def test_catalog_issues_only_approved_credentials(self):
        catalog = {
            "requests": {name: {"client": name} for name in ("data-research", "rabbitmq", "openbao", "vaultwarden")},
            "directories": {"Test": {"service": "forecast"}, "Other": {"secretRef": {"name": "scim-remote"}}},
        }
        files = plan.catalog_secrets(catalog)
        role, *sources = yaml.safe_load_all(files[flux.directory("catalog-generators") + "/resources.yaml"])
        self.assertEqual(role["rules"][0]["resourceNames"], ["scim-forecast-token", "scim-remote"])
        policies = {obj["metadata"]["name"]: obj["spec"]["refreshPolicy"] for obj in sources}
        self.assertEqual(policies, {
            "local-oidc-client": "OnChange", "data-research-oidc-client": "OnChange",
            "vaultwarden-oidc-client": "OnChange", "openbao-oidc-client": "CreatedOnce",
            "scim-forecast-token": "CreatedOnce",
        })
        targets = {obj["metadata"]["name"]: obj for obj in
                   yaml.safe_load_all(files[flux.directory("catalog-secrets") + "/resources.yaml"])}
        vault = targets["keycloak-vault"]["data"]
        self.assertNotIn("world_rabbitmq-oidc", vault)
        for client, name, key in (("client", "local-oidc-client", "client-secret"),
                                  ("data-research", "data-research-oidc-client", "client-secret"),
                                  ("openbao", "vault-oidc", "client-secret"),
                                  ("vaultwarden", "vaultwarden-oidc", "SSO_CLIENT_SECRET")):
            ref = "${OIDC_" + client.upper().replace("-", "_") + "}"
            self.assertEqual(vault[f"world_{client}-oidc"], ref)
            self.assertEqual(targets[name]["data"], {key: ref})

    def test_empty_catalog_cannot_read_arbitrary_secrets(self):
        files = plan.catalog_secrets({"requests": {}, "directories": {}})
        role, *_ = yaml.safe_load_all(files[flux.directory("catalog-generators") + "/resources.yaml"])
        self.assertEqual(role["rules"], [])
        with self.assertRaisesRegex(ValueError, "SCIM"):
            plan.catalog_secrets({"requests": {}, "directories": {"Test": {"secretRef": {"name": "runtime-keys"}}}})

    def test_explicit_renewal_waits_for_all_renewable_clients(self):
        clients = {name: {"client": name} for name in ("reports", "openbao", "rabbitmq")}
        with (
            patch.object(engine, "output", side_effect=["1\n1", "2\n1", "2\n3"]) as read,
            patch.object(engine, "run") as run,
            patch.object(engine.time, "sleep"),
            patch.object(flux, "reconcile_now") as sync,
        ):
            engine.renew_clients({"requests": clients})
        self.assertEqual(read.call_count, 3)
        command = run.call_args.args[0]
        self.assertEqual([item for item in command if item.startswith("externalsecret/")],
                         ["externalsecret/local-oidc-client", "externalsecret/reports-oidc-client"])
        sync.assert_called_once_with("Kustomization", ["catalog-secrets"], 90)
