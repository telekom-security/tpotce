"""release/ci_run.py: the test runner of the CI that fails on skip reasons not in its list."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CI_RUN = os.path.join(REPO, "release", "ci_run.py")

_spec = importlib.util.spec_from_file_location("ci_run", CI_RUN)
ci_run = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_run)

SKIP_ODD = """import unittest

class T(unittest.TestCase):
    @unittest.skip("odd reason")
    def test_it(self):
        pass
"""

PASS = """import unittest

class T(unittest.TestCase):
    def test_it(self):
        pass
"""

EXPECTED_FAILURE_THAT_PASSES = """import unittest

class T(unittest.TestCase):
    @unittest.expectedFailure
    def test_it(self):
        pass
"""

ONE_PASS_ONE_FAIL_ONE_LISTED_SKIP = """import unittest

class T(unittest.TestCase):
    def test_pass(self):
        pass

    def test_fail(self):
        self.fail("on purpose")

    @unittest.skip("listed reason")
    def test_skip(self):
        pass
"""

LIST = '[{"pattern": "^listed reason$", "why": "a test of the list"}]'


class TempMixin:
    def tempdir(self) -> str:
        path = tempfile.mkdtemp(prefix="tpot-ci-run-")
        self.addCleanup(shutil.rmtree, path, ignore_errors=True)
        return path

    def file(self, text: str) -> str:
        path = os.path.join(self.tempdir(), "skips.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def suite(self, code: str, name: str = "test_case.py") -> str:
        path = self.tempdir()
        with open(os.path.join(path, name), "w", encoding="utf-8") as handle:
            handle.write(code)
        return path

    def empty_dir(self) -> str:
        return self.tempdir()

    def ci(self, *args: str, env: dict[str, str] | None = None, cwd: str | None = None
           ) -> subprocess.CompletedProcess:
        environ = {k: v for k, v in os.environ.items() if k != "TPOT_CHECKS_STRICT"}
        environ.update(env or {})
        return subprocess.run([sys.executable, CI_RUN, "--skips", self.file(LIST), *args],
                              capture_output=True, text=True, env=environ, cwd=cwd, timeout=120)


class ClassifyTest(TempMixin, unittest.TestCase):
    def test_a_partial_match_is_unlisted(self):
        allowed = [(re.compile(r"needs docker"), "no daemon in CI")]
        ok, unlisted = ci_run.classify(Counter({"needs docker compose": 2}), allowed)
        self.assertEqual(ok, Counter())
        self.assertEqual(unlisted, Counter({"needs docker compose": 2}))

    def test_load_allowed_refuses_bad_entries(self):
        for text in ('{', '{"pattern": "x", "why": "y"}', '[{"pattern": "(", "why": "y"}]',
                     '[{"pattern": "x"}]', '[{"pattern": "x", "why": " "}]'):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    ci_run.load_allowed(self.file(text))

    def test_the_shipped_list_loads(self):
        self.assertTrue(ci_run.load_allowed(ci_run.SKIPS))


class RunTest(TempMixin, unittest.TestCase):
    def test_an_unlisted_skip_fails_only_strict(self):
        d = self.suite(SKIP_ODD)
        self.assertEqual(self.ci(d).returncode, 0)
        strict = self.ci("--strict", d)
        self.assertEqual(strict.returncode, 1)
        self.assertIn("  skip x1: odd reason [unlisted]", strict.stdout)
        self.assertEqual(self.ci(d, env={"TPOT_CHECKS_STRICT": "1"}).returncode, 1)

    def test_an_import_error_fails_without_strict(self):
        d = self.suite("import no_such_module_tpot\n", name="test_broken.py")
        with open(os.path.join(d, "test_fine.py"), "w", encoding="utf-8") as handle:
            handle.write(PASS)
        result = self.ci(d)
        self.assertEqual(result.returncode, 1)
        self.assertIn(" 1 errors,", result.stdout)

    def test_a_start_without_tests_fails(self):
        self.assertEqual(self.ci(self.empty_dir()).returncode, 1)

    def test_a_missing_dir_is_a_usage_error(self):
        self.assertEqual(self.ci("/nonexistent/tpot").returncode, 2)

    def test_an_empty_start_is_a_usage_error(self):
        for start in ("", "=" + self.empty_dir()):
            with self.subTest(start=start):
                self.assertEqual(self.ci(start).returncode, 2)

    def test_an_invalid_skip_list_is_a_usage_error(self):
        self.assertEqual(self.ci("--skips", self.file("{"), self.suite(PASS)).returncode, 2)

    def test_an_unexpected_success_fails(self):
        result = self.ci(self.suite(EXPECTED_FAILURE_THAT_PASSES))
        self.assertEqual(result.returncode, 1)
        self.assertIn("ci_run: 1 unexpected successes", result.stdout)

    def test_same_module_names_in_two_starts_both_run(self):
        a, b = self.suite(PASS, name="test_same.py"), self.suite(PASS, name="test_same.py")
        self.assertIn("ci_run: 2 tests,", self.ci(a, b).stdout)

    def test_the_working_folder_is_on_the_path(self):
        # like python -m unittest: compose/tests imports tpotctl of the folder it is started from
        work = self.tempdir()
        os.mkdir(os.path.join(work, "tpot_cwd_package"))
        with open(os.path.join(work, "tpot_cwd_package", "__init__.py"), "w", encoding="utf-8") as handle:
            handle.write("VALUE = 1\n")
        start = self.suite("import tpot_cwd_package\n" + PASS)
        result = self.ci(start, cwd=work)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ci_run: 1 tests, 0 failures, 0 errors,", result.stdout)

    def test_no_process_state_crosses_starts(self):
        a = self.suite("import os\n" + PASS.replace("pass", "os.environ['TPOT_CI_LEAK'] = '1'"))
        b = self.suite("import os\n" + PASS.replace("pass", "self.assertNotIn('TPOT_CI_LEAK', os.environ)"))
        result = self.ci(a, b)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ci_run: 2 tests, 0 failures, 0 errors,", result.stdout)

    def test_a_start_without_a_result_is_an_error(self):
        dead = self.suite("import os\n" + PASS.replace("pass", "os._exit(3)"))
        result = self.ci(dead, self.suite(PASS))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f"ci_run: {dead} ended without a result (exit code 3)", result.stdout)
        self.assertIn("ci_run: 1 tests, 0 failures, 1 errors,", result.stdout)

    def test_a_cancelled_start_ends_the_run_with_130(self):
        marker = os.path.join(self.tempdir(), "ran")
        cancel = self.suite("import os, signal\n" + PASS.replace("pass", "os.kill(os.getpid(), signal.SIGINT)"))
        later = self.suite(f"open({marker!r}, 'w').close()\n" + PASS)
        result = self.ci(cancel, later)
        self.assertEqual(result.returncode, 130, result.stdout + result.stderr)
        self.assertFalse(os.path.exists(marker))

    def interrupted(self, signum: int) -> None:
        # the start cleans up after a sleep; the signal goes to the parent alone (no terminal: it must forward)
        folder = self.tempdir()
        started, cleaned, later = (os.path.join(folder, name) for name in ("started", "cleaned", "later"))
        slow = self.suite(
            "import time, unittest\n\nclass T(unittest.TestCase):\n    def test_it(self):\n"
            f"        open({started!r}, 'w').close()\n        try:\n            time.sleep(30)\n"
            f"        finally:\n            time.sleep(0.5)\n            open({cleaned!r}, 'w').close()\n")
        after = self.suite(f"open({later!r}, 'w').close()\n" + PASS)
        parent = subprocess.Popen([sys.executable, CI_RUN, "--skips", self.file(LIST), slow, after],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(lambda: parent.poll() is None and os.killpg(parent.pid, signal.SIGKILL))
        deadline = time.monotonic() + 30
        while not os.path.exists(started) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(started), f"the start {slow} did not begin its test within 30 s")
        os.kill(parent.pid, signum)
        begun = time.monotonic()
        self.assertEqual(parent.wait(timeout=30), 130)
        self.assertLess(time.monotonic() - begun, 5, "the cancel took too long")
        self.assertTrue(os.path.exists(cleaned), "the start was cut off before its cleanup")
        self.assertFalse(os.path.exists(later))

    def test_ctrl_c_waits_for_the_cleanup_of_the_start(self):
        self.interrupted(signal.SIGINT)

    def test_sigterm_passes_on_and_waits_for_the_cleanup_of_the_start(self):
        self.interrupted(signal.SIGTERM)

    def test_the_summary_line(self):
        out = self.ci(self.suite(ONE_PASS_ONE_FAIL_ONE_LISTED_SKIP)).stdout
        self.assertRegex(out, r"(?m)^ci_run: 3 tests, 1 failures, 0 errors, 1 skipped \(1 allowed, 0 unlisted\)$")


class CiShellTest(unittest.TestCase):
    """release/ci.sh: the one command of the CI; a stub folder first in PATH, as in test_scripts.py."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tpot-ci-sh-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)

    def stub(self, name: str, text: str) -> None:
        path = os.path.join(self.bin, name)
        with open(path, "w", encoding="utf-8") as out:
            out.write("#!/bin/sh\n" + text + "\n")
        os.chmod(path, 0o755)

    def sh(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        environment = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", TPOT_GUM="off")
        environment.pop("TPOT_MARKS", None)
        environment.update(env or {})
        return subprocess.run(["bash", os.path.join(REPO, "release", "ci.sh"), *args], capture_output=True,
                              text=True, env=environment, cwd=self.tmp, timeout=60)

    def test_help_exits_0(self):
        r = self.sh("-h")
        self.assertEqual(r.returncode, 0)
        self.assertIn("--strict", r.stdout)

    def test_a_wrong_option_exits_1(self):
        self.assertEqual(self.sh("--nope").returncode, 1)

    def test_ci_refuses_root(self):
        self.stub("id", 'case "$1" in -u) echo 0 ;; *) /usr/bin/id "$@" ;; esac')
        r = self.sh(env={"HOME": self.tmp, "XDG_DATA_HOME": self.tmp})
        self.assertEqual(r.returncode, 3)
        self.assertIn("root", r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "tpotce", "venv")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, ".local", "share", "tpotce", "venv")))

    def ci_repo(self, data_rc: int) -> str:
        """A copy of ci.sh + ui.sh in a temp repo with stub tpot and venv pythons; returns ci.sh."""
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(repo, "release"))
        os.makedirs(os.path.join(repo, "installer", "lib"))
        shutil.copy(os.path.join(REPO, "release", "ci.sh"), os.path.join(repo, "release"))
        shutil.copy(os.path.join(REPO, "installer", "lib", "ui.sh"), os.path.join(repo, "installer", "lib"))
        for path, rc in ((os.path.join(repo, "tpot"), 0),
                         (os.path.join(self.tmp, "cache", "tpotce", "ci-venv", "bin", "python"), 0),
                         (os.path.join(self.tmp, "data", "tpotce", "venv", "bin", "python"), data_rc)):
            self.script(path, f"exit {rc}")
        return os.path.join(repo, "release", "ci.sh")

    def script(self, path: str, text: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as out:
            out.write("#!/bin/sh\n" + text + "\n")
        os.chmod(path, 0o755)

    def ci(self, script: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", script], capture_output=True, text=True,
                              env=dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", TPOT_GUM="off",
                                       HOME=self.tmp, XDG_DATA_HOME=os.path.join(self.tmp, "data"),
                                       XDG_CACHE_HOME=os.path.join(self.tmp, "cache")),
                              cwd=self.tmp, timeout=60)

    def test_a_cancelled_test_run_exits_130(self):
        script = self.ci_repo(130)
        self.stub("uname", 'echo Darwin')
        r = self.ci(script)
        self.assertEqual(r.returncode, 130, r.stdout + r.stderr)

    def linux_with_gum(self) -> str:
        """Linux on x86_64 for ci.sh, with the pinned gum already in the data bin."""
        with open(os.path.join(REPO, "installer", "lib", "ui.sh"), encoding="utf-8") as ui:
            gum = re.search(r'^myUI_GUM_VERSION="([^"]+)"', ui.read(), re.M).group(1)
        self.stub("uname", 'case "$1" in -m) echo x86_64 ;; *) echo Linux ;; esac')
        data_bin = os.path.join(self.tmp, "data", "tpotce", "bin")
        self.script(os.path.join(data_bin, "gum"), f'echo "gum version {gum} (stub)"')
        return data_bin

    def test_a_yq_with_a_wrong_checksum_exits_3(self):
        script = self.ci_repo(0)
        data_bin = self.linux_with_gum()
        self.stub("curl", 'while [ "$#" -gt 0 ]; do [ "$1" = "-o" ] && echo "not yq" > "$2"; shift; done')
        r = self.ci(script)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("sha256 of yq_linux_amd64", r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(data_bin, "yq")))

    def test_the_pinned_yq_is_not_downloaded_again(self):
        script = self.ci_repo(0)
        data_bin = self.linux_with_gum()
        self.script(os.path.join(data_bin, "yq"), 'echo "yq (https://github.com/mikefarah/yq/) version v4.53.3"')
        self.stub("curl", "exit 22")
        r = self.ci(script)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
