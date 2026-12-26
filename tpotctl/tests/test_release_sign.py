"""SSH release signatures with disposable keys, checkouts and a file-only origin."""

from __future__ import annotations

import hashlib
import io
import os
import shlex
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tpotctl import release_git, release_sign
from tpotctl.release_git import BuildError
from tpotctl.release_sign import (
    ALLOWED, REVOKED, allowed, allowed_line, checks, public_line, sign_file, sign_tag, signing_key,
    test_signature as probe_signature, verify_file, verify_tag, vtpm_download,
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

    def test_a_home_path_is_the_checkout_owners_under_sudo(self):
        # sudo ./builder.sh: ~/ of a setting made as the user is the owner's home, not root's
        environ = {"TPOT_BUILDER_SIGNING_KEY": "~/.ssh/k", "HOME": "/root"}
        for euid, owner_uid, home in ((0, 1000, "/home/alice"), (1000, 1000, "/root"), (0, 0, "/root")):
            owner = release_git.Owner(owner_uid, owner_uid, "alice", "/home/alice")
            with self.subTest(euid=euid, owner=owner_uid), \
                    patch.object(release_sign, "owner_of", return_value=owner), \
                    patch.object(release_sign.os, "geteuid", return_value=euid):
                self.assertEqual(signing_key("/checkout", environ), home + "/.ssh/k")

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

    def test_shipped_files_start_with_the_same_serial(self):
        first = [Path(release_tree.ROOT, name).read_text(encoding="utf-8").splitlines()[0]
                 for name in (ALLOWED, REVOKED)]
        self.assertRegex(first[0], r"^# serial: [1-9][0-9]*$")
        self.assertEqual(first[1], first[0])

    def test_shipped_signers_are_two_build_keys_at_least(self):
        # a working and a spare key: a lost key blocks no build and no change of keys
        revoked = {tuple(line.split()[:2]) for line in
                   Path(release_tree.ROOT, REVOKED).read_text(encoding="utf-8").splitlines()
                   if line.strip() and not line.startswith("#")}
        keys = set()
        for line in Path(release_tree.ROOT, ALLOWED).read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            name, namespaces, kind, blob = line.split()[:4]
            self.assertTrue(release_sign.PRINCIPAL.fullmatch(name), line)
            self.assertEqual(namespaces, f'namespaces="{release_sign.NAMESPACES}"')
            subprocess.run(["ssh-keygen", "-l", "-f", "/dev/stdin"], input=f"{kind} {blob}\n".encode(),
                           stdout=subprocess.DEVNULL, check=True)
            self.assertNotIn((kind, blob), revoked)
            keys.add((kind, blob))
        self.assertGreaterEqual(len(keys), 2)


class VtpmDownloadTest(unittest.TestCase):
    """ssh-tpm-agent through a curl stub that serves a tarball of the test: never the network."""

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        stubs = self.work / "stubs"
        stubs.mkdir()
        self.target = self.work / "home/.local/share/tpotce/bin"
        self.served = self.work / "served.tar.gz"
        self.urls = self.work / "urls"
        curl = stubs / "curl"
        curl.write_text('#!/bin/sh\nwhile [ "$#" -gt 1 ]; do [ "$1" = -o ] && out="$2"; shift; done\n'
                        f'echo "$1" >> {shlex.quote(str(self.urls))}\n'
                        f'cp {shlex.quote(str(self.served))} "$out"\n', encoding="utf-8")
        curl.chmod(0o755)
        self.path = f"{stubs}:{os.environ['PATH']}"
        environment = patch.dict(os.environ, {"PATH": self.path})
        environment.start()
        self.addCleanup(environment.stop)

    def serve(self, links=False):
        """A tarball like upstream's, with members no install may take; its sha256."""
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as tar:
            def add(name, text=b"#!/bin/sh\n", kind=tarfile.REGTYPE, link=""):
                info = tarfile.TarInfo(name)
                info.type, info.linkname, info.size, info.mode = kind, link, len(text), 0o777
                tar.addfile(info, io.BytesIO(text) if kind == tarfile.REGTYPE else None)
            add("ssh-tpm-agent/ssh-tpm-agent", b"agent")
            add("ssh-tpm-agent/ssh-tpm-keygen", b"keygen")
            add("ssh-tpm-agent/README.md", b"readme")
            add("../ssh-tpm-add", b"evil")
            add(str(self.work / "ssh-tpm-add"), b"evil")
            if links:
                add("ssh-tpm-agent/ssh-tpm-add", kind=tarfile.SYMTYPE, link="/etc/passwd")
        self.served.write_bytes(data.getvalue())
        return hashlib.sha256(data.getvalue()).hexdigest()

    def test_vtpm_download_checks_the_sha256(self):
        self.serve()
        result = subprocess.run([sys.executable, "-m", "tpotctl.release_sign", "vtpm-download", str(self.target),
                                 "--arch", "amd64"], capture_output=True, text=True,
                                env=dict(os.environ, PATH=self.path, TPOT_GUM="off"), timeout=60)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("sha256", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.urls.read_text().split(), [
            "https://github.com/Foxboron/ssh-tpm-agent/releases/download/v0.9.0/ssh-tpm-agent-v0.9.0-linux-amd64.tar.gz"])
        self.assertEqual(list(self.target.iterdir()) if self.target.exists() else [], [])

    def test_vtpm_download_installs_only_the_binaries_and_only_once(self):
        digest = self.serve(links=True)
        with patch.dict(release_sign.VTPM_SHA256, {"arm64": digest}):
            self.assertTrue(vtpm_download(str(self.target), "arm64"))
            self.assertEqual(sorted(p.name for p in self.target.iterdir()),
                             ["ssh-tpm-agent", "ssh-tpm-agent.sha256", "ssh-tpm-keygen"])
            self.assertEqual((self.target / "ssh-tpm-keygen").read_bytes(), b"keygen")
            self.assertEqual((self.target / "ssh-tpm-agent").stat().st_mode & 0o7777, 0o755)
            self.assertFalse((self.work / "ssh-tpm-add").exists())
            self.assertFalse((self.work / "home/.local/share/tpotce/ssh-tpm-add").exists())
            # the marker of this hash and both binaries: no second download
            self.assertFalse(vtpm_download(str(self.target), "arm64"))
            self.assertEqual(len(self.urls.read_text().splitlines()), 1)
        # another pinned hash (a new release): downloaded again
        with patch.dict(release_sign.VTPM_SHA256, {"arm64": "0" * 64}):
            with self.assertRaises(BuildError) as raised:
                vtpm_download(str(self.target), "arm64")
        self.assertEqual(raised.exception.rc, 3)
        self.assertEqual(len(self.urls.read_text().splitlines()), 2)

    def test_vtpm_download_knows_only_two_machines(self):
        with patch.object(release_sign.platform, "machine", return_value="riscv64"):
            with self.assertRaises(BuildError) as raised:
                vtpm_download(str(self.target))
        self.assertEqual(raised.exception.rc, 3)
        self.assertFalse(self.urls.exists())


class CliTest(unittest.TestCase):

    def run_cli(self, *args, **env):
        return subprocess.run([sys.executable, "-m", "tpotctl.release_sign", *args], capture_output=True, text=True,
                              env=dict(os.environ, TPOT_GUM="off", **env), timeout=60)

    def test_errors_are_one_line_with_the_rc(self):
        for args, rc in ((["allowed-line", "a b", "ssh-ed25519 K"], 2), (["nonsense"], 2),
                         (["public", "/nonexistent/key"], 2), (["public", "--root", ".", "/nonexistent/key"], 3)):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, rc, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(result.stdout, "")
        result = self.run_cli("allowed-line", "alice", "ssh-ed25519 K")
        self.assertEqual(result.stdout, 'alice namespaces="git,tpot-manifest" ssh-ed25519 K\n')
