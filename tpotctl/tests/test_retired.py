"""The retired list: what T-Pot no longer has must not come back into the repository."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tpotctl import retired  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VALID = {"id": "t", "kind": "term", "pattern": "x", "tp": "1A", "state": "done", "why": "test", "except": []}


class RetiredTest(unittest.TestCase):
    def folder(self) -> str:
        path = tempfile.mkdtemp(prefix="tpot-retired-")
        self.addCleanup(shutil.rmtree, path, True)
        return path

    def write(self, repo, name, text):
        path = os.path.join(repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(text.encode() if isinstance(text, str) else text)

    def repo(self, files, tracked=True) -> str:
        repo = self.folder()
        subprocess.run(["git", "init", "-q", repo], check=True, timeout=30)
        for name, text in files.items():
            self.write(repo, name, text)
        if tracked and files:
            subprocess.run(["git", "-C", repo, "add", "--", *files], check=True, timeout=30)
        return repo

    def rules(self, glob_except=(), own_except=(), **entry) -> retired.Retired:
        values = dict(id="t", kind="term", pattern="x", tp="1A", state="done", why="test")
        values.update(entry)
        return retired.Retired(tuple(glob_except), (retired.Entry(exceptions=tuple(own_except), **values),))

    def found(self, repo, **kw):
        return [(v.path, v.line) for v in retired.violations(repo, self.rules(**kw))]

    def file_with(self, broken) -> str:
        if broken == "duplicate id":
            entries = [dict(VALID), dict(VALID)]
        else:
            entries = [dict(VALID, **broken)]
        path = os.path.join(self.folder(), "retired.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"except": [], "entries": entries}, handle)
        return path

    def test_function_kind_matches_whole_names(self):
        repo = self.repo({"a.sh": "fuOLD_X\nfuOLD_XY\nmyfuOLD_X\n"})
        self.assertEqual(self.found(repo, kind="function", pattern="fuOLD_X"), [("a.sh", 1)])

    def test_key_kind_matches_whole_names(self):
        repo = self.repo({"b.py": "DEBIAN_12_RELEASES\nMY_DEBIAN_12_RELEASES\n"})
        self.assertEqual(self.found(repo, kind="key", pattern="DEBIAN_12_RELEASES"), [("b.py", 1)])

    def test_term_kind_matches_as_written(self):
        repo = self.repo({"c.md": "update.sh --elastic-step\n"})
        self.assertEqual(self.found(repo, kind="term", pattern="elastic-step"), [("c.md", 1)])

    def test_path_kind_reports_line_0(self):
        repo = self.repo({"old/x.py": "", "new/x.py": ""})
        self.assertEqual(self.found(repo, kind="path", pattern="^old/"), [("old/x.py", 0)])

    def test_open_entries_are_not_reported(self):
        repo = self.repo({"a.sh": "fuOLD_X\n"})
        self.assertEqual(self.found(repo, kind="function", pattern="fuOLD_X", state="open"), [])

    def test_global_and_own_exceptions(self):
        repo = self.repo({"docs/a.md": "fuOLD_X\n", "b.sh": "fuOLD_X\n", "c.sh": "fuOLD_X\n"})
        self.assertEqual(self.found(repo, kind="function", pattern="fuOLD_X",
                                    glob_except=["docs/*"], own_except=["b.sh"]), [("c.sh", 1)])

    def test_binary_and_non_utf8_files_are_skipped(self):
        repo = self.repo({"bin.dat": b"\0fuOLD_X\n", "latin.txt": b"\xfffuOLD_X\n", "ok.sh": "fuOLD_X\n"})
        self.assertEqual(self.found(repo, kind="function", pattern="fuOLD_X"), [("ok.sh", 1)])

    def test_untracked_files_are_ignored(self):
        repo = self.repo({"a.sh": "x\n"})
        self.write(repo, "new.sh", "fuOLD_X\n")
        self.assertEqual(self.found(repo, kind="function", pattern="fuOLD_X"), [])

    def test_load_refuses(self):
        for broken in ({"kind": "file"}, {"state": "gone"}, {"pattern": "("}, {"why": ""}, {"tp": ""}, "duplicate id",
                       {"kind": "function", "pattern": "a)|(?:b"}, {"excpet": []}, {"except": "b.sh"}, {"except": [1]}):
            with self.subTest(broken=broken):
                with self.assertRaises(ValueError):
                    retired.load(self.file_with(broken))

    def test_links_are_skipped(self):
        repo = self.repo({"a.sh": "fuOLD_X\n"})
        os.symlink("a.sh", os.path.join(repo, "link.sh"))
        subprocess.run(["git", "-C", repo, "add", "link.sh"], check=True, timeout=30)
        self.assertEqual(self.found(repo, kind="function", pattern="fuOLD_X"), [("a.sh", 1)])

    def test_main_reports_a_broken_list_in_one_line(self):
        err = io.StringIO()
        with mock.patch.object(retired, "RETIRED", self.file_with({"kind": "file"})), \
                contextlib.redirect_stderr(err):
            self.assertEqual(retired.main([]), 2)
        self.assertEqual(len(err.getvalue().splitlines()), 1, err.getvalue())
        self.assertTrue(err.getvalue().startswith("python3 -m tpotctl.retired: "), err.getvalue())

    def test_open_entries_by_subproject(self):
        def entry(name, tp, state="open"):
            return retired.Entry(name, "term", "x", tp, state, "test", ())
        rules = retired.Retired((), (entry("a", "1A"), entry("b", "1B"), entry("c", "12"),
                                     entry("d", "2"), entry("e", "1A", "done")))
        ids = lambda tp=None: [e.id for e in retired.open_entries(rules, tp)]  # noqa: E731
        self.assertEqual(ids(), ["a", "b", "c", "d"])
        self.assertEqual(ids("1"), ["a", "b"])
        self.assertEqual(ids("1A"), ["a"])
        self.assertEqual(ids("2"), ["d"])

    def test_main_reports_findings_and_open_entries(self):
        repo = self.repo({"a.sh": "fuOLD_X\n"})
        path = os.path.join(self.folder(), "retired.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"except": [], "entries": [
                dict(VALID, id="gone", kind="function", pattern="fuOLD_X"),
                dict(VALID, id="later", pattern="y", tp="2", state="open")]}, handle)
        with mock.patch.object(retired, "ROOT", repo), mock.patch.object(retired, "RETIRED", path):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(retired.main([]), 1)
            self.assertEqual(out.getvalue(), "a.sh:1: gone\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(retired.main(["--open"]), 0)
            self.assertEqual(out.getvalue(), "later (tp 2): y\n")


class RepoTest(unittest.TestCase):
    def test_no_retired_thing_is_back(self):
        found = retired.violations(REPO, retired.load())
        self.assertEqual(found, [], "\n".join("%s:%d: %s" % v for v in found))

    def test_definition_files_are_excepted(self):
        rules = retired.load()
        every = rules._replace(entries=tuple(e._replace(state="done") for e in rules.entries))
        paths = {v.path for v in retired.violations(REPO, every)}
        self.assertFalse(paths & {"release/retired.json", "tpotctl/tests/test_retired.py"})


if __name__ == "__main__":
    unittest.main()
