"""Keep the two build paths, GHCR pins and Actions dependencies in sync."""

import unittest
from pathlib import Path

import yaml

from scripts.k8s import images

ROOT = images.ROOT


class PublishedImages(unittest.TestCase):
    def test_build_matrix_uses_the_local_dockerfiles(self):
        jobs = images.matrix("owner/project")["include"]
        self.assertCountEqual((j["name"] for j in jobs), images.CONTEXTS)
        packages = {j["name"]: j["package"] for j in jobs}
        self.assertEqual(packages["eg-extension"], "ghcr.io/owner/project/envoygateway-extension")
        self.assertEqual(packages["grouper-worker"], "ghcr.io/owner/project/grouper")
        for job in jobs:
            self.assertEqual(job["context"], images.CONTEXTS[job["name"]])
            self.assertEqual(Path(job["file"]).parts[-2:], ("image", "Dockerfile"))
            self.assertTrue((ROOT / job["file"]).is_file(), job)
            self.assertTrue((ROOT / job["file"]).is_relative_to(ROOT / job["context"]))
            dockerfile = ROOT / job["file"]
            context = ROOT / job["context"]
            ignore = ".dockerignore" if dockerfile.parent == context else "Dockerfile.dockerignore"
            self.assertTrue(dockerfile.with_name(ignore).is_file(), job)
        self.assertFalse({"envoy", "envoy-gateway"} & set(images.CONTEXTS))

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
