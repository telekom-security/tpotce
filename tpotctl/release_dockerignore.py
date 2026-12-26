"""Read a build context's ignore file the way BuildKit does (moby/patternmatcher), for the builder's checks."""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from typing import List, Optional, Pattern, Tuple

Patterns = List[Tuple[bool, Pattern[str]]]


def load(context_dir: str, dockerfile: str) -> Optional[Patterns]:
    """The patterns of `<dockerfile>.dockerignore`, else `.dockerignore`; None without a file it reads safely.

    A pattern this reader does not understand (classes, escapes) leaves out the whole file, so a check that
    uses it stays as strict as without one.
    """
    for name in (dockerfile + ".dockerignore", ".dockerignore"):
        path = Path(context_dir, name)
        if path.is_file():
            break
    else:
        return None
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    patterns: Patterns = []
    for number, line in enumerate(text.split("\n")):
        line = line[:-1] if line.endswith("\r") else line
        if number == 0 and line.startswith("\ufeff"):
            line = line[1:]
        if line.startswith("#"):
            continue
        line = line.strip()
        if not line:
            continue
        exception = line.startswith("!")
        if exception:
            line = line[1:].strip()
            if not line:
                return None
        line = posixpath.normpath(line)
        if line.startswith("//"):
            line = "/" + line.lstrip("/")
        if len(line) > 1 and line.startswith("/"):
            line = line[1:]
        regex = _compile(line)
        if regex is None:
            return None
        patterns.append((exception, regex))
    return patterns


def _compile(pattern: str) -> Optional[Pattern[str]]:
    if re.search(r"[\[\]\\]", pattern):
        return None
    if pattern.startswith("**") and len(pattern) > 2 and pattern[2] != "/" and not re.search(r"[*?]", pattern[2:]):
        # patternmatcher's suffix match: a leading ** without a slash is any prefix
        return re.compile(".*" + re.escape(pattern[2:]))
    regex = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            i += 3 if pattern.startswith("**/", i) else 2
            regex.append(".*" if i >= len(pattern) else "(.*/)?")
            continue
        char = pattern[i]
        regex.append("[^/]*" if char == "*" else "[^/]" if char == "?" else re.escape(char))
        i += 1
    return re.compile("".join(regex))


def excluded(patterns: Patterns, path: str) -> bool:
    """Whether Docker leaves out `path` (relative to the context, with /): the last matching pattern decides."""
    parts = path.split("/")
    parents = ["/".join(parts[:end]) for end in range(1, len(parts))]
    matched = False
    for exception, regex in patterns:
        if exception != matched:
            continue
        if regex.fullmatch(path) or any(regex.fullmatch(parent) for parent in parents):
            matched = not exception
    return matched
