"""Resolve and pin build contexts against local Git repositories only."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tpotctl.release_git import BuildError, git
from tpotctl.release_repos import (
    REPOS, _bare, _in_bare, _latest, Repo, Resolved, context_url, file_problems, load, local_repo, pin_repos,
    reachable_from_main, ref_problem, resolve,
)
from tpotctl.tests import release_tree

ROOT = release_tree.ROOT
BUILDER = "docker/_builder/docker-compose.yml"
MAP = "docker/elk/map/docker-compose.yml"
EWS = "docker/ewsposter/docker-compose.yml"


class RepoCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        self.tree = release_tree.make_tree(tmp.name, branch="main")
        env = patch.dict(os.environ, self.tree.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        # tempfile caches TMPDIR beyond this checkout's lifetime.
        tempdir = patch.object(tempfile, "tempdir", self.tree.home)
        tempdir.start()
        self.addCleanup(tempdir.stop)
        self.origin = self.tree.origin
        self.sha_on_main = git(self.origin, "rev-parse", "HEAD").stdout.strip()
        git(self.tree.root, "switch", "-c", "next")
        self.sha = release_tree.commit(self.tree)
        release_tree.push(self.tree)


class RefsTest(RepoCase):
    def repo(self, ref: str) -> Repo:
        return Repo("map", self.origin, ref, "main", ("map",), (BUILDER, MAP))

    def test_resolve_kinds(self):
        git(self.origin, "tag", "-a", "4.0.0", "-m", "annotated")
        git(self.origin, "tag", "abcd")
        for ref, kind, commit in (("next", "branch", self.sha), ("4.0.0", "tag", self.sha_on_main),
                                  ("abcd", "tag", self.sha_on_main)):
            with self.subTest(ref=ref):
                self.assertEqual(resolve(self.repo(ref), self.tree.root), Resolved(self.repo(ref), kind, commit, None, False))
        offline = self.repo(self.sha)._replace(url=self.origin + ".missing")
        self.assertEqual(resolve(offline, self.tree.root), Resolved(offline, "commit", self.sha, None, False))
        with self.assertRaises(BuildError) as caught:
            resolve(offline._replace(ref="next"), self.tree.root)
        self.assertEqual(caught.exception.rc, 3)
        for ref, text in ((self.sha[:12], "short commit ids are refused"), ("nope", "is no branch or tag"),
                          ("4.0.0^{}", "is no branch or tag")):
            with self.subTest(ref=ref):
                with self.assertRaisesRegex(BuildError, text) as caught:
                    resolve(self.repo(ref), self.tree.root)
                self.assertEqual(caught.exception.rc, 2)

    def test_resolve_asks_git_in_the_checkout(self):
        # under sudo git runs as the owner of its folder: the checkout, never the cwd
        with patch("tpotctl.release_repos.git",
                   return_value=subprocess.CompletedProcess([], 0, f"{self.sha}\trefs/heads/next\n", "")) as run:
            resolve(self.repo("next"), self.tree.root)
        self.assertEqual(run.call_args.args[:2], (self.tree.root, "ls-remote"))

    def test_local_repo(self):
        repo = self.repo("next")
        self.assertEqual(local_repo(repo, self.tree.root), Resolved(repo, "local", self.sha, self.tree.root, False))
        Path(self.tree.root, "new").touch()
        self.assertTrue(local_repo(repo, self.tree.root).dirty)
        for path in (self.tree.home, self.origin):
            with self.subTest(path=path):
                with self.assertRaises(BuildError) as caught:
                    local_repo(repo, path)
                self.assertEqual(caught.exception.rc, 2)

    def test_reachable_from_main(self):
        self.assertTrue(reachable_from_main(self.repo("next"), self.sha_on_main))
        self.assertFalse(reachable_from_main(self.repo("next"), self.sha))

    def test_reachable_from_main_under_safe_bare_repository_explicit(self):
        explicit = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.bareRepository",
                    "GIT_CONFIG_VALUE_0": "explicit"}
        with patch.dict(os.environ, explicit):
            self.assertTrue(reachable_from_main(self.repo("next"), self.sha_on_main))
            self.assertFalse(reachable_from_main(self.repo("next"), self.sha))

    def test_partial_clone_answers_like_a_full_one(self):
        # a local path makes git ignore --filter; file:// with allowFilter takes the partial clone path
        git(self.origin, "config", "uploadpack.allowFilter", "true")
        git(self.origin, "tag", "-a", "v4.1.0", "-m", "release", self.sha_on_main)
        repo = self.repo("next")._replace(url="file://" + self.origin)
        with _bare(repo, 30) as directory:
            # the filter config is written even when the server ignores it: only missing objects prove it
            listed = _in_bare(directory, "rev-list", "--objects", "--missing=print", "refs/heads/main").stdout
            self.assertIn("\n?", "\n" + listed)
        self.assertTrue(reachable_from_main(repo, self.sha_on_main))
        self.assertFalse(reachable_from_main(repo, self.sha))
        self.assertEqual(_latest(repo, 30), "v4.1.0")

    def test_refs_refused_by_branch(self):
        def on_main(resolved: Resolved) -> bool:
            return resolved.commit == self.sha_on_main

        cases = (("dev", "26.12", "branch", "next", self.sha, None),
                 ("dev", "26.12", "tag", "basemap-20260901-z6", self.sha, "no release tag"),
                 ("build", "27.03", "tag", "v4.1.0-rc.1", self.sha, None),
                 ("testing", "27.01", "commit", self.sha_on_main, self.sha_on_main, None),
                 ("testing", "27.01", "commit", self.sha, self.sha, "reachable from main"),
                 ("testing", "27.01", "branch", "next", self.sha, "not branch next"),
                 ("testing", "27.01", "tag", "v4.1.0-rc.1", self.sha, None),
                 ("testing", "27.03", "tag", "v4.1.0-rc.1", self.sha_on_main, "release tag reachable from main"),
                 ("testing", "27.03", "commit", self.sha, self.sha, "release tag reachable from main"),
                 ("testing", "27.03", "tag", "4.0.0", self.sha_on_main, None),
                 ("testing", "27.03", "tag", "4.1.0", self.sha, "release tag reachable from main"),
                 ("build", "27.03", "local", "next", self.sha, "--target local only"))
        for prefix, version, kind, ref, commit, text in cases:
            with self.subTest(prefix=prefix, version=version, ref=ref):
                resolved = Resolved(self.repo(ref), kind, commit, None, False)
                problem = ref_problem(prefix, version, resolved, on_main)
                if text is None:
                    self.assertIsNone(problem)
                else:
                    self.assertIn(text, problem)


class PinsTest(RepoCase):
    def setUp(self):
        super().setUp()
        self.root = Path(self.tree.root)
        for rel in (REPOS, BUILDER, MAP, EWS):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, self.root / rel)
        self.repos = load(self.tree.root)
        # Only the isolated gitconfig maps the official names to the fixture.
        for repo in self.repos.values():
            git(self.tree.root, "config", "--global", "--add", f"url.{self.origin}.insteadOf", repo.url)
        git(self.origin, "branch", self.repos["map"].main, "main")

    def contents(self):
        return {rel: (self.root / rel).read_bytes() for rel in (REPOS, BUILDER, MAP, EWS)}

    def test_a_fork_is_refused(self):
        data = json.loads((self.root / REPOS).read_bytes())
        data["repos"]["ewsposter"]["url"] = "https://github.com/someone/ewsposter"
        (self.root / REPOS).write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(BuildError, "ewsposter: .* is no repository of telekom-security") as caught:
            load(self.tree.root)
        self.assertEqual(caught.exception.rc, 2)

    def test_the_shipped_files_follow_repos_json(self):
        self.assertEqual(file_problems(str(ROOT), load(str(ROOT))), [])

    def test_only_one_context_per_real_build(self):
        repo = self.repos["map"]._replace(services=("a", "b"), files=(MAP,))
        line = f"        map: {context_url(repo, repo.ref)}\n"
        service = "  a:\n    build:\n      additional_contexts:\n" + line
        for text in (service + line + "  b:\n    build:\n      context: .\n",
                     service + service.replace("  a:", "  other:"),
                     "  a:\n    build:\n      dockerfile_inline: |\n        additional_contexts:\n  " + line):
            with self.subTest(text=text):
                (self.root / MAP).write_text("services:\n" + text, encoding="utf-8")
                self.assertEqual(file_problems(self.tree.root, {"map": repo}),
                                 [f"{MAP}: map context is not {repo.ref}"])

    def test_no_release_on_the_last_main_leaves_all_files_untouched(self):
        git(self.origin, "branch", "-f", self.repos["map"].main, "next")
        git(self.origin, "tag", "1.0.0", "next")
        before = self.contents()
        with self.assertRaisesRegex(BuildError, "tpotmobile: no release tag on main") as caught:
            pin_repos(self.tree.root, {})
        self.assertEqual(caught.exception.rc, 1)
        self.assertEqual(self.contents(), before)

    def test_pin_does_not_follow_a_compose_link_out_of_the_checkout(self):
        other = Path(self.tree.home, "another.yml")
        (self.root / MAP).rename(other)
        (self.root / MAP).symlink_to(other)
        before = self.contents()
        with self.assertRaises(BuildError):
            pin_repos(self.tree.root, {"map": "main"})
        self.assertEqual(self.contents(), before)

    def test_pin_repos(self):
        for tag in ("1.0.0", "1.2.0", "v1.9.9", "v1.11.0-rc.1", "basemap-x"):
            git(self.origin, "tag", tag)
        git(self.origin, "tag", "-a", "v1.10.0", "-m", "latest on main")
        git(self.origin, "tag", "2.0.0", "next")
        before = self.contents()
        self.assertCountEqual(pin_repos(self.tree.root, {}), before)
        self.assertEqual({repo.ref for repo in load(self.tree.root).values()}, {"v1.10.0"})
        for rel in (BUILDER, MAP, EWS):
            expected = before[rel]
            for repo in self.repos.values():
                if rel in repo.files:
                    expected = expected.replace(context_url(repo, repo.ref).encode(),
                                                context_url(repo, "v1.10.0").encode())
            self.assertEqual((self.root / rel).read_bytes(), expected)
        self.assertEqual(pin_repos(self.tree.root, {}), [])

    def test_explicit_pin_changes_only_the_build_context_even_with_crlf(self):
        repo = self.repos["map"]
        old = context_url(repo, repo.ref).encode()
        text = (self.root / MAP).read_bytes().replace(b"\n", b"\r\n")
        comment = b"# map: " + old + b"\r\n"
        (self.root / MAP).write_bytes(comment + text)
        self.assertCountEqual(pin_repos(self.tree.root, {"map": "main"}), (REPOS, MAP, BUILDER))
        self.assertEqual((self.root / MAP).read_bytes(),
                         comment + text.replace(old, context_url(repo, "main").encode()))
        self.assertEqual(load(self.tree.root)["ewsposter"], self.repos["ewsposter"])

    def test_a_late_bad_pin_or_context_leaves_all_files_untouched(self):
        before = self.contents()
        with self.assertRaisesRegex(BuildError, "is no branch or tag"):
            pin_repos(self.tree.root, {"map": "main", "ewsposter": "nope"})
        self.assertEqual(self.contents(), before)
        for old, new in ((b"ewsposter:", b"other:"), (b"additional_contexts:", b"args:"),
                         (b"build:", b"other:"), (b".git#", b".git#wrong")):
            with self.subTest(old=old):
                broken = before[EWS].replace(old, new, 1)
                (self.root / EWS).write_bytes(broken)
                self.assertEqual(file_problems(self.tree.root, self.repos),
                                 [f"{EWS}: ewsposter context is not {self.repos['ewsposter'].ref}"])
                with self.assertRaises(BuildError):
                    pin_repos(self.tree.root, {"map": "main", "ewsposter": "next"})
                self.assertEqual(self.contents(), {**before, EWS: broken})

    def test_pin_repos_cli_rc(self):
        before = self.contents()
        for args, rc in ((["nope=1.0.0"], 2), (["map"], 2), (["map="], 2), (["--bad"], 2),
                         ([], 1), (["map=main"], 0), (["map=next"], 3)):
            with self.subTest(args=args):
                if rc == 3:
                    before = self.contents()
                    Path(self.origin).rename(self.origin + ".offline")
                result = subprocess.run([sys.executable, "-m", "tpotctl.release", "pin-repos",
                                         "--root", self.tree.root, *args], cwd=self.tree.root,
                                        env=dict(self.tree.env, PYTHONPATH=str(ROOT)), timeout=30,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, rc, result.stderr)
                if rc:
                    self.assertTrue(result.stderr)
                    self.assertEqual(self.contents(), before)
                else:
                    self.assertEqual(load(self.tree.root)["map"].ref, "main")
                if rc == 1:
                    self.assertIn("no release tag on", result.stderr)
