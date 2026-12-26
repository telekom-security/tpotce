"""Image inputs, local changes and reuse of signed, reachable releases."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tpotctl.release_git import BuildError, git
from tpotctl.release_manifest import dumps
from tpotctl.release_sign import sign_tag
from tpotctl.release_source import (
    Source, base_images, find_source, image_created, newest_entry, reachable_sources, resolve_all,
    resolve_digest, source_hash, tree_entries,
)
from tpotctl.release_tags import Tag
from tpotctl.tests import release_tree

PLATFORMS = ["linux/amd64", "linux/arm64"]
REGISTRIES = ["docker.io/dtagdevsec", "ghcr.io/telekom-security"]
ENTRY = {"image": "cowrie", "digest": "sha256:" + "d" * 64, "platforms": PLATFORMS,
         "source_hash": "sha256:" + "a" * 64, "built_in": "26.12-b1"}


class BasesTest(unittest.TestCase):
    def test_base_images(self):
        text = """\
# syntax=docker/dockerfile:1
ARG BASE=alpine
ARG TAG=3.20
FROM --platform=$BUILDPLATFORM golang:1.24 AS build
ARG TAG=ignored
FROM ${BASE}:$TAG
COPY --from=build /x /x
COPY --from=0 /y /y
COPY --from=tonistiigi/xx:1.6.1 / /
COPY --from=map --exclude=.git . /opt/map
from build as final
FROM ${BASE}:${TAG}
FROM scratch
"""
        self.assertEqual(base_images(text, {}, contexts=("map",)),
                         ["golang:1.24", "alpine:3.20", "tonistiigi/xx:1.6.1"])
        self.assertEqual(base_images(text, {"TAG": "3.24"}, contexts=("map",))[1], "alpine:3.24")

    def test_an_unset_variable_is_refused(self):
        with self.assertRaises(BuildError) as caught:
            base_images("ARG NOPE\nFROM ${NOPE}\n", {})
        self.assertEqual(caught.exception.rc, 2)
        self.assertIn("FROM ${NOPE} names an unset variable NOPE", caught.exception.message)

    def test_service_dockerfiles_include_the_external_copy_but_not_build_stages(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            release_tree.make_tree(tmp, full=True)
            services = json.loads(Path(tmp, "compose.json").read_text())["services"]
            bases = {}
            for name, service in services.items():
                build = service["build"]
                text = Path(build["context"], build["dockerfile"]).read_text(encoding="utf-8")
                bases[name] = base_images(text, build.get("args", {}), build.get("additional_contexts", {}))
                self.assertTrue(bases[name], name)
            self.assertEqual([ref.split(":")[0] for ref in bases["galah"]], ["tonistiigi/xx", "golang", "alpine"])
            self.assertRegex(bases["miniprint"][1], r"^ghcr\.io/astral-sh/uv:.*@sha256:[0-9a-f]{64}$")
            self.assertRegex(bases["nginx"][0], r"^alpine:[0-9.]+$")


class RegistryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        stub = home / "docker"
        stub.write_text('#!/bin/sh\nif [ -n "$STUB_RESPONSE" ]; then echo "$STUB_RESPONSE"; exit; fi\n'
                        'case "$*" in\n' + release_tree.DOCKER_SNIPPET + '\n*) exit 2 ;;\nesac\n')
        stub.chmod(0o755)
        env = patch.dict(os.environ, {"HOME": str(home), "PATH": f"{home}:{os.environ['PATH']}"}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_resolve_all_handles_a_single_pass_iterable_and_pinned_copies(self):
        digest = "sha256:" + "b" * 64
        pinned = "ghcr.io/example/uv@" + digest
        refs = iter(["alpine:3.20", pinned, "alpine:3.20"])
        self.assertEqual(resolve_all(refs, jobs=2), {
            "alpine:3.20": "sha256:" + hashlib.sha256(b"alpine:3.20").hexdigest(), pinned: digest,
        })

    def test_image_created_accepts_an_image_or_the_amd64_entry_of_an_index(self):
        self.assertEqual(image_created("base"), "2026-10-01T00:00:00Z")
        os.environ["STUB_RESPONSE"] = json.dumps({"linux/arm64": {"created": "2026-10-02T00:00:00Z"},
                                                   "linux/amd64": {"created": "2026-10-03T00:00:00Z"}})
        self.assertEqual(image_created("base"), "2026-10-03T00:00:00Z")

    def test_a_failed_or_invalid_inspect_is_rc_3_for_the_digest_but_the_age_is_optional(self):
        for env, timeout in (({"STUB_BASE_FAIL": "base"}, 60), ({}, 0),
                             ({"STUB_RESPONSE": "not json"}, 60), ({"STUB_RESPONSE": "{}"}, 60),
                             ({"STUB_RESPONSE": '{"digest":"bad"}'}, 60)):
            with self.subTest(env=env, timeout=timeout), patch.dict(os.environ, env):
                with self.assertRaisesRegex(BuildError, "^cannot resolve base: ") as caught:
                    resolve_digest("base", timeout)
                self.assertEqual(caught.exception.rc, 3)
                self.assertIsNone(image_created("base", timeout))


class SourceHashTest(unittest.TestCase):
    def test_canonical_hash_counts_every_input_but_only_files_of_this_context(self):
        entries = {"docker/x/Dockerfile": ("100644", "a" * 40), "docker/xx/out": ("100644", "b" * 40)}
        bases = {"tonistiigi/xx:1.6.1": "sha256:2", "alpine:3.20": "sha256:1"}
        repos = {"map": "c" * 40}
        inputs = dict(entries=entries, context="docker/x", dockerfile="Dockerfile", bases=bases, repos=repos,
                      args={"TAG": "one"})
        expected = ("tpot-source 1\narg TAG=one\nbase alpine:3.20 sha256:1\nbase tonistiigi/xx:1.6.1 sha256:2\n"
                    "dockerfile Dockerfile\nrepo map " + "c" * 40 + "\ntree 100644 " + "a" * 40 + " Dockerfile\n")
        original = source_hash(**inputs)
        self.assertEqual(original, "sha256:" + hashlib.sha256(expected.encode()).hexdigest())
        for key, changed in (
            ("entries", {"docker/x/Dockerfile": ("100755", "a" * 40)}),
            ("entries", {"docker/x/Dockerfile": ("100644", "b" * 40)}),
            ("dockerfile", "Dockerfile.other"),
            ("bases", {**bases, "tonistiigi/xx:1.6.1": "sha256:3"}),
            ("bases", {"tonistiigi/xx:1.6.1": "sha256:2", "alpine:3.24": "sha256:1"}),
            ("repos", {"map": "d" * 40}),
            ("args", {"TAG": "two"}),
        ):
            with self.subTest(key=key, value=changed):
                self.assertNotEqual(source_hash(**{**inputs, key: changed}), original)


class CheckoutTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(tmp.cleanup)
        self.tree = release_tree.make_tree(tmp.name)
        self.root = self.tree.root
        env = patch.dict(os.environ, self.tree.env, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_changes_additions_and_deletions_affect_only_their_context_even_with_dockerignore(self):
        dist = Path(self.root, "docker/cowrie/dist")
        release_tree.commit(self.tree, files={"docker/cowrie/.dockerignore": "dist/\n",
                                              "docker/cowrie/dist/old": "old"})

        def hashes(dirty):
            entries = tree_entries(self.root, dirty)
            return tuple(source_hash(entries, "docker/" + name, "Dockerfile", {}, {}, {})
                         for name in ("cowrie", "adbhoney"))

        results = [hashes(False)]
        (dist / "run.sh").write_bytes(b"changed")
        results.append(hashes(True))
        (dist / "new file").touch(mode=0o755)
        results.append(hashes(True))
        (dist / "old").unlink()
        results.append(hashes(True))
        self.assertEqual(len({cowrie for cowrie, _ in results}), 4)
        self.assertEqual(len({other for _, other in results}), 1)
        self.assertEqual(hashes(False), results[0])
        release_tree.commit(self.tree)
        self.assertEqual(hashes(False), results[-1])

    def test_changed_symlinks_hash_the_link_text_and_never_read_the_target(self):
        name = "docker/cowrie/dist/link"
        link = Path(self.root, name)
        link.symlink_to("run.sh")
        original = tree_entries(self.root, True)[name]
        self.assertEqual(original[0], "120000")
        release_tree.commit(self.tree)
        self.assertEqual(tree_entries(self.root, False)[name], original)
        for target in ("./run.sh", "missing"):
            link.unlink()
            link.symlink_to(target)
            changed = tree_entries(self.root, True)[name]
            self.assertNotEqual(changed, original)
            git(self.root, "add", name)
            self.assertEqual(tree_entries(self.root, False)[name], changed)

    def test_a_staged_rename_has_two_paths_but_only_the_destination_is_hashed(self):
        old, new = "docker/cowrie/dist/run.sh", "docker/cowrie/dist/new\tname"
        git(self.root, "mv", old, new)
        Path(self.root, new).write_bytes(b"edited after the rename")
        dirty = tree_entries(self.root, True)
        self.assertNotIn(old, dirty)
        release_tree.commit(self.tree)
        self.assertEqual(dirty, tree_entries(self.root, False))

    def test_only_reachable_release_tags_sorted_by_version_then_build(self):
        key, public = release_tree.make_key(self.tree.home)
        release_tree.allow(self.tree, public)
        for version, number, prefix in (("26.12", 42, "build"), ("27.03", 9, "dev"), ("27.03", 10, "dev")):
            release_tree.commit(self.tree)
            manifest = release_tree.manifest_for(self.tree, version, number, prefix, {"cowrie": ENTRY})
            manifest["branch"] = "feat/example" if prefix == "build" else "dev-27.03"
            sign_tag(self.root, f"{prefix}/{version}-b{number}", manifest["commit"], dumps(manifest), key)
        git(self.root, "tag", "other")
        git(self.root, "checkout", "-b", "other-work")
        release_tree.commit(self.tree)
        git(self.root, "tag", "dev/27.03-b11")
        git(self.root, "checkout", "dev-26.12")
        sources, warnings = reachable_sources(self.root)
        self.assertEqual(warnings, [])
        self.assertEqual([s.tag.name for s in sources], ["dev/27.03-b10", "dev/27.03-b9", "build/26.12-b42"])

    def test_images_of_untrusted_malformed_or_mismatched_tags_are_never_adopted(self):
        key, public = release_tree.make_key(self.tree.home)
        other_key, _ = release_tree.make_key(self.tree.home)
        release_tree.allow(self.tree, public)
        names = ["dev/26.12-b99"]
        git(self.root, "tag", names[0])
        for number, change in enumerate(({}, {"schema": 2}, {"version": "27.03"}, {"build": 1},
                                         {"channel": "testing"}, {"commit": "0" * 40}, {"dirty": True}, None), 1):
            manifest = release_tree.manifest_for(self.tree, "26.12", number, "dev", {"cowrie": ENTRY})
            name = f"dev/26.12-b{number}"
            names.append(name)
            text = dumps(dict(manifest, **change)) if change is not None else "bad JSON\n"
            sign_tag(self.root, name, manifest["commit"], text, other_key if number == 1 else key)
        sources, warnings = reachable_sources(self.root)
        self.assertEqual(sources, [])
        self.assertCountEqual(warnings, [f"{name}: not verified, its images are not adopted" for name in names])


class SelectionTest(unittest.TestCase):
    def test_find_source_needs_matching_inputs_platforms_and_registries(self):
        def source(build, entry, registries=REGISTRIES):
            return Source(Tag("build" if build == 9 else "dev", "27.03", build),
                          {"images": {"cowrie": entry}, "registries": registries})

        both = source(9, ENTRY)
        amd64 = source(10, dict(ENTRY, platforms=PLATFORMS[:1]))
        hub = source(11, ENTRY, REGISTRIES[:1])
        local = source(12, {"source_hash": ENTRY["source_hash"], "local_tag": "local"})
        sources = [local, both, amd64, hub]
        for platforms, registries, expected in ((PLATFORMS, REGISTRIES, both), (PLATFORMS[:1], REGISTRIES, amd64),
                                                (PLATFORMS, REGISTRIES[:1], hub)):
            self.assertEqual(find_source("cowrie", ENTRY["source_hash"], platforms, registries, sources),
                             (expected, expected.manifest["images"]["cowrie"]))
        self.assertIsNone(find_source("cowrie", "other", PLATFORMS, REGISTRIES, sources))
        self.assertEqual(newest_entry("cowrie", sources), (hub, ENTRY))
        self.assertIsNone(newest_entry("unknown", sources))
