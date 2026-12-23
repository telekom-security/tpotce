"""The retired list: what T-Pot no longer has (`release/retired.json`) and the guard that finds it
still in the tracked files of a checkout.

An entry is `open` while its removal is still to come and `done` once it is gone; only `done`
entries are looked for. Kinds: `path` (a regex on the path, line 0), `function` and `key` (a
regex matched as a whole name), `term` (a regex as written). Standard library only.

    python3 -m tpotctl.retired              every finding as `path:line: id`, exit 1 if any,
                                            exit 2 if the list or the checkout cannot be read
    python3 -m tpotctl.retired --open       the open entries, `id (tp N): pattern`
    python3 -m tpotctl.retired --open --tp 1
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import stat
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


def _regex(entry: Entry) -> "re.Pattern[str]":
    # MULTILINE: a match in a line is then also one in the whole text, which is searched first;
    # an escape \n, \t or \r of a string ends a name too ("a\nfuOLD" names fuOLD)
    if entry.kind in ("function", "key"):
        return re.compile(r"(?:(?<!%s)|(?<=\\[ntr]))(?:%s)(?!%s)" % (NAME, entry.pattern, NAME), re.MULTILINE)
    return re.compile(entry.pattern, re.MULTILINE)


FIELDS = ("id", "kind", "pattern", "tp", "state", "why")
TOP = ("except", "entries")


def load(path: str = RETIRED) -> Retired:
    with open(path, encoding="utf-8") as handle:
        try:
            data = json.load(handle)
        except ValueError as error:
            raise ValueError("%s: %s" % (path, error)) from None
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise ValueError("%s: needs an object with a list `entries`" % path)
    unknown = sorted(set(data) - set(TOP))
    if unknown:
        raise ValueError("%s: unknown keys %s" % (path, ", ".join(unknown)))
    entries, seen = [], set()
    for number, raw in enumerate(data["entries"]):
        if not isinstance(raw, dict):
            raise ValueError("%s: entry %d: must be an object" % (path, number))
        where = "%s: entry %d (%s)" % (path, number, raw.get("id"))
        unknown = sorted(set(raw) - set(FIELDS) - {"except"})
        if unknown:
            raise ValueError("%s: unknown keys %s" % (where, ", ".join(unknown)))
        entry = Entry(*(_text(raw.get(key), "%s: %s" % (where, key)) for key in FIELDS),
                      exceptions=_globs(raw.get("except"), where + ": except"))
        if entry.id in seen:
            raise ValueError("%s: duplicate id" % where)
        seen.add(entry.id)
        if entry.kind not in KINDS:
            raise ValueError("%s: kind %r is none of %s" % (where, entry.kind, ", ".join(KINDS)))
        if entry.state not in STATES:
            raise ValueError("%s: state %r is none of %s" % (where, entry.state, ", ".join(STATES)))
        try:
            re.compile(entry.pattern)   # on its own: `a)|(?:b` only balances inside the name boundaries
            _regex(entry)
        except re.error as error:
            raise ValueError("%s: pattern %r: %s" % (where, entry.pattern, error)) from None
        entries.append(entry)
    return Retired(_globs(data.get("except"), path + ": except"), tuple(entries))


def _excepted(path: str, globs) -> bool:
    return any(fnmatch.fnmatchcase(path, glob) for glob in globs)


def tracked(root: str, *pathspecs: str) -> List[str]:
    """The tracked files of the checkout root (`git ls-files -z`), relative paths; a name that is no
    UTF-8 keeps its bytes as surrogates. CalledProcessError (with git's stderr) if git fails."""
    out = subprocess.run(["git", "-C", root, "ls-files", "-z", "--", *pathspecs], check=True, timeout=60,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
    return [name for name in out.decode("utf-8", "surrogateescape").split("\0") if name]


def printable(path: str) -> str:
    """A path of tracked() for a terminal: the bytes of a non-UTF-8 name as \\xNN."""
    return path.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")


def _read(root: str, path: str) -> Optional[str]:
    full = os.path.join(root, path)
    # only a regular file is read: a link is git's own entry, its tracked target is read under its
    # own path; a folder is a submodule, a missing file one deleted but not yet committed; a FIFO,
    # socket or device would block or never end
    try:
        if not stat.S_ISREG(os.lstat(full).st_mode):
            return None
    except (FileNotFoundError, NotADirectoryError):
        return None
    with open(full, "rb") as handle:
        data = handle.read()
    if b"\0" in data[:PROBE]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def violations(root: str, retired: Retired) -> List[Violation]:
    rules = [(entry, _regex(entry)) for entry in retired.entries if entry.state == "done"]
    found = []
    for path in tracked(root):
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
    try:
        rules = load(RETIRED)
        if args.open or args.tp is not None:
            for entry in open_entries(rules, args.tp):
                print("%s (tp %s): %s" % (entry.id, entry.tp, entry.pattern))
            return 0
        found = violations(ROOT, rules)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        why = getattr(error, "stderr", None)
        why = why.decode("utf-8", "replace").strip().splitlines()[-1:] if isinstance(why, bytes) else []
        print("%s: %s" % (parser.prog, " ".join([str(error)] + why)), file=sys.stderr)
        return 2
    for violation in found:
        print("%s:%d: %s" % (printable(violation.path), violation.line, violation.id))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
