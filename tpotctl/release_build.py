"""Prepare a release build and expose its plan to the image builder."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

from tpotctl import release, release_repos, release_sign, release_source, release_tags, say
from tpotctl.release_git import BuildError, dirty, git, head, upstream_commit

PLATFORMS = ("linux/amd64", "linux/arm64")
OFFICIAL = ["docker.io/dtagdevsec", "ghcr.io/telekom-security"]


class Options(NamedTuple):
    target: str
    compose: str
    images: Sequence[str]
    platforms: Sequence[str]
    hub: Optional[str] = None
    ghcr: Optional[str] = None
    rebuild: bool = False
    local_repo: Sequence[str] = ()
    smoke: bool = False
    manifest_out: Optional[str] = None
    compose_local: bool = False


class _Image(NamedTuple):
    image: str
    context: str
    dockerfile: str
    args: Dict[str, str]
    bases: List[str]


def _registries(options: Options, prefix: str) -> List[str]:
    if options.target == "local":
        return []
    registries = []
    if options.hub:
        if not re.fullmatch(r"[a-z0-9_-]+", options.hub):
            raise BuildError("TPOT_DOCKER_REPO must be a Docker Hub namespace")
        registries.append("docker.io/" + options.hub)
    if options.ghcr:
        if not re.fullmatch(r"ghcr\.io/[a-z0-9._-]+", options.ghcr):
            raise BuildError("TPOT_GHCR_REPO must be ghcr.io/OWNER")
        registries.append(options.ghcr)
    if prefix == "testing" and registries != OFFICIAL:
        raise BuildError("testing builds go to docker.io/dtagdevsec and ghcr.io/telekom-security")
    if not registries:
        raise BuildError(f"--target {options.target} needs --hub or --ghcr")
    return registries


def _check_signing(root: str, commit: str, tag: Optional[str]) -> None:
    key = release_sign.signing_key(root, os.environ)
    if not key:
        raise BuildError("no SSH signing key set", hints=["builder.sh --signing-setup"])
    if not release_sign.allowed(root, key):
        raise BuildError("the signing key is not in release/allowed_signers")
    release_sign.test_signature(key)
    if tag:
        git(root, "push", "--dry-run", "--porcelain", "origin", f"{commit}:refs/tags/{tag}", timeout=30)


def _repositories(root: str, options: Options, prefix: str, version: str,
                  warnings: List[str]) -> Tuple[dict, Dict[str, Dict[str, str]]]:
    configured = release_repos.load(root)
    overrides = {}
    if options.local_repo and options.target != "local":
        raise BuildError("--local-repo is for --target local only")
    for pair in options.local_repo:
        name, _, path = pair.partition("=")
        if not name or not path or any(c in path for c in "\t\r\n"):
            raise BuildError(f"{pair!r}: expected NAME=PATH")
        if name not in configured:
            raise BuildError(f"{name}: unknown repository")
        if name in overrides:
            raise BuildError(f"{name}: repository named twice")
        overrides[name] = os.path.abspath(path)

    def on_main(resolved: release_repos.Resolved) -> bool:
        return release_repos.reachable_from_main(resolved.repo, resolved.commit)

    repos = {}
    contexts: Dict[str, Dict[str, str]] = {}
    for name, repo in configured.items():
        resolved = (release_repos.local_repo(repo, overrides[name]) if name in overrides
                    else release_repos.resolve(repo))
        problem = release_repos.ref_problem(prefix, version, resolved, on_main)
        if problem:
            if options.target != "local":
                raise BuildError(problem)
            warnings.append(problem)
        repos[name] = {"repo": repo.url, "ref": repo.ref, "commit": resolved.commit}
        if resolved.local:
            repos[name].update(local=True, dirty=resolved.dirty)
        for service in repo.services:
            contexts.setdefault(service, {})[name] = resolved.local or release_repos.context_url(repo, resolved.commit)
    return repos, contexts


def _read_json(path: str) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise BuildError(f"cannot read {path}: {exc}", rc=3) from exc
    except ValueError as exc:
        raise BuildError(f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise BuildError(f"{path}: expected a JSON object")
    return data


def _inputs(root: str, compose: str, contexts: Dict[str, Dict[str, str]]) -> Dict[str, _Image]:
    services = _read_json(compose).get("services")
    if not isinstance(services, dict) or not services:
        raise BuildError(f"{compose}: expected build services")
    checkout = Path(root).resolve()
    inputs = {}
    for name, service in services.items():
        try:
            image = service["image"].rsplit("/", 1)[-1].split("@")[0].split(":")[0]
            if not re.fullmatch(r"[a-z0-9._-]+", image):
                raise ValueError("invalid image name")
            build = service["build"]
            context = (checkout / "docker/_builder" / build["context"]).resolve()
            relative = context.relative_to(checkout)
            dockerfile = (context / build.get("dockerfile", "Dockerfile")).resolve()
            filename = dockerfile.relative_to(context)
            args = build.get("args", {})
            if not isinstance(args, dict) or not all(isinstance(v, str) for v in args.values()):
                raise ValueError("expected build arguments with values")
            text = dockerfile.read_text(encoding="utf-8")
        except OSError as exc:
            raise BuildError(f"{name}: cannot read build inputs: {exc}", rc=3) from exc
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise BuildError(f"{compose}: {name}: invalid build inputs: {exc}") from exc
        bases = release_source.base_images(text, args, contexts.get(name, {}))
        inputs[name] = _Image(image, relative.as_posix(), filename.as_posix(), args, bases)
    return inputs


def _select(root: str, options: Options, sources: List[release_source.Source], result: dict) -> None:
    contexts = result["contexts"]
    inputs = _inputs(root, options.compose, contexts)
    chosen = set(options.images)
    unknown = chosen.difference(inputs)
    if unknown:
        raise BuildError("unknown service: " + ", ".join(sorted(unknown)))

    # An unchosen image with no predecessor cannot be supplied by a registry lookup.
    previous = {name: release_source.newest_entry(item.image, sources)
                for name, item in inputs.items() if name not in chosen}
    missing = [name for name, entry in previous.items() if not entry]
    if missing:
        message = "no earlier build of: " + ", ".join(missing) + "; choose them"
        if options.target != "local":
            raise BuildError(message)
        result["warnings"].append(message)

    digests = release_source.resolve_all(ref for item in inputs.values() for ref in item.bases)
    result["bases"] = [{"ref": ref, "digest": digest, "created": release_source.image_created(ref)}
                       for ref, digest in digests.items()]
    entries = release_source.tree_entries(root, result["dirty"])
    repos = result["repos"]
    for name, item in inputs.items():
        bases = {ref: digests[ref] for ref in item.bases}
        # A dirty override must never match a release made from its clean HEAD.
        pins = {key: repos[key]["commit"] + ("-dirty" if repos[key].get("dirty") else "")
                for key in contexts.get(name, {})}
        fingerprint = release_source.source_hash(entries, item.context, item.dockerfile, bases, pins, item.args)
        source = None
        if name not in chosen or not options.rebuild:
            source = release_source.find_source(item.image, fingerprint, options.platforms,
                                                result["registries"], sources)
        if source:
            action = "adopt"
        elif name in chosen:
            action = "build"
        elif previous[name]:
            action = "stale"
            source = previous[name]
            result["warnings"].append(
                f"{name}: changed but not chosen; the manifest names the image of {source[0].tag.label}")
        else:
            action = "missing"
        result[action + "_images"].append(name)
        result["images"][name] = {"image": item.image, "source_hash": fingerprint, "action": action,
                                  "from_tag": source[0].tag.name if source else None,
                                  "entry": source[1] if source else None}


def plan(root: str, options: Options, now: datetime) -> dict:
    """Check the checkout and destinations before contacting any registry."""
    try:
        version = release.read_version(root)
    except (OSError, UnicodeError, release.ReleaseError) as exc:
        raise BuildError(f"cannot read version: {exc}", rc=3) from exc
    branch, commit = head(root)
    changed = dirty(root)
    target = options.target
    if target != "local" and not branch:
        raise BuildError(f"HEAD is detached; --target {target} needs a branch")
    warnings = []
    try:
        git(root, "fetch", "origin", "--tags", timeout=30)
    except BuildError:
        if target != "local":
            raise
        warnings.append("tags not fetched: adoption uses the local tags")
    if target != "local":
        if changed:
            raise BuildError(f"the working tree has uncommitted changes; --target {target} builds committed code only")
        if upstream_commit(root, branch) != commit:
            raise BuildError(f"HEAD is not origin/{branch}; push or pull first")

    prefix = release_tags.prefix_for(branch)
    sources, unverified = release_source.reachable_sources(root)
    warnings.extend(unverified)
    problem = release_tags.version_problem(branch, version, (source.tag for source in sources))
    if problem:
        raise BuildError(problem)
    build = tag = channel = None
    if target == "git":
        build = release_tags.next_build(version, release_tags.remote_tags(root))
        tagged = release_tags.Tag(prefix, version, build)
        tag, label, channel = tagged.name, tagged.label, release_tags.channel_for(prefix)
    else:
        label = f"{version}-{'dev' if target == 'local' else 'url'}.{release_tags.stamp(now)}"
    problem = release_tags.label_problem(label)
    if problem:
        raise BuildError(problem)

    registries = _registries(options, prefix)
    platforms = list(options.platforms)
    if target != "local" and sorted(platforms) != list(PLATFORMS):
        raise BuildError(f"--target {target} builds linux/amd64 and linux/arm64 (-a both)")
    if not platforms or not set(platforms).issubset(PLATFORMS):
        raise BuildError("expected linux/amd64 or linux/arm64")
    if target != "local":
        _check_signing(root, commit, tag)
    repos, contexts = _repositories(root, options, prefix, version, warnings)
    if prefix == "testing" and not options.smoke:
        raise BuildError("main and maint-YY.MM need the smoke tests (-T)")
    if target == "url" and not options.manifest_out:
        raise BuildError("--target url needs --manifest-out")
    if options.compose_local and target != "local":
        raise BuildError("--compose-local is for --target local only")

    result = {
        "target": target, "prefix": prefix, "tag": tag, "label": label, "version": version,
        "build": build, "channel": channel, "branch": branch, "commit": commit, "dirty": changed,
        "registries": registries, "platforms": platforms, "smoke": options.smoke,
        "manifest_out": options.manifest_out, "compose_local": options.compose_local,
        "repos": repos, "contexts": contexts, "warnings": warnings,
        "images": {}, "build_images": [], "adopt_images": [], "stale_images": [], "missing_images": [],
    }
    _select(root, options, sources, result)
    result["untested_images"] = list(result["build_images"]) if prefix == "testing" else []
    return result


def _time(text: str) -> datetime:
    stamp = datetime.fromisoformat(text.removesuffix("Z"))
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def prepare(args: argparse.Namespace) -> None:
    options = Options(**{name: getattr(args, name) for name in Options._fields})
    now = args.now or datetime.now(timezone.utc)
    result = plan(args.root, options, now)
    path = Path(args.state, "plan.json")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise BuildError(f"cannot write {path}: {exc}", rc=3) from exc

    adopted = {name: result["images"][name]["from_tag"].split("/", 1)[1] for name in result["adopt_images"]}
    say.info("Build: " + ", ".join(result["build_images"]))
    say.info("Adopted: " + ", ".join(f"{name} ({label})" for name, label in adopted.items()))
    say.info("Changed but not chosen: " + ", ".join(result["stale_images"]))
    say.info("Missing: " + ", ".join(result["missing_images"]))
    for name, label in adopted.items():
        if name in options.images:
            say.hint(f"{name}: unchanged since {label}, adopted (--rebuild builds it anyway)")
    for base in result["bases"]:
        try:
            created = _time(base["created"] or "")
            age = f"{created.date()} ({(now - created).days} days)"
        except ValueError:
            age = "unknown"
        say.info(f"base {base['ref']} created {age}")
    for warning in result["warnings"]:
        say.warn(warning)


def get(args: argparse.Namespace) -> None:
    data = _read_json(args.plan)
    if args.key not in data:
        raise BuildError(f"unknown plan key: {args.key}")
    value = data[args.key]
    if value is None:
        return
    if args.key == "contexts":
        if not isinstance(value, dict) or not all(isinstance(item, dict) for item in value.values()):
            raise BuildError(f"{args.plan}: invalid build contexts")
        for service, contexts in value.items():
            for name, context in contexts.items():
                print(service, name, context, sep="\t")
    else:
        for item in value if isinstance(value, list) else [value]:
            print(item if isinstance(item, str) else json.dumps(item))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m tpotctl.release_build")
    commands = parser.add_subparsers(required=True)
    build = commands.add_parser("prepare", help="check the build inputs and write plan.json")
    build.set_defaults(run=prepare)
    build.add_argument("--root", required=True)
    build.add_argument("--state", required=True)
    build.add_argument("--target", required=True, choices=("local", "url", "git"))
    build.add_argument("--compose", required=True)
    build.add_argument("--images", required=True, type=lambda text: text.split(","))
    build.add_argument("--platforms", required=True, type=lambda text: text.split(","))
    build.add_argument("--hub")
    build.add_argument("--ghcr")
    build.add_argument("--rebuild", action="store_true")
    build.add_argument("--local-repo", action="append", default=[], metavar="NAME=PATH")
    build.add_argument("--smoke", action="store_true")
    build.add_argument("--manifest-out")
    build.add_argument("--compose-local", action="store_true")
    build.add_argument("--now", type=_time, metavar="ISO")
    read = commands.add_parser("get", help="read a value from plan.json")
    read.set_defaults(run=get)
    read.add_argument("plan")
    read.add_argument("key")
    try:
        args = parser.parse_args(argv)
        args.run(args)
        return 0
    except BuildError as error:
        say.error(error.message)
        say.hint(*error.hints, stream=sys.stderr)
        return error.rc
    except KeyboardInterrupt:
        say.warn("Cancelled.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
