"""Plan a release build, check the images and publish its manifest."""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple
from uuid import uuid4

from tpotctl import release, release_dockerignore, release_manifest, release_repos, release_sign, release_source, release_tags, retired, say
from tpotctl.release_git import BuildError, dirty, git, head, run_as_owner, upstream_commit
from tpotctl.release_tags import Tag
from tpotctl.schema_check import SchemaError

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


def _signing_key(root: str) -> str:
    key = release_sign.signing_key(root, os.environ)
    if not key:
        raise BuildError("no SSH signing key set", hints=["builder.sh --signing-setup"])
    if not release_sign.allowed(root, key):
        raise BuildError("the signing key is not in release/allowed_signers")
    return key


def _check_signing(root: str, commit: str, tag: Optional[str]) -> None:
    release_sign.test_signature(_signing_key(root))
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
                    else release_repos.resolve(repo, root))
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


def _write(path: Path, text: str, *, key: Optional[str] = None, backup: bool = False) -> None:
    """Stage complete files next to their destination; never sign a pre-existing file."""
    try:
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            staged = Path(directory, path.name)
            staged.write_text(text, encoding="utf-8")
            signature = release_sign.sign_file(str(staged), key) if key else None
            if backup and os.path.lexists(path):
                if not path.is_file() or path.is_symlink():
                    raise BuildError(f"{path}: expected a regular file", rc=3)
                stamp = release_tags.stamp(datetime.now(timezone.utc))
                # An existing backup of the same second must not be overwritten.
                os.link(path, f"{path}.bak-{stamp}")
            staged.replace(path)
            if signature:
                os.replace(signature, str(path) + ".sig")
    except OSError as exc:
        raise BuildError(f"cannot write {path}: {exc}", rc=3) from exc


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
    if options.target != "local":
        for name in result["build_images"]:
            _check_ignored(root, inputs[name].context, inputs[name].dockerfile)


def _check_ignored(root: str, context: str, dockerfile: str) -> None:
    """Docker sends ignored files too, but source_hash only covers the index: never adopt such an image."""
    listed = git(root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", context).stdout
    files = [path for path in listed.split("\0") if path]
    name = release_dockerignore.ignore_file(str(Path(root, context)), dockerfile)
    # A git-ignored ignore file is outside source_hash itself: it must not decide what the image leaves out.
    patterns = None
    if name and posixpath.normpath(posixpath.join(context, name)) not in files:
        patterns = release_dockerignore.load(str(Path(root, context)), dockerfile)
    if patterns:
        files = [path for path in files
                 if not release_dockerignore.excluded(patterns, posixpath.relpath(path, context))]
    if files:
        shown = ", ".join(files[:5]) + (", …" if len(files) > 5 else "")
        raise BuildError(f"{context}: ignored files would go into the image: {shown}",
                         hints=[f"git clean -ndX -- {context} shows what would be removed"])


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
        raise BuildError("builds of main and maint-YY.MM are always smoke-tested, local ones too: add -T")
    if target == "url" and not options.manifest_out:
        raise BuildError("--target url needs --manifest-out")
    if options.compose_local and target != "local":
        raise BuildError("--compose-local is for --target local only")

    result = {
        "root": os.path.abspath(root),
        "target": target, "prefix": prefix, "tag": tag, "label": label, "version": version,
        "build": build, "channel": channel, "branch": branch, "commit": commit, "dirty": changed,
        "registries": registries, "platforms": platforms, "smoke": options.smoke,
        "manifest_out": os.path.abspath(options.manifest_out) if options.manifest_out else None,
        "compose_local": options.compose_local,
        "repos": repos, "contexts": contexts, "warnings": warnings,
        "images": {}, "build_images": [], "adopt_images": [], "stale_images": [], "missing_images": [],
    }
    _select(root, options, sources, result)
    result["untested_images"] = list(result["build_images"]) if prefix == "testing" else []
    return result


def _time(text: str) -> datetime:
    stamp = datetime.fromisoformat(text.removesuffix("Z"))
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def show_prefix(args: argparse.Namespace) -> None:
    branch, _ = head(args.root)
    print(release_tags.prefix_for(branch))


def prepare(args: argparse.Namespace) -> None:
    options = Options(**{name: getattr(args, name) for name in Options._fields})
    now = args.now or datetime.now(timezone.utc)
    result = plan(args.root, options, now)
    path = Path(args.state, "plan.json")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if options.target != "local" and result["build_images"]:
            # Even a retry of the same label must not find a previous Bake result.
            directory = path.parent.resolve() / ("bake-" + uuid4().hex)
            directory.mkdir(mode=0o700)
            result["bake_dir"] = str(directory)
    except OSError as exc:
        raise BuildError(f"cannot write {path}: {exc}", rc=3) from exc
    _write(path, json.dumps(result, indent=2) + "\n")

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


def gate(args: argparse.Namespace) -> None:
    data = _read_json(args.plan)
    if data["target"] != "git" or data["prefix"] != "testing":
        return
    root = data["root"]
    if release_tags.version_key(data["version"]) >= (27, 3):
        entries = retired.open_entries(retired.load(os.path.join(root, "release", "retired.json")))
        if entries:
            raise BuildError("open entries of release/retired.json: " + ", ".join(e.id for e in entries), rc=4)
    rc = run_as_owner(root, [os.path.join(root, "release", "ci.sh"), "--strict"])
    if rc:
        raise BuildError(f"release/ci.sh --strict failed (rc {rc}): no {data['tag']}", rc=4)


def _docker(*args: str) -> str:
    try:
        result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BuildError(f"docker {args[0]} failed: {exc}", rc=3) from exc
    if result.returncode:
        reason = result.stderr.strip() or f"exit {result.returncode}"
        raise BuildError(f"docker {' '.join(args)} failed: {reason}", rc=1)
    return result.stdout.strip()


def _digest(ref: str) -> str:
    try:
        return release_source.resolve_digest(ref)
    except BuildError as exc:
        raise BuildError(exc.message, rc=1) from exc


def _check_label(label: str) -> None:
    problem = release_tags.label_problem(label)
    if problem:
        raise BuildError(problem)


def _bake_digest(directory: str, service: str) -> str:
    path = Path(directory, f"{service}.metadata.json")
    if path.is_symlink() or not path.is_file():
        raise BuildError(f"{service}: missing Bake metadata at {path}", rc=1)
    try:
        result = _read_json(str(path)).get(service)
    except BuildError as exc:
        raise BuildError(exc.message, rc=1) from exc
    digest = result.get("containerimage.digest") if isinstance(result, dict) else None
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise BuildError(f"{path}: missing or invalid containerimage.digest for {service}", rc=1)
    return digest


def _winner(names: Sequence[str], label: str) -> Optional[Tag]:
    taken = [name for name in names if name.endswith("/" + label)]
    if not taken:
        return None
    winner = release_tags.parse(taken[0]) if len(taken) == 1 else None
    if not winner:
        raise BuildError(f"{label}: cannot identify the winning tag", rc=1)
    return winner


def _check_digests(registries: List[str], expected: Dict[str, str], label: str,
                   collision_root: Optional[str] = None) -> bool:
    """False defers a taken number to finish. Repairs and URL builds must always match."""
    try:
        for image, digest in expected.items():
            for registry in registries:
                ref = f"{registry}/{image}:{label}"
                actual = _digest(ref)
                if actual != digest:
                    raise BuildError(f"{ref} points to {actual}, the manifest names {digest}", rc=1,
                                     hints=["another build may be using this label; start the build again"])
    except BuildError:
        if collision_root and _winner(release_tags.remote_tags(collision_root), label):
            return False
        raise
    return True


def digests(args: argparse.Namespace) -> None:
    data = _read_json(args.plan)
    label = data["label"]
    _check_label(label)
    found: Dict[str, str] = {}
    for service in data["build_images"]:
        image = data["images"][service]["image"]
        if data["target"] == "local":
            ref = f"tpot-local/{image}:{label}"
            image_id = _docker("image", "inspect", ref, "--format", "{{.Id}}")
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
                raise BuildError(f"{ref}: missing or invalid image ID", rc=1)
            found[image] = image_id
        else:
            found[image] = _bake_digest(data["bake_dir"], service)
    data["digests"] = found
    if data["target"] != "local":
        root = data["root"] if data["target"] == "git" else None
        # Bake may have overwritten a winner's labels with our digests: then they match.
        if not _check_digests(data["registries"], found, label, root) or (
                root and _winner(release_tags.remote_tags(root), label)):
            _repair_collision(data, label)
    _write(Path(args.plan), json.dumps(data, indent=2) + "\n")


def _repair_collision(data: dict, label: str) -> None:
    """Give a winner its labels back at once, before a failed smoke test can end the run."""
    root = data["root"]
    winner = _winner(release_tags.remote_tags(root), label)
    if not winner:
        raise BuildError(f"{label}: cannot identify the winning tag", rc=1)
    if data.get("collision") != winner.name:
        git(root, "fetch", "--no-tags", "origin", "tag", winner.name, timeout=30)
        repair_labels(root, winner)
        data["collision"] = winner.name


def _images(data: dict) -> Dict[str, dict]:
    """The plan uses service names, the manifest uses image names."""
    result: Dict[str, dict] = {}
    for record in data["images"].values():
        image = record["image"]
        if record["action"] == "missing" and data["target"] == "local":
            continue
        if image in result:
            raise BuildError(f"{image}: duplicate image in the manifest", rc=1)
        if record["action"] in ("adopt", "stale"):
            entry = record["entry"]
            if entry["image"] != image:
                raise BuildError(f"{image}: wrong image in the earlier manifest", rc=1)
        else:
            digest = data.get("digests", {}).get(image)
            if not digest:
                raise BuildError(f"{image}: missing build digest", rc=1)
            entry = {"image": image, "source_hash": record["source_hash"], "built_in": None}
            if data["target"] == "local":
                entry.update(local_tag=f"tpot-local/{image}:{data['label']}", image_id=digest)
            else:
                entry.update(digest=digest, platforms=data["platforms"])
                if data["target"] == "git":
                    entry["built_in"] = data["label"]
        result[image] = entry
    return result


def diff(args: argparse.Namespace) -> None:
    data = _read_json(args.plan)
    if data["prefix"] != "testing":
        return
    root = data["root"]
    sources, _ = release_source.reachable_sources(root)
    stable = next((source for source in sources if source.tag.prefix == "stable"), None)
    if stable is None:
        say.info("no stable build yet")
    else:
        say.info(f"Changes since {stable.tag.name}:")
        current = _images(data)
        for service, record in data["images"].items():
            image = record["image"]
            new = current.get(image)
            old = stable.manifest["images"].get(image, {})
            if new and new.get("digest") and old.get("digest") != new["digest"]:
                say.info(f"{service}: {old.get('built_in') or '-'} → {new['built_in'] or data['label']}")
    build = release_manifest.load_build(root)
    for field in ("one_way", "min_from_build", "sensor_contract"):
        value = build[field]
        say.info(f"{field}: {value if isinstance(value, str) else json.dumps(value)}")


def _expected(images: Dict[str, dict]) -> Dict[str, str]:
    return {image: entry["digest"] for image, entry in images.items()}


def _labels(registries: List[str], images: Dict[str, dict], label: str,
            already_built: Sequence[str] = (), collision_root: Optional[str] = None) -> bool:
    """False: another build took the label (see _check_digests)."""
    _check_label(label)
    for image, entry in images.items():
        if entry["image"] != image:
            raise BuildError(f"{image}: wrong image in the manifest", rc=1)
        if image in already_built:
            continue
        for registry in registries:
            name = f"{registry}/{image}"
            ref = f"{name}:{label}"
            _docker("buildx", "imagetools", "create", "-t", ref, f"{name}@{entry['digest']}")
    return _check_digests(registries, _expected(images), label, collision_root)


def labels(args: argparse.Namespace) -> None:
    data = _read_json(args.plan)
    label = data["label"] if args.label is None else args.label
    _check_label(label)
    if data["target"] not in ("url", "git"):
        raise BuildError("labels needs --target url or git")
    built = [data["images"][name]["image"] for name in data["build_images"]]
    images = _images(data)
    root = data["root"] if data["target"] == "git" and label == data["label"] else None
    # Do not overwrite even the adopted images of a known winner before verification.
    if (root and _winner(release_tags.remote_tags(root), label)
            or not _labels(data["registries"], images, label, built if label == data["label"] else (), root)):
        _repair_collision(data, label)
        _write(Path(args.plan), json.dumps(data, indent=2) + "\n")


def _verified_tag(root: str, tag: Tag) -> Tuple[str, dict]:
    """Bind verification of the named ref to a single annotated tag object."""
    ref = f"refs/tags/{tag.name}"
    fmt = "%(objectname) %(*objecttype) %(*objectname)"
    oid, _, target = git(root, "for-each-ref", "--format=" + fmt, ref).stdout.strip().partition(" ")
    kind, _, commit = target.partition(" ")
    manifest = release_source._verified_manifest(root, tag, commit) if kind == "commit" else None
    if (not manifest or not manifest["registries"]
            or any(name != item["image"] for name, item in manifest["images"].items())
            or git(root, "rev-parse", "--verify", ref).stdout.strip() != oid):
        raise BuildError(f"{tag.name}: tag or manifest not verified", rc=1)
    return oid, manifest


def repair_labels(root: str, tag: Tag) -> None:
    """Only restore labels from a trusted tag for this exact name and commit."""
    _check_label(tag.label)
    _, manifest = _verified_tag(root, tag)
    _labels(manifest["registries"], manifest["images"], tag.label)


def _manifest(data: dict) -> dict:
    root = data["root"]
    manifest = release_manifest.make(dict(data, images=_images(data)), release_manifest.load_build(root),
                                     release_manifest.templates(root), datetime.now(timezone.utc))
    errors = release_manifest.problems(manifest, root)
    if errors:
        raise BuildError("invalid manifest: " + "; ".join(errors), rc=1)
    return manifest


def _authorize(data: dict) -> str:
    root, branch, commit = data["root"], data["branch"], data["commit"]
    if (not branch or head(root) != (branch, commit) or dirty(root)
            or upstream_commit(root, branch) != commit):
        raise BuildError("the checkout changed since prepare; start the build again")
    ref = f"refs/heads/{branch}"
    remote = git(root, "ls-remote", "--heads", "origin", ref, timeout=30)
    if remote.stdout.strip() != f"{commit}\t{ref}":
        raise BuildError(f"HEAD is not origin/{branch}; push or pull first")
    return _signing_key(root)


def _push(data: dict, tag: Tag, message: str, key: str) -> bool:
    """False means a confirmed collision. Never delete a tag on an ambiguous push."""
    root = data["root"]
    ref = f"refs/tags/{tag.name}"
    if git(root, "show-ref", "--verify", "--quiet", ref, check=False).returncode == 0:
        raise BuildError(f"{tag.name}: local tag already exists", rc=1)
    release_sign.sign_tag(root, tag.name, data["commit"], message, key)
    oid, signed = _verified_tag(root, tag)
    if release_manifest.dumps(signed) != message:
        raise BuildError(f"{tag.name}: the local tag changed after signing", rc=1)
    # Push this object, not whatever the local ref may name after a concurrent change.
    result = git(root, "push", "--porcelain", "--no-follow-tags", "origin", f"{oid}:{ref}",
                 timeout=30, check=False)
    if not result.returncode:
        return True
    failure = BuildError(f"git push of {tag.name} failed: {result.stderr.strip()}", rc=1)
    if not any(line.startswith("!\t") and f":{ref}\t" in line for line in result.stdout.splitlines()):
        raise failure
    remote = git(root, "ls-remote", "--refs", "origin", ref, timeout=30).stdout.strip()
    if remote == f"{oid}\t{ref}":
        raise failure
    # This push was rejected. Remove only our unpublished object, and only if it is still ours.
    git(root, "update-ref", "--no-deref", "-d", ref, oid)
    if not remote:
        raise failure
    return False


def _publish(data: dict, path: Path) -> str:
    root = data["root"]
    for attempt in range(3):
        tag = Tag(data["prefix"], data["version"], data["build"])
        if release_tags.parse(data["tag"]) != tag or data["label"] != tag.label:
            raise BuildError("the build tag and label disagree")
        _check_label(tag.label)
        manifest = _manifest(data)
        message = release_manifest.dumps(manifest)
        names = release_tags.remote_tags(root)
        winner = _winner(names, tag.label)
        # The smoke tests can take long enough for another build to replace the labels.
        ready = not winner and _check_digests(data["registries"], _expected(manifest["images"]), tag.label, root)
        key = _authorize(data)
        if not winner:
            if ready and _push(data, tag, message, key):
                return message
            names = release_tags.remote_tags(root)
            winner = _winner(names, tag.label)
            if not winner:
                raise BuildError(f"{tag.label}: cannot identify the winning tag", rc=1)
        # digests or labels may have repaired this winner already
        _repair_collision(data, tag.label)
        if attempt == 2:
            break
        new = Tag(tag.prefix, tag.version, release_tags.next_build(tag.version, names))
        # Relabel from the saved digests, never from the labels we just repaired.
        _labels(data["registries"], manifest["images"], new.label, collision_root=root)
        data.update(build=new.build, label=new.label, tag=new.name)
        _write(path, json.dumps(data, indent=2) + "\n")
    raise BuildError("three build numbers were taken meanwhile", rc=1)


def _compose_local(data: dict, manifest: dict) -> None:
    lines = ["services:" if data["build_images"] else "services: {}"]
    for service in data["build_images"]:
        image = data["images"][service]["image"]
        local = manifest["images"][image]["local_tag"]
        lines.extend([f"  {service}:", f"    image: {local}", "    pull_policy: never"])
    _write(Path(data["root"], "compose.local.yml"), "\n".join(lines) + "\n", backup=True)


def finish(args: argparse.Namespace) -> None:
    path = Path(args.plan)
    data = _read_json(args.plan)
    target = data["target"]
    first = data["tag"]
    if target == "git":
        message = _publish(data, path)
    else:
        manifest = _manifest(data)
        message = release_manifest.dumps(manifest)
        if target == "url":
            _check_digests(data["registries"], _expected(manifest["images"]), data["label"])
            _write(Path(data["manifest_out"]), message, key=_authorize(data))
        elif target == "local":
            if data["manifest_out"]:
                _write(Path(data["manifest_out"]), message)
            if data["compose_local"]:
                _compose_local(data, manifest)
        else:
            raise BuildError(f"unknown target: {target}")
    _write(path.parent.parent / "manifest.json", message)
    if target == "url":
        upload = data["manifest_out"]
        say.hint(f"Upload {upload} and {upload}.sig")
    elif target == "git":
        tag = data["tag"]
        say.ok(f"{first} was taken meanwhile; tagged {tag}" if first != tag else f"Tagged {tag}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m tpotctl.release_build")
    commands = parser.add_subparsers(required=True)
    prefix = commands.add_parser("prefix", help="show the branch's tag prefix without contacting origin")
    prefix.set_defaults(run=show_prefix)
    prefix.add_argument("--root", required=True)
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
    for command, run, help_text in (
            ("gate", gate, "run the checks required before a testing build"),
            ("digests", digests, "record the built images' digests"),
            ("labels", labels, "set and check registry labels"),
            ("diff", diff, "compare a testing build with the latest stable build"),
            ("finish", finish, "write the manifest and publish the build")):
        phase = commands.add_parser(command, help=help_text)
        phase.set_defaults(run=run)
        phase.add_argument("plan")
        if command == "labels":
            phase.add_argument("--label")
    try:
        args = parser.parse_args(argv)
        args.run(args)
        return 0
    except BuildError as error:
        say.error(error.message)
        say.hint(*error.hints, stream=sys.stderr)
        return error.rc
    except (OSError, SchemaError, ValueError, KeyError) as error:
        say.error(f"cannot read the release inputs: {error}")
        return 3
    except KeyboardInterrupt:
        say.warn("Cancelled.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
