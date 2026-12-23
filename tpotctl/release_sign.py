"""SSH signatures for release tags and standalone manifests."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import List, Mapping, NamedTuple, Optional

from tpotctl.release_git import BuildError, git

ALLOWED = "release/allowed_signers"
REVOKED = "release/revoked_keys"
NAMESPACE = "tpot-manifest"
NAMESPACES = "git,tpot-manifest"
SETTING = "TPOT_BUILDER_SIGNING_KEY"
KEY_TYPES = ("ssh-", "ecdsa-", "sk-")


def _config(root: str, name: str) -> str:
    # Let Git expand ~ in the checkout owner's HOME, also under sudo.
    options = ["--path"] if name == "user.signingkey" else []
    return git(root, "config", *options, "--get", name, check=False).stdout.strip()


def _key(value: str, environ: Mapping[str, str]) -> Optional[str]:
    value = value.strip()
    if not value:
        return None
    if value.startswith(KEY_TYPES) and len(value.split()) >= 2:
        return "key::" + value
    if value.startswith("~/") and environ.get("HOME"):
        return os.path.join(environ["HOME"], value[2:])
    return os.path.expanduser(value)


def signing_key(root: str, environ: Mapping[str, str]) -> Optional[str]:
    key = _key(environ.get(SETTING, ""), environ)
    if not key and _config(root, "gpg.format") == "ssh":
        key = _key(_config(root, "user.signingkey"), environ)
    return key


def _ssh(*args: str, stdin=subprocess.DEVNULL) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(list(args), stdin=stdin, capture_output=True)
    except OSError as exc:
        raise BuildError(f"{args[0]} failed: {exc}", rc=3) from exc


def public_line(key: str) -> str:
    try:
        if key.startswith("key::"):
            line = key[5:].strip()
        elif key.endswith(".pub"):
            line = Path(key).read_text(encoding="utf-8").strip()
        else:
            result = _ssh("ssh-keygen", "-y", "-f", key)
            if result.returncode:
                raise BuildError(result.stderr.decode(errors="replace").strip(), rc=3)
            line = result.stdout.decode().strip()
    except (OSError, UnicodeError) as exc:
        raise BuildError(f"cannot read the public key: {exc}", rc=3) from exc
    if len(line.splitlines()) != 1 or not line.startswith(KEY_TYPES) or len(line.split()) < 2:
        raise BuildError("expected one SSH public key", rc=3)
    return line


def allowed_line(principal: str, public: str) -> str:
    return f'{principal} namespaces="{NAMESPACES}" {public}'


def allowed(root: str, key: str) -> bool:
    identity = public_line(key).split()[:2]
    try:
        revoked = Path(root, REVOKED).read_text(encoding="utf-8").splitlines()
        if any(line.split()[:2] == identity for line in revoked):
            return False
        for line in Path(root, ALLOWED).read_text(encoding="utf-8").splitlines():
            if line.lstrip().startswith("#"):
                continue
            fields = line.split()[1:]  # principal, optional namespaces, key type and blob
            if fields and fields[0] == f'namespaces="{NAMESPACES}"':
                fields = fields[1:]
            if fields[:2] == identity:
                return True
    except (OSError, UnicodeError) as exc:
        raise BuildError(f"cannot read the signing policy: {exc}", rc=3) from exc
    return False


def _sign(path: Optional[str], key: str, namespace: str, attempts: int) -> bytes:
    try:
        with tempfile.TemporaryDirectory() as directory:
            if key.startswith("key::"):
                public = Path(directory, "signing.pub")
                public.write_text(public_line(key) + "\n", encoding="utf-8")
                key = str(public)
            if path is None:
                path = os.path.join(directory, "probe")
                Path(path).write_bytes(b"T-Pot signing test\n")
            for _ in range(attempts):
                with open(path, "rb") as data:
                    result = _ssh("ssh-keygen", "-Y", "sign", "-n", namespace, "-f", key, stdin=data)
                if not result.returncode:
                    return result.stdout
    except OSError as exc:
        raise BuildError(f"cannot sign the file: {exc}", rc=3) from exc
    raise BuildError(f"the signing key cannot sign: {result.stderr.decode(errors='replace').strip()}", rc=3)


def test_signature(key: str) -> None:
    if key.startswith("key::"):
        _ssh("ssh-add", "-l")  # Wake a vTPM agent; the first signature can still fail.
    _sign(None, key, "tpot-test", attempts=2)


def sign_tag(root: str, name: str, commit: str, message: str, key: str) -> None:
    git(root, "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}",
        "tag", "-s", "-F", "-", "--cleanup=verbatim", "--", name, commit, input=message)


def verify_tag(root: str, name: str) -> bool:
    allowed_path = os.path.abspath(os.path.join(root, ALLOWED))
    revoked_path = os.path.abspath(os.path.join(root, REVOKED))
    if not os.path.isfile(allowed_path) or not os.path.isfile(revoked_path):
        return False
    # Git auto-detects the signature format even with gpg.format=ssh.
    result = git(root, "-c", "gpg.openpgp.program=false", "-c", "gpg.x509.program=false",
                 "-c", f"gpg.ssh.allowedSignersFile={allowed_path}", "-c", f"gpg.ssh.revocationFile={revoked_path}",
                 "verify-tag", "--format=%(tag)", "--", f"refs/tags/{name}", check=False)
    # A ref can point to a valid tag object signed for a different channel.
    return result.returncode == 0 and result.stdout.rstrip("\n") == name


def sign_file(path: str, key: str) -> str:
    signature = _sign(path, key, NAMESPACE, attempts=1)
    sig = path + ".sig"
    try:
        Path(sig).write_bytes(signature)
    except OSError as exc:
        raise BuildError(f"cannot write {sig}: {exc}", rc=3) from exc
    return sig


def verify_file(root: str, path: str, sig: str) -> bool:
    signers = os.path.join(root, ALLOWED)
    revoked = os.path.join(root, REVOKED)
    match = _ssh("ssh-keygen", "-Y", "find-principals", "-f", signers, "-s", sig)
    if match.returncode:
        return False
    try:
        for principal in match.stdout.decode().splitlines():
            with open(path, "rb") as data:
                result = _ssh("ssh-keygen", "-Y", "verify", "-f", signers, "-I", principal,
                              "-n", NAMESPACE, "-s", sig, "-r", revoked, stdin=data)
            if not result.returncode:
                return True
    except (OSError, UnicodeError):
        return False
    return False


class Check(NamedTuple):
    name: str
    ok: Optional[bool]
    detail: str


def checks(root: str, environ: Mapping[str, str]) -> List[Check]:
    fmt = _config(root, "gpg.format")
    configured = _config(root, "user.signingkey")
    key = _key(environ.get(SETTING, ""), environ)
    source = SETTING if key else "git config user.signingkey"
    if not key and fmt == "ssh":
        key = _key(configured, environ)
    report = [Check("key", bool(key), source if key else "no SSH signing key set")]
    try:
        if key:
            test_signature(key)
        report.append(Check("signs", bool(key), "test signature succeeded" if key else "no key"))
    except BuildError as exc:
        report.append(Check("signs", False, exc.message))
    report.append(Check("git config", None,
                        f"gpg.format={fmt or 'unset'}, user.signingkey={configured or 'unset'}"))
    try:
        ok = bool(key and allowed(root, key))
        report.append(Check("allowed", ok, f"in {ALLOWED}, not revoked" if ok else f"not in {ALLOWED} or revoked"))
    except BuildError as exc:
        report.append(Check("allowed", False, exc.message))
    try:
        git(root, "push", "--dry-run", "--porcelain", "origin", "HEAD:refs/tags/build/00.01-b1", timeout=30)
        report.append(Check("push", True, "push access only, not the ruleset"))
    except BuildError as exc:
        report.append(Check("push", False, exc.message))
    return report
