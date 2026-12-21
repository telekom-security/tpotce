"""ruff over every tracked Python file of the repository: no unused import or variable (F401, F841)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import unittest
from typing import List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tpotctl import retired  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONFIG = os.path.join("release", "ruff.toml")
REQUIREMENTS = os.path.join(REPO, "release", "ci-requirements.txt")


def python_files(root: str) -> List[str]:
    """The tracked `*.py` files that exist as regular files; a link is left out, as its target is
    tracked (and checked) under its own path."""
    found = []
    for name in retired.tracked(root, "*.py"):
        path = os.path.join(root, name)
        if not os.path.islink(path) and os.path.isfile(path):
            found.append(name)
    return sorted(found)


def pinned_ruff() -> str:
    """The version of ruff in release/ci-requirements.txt (what release/ci.sh installs)."""
    with open(REQUIREMENTS, encoding="utf-8") as handle:
        return re.search(r"^ruff==(\S+)", handle.read(), re.M).group(1)


def ruff_version() -> Optional[str]:
    """The version of the ruff on PATH, None when it does not say one."""
    run = subprocess.run(["ruff", "--version"], capture_output=True, text=True, timeout=60)
    match = re.fullmatch(r"ruff (\S+)\s*", run.stdout)
    return match.group(1) if run.returncode == 0 and match else None


@unittest.skipUnless(shutil.which("ruff"), "needs ruff")
class RuffTest(unittest.TestCase):
    def setUp(self):
        # another ruff has other rules and defaults: only the pin of release/ci.sh is judged
        found, pinned = ruff_version(), pinned_ruff()
        if found != pinned:
            self.skipTest(f"ruff {found} on PATH is not the pinned {pinned} of release/ci-requirements.txt")

    def test_no_unused_imports_or_variables(self):
        files = python_files(REPO)
        self.assertTrue(files)
        r = subprocess.run(["ruff", "check", "--config", CONFIG, "--force-exclude", *files], cwd=REPO,
                           capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
