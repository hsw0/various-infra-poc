"""Keep the two build paths, GHCR pins and Actions dependencies in sync."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from string import Template
from unittest.mock import patch

import yaml

from scripts.k8s import engine, images, manifests, plan

ROOT = images.ROOT


class PublishedImages(unittest.TestCase):
    def test_build_matrix_uses_the_local_dockerfiles(self):
        jobs = images.matrix("owner/project")["include"]
        self.assertCountEqual((j["name"] for j in jobs), images.BUILDS)
        packages = {j["name"]: j["package"] for j in jobs}
        self.assertEqual(packages["eg-extension"], "ghcr.io/owner/project/envoygateway-extension")
        self.assertEqual(packages["grouper-worker"], "ghcr.io/owner/project/grouper")
        for job in jobs:
            self.assertEqual(job["context"], images.BUILDS[job["name"]]["context"])
            self.assertEqual(Path(job["file"]).parts[-2:], ("image", "Dockerfile"))
            self.assertTrue((ROOT / job["file"]).is_file(), job)
            self.assertTrue((ROOT / job["file"]).is_relative_to(ROOT / job["context"]))
            dockerfile = ROOT / job["file"]
            context = ROOT / job["context"]
            ignore = ".dockerignore" if dockerfile.parent == context else "Dockerfile.dockerignore"
            self.assertTrue(dockerfile.with_name(ignore).is_file(), job)
        self.assertFalse({"envoy", "envoy-gateway"} & set(images.BUILDS))

    def test_incremental_matrix_and_lock_keep_unchanged_digests(self):
        old = json.loads(images.LOCK.read_bytes())
        repository = old["images"]["toolbox"]["package"].removeprefix("ghcr.io/").rsplit("/", 1)[0]
        sources = {name: item["source"] for name, item in old["images"].items()}
        with patch.object(images, "source_id", side_effect=sources.__getitem__), tempfile.TemporaryDirectory() as tmp:
            single_arch = Path(tmp) / "single.json"
            single_arch.write_text(json.dumps({**old, "platforms": ["linux/amd64"]}))
            self.assertEqual(images.reusable(repository, "push", single_arch), {})
            self.assertEqual(images.matrix(repository, images.reusable(repository, "push"))["include"], [])
            self.assertEqual(images.reusable("fork/example", "push"), {})
            self.assertEqual(images.reusable(repository, "workflow_dispatch"), {})
            sources["relay"] = "0" * 64
            reuse = images.reusable(repository, "push")
            self.assertEqual([job["name"] for job in images.matrix(repository, reuse)["include"]], ["relay"])
            with self.assertRaises(FileNotFoundError):
                images.lock(repository, "a" * 40, tmp, reuse)
            digest = "sha256:" + "c" * 64
            (Path(tmp) / "relay.digest").write_text(digest)
            new = images.lock(repository, "a" * 40, tmp, reuse)["images"]
            self.assertEqual(new["relay"]["digest"], digest)
            self.assertEqual(new["relay"]["revision"], "a" * 40)
            self.assertEqual(new["toolbox"]["digest"], old["images"]["toolbox"]["digest"])
            self.assertEqual(new["toolbox"]["revision"], old["images"]["toolbox"].get("revision", old["revision"]))

    def test_workflow_and_actions_lock_agree(self):
        path = ".github/workflows/build-image.yml"
        workflow = yaml.load((ROOT / path).read_bytes(), Loader=yaml.BaseLoader)
        lock = yaml.safe_load((ROOT / ".github/workflows/actions.lock").read_bytes())
        used = {step["uses"] for job in workflow["jobs"].values() for step in job["steps"] if "uses" in step}
        self.assertCountEqual(used, lock["workflows"][path])
        for ref in used:
            self.assertRegex(lock["dependencies"][ref]["commit"], "^sha1-[0-9a-f]{40}$")
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        relative_lock = images.LOCK.relative_to(ROOT)
        self.assertIn(str(relative_lock), workflow["on"]["push"]["paths"])
        verify = workflow["jobs"]["verify"]["steps"]
        download = next(step["with"] for step in verify if step.get("with", {}).get("name") == "k8s-images")
        self.assertEqual(Path(download["path"]) / "images.lock.json", relative_lock)
        self.assertTrue(any(str(relative_lock) in step.get("run", "") for step in verify))
        self.assertEqual(
            {name for name, job in workflow["jobs"].items() if job.get("permissions", {}).get("packages") == "write"},
            {"build", "lock"},
        )

    def test_lock_matches_all_tracked_build_inputs(self):
        if not (ROOT / ".git").exists():
            self.skipTest("Requires a Git checkout")
        images.check(images.LOCK)

    def test_invalid_or_incomplete_pins_fail_closed(self):
        data = json.loads(images.LOCK.read_bytes())
        images.validate(data)
        for field, replacement in (
            ("platforms", ["linux/amd64"]),
            ("revision", "main"),
        ):
            with self.subTest(field=field), self.assertRaises(SystemExit):
                images.validate({**data, field: replacement})
        with self.assertRaises(SystemExit):
            images.validate({**data, "images": {}})
        with self.assertRaisesRegex(SystemExit, "Invalid GHCR package"):
            images.validate({**data, "images": {**data["images"], "rls": data["images"]["relay"]}})
        data["images"]["rls"]["digest"] = "latest"
        with self.assertRaises(SystemExit):
            images.validate(data)

    def test_one_published_digest_per_context(self):
        for group in manifests.GROUPS:
            local = manifests.image_refs(group)
            published = images.resolve(local)
            by_tag = {}
            for name, ref in local.items():
                if ref.startswith("localhost/"):
                    self.assertRegex(published[name], r"^ghcr\.io/[^/]+/[^/]+/[^/]+@sha256:[0-9a-f]{64}$")
                    self.assertEqual(by_tag.setdefault(ref, published[name]), published[name])
                else:
                    self.assertEqual(published[name], ref)
            self.assertEqual(len({value.split("@")[0] for value in by_tag.values()}), len(by_tag))
            self.assertCountEqual(by_tag, [build["tag"] for build in manifests.builds(group).values()])

    def test_prefetch_skips_cached_digests_and_shared_images(self):
        postgres = manifests.image_refs("all")["postgres"]
        canonical = postgres.split(":")[0] + "@" + postgres.split("@")[1]
        cache = {"images": [{"repoDigests": [canonical]}, {"repoDigests": None}]}
        with (
            patch.dict(os.environ, {"POC_IMAGES": "registry"}),
            patch.object(engine, "output", return_value=json.dumps(cache)),
            patch.object(engine, "run") as run,
        ):
            refs, revisions = engine.prepare_images("all")
        pulls = [call.args[0][-1] for call in run.call_args_list]
        self.assertNotIn(canonical, pulls)
        self.assertEqual(pulls.count(refs["toolbox"]), 1)
        self.assertEqual(pulls.count(refs["grouper-worker"]), 1)
        self.assertEqual(len(pulls), len(set(refs.values())) - 1)
        self.assertTrue(all(":" not in ref.split("@")[0] for ref in pulls))
        self.assertFalse(revisions)
        lab = {"target": "all", "images": refs, "aliases": {}, "run_id": "prefetch",
               "subscriptions": manifests.subscriptions("all")}
        for name, ref in refs.items():
            self.assertRegex(ref, r"@sha256:[0-9a-f]{64}$")
            if name in manifests.TEMPLATES:
                files = plan.workload(name, lab, {})
                spec = json.loads(files[f"sync/{name}.yaml"])["spec"]
                values = spec.get("postBuild", {}).get("substitute", {})
                container = manifests.TEMPLATES[name]["spec"]["template"]["spec"]["containers"][0]
                self.assertEqual(Template(container["image"]).substitute(values), ref)
                self.assertEqual(Template(container["imagePullPolicy"]).substitute(values), "IfNotPresent")

    def test_cached_toolbox_does_not_pull_other_profiles(self):
        ref = images.resolve(manifests.image_refs("toolbox"))["toolbox"]
        with (
            patch.dict(os.environ, {"POC_IMAGES": "registry"}),
            patch.object(engine, "output", return_value=json.dumps({"images": [{"repoDigests": [ref]}]})),
            patch.object(engine, "run") as run,
        ):
            self.assertEqual(engine.prepare_images("toolbox"), ({"toolbox": ref}, {}))
            run.assert_not_called()
