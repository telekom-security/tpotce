"""Plan and publish builds against private Git origins and a local Docker stub."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Optional, Tuple
from unittest.mock import patch

import yaml

from tpotctl import release_build, release_dockerignore, release_manifest, release_sign
from tpotctl.release_git import git
from tpotctl.tests import release_tree

PLATFORMS = ["linux/amd64", "linux/arm64"]
MAP = "https://github.com/telekom-security/t-pot-attack-map"


class BuildHarness(unittest.TestCase):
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
            os.chdir(tree.root)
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

    def tag_plan(self, plan):
        images = {record["image"]: {"image": record["image"], "platforms": PLATFORMS,
                                    "source_hash": record["source_hash"], "digest": "sha256:" + "a" * 64,
                                    "built_in": "26.12-b1"} for record in plan["images"].values()}
        manifest = release_tree.manifest_for(self.tree, "26.12", 1, "dev", images)
        manifest["repos"] = plan["repos"]
        release_tree.tag(self.tree, "dev/26.12-b1", manifest, self.key)


class PlanTest(BuildHarness):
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

    def test_ignored_files_in_a_built_context_stop_a_pushing_build(self):
        tree = self.fresh_tree()
        release_tree.commit(tree, files={".gitignore": "*.log\n"})
        release_tree.push(tree)
        for n in range(6):
            Path(tree.root, f"docker/cowrie/dist/{n}.log").write_text("x")
        for target in ("git", "url"):
            with self.subTest(target=target):
                rc, out, plan = self.prepare("--target", target, "--manifest-out", self.out, tree=tree)
                self.assertEqual(rc, 2, out)
                self.assertIsNone(plan)
                self.assertIn("docker/cowrie: ignored files would go into the image: docker/cowrie/dist/0.log", out)
                self.assertIn("dist/4.log, …", out)
                self.assertNotIn("dist/5.log", out)
                self.assertIn("git clean -ndX -- docker/cowrie", out)
        self.planned("--target", "local", tree=tree)

    def test_dockerignore_keeps_ignored_files_out_of_the_check(self):
        tree = self.fresh_tree()
        release_tree.commit(tree, files={".gitignore": "*.log\n", "docker/cowrie/.dockerignore": "dist/*.log\n!dist/keep.log\n"})
        release_tree.push(tree)
        Path(tree.root, "docker/cowrie/dist/0.log").write_text("x")
        keep = Path(tree.root, "docker/cowrie/dist/keep.log")
        keep.write_text("x")
        rc, out, plan = self.prepare("--target", "git", "--manifest-out", self.out, tree=tree)
        self.assertEqual(rc, 2, out)
        self.assertIn("docker/cowrie: ignored files would go into the image: docker/cowrie/dist/keep.log", out)
        self.assertNotIn("dist/0.log", out)
        keep.unlink()
        self.planned("--target", "git", "--manifest-out", self.out, tree=tree)

    def test_a_git_ignored_ignore_file_is_not_used(self):
        # it is outside source_hash itself and could leave tracked files out of the image
        tree = self.fresh_tree()
        release_tree.commit(tree, files={".gitignore": ".dockerignore\n"})
        release_tree.push(tree)
        Path(tree.root, "docker/cowrie/.dockerignore").write_text(".dockerignore\n")
        rc, out, _ = self.prepare("--target", "git", "--manifest-out", self.out, tree=tree)
        self.assertEqual(rc, 2, out)
        self.assertIn("docker/cowrie: ignored files would go into the image: docker/cowrie/.dockerignore", out)

    def test_testing_needs_smoke_and_the_official_registries(self):
        tree = self.fresh_tree(branch="main")
        self.refused("testing builds go to", "--target", "git", "--hub", "other", "--smoke", tree=tree)
        for target in ("git", "local"):
            with self.subTest(target=target):
                self.refused("builds of main and maint-YY.MM are always smoke-tested, local ones too: add -T",
                             "--target", target, tree=tree)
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


class GateTest(BuildHarness):
    def gate(self, tree, target="git", ci_rc=0):
        self.planned("--target", target, "--smoke", "--manifest-out", self.out, tree=tree)
        self.overrides["STUB_CI_RC"] = str(ci_rc)
        return self.invoke(tree, "gate", str(self.plan_file))

    def test_gate_by_prefix(self):
        for branch, ci_rc, expected, calls in (
                ("main", 1, 4, ["--strict"]), ("main", 0, 0, ["--strict"]),
                ("maint-26.12", 7, 4, ["--strict"]), ("dev-26.12", 1, 0, []), ("feat/x", 1, 0, [])):
            with self.subTest(branch=branch, ci_rc=ci_rc):
                tree = self.fresh_tree(branch=branch)
                rc, out = self.gate(tree, ci_rc=ci_rc)
                self.assertEqual(rc, expected, out)
                log = Path(tree.home, "ci-calls")
                self.assertEqual(log.read_text().splitlines() if log.exists() else [], calls)
                if expected:
                    self.assertIn(f"release/ci.sh --strict failed (rc {ci_rc}): no testing/26.12-b1", out)

    def test_gate_runs_nothing_for_url_and_local(self):
        tree = self.fresh_tree(branch="main")
        for target in ("url", "local"):
            with self.subTest(target=target):
                rc, out = self.gate(tree, target, ci_rc=1)
                self.assertEqual(rc, 0, out)
                self.assertFalse(Path(tree.home, "ci-calls").exists())

    def test_testing_from_27_03_stops_on_open_retired_entries(self):
        entry = dict(id="old-key", kind="key", pattern="OLD", tp="1", state="open", why="removed")
        retired = {"entries": [entry, dict(entry, id="done-key", state="done")]}
        for version, expected in (("27.01", 0), ("27.03", 4), ("27.04", 4)):
            with self.subTest(version=version):
                tree = self.fresh_tree(branch="main", version=version)
                release_tree.commit(tree, files={"release/retired.json": json.dumps(retired)})
                release_tree.push(tree)
                rc, out = self.gate(tree)
                self.assertEqual(rc, expected, out)
                if expected:
                    self.assertIn("open entries of release/retired.json: old-key", out)
                    self.assertNotIn("done-key", out)


class OutputTest(BuildHarness):
    mine = "sha256:" + "b" * 64
    theirs = "sha256:" + "c" * 64

    def phase(self, command, *args, expected=0):
        rc, out = self.invoke(self.tree, command, str(self.plan_file), *args)
        self.assertEqual(rc, expected, out)
        return out

    def registry(self, ref):
        return Path(self.tree.home, "registry", ref)

    def build_into_registry(self, plan):
        for service in plan["build_images"]:
            metadata = Path(plan["bake_dir"], f"{service}.metadata.json")
            metadata.write_text(json.dumps({service: {"containerimage.digest": self.mine}}))
        for reg in plan["registries"]:
            for service in plan["build_images"]:
                image = plan["images"][service]["image"]
                path = self.registry(f"{reg}/{image}:{plan['label']}")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(self.mine + "\n")

    def built(self, *args, target="git"):
        _, plan = self.planned("--target", target, *args)
        self.build_into_registry(plan)
        return plan

    def ready(self, *args):
        plan = self.built(*args)
        self.phase("digests")
        self.phase("labels")
        return plan

    def tags(self):
        return git(self.tree.origin, "tag", env=self.tree.env).stdout.splitlines()

    def test_diff_against_stable(self):
        self.tree = self.fresh_tree(branch="main")
        compose = Path(self.tree.root).parent / "compose.json"
        services = json.loads(compose.read_bytes())["services"]
        services["cowrie"]["image"] = "owner/ssh-server:old"
        compose.write_text(json.dumps({"services": services}))
        build = json.loads(Path(self.tree.root, "release/build.json").read_bytes())
        build.update(one_way=True, min_from_build="26.12-b1", sensor_contract=2)
        release_tree.commit(self.tree, files={"release/build.json": json.dumps(build)})
        release_tree.push(self.tree)
        plan = self.ready("--smoke")
        out = self.phase("diff")
        self.assertIn("no stable build yet", out)
        for value in ("one_way: true", "min_from_build: 26.12-b1", "sensor_contract: 2"):
            self.assertIn(value, out)

        images = {item["image"]: dict(image=item["image"], digest=self.mine, source_hash=item["source_hash"],
                                      platforms=PLATFORMS, built_in="26.12-b1")
                  for item in plan["images"].values()}
        for number in (1, 3):
            if number == 3:
                images["ssh-server"].update(digest=self.theirs, built_in="26.12-b2")
            manifest = release_tree.manifest_for(self.tree, "26.12", number, "stable", images)
            release_tree.tag(self.tree, f"stable/26.12-b{number}", manifest, self.key)
        self.ready("--smoke", "--rebuild")
        out = self.phase("diff")
        self.assertIn("cowrie: 26.12-b2 → 26.12-b4", out)
        self.assertNotIn("adbhoney:", out)

    def other_tag(self, name="dev/26.12-b1", key=None, **changes):
        # A second clone must not create the other maintainer's tag in the builder's checkout.
        root = str(self.base / name.replace("/", "-"))
        git(self.tree.root, "clone", "--no-tags", self.tree.origin, root, env=self.tree.env)
        other = self.tree._replace(root=root)
        prefix, label = name.split("/")
        images = {"cowrie": {"image": "cowrie", "source_hash": "sha256:" + "d" * 64, "platforms": PLATFORMS,
                             "built_in": label, "digest": self.theirs}}
        manifest = release_tree.manifest_for(other, "26.12", int(label.split("-b")[1]), prefix, images)
        manifest.update(changes)
        release_tree.tag(other, name, manifest, key or self.key)
        return manifest

    def test_a_taken_number_moves_on_and_repairs_the_labels(self):
        _, plan = self.planned("--target", "git")
        other = self.other_tag()
        for reg in plan["registries"]:
            path = self.registry(f"{reg}/cowrie:26.12-b1")
            path.parent.mkdir(parents=True)
            path.write_text(self.theirs)
        # Our build last wrote b1. Reading the winner's label as our digest would lose our image.
        self.build_into_registry(plan)
        self.phase("digests")
        self.phase("labels")
        out = self.phase("finish")
        self.assertIn("dev/26.12-b1 was taken meanwhile; tagged dev/26.12-b2", out)
        self.assertEqual(self.tags(), ["dev/26.12-b1", "dev/26.12-b2"])
        with patch.dict(os.environ, self.tree.env, clear=True):
            mine = release_manifest.from_tag(self.tree.root, "dev/26.12-b2")
            self.assertEqual(release_manifest.from_tag(self.tree.root, "dev/26.12-b1"), other)
            self.assertTrue(release_sign.verify_tag(self.tree.root, "dev/26.12-b2"))
        self.assertEqual(mine["images"]["cowrie"]["built_in"], "26.12-b2")
        self.assertEqual(mine["images"]["cowrie"]["digest"], self.mine)
        self.assertEqual(json.loads(Path(self.tree.home, "manifest.json").read_bytes()), mine)
        self.assertEqual(json.loads(self.plan_file.read_bytes())["tag"], "dev/26.12-b2")
        for reg in plan["registries"]:
            self.assertEqual(self.registry(f"{reg}/cowrie:26.12-b1").read_text().strip(), self.theirs)
            for image in ("cowrie", "adbhoney"):
                self.assertEqual(self.registry(f"{reg}/{image}:26.12-b2").read_text().strip(), self.mine)

    def test_the_winner_wrote_both_labels_before_digests(self):
        plan = self.built()
        self.other_tag()
        for reg in plan["registries"]:
            self.registry(f"{reg}/cowrie:26.12-b1").write_text(self.theirs)
        self.phase("digests")
        self.phase("labels")
        self.phase("finish")
        with patch.dict(os.environ, self.tree.env, clear=True):
            mine = release_manifest.from_tag(self.tree.root, "dev/26.12-b2")
            self.assertTrue(release_sign.verify_tag(self.tree.root, "dev/26.12-b2"))
        self.assertEqual(mine["images"]["cowrie"]["digest"], self.mine)
        for reg in plan["registries"]:
            self.assertEqual(self.registry(f"{reg}/cowrie:26.12-b1").read_text().strip(), self.theirs)
            self.assertEqual(self.registry(f"{reg}/cowrie:26.12-b2").read_text().strip(), self.mine)

    def test_a_lost_number_repairs_the_winners_labels_before_the_smoke_tests(self):
        plan = self.built()
        self.other_tag()
        # Our Bake run overwrote the winner's b1 labels; then the smoke tests fail: no finish.
        self.phase("digests")
        for reg in plan["registries"]:
            self.assertEqual(self.registry(f"{reg}/cowrie:26.12-b1").read_text().strip(), self.theirs)
        self.assertEqual(json.loads(self.plan_file.read_bytes())["collision"], "dev/26.12-b1")
        self.phase("labels")
        self.phase("finish")
        self.assertEqual(self.tags(), ["dev/26.12-b1", "dev/26.12-b2"])
        repairs = [line for line in self.calls().splitlines() if "create -t" in line and ":26.12-b1 " in line]
        self.assertEqual(len(repairs), len(plan["registries"]))
        for reg in plan["registries"]:
            self.assertEqual(self.registry(f"{reg}/cowrie:26.12-b1").read_text().strip(), self.theirs)
            self.assertEqual(self.registry(f"{reg}/cowrie:26.12-b2").read_text().strip(), self.mine)

    def test_a_winner_after_digests_gets_its_labels_back_in_labels(self):
        plan = self.built()
        self.phase("digests")
        self.other_tag()
        self.phase("labels")
        for reg in plan["registries"]:
            self.assertEqual(self.registry(f"{reg}/cowrie:26.12-b1").read_text().strip(), self.theirs)
        self.assertEqual(json.loads(self.plan_file.read_bytes())["collision"], "dev/26.12-b1")

    def test_agreeing_registries_do_not_prove_what_we_built(self):
        for target in ("git", "url"):
            with self.subTest(target=target):
                plan = self.built("--manifest-out", self.out, target=target)
                for reg in plan["registries"]:
                    self.registry(f"{reg}/cowrie:{plan['label']}").write_text(self.theirs)
                self.assertIn(self.mine, self.phase("digests", expected=1))
                self.assertNotIn("digests", json.loads(self.plan_file.read_bytes()))
                self.assertEqual(self.tags(), [])
                self.assertFalse(Path(self.out + ".sig").exists())

    def test_invalid_build_metadata_is_not_a_collision(self):
        plan = self.built()
        self.other_tag()
        metadata = Path(plan["bake_dir"], "cowrie.metadata.json")
        for value in ("{", json.dumps({"adbhoney": {"containerimage.digest": self.mine}}),
                      '{"cowrie":{"containerimage.digest":"sha256:bad"}}', '{"cowrie":null}'):
            with self.subTest(value=value):
                metadata.write_text(value)
                self.assertIn("cowrie", self.phase("digests", expected=1))
                self.assertNotIn("digests", json.loads(self.plan_file.read_bytes()))
        self.assertNotIn("imagetools create", self.calls())

    def test_label_drift_during_smoke_tests_stops_signing(self):
        for target in ("git", "url"):
            with self.subTest(target=target):
                plan = self.built("--manifest-out", self.out, target=target)
                self.phase("digests")
                self.phase("labels")
                ref = f"{plan['registries'][0]}/cowrie:{plan['label']}"
                self.registry(ref).write_text(self.theirs)
                out = self.phase("finish", expected=1)
                self.assertIn(ref, out)
                self.assertIn("another build may be using this label; start the build again", out)
                self.assertEqual(self.tags(), [])
                self.assertFalse(Path(self.out + ".sig").exists())

    def test_another_prefix_can_take_the_number_and_the_counter_covers_all_prefixes(self):
        self.ready()
        self.other_tag("build/26.12-b1")
        git(self.tree.origin, "tag", "testing/26.12-b7", env=self.tree.env)
        self.phase("finish")
        self.assertEqual(self.tags(), ["build/26.12-b1", "dev/26.12-b8", "testing/26.12-b7"])

    def test_three_collisions_stop_and_repair_the_last_winner_too(self):
        self.ready()
        sign = release_sign.sign_tag

        def race(root, name, *args):
            sign(root, name, *args)
            self.other_tag(name)

        with patch.object(release_sign, "sign_tag", side_effect=race):
            self.phase("finish", expected=1)
        self.assertEqual(self.tags(), [f"dev/26.12-b{n}" for n in (1, 2, 3)])
        self.assertEqual(self.registry("docker.io/dtagdevsec/cowrie:26.12-b3").read_text().strip(), self.theirs)
        self.assertFalse(Path(self.tree.home, "manifest.json").exists())

    def test_collision_requires_a_trusted_signature_before_repair(self):
        self.ready()
        self.other_tag(key=release_tree.make_key(str(self.base))[0])
        self.phase("finish", expected=1)
        self.assertNotIn("imagetools create", self.calls())
        self.assertEqual(self.tags(), ["dev/26.12-b1"])

    def test_collision_requires_a_manifest_for_the_signed_commit(self):
        self.ready()
        self.other_tag(commit="f" * 40)
        self.phase("finish", expected=1)
        self.assertNotIn("imagetools create", self.calls())
        self.assertEqual(self.tags(), ["dev/26.12-b1"])

    def test_a_local_tag_is_never_replaced_or_deleted(self):
        self.ready()
        git(self.tree.root, "tag", "dev/26.12-b1", env=self.tree.env)
        self.phase("finish", expected=1)
        self.assertEqual(git(self.tree.root, "cat-file", "-t", "refs/tags/dev/26.12-b1",
                             env=self.tree.env).stdout.strip(), "commit")
        self.assertEqual(self.tags(), [])

    def test_a_different_object_after_signing_is_not_ours_to_push_or_remove(self):
        self.ready()
        sign = release_sign.sign_tag

        def different_tag(root, name, commit, message, key):
            manifest = json.loads(message)
            manifest["images"]["cowrie"]["digest"] = self.theirs
            sign(root, name, commit, release_manifest.dumps(manifest), key)

        with patch.object(release_sign, "sign_tag", side_effect=different_tag):
            self.phase("finish", expected=1)
        self.assertEqual(self.tags(), [])
        with patch.dict(os.environ, self.tree.env, clear=True):
            other = release_manifest.from_tag(self.tree.root, "dev/26.12-b1")
        self.assertEqual(other["images"]["cowrie"]["digest"], self.theirs)

    def test_a_rejected_push_is_not_a_collision(self):
        self.ready()
        hook = Path(self.tree.origin, "hooks/pre-receive")
        hook.write_text('#!/bin/sh\necho refused >> "$HOME/rejections"\nexit 1\n')
        hook.chmod(0o755)
        self.phase("finish", expected=1)
        self.assertEqual(Path(self.tree.home, "rejections").read_text(), "refused\n")
        self.assertEqual(self.tags(), [])
        self.assertNotIn("imagetools create", self.calls())
        self.assertEqual(git(self.tree.root, "tag", env=self.tree.env).stdout, "")

    def test_digest_disagreement_or_missing_label_is_rc_1(self):
        self.built()
        ref = "ghcr.io/telekom-security/cowrie:26.12-b1"
        self.registry(ref).write_text(self.theirs)
        self.assertIn(ref, self.phase("digests", expected=1))
        self.overrides["STUB_BASE_FAIL"] = ref
        self.assertIn(ref, self.phase("digests", expected=1))
        self.assertNotIn("digests", json.loads(self.plan_file.read_bytes()))

    def test_a_drifting_label_is_rc_1(self):
        self.tag_plan(self.built())
        self.built()
        self.phase("digests")
        ref = "docker.io/dtagdevsec/adbhoney:26.12-b2"
        self.overrides["STUB_CREATE_DRIFT"] = ref
        out = self.phase("labels", expected=1)
        self.assertIn(f"{ref} points to {self.registry(ref).read_text().strip()}, the manifest names sha256:", out)
        self.assertEqual(self.tags(), ["dev/26.12-b1"])

    def test_labels_refuse_24_04(self):
        self.built()
        self.phase("digests")
        self.assertIn("24.04.2 is refused", self.phase("labels", "--label", "24.04.2", expected=2))
        self.assertNotIn("imagetools create", self.calls())

    def test_stale_and_adopted_images_keep_their_original_build(self):
        self.tag_plan(self.built())
        release_tree.commit(self.tree, files={"docker/cowrie/dist/run.sh": "changed\n"})
        release_tree.push(self.tree)
        plan = self.ready("--images", "adbhoney")
        self.phase("finish")
        images = json.loads(Path(self.tree.home, "manifest.json").read_bytes())["images"]
        for name in ("adbhoney", "cowrie"):
            self.assertEqual(images[name], plan["images"][name]["entry"])
            for reg in plan["registries"]:
                self.assertEqual(self.registry(f"{reg}/{name}:26.12-b2").read_text().strip(), "sha256:" + "a" * 64)

    def test_signing_rechecks_the_checkout_and_key(self):
        self.ready()
        original = self.key
        self.key, _ = release_tree.make_key(str(self.base))
        self.assertIn("allowed_signers", self.phase("finish", expected=2))
        self.key = original
        release_tree.commit(self.tree)
        release_tree.push(self.tree)
        self.assertIn("checkout", self.phase("finish", expected=2))
        self.assertEqual(self.tags(), [])

    def test_invalid_manifest_is_not_signed(self):
        self.ready()
        plan = json.loads(self.plan_file.read_bytes())
        plan["images"]["cowrie"]["source_hash"] = "bad"
        self.plan_file.write_text(json.dumps(plan))
        self.assertIn("manifest", self.phase("finish", expected=1))
        self.assertEqual(self.tags(), [])

    def test_url_writes_manifest_and_signature(self):
        plan = self.built("--root", ".", "--manifest-out", self.out, target="url")
        self.assertEqual(plan.get("root"), self.tree.root)
        self.assertNotIn(self.key, self.plan_file.read_text())
        self.phase("digests")
        self.phase("labels")
        self.assertIn(f"Upload {self.out} and {self.out}.sig", self.phase("finish"))
        manifest = json.loads(Path(self.out).read_bytes())
        self.assertEqual(release_manifest.problems(manifest, self.tree.root), [])
        self.assertIsNone(manifest["images"]["cowrie"]["built_in"])
        with patch.dict(os.environ, self.tree.env, clear=True):
            self.assertTrue(release_sign.verify_file(self.tree.root, self.out, self.out + ".sig"))
        self.assertEqual(self.tags(), [])
        self.assertEqual(Path(self.out).read_bytes(), Path(self.tree.home, "manifest.json").read_bytes())

    def test_local_writes_compose_local_only_with_built_images(self):
        self.tag_plan(self.built())
        file = Path(self.tree.root, "compose.local.yml")
        file.write_text("my override\n")
        _, plan = self.planned("--target", "local", "--images", "cowrie", "--rebuild", "--compose-local",
                               "--manifest-out", self.out)
        self.phase("digests")
        self.phase("finish")
        tag = "tpot-local/cowrie:26.12-dev.20261221T100000"
        self.assertEqual(yaml.safe_load(file.read_text()),
                         {"services": {"cowrie": {"image": tag, "pull_policy": "never"}}})
        self.assertEqual([p.read_text() for p in file.parent.glob("compose.local.yml.bak-*")], ["my override\n"])
        images = json.loads(Path(self.out).read_bytes())["images"]
        self.assertEqual(images["adbhoney"], plan["images"]["adbhoney"]["entry"])
        self.assertEqual(images["cowrie"], {"image": "cowrie", "local_tag": tag, "built_in": None,
                                            "image_id": "sha256:" + hashlib.sha256(tag.encode()).hexdigest(),
                                            "source_hash": plan["images"]["cowrie"]["source_hash"]})

    def test_the_manifest_is_always_in_the_log(self):
        self.planned("--target", "local", "--images", "cowrie")
        self.phase("digests")
        self.phase("finish")
        manifest = json.loads(Path(self.tree.home, "manifest.json").read_bytes())
        self.assertEqual(list(manifest["images"]), ["cowrie"])
        self.assertNotIn("imagetools create", self.calls())

    def test_a_broken_compose_link_is_not_discarded(self):
        link = Path(self.tree.root, "compose.local.yml")
        link.symlink_to("missing.yml")
        self.planned("--target", "local", "--compose-local")
        self.phase("digests")
        self.phase("finish", expected=3)
        self.assertTrue(link.is_symlink())


class DockerignoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        self.context = tmp.name

    def patterns(self, text: str, name: str = ".dockerignore", dockerfile: str = "Dockerfile"):
        Path(self.context, name).write_bytes(text.encode("utf-8"))
        return release_dockerignore.load(self.context, dockerfile)

    def test_patterns_follow_docker(self):
        for pattern, path, excluded in (
                ("*.pyc", "a.pyc", True), ("*.pyc", "tools/a.pyc", False),
                ("**/*.pyc", "tools/x/a.pyc", True), ("**/*.pyc", "a.pyc", True),
                ("tools/__pycache__/", "tools/__pycache__/a.pyc", True), ("tools/__pycache__/", "tools/a.pyc", False),
                ("a/**/b", "a/b", True), ("a/**/b", "a/x/y/b", True), ("a/**/b", "a/xb", False),
                ("dist/**", "dist/x/y", True), ("dist/**", "distx", False),
                ("/build", "build/x", True), ("./build", "build/x", True),
                ("?.log", "a.log", True), ("?.log", "ab.log", False), ("a.b", "axb", False),
                ("**.pyc", "a/b.pyc", True), ("**x*", "a/xb", True), ("**x*", "a/bxb", False)):
            with self.subTest(pattern=pattern, path=path):
                self.assertIs(release_dockerignore.excluded(self.patterns(pattern + "\n"), path), excluded)

    def test_the_last_matching_line_decides(self):
        patterns = self.patterns("*.log\n!keep.log\n")
        self.assertTrue(release_dockerignore.excluded(patterns, "x.log"))
        self.assertFalse(release_dockerignore.excluded(patterns, "keep.log"))

    def test_an_exclusion_after_an_exception_ignores_the_whole_file(self):
        # BuildKit walks folder by folder and keeps a result per line; Docker sends these files
        for text in ("*\n!**/*.py\ntests\n", "dist\n!dist/keep/**\ndist/keep\n", "!keep.log\n*.log\n"):
            with self.subTest(text=text):
                self.assertIsNone(self.patterns(text))

    def test_comments_blank_lines_spaces_and_bom(self):
        patterns = self.patterns("\ufeff# c\n\n  *.tmp  \n")
        self.assertTrue(release_dockerignore.excluded(patterns, "a.tmp"))
        self.assertFalse(release_dockerignore.excluded(patterns, "# c"))

    def test_unsupported_syntax_ignores_the_whole_file(self):
        for text in ("*.log\n[ab].txt\n", "*.log\na].txt\n", "*.log\na\\*.txt\n", "*.log\n!\n", "*.log\n*^x\n"):
            with self.subTest(text=text):
                self.assertIsNone(self.patterns(text))

    def test_the_dockerfile_s_own_ignore_file_wins(self):
        self.patterns("*.log\n")
        patterns = self.patterns("*.md\n", name="Dockerfile.dockerignore")
        self.assertTrue(release_dockerignore.excluded(patterns, "a.md"))
        self.assertFalse(release_dockerignore.excluded(patterns, "a.log"))

    def test_no_ignore_file(self):
        self.assertIsNone(release_dockerignore.load(self.context, "Dockerfile"))

    def test_a_linked_ignore_file_is_not_read(self):
        self.patterns("*.log\n")
        outside = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(outside.cleanup)
        Path(outside.name, "ignore").write_text("*.md\n")
        Path(self.context, "Dockerfile.dockerignore").symlink_to(Path(outside.name, "ignore").resolve())
        self.assertIsNone(release_dockerignore.load(self.context, "Dockerfile"))

    def test_a_file_name_with_a_newline_counts_as_sent(self):
        # Go's prefix and suffix shortcuts match a newline, Python's .* does not
        self.assertFalse(release_dockerignore.excluded(self.patterns("dist\n!dist/**\n"), "dist/a\nb"))
        self.assertFalse(release_dockerignore.excluded(self.patterns("*\n"), "a\nb"))
