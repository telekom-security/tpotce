"""Read a build context's ignore file like BuildKit (moby/patternmatcher), for the builder's checks.

Only what this reader decides exactly as Docker does is used: a file it might read differently is left out.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path
from typing import List, Optional, Pattern, Tuple

Patterns = List[Tuple[bool, Pattern[str]]]


def ignore_file(context_dir: str, dockerfile: str) -> Optional[str]:
    """The ignore file BuildKit takes, relative to the context: `<dockerfile>.dockerignore`, else `.dockerignore`."""
    for name in (dockerfile + ".dockerignore", ".dockerignore"):
        path = Path(context_dir, name)
        if path.is_symlink() or path.exists():
            return name
    return None


def load(context_dir: str, dockerfile: str) -> Optional[Patterns]:
    """The patterns of the context's ignore file; None without a file it reads safely.

    A link, a pattern this reader does not understand (classes, escapes, `^`) or an exclusion after an exception
    (BuildKit decides those per folder level) leaves out the whole file, so a check that uses it stays as strict
    as without one.
    """
    name = ignore_file(context_dir, dockerfile)
    if name is None:
        return None
    path = Path(context_dir, name)
    if path.is_symlink() or not path.is_file():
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
        elif any(earlier for earlier, _ in patterns):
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
    if re.search(r"[\[\]\\^]", pattern):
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
    """Whether Docker leaves out `path` (relative to the context, with /): the last matching pattern decides.

    A name with a newline counts as sent: Go's shortcuts for a leading or trailing ** match it, Python's .* not.
    """
    if "\n" in path:
        return False
    parts = path.split("/")
    parents = ["/".join(parts[:end]) for end in range(1, len(parts))]
    matched = False
    for exception, regex in patterns:
        if exception != matched:
            continue
        if regex.fullmatch(path) or any(regex.fullmatch(parent) for parent in parents):
            matched = not exception
    return matched
