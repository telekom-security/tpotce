"""Check release files against the small subset of JSON Schema used by T-Pot.

Unsupported schema keywords are errors even where the instance never visits
the corresponding branch. References are local to the root schema's $defs.
"""

from __future__ import annotations

import json
import re
from typing import List


class SchemaError(Exception):
    """A schema uses a feature the checker does not understand."""


def load_schema(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


TYPES = {
    "object": (dict,), "array": (list,), "string": (str,), "null": (type(None),),
    "boolean": (bool,), "integer": (int,), "number": (int, float),
}
LEAF_KEYS = {"$schema", "$id", "title", "description", "required", "enum", "const",
             "pattern", "minimum", "minItems"}


def _types(schema: dict) -> List[str]:
    names = schema.get("type", [])
    return [names] if isinstance(names, str) else names


def _resolve(ref: str, definitions: dict) -> dict:
    match = re.fullmatch(r"#/\$defs/([^/]+)", ref)
    if not match or match[1] not in definitions:
        raise SchemaError(f"Unsupported or missing $ref: {ref}")
    return definitions[match[1]]


def _check_schema(schema: dict, definitions: dict) -> None:
    for key, value in schema.items():
        if key in ("properties", "$defs"):
            for child in value.values():
                _check_schema(child, definitions)
        elif key == "anyOf":
            for child in value:
                _check_schema(child, definitions)
        elif key in ("items", "additionalProperties"):
            if key == "items" or not isinstance(value, bool):
                _check_schema(value, definitions)
        elif key == "$ref":
            _resolve(value, definitions)
        elif key == "type":
            for name in _types(schema):
                if name not in TYPES:
                    raise SchemaError(f"Unknown type: {name}")
        elif key not in LEAF_KEYS:
            raise SchemaError(f"Unknown keyword: {key}")


def _equal(value, expected) -> bool:
    """JSON booleans are distinct from numbers, including inside arrays and objects."""
    if isinstance(value, list) and isinstance(expected, list):
        return len(value) == len(expected) and all(_equal(a, b) for a, b in zip(value, expected))
    if isinstance(value, dict) and isinstance(expected, dict):
        return value.keys() == expected.keys() and all(_equal(value[k], expected[k]) for k in value)
    return isinstance(value, bool) == isinstance(expected, bool) and value == expected


def _validate(value, schema: dict, definitions: dict, path: str) -> List[str]:
    names = _types(schema)
    if names and not any(type(value) in TYPES[name] for name in names):
        return [f"{path}: not {' or '.join(names)}"]

    errors = []
    if "$ref" in schema:
        errors.extend(_validate(value, _resolve(schema["$ref"], definitions), definitions, path))
    if "enum" in schema and not any(_equal(value, item) for item in schema["enum"]):
        errors.append(f"{path}: not one of {json.dumps(schema['enum'])}")
    if "const" in schema and not _equal(value, schema["const"]):
        errors.append(f"{path}: not {json.dumps(schema['const'])}")
    if isinstance(value, str) and "pattern" in schema and not re.search(schema["pattern"], value):
        errors.append(f"{path}: does not match {schema['pattern']}")
    if type(value) in TYPES["number"] and "minimum" in schema and value < schema["minimum"]:
        errors.append(f"{path}: below minimum {schema['minimum']}")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing {key}")
        properties = schema.get("properties", {})
        additional = schema.get("additionalProperties", True)
        for key, item in value.items():
            rule = properties.get(key, additional)
            if rule is False:
                errors.append(f"{path}.{key}: not allowed")
            elif rule is not True:
                errors.extend(_validate(item, rule, definitions, f"{path}.{key}"))
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer than {schema['minItems']} items")
        if "items" in schema:
            for index, item in enumerate(value):
                errors.extend(_validate(item, schema["items"], definitions, f"{path}[{index}]"))
    if "anyOf" in schema and all(_validate(value, rule, definitions, path) for rule in schema["anyOf"]):
        errors.append(f"{path}: matches none of anyOf")
    return errors


def validate(instance, schema: dict) -> List[str]:
    """Return errors in check order, each prefixed with its path from $."""
    definitions = schema.get("$defs", {})
    _check_schema(schema, definitions)
    return _validate(instance, schema, definitions, "$")
