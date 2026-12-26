"""Release branches, Git tags and image labels share one build number per month."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Iterable, List, NamedTuple, Optional, Tuple

from tpotctl import release
from tpotctl.release_git import git

PREFIXES = ("dev", "testing", "stable", "build")
TAG = re.compile(r"^(dev|testing|stable|build)/([0-9]{2}\.[0-9]{2})-b([1-9][0-9]*)$")
MIN_VERSION = "26.12"
BRANCH = re.compile(r"(dev|maint)-(" + release.MONTH_RELEASE + r")")
LABEL = re.compile(release.MONTH_RELEASE + r"-(?:b[1-9][0-9]*|(?:url|dev)\.[0-9]{8}T[0-9]{6})")


class Tag(NamedTuple):
    prefix: str
    version: str
    build: int

    @property
    def name(self) -> str:
        return f"{self.prefix}/{self.label}"

    @property
    def label(self) -> str:
        return f"{self.version}-b{self.build}"


def parse(name: str) -> Optional[Tag]:
    match = TAG.fullmatch(name)
    return Tag(match[1], match[2], int(match[3])) if match else None


def version_key(version: str) -> Tuple[int, int]:
    year, month = version.split(".")
    return int(year), int(month)


def channel_for(prefix: str) -> Optional[str]:
    return None if prefix == "build" else prefix


def prefix_for(branch: Optional[str]) -> str:
    if branch == "main":
        return "testing"
    match = BRANCH.fullmatch(branch or "")
    if not match:
        return "build"
    return "dev" if match[1] == "dev" else "testing"


def version_problem(branch: Optional[str], version: str, reachable: Iterable[Tag]) -> Optional[str]:
    if not release.is_month_release(version):
        return f"version {version} is no YY.MM release"
    if version_key(version) < version_key(MIN_VERSION):
        return f"version {version} is older than {MIN_VERSION}"
    match = BRANCH.fullmatch(branch or "")
    if match and version != match[2]:
        return f"version {version} does not fit branch {branch} (expects {match[2]})"
    if branch == "main":
        newest = max((tag for tag in reachable if tag.prefix == "testing"),
                     key=lambda tag: (version_key(tag.version), tag.build), default=None)
        if newest and version_key(version) < version_key(newest.version):
            return f"version {version} is older than {newest.name} on main"
    return None


def label_problem(label: str) -> Optional[str]:
    if label.startswith("24.04"):
        return f"label {label} is refused: no image label of T-Pot starts with 24.04"
    if re.fullmatch(r"[0-9]{2}\.[0-9]{2}", label):
        return f"label {label} is refused: a bare version is the promotion's label"
    if not LABEL.fullmatch(label):
        return f"label {label} is no build label"
    return None


def next_build(version: str, names: Iterable[str]) -> int:
    return 1 + max((tag.build for tag in map(parse, names) if tag and tag.version == version), default=0)


def remote_tags(root: str, timeout: float = 30) -> List[str]:
    result = git(root, "ls-remote", "--tags", "--refs", "origin", timeout=timeout)
    names = (line.partition("\trefs/tags/")[2] for line in result.stdout.splitlines())
    return [name for name in names if TAG.fullmatch(name)]


def stamp(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S")
