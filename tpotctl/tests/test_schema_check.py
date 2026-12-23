"""The release schemas and the subset of JSON Schema used to check them."""

from __future__ import annotations

import copy
import json
import os
import unittest

from tpotctl.schema_check import SchemaError, load_schema, validate

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def read_json(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as handle:
        return json.load(handle)


def fixture(name):
    return read_json(f"tpotctl/tests/fixtures/manifests/{name}.json")


def changed(data, path, value):
    result = copy.deepcopy(data)
    target = result
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return result


class ValidateTest(unittest.TestCase):
    def test_types(self):
        self.assertEqual(validate(True, {"type": "integer"}), ["$: not integer"])
        self.assertEqual(validate(False, {"type": "number"}), ["$: not number"])
        self.assertEqual(validate(0.5, {"type": "number"}), [])
        self.assertEqual(validate(None, {"type": ["integer", "null"]}), [])
        self.assertEqual(validate("x", {"type": ["integer", "null"]}), ["$: not integer or null"])

    def test_objects(self):
        schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "string"}},
                  "additionalProperties": False}
        self.assertEqual(validate({"b": 1}, schema), ["$: missing a", "$.b: not allowed"])
        self.assertEqual(validate({"x": 1}, {"additionalProperties": {"type": "string"}}), ["$.x: not string"])

    def test_values(self):
        self.assertEqual(validate("ftp", {"enum": ["git", "url"]}), ['$: not one of ["git", "url"]'])
        self.assertEqual(validate(2, {"const": 1}), ["$: not 1"])
        self.assertEqual(validate("abc", {"pattern": "^[0-9]+$"}), ["$: does not match ^[0-9]+$"])
        self.assertEqual(validate("abc", {"pattern": "b"}), [])
        self.assertEqual(validate(0, {"minimum": 1}), ["$: below minimum 1"])
        self.assertEqual(validate([], {"minItems": 1}), ["$: fewer than 1 items"])
        self.assertEqual(validate([1, "x"], {"items": {"type": "integer"}}), ["$[1]: not integer"])

    def test_booleans_are_not_numbers_in_json_values(self):
        self.assertEqual(validate(True, {"const": 1}), ["$: not 1"])
        self.assertEqual(validate(0, {"enum": [False]}), ["$: not one of [false]"])
        self.assertEqual(validate({"a": [True]}, {"const": {"a": [1]}}), ['$: not {"a": [1]}'])

    def test_any_of_and_ref(self):
        schema = {"$defs": {"n": {"type": "integer"}}, "anyOf": [{"$ref": "#/$defs/n"}, {"type": "null"}]}
        self.assertEqual(validate(1, schema), [])
        self.assertEqual(validate(None, schema), [])
        self.assertEqual(validate("x", schema), ["$: matches none of anyOf"])

    def test_unknown_keyword(self):
        for schema in ({"format": "date"}, {"$ref": "other.json#/x"}, {"$ref": "#/$defs/unknown"},
                       {"anyOf": [{}, {"format": "date"}]}, {"$defs": {"unused": {"format": "date"}}},
                       {"properties": {"absent": {"format": "date"}}}, {"items": {"format": "date"}},
                       {"additionalProperties": {"format": "date"}}):
            with self.subTest(schema=schema), self.assertRaises(SchemaError):
                validate(1, schema)


class SchemasTest(unittest.TestCase):
    def test_the_examples_of_the_spec_validate(self):
        schema = load_schema(os.path.join(ROOT, "release/manifest.schema.json"))
        for name in ("testing", "stable", "dev", "build", "local", "url"):
            with self.subTest(name=name):
                self.assertEqual(validate(fixture(name), schema), [])

    def test_the_manifest_schema_refuses(self):
        schema = load_schema(os.path.join(ROOT, "release/manifest.schema.json"))
        testing = fixture("testing")
        cowrie = ("images", "cowrie")
        for path, value in (
            (("schema",), True),
            (("commit",), "4f1c2a9"),
            (("build",), 0),
            (("version",), "24.04.2"),
            (("origin",), "ftp"),
            (("built_at",), "2027-03-08 14:02:11"),
            (("extra",), 1),
            (("registries",), ["docker.io/x/y"]),
            (("repos", "map", "repo"), "https://github.com/fork/map"),
            (("repos", "map", "ref"), ""),
            (("promoted_from",), "dev/27.03-b12"),
            (("promoted_from",), "testing/27.13-b12"),
            (cowrie + ("local_tag",), "tpot-local/cowrie:27.03-dev.20270308T140211"),
            (cowrie + ("platforms",), []),
            (cowrie + ("digest",), "sha256:82ac"),
        ):
            with self.subTest(path=path, value=value):
                self.assertNotEqual(validate(changed(testing, path, value), schema), [])

    def test_build_and_repos_files_validate(self):
        for name in ("build", "repos"):
            data = f"release/{name}.json"
            if name == "repos" and not os.path.exists(os.path.join(ROOT, data)):
                continue
            with self.subTest(data=data):
                schema = load_schema(os.path.join(ROOT, f"release/{name}.schema.json"))
                self.assertEqual(validate(read_json(data), schema), [])

    def test_build_accepts_release_values_but_not_invalid_contracts(self):
        schema = load_schema(os.path.join(ROOT, "release/build.schema.json"))
        testing = fixture("testing")
        build = {key: testing[key] for key in read_json("release/build.json")}
        self.assertEqual(validate(build, schema), [])
        build["hive_accepts"] = [1, 0]
        build["requires"]["debian"] = []
        self.assertEqual(validate(build, schema), ["$.hive_accepts[1]: below minimum 1",
                                                  "$.requires.debian: fewer than 1 items"])

    def test_repos_requires_a_nonempty_ref(self):
        schema = load_schema(os.path.join(ROOT, "release/repos.schema.json"))
        repo = {"url": "https://github.com/telekom-security/t-pot-attack-map", "ref": "next",
                "main": "main", "services": ["map_web"], "files": ["docker/elk/map/Dockerfile"]}
        data = {"schema": 1, "repos": {"map": repo}}
        self.assertEqual(validate(data, schema), [])
        repo["ref"] = ""
        self.assertEqual(validate(data, schema), ["$.repos.map.ref: does not match ."])
