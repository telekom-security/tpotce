"""Assemble and check build manifests and read them from annotated Git tags."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from tpotctl.release_git import BuildError, git
from tpotctl.release_tags import parse, prefix_for, version_key
from tpotctl.schema_check import SchemaError, load_schema, validate

NOTES = "https://github.com/telekom-security/tpotce/blob/main/CHANGELOG.md"
SCHEMA = "release/manifest.schema.json"
BUILD = "release/build.json"


def load_build(root: str) -> dict:
    try:
        build = json.loads(Path(root, BUILD).read_text(encoding="utf-8"))
        errors = validate(build, load_schema(os.path.join(root, "release/build.schema.json")))
    except (OSError, ValueError, SchemaError) as exc:
        raise BuildError(f"{BUILD}: {exc}", rc=2) from exc
    if errors:
        raise BuildError(f"{BUILD}: " + "; ".join(errors), rc=2)
    return build


def templates(root: str) -> Dict[str, str]:
    return {
        f"compose/{path.name}": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(Path(root, "compose").glob("*.yml")) if path.is_file()
    }


def make(plan: dict, build: dict, templates: Dict[str, str], now: datetime) -> dict:
    """Use the finished image records, including those inherited from earlier builds."""
    fields = ("version", "build", "channel", "branch", "commit", "dirty", "registries", "repos", "images")
    return {
        **build,
        **{key: plan[key] for key in fields},
        "origin": plan["target"],
        "built_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "templates": templates,
        "notes": NOTES,
    }


def problems(manifest: dict, root: str) -> List[str]:
    errors = validate(manifest, load_schema(os.path.join(root, SCHEMA)))
    if errors:
        return errors

    origin, build = manifest["origin"], manifest["build"]
    if (origin == "git") != (build is not None):
        errors.append("$.build: a build number is required exactly when origin is git")
    if manifest["channel"] is not None and (origin != "git" or prefix_for(manifest["branch"]) == "build"):
        errors.append("$.channel: must be null for url, local and build tags")
    if origin != "local":
        if manifest["dirty"]:
            errors.append("$.dirty: only a local build can be dirty")
        for name, repo in manifest["repos"].items():
            if "local" in repo:
                errors.append(f"$.repos.{name}.local: only allowed in a local build")

    version = manifest["version"]
    for name, image in manifest["images"].items():
        if origin != "local" and "local_tag" in image:
            errors.append(f"$.images.{name}.local_tag: only allowed in a local build")
        if build is not None and image["built_in"] is not None:
            source = parse("build/" + image["built_in"])
            if source is None or (version_key(source.version), source.build) > (version_key(version), build):
                errors.append(f"$.images.{name}.built_in: must not be newer than {version}-b{build}")
    return errors


def dumps(manifest: dict) -> str:
    return json.dumps(manifest, indent=2, sort_keys=True) + "\n"


def from_tag_text(text: str) -> dict:
    """Read the tag message; signature verification is separate."""
    message = text.partition("\n\n")[2]
    return json.loads(message.partition("\n-----BEGIN SSH SIGNATURE-----")[0])


def from_tag(root: str, name: str) -> dict:
    return from_tag_text(git(root, "cat-file", "tag", f"refs/tags/{name}").stdout)
