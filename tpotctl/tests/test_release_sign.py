"""SSH release signatures with disposable keys, checkouts and a file-only origin."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tpotctl import release_git
from tpotctl.release_git import BuildError
from tpotctl.release_sign import (
    ALLOWED, REVOKED, allowed, allowed_line, checks, public_line, sign_file, sign_tag, signing_key,
    test_signature as probe_signature, verify_file, verify_tag,
)
from tpotctl.tests import release_tree


class SigningTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.tree = release_tree.make_tree(workspace.name)
        self.root, self.home = self.tree.root, self.tree.home
        environment = patch.dict(os.environ, self.tree.env, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.a, self.public = release_tree.make_key(self.home)
        self.b, self.other = release_tree.make_key(self.home)
        release_tree.allow(self.tree, self.public)

    def git(self, *args, **kwargs):
        return release_git.git(self.root, *args, **kwargs).stdout

    def write(self, name, text):
        path = Path(self.home, name)
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_signing_key_sources(self):
        setting = "TPOT_BUILDER_SIGNING_KEY"
        self.assertEqual(signing_key(self.root, {setting: self.public}), "key::" + self.public)
        self.assertEqual(signing_key(self.root, {setting: self.a}), self.a)
        self.assertEqual(signing_key(self.root, {setting: "~/" + Path(self.a).name}), self.a)
        self.git("config", "user.signingkey", self.a)
        self.assertIsNone(signing_key(self.root, {}))
        self.git("config", "gpg.format", "ssh")
        self.assertEqual(signing_key(self.root, {}), self.a)
        self.assertEqual(signing_key(self.root, {setting: self.b}), self.b)
        self.git("config", "user.signingkey", "~/" + Path(self.a).name)
        self.assertEqual(signing_key(self.root, {"HOME": self.root}), self.a)  # Git's HOME, not the caller's
        for line in ("ecdsa-sha2-nistp256 K comment", "sk-ssh-ed25519@openssh.com K", self.public):
            self.git("config", "user.signingkey", line)
            self.assertEqual(signing_key(self.root, {}), "key::" + line)

    def test_public_key_identity_ignores_comments_but_not_key_fields(self):
        for key in (self.a, self.a + ".pub", "key::" + self.public):
            self.assertEqual(public_line(key).split()[:2], self.public.split()[:2])
            self.assertTrue(allowed(self.root, key))
        self.assertFalse(allowed(self.root, self.b))
        Path(self.root, ALLOWED).write_text(
            f"# {self.other}\nmaintainer {self.public} {self.other}\n", encoding="utf-8")
        self.assertFalse(allowed(self.root, self.b))

    def test_a_signed_tag_verifies_only_with_an_allowed_key(self):
        commit = release_git.head(self.root)[1]
        message = '{"x": 1}\n\n'
        sign_tag(self.root, "dev/26.12-b1", commit, message, self.a)
        sign_tag(self.root, "dev/26.12-b2", commit, '{"x": 2}\n', self.b)
        self.assertTrue(verify_tag(self.root, "dev/26.12-b1"))
        self.assertFalse(verify_tag(self.root, "dev/26.12-b2"))
        tag = self.git("cat-file", "tag", "dev/26.12-b1")
        self.assertIn("\n\n" + message + "-----BEGIN SSH SIGNATURE-----", tag)
        changed = tag.replace("dev/26.12-b1", "dev/26.12-b3").replace('"x": 1', '"x": 3')
        oid = self.git("mktag", input=changed).strip()
        self.git("update-ref", "refs/tags/dev/26.12-b3", oid)
        self.assertFalse(verify_tag(self.root, "dev/26.12-b3"))

    def test_a_signed_tag_does_not_authenticate_another_release_name(self):
        name = "dev/26.12-b1"
        sign_tag(self.root, name, release_git.head(self.root)[1], "{}\n", self.a)
        self.git("update-ref", "refs/tags/stable/26.12-b1", "refs/tags/" + name)
        self.assertFalse(verify_tag(self.root, "stable/26.12-b1"))

    def test_a_revoked_key_no_longer_verifies(self):
        name = "dev/26.12-b1"
        sign_tag(self.root, name, release_git.head(self.root)[1], "{}\n", self.a)
        path = self.write("manifest.json", "{}\n")
        sig = sign_file(path, self.a)
        self.assertTrue(verify_tag(self.root, name))
        self.assertTrue(verify_file(self.root, path, sig))
        revoked = " ".join(self.public.split()[:2]) + " retired"
        Path(self.root, REVOKED).write_text(f"# serial: 2\n{revoked}\n", encoding="utf-8")
        self.assertFalse(allowed(self.root, self.a))
        self.assertFalse(verify_tag(self.root, name))
        self.assertFalse(verify_file(self.root, path, sig))

    def test_file_signature(self):
        path = self.write("manifest.json", "{}\n")
        sig = sign_file(path, self.a)
        self.assertEqual(sig, path + ".sig")
        self.assertTrue(verify_file(self.root, path, sig))
        self.write("manifest.json", '{"changed": 1}\n')
        self.assertFalse(verify_file(self.root, path, sig))
        self.assertFalse(verify_file(self.root, path, sign_file(path, self.b)))
        self.write("manifest.json.sig", "not a signature\n")
        self.assertFalse(verify_file(self.root, path, sig))

    def test_a_git_signature_is_not_a_manifest_signature(self):
        path = self.write("manifest.json", "{}\n")
        subprocess.run(["ssh-keygen", "-Y", "sign", "-f", self.a, "-n", "git", path],
                       check=True, capture_output=True)
        self.assertFalse(verify_file(self.root, path, path + ".sig"))

    def test_a_key_that_cannot_sign_is_rc_3(self):
        with self.assertRaisesRegex(BuildError, "the signing key cannot sign:") as caught:
            probe_signature(os.path.join(self.home, "missing"))
        self.assertEqual(caught.exception.rc, 3)

    def test_an_agent_key_is_probed_then_retried_once(self):
        run = subprocess.run
        calls = []

        def agent(argv, **kwargs):
            calls.append(argv[0])
            if argv == ["ssh-add", "-l"] or len(calls) == 2:
                return subprocess.CompletedProcess(argv, 1, b"", b"agent asleep")
            args = list(argv)
            index = args.index("-f") + 1
            self.assertEqual(Path(args[index]).read_text().strip(), self.public)
            self.assertEqual(args[args.index("-n") + 1], "tpot-test")
            args[index] = self.a
            return run(args, **kwargs)

        with patch("subprocess.run", side_effect=agent):
            probe_signature("key::" + self.public)
        self.assertEqual(calls, ["ssh-add", "ssh-keygen", "ssh-keygen"])

    def test_checks_report_key_source_and_probe_only_push_access(self):
        report = checks(self.root, {"TPOT_BUILDER_SIGNING_KEY": self.a})
        self.assertEqual([(item.name, item.ok) for item in report],
                         [("key", True), ("signs", True), ("git config", None),
                          ("allowed", True), ("push", True)])
        self.assertIn("TPOT_BUILDER_SIGNING_KEY", report[0].detail)
        self.assertIn("gpg.format", report[2].detail)
        self.assertIn("user.signingkey", report[2].detail)
        self.assertIn("ruleset", report[4].detail.lower())
        self.assertEqual(self.git("ls-remote", "--tags", "origin"), "")
        self.git("config", "gpg.format", "ssh")
        self.git("config", "user.signingkey", self.b)
        report = checks(self.root, {})
        self.assertIn("git", report[0].detail)
        self.assertFalse(report[3].ok)

    def test_checks_continue_without_a_key(self):
        self.git("remote", "remove", "origin")
        report = checks(self.root, {})
        self.assertFalse(report[0].ok)
        self.assertEqual((report[-1].name, report[-1].ok), ("push", False))

    def test_allowed_line(self):
        self.assertEqual(allowed_line("alice", "ssh-ed25519 K"),
                         'alice namespaces="git,tpot-manifest" ssh-ed25519 K')

    def test_shipped_files_start_with_a_serial(self):
        for name in (ALLOWED, REVOKED):
            self.assertEqual(Path(release_tree.ROOT, name).read_text().splitlines()[0], "# serial: 1")
