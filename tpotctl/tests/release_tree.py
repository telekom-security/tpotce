"""Disposable release checkouts, local SSH signatures and Docker responses."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, NamedTuple, Optional, Sequence, Tuple
from uuid import uuid4

import yaml

ROOT = Path(__file__).resolve().parents[2]


def git_env(home: str) -> Dict[str, str]:
    directory = Path(home).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    config = directory / "gitconfig"
    config.write_text("[user]\n\tname = Release Test\n\temail = release@example.org\n"
                      "[init]\n\tdefaultBranch = main\n", encoding="utf-8")
    return {
        "PATH": os.environ["PATH"], "HOME": str(directory), "TMPDIR": str(directory),
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(config),
        "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0",
    }


class Tree(NamedTuple):
    root: str
    origin: str
    home: str
    env: Dict[str, str]


def _git(tree: Tree, *args: str, input: Optional[str] = None) -> str:
    result = subprocess.run(["git", "-C", tree.root, *args], env=tree.env, check=True,
                            input=input, text=True, capture_output=True)
    return result.stdout.strip()


def commit(tree: Tree, message: str = "change", files: Optional[Dict[str, str]] = None) -> str:
    for name, text in (files or {}).items():
        path = Path(tree.root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(tree, "add", "-A")
    _git(tree, "commit", "--allow-empty", "-m", message)
    return _git(tree, "rev-parse", "HEAD")


def push(tree: Tree) -> None:
    _git(tree, "push", "-u", "origin", "HEAD")


def _builder(root: Path, services: Sequence[str], version: str, full: bool) -> None:
    builder = root / "docker/_builder/docker-compose.yml"
    builder.parent.mkdir(parents=True)
    if full:
        shutil.copyfile(ROOT / "docker/_builder/docker-compose.yml", builder)
    else:
        common = {"dockerfile": "./Dockerfile", "platforms": ["${TPOT_AMD64:-linux/amd64}",
                                                             "${TPOT_ARM64:-linux/arm64}"]}
        builds = {
            name: {
                "image": f"${{TPOT_DOCKER_REPO}}/{name}:${{TPOT_VERSION}}",
                "build": {**common, "context": f"../{name}/", "tags": [f"${{TPOT_GHCR_REPO}}/{name}:${{TPOT_VERSION}}"]},
            } for name in services
        }
        builder.write_text(yaml.safe_dump({"x-common-build": common, "services": builds}), encoding="utf-8")

    text = builder.read_text(encoding="utf-8")
    for key, value in (("TPOT_DOCKER_REPO", "dtagdevsec"), ("TPOT_GHCR_REPO", "ghcr.io/telekom-security"),
                       ("TPOT_VERSION", version), ("TPOT_AMD64:-linux/amd64", "linux/amd64"),
                       ("TPOT_ARM64:-linux/arm64", "linux/arm64")):
        text = text.replace("${" + key + "}", value)
    configured = yaml.safe_load(text)["services"]
    for service in configured.values():
        build = service["build"]
        context = (builder.parent / build["context"]).resolve()
        relative = context.relative_to(root)
        build["context"] = str(context)
        (context / "dist").mkdir(parents=True)
        if full:
            shutil.copyfile(ROOT / relative / "Dockerfile", context / "Dockerfile")
        else:
            (context / "Dockerfile").write_text("FROM alpine:3.20\n", encoding="utf-8")
        (context / "dist/run.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (root.parent / "compose.json").write_text(json.dumps({"services": configured}), encoding="utf-8")
    images = {name: {"image": service["image"]} for name, service in configured.items()}
    (root / "compose").mkdir()
    (root / "compose/standard.yml").write_text(yaml.safe_dump({"services": images}), encoding="utf-8")


def make_tree(tmp: str, services: Sequence[str] = ("adbhoney", "cowrie"), version: str = "26.12",
              branch: str = "dev-26.12", full: bool = False) -> Tree:
    base = Path(tmp).resolve()
    root = base / "checkout"
    home = str(base / "home")
    tree = Tree(str(root), str(base / "origin.git"), home, git_env(home))
    root.mkdir()
    _git(tree, "init", "--bare", "-b", branch, tree.origin)
    _git(tree, "init", "-b", branch)
    _git(tree, "remote", "add", "origin", tree.origin)
    (root / "version").write_text(version + "\n", encoding="utf-8")
    _builder(root, services, version, full)
    release = root / "release"
    release.mkdir()
    for name in ("build.json", "build.schema.json", "manifest.schema.json", "repos.schema.json"):
        shutil.copyfile(ROOT / "release" / name, release / name)
    for name in ("allowed_signers", "revoked_keys"):
        (release / name).write_text("# serial: 1\n", encoding="utf-8")
    (release / "retired.json").write_text('{"except": [], "entries": []}\n', encoding="utf-8")
    ci = release / "ci.sh"
    ci.write_text('#!/bin/sh\necho "$*" >> "$HOME/ci-calls"\nexit "${STUB_CI_RC:-0}"\n', encoding="utf-8")
    ci.chmod(0o755)
    commit(tree, "initial release checkout")
    push(tree)
    return tree


def make_key(tmp: str) -> Tuple[str, str]:
    base = Path(tmp).resolve()
    key = str(base / f"key-{uuid4().hex}")
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "release-test", "-f", key],
                   env={"PATH": os.environ["PATH"], "HOME": str(base), "TMPDIR": str(base)}, check=True)
    return key, Path(key + ".pub").read_text(encoding="utf-8").strip()


def allow(tree: Tree, public: str) -> None:
    with Path(tree.root, "release/allowed_signers").open("a", encoding="utf-8") as signers:
        signers.write(f'release-test namespaces="git,tpot-manifest" {public}\n')
    commit(tree, "allow the test key")
    push(tree)


def tag(tree: Tree, name: str, manifest: dict, key: str) -> None:
    _git(tree, "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "tag", "-s", "-F", "-",
         "--cleanup=verbatim", name, input=json.dumps(manifest) + "\n")
    _git(tree, "push", "origin", f"refs/tags/{name}")


def manifest_for(tree: Tree, version: str, build: int, prefix: str, images: Dict[str, dict]) -> dict:
    manifest = json.loads(Path(tree.root, "release/build.json").read_text(encoding="utf-8"))
    template = "compose/standard.yml"
    digest = hashlib.sha256(Path(tree.root, template).read_bytes()).hexdigest()
    manifest.update(
        version=version, build=build, channel=None if prefix == "build" else prefix,
        branch=_git(tree, "branch", "--show-current") or None, commit=_git(tree, "rev-parse", "HEAD"),
        origin="git", dirty=False, built_at="2026-12-21T10:00:00Z",
        templates={template: "sha256:" + digest}, notes="https://example.org/notes",
        registries=["docker.io/dtagdevsec", "ghcr.io/telekom-security"], repos={}, images=images,
    )
    return manifest


# Insert before the builder harness's generic image inspect case.
DOCKER_SNIPPET = r"""
  'compose '*config' --format json')
    echo "docker $*" >> "$HOME/calls"
    cat "$STUB_COMPOSE_JSON"
    exit $? ;;
  'buildx imagetools inspect '*|'buildx imagetools create -t '*|'image inspect '*" --format {{.Id}}")
    echo "docker $*" >> "$HOME/calls"
    digest() {
      python3 -c 'import hashlib, sys; print("sha256:" + hashlib.sha256(sys.argv[1].encode()).hexdigest())' "$1"
    }
    resolve() {
      case "$1" in
        *@sha256:*) echo "${1##*@}" ;;
        *) if [ -f "$HOME/registry/$1" ]; then cat "$HOME/registry/$1"; else digest "$1"; fi ;;
      esac
    }
    if [ "$1" = image ]; then digest "$3"; exit $?; fi
    if [ "$3" = create ]; then
      dst="$HOME/registry/$5"
      mkdir -p "${dst%/*}" || exit 1
      value=$(resolve "$6") || exit 1
      if [ "${STUB_CREATE_DRIFT:-}" = "$5" ]; then value=$(digest "$value"); fi
      echo "$value" > "$dst"
      exit $?
    fi
    [ "${STUB_BASE_FAIL:-}" != "$4" ] || exit 1
    case "$6" in
      '{{json .Manifest}}') printf '{"digest":"%s"}\n' "$(resolve "$4")" ;;
      '{{json .Image}}') printf '{"created":"%s"}\n' "${STUB_CREATED:-2026-10-01T00:00:00Z}" ;;
      *) exit 2 ;;
    esac
    exit $? ;;
"""
