"""The release number: the file `version` is the one source.

Scripts and the T-Pot Manager read that file (or TPOT_VERSION of the `.env` of an
installed T-Pot). A few places cannot read it, because they are static files or
defaults of other tools; they are listed in PLACES and this module keeps them in step:

    python3 -m tpotctl.release check                    each place follows its source number
    python3 -m tpotctl.release set-version YY.MM        writes `version` and its places (all or none)
    python3 -m tpotctl.release pin-repos [NAME=REF ...] updates the repos and their build contexts

Places that name the version on purpose and must not follow a release are listed in
EXCLUDED, each with its reason; the tests (`tpotctl/tests/test_release.py`) turn red on a
hard coded number that is in neither list. Standard library only, Python 3.9.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import os
import re
import signal
import subprocess
import sys
from pathlib import Path
from typing import List, NamedTuple, Optional, Tuple

from tpotctl.retired import tracked as _tracked
from tpotctl.versioning import MONTH_RELEASE

ROOT = Path(__file__).resolve().parent.parent
# the number a place carries: digits first, then word characters, dashes and inner dots
# (a dot that ends a sentence is not part of it)
V = r"([0-9][\w-]*(?:\.[\w-]+)*)"
RELEASE = re.compile("^" + MONTH_RELEASE + "$")
IMAGE = r"(?:dtagdevsec|ghcr\.io/telekom-security)/[\w.-]+:" + V
IMAGE_VERSION = "24.04.2"
MONTH_SCRIPTS: Tuple[str, ...] = ("docker/_builder/builder.sh", "update.sh", "restore.sh")


def is_month_release(text: str) -> bool:
    return isinstance(text, str) and RELEASE.fullmatch(text) is not None


class ReleaseError(Exception):
    """check or set-version could not do its work.

    set-version writes every file or none: a refusal (a bad number, a lost place, a
    target it cannot open or that changed after it was read) leaves every file as it was.
    A write that fails or is interrupted (Ctrl+C, `interrupted`) puts the files back as they
    were; then `failed` is the file being written, `restored` the files put back and
    `unrestored` the ones that could not be (they need a look by hand, the message names
    them and why)."""

    def __init__(self, message, failed=None, restored=(), unrestored=(), interrupted=False):
        super().__init__(message)
        self.failed = failed
        self.restored = list(restored)
        self.unrestored = list(unrestored)
        self.interrupted = interrupted


class Place(NamedTuple):
    """Files (globs relative to the checkout) and a regex for one line, group 1 is the version.

    Every file of a place must have at least one such line."""
    paths: Tuple[str, ...]
    pattern: str
    what: str
    skip: Tuple[str, ...] = ()
    follows: str = "version"


class Exclusion(NamedTuple):
    """Lines that name the version and stay as they are (pattern None: the whole file)."""
    paths: Tuple[str, ...]
    pattern: Optional[str]
    why: str


class Hit(NamedTuple):
    path: str
    line: int
    value: str
    start: int
    end: int


SMOKE_HELP = tuple(f"docker/_tests/tests/{name}.sh" for name in
                   ("hellpot", "heralding", "honeytrap", "log4pot", "miniprint"))

PLACES = (
    Place(("env.example",), r"^TPOT_VERSION=" + V + r"\s*$", "TPOT_VERSION of the defaults (image tag)",
          follows="image"),
    Place(("docker/_builder/builder.defaults.env",), r"^TPOT_VERSION=" + V + r"\s*$",
          "the tag the builder builds and pushes",
          follows="image"),
    Place(("docker/*/docker-compose.yml", "docker/*/*/docker-compose.yml"),
          r'^\s*image:\s*"?' + IMAGE + r'"?\s*$', "image tags of the standalone compose file of each service",
          skip=("docker/_builder/docker-compose.yml",           # takes ${TPOT_VERSION} of builder.defaults.env
                "docker/deprecated/*/docker-compose.yml"),      # see EXCLUDED
          follows="image"),
    Place(("CITATION.cff",), r"^title: T-Pot " + V + r"\s*$", "CITATION.cff title", follows="image"),
    Place(("CITATION.cff",), r"^\s*https://github\.com/telekom-security/tpotce/releases/tag/" + V + r"\s*$",
          "CITATION.cff release URL", follows="image"),
    Place(("CITATION.cff",), r"^\s*description: T-Pot Release " + V + r"\s*$",
          "CITATION.cff release description", follows="image"),
    Place(("CITATION.cff",), r"^version: " + V + r"\s*$",
          "CITATION.cff version (date-released is set by hand)", follows="image"),
    Place(("docker/nginx/dist/html/index.html",), r'<span class="version">' + V + r"</span>",
          "the version on the landing page (static HTML)"),
    Place(("docker/p0f/dist/run.sh",), r"dtagdevsec/p0f:" + V, "the offline example in the header of run.sh",
          follows="image"),
    Place(("docker/p0f/tools/build_os_confidence.py",), r'default="dtagdevsec/p0f:' + V + r'"',
          "the default image of the p0f confidence builder", follows="image"),
    Place(("docker/_tests/tests/*.sh",), r'^DEFAULT_\w*IMAGE="' + IMAGE + r'"\s*$',
          "the image a smoke test checks by default (it does not read the compose file)",
          skip=("docker/_tests/tests/sensor_heartbeat.sh",   # reads Dockerfile/compose image versions
                "docker/_tests/tests/sensor_parity.sh",      # reads Dockerfile/compose image versions
                "docker/_tests/tests/logstash_es.sh",        # reads Dockerfile/compose image versions
                "docker/_tests/tests/sensor_dashboard.sh"),  # reads Dockerfile image versions
          follows="image"),
    Place(SMOKE_HELP, r"Defaults to " + IMAGE, "the default image in the help of a smoke test", follows="image"),
)

# Logic that carries the version but has to read it instead (none left since stage 8e:
# update.sh and users.py read the file `version`). Until a reader is changed check and
# set-version treat it like a place (a release must not leave it behind) and the tests let
# it pass. The test test_pending_readers_are_still_pending fails as soon as one reads the
# file: remove it here.
PENDING_READERS = ()

EXCLUDED = (
    Exclusion(("version",), None, "the source itself"),
    Exclusion(("tpotctl/release.py",), r"^(?:IMAGE_VERSION = |.*release number YY\.MM \(e\.g\. 26\.12\).*)",
              "the image version until TP 2 drops TPOT_VERSION"),
    Exclusion(("tpotctl/release_tags.py",), r"^MIN_VERSION = ",
              "first release with numbered builds, not the current version"),
    Exclusion(("tpotctl/release_repos.py",), r"^RELEASE_TAGS_SINCE = ",
              "first testing release requiring upstream release tags"),
    Exclusion(("CHANGELOG.md",), None, "release notes name the release they describe"),
    Exclusion(("README.md", "CLAUDE.md", "docker/_tests/README.md", "docker/p0f/README.md"), None,
              "documentation examples, the docs are reviewed by hand for a release"),
    Exclusion(("SECURITY.md",), None, "the support policy (which releases get fixes) is decided at the release"),
    Exclusion(("update.sh",), r"^\s*#", "comments of update.sh are migration history (\"until ...\", Beelzebub note)"),
    Exclusion(("docker/deprecated/**/*",), None, "deprecated services are not built, their images exist only at the last tag"),
    Exclusion(("tpotctl/tests/**/*", "compose/tests/**/*", "docker/tpotinit/tests/**/*"), None,
              "test data, fixed so the tests do not change with a release"),
    Exclusion(("docker/**/*.ndjson",), None, "Kibana saved objects carry their own version fields"),
    Exclusion(("docker/tpotinit/dist/etc/objects/kibana_export.ndjson",), r'_at":"[^"]*26\.12',
              "milliseconds of a saved object's timestamp"),
    Exclusion(("docker/cowrie/tests/test_packages.py",), r"ubuntu\d+(\.\d+)*\.24\.04\.\d", "Ubuntu package versions of noble"),
    Exclusion(("tpotctl/sensors.py",), r"^SHIPPER_SINCE = ", "first release with Fluent Bit on SENSORs"),
)

# the scripts and modules that must read the version (fuUI_VERSION, the file `version`)
SCRIPTS = ("install.sh", "update.sh", "restore.sh", "uninstall.sh", "deploy.sh",
           "docker/_builder/builder.sh", "installer/lib/ui.sh",
           "tpotctl/*.py", "tpotctl/*/*.py")


def read_version(root=ROOT) -> str:
    text = Path(root, "version").read_text(encoding="utf-8").strip()
    if not text or len(text.split()) != 1:
        raise ReleaseError(f"{Path(root, 'version')}: no version in it")
    return text


def _glob(root, patterns) -> set:
    found = set()
    for pattern in patterns:
        found.update(p.relative_to(root).as_posix() for p in Path(root).glob(pattern) if p.is_file())
    return found


def files_of(place, root=ROOT) -> List[str]:
    """The files of a place (or an exclusion), relative paths, sorted."""
    root = Path(root)
    return sorted(_glob(root, place.paths) - _glob(root, getattr(place, "skip", ())))


def _split(data: bytes) -> List[str]:
    # split at \n only, so a join gives back the same bytes (\r stays at the end of a line)
    return data.decode("utf-8").split("\n")


def _lines(root, rel) -> List[str]:
    return _split(Path(root, rel).read_bytes())


class _Read(NamedTuple):
    """A file as set-version read it: its bytes and what it was (to find a replaced one)."""
    data: bytes
    lines: Tuple[str, ...]
    stat: Tuple[int, int, int, int]


def _identity(st) -> Tuple[int, int, int, int]:
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def _read(root, rel) -> _Read:
    with open(Path(root, rel), "rb") as handle:
        st = os.fstat(handle.fileno())
        data = handle.read()
    return _Read(data, tuple(_split(data)), _identity(st))


def hits(place, root, rel, lines=None) -> List[Hit]:
    regex = re.compile(place.pattern)
    found = []
    for number, line in enumerate(lines if lines is not None else _lines(root, rel), 1):
        for match in regex.finditer(line.rstrip("\r")):
            found.append(Hit(rel, number, match.group(1), match.start(1), match.end(1)))
    return found


def _scan(root, places, optional=False, read=None):
    """{path: [hits]} of every place and the problems of places without a line.

    `read` ({path: _Read}) keeps every file read once, for all its places and the write."""
    read = {} if read is None else read
    found, problems = {}, []
    for place in places:
        files = files_of(place, root)
        if not files and not optional:
            problems.append(f"{' '.join(place.paths)}: no such file ({place.what})")
        for rel in files:
            if rel not in read:
                read[rel] = _read(root, rel)
            got = hits(place, root, rel, read[rel].lines)
            if not got and not optional:
                problems.append(f"{rel}: not found: {place.what}")
            found.setdefault(rel, []).extend(got)
    return found, problems


def check(root=ROOT, places=None, pending=None, version=None, image=IMAGE_VERSION) -> List[str]:
    """Every place against its release or image version; empty when all agree."""
    root = Path(root)
    places = PLACES if places is None else places
    pending = PENDING_READERS if pending is None else pending
    version = version or read_version(root)
    problems, read = [], {}
    for group, optional in ((places, False), (pending, True)):
        _found, missing = _scan(root, group, optional, read)
        problems += missing
        for place in group:
            expected = image if place.follows == "image" else version
            for rel in files_of(place, root):
                problems += [f"{hit.path}:{hit.line}: found {hit.value}, expected {expected}"
                             for hit in hits(place, root, rel, read[rel].lines)
                             if hit.value != expected]
    return problems


def set_version(root, new, places=None, pending=None) -> List[str]:
    """Writes `new` into `version` and its places, in place (mode, owner and line endings stay).

    All or nothing: every file is read once, every target is opened for writing before the
    first write, and a write that fails puts back the files already written and the one
    that failed. Refuses (ReleaseError, nothing written) a number that is not YY.MM, a place
    that has no line any more, a target it cannot open and one that was replaced or changed
    after it was read. A failed write raises ReleaseError with `failed`, `restored` and
    `unrestored` (see there). Returns the files it changed."""
    root = Path(root)
    places = PLACES if places is None else places
    pending = PENDING_READERS if pending is None else pending
    if not is_month_release(new):
        raise ReleaseError(f"{new!r} is not a release number YY.MM (e.g. 26.12)")
    read = {}
    found, problems = _scan(root, places, read=read)
    if problems:
        raise ReleaseError("places without the version, nothing written:\n  " + "\n  ".join(problems))
    _scan(root, pending, optional=True, read=read)
    version_places = tuple(place for place in places if place.follows == "version")
    found = _scan(root, version_places + tuple(pending), optional=True, read=read)[0]

    writes = {}     # {path: (read, new bytes)}, in the order of writing (`version` last)
    for rel, got in sorted(found.items()):
        lines = list(read[rel].lines)
        spans = sorted({(h.line, h.start, h.end) for h in got}, reverse=True)
        for number, start, end in spans:
            line = lines[number - 1]
            lines[number - 1] = line[:start] + new + line[end:]
        data = "\n".join(lines).encode("utf-8")
        if data != read[rel].data:
            writes[rel] = (read[rel], data)
    old = read["version"] if "version" in read else _read(root, "version")
    ending = b"\r\n" if old.data.endswith(b"\r\n") else b"\n"
    writes["version"] = (old, new.encode("utf-8") + ending)
    _write_all(root, writes)
    return sorted(writes)


def _put(handle, data: bytes) -> None:
    """The whole of `data` into an unbuffered handle, from the start (a short write goes on)."""
    handle.seek(0)
    view = memoryview(data)
    while view:
        count = handle.write(view)
        if not count:
            raise OSError(errno.EIO, "the write made no progress")
        view = view[count:]
    handle.truncate()


def _write_all(root, writes) -> None:
    """Opens every target (r+b, unbuffered), then writes them; puts them back on an error."""
    with contextlib.ExitStack() as stack:
        handles = {}
        for rel, (was, _) in writes.items():
            # in place, not by rename: the file keeps its inode, mode and owner
            try:
                handle = stack.enter_context(open(Path(root, rel), "r+b", buffering=0))
                now = _identity(os.fstat(handle.fileno()))
            except OSError as error:
                raise ReleaseError(f"{rel}: cannot open it for writing ({error.strerror or error}),"
                                   " nothing written") from error
            if now != was.stat:
                raise ReleaseError(f"{rel}: replaced or changed after it was read, nothing written")
            handles[rel] = handle
        # from the first write to the last one put back a Ctrl+C only counts: it stops the writes after
        # the file being written and every file goes back, nothing can break off between two steps
        interrupts: List[int] = []
        with _counting_sigint(interrupts):
            written = []
            try:
                for rel, (_, data) in writes.items():
                    if interrupts:
                        raise KeyboardInterrupt
                    written.append(rel)
                    _put(handles[rel], data)
                if interrupts:
                    raise KeyboardInterrupt
            except BaseException as error:          # OSError, Ctrl+C, anything: all or nothing
                restored, unrestored = [], []
                for back in written:
                    try:
                        _put(handles[back], writes[back][0].data)
                        restored.append(back)
                    except OSError as why:
                        unrestored.append((back, why.strerror or str(why)))
                rel = written[-1] if written else None
                if isinstance(error, OSError):
                    message = [f"{rel}: write failed ({error.strerror or error})"]
                elif isinstance(error, KeyboardInterrupt):
                    message = [f"{rel}: interrupted while writing" if rel else "interrupted, nothing written"]
                else:
                    raise
                if restored:
                    message.append("restored as they were: " + ", ".join(restored))
                if unrestored:
                    message.append("not restored, check by hand: "
                                   + ", ".join(f"{back} ({why})" for back, why in unrestored))
                raise ReleaseError("\n  ".join(message), failed=rel, restored=restored,
                                   unrestored=[back for back, _why in unrestored],
                                   interrupted=isinstance(error, KeyboardInterrupt)) from error


@contextlib.contextmanager
def _counting_sigint(interrupts: List[int]):
    """SIGINT inside only goes into `interrupts` (nothing to change outside the main thread)."""
    try:
        previous = signal.getsignal(signal.SIGINT)
        if previous is not None:            # None: a handler not set from Python, it stays
            signal.signal(signal.SIGINT, lambda signum, _frame: interrupts.append(signum))
    except ValueError:
        previous = None
    try:
        yield
    finally:
        if previous is not None:
            signal.signal(signal.SIGINT, previous)


def _excluded(root):
    """[(set of paths, compiled pattern or None)] of EXCLUDED."""
    return [(set(files_of(ex, root)), re.compile(ex.pattern) if ex.pattern else None) for ex in EXCLUDED]


def stale_exclusions(root=ROOT, excluded=EXCLUDED) -> List[str]:
    """Exclusions that no longer exclude anything: `<paths>: no tracked file` when their globs
    meet no tracked file, `<path>: <pattern>` for each file where their pattern meets no line.
    Needs a git checkout (tracked files only)."""
    try:
        tracked = set(_tracked(str(root)))
    except subprocess.CalledProcessError as error:
        raise ReleaseError("git ls-files failed: " + error.stderr.decode("utf-8", "replace").strip()) from None
    out = []
    for ex in excluded:
        files = [rel for rel in files_of(ex, root) if rel in tracked]
        if not files:
            out.append(f"{','.join(ex.paths)}: no tracked file")
            continue
        if ex.pattern is None:
            continue
        regex = re.compile(ex.pattern)
        # read leniently: a binary file under an exclusion is searched, never an error
        out += [f"{rel}: {ex.pattern}" for rel in files
                if not any(regex.search(line) for line in
                           Path(root, rel).read_bytes().decode("utf-8", "replace").split("\n"))]
    return out


def _uncovered(root, rel, lines, version, covered, excluded) -> List[str]:
    """Lines of a file that name the version and are neither a place nor excluded."""
    out = []
    for number, line in enumerate(lines, 1):
        count = line.count(version)
        if not count or covered.get((rel, number), 0) >= count:
            continue
        if any(rel in paths and (regex is None or regex.search(line)) for paths, regex in excluded):
            continue
        out.append(f"{rel}:{number}: {line.strip()}")
    return out


def _covered(root, version, groups):
    covered = {}
    for group in groups:
        for place in group:
            for rel in files_of(place, root):
                for hit in hits(place, root, rel):
                    if hit.value == version:
                        covered[(rel, hit.line)] = covered.get((rel, hit.line), 0) + 1
    return covered


def unlisted(root=ROOT, version=None, image=IMAGE_VERSION) -> List[str]:
    """`git grep` of both version numbers minus places and exclusions: `path:line: text`.

    Needs a git checkout (tracked files only)."""
    root = Path(root)
    version = version or read_version(root)
    excluded = _excluded(root)
    out = []
    for literal in dict.fromkeys((version, image)):
        done = subprocess.run(["git", "-C", str(root), "grep", "-I", "-l", "-F", "-e", literal,
                               "--", ".", ":(exclude).env", ":(exclude)docker/_builder/.env"],
                              capture_output=True, text=True, timeout=60)
        if done.returncode not in (0, 1):
            raise ReleaseError("git grep failed: " + done.stderr.strip())
        covered = _covered(root, literal, (PLACES, PENDING_READERS))
        for rel in sorted(filter(None, done.stdout.splitlines())):
            out += _uncovered(root, rel, _lines(root, rel), literal, covered, excluded)
    return out


def literals_in_scripts(root=ROOT, version=None) -> List[str]:
    """The version written into a script or module that should read it, `path:line: text`."""
    root = Path(root)
    version = version or read_version(root)
    excluded = _excluded(root)
    out = []
    for rel in sorted(_glob(root, SCRIPTS)):
        out += _uncovered(root, rel, _lines(root, rel), version, {}, excluded)
    return out


def pending_hits(root=ROOT) -> List[str]:
    """The lines of PENDING_READERS that still carry a version, in the form of literals_in_scripts."""
    root = Path(root)
    out = []
    for reader in PENDING_READERS:
        for rel in files_of(reader, root):
            lines = _lines(root, rel)
            out += [f"{rel}:{hit.line}: {lines[hit.line - 1].strip()}" for hit in hits(reader, root, rel, lines)]
    return out


class _Parser(argparse.ArgumentParser):
    usage_rc = 1

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(self.usage_rc, f"{self.prog}: {message}\n")


def _pin_repos(root: str, pairs: List[str]) -> int:
    from tpotctl.release_git import BuildError
    from tpotctl.release_repos import pin_repos

    pins = {}
    try:
        for pair in pairs:
            name, _, ref = pair.partition("=")
            if not name or not ref:
                raise BuildError(f"{pair!r}: expected NAME=REF")
            if name in pins:
                raise BuildError(f"{name}: repository named twice")
            pins[name] = ref
        changed = pin_repos(root, pins)
    except BuildError as error:
        print(f"release: {error.message}", file=sys.stderr)
        return error.rc
    print(f"pin-repos: {len(changed)} file(s) written")
    for rel in changed:
        print("  " + rel)
    return 0


def main(argv=None) -> int:
    parser = _Parser(prog="python3 -m tpotctl.release",
                     description="Manage the release number, image versions and upstream build contexts.")
    sub = parser.add_subparsers(dest="command", metavar="command")
    sub.required = True
    one = sub.add_parser("check", help="every place follows `version` or IMAGE_VERSION (exit 1 if not)")
    one.add_argument("--root", default=str(ROOT), help="the checkout (default: this one)")
    two = sub.add_parser("set-version", help="write YY.MM into `version` and its places")
    two.add_argument("version", help="the new release number, YY.MM")
    two.add_argument("--root", default=str(ROOT), help="the checkout (default: this one)")
    pins = sub.add_parser("pin-repos", help="update the repository refs and their Compose contexts")
    pins.usage_rc = 2
    pins.add_argument("pins", nargs="*", metavar="NAME=REF",
                      help="without pins: use each repository's newest release tag on its main branch")
    pins.add_argument("--root", default=str(ROOT), help="the checkout (default: this one)")
    args, extra = parser.parse_known_args(argv)
    if extra:
        (pins if args.command == "pin-repos" else parser).error("unrecognized arguments: " + " ".join(extra))
    root = Path(args.root)
    try:
        if args.command == "pin-repos":
            return _pin_repos(args.root, args.pins)
        if args.command == "check":
            version = read_version(root)
            problems = check(root, version=version)
            if problems:
                print(f"version {version}: {len(problems)} place(s) do not agree:")
                for problem in problems:
                    print("  " + problem)
                if any(f"expected {version}" in problem for problem in problems):
                    print("set version places with: python3 -m tpotctl.release set-version " + version)
                if any(f"expected {IMAGE_VERSION}" in problem for problem in problems):
                    print("image places follow IMAGE_VERSION in tpotctl/release.py")
                return 1
            print(f"version {version}: every place agrees")
            return 0
        changed = set_version(root, args.version)
        print(f"version {args.version}: {len(changed)} file(s) written")
        for rel in changed:
            print("  " + rel)
        return 0
    except (ReleaseError, OSError, UnicodeDecodeError) as error:
        print(f"release: {error}", file=sys.stderr)
        return 130 if getattr(error, "interrupted", False) else 1


if __name__ == "__main__":
    sys.exit(main())
