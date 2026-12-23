"""release/ci_run.py: the test runner of the CI that fails on skip reasons not in its list."""

from __future__ import annotations

import hashlib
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
from pathlib import Path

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

PICKLE = b"tpot-cowrie-fs-stub"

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

    def test_a_start_with_python_runs_under_that_interpreter(self):
        folder = self.tempdir()
        marker = os.path.join(folder, "ran")
        wrapper = os.path.join(folder, "python")
        with open(wrapper, "w", encoding="utf-8") as handle:
            handle.write(f'#!/bin/sh\necho "$*" >> "{marker}"\nexec "{sys.executable}" "$@"\n')
        os.chmod(wrapper, 0o755)
        own, other = self.suite(PASS), self.suite(PASS)
        result = self.ci("--python", f"{own}={wrapper}", own, other)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ci_run: 2 tests, 0 failures, 0 errors,", result.stdout)
        with open(marker, encoding="utf-8") as handle:
            calls = handle.read().splitlines()
        self.assertEqual(len(calls), 1, calls)
        self.assertIn(own, calls[0])
        self.assertNotIn(other, calls[0])

    def test_python_for_no_start_or_no_executable_is_a_usage_error(self):
        start, ran = self.suite(PASS), os.path.join(self.tempdir(), "ran")
        later = self.suite(f"open({ran!r}, 'w').close()\n" + PASS)
        for option in (f"{self.empty_dir()}={sys.executable}", f"={sys.executable}", f"{start}=",
                       f"{start}={os.path.join(self.tempdir(), 'no-python')}", f"{start}={self.file('')}"):
            with self.subTest(option=option):
                result = self.ci("--python", option, start, later)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertNotIn("ci_run:", result.stdout)
                self.assertFalse(os.path.exists(ran))

    def test_a_start_without_a_result_is_an_error(self):
        dead = self.suite("import os\n" + PASS.replace("pass", "os._exit(3)"))
        result = self.ci(dead, self.suite(PASS))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f"ci_run: {dead} ended without a result (exit code 3)", result.stdout)
        self.assertIn("ci_run: 1 tests, 0 failures, 1 errors,", result.stdout)

    def test_a_start_that_exits_130_on_its_own_is_an_error_not_a_cancel(self):
        # only a signal the runner got cancels the run; a start's own 130 or SIGINT is a start without a result
        for code in ("os._exit(130)", "os.kill(os.getpid(), signal.SIGINT)"):
            with self.subTest(code=code):
                marker = os.path.join(self.tempdir(), "ran")
                own = self.suite("import os, signal\n" + PASS.replace("pass", code))
                later = self.suite(f"open({marker!r}, 'w').close()\n" + PASS)
                result = self.ci(own, later)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(f"ci_run: {own} ended without a result", result.stdout)
                self.assertTrue(os.path.exists(marker))

    def test_a_relative_python_is_the_file_of_the_working_folder(self):
        folder = self.tempdir()
        marker = os.path.join(folder, "ran")
        with open(os.path.join(folder, "python"), "w", encoding="utf-8") as handle:
            handle.write(f'#!/bin/sh\necho ran >> "{marker}"\nexec "{sys.executable}" "$@"\n')
        os.chmod(os.path.join(folder, "python"), 0o755)
        start = self.suite(PASS)
        result = self.ci("--python", f"{start}=python", start, cwd=folder)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with open(marker, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "ran\n")

    def test_an_empty_or_twice_named_start_of_python_is_a_usage_error(self):
        start = os.path.realpath(self.suite(PASS))    # the working folder: an empty START would name it
        for options in (["--python", f"={sys.executable}"],
                        ["--python", f"{start}={sys.executable}", "--python", f"{start}={sys.executable}"]):
            with self.subTest(options=options):
                result = self.ci(*options, start, cwd=start)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertNotIn("ci_run:", result.stdout)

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

    def test_a_sigterm_after_a_sigint_is_passed_on_too(self):
        # the start ignores SIGINT; the SIGTERM that follows must still reach it
        folder = self.tempdir()
        started, got_int, cleaned = (os.path.join(folder, name) for name in ("started", "int", "cleaned"))
        slow = self.suite(
            "import signal, time, unittest\n\nclass T(unittest.TestCase):\n    def test_it(self):\n"
            f"        signal.signal(signal.SIGINT, lambda *_: open({got_int!r}, 'w').close())\n"
            f"        open({started!r}, 'w').close()\n        try:\n            time.sleep(30)\n"
            f"        finally:\n            open({cleaned!r}, 'w').close()\n")
        parent = subprocess.Popen([sys.executable, CI_RUN, "--skips", self.file(LIST), slow],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(lambda: parent.poll() is None and os.killpg(parent.pid, signal.SIGKILL))
        for marker, signum in ((started, None), (got_int, signal.SIGINT)):
            if signum:
                os.kill(parent.pid, signum)
            deadline = time.monotonic() + 30
            while not os.path.exists(marker) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(os.path.exists(marker), marker)
        os.kill(parent.pid, signal.SIGTERM)
        self.assertEqual(parent.wait(timeout=10), 130)
        self.assertTrue(os.path.exists(cleaned), "the SIGTERM did not reach the start")

    def test_ctrl_c_waits_for_the_cleanup_of_the_start(self):
        self.interrupted(signal.SIGINT)

    def test_sigterm_passes_on_and_waits_for_the_cleanup_of_the_start(self):
        self.interrupted(signal.SIGTERM)

    def test_the_summary_line(self):
        out = self.ci(self.suite(ONE_PASS_ONE_FAIL_ONE_LISTED_SKIP)).stdout
        self.assertRegex(out, r"(?m)^ci_run: 3 tests, 1 failures, 0 errors, 1 skipped \(1 allowed, 0 unlisted\)$")


class CowrieCommitTest(unittest.TestCase):
    def test_one_cowrie_commit_for_the_image_the_fs_pickle_and_the_pins(self):
        def value(path: str, pattern: str) -> str:
            with open(os.path.join(REPO, path), encoding="utf-8") as handle:
                found = re.findall(pattern, handle.read(), re.M)
            self.assertEqual(len(found), 1, f"{path}: {pattern}")
            return found[0]

        commits = {
            "docker/cowrie/Dockerfile": value("docker/cowrie/Dockerfile", r"^ARG COWRIE_COMMIT=([0-9a-f]{40})\s*$"),
            "release/ci.sh": value("release/ci.sh", r'^myCI_COWRIE_COMMIT="([0-9a-f]{40})"$'),
            "release/ci-requirements.in": value("release/ci-requirements.in", r"^# cowrie-commit: ([0-9a-f]{40})\b"),
        }
        self.assertEqual(len(set(commits.values())), 1,
                         f"{commits}: a new Cowrie commit also needs myCI_COWRIE_COMMIT and the sha256 of its "
                         "fs.pickle (myCI_COWRIE_FS_SHA256) in release/ci.sh, and the twisted / lark pins of its "
                         "requirements.txt in release/ci-requirements.in (then release/ci-requirements.txt anew)")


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

    def ci_repo(self, data_rc: int, pickle: bool = True) -> str:
        """A copy of ci.sh + ui.sh in a temp repo with stub tpot and venv pythons; returns ci.sh.

        The copy pins the sha256 of PICKLE, with pickle=True already in the cache, so no run downloads."""
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(repo, "release"))
        os.makedirs(os.path.join(repo, "installer", "lib"))
        shutil.copy(os.path.join(REPO, "release", "ci.sh"), os.path.join(repo, "release"))
        shutil.copy(os.path.join(REPO, "release", "ci-requirements.txt"), os.path.join(repo, "release"))
        shutil.copy(os.path.join(REPO, "installer", "lib", "ui.sh"), os.path.join(repo, "installer", "lib"))
        for path, rc in ((os.path.join(repo, "tpot"), 0),
                         (os.path.join(self.tmp, "data", "tpotce", "venv", "bin", "python"), data_rc)):
            self.script(path, f"exit {rc}")
        self.script(os.path.join(self.tmp, "cache", "tpotce", "ci-venv", "bin", "python"),
                    'case "$1" in -c) echo 3.13.5 ;; esac')
        script = os.path.join(repo, "release", "ci.sh")
        with open(script, encoding="utf-8") as handle:
            text = handle.read()
        text, count = re.subn(r'^myCI_COWRIE_FS_SHA256="[0-9a-f]{64}"$',
                              f'myCI_COWRIE_FS_SHA256="{hashlib.sha256(PICKLE).hexdigest()}"', text, flags=re.M)
        self.assertEqual(count, 1)
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(text)
        if pickle:
            with open(self.cowrie_fs(text), "wb") as handle:
                handle.write(PICKLE)
        return script

    def cowrie_fs(self, text: str) -> str:
        commit = re.search(r'^myCI_COWRIE_COMMIT="([0-9a-f]{40})"$', text, re.M).group(1)
        return os.path.join(self.tmp, "cache", "tpotce", f"cowrie-fs-{commit}.pickle")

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

    def test_a_cowrie_fs_with_a_wrong_checksum_exits_3(self):
        script = self.ci_repo(0, pickle=False)
        self.stub("uname", "echo Darwin")
        self.stub("curl", 'while [ "$#" -gt 0 ]; do [ "$1" = "-o" ] && echo "not the pickle" > "$2"; shift; done')
        r = self.ci(script)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("sha256 of the fs.pickle", r.stdout + r.stderr)
        cache = os.path.dirname(self.cowrie_fs(Path(script).read_text(encoding="utf-8")))
        self.assertEqual([n for n in os.listdir(cache) if "cowrie-fs" in n], [])

    def test_a_cowrie_fs_is_downloaded_by_its_commit_and_exported(self):
        script = self.ci_repo(0, pickle=False)
        self.stub("uname", "echo Darwin")
        seen = os.path.join(self.tmp, "seen")
        self.stub("curl", f'echo "$*" > "{seen}"\nwhile [ "$#" -gt 0 ]; do [ "$1" = "-o" ] && '
                          f'printf %s {PICKLE.decode()} > "$2"; shift; done')
        self.script(os.path.join(self.tmp, "data", "tpotce", "venv", "bin", "python"),
                    f'echo "$TPOT_COWRIE_FS_PICKLE $*" > "{seen}.run"')
        r = self.ci(script)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        fs = self.cowrie_fs(Path(script).read_text(encoding="utf-8"))
        commit = os.path.basename(fs)[len("cowrie-fs-"):-len(".pickle")]
        with open(seen, encoding="utf-8") as handle:
            self.assertIn(f"https://raw.githubusercontent.com/cowrie/cowrie/{commit}/src/cowrie/data/fs.pickle",
                          handle.read())
        with open(fs, "rb") as handle:
            self.assertEqual(handle.read(), PICKLE)
        with open(seen + ".run", encoding="utf-8") as handle:
            run = handle.read()
        self.assertTrue(run.startswith(fs + " "), run)
        venv = os.path.join(self.tmp, "cache", "tpotce", "ci-venv", "bin", "python")
        self.assertIn(f"--python docker/cowrie/tests={venv} ", run)

    def test_a_cached_cowrie_fs_is_not_downloaded_again(self):
        script = self.ci_repo(0)
        self.stub("uname", "echo Darwin")
        self.stub("curl", "exit 22")
        self.stub("wget", "exit 1")
        r = self.ci(script)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.tmp, "cache", "tpotce", "ci.log"), encoding="utf-8") as log:
            self.assertIn("The fs.pickle of Cowrie", log.read())

    def test_a_python_below_3_10_exits_3_before_any_venv(self):
        script = self.ci_repo(0)
        shutil.rmtree(os.path.join(self.tmp, "cache", "tpotce", "ci-venv"))
        self.stub("uname", "echo Darwin")
        calls = os.path.join(self.tmp, "calls")
        self.stub("python3", f'echo "python3 $*" >> "{calls}"\ncase "$1" in -c) echo 3.9.6 ;; esac')
        self.script(os.path.join(self.tmp, "repo", "tpot"), f'echo "tpot $*" >> "{calls}"')
        r = self.ci(script)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("The checks need Python 3.10 or newer", r.stdout + r.stderr)
        self.assertIn("python3 is 3.9.6", r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "cache", "tpotce", "ci-venv")))
        with open(calls, encoding="utf-8") as handle:
            self.assertEqual([c for c in handle.read().splitlines() if not c.startswith("python3 -c ")], [])

    def test_the_pinned_yq_is_not_downloaded_again(self):
        script = self.ci_repo(0)
        data_bin = self.linux_with_gum()
        version = re.search(r'^myCI_YQ_VERSION="([^"]+)"', Path(script).read_text(encoding="utf-8"), re.M).group(1)
        self.script(os.path.join(data_bin, "yq"), f'echo "yq (https://github.com/mikefarah/yq/) version v{version}"')
        self.stub("curl", "exit 22")
        r = self.ci(script)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def bare(self, script: str, *args: str) -> subprocess.CompletedProcess:
        """ci.sh with the stub folder alone as PATH, the basic tools linked into it: no tool of the host."""
        for name in ("dirname", "id", "uname", "mkdir", "cat", "rm", "tr", "sed", "grep", "env", "tail"):
            found = shutil.which(name)
            if found and not os.path.exists(os.path.join(self.bin, name)):
                os.symlink(found, os.path.join(self.bin, name))
        return subprocess.run([shutil.which("bash"), script, *args], capture_output=True, text=True,
                              cwd=self.tmp, timeout=60,
                              env={"PATH": self.bin, "TPOT_GUM": "off", "HOME": self.tmp,
                                   "XDG_DATA_HOME": os.path.join(self.tmp, "data"),
                                   "XDG_CACHE_HOME": os.path.join(self.tmp, "cache")})

    def test_a_missing_python3_is_named_as_missing(self):
        script = self.ci_repo(0)
        shutil.rmtree(os.path.join(self.tmp, "cache", "tpotce", "ci-venv"))
        self.stub("uname", "echo Darwin")
        r = self.bare(script)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("python3 is missing", r.stdout + r.stderr)

    def test_an_old_ci_venv_names_the_folder_to_remove(self):
        script = self.ci_repo(0)
        self.script(os.path.join(self.tmp, "cache", "tpotce", "ci-venv", "bin", "python"),
                    'case "$1" in -c) echo 3.9.6 ;; esac')
        self.stub("uname", "echo Darwin")
        r = self.ci(script)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn(f"rm -rf {os.path.join(self.tmp, 'cache', 'tpotce', 'ci-venv')}", r.stdout + r.stderr)

    def test_pip_runs_only_when_the_requirements_changed(self):
        script = self.ci_repo(0)
        requirements = os.path.join(self.tmp, "repo", "release", "ci-requirements.txt")
        with open(requirements, "w", encoding="utf-8") as out:
            out.write("ruff==0.0.0\n")
        calls = os.path.join(self.tmp, "pip-calls")
        self.script(os.path.join(self.tmp, "cache", "tpotce", "ci-venv", "bin", "python"),
                    f'case "$1" in -c) echo 3.13.5 ;; -m) echo "$*" >> "{calls}" ;; esac')
        self.stub("uname", "echo Darwin")
        for _ in range(2):
            r = self.ci(script)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(requirements, "a", encoding="utf-8") as out:
            out.write("# changed\n")
        r = self.ci(script)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(calls, encoding="utf-8") as handle:
            self.assertEqual(len([c for c in handle.read().splitlines() if "pip install" in c]), 2)

    def test_strict_names_missing_host_tools_before_any_venv_or_download(self):
        """--strict checks its host tools first: one missing command is exit 3 with the apt line."""
        script = self.ci_repo(0)
        shutil.rmtree(os.path.join(self.tmp, "cache", "tpotce", "ci-venv"))
        calls = os.path.join(self.tmp, "calls")
        self.script(os.path.join(self.tmp, "repo", "tpot"), f'echo "tpot $*" >> "{calls}"')
        for name in ("git", "curl", "wget", "jq", "lua", "ruby", "htpasswd", "ansible-playbook", "ps"):
            self.stub(name, f'echo "{name} $*" >> "{calls}"')
        self.stub("python3", f'echo "python3 $*" >> "{calls}"\ncase "$1" in -c) echo 3.13.5 ;; esac')
        r = self.bare(script, "--strict")
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 3, out)
        self.assertIn("shellcheck", out)
        self.assertIn("sudo apt-get install --no-install-recommends", out)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "cache", "tpotce", "ci-venv")))
        if os.path.exists(calls):    # neither tpot setup nor a download ran
            with open(calls, encoding="utf-8") as handle:
                self.assertEqual([c for c in handle.read().splitlines()
                                  if not c.startswith("python3 -c ")], [])


if __name__ == "__main__":
    unittest.main()
