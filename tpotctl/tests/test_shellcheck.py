"""shellcheck over every shell script of the repository: no warning beyond PENDING, and PENDING
names only files the retired list is about to remove."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from typing import Dict, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tpotctl import retired  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SHELLS = ("sh", "bash", "dash")
ARGS = ("-x", "-P", "SCRIPTDIR", "-S", "warning", "-f", "json1")

# path -> warnings still allowed there; only files of an open `path` entry of the retired list
PENDING: Dict[str, int] = {}


def interpreter(line: str) -> str:
    """The interpreter of a `#!` line: basename of its first word, for `env` the first word after it
    that is no option; empty when the line is no shebang."""
    if not line.startswith("#!"):
        return ""
    words = line[2:].split()
    if not words:
        return ""
    name = os.path.basename(words[0])
    if name == "env":
        rest = [word for word in words[1:] if not word.startswith("-")]
        return os.path.basename(rest[0]) if rest else ""
    return name


def first_line(path: str) -> str:
    with open(path, "rb") as handle:
        return handle.readline(256).decode("utf-8", "replace").strip()


def scripts(root: str) -> List[str]:
    found = []
    for name in retired.tracked(root):
        path = os.path.join(root, name)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        if name.endswith(".sh") or interpreter(first_line(path)) in SHELLS:
            found.append(name)
    return sorted(found)


def warnings_by_file(root: str) -> Dict[str, int]:
    names = scripts(root)
    run = subprocess.run(["shellcheck", *ARGS, *names], cwd=root, capture_output=True, text=True, timeout=600)
    if run.returncode not in (0, 1):
        raise AssertionError("shellcheck rc %d: %s" % (run.returncode, run.stderr.strip()))
    try:
        comments = json.loads(run.stdout)["comments"]
    except (ValueError, KeyError, TypeError) as error:
        raise AssertionError("shellcheck gave no JSON (%s): %s" % (error, run.stderr.strip())) from None
    listed = set(names)
    counts: Dict[str, int] = {}
    for comment in comments:
        if comment["file"] in listed:
            counts[comment["file"]] = counts.get(comment["file"], 0) + 1
    return counts


class ScriptsTest(unittest.TestCase):
    def test_interpreter_is_parsed_not_searched(self):
        self.assertEqual(interpreter("#!/bin/bash"), "bash")
        self.assertEqual(interpreter("#!/usr/bin/env -S bash -e"), "bash")
        self.assertEqual(interpreter("#!/usr/bin/env python3"), "python3")
        self.assertEqual(interpreter("#!/usr/bin/fish"), "fish")
        self.assertEqual(interpreter("# bash"), "")

    def test_scripts_without_suffix_and_no_links(self):
        names = scripts(REPO)
        self.assertIn("installer/install/auto-updates/tpot-auto-updates", names)
        self.assertIn("update.sh", names)

    def test_a_tracked_link_to_a_script_is_left_out(self):
        root = tempfile.mkdtemp(prefix="tpot-shellcheck-")
        self.addCleanup(shutil.rmtree, root, True)
        for name, text in (("a.sh", "echo a\n"), ("tool", "#!/usr/bin/env bash\necho b\n"), ("notes.txt", "c\n")):
            with open(os.path.join(root, name), "w", encoding="utf-8") as handle:
                handle.write(text)
        os.symlink("a.sh", os.path.join(root, "link.sh"))
        os.symlink("tool", os.path.join(root, "link-tool"))
        subprocess.run(["git", "init", "-q", root], check=True, timeout=30)
        subprocess.run(["git", "-C", root, "add", "--", "."], check=True, timeout=30)
        self.assertEqual(scripts(root), ["a.sh", "tool"])


@unittest.skipUnless(shutil.which("shellcheck"), "needs shellcheck")
class ShellcheckTest(unittest.TestCase):
    maxDiff = None
    counts: Dict[str, int] = {}

    @classmethod
    def setUpClass(cls):
        cls.counts = warnings_by_file(REPO)

    def test_no_warnings_beyond_pending(self):
        over = {p: n for p, n in self.counts.items() if n > PENDING.get(p, 0)}
        self.assertEqual(over, {})

    def test_pending_has_no_stale_entries(self):
        self.assertEqual({p: n for p, n in PENDING.items() if self.counts.get(p, 0) != n}, {})

    def test_pending_names_only_retired_files(self):
        paths = [e for e in retired.open_entries(retired.load()) if e.kind == "path"]
        self.assertEqual([p for p in PENDING if not any(re.search(e.pattern, p) for e in paths)], [])


if __name__ == "__main__":
    unittest.main()
