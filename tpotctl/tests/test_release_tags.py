"""Release naming, checkout ownership and the isolated release fixtures."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tpotctl.release_tags import (
    Tag, channel_for, label_problem, next_build, parse, prefix_for, remote_tags, stamp, version_problem,
)
from tpotctl import release_git
from tpotctl.release_git import BuildError, Owner, as_owner
from tpotctl.schema_check import load_schema, validate
from tpotctl.tests import release_tree


class TagsTest(unittest.TestCase):
    def test_parse(self):
        tag = parse("testing/27.03-b12")
        self.assertEqual(tag, Tag("testing", "27.03", 12))
        self.assertEqual(tag.name, "testing/27.03-b12")
        self.assertEqual(tag.label, "27.03-b12")
        for bad in ("24.04.1", "testing/27.03-b0", "release/27.03-b1", "dev/27.3-b1",
                    "basemap-20260901-z6", "build/27.03-b01", "dev/27.03-b1\n"):
            self.assertIsNone(parse(bad), bad)

    def test_prefix_and_channel(self):
        for branch, prefix in (("main", "testing"), ("maint-27.03", "testing"), ("dev-27.06", "dev"),
                               ("feat/x", "build"), (None, "build"), ("legacy", "build"),
                               ("dev-27.13", "build"), ("maint-27.03-fix", "build")):
            self.assertEqual(prefix_for(branch), prefix, branch)
        self.assertIsNone(channel_for("build"))
        self.assertEqual(channel_for("stable"), "stable")

    def test_next_build_counts_over_all_prefixes(self):
        names = ["dev/27.03-b3", "build/27.03-b9", "testing/27.03-b4", "dev/27.06-b20", "v27.03"]
        self.assertEqual(next_build("27.03", names), 10)
        self.assertEqual(next_build("27.09", names), 1)
        self.assertEqual(next_build("27.03", names + ["stable/27.03-b10"]), 11)

    def test_version_problem(self):
        tags = [Tag("testing", "27.03", 4), Tag("testing", "26.12", 20), Tag("dev", "27.06", 8)]
        self.assertIn("no YY.MM", version_problem("dev-26.12", "24.04.2", []))
        self.assertIn("expects 27.01", version_problem("dev-27.01", "26.12", []))
        self.assertIn("expects 27.01", version_problem("maint-27.01", "27.03", []))
        self.assertIsNone(version_problem("dev-26.12", "26.12", []))
        self.assertIn("older than testing/27.03-b4", version_problem("main", "27.01", tags))
        self.assertIsNone(version_problem("main", "27.03", tags))
        self.assertIn("older than 26.12", version_problem("main", "26.09", []))
        self.assertIsNone(version_problem(None, "27.01", tags))
        self.assertIsNone(version_problem("other", "26.12", tags))

    def test_label_problem(self):
        for label in ("24.04.2", "24.04-b1", "27.03", "latest", "27.03-b0", "27.13-b1",
                      "27.03-b01", "27.03-dev.20270308T14021"):
            self.assertIsNotNone(label_problem(label), label)
        for label in ("27.03-b12", "27.03-url.20270308T140211", "27.03-dev.20270308T140211"):
            self.assertIsNone(label_problem(label), label)

    def test_stamp_uses_utc(self):
        now = datetime(2027, 3, 9, 0, 2, 11, tzinfo=timezone(timedelta(hours=2)))
        self.assertEqual(stamp(now), "20270308T220211")


class GitTest(unittest.TestCase):
    owner = Owner(1000, 1001, "tpot", "/home/tpot")

    def test_as_owner(self):
        self.assertTrue(as_owner(0, 1000))
        self.assertFalse(as_owner(0, 0))
        self.assertFalse(as_owner(1000, 1000))
        self.assertFalse(as_owner(1000, 1001))

    def test_git_runs_as_the_owner_under_sudo(self):
        with mock.patch("os.geteuid", return_value=0), \
             mock.patch.object(release_git, "owner_of", return_value=self.owner), \
             mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            release_git.git("/x", "status")
            release_git.run_as_owner("/x", ["release/ci.sh", "--strict"])
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            kwargs = call.kwargs
            self.assertEqual((kwargs["user"], kwargs["group"], kwargs["env"]["HOME"]), (1000, 1001, "/home/tpot"))
            self.assertEqual(kwargs["extra_groups"], [])

    def test_ssh_remote_under_sudo_needs_the_agent(self):
        for command, url in (("fetch", "git@github.com:x/y"), ("push", "ssh://git@example.org/x/y"),
                             ("ls-remote", "git@example.org:x/y")):
            with self.subTest(command=command), mock.patch.dict(os.environ, {}, clear=True), \
                 mock.patch("os.geteuid", return_value=0), \
                 mock.patch.object(release_git, "owner_of", return_value=self.owner), \
                 mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, url + "\n", "")), \
                 self.assertRaises(BuildError) as caught:
                release_git.git("/x", command, "origin")
            self.assertEqual(caught.exception.rc, 3)
            self.assertIn("--preserve-env=SSH_AUTH_SOCK", caught.exception.hints[0])

    def test_ci_refuses_a_root_checkout(self):
        with mock.patch.object(release_git, "owner_of", return_value=Owner(0, 0, "root", "/root")), \
             self.assertRaisesRegex(BuildError, "release/ci.sh refuses root: /x owned by root") as caught:
            release_git.run_as_owner("/x", ["release/ci.sh", "--strict"])
        self.assertEqual(caught.exception.rc, 3)

    def test_git_failures_and_timeouts(self):
        failure = subprocess.CompletedProcess([], 1, "", "earlier\nlast line\n")
        with mock.patch.object(release_git, "owner_of", return_value=self.owner), \
             mock.patch("subprocess.run", return_value=failure) as run:
            self.assertEqual(release_git.git("/x", "status", check=False).returncode, 1)
            with self.assertRaises(BuildError) as caught:
                release_git.git("/x", "status")
            self.assertEqual((caught.exception.rc, caught.exception.message), (3, "git status failed: last line"))
            run.side_effect = subprocess.TimeoutExpired("git", 5)
            with self.assertRaises(BuildError) as caught:
                release_git.git("/x", "status", timeout=5)
            self.assertEqual((caught.exception.rc, caught.exception.message), (3, "git status timed out after 5 s"))

    def test_git_failure_names_the_fatal_line(self):
        stderr = ("fatal: 'origin' does not appear to be a git repository\n"
                  "fatal: Could not read from remote repository.\n\n"
                  "Please make sure you have the correct access rights\nand the repository exists.\n")
        for err, reason in ((stderr, "fatal: Could not read from remote repository."),
                            ("error: failed to push some refs\nhint: Updates were rejected\n",
                             "error: failed to push some refs"),
                            ("first\nlast\n\n", "last")):
            with self.subTest(reason=reason), \
                 mock.patch.object(release_git, "owner_of", return_value=self.owner), \
                 mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 128, "", err)), \
                 self.assertRaises(BuildError) as caught:
                release_git.git("/x", "push", "origin")
            self.assertEqual(caught.exception.message, f"git push failed: {reason}")

    def test_remote_tags_and_head_in_a_tree(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            tree = release_tree.make_tree(tmp)
            key, public = release_tree.make_key(tmp)
            release_tree.allow(tree, public)
            manifest = release_tree.manifest_for(tree, "26.12", 1, "dev", {})
            schema = load_schema(os.path.join(tree.root, "release/manifest.schema.json"))
            self.assertEqual(validate(manifest, schema), [])
            release_tree.tag(tree, "dev/26.12-b1", manifest, key)
            with mock.patch.dict(os.environ, tree.env, clear=True):
                git = release_git.git
                git(tree.root, "push", "origin", "HEAD:refs/tags/unrelated")
                git(tree.root, "-c", f"gpg.ssh.allowedSignersFile={tree.root}/release/allowed_signers",
                    "verify-tag", "dev/26.12-b1")
                message = git(tree.root, "tag", "--list", "dev/26.12-b1", "--format=%(contents:subject)").stdout
                self.assertEqual(json.loads(message), manifest)
                self.assertEqual(remote_tags(tree.root), ["dev/26.12-b1"])
                self.assertEqual(release_git.head(tree.root), ("dev-26.12", manifest["commit"]))
                self.assertEqual(release_git.upstream_commit(tree.root, "dev-26.12"), manifest["commit"])
                self.assertIsNone(release_git.upstream_commit(tree.root, "missing"))
                self.assertFalse(release_git.dirty(tree.root))
                git(tree.root, "checkout", "--detach")
                self.assertEqual(release_git.head(tree.root), (None, manifest["commit"]))
                Path(tree.root, "untracked").touch()
                self.assertTrue(release_git.dirty(tree.root))


class FixtureTest(unittest.TestCase):
    def test_full_compose_has_build_contexts_and_dockerfiles(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            tree = release_tree.make_tree(tmp, full=True)
            services = json.loads(Path(tmp, "compose.json").read_text())["services"]
            self.assertEqual(len(services), 40)
            for service in services.values():
                build = service["build"]
                self.assertTrue(Path(build["context"], build["dockerfile"]).is_file())
                self.assertEqual(build["platforms"], ["linux/amd64", "linux/arm64"])
            self.assertEqual(Path(services["map"]["build"]["context"]), Path(tree.root, "docker/elk/map"))

    def test_docker_stub_resolves_and_retags_images(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            tree = release_tree.make_tree(tmp)
            stub = 'case "$*" in\n' + release_tree.DOCKER_SNIPPET + '\n*) exit 2 ;;\nesac'

            def docker(*args, **env):
                return subprocess.check_output(["bash", "-c", stub, "docker", *args], text=True,
                                               env={**tree.env, **env}).strip()

            def inspect(ref, **env):
                result = docker("buildx", "imagetools", "inspect", ref, "--format", "{{json .Manifest}}", **env)
                return json.loads(result)["digest"]

            src, dst = "alpine:3.20", "ghcr.io/example/cowrie:26.12-b1"
            digest = "sha256:" + hashlib.sha256(src.encode()).hexdigest()
            self.assertEqual(inspect(src), digest)
            self.assertEqual(docker("image", "inspect", src, "--format", "{{.Id}}"), digest)
            image = ("buildx", "imagetools", "inspect", src, "--format", "{{json .Image}}")
            self.assertEqual(json.loads(docker(*image))["created"], "2026-10-01T00:00:00Z")
            created = "2026-09-01T12:00:00Z"
            self.assertEqual(json.loads(docker(*image, STUB_CREATED=created))["created"], created)
            with self.assertRaises(subprocess.CalledProcessError):
                inspect(src, STUB_BASE_FAIL=src)
            create = ("buildx", "imagetools", "create", "-t", dst, "example/cowrie@" + digest)
            docker(*create)
            self.assertEqual(inspect(dst), digest)
            docker(*create, STUB_CREATE_DRIFT=dst)
            self.assertNotEqual(inspect(dst), digest)
            compose = docker("compose", "config", "--format", "json", STUB_COMPOSE_JSON=str(Path(tmp, "compose.json")))
            self.assertEqual(set(json.loads(compose)["services"]), {"adbhoney", "cowrie"})
            self.assertEqual(len(Path(tree.home, "calls").read_text().splitlines()), 10)
