"""Exercise shared-key distribution without reading or changing a live cluster."""

import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bootstrap import kube, scim


class SharedKeys(unittest.TestCase):
    def test_scim_uses_only_the_active_catalog_and_keeps_plaintext_out_of_state(self):
        with (
            TemporaryDirectory() as root,
            patch.dict(os.environ, RENEW_POC_KEYS="1"),
            patch.object(kube, "apply") as apply,
            patch.object(kube, "generated", return_value={"token": b"a" * 48}),
            patch.object(kube.subprocess, "run") as run,
        ):
            state, files = Path(root) / "state", Path(root) / "tmp"
            (state / "kube/candidate").mkdir(parents=True)
            (state / "credentials").mkdir()
            files.mkdir()
            entry = {"service": "test-forecast", "workspace": "id", "directory": "Forecast"}
            (state / "kube/permissions.json").write_text(json.dumps({"directories": {"Test": entry}}))
            (state / "kube/candidate/permissions.json").write_text('{"directories": {}}')
            scim.prepare(state, files)
            (declared,) = apply.call_args_list
            self.assertEqual(declared.args, ("external-secrets", "ExternalSecret", "scim-test-forecast-token"))
            self.assertEqual(declared.kwargs["spec"]["refreshPolicy"], "CreatedOnce")
            self.assertFalse(any("annotate" in c.args[0] for c in run.call_args_list))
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
        with (TemporaryDirectory() as root, patch.object(kube, "apply") as apply,
              patch.object(kube, "generated", side_effect=sources.__getitem__),
              patch.object(kube.subprocess, "run")):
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
            apply.assert_not_called()
            self.assertEqual((files / "scim-slack-token").read_bytes(), b"sandbox-example")
            self.assertEqual((files / "scim-forecast-token").read_bytes(), b"opaque+/=")
            rows = json.loads((state / "credentials/scim-directories.json").read_text())
            self.assertEqual([row["service"] for row in rows], ["slack"])
            forecast["secretRef"]["key"] = "missing"
            path.write_text(json.dumps({"directories": {"Forecast": forecast}}))
            with self.assertRaisesRegex(ValueError, "forecast: missing or invalid SCIM bearer credential"):
                scim.prepare(state, files)

    def test_valkey_chart_gets_only_its_users_and_rls_only_its_two_passwords(self):
        users = {name: name.encode() for name in ("default", "rls", "quota", "admin", "fault")}
        keys = {f"valkey-{name}": password for name, password in users.items()}
        keys["backstage-session"] = b"unrelated"
        with patch.object(kube, "generated", return_value=keys), patch.object(kube, "secret") as publish:
            kube.valkey_credentials()
        acl, rls = [call.args for call in publish.call_args_list]
        self.assertEqual(acl, ("poc-gateway", "valkey-users", users))
        self.assertEqual(rls, ("envoygateway-system", "rls-valkey", {"redis-auth": b"rls:rls", "quota": b"quota"}))

    def test_oidc_clients_use_independent_generators_and_do_not_rotate_on_apply(self):
        with (
            patch.dict(os.environ, RENEW_POC_KEYS="0"),
            patch.object(kube, "generated", return_value={"client-secret": b"example"}),
            patch.object(kube, "apply") as apply,
            patch.object(kube, "secret") as publish,
            patch.object(kube.subprocess, "run") as run,
        ):
            kube.oidc_secret("client")
            kube.oidc_secret("reports")
        for i, name in enumerate(("local-oidc-client", "reports-oidc-client")):
            declared = apply.call_args_list[i]
            self.assertEqual(declared.args, ("external-secrets", "ExternalSecret", name))
            self.assertEqual(declared.kwargs["spec"]["refreshPolicy"], "OnChange")
            self.assertEqual(publish.call_args_list[i].args, ("poc-gateway", name, {"client-secret": b"example"}))
        self.assertFalse(any("annotate" in c.args[0] for c in run.call_args_list))

    def test_explicit_renewal_waits_for_eso_even_if_previous_secret_was_ready(self):
        old, new = {"client-secret": b"old"}, {"client-secret": b"new"}
        with (
            patch.dict(os.environ, RENEW_POC_KEYS="1"),
            patch.object(kube, "generated", side_effect=[old, old, new]),
            patch.object(kube, "apply"),
            patch.object(kube, "secret") as publish,
            patch.object(kube.subprocess, "run") as run,
            patch.object(kube.time, "sleep"),
        ):
            kube.oidc_secret("client")
        self.assertIn("annotate", run.call_args_list[0].args[0])
        publish.assert_called_once_with("poc-gateway", "local-oidc-client", new)

    def test_openbao_keeps_its_persisted_oidc_secret_during_bulk_renewal(self):
        current = {"client-secret": b"current"}
        with (
            patch.dict(os.environ, RENEW_POC_KEYS="1"),
            patch.object(kube, "generated", return_value=current),
            patch.object(kube, "apply"),
            patch.object(kube, "secret") as publish,
            patch.object(kube.subprocess, "run") as run,
        ):
            kube.oidc_secret("openbao")
        self.assertFalse(any("annotate" in c.args[0] for c in run.call_args_list))
        publish.assert_called_once_with("poc-gateway", "openbao-oidc-client", current)
