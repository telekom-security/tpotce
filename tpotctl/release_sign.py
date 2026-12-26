"""SSH signatures for release tags and standalone manifests."""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import List, Mapping, NamedTuple, Optional, Sequence

from tpotctl import say
from tpotctl.release_git import BuildError, as_owner, git, owner_of

ALLOWED = "release/allowed_signers"
REVOKED = "release/revoked_keys"
NAMESPACE = "tpot-manifest"
NAMESPACES = "git,tpot-manifest"
SETTING = "TPOT_BUILDER_SIGNING_KEY"
KEY_TYPES = ("ssh-", "ecdsa-", "sk-")
# a GitHub login, the principal of release/allowed_signers
PRINCIPAL = re.compile(r"[A-Za-z0-9](-?[A-Za-z0-9]){0,38}")
# ssh-tpm-agent for --signing-setup vtpm: pinned by sha256, no GPG check of its own
VTPM_VERSION = "v0.9.0"
VTPM_URL = ("https://github.com/Foxboron/ssh-tpm-agent/releases/download/"
            f"{VTPM_VERSION}/ssh-tpm-agent-{VTPM_VERSION}-linux-{{arch}}.tar.gz")
VTPM_SHA256 = {
    "amd64": "74a36e384b1898693b1434220ffa51adc50846fe94f24668d4b484daa0bebb1a",
    "arm64": "50701ccfd2dfb990374aea8683fa7972742b2ad9a28bf0f6698c63697e351cf8",
}
VTPM_FILES = ("ssh-tpm-agent", "ssh-tpm-keygen", "ssh-tpm-add")
VTPM_MARKER = "ssh-tpm-agent.sha256"


def _config(root: str, name: str) -> str:
    # Let Git expand ~ in the checkout owner's HOME, also under sudo.
    options = ["--path"] if name == "user.signingkey" else []
    return git(root, "config", *options, "--get", name, check=False).stdout.strip()


def _home(root: str, environ: Mapping[str, str]) -> Optional[str]:
    # ~/ is the checkout owner's HOME under sudo, as Git's ~ in _config
    owner = owner_of(root)
    return owner.home if as_owner(os.geteuid(), owner.uid) else environ.get("HOME")


def _key(value: str, root: str, environ: Mapping[str, str]) -> Optional[str]:
    value = value.strip()
    if not value:
        return None
    if value.startswith(KEY_TYPES) and len(value.split()) >= 2:
        return "key::" + value
    if value.startswith("~/"):
        home = _home(root, environ)
        if home:
            return os.path.join(home, value[2:])
    return os.path.expanduser(value)


def signing_key(root: str, environ: Mapping[str, str]) -> Optional[str]:
    key = _key(environ.get(SETTING, ""), root, environ)
    if not key and _config(root, "gpg.format") == "ssh":
        key = _key(_config(root, "user.signingkey"), root, environ)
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
    key = _key(environ.get(SETTING, ""), root, environ)
    source = SETTING if key else "git config user.signingkey"
    if not key and fmt == "ssh":
        key = _key(configured, root, environ)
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


def principal(name: str) -> str:
    if not PRINCIPAL.fullmatch(name):
        raise BuildError(f"Not a GitHub name: {name!r}", rc=2)
    return name


def _vtpm_arch(arch: Optional[str]) -> str:
    machine = arch or platform.machine()
    found = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine)
    if not found:
        raise BuildError(f"ssh-tpm-agent has no build for this machine ({machine}): only amd64 and arm64.", rc=3)
    return found


def _vtpm_members(archive: str, directory: str) -> List[str]:
    """Only the binaries of upstream's folder, regular files: no other path, no link, no device."""
    taken = []
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            name = member.name[2:] if member.name.startswith("./") else member.name
            folder, _, base = name.partition("/")
            if folder != "ssh-tpm-agent" or base not in VTPM_FILES or not member.isreg():
                continue
            if base in taken:
                raise BuildError(f"the ssh-tpm-agent archive has {base} twice", rc=3)
            source = tar.extractfile(member)
            target = os.path.join(directory, base)
            with source, open(target, "xb") as out:
                shutil.copyfileobj(source, out)
            os.chmod(target, 0o755)
            taken.append(base)
    return taken


def vtpm_download(directory: str, arch: Optional[str] = None) -> bool:
    """ssh-tpm-agent into directory, checked against its pinned sha256 before anything is unpacked.
    False when the marker already names that hash and the binaries are there (no download)."""
    arch = _vtpm_arch(arch)
    pinned = VTPM_SHA256[arch]
    marker = os.path.join(directory, VTPM_MARKER)
    try:
        with open(marker, encoding="utf-8") as text:
            known = text.read().split()[:1]
    except (OSError, UnicodeError):
        known = []
    if known == [pinned] and all(os.path.isfile(os.path.join(directory, name)) for name in VTPM_FILES[:2]):
        return False
    url = VTPM_URL.format(arch=arch)
    asset = url.rsplit("/", 1)[1]
    parent = os.path.dirname(os.path.abspath(directory))
    try:
        os.makedirs(parent, exist_ok=True)
        work = tempfile.mkdtemp(prefix=".ssh-tpm-agent-", dir=parent)
    except OSError as exc:
        raise BuildError(f"cannot prepare {parent}: {exc}", rc=3) from exc
    try:
        archive = os.path.join(work, asset)
        try:
            fetched = subprocess.run(["curl", "-fsSL", "--proto", "=https", "--retry", "3",
                                      "--connect-timeout", "30", "-o", archive, url],
                                     stdin=subprocess.DEVNULL, capture_output=True)
        except OSError as exc:
            raise BuildError(f"curl failed: {exc}", rc=3) from exc
        if fetched.returncode:
            detail = fetched.stderr.decode(errors="replace").strip()
            raise BuildError(f"cannot download {url}: {detail or f'curl rc {fetched.returncode}'}", rc=3)
        digest = hashlib.sha256()
        with open(archive, "rb") as data:
            for chunk in iter(lambda: data.read(1 << 20), b""):
                digest.update(chunk)
        if digest.hexdigest() != pinned:
            raise BuildError(f"{asset} has the sha256 {digest.hexdigest()}, expected {pinned}; nothing installed.",
                             rc=3)
        unpacked = os.path.join(work, "bin")
        os.mkdir(unpacked)
        try:
            taken = _vtpm_members(archive, unpacked)
        except (tarfile.TarError, EOFError) as exc:
            raise BuildError(f"cannot unpack {asset}: {exc}", rc=3) from exc
        missing = [name for name in VTPM_FILES[:2] if name not in taken]
        if missing:
            raise BuildError(f"{asset} has no {', '.join(missing)}", rc=3)
        os.makedirs(directory, exist_ok=True)
        for name in taken:
            os.replace(os.path.join(unpacked, name), os.path.join(directory, name))
        with open(os.path.join(work, VTPM_MARKER), "w", encoding="utf-8") as text:
            text.write(f"{pinned}  {asset}\n")
        os.replace(os.path.join(work, VTPM_MARKER), marker)
        return True
    except OSError as exc:
        raise BuildError(f"cannot install ssh-tpm-agent into {directory}: {exc}", rc=3) from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)


def agent_keys(environ: Mapping[str, str]) -> List[str]:
    hints = ("Over SSH: connect with ssh -A to bring your agent along.",
             "Under sudo: sudo --preserve-env=SSH_AUTH_SOCK ...")
    if not environ.get("SSH_AUTH_SOCK"):
        raise BuildError("No SSH agent here (SSH_AUTH_SOCK is not set).", rc=3, hints=hints)
    result = _ssh("ssh-add", "-L")
    if result.returncode == 1:
        raise BuildError("The SSH agent holds no key.", rc=3,
                         hints=("Add yours with ssh-add, i.e. ssh-add ~/.ssh/id_ed25519",))
    if result.returncode:
        raise BuildError("Cannot reach the SSH agent.", rc=3, hints=hints)
    keys = [line.strip() for line in result.stdout.decode(errors="replace").splitlines()
            if line.strip().startswith(KEY_TYPES) and len(line.split()) >= 2]
    if not keys:
        raise BuildError("The SSH agent holds no key.", rc=3,
                         hints=("Add yours with ssh-add, i.e. ssh-add ~/.ssh/id_ed25519",))
    return keys


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        say.error(f"{self.prog}: {message}")
        sys.exit(2)


def _cli_key(value: str, root: str) -> str:
    key = _key(value, root, os.environ)
    if not key:
        raise BuildError("No signing key given.", rc=2)
    return key


def _run(args) -> None:
    if args.command == "principal":
        print(principal(args.name))
    elif args.command == "agent-keys":
        print("\n".join(agent_keys(os.environ)))
    elif args.command == "key-path":
        key = _cli_key(args.key, args.root)
        if key.startswith("key::"):
            raise BuildError("Not the path of a key file.", rc=2)
        print(key)
    elif args.command == "public":
        print(public_line(_cli_key(args.key, args.root)))
    elif args.command == "allowed-line":
        public = args.public.strip()
        if len(public.splitlines()) != 1 or not public.startswith(KEY_TYPES) or len(public.split()) < 2:
            raise BuildError("expected one SSH public key", rc=2)
        print(allowed_line(principal(args.principal), public))
    elif args.command == "test":
        test_signature(_cli_key(args.key, args.root))
    elif args.command == "checks":
        for check in checks(args.root, os.environ):
            state = "info" if check.ok is None else "ok" if check.ok else "fail"
            print(f"{state}:{check.name}: {check.detail}")
    elif args.command == "vtpm-download":
        if vtpm_download(args.directory, args.arch):
            say.ok(f"ssh-tpm-agent {VTPM_VERSION} in {args.directory} (sha256 checked)")
        else:
            say.info(f"ssh-tpm-agent {VTPM_VERSION} is already in {args.directory}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _Parser(prog="python3 -m tpotctl.release_sign")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    commands.add_parser("principal", help="check a GitHub name").add_argument("name")
    commands.add_parser("agent-keys", help="the public keys of the SSH agent (ssh-add -L)")
    path = commands.add_parser("key-path", help="the file of a signing key path (~/ expanded)")
    public = commands.add_parser("public", help="the public line of a signing key")
    line = commands.add_parser("allowed-line", help="the line of release/allowed_signers")
    line.add_argument("principal")
    line.add_argument("public")
    test = commands.add_parser("test", help="a test signature with a signing key")
    for command in (path, public, test):
        command.add_argument("--root", required=True, help="the checkout: ~/ is its owner's HOME under sudo")
        command.add_argument("key")
    commands.add_parser("checks", help="the signing checks of --check").add_argument("--root", required=True)
    download = commands.add_parser("vtpm-download", help="ssh-tpm-agent, checked by its pinned sha256")
    download.add_argument("directory")
    download.add_argument("--arch", choices=sorted(VTPM_SHA256))
    try:
        _run(parser.parse_args(argv))
        return 0
    except BuildError as error:
        say.error(error.message)
        say.hint(*error.hints, stream=sys.stderr)
        return error.rc
    except OSError as error:
        say.error(str(error))
        return 3
    except KeyboardInterrupt:
        say.warn("Cancelled.", stream=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
