"""Run Git and the release checks as the checkout owner."""

from __future__ import annotations

import os
import pwd
import re
import subprocess
from typing import Dict, NamedTuple, Optional, Sequence, Tuple


class BuildError(Exception):
    def __init__(self, message: str, rc: int = 2, hints: Sequence[str] = ()):
        super().__init__(message)
        self.message = message
        self.rc = rc
        self.hints = list(hints)


class Owner(NamedTuple):
    uid: int
    gid: int
    name: str
    home: str


def owner_of(root: str) -> Owner:
    try:
        user = pwd.getpwuid(os.stat(root).st_uid)
    except (KeyError, OSError) as exc:
        raise BuildError(f"cannot determine the owner of {root}: {exc}", rc=3) from exc
    return Owner(user.pw_uid, user.pw_gid, user.pw_name, user.pw_dir)


def as_owner(euid: int, owner_uid: int) -> bool:
    return euid == 0 and owner_uid != 0


def _run(owner: Owner, argv: Sequence[str], operation: str, timeout: Optional[float],
         env: Optional[Dict[str, str]] = None, **kwargs) -> subprocess.CompletedProcess:
    if as_owner(os.geteuid(), owner.uid):
        env = dict(os.environ if env is None else env, HOME=owner.home)
        kwargs.update(user=owner.uid, group=owner.gid, extra_groups=[])
    try:
        return subprocess.run(argv, env=env, timeout=timeout, **kwargs)
    except subprocess.TimeoutExpired as exc:
        raise BuildError(f"{operation} timed out after {exc.timeout:g} s", rc=3) from exc
    except OSError as exc:
        raise BuildError(f"{operation} failed: {exc}", rc=3) from exc


def git(root: str, *args: str, check: bool = True, timeout: Optional[float] = None,
        input: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> subprocess.CompletedProcess:
    owner = owner_of(root)
    command = args[0]
    if (as_owner(os.geteuid(), owner.uid) and command in ("fetch", "push", "ls-remote")
            and not (os.environ if env is None else env).get("SSH_AUTH_SOCK")):
        options = ["--push"] if command == "push" else []
        url = git(root, "remote", "get-url", *options, "origin", check=False, timeout=timeout, env=env)
        if re.match(r"git@[^/:]+:|ssh://", url.stdout):
            raise BuildError(f"git {command} needs SSH_AUTH_SOCK for origin", rc=3,
                             hints=["sudo --preserve-env=SSH_AUTH_SOCK …"])

    result = _run(owner, ["git", "-C", root, *args], f"git {command}", timeout, env,
                  input=input, text=True, capture_output=True)
    if check and result.returncode:
        lines = [line.strip() for line in result.stderr.splitlines() if line.strip()]
        marked = [line for line in lines if line.startswith(("fatal:", "error:"))]
        reason = (marked or lines or [f"exit {result.returncode}"])[-1]
        raise BuildError(f"git {command} failed: {reason}", rc=3)
    return result


def run_as_owner(root: str, argv: Sequence[str], timeout: Optional[float] = None) -> int:
    owner = owner_of(root)
    if owner.uid == 0:
        raise BuildError(f"release/ci.sh refuses root: {root} owned by root", rc=3)
    return _run(owner, argv, argv[0], timeout, cwd=root).returncode


def head(root: str) -> Tuple[Optional[str], str]:
    branch = git(root, "branch", "--show-current").stdout.strip()
    return branch or None, git(root, "rev-parse", "--verify", "HEAD").stdout.strip()


def dirty(root: str) -> bool:
    return bool(git(root, "status", "--porcelain", "--untracked-files=normal").stdout)


def upstream_commit(root: str, branch: str) -> Optional[str]:
    ref = f"refs/remotes/origin/{branch}"
    return git(root, "rev-parse", "--verify", "--quiet", ref, check=False).stdout.strip() or None
