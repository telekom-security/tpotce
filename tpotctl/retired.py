"""The retired list: what T-Pot no longer has (`release/retired.json`) and the guard that finds it
still in the tracked files of a checkout.

An entry is `open` while its removal is still to come and `done` once it is gone; only `done`
entries are looked for. Kinds: `path` (a regex on the path, line 0), `function` and `key` (a
regex matched as a whole name), `term` (a regex as written). Standard library only.

    python3 -m tpotctl.retired              every finding as `path:line: id`, exit 1 if any
    python3 -m tpotctl.retired --open       the open entries, `id (tp N): pattern`
    python3 -m tpotctl.retired --open --tp 1
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from typing import List, NamedTuple, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RETIRED = os.path.join(ROOT, "release", "retired.json")
KINDS = ("path", "function", "key", "term")
STATES = ("open", "done")
PROBE = 8192
NAME = "[A-Za-z0-9_]"


class Entry(NamedTuple):
    id: str
    kind: str
    pattern: str
    tp: str
    state: str
    why: str
    exceptions: Tuple[str, ...]


class Retired(NamedTuple):
    exceptions: Tuple[str, ...]
    entries: Tuple[Entry, ...]


class Violation(NamedTuple):
    path: str
    line: int
    id: str


def _text(value, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("%s: must be a non-empty string" % where)
    return value


def _globs(value, where: str) -> Tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError("%s: must be a list of globs" % where)
    return tuple(_text(glob, where) for glob in value)


def regex(entry: Entry) -> "re.Pattern[str]":
    # MULTILINE: a match in a line is then also one in the whole text, which is searched first
    if entry.kind in ("function", "key"):
        return re.compile("(?<!%s)(?:%s)(?!%s)" % (NAME, entry.pattern, NAME), re.MULTILINE)
    return re.compile(entry.pattern, re.MULTILINE)


def load(path: str = RETIRED) -> Retired:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise ValueError("%s: needs an object with a list `entries`" % path)
    entries, seen = [], set()
    for number, raw in enumerate(data["entries"]):
        where = "%s: entry %d" % (path, number)
        if not isinstance(raw, dict):
            raise ValueError("%s: must be an object" % where)
        entry = Entry(*(_text(raw.get(key), "%s: %s" % (where, key))
                        for key in ("id", "kind", "pattern", "tp", "state", "why")),
                      exceptions=_globs(raw.get("except"), where + ": except"))
        if entry.id in seen:
            raise ValueError("%s: duplicate id %r" % (where, entry.id))
        seen.add(entry.id)
        if entry.kind not in KINDS:
            raise ValueError("%s: kind %r is none of %s" % (where, entry.kind, ", ".join(KINDS)))
        if entry.state not in STATES:
            raise ValueError("%s: state %r is none of %s" % (where, entry.state, ", ".join(STATES)))
        try:
            regex(entry)
        except re.error as error:
            raise ValueError("%s: pattern %r: %s" % (where, entry.pattern, error)) from None
        entries.append(entry)
    return Retired(_globs(data.get("except"), path + ": except"), tuple(entries))


def _excepted(path: str, globs) -> bool:
    return any(fnmatch.fnmatchcase(path, glob) for glob in globs)


def _read(root: str, path: str) -> Optional[str]:
    try:
        with open(os.path.join(root, path), "rb") as handle:
            data = handle.read()
    except (IsADirectoryError, FileNotFoundError):
        return None   # a submodule, or tracked but deleted
    if b"\0" in data[:PROBE]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def violations(root: str, retired: Retired) -> List[Violation]:
    files = subprocess.run(["git", "-C", root, "ls-files", "-z"], check=True, timeout=60,
                           stdout=subprocess.PIPE).stdout.decode("utf-8", "surrogateescape").split("\0")
    rules = [(entry, regex(entry)) for entry in retired.entries if entry.state == "done"]
    found = []
    for path in filter(None, files):
        if _excepted(path, retired.exceptions):
            continue
        active = [(entry, rx) for entry, rx in rules if not _excepted(path, entry.exceptions)]
        found += [Violation(path, 0, entry.id) for entry, rx in active
                  if entry.kind == "path" and rx.search(path)]
        lines = [(entry, rx) for entry, rx in active if entry.kind != "path"]
        if not lines:
            continue
        text = _read(root, path)
        if text is None:
            continue
        lines = [(entry, rx) for entry, rx in lines if rx.search(text)]
        for number, line in enumerate(text.split("\n"), 1):
            found += [Violation(path, number, entry.id) for entry, rx in lines if rx.search(line)]
    return found


def open_entries(retired: Retired, tp: Optional[str] = None) -> List[Entry]:
    """The open entries; `tp` "1" also takes those of "1A" and "1B", "1A" only its own."""
    return [entry for entry in retired.entries if entry.state == "open"
            and (tp is None or entry.tp == tp or re.fullmatch(re.escape(tp) + "[A-Z]", entry.tp))]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m tpotctl.retired",
                                     description="Find what T-Pot retired in the tracked files.")
    parser.add_argument("--open", action="store_true", help="list the open entries instead")
    parser.add_argument("--tp", metavar="N", help="only the open entries of this subproject")
    args = parser.parse_args(argv)
    rules = load(RETIRED)
    if args.open or args.tp:
        for entry in open_entries(rules, args.tp):
            print("%s (tp %s): %s" % (entry.id, entry.tp, entry.pattern))
        return 0
    found = violations(ROOT, rules)
    for violation in found:
        print("%s:%d: %s" % violation)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
