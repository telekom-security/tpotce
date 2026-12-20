"""Dead shell functions: every `fu...` function defined in a tracked file must be called somewhere."""

from __future__ import annotations

import collections
import os
import re
import subprocess
import sys
import unittest
from typing import Dict, Iterator, List, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tpotctl import retired  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFINITION = re.compile(r"^\s*(?:function\s+)?(fu\w+)\s*\(\s*\)|^\s*function\s+(fu\w+)")
WORD = re.compile(r"(?<![A-Za-z0-9_])fu\w+")
COMMENT = re.compile(r"^\s*#")

# functions nobody calls on purpose, name -> reason
KEEP: Dict[str, str] = {}


def _texts(root: str) -> Iterator[Tuple[str, str]]:
    files = subprocess.run(["git", "-C", root, "ls-files", "-z"], check=True, timeout=60,
                           stdout=subprocess.PIPE).stdout.decode("utf-8", "surrogateescape").split("\0")
    for path in filter(None, files):
        text = retired._read(root, path)
        if text is not None:
            yield path, text


def _defined_name(line: str):
    match = DEFINITION.match(line)
    return match and (match.group(1) or match.group(2))


def defined(root: str) -> Dict[str, Tuple[str, int]]:
    """The shell functions of the tracked text files, name -> (path, line) of the first definition."""
    found: Dict[str, Tuple[str, int]] = {}
    for path, text in _texts(root):
        for number, line in enumerate(text.split("\n"), 1):
            name = _defined_name(line)
            if name:
                found.setdefault(name, (path, number))
    return found


def uncalled(root: str) -> List[str]:
    """The defined functions no tracked text file names outside a definition or a comment line;
    the files the retired list excepts (it names what is gone) do not count."""
    exceptions = retired.load(os.path.join(root, "release", "retired.json")).exceptions
    calls: collections.Counter = collections.Counter()
    for path, text in _texts(root):
        if retired._excepted(path, exceptions):
            continue
        for line in text.split("\n"):
            if COMMENT.match(line):
                continue
            words = collections.Counter(WORD.findall(line))
            name = _defined_name(line)
            if name:
                words[name] -= 1
            calls.update(+words)
    return sorted(name for name in defined(root) if not calls[name])


class DeadCodeTest(unittest.TestCase):
    def test_every_shell_function_is_called(self):
        # a function nobody calls: remove it, or add it to KEEP with the reason
        self.assertEqual([n for n in uncalled(REPO) if n not in KEEP], [])

    def test_keep_has_no_stale_entries(self):
        live = defined(REPO)
        self.assertEqual([n for n in KEEP if n not in live or n not in uncalled(REPO)], [])


if __name__ == "__main__":
    unittest.main()
