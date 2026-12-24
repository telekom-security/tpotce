"""Plan builds against private Git origins and a local Docker stub."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Optional, Tuple
from unittest.mock import patch

from tpotctl import release_build
from tpotctl.release_git import git
from tpotctl.tests import release_tree

PLATFORMS = ["linux/amd64", "linux/arm64"]
MAP = "https://github.com/telekom-security/t-pot-attack-map"


class PlanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.out = str(self.base / "manifest.json")
        self.overrides = {}
        self.key, self.public = release_tree.make_key(str(self.base))
        self.stub = self.base / "docker"
        self.stub.write_text('#!/bin/sh\ncase "$*" in\n' + release_tree.DOCKER_SNIPPET
                             + '\n*) exit 2 ;;\nesac\n', encoding="utf-8")
        self.stub.chmod(0o755)
        self.tree = self.fresh_tree()

    def fresh_tree(self, **kwargs):
        tmp = tempfile.TemporaryDirectory(dir=self.base)
        self.addCleanup(tmp.cleanup)
        tree = release_tree.make_tree(tmp.name, **kwargs)
        Path(tree.root, "release/repos.json").write_text('{"schema": 1, "repos": {}}\n', encoding="utf-8")
        release_tree.allow(tree, self.public)
        return tree

    def invoke(self, tree, *args):
        env = dict(tree.env, PATH=f"{self.base}:{tree.env['PATH']}", TPOT_BUILDER_SIGNING_KEY=self.key,
                   **self.overrides)
        out = io.StringIO()
        previous = os.getcwd()
        try:
            os.chdir(tree.root)  # release_repos.resolve runs git ls-remote from "."
            with patch.dict(os.environ, env, clear=True), patch.object(tempfile, "tempdir", tree.home), \
                    redirect_stdout(out), redirect_stderr(out):
                rc = release_build.main(list(args))
        finally:
            os.chdir(previous)
        return rc, out.getvalue()

    def prepare(self, *extra, tree=None) -> Tuple[int, str, Optional[dict]]:
        tree = tree or self.tree
        state = Path(tree.home, "state")
        self.plan_file = state / "plan.json"
        self.plan_file.unlink(missing_ok=True)
        self.log = Path(tree.home, "calls")
        self.log.unlink(missing_ok=True)
        args = ["prepare", "--root", tree.root, "--state", str(state),
                "--compose", str(Path(tree.root).parent / "compose.json"),
                "--images", "adbhoney,cowrie", "--platforms", ",".join(PLATFORMS),
                "--hub", "dtagdevsec", "--ghcr", "ghcr.io/telekom-security", "--now", "2026-12-21T10:00:00Z"]
        rc, out = self.invoke(tree, *args, *extra)
        return rc, out, json.loads(self.plan_file.read_bytes()) if self.plan_file.exists() else None

    def calls(self):
        return self.log.read_text(encoding="utf-8") if self.log.exists() else ""

    def refused(self, text, *args, tree=None, expected=2):
        rc, out, plan = self.prepare(*args, tree=tree)
        self.assertEqual(rc, expected, out)
        self.assertIn(text, out)
        self.assertIsNone(plan)
        self.assertNotIn("imagetools", self.calls())

    def planned(self, *args, tree=None):
        rc, out, plan = self.prepare(*args, tree=tree)
        self.assertEqual(rc, 0, out)
        self.assertIsNotNone(plan)
        return out, plan

    def test_git_target_needs_the_pushed_head(self):
        for change, text in (("dirty", "uncommitted changes"), ("commit", "is not origin/dev-26.12"),
                             ("detach", "HEAD is detached")):
            with self.subTest(change=change):
                tree = self.fresh_tree()
                if change == "dirty":
                    Path(tree.root, "new").touch()
                elif change == "commit":
                    release_tree.commit(tree)
                else:
                    git(tree.root, "checkout", "--detach", env=tree.env)
                self.refused(text, "--target", "git", tree=tree)

    def test_a_version_off_the_branch_builds_nothing(self):
        for version, branch in (("24.04.2", "dev-26.12"), ("26.12", "dev-27.01")):
            with self.subTest(version=version):
                tree = self.fresh_tree(version=version, branch=branch)
                self.refused("version", "--target", "local", tree=tree)

    def test_missing_inputs_are_not_silently_replaced(self):
        Path(self.tree.root, "release/repos.json").unlink()
        self.refused("repos.json", "--target", "local")
        Path(self.tree.root, "version").unlink()
        self.refused("version", "--target", "local", expected=3)

    def test_fetch_failure_only_allows_a_local_build(self):
        git(self.tree.root, "remote", "remove", "origin", env=self.tree.env)
        self.refused("fetch", "--target", "git", expected=3)
        out, plan = self.planned("--target", "local")
        self.assertIn("tags not fetched: adoption uses the local tags", plan["warnings"])
        self.assertIn("tags not fetched", out)

    def test_labels_by_target(self):
        _, git_plan = self.planned("--target", "git")
        self.assertEqual((git_plan["label"], git_plan["tag"], git_plan["channel"], git_plan["build"]),
                         ("26.12-b1", "dev/26.12-b1", "dev", 1))
        self.assertEqual(git(self.tree.origin, "tag", env=self.tree.env).stdout, "")
        _, url = self.planned("--target", "url", "--manifest-out", self.out)
        self.assertEqual(url["label"], "26.12-url.20261221T100000")
        self.assertEqual(url["manifest_out"], self.out)
        _, local = self.planned("--target", "local", "--compose-local", "--platforms", "linux/amd64")
        self.assertEqual(local["label"], "26.12-dev.20261221T100000")
        self.assertEqual(local["registries"], [])
        self.assertTrue(local["compose_local"])
        for plan in (local, url):
            self.assertEqual((plan["tag"], plan["build"], plan["channel"]), (None, None, None))

    def test_the_build_number_counts_over_all_prefixes(self):
        for tag in ("build/26.12-b3", "dev/26.12-b1"):
            git(self.tree.origin, "tag", tag, env=self.tree.env)
        _, plan = self.planned("--target", "git")
        self.assertEqual(plan["label"], "26.12-b4")
        self.assertIn("build/26.12-b3: not verified", "\n".join(plan["warnings"]))

    def tag_plan(self, plan):
        images = {record["image"]: {"image": record["image"], "platforms": PLATFORMS,
                                    "source_hash": record["source_hash"], "digest": "sha256:" + "a" * 64,
                                    "built_in": "26.12-b1"} for record in plan["images"].values()}
        manifest = release_tree.manifest_for(self.tree, "26.12", 1, "dev", images)
        manifest["repos"] = plan["repos"]
        release_tree.tag(self.tree, "dev/26.12-b1", manifest, self.key)

    def test_selection_table(self):
        self.tag_plan(self.planned("--target", "git")[1])
        release_tree.commit(self.tree, files={"docker/cowrie/dist/run.sh": "changed\n"})
        release_tree.push(self.tree)
        out, plan = self.planned("--target", "git", "--images", "cowrie")
        self.assertEqual(plan["build_images"], ["cowrie"])
        self.assertEqual(plan["adopt_images"], ["adbhoney"])
        self.assertEqual(plan["images"]["adbhoney"]["from_tag"], "dev/26.12-b1")
        self.assertIn("Adopted: adbhoney (26.12-b1)", out)
        self.assertIn("Build: cowrie", out)
        out, plan = self.planned("--target", "git", "--images", "adbhoney")
        self.assertEqual(plan["build_images"], [])
        self.assertEqual(plan["stale_images"], ["cowrie"])
        self.assertEqual(plan["images"]["cowrie"]["entry"]["built_in"], "26.12-b1")
        self.assertIn("adbhoney: unchanged since 26.12-b1, adopted (--rebuild builds it anyway)", out)
        self.assertIn("cowrie: changed but not chosen; the manifest names the image of 26.12-b1", out)
        _, plan = self.planned("--target", "git", "--images", "adbhoney", "--rebuild")
        self.assertEqual(plan["build_images"], ["adbhoney"])
        self.assertIsNone(plan["images"]["adbhoney"]["entry"])

    def test_unchosen_new_service_is_missing_only_locally(self):
        self.refused("no earlier build of: cowrie; choose them", "--target", "git", "--images", "adbhoney")
        out, plan = self.planned("--target", "local", "--images", "adbhoney")
        self.assertEqual(plan["missing_images"], ["cowrie"])
        self.assertIn("Missing: cowrie", out)
        self.assertIn("no earlier build of: cowrie", "\n".join(plan["warnings"]))

    def test_testing_needs_smoke_and_the_official_registries(self):
        tree = self.fresh_tree(branch="main")
        self.refused("testing builds go to", "--target", "git", "--hub", "other", "--smoke", tree=tree)
        self.refused("need the smoke tests (-T)", "--target", "git", tree=tree)
        _, plan = self.planned("--target", "git", "--smoke", tree=tree)
        self.assertEqual(plan["registries"], ["docker.io/dtagdevsec", "ghcr.io/telekom-security"])
        self.assertEqual(plan["untested_images"], ["adbhoney", "cowrie"])
        self.assertTrue(plan["smoke"])

    def test_url_and_git_need_both_platforms(self):
        for target in ("url", "git"):
            self.refused(f"--target {target} builds linux/amd64 and linux/arm64", "--target", target,
                         "--platforms", "linux/arm64", "--manifest-out", self.out)

    def test_wrong_destinations_stop_before_registry_lookups(self):
        for option, value, text in (("--hub", "docker.io/example", "namespace"), ("--hub", "x.y", "namespace"),
                                    ("--ghcr", "example", "ghcr.io/")):
            self.refused(text, "--target", "git", option, value)
        self.refused("--manifest-out", "--target", "url")
        self.refused("--compose-local", "--target", "git", "--compose-local")

    def test_a_key_outside_allowed_signers_is_rc_2(self):
        self.key, _ = release_tree.make_key(str(self.base))
        self.refused("not in release/allowed_signers", "--target", "git")
        self.key = ""
        self.refused("builder.sh --signing-setup", "--target", "git")

    def test_only_git_needs_push_access(self):
        git(self.tree.root, "remote", "set-url", "--push", "origin", str(self.base / "missing"),
            env=self.tree.env)
        self.refused("git push failed", "--target", "git", expected=3)
        _, plan = self.planned("--target", "url", "--manifest-out", self.out, "--hub", "")
        self.assertEqual(plan["registries"], ["ghcr.io/telekom-security"])

    def source_repo(self, ref="next"):
        source = self.fresh_tree(branch="next")
        git(self.tree.root, "config", "--global", f"url.{source.origin}.insteadOf", MAP, env=self.tree.env)
        repo = {"url": MAP, "ref": ref, "main": "next", "services": ["cowrie"], "files": []}
        release_tree.commit(self.tree, files={
            "release/repos.json": json.dumps({"schema": 1, "repos": {"map": repo}}),
            "docker/cowrie/Dockerfile": "FROM alpine:3.20\nCOPY --from=map / /map\n",
        })
        release_tree.push(self.tree)
        return source

    def test_local_repo_only_for_local(self):
        source = self.source_repo()
        override = "map=" + source.root
        self.refused("--target local", "--target", "git", "--local-repo", override)
        self.refused("unknown", "--target", "local", "--local-repo", "other=" + source.root)
        self.tag_plan(self.planned("--target", "git")[1])
        Path(source.root, "uncommitted").touch()
        _, plan = self.planned("--target", "local", "--local-repo", override)
        self.assertEqual(plan["contexts"], {"cowrie": {"map": source.root}})
        self.assertTrue(plan["repos"]["map"]["local"])
        self.assertTrue(plan["repos"]["map"]["dirty"])
        self.assertEqual(plan["build_images"], ["cowrie"])
        self.assertEqual(plan["adopt_images"], ["adbhoney"])
        self.assertNotIn("inspect map ", self.calls())

    def test_ref_problems_warn_for_local_and_stop_git(self):
        ref = "basemap-20260901-z6"
        source = self.source_repo(ref)
        git(source.origin, "tag", ref, env=source.env)
        self.refused("no release tag", "--target", "git")
        out, plan = self.planned("--target", "local")
        self.assertIn("no release tag", out)
        sha = git(source.origin, "rev-parse", "HEAD", env=source.env).stdout.strip()
        self.assertEqual(plan["repos"]["map"], {"repo": MAP, "ref": ref, "commit": sha})
        self.assertEqual(plan["contexts"]["cowrie"]["map"], MAP + ".git#" + sha)

    def test_compose_service_image_and_context_can_differ(self):
        path = Path(self.tree.root).parent / "compose.json"
        compose = json.loads(path.read_bytes())
        service = compose["services"].pop("cowrie")
        service["image"] = "ghcr.io/owner/ssh-image:latest"
        compose["services"]["ssh"] = service
        path.write_text(json.dumps(compose), encoding="utf-8")
        args = ("--images", "adbhoney,ssh")
        _, plan = self.planned("--target", "git", *args)
        self.assertEqual(plan["images"]["ssh"]["image"], "ssh-image")
        self.tag_plan(plan)
        _, unchanged = self.planned("--target", "git", *args)
        self.assertIn("ssh", unchanged["adopt_images"])
        Path(self.tree.root, "docker/cowrie/dist/run.sh").write_bytes(b"dirty")
        _, changed = self.planned("--target", "local", *args)
        self.assertEqual(changed["build_images"], ["ssh"])
        self.assertTrue(changed["dirty"])

    def test_base_ages_are_shown(self):
        out, plan = self.planned("--target", "git")
        self.assertIn("base alpine:3.20 created 2026-10-01 (81 days)", out)
        self.assertEqual(len(plan["bases"]), 1)
        self.assertEqual(plan["bases"][0]["created"], "2026-10-01T00:00:00Z")
        self.assertEqual(self.calls().count("inspect alpine:3.20"), 2)
        self.overrides["STUB_CREATED"] = "unknown"
        self.assertIn("base alpine:3.20 created unknown", self.planned("--target", "local")[0])

    def test_get(self):
        self.source_repo()
        _, plan = self.planned("--target", "local")
        for key, value in (("build_images", "adbhoney\ncowrie\n"), ("label", "26.12-dev.20261221T100000\n"),
                           ("contexts", "cowrie\tmap\t" + plan["contexts"]["cowrie"]["map"] + "\n"),
                           ("tag", "")):
            with self.subTest(key=key):
                self.assertEqual(self.invoke(self.tree, "get", str(self.plan_file), key), (0, value))
        self.assertEqual(self.invoke(self.tree, "get", str(self.plan_file), "unknown")[0], 2)

    def test_get_empty_or_malformed_contexts(self):
        path = self.base / "plan.json"
        for contexts, rc in ((None, 0), ([], 2), ({"cowrie": "bad"}, 2)):
            with self.subTest(contexts=contexts):
                path.write_text(json.dumps({"contexts": contexts}), encoding="utf-8")
                result, out = self.invoke(self.tree, "get", str(path), "contexts")
                self.assertEqual(result, rc)
                if rc == 0:
                    self.assertEqual(out, "")

    def test_interrupt_returns_130(self):
        with patch.object(release_build, "plan", side_effect=KeyboardInterrupt):
            self.assertEqual(self.prepare("--target", "local")[0], 130)
