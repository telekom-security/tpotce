"""Resolve upstream build inputs and keep named Compose contexts in step with their pins."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Dict, Generator, List, Mapping, NamedTuple, Optional, Tuple

from tpotctl import release
from tpotctl.release_git import BuildError, git
from tpotctl.release_tags import version_key
from tpotctl.schema_check import SchemaError, load_schema, validate

OFFICIAL = re.compile(r"^https://github\.com/telekom-security/[A-Za-z0-9._-]+$")
RELEASE_TAG = re.compile(r"^v?[0-9]+(\.[0-9]+)*$")
PRE_TAG = re.compile(r"^v?[0-9]+(\.[0-9]+)*-rc\.[1-9][0-9]*$")
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
SHORT_SHA = re.compile(r"^[0-9a-f]{4,39}$")
REPOS = "release/repos.json"
RELEASE_TAGS_SINCE = "27.03"


class Repo(NamedTuple):
    name: str
    url: str
    ref: str
    main: str
    services: Tuple[str, ...]
    files: Tuple[str, ...]


class Resolved(NamedTuple):
    repo: Repo
    kind: str
    commit: str
    local: Optional[str]
    dirty: bool


def _read_source(root: str, rel: str) -> release._Read:
    base = Path(root).resolve()
    path = base / rel
    if Path(rel).is_absolute() or path.resolve() != path or not path.is_file():
        raise OSError(f"{rel}: expected a regular file in the checkout")
    return release._read(root, rel)


def _read_repos(root: str) -> Tuple[release._Read, Dict[str, Repo]]:
    try:
        source = _read_source(root, REPOS)
        data = json.loads(source.data)
        errors = validate(data, load_schema(os.path.join(root, "release/repos.schema.json")))
    except (OSError, ValueError, SchemaError) as exc:
        raise BuildError(f"{REPOS}: {exc}") from exc
    repos = data.get("repos") if isinstance(data, dict) else None
    if isinstance(repos, dict):
        for name, entry in repos.items():
            url = entry.get("url") if isinstance(entry, dict) else None
            if isinstance(url, str) and not OFFICIAL.fullmatch(url):
                raise BuildError(f"{name}: {url} is no repository of telekom-security")
    if errors:
        raise BuildError(f"{REPOS}: " + "; ".join(errors))
    return source, {
        name: Repo(name, entry["url"], entry["ref"], entry["main"],
                   tuple(entry["services"]), tuple(entry["files"]))
        for name, entry in data["repos"].items()
    }


def load(root: str) -> Dict[str, Repo]:
    return _read_repos(root)[1]


def resolve(repo: Repo, root: str, timeout: float = 30) -> Resolved:
    ref = repo.ref
    if FULL_SHA.fullmatch(ref):
        return Resolved(repo, "commit", ref, None, False)
    lines = git(root, "ls-remote", repo.url, timeout=timeout).stdout.splitlines()
    refs = {name: sha for sha, _, name in (line.partition("\t") for line in lines) if FULL_SHA.fullmatch(sha)}
    head, tag = f"refs/heads/{ref}", f"refs/tags/{ref}"
    if head in refs:
        return Resolved(repo, "branch", refs[head], None, False)
    if tag in refs and not ref.endswith("^{}"):
        return Resolved(repo, "tag", refs.get(tag + "^{}", refs[tag]), None, False)
    if SHORT_SHA.fullmatch(ref):
        raise BuildError(f"{repo.name}: short commit ids are refused, use all 40 hex digits")
    raise BuildError(f"{repo.name}: {ref} is no branch or tag of {repo.url}")


def local_repo(repo: Repo, path: str) -> Resolved:
    """A local override belongs to the caller, not necessarily to the checkout owner."""
    def run(*args: str) -> str:
        return subprocess.run(["git", "-C", path, *args], check=True, text=True, capture_output=True).stdout

    try:
        if (Path(path) / ".git").exists():
            commit = run("rev-parse", "--verify", "HEAD").strip()
            dirty = bool(run("status", "--porcelain", "--untracked-files=normal"))
            return Resolved(repo, "local", commit, path, dirty)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise BuildError(f"{repo.name}: {path} is no Git checkout") from exc
    raise BuildError(f"{repo.name}: {path} is no Git checkout")


def ref_problem(prefix: str, version: str, resolved: Resolved,
                on_main: Callable[[Resolved], bool]) -> Optional[str]:
    repo = resolved.repo
    if resolved.kind == "local":
        return f"{repo.name}: a local checkout is for --target local only"
    release_tag = resolved.kind == "tag" and RELEASE_TAG.fullmatch(repo.ref)
    if resolved.kind == "tag" and not release_tag and not PRE_TAG.fullmatch(repo.ref):
        return f"{repo.name}: tag {repo.ref} is no release tag"
    if prefix == "testing":
        if version_key(version) >= version_key(RELEASE_TAGS_SINCE):
            if not release_tag or not on_main(resolved):
                return f"{repo.name}: testing from 27.03 on needs a release tag reachable from {repo.main}"
        elif resolved.kind == "branch":
            return f"{repo.name}: testing needs a tag or a full commit, not branch {repo.ref}"
        elif resolved.kind == "commit" and not on_main(resolved):
            return f"{repo.name}: testing needs a commit reachable from {repo.main}"
    return None


@contextmanager
def _bare(repo: Repo, timeout: float) -> Generator[str, None, None]:
    with tempfile.TemporaryDirectory() as directory:
        git(directory, "clone", "--bare", "--filter=tree:0", "--", repo.url, ".", timeout=timeout)
        yield directory


def _in_bare(directory: str, *args: str, **kwargs) -> subprocess.CompletedProcess:
    # An explicit GIT_DIR also works under safe.bareRepository=explicit.
    return git(directory, *args, env=dict(os.environ, GIT_DIR=directory), **kwargs)


def reachable_from_main(repo: Repo, commit: str, timeout: float = 120) -> bool:
    with _bare(repo, timeout) as directory:
        result = _in_bare(directory, "merge-base", "--is-ancestor", commit, f"refs/heads/{repo.main}",
                     check=False, timeout=timeout)
        if result.returncode not in (0, 1):
            raise BuildError(f"{repo.name}: git merge-base failed: {result.stderr.strip()}", rc=3)
        return result.returncode == 0


def _latest(repo: Repo, timeout: float) -> str:
    with _bare(repo, timeout) as directory:
        tags = _in_bare(directory, "tag", "--merged", f"refs/heads/{repo.main}", timeout=timeout).stdout.splitlines()
    candidates = [tag for tag in tags if RELEASE_TAG.fullmatch(tag)]
    if not candidates:
        raise BuildError(f"{repo.name}: no release tag on {repo.main}", rc=1)
    return max(candidates, key=lambda tag: tuple(map(int, tag.removeprefix("v").split("."))))


def context_url(repo: Repo, ref: str) -> str:
    return f"{repo.url}.git#{ref}"


def _context_lines(repo: Repo, rel: str, lines: Tuple[str, ...]) -> List[int]:
    """Our Compose files use block mappings. Require one matching context per actual build."""
    services = set(repo.services)
    if rel == "docker/elk/map/docker-compose.yml" and "map" in services:
        services.add("map_web")
    parents: List[Tuple[int, str]] = []
    pending = False
    found: List[int] = []
    for index, line in enumerate(lines):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        while parents and parents[-1][0] >= indent:
            parents.pop()
        key, sep, value = re.split(r"\s+#", text, maxsplit=1)[0].partition(":")
        if not sep or (value and not value[0].isspace()):
            continue
        path = [name for _, name in parents]
        if len(path) >= 2 and path[0] == "services":
            if len(path) == 2 and path[1] in services and key == "build":
                if pending:
                    return []
                pending = True
            elif path[2:] == ["build", "additional_contexts"] and key == repo.name:
                if not pending or path[1] not in services or value.strip() != context_url(repo, repo.ref):
                    return []
                found.append(index)
                pending = False
        # A scalar (including a multiline one) cannot contain a mapping.
        parents.append((indent, key if not value.strip() else ""))
    return [] if pending else found


class _Compose(NamedTuple):
    source: release._Read
    contexts: Dict[int, Repo]


def _contexts(root: str, repos: Dict[str, Repo]) -> Tuple[Dict[str, _Compose], List[str]]:
    files: Dict[str, _Compose] = {}
    problems = []
    for repo in repos.values():
        for rel in repo.files:
            try:
                if rel not in files:
                    files[rel] = _Compose(_read_source(root, rel), {})
                indices = _context_lines(repo, rel, files[rel].source.lines)
            except (OSError, ValueError):
                indices = []
            if not indices:
                problems.append(f"{rel}: {repo.name} context is not {repo.ref}")
            else:
                files[rel].contexts.update(dict.fromkeys(indices, repo))
    return files, problems


def file_problems(root: str, repos: Dict[str, Repo]) -> List[str]:
    return _contexts(root, repos)[1]


def pin_repos(root: str, pins: Mapping[str, str], timeout: float = 120) -> List[str]:
    source, repos = _read_repos(root)
    for name, ref in pins.items():
        if name not in repos:
            raise BuildError(f"{name}: unknown repository")
        if not ref:
            raise BuildError(f"{name}: missing ref")
    selected = {name: repos[name] for name in pins} if pins else repos
    files, problems = _contexts(root, selected)
    if problems:
        raise BuildError("\n".join(problems), rc=1)

    refs = {}
    for name, repo in selected.items():
        if pins:
            resolve(repo._replace(ref=pins[name]), root, timeout=timeout)
            refs[name] = pins[name]
        else:
            refs[name] = _latest(repo, timeout)

    # Like set-version, open all targets before writing, and restore them on failure.
    writes = {}
    for rel, (old, contexts) in files.items():
        lines = list(old.lines)
        for index, repo in contexts.items():
            lines[index] = lines[index].replace(context_url(repo, repo.ref), context_url(repo, refs[repo.name]), 1)
        content = "\n".join(lines).encode("utf-8")
        if content != old.data:
            writes[rel] = (old, content)
    data = json.loads(source.data)
    for name, ref in refs.items():
        data["repos"][name]["ref"] = ref
    content = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    if content != source.data:
        writes[REPOS] = (source, content)
    try:
        release._write_all(root, writes)
    except release.ReleaseError as exc:
        raise BuildError(str(exc), rc=130 if exc.interrupted else 1) from exc
    return sorted(writes)
