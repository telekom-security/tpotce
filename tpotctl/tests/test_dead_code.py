"""Dead shell functions: every `fu...` function defined in a tracked file must be called somewhere."""

from __future__ import annotations

import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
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
    for path in retired.tracked(root):
        text = retired._read(root, path)
        if text is not None:
            yield path, text


def _defined_name(line: str):
    match = DEFINITION.match(line)
    return match and (match.group(1) or match.group(2))


# The two sides read different files on purpose: `defined` takes a definition from every tracked text
# file, the ones the retired list excepts too (a function defined there must still be called), while
# `uncalled` counts no call in those files (they name what is gone) and none on a comment line.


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


class RulesTest(unittest.TestCase):
    """The rules of `uncalled` on a small tree of its own."""

    def tree(self, files: Dict[str, str], excepted: List[str] = ()) -> str:
        root = tempfile.mkdtemp(prefix="tpot-dead-code-")
        self.addCleanup(shutil.rmtree, root, True)
        files = dict(files, **{"release/retired.json": json.dumps({"except": list(excepted), "entries": []})})
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
            with open(os.path.join(root, name), "w", encoding="utf-8") as handle:
                handle.write(text)
        subprocess.run(["git", "init", "-q", root], check=True, timeout=30)
        subprocess.run(["git", "-C", root, "add", "--", *files], check=True, timeout=30)
        return root

    def test_a_called_function_is_not_reported(self):
        root = self.tree({"a.sh": "fuUSED () {\n  :\n}\nfuUSED\n", "b.sh": "function fuOTHER {\n  :\n}\n",
                          "c.py": 'subprocess.run(["bash", "-c", "fuOTHER"])\n'})
        self.assertEqual(uncalled(root), [])

    def test_a_function_never_called_is_reported(self):
        root = self.tree({"a.sh": "fuUSED () { :; }\nfuDEAD () { :; }\nfunction fuDEAD2 { :; }\nfuUSED\n"})
        self.assertEqual(uncalled(root), ["fuDEAD", "fuDEAD2"])

    def test_a_definition_or_a_comment_is_no_call(self):
        root = self.tree({"a.sh": "fuDEAD () { :; }\n# fuDEAD is called nowhere\n  # fuDEAD\n"})
        self.assertEqual(uncalled(root), ["fuDEAD"])

    def test_a_call_inside_its_own_definition_line_counts(self):
        root = self.tree({"a.sh": "fuSELF () { fuSELF; }\n"})
        self.assertEqual(uncalled(root), [])

    def test_a_name_inside_a_longer_word_is_no_call(self):
        root = self.tree({"a.sh": "fuDEAD () { :; }\nmyfuDEAD=1\n"})
        self.assertEqual(uncalled(root), ["fuDEAD"])

    def test_a_call_in_a_file_the_retired_list_excepts_does_not_count(self):
        files = {"a.sh": "fuGONE () { :; }\n", "CHANGELOG.md": "- removed fuGONE\n"}
        self.assertEqual(uncalled(self.tree(files)), [])
        self.assertEqual(uncalled(self.tree(files, excepted=["CHANGELOG.md"])), ["fuGONE"])

    def test_a_definition_in_an_excepted_file_still_counts(self):
        root = self.tree({"old.sh": "fuOLD () { :; }\n"}, excepted=["old.sh"])
        self.assertEqual(defined(root), {"fuOLD": ("old.sh", 1)})
        self.assertEqual(uncalled(root), ["fuOLD"])


class DeadCodeTest(unittest.TestCase):
    def test_every_shell_function_is_called(self):
        # a function nobody calls: remove it, or add it to KEEP with the reason
        self.assertEqual([n for n in uncalled(REPO) if n not in KEEP], [])

    def test_keep_has_no_stale_entries(self):
        live = defined(REPO)
        self.assertEqual([n for n in KEEP if n not in live or n not in uncalled(REPO)], [])


if __name__ == "__main__":
    unittest.main()
