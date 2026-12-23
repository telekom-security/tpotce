"""Build manifests, their cross-field rules and signed Git tag messages."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tpotctl.release_git import BuildError, head
from tpotctl.release_manifest import NOTES, dumps, from_tag, from_tag_text, load_build, make, problems, templates
from tpotctl.release_sign import sign_tag
from tpotctl.tests import release_tree
from tpotctl.tests.test_schema_check import fixture

ROOT = str(release_tree.ROOT)
NOW = datetime(2027, 3, 8, 14, 2, 11, tzinfo=timezone.utc)
TESTING = fixture("testing")
PLAN = {
    "version": "27.03", "build": 12, "channel": "testing", "branch": "main",
    "commit": TESTING["commit"], "target": "git", "dirty": False, "tag": "testing/27.03-b12",
    "registries": TESTING["registries"], "repos": TESTING["repos"], "images": TESTING["images"],
}


class ManifestTest(unittest.TestCase):
    def test_a_plan_becomes_a_valid_manifest(self):
        hashes = {"compose/standard.yml": "sha256:" + "0" * 64}
        manifest = make(PLAN, load_build(ROOT), hashes, NOW)
        self.assertEqual(problems(manifest, ROOT), [])
        self.assertEqual((manifest["origin"], manifest["built_at"], manifest["notes"]),
                         ("git", "2027-03-08T14:02:11Z", NOTES))
        self.assertEqual(manifest["templates"], hashes)
        self.assertEqual(manifest["images"], fixture("testing")["images"])

    def test_release_settings_and_utc_time(self):
        build = {key: TESTING[key] for key in load_build(ROOT)}
        now = datetime(2027, 3, 8, 16, 2, 11, 123, tzinfo=timezone(timedelta(hours=2)))
        self.assertEqual(make(PLAN, build, TESTING["templates"], now), fixture("testing"))

    def test_all_manifest_examples_pass(self):
        for name in ("dev", "build", "testing", "stable", "url", "local"):
            with self.subTest(name=name):
                self.assertEqual(problems(fixture(name), ROOT), [])

    def test_cross_rules(self):
        for change, field in (
            ({"build": None}, "build"),
            ({"origin": "url", "channel": None}, "build"),
            ({"origin": "url", "build": None}, "channel"),
            ({"origin": "local", "build": None, "channel": "dev"}, "channel"),
            ({"branch": "feat/test"}, "channel"),
            ({"dirty": True}, "dirty"),
            ({"images": fixture("local")["images"]}, "fluentbit"),
            ({"repos": {"map": dict(TESTING["repos"]["map"], local=True)}}, "map"),
        ):
            with self.subTest(change=change):
                errors = problems(dict(TESTING, **change), ROOT)
                self.assertTrue(any(field in error for error in errors), errors)

    def test_built_in_cannot_be_newer_than_the_build(self):
        for label in ("27.03-b13", "27.03-b100", "27.04-b1"):
            with self.subTest(label=label):
                manifest = fixture("testing")
                manifest["images"]["cowrie"]["built_in"] = label
                errors = problems(manifest, ROOT)
                self.assertTrue(any("cowrie" in p and "built_in" in p for p in errors), errors)

    def test_schema_errors_stop_the_cross_checks(self):
        errors = problems(dict(TESTING, images=None, dirty=True), ROOT)
        self.assertEqual(errors, ["$.images: not object"])

    def test_round_trip_through_a_signed_tag(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            tree = release_tree.make_tree(tmp, version="27.03", branch="main")
            with patch.dict(os.environ, tree.env, clear=True):
                key, _ = release_tree.make_key(tree.home)
                commit = head(tree.root)[1]
                for number in (12, 13):
                    name = f"testing/27.03-b{number}"
                    manifest = dict(TESTING, commit=commit, build=number)
                    text = dumps(manifest)
                    if number == 13:
                        text = text.replace("\n", "\n\n")
                    sign_tag(tree.root, name, commit, text, key)
                    self.assertEqual(from_tag(tree.root, name), manifest)

    def test_signature_marker_inside_a_note_is_not_a_signature(self):
        note = {"promote_note": "see -----BEGIN SSH SIGNATURE-----"}
        text = "tag stable/27.03-b12\n\n" + dumps(note)
        self.assertEqual(from_tag_text(text), note)

    def test_dumps_sorts_and_terminates_the_message(self):
        self.assertEqual(dumps({"version": "27.03", "build": 12}),
                         '{\n  "build": 12,\n  "version": "27.03"\n}\n')

    def test_templates_cover_every_compose_file(self):
        expected = ["compose/" + name for name in os.listdir(Path(ROOT, "compose")) if name.endswith(".yml")]
        self.assertEqual(sorted(templates(ROOT)), sorted(expected))

    def test_templates_hash_the_file_bytes(self):
        with tempfile.TemporaryDirectory(dir=".") as root:
            Path(root, "compose").mkdir()
            Path(root, "compose/test.yml").write_bytes(b"\xff")
            self.assertEqual(templates(root), {
                "compose/test.yml": "sha256:a8100ae6aa1940d0b663bb31cd466142ebbdbd5187131b92d93818987832eb89",
            })

    def test_a_broken_build_json_is_rc_2(self):
        with tempfile.TemporaryDirectory(dir=".") as root:
            Path(root, "release").mkdir()
            schema = "release/build.schema.json"
            shutil.copyfile(Path(ROOT, schema), Path(root, schema))
            invalid = json.dumps(dict(load_build(ROOT), opensearch=3))
            for content in (None, "{", invalid):
                with self.subTest(content=content):
                    if content is not None:
                        Path(root, "release/build.json").write_text(content, encoding="utf-8")
                    with self.assertRaisesRegex(BuildError, r"^release/build\.json: ") as caught:
                        load_build(root)
                    self.assertEqual(caught.exception.rc, 2)
                    if content == invalid:
                        self.assertIn("opensearch", caught.exception.message)
