"""Exercise shared-key distribution without reading or changing a live cluster."""

import os
import unittest
from unittest.mock import patch

from bootstrap import kube


class SharedKeys(unittest.TestCase):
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
