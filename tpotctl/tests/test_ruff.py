"""ruff over every tracked Python file of the repository: no unused import or variable (F401, F841)."""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from typing import List

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFIG = os.path.join("release", "ruff.toml")


def python_files(root: str) -> List[str]:
    """The tracked `*.py` files that exist as regular files; a link is left out, its target is
    tracked on its own (tpotctl/nginx_passwd.py)."""
    out = subprocess.run(["git", "-C", root, "ls-files", "-z", "--", "*.py"], check=True,
                         capture_output=True, timeout=60).stdout
    found = []
    for name in out.decode("utf-8", "surrogateescape").split("\0"):
        path = os.path.join(root, name)
        if name and not os.path.islink(path) and os.path.isfile(path):
            found.append(name)
    return sorted(found)


@unittest.skipUnless(shutil.which("ruff"), "needs ruff")
class RuffTest(unittest.TestCase):
    def test_no_unused_imports_or_variables(self):
        files = python_files(REPO)
        self.assertTrue(files)
        r = subprocess.run(["ruff", "check", "--config", CONFIG, "--force-exclude", *files], cwd=REPO,
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
