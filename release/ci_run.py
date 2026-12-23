#!/usr/bin/env python3
"""Runs unittest starts for the CI and checks every skip reason against a list.

Usage: ci_run.py [--strict] [--skips FILE] [--python START=PYTHON] ... START[=TOP] ...

Each START is discovered and run in a Python process of its own (TOP is its
top level folder, START by default), so no state of one start reaches the next;
the working folder comes first on sys.path like python -m unittest. The process
of a START named by --python runs with that PYTHON (an executable file, Python
3.10 or newer), the others with the Python of ci_run.py. A start
that ends without its result counts as an error. Ctrl+C and SIGTERM end the
run with 130: the running start gets the signal (SIGTERM passed on, SIGINT
when it is not in the terminal's foreground; each signal once, a SIGTERM after
a SIGINT too), its cleanup ends first, and no
further start runs. A SIGINT sent to the parent's PID alone while it runs in
the terminal's foreground is not passed on (the terminal's Ctrl+C reaches the
whole group); stop it from outside with SIGTERM.
A start that ends with 130 or SIGINT of its own while the runner got no
signal is a start without a result, not a cancel.
Strict mode (--strict or TPOT_CHECKS_STRICT=1) fails on a skip reason that no
pattern of the list matches in full.

Exit 0 green, 1 a failure, an error, an unexpected success, a start without
tests or (strict) an unlisted skip, 2 a wrong call (an empty START, a --python
for no START of the run or for one START twice), a missing folder, a PYTHON (a
relative one from the working folder) that is no executable file or a skip list
that cannot be read or is invalid, 130 cancelled.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import unittest
from collections import Counter

SKIPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ci-skips.json")
CHILD = "--run-one-start"     # hidden: the child process of one start
CANCELLED = 130


def load_allowed(path: str) -> list[tuple[re.Pattern[str], str]]:
    try:
        with open(path, encoding="utf-8") as handle:
            entries = json.load(handle)
    except json.JSONDecodeError as error:
        raise ValueError(f"{path}: no valid JSON: {error}") from error
    if not isinstance(entries, list):
        raise ValueError(f"{path}: not a list")
    allowed = []
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            raise ValueError(f"{path}: entry {number} is not an object")
        pattern, why = entry.get("pattern"), entry.get("why")
        if not isinstance(pattern, str):
            raise ValueError(f"{path}: entry {number} has no pattern")
        if not isinstance(why, str) or not why.strip():
            raise ValueError(f"{path}: entry {number} has no why")
        try:
            allowed.append((re.compile(pattern), why))
        except re.error as error:
            raise ValueError(f"{path}: entry {number}: {error}") from error
    return allowed


def classify(skips: Counter[str], allowed: list[tuple[re.Pattern[str], str]]
             ) -> tuple[Counter[str], Counter[str]]:
    ok: Counter[str] = Counter()
    unlisted: Counter[str] = Counter()
    for reason, count in skips.items():
        if any(pattern.fullmatch(reason) for pattern, _ in allowed):
            ok[reason] += count
        else:
            unlisted[reason] += count
    return ok, unlisted


class _Result(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.skip_reasons: Counter[str] = Counter()

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.skip_reasons[reason] += 1


def _run_start(start: str, top: str | None) -> _Result:
    suite = unittest.TestLoader().discover(start, top_level_dir=top or start)
    return unittest.TextTestRunner(resultclass=_Result).run(suite)


def _interrupt(signum, frame) -> None:
    raise KeyboardInterrupt


def _child(result_file: str, start: str, top: str) -> int:
    """One start in this process; its result as JSON into result_file."""
    # like python -m unittest: the folder it is started from comes first (compose/tests imports tpotctl)
    sys.path.insert(0, os.getcwd())
    signal.signal(signal.SIGTERM, _interrupt)    # the cleanup of the tests runs, as after Ctrl+C
    result = _run_start(start, top or None)
    with open(result_file, "w", encoding="utf-8") as handle:
        json.dump({"tests": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
                   "unexpected": len(result.unexpectedSuccesses), "skips": dict(result.skip_reasons)}, handle)
    return 0


def _read_result(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    counts = ("tests", "failures", "errors", "unexpected")
    if not isinstance(data, dict) or not all(type(data.get(key)) is int for key in counts):
        return None
    skips = data.get("skips")
    if not isinstance(skips, dict) or not all(type(n) is int for n in skips.values()):
        return None
    return data


def _in_foreground(pid: int) -> bool:
    """True when pid belongs to the foreground group of the terminal (it got the terminal's Ctrl+C)."""
    for fd in (0, 1, 2):
        try:
            return os.tcgetpgrp(fd) == os.getpgid(pid)
        except OSError:
            continue
    return False


class _Child:
    """The running child; the parent's SIGINT / SIGTERM reach it and mark the run cancelled."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.cancelled = False
        self.noted: list[int] = []
        self.sent: set[int] = set()

    def signal(self, signum, frame) -> None:
        self.cancelled = True
        if signum not in self.noted:
            self.noted.append(signum)
        self.forward()

    def forward(self) -> None:
        """Passes each noted signal on to the child once: TERM always, INT when the terminal did not."""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        for signum in self.noted:
            if signum not in self.sent and (signum == signal.SIGTERM or not _in_foreground(proc.pid)):
                self.sent.add(signum)
                proc.send_signal(signum)

    def run(self, start: str, top: str | None, python: str | None = None) -> tuple[int, dict | None]:
        """The exit code of the child of one start and its result (None: none it wrote in full)."""
        handle, path = tempfile.mkstemp(prefix="tpot-ci-run-", suffix=".json")
        os.close(handle)
        try:
            self.sent = set()
            self.proc = subprocess.Popen([python or sys.executable, os.path.abspath(__file__), CHILD, path, start,
                                          top or ""])
            self.forward()    # a signal between the spawn and the line above was only noted
            code = self.proc.wait()
            return code, (_read_result(path) if code == 0 else None)
        finally:
            self.proc = None
            os.unlink(path)


def run(starts: list[tuple[str, str | None]], strict: bool,
        allowed: list[tuple[re.Pattern[str], str]], pythons: dict[str, str] | None = None) -> int:
    child = _Child()
    before = {signum: signal.signal(signum, child.signal) for signum in (signal.SIGINT, signal.SIGTERM)}
    try:
        return _run(starts, strict, allowed, child, pythons or {})
    finally:
        for signum, handler in before.items():
            signal.signal(signum, handler)


def _run(starts: list[tuple[str, str | None]], strict: bool,
         allowed: list[tuple[re.Pattern[str], str]], child: _Child, pythons: dict[str, str]) -> int:
    tests = failures = errors = unexpected = 0
    skips: Counter[str] = Counter()
    empty = []
    lost = []
    for start, top in starts:
        if child.cancelled:
            return CANCELLED
        code, result = child.run(start, top, pythons.get(start))
        if child.cancelled:    # the runner got the signal; a start's own 130 is a start without a result
            return CANCELLED
        if result is None:
            lost.append((start, code))
            errors += 1
            continue
        tests += result["tests"]
        failures += result["failures"]
        errors += result["errors"]
        unexpected += result["unexpected"]
        skips.update(result["skips"])
        if result["tests"] == 0:
            empty.append(start)
    ok, unlisted = classify(skips, allowed)
    for start, code in lost:
        print(f"ci_run: {start} ended without a result (exit code {code})")
    print(f"ci_run: {tests} tests, {failures} failures, {errors} errors, "
          f"{sum(skips.values())} skipped ({sum(ok.values())} allowed, "
          f"{sum(unlisted.values())} unlisted)")
    for reason in sorted(skips):
        mark = " [unlisted]" if reason in unlisted else ""
        print(f"  skip x{skips[reason]}: {reason}{mark}")
    for start in empty:
        print(f"ci_run: no tests in {start}")
    if unexpected:
        print(f"ci_run: {unexpected} unexpected successes")
    failed = failures or errors or unexpected or empty or (strict and unlisted)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == [CHILD] and len(argv) == 4:
        return _child(*argv[1:])
    parser = argparse.ArgumentParser(prog="ci_run.py", description=__doc__.splitlines()[0])
    parser.add_argument("--strict", action="store_true",
                        help="fail on a skip reason not in the list (or TPOT_CHECKS_STRICT=1)")
    parser.add_argument("--skips", default=SKIPS, help="the list of allowed skip reasons")
    parser.add_argument("--python", action="append", default=[], metavar="START=PYTHON",
                        help="run START with PYTHON instead of the Python of ci_run.py (repeatable)")
    parser.add_argument("starts", nargs="+", metavar="START[=TOP]")
    args = parser.parse_args(argv)
    starts = []
    for item in args.starts:
        start, _, top = item.partition("=")
        if not start:
            print(f"ci_run: an empty START: {item!r}", file=sys.stderr)
            return 2
        for folder in (start, top):
            if folder and not os.path.isdir(folder):
                print(f"ci_run: no such folder: {folder}", file=sys.stderr)
                return 2
        starts.append((os.path.abspath(start), os.path.abspath(top) if top else None))
    pythons = {}
    for item in args.python:
        start, _, python = item.partition("=")
        if not start or not python or os.path.abspath(start) not in {path for path, _ in starts}:
            parser.error(f"argument --python: {item!r} names no START of this run (START=PYTHON)")
        if os.path.abspath(start) in pythons:
            parser.error(f"argument --python: {start!r} is named twice")
        python = os.path.abspath(python)    # the file checked is the file run, never one of PATH
        if not (os.path.isfile(python) and os.access(python, os.X_OK)):
            print(f"ci_run: no executable Python for {start}: {python}", file=sys.stderr)
            return 2
        pythons[os.path.abspath(start)] = python
    try:
        allowed = load_allowed(args.skips)
    except (OSError, ValueError) as error:
        print(f"ci_run: {error}", file=sys.stderr)
        return 2
    strict = args.strict or os.environ.get("TPOT_CHECKS_STRICT") == "1"
    return run(starts, strict, allowed, pythons)


if __name__ == "__main__":
    sys.exit(main())
