"""Fingerprint the inputs of an image and find a signed build to reuse.

Limits of base_images: it reads only the first ``ARG NAME=value`` of a line before the first
FROM and expands ``${NAME}`` / ``$NAME`` in FROM and COPY --from. ``${NAME:-default}`` and other
shell forms stop with rc 2; ``RUN --mount=from=<image>`` is not seen and so not in the hash.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from concurrent.futures import ThreadPoolExecutor
from string import Template
from typing import Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from tpotctl.release_git import BuildError, git
from tpotctl.release_manifest import from_tag, problems
from tpotctl.release_sign import verify_tag
from tpotctl.release_tags import Tag, channel_for, parse, version_key


def base_images(dockerfile: str, args: Mapping[str, str], contexts: Iterable[str] = ()) -> List[str]:
    """Collect external references in FROM and COPY, in first-use order."""
    values = dict(args)
    internal = {"scratch", *(name.lower() for name in contexts)}
    images: List[str] = []
    global_args = True

    def expand(text: str) -> str:
        try:
            return Template(text).substitute(values)
        except KeyError as exc:
            raise BuildError(f"<dockerfile>: FROM {text} names an unset variable {exc.args[0]}") from exc
        except ValueError as exc:
            raise BuildError(f"<dockerfile>: cannot expand {text}: {exc}") from exc

    for line in re.sub(r"\\[ \t]*\r?\n", "", dockerfile).splitlines():
        words = line.split()
        if len(words) < 2:
            continue
        instruction = words[0].upper()
        if instruction == "ARG" and global_args:
            name, sep, default = words[1].partition("=")
            if sep and name not in args:
                values[name] = expand(default.strip("'\""))
        elif instruction == "FROM":
            global_args = False
            pos = 2 if words[1].startswith("--platform=") else 1
            if len(words) <= pos:
                raise BuildError(f"<dockerfile>: missing image in {line}")
            ref = expand(words[pos])
            if ref.lower() not in internal and ref not in images:
                images.append(ref)
            if len(words) > pos + 2 and words[pos + 1].upper() == "AS":
                internal.add(words[pos + 2].lower())
        elif instruction == "COPY":
            for option in words[1:]:
                if not option.startswith("--"):
                    break
                if option.startswith("--from="):
                    ref = expand(option.partition("=")[2])
                    if not ref.isdigit() and ref.lower() not in internal and ref not in images:
                        images.append(ref)
                    break
    return images


def _inspect(ref: str, field: str, timeout: float) -> dict:
    command = ["docker", "buildx", "imagetools", "inspect", ref, "--format", "{{json ." + field + "}}"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        if result.returncode:
            raise BuildError(f"cannot resolve {ref}: " + (result.stderr.strip() or f"exit {result.returncode}"), rc=3)
        data = json.loads(result.stdout)
        if not isinstance(data, dict):
            raise ValueError(f"expected a {field} object")
        return data
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise BuildError(f"cannot resolve {ref}: {exc}", rc=3) from exc


def resolve_digest(ref: str, timeout: float = 60) -> str:
    digest = _inspect(ref, "Manifest", timeout).get("digest")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise BuildError(f"cannot resolve {ref}: missing or invalid digest", rc=3)
    return digest


def image_created(ref: str, timeout: float = 60) -> Optional[str]:
    try:
        data = _inspect(ref, "Image", timeout)
    except BuildError:
        return None
    image = data.get("linux/amd64", data)
    created = image.get("created") if isinstance(image, dict) else None
    return created if isinstance(created, str) and created else None


def resolve_all(refs: Iterable[str], jobs: int = 8) -> Dict[str, str]:
    unique = dict.fromkeys(refs)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return dict(zip(unique, pool.map(resolve_digest, unique)))


def tree_entries(root: str, dirty: bool) -> Dict[str, Tuple[str, str]]:
    """Overlay working-tree changes on the index, including files Docker ignores."""
    entries = {}
    index = git(root, "ls-files", "-s", "-z").stdout
    for record in index.split("\0"):
        if record:
            info, path = record.split("\t", 1)
            mode, sha, _ = info.split()
            entries[path] = (mode, sha)
    if not dirty:
        return entries

    status = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
    records = iter(status.split("\0"))
    for record in records:
        if not record:
            continue
        flags, path = record[:2], record[3:]
        if "R" in flags or "C" in flags:
            # With -z the source follows the destination as a separate record.
            old = next(records)
            if "R" in flags:
                entries.pop(old, None)
        if "D" in flags:
            entries.pop(path, None)
            continue
        full = os.path.join(root, path)
        bits = os.lstat(full).st_mode
        if stat.S_ISLNK(bits):
            mode = "120000"
            sha = git(root, "hash-object", "--stdin", input=os.readlink(full)).stdout.strip()
        elif stat.S_ISREG(bits):
            mode = "100755" if bits & stat.S_IXUSR else "100644"
            sha = git(root, "hash-object", "--", path).stdout.strip()
        else:
            raise BuildError(f"cannot hash {path}: expected a file or symbolic link")
        entries[path] = (mode, sha)
    return entries


def source_hash(entries: Mapping[str, Tuple[str, str]], context: str, dockerfile: str,
                bases: Mapping[str, str], repos: Mapping[str, str], args: Mapping[str, str]) -> str:
    prefix = context + "/"
    lines = ["dockerfile " + dockerfile]
    lines.extend(f"tree {mode} {sha} {path[len(prefix):]}" for path, (mode, sha) in entries.items()
                 if path.startswith(prefix))
    lines.extend(f"base {ref} {digest}" for ref, digest in bases.items())
    lines.extend(f"repo {name} {commit}" for name, commit in repos.items())
    lines.extend(f"arg {name}={value}" for name, value in args.items())
    text = "tpot-source 1\n" + "".join(line + "\n" for line in sorted(lines))
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


class Source(NamedTuple):
    tag: Tag
    manifest: dict


def _order(source: Source) -> Tuple[Tuple[int, int], int]:
    return version_key(source.tag.version), source.tag.build


def _verified_manifest(root: str, tag: Tag, commit: str) -> Optional[dict]:
    try:
        if not verify_tag(root, tag.name):
            return None
        manifest = from_tag(root, tag.name)
    except (BuildError, ValueError):
        return None
    if problems(manifest, root):
        return None
    if (manifest["commit"] != commit or manifest["version"] != tag.version
            or manifest["build"] != tag.build or manifest["channel"] != channel_for(tag.prefix)):
        return None
    return manifest


def reachable_sources(root: str) -> Tuple[List[Source], List[str]]:
    sources = []
    warnings = []
    # Keep the full tag name and the signed object's target, even for older commits.
    fmt = "%(refname:strip=2)%09%(*objecttype)%09%(*objectname)"
    result = git(root, "tag", "--merged", "HEAD", "--format=" + fmt)
    for line in result.stdout.splitlines():
        name, kind, commit = line.split("\t")
        tag = parse(name)
        if not tag:
            continue
        manifest = _verified_manifest(root, tag, commit) if kind == "commit" else None
        if manifest is None:
            warnings.append(f"{name}: not verified, its images are not adopted")
        else:
            sources.append(Source(tag, manifest))
    sources.sort(key=_order, reverse=True)
    return sources, warnings


def _entries(image: str, sources: Sequence[Source]) -> Iterable[Tuple[Source, dict]]:
    for source in sources:
        entry = source.manifest["images"].get(image)
        if entry and entry.get("digest"):
            yield source, entry


def find_source(image: str, source_hash: str, platforms: Sequence[str], registries: Sequence[str],
                sources: Sequence[Source]) -> Optional[Tuple[Source, dict]]:
    required_platforms, required_registries = set(platforms), set(registries)
    matches = ((source, entry) for source, entry in _entries(image, sources)
               if entry["source_hash"] == source_hash and required_platforms.issubset(entry["platforms"])
               and required_registries.issubset(source.manifest["registries"]))
    return max(matches, key=lambda pair: _order(pair[0]), default=None)


def newest_entry(image: str, sources: Sequence[Source]) -> Optional[Tuple[Source, dict]]:
    return max(_entries(image, sources), key=lambda pair: _order(pair[0]), default=None)
