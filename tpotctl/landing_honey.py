"""Generate the landing page's local honey assets from their canonical sources.

The checked-in profile bank is the browser input. The optional scientific
solver in docker/nginx/tools/honey_profiles.py is only for regenerating that
source bank and is not needed to build or run the landing page.
"""

import copy
import gzip
import hashlib
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SVG_NS = "http://www.w3.org/2000/svg"
XML_NS = "http://www.w3.org/XML/1998/namespace"
SVG = "{%s}" % SVG_NS
AMBER = "#c98212"
COORDINATE_PLACES = 4
PROFILE_GZIP_LIMIT = 1_200_000
REMOVED_FRONT_IDS = {"polygon3801", "path5", "path7"}
PRESENTATION_ATTRIBUTES = {
    "alignment-baseline", "baseline-shift", "clip", "clip-path", "clip-rule", "color", "color-interpolation",
    "color-interpolation-filters", "color-rendering", "cursor", "direction", "display", "dominant-baseline",
    "fill", "fill-opacity", "fill-rule", "filter", "flood-color", "flood-opacity", "font-family", "font-size",
    "font-size-adjust", "font-stretch", "font-style", "font-variant", "font-weight", "image-rendering",
    "letter-spacing", "lighting-color", "marker-end", "marker-mid", "marker-start", "mask", "opacity",
    "overflow", "paint-order", "pointer-events", "shape-rendering", "stop-color", "stop-opacity", "stroke",
    "stroke-dasharray", "stroke-dashoffset", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit",
    "stroke-opacity", "stroke-width", "text-anchor", "text-decoration", "transform-origin", "unicode-bidi",
    "visibility", "word-spacing", "writing-mode",
}
NEUTRAL_STYLE_VALUES = {
    "font-feature-settings": {"normal"},
    "font-variant-caps": {"normal"},
    "font-variant-ligatures": {"normal"},
    "font-variant-numeric": {"normal"},
    "line-height": {"1.25"},
    "text-align": {"start"},
}
URL_REFERENCE = re.compile(r"url\(([^)]+)\)")

REPO = Path(__file__).resolve().parent.parent
BANK_SOURCE = Path("docker/nginx/tools/honey-profile-bank.json")
SOLVER_SOURCE = Path("docker/nginx/tools/honey_profiles.py")
NO_DROP_SOURCE = Path("docker/nginx/dist/html/assets/img/tpot_nodrop.svg")
DROP_SOURCE = Path("docker/nginx/dist/html/assets/img/tpot_drop.svg")
HTML = Path("docker/nginx/dist/html")
PROFILE_OUTPUT = HTML / "assets/honey/profiles.json"
GEOMETRY_OUTPUT = HTML / "assets/honey/geometry.json"
BASE_OUTPUT = HTML / "assets/img/tpot-honey-base.svg"
FRONT_OUTPUT = HTML / "assets/img/tpot-honey-front.svg"
STILL_OUTPUT = HTML / "assets/img/tpot-honey-still.svg"


def _finite_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_profile(points: object) -> None:
    if not isinstance(points, list) or len(points) < 3:
        raise ValueError("Profile must contain at least three points")
    previous_y = -math.inf
    for point in points:
        if not isinstance(point, list) or len(point) != 2:
            raise ValueError("Profile points must be [y, radius] pairs")
        y, radius = point
        if not _finite_number(y) or not _finite_number(radius) or radius < 0:
            raise ValueError("Profile coordinates must be finite and radii non-negative")
        if y <= previous_y:
            raise ValueError("Profile y coordinates must be strictly increasing")
        previous_y = y


def _validate_bank(bank: object) -> None:
    if not isinstance(bank, dict) or bank.get("schema") != 1:
        raise ValueError("Profile bank schema must be 1")
    families = bank.get("families")
    if not isinstance(families, list) or not families:
        raise ValueError("Profile bank must contain families")
    ids = set()
    for family in families:
        if not isinstance(family, dict) or not isinstance(family.get("id"), str):
            raise ValueError("Each profile family needs an id")
        if family["id"] in ids:
            raise ValueError("Profile family ids must be unique")
        ids.add(family["id"])
        split_time = family.get("splitTime")
        if not _finite_number(split_time) or split_time <= 0:
            raise ValueError("Profile split times must be finite and positive")
        _validate_profile(family.get("pinchBody"))
        frames = family.get("frames")
        if not isinstance(frames, list) or not frames:
            raise ValueError("Each profile family needs frames")
        previous_time = -math.inf
        split_seen = False
        for frame in frames:
            if not isinstance(frame, dict) or not _finite_number(frame.get("time")):
                raise ValueError("Frame times must be finite")
            time = frame["time"]
            if time <= previous_time:
                raise ValueError("Frame times must be strictly increasing")
            previous_time = time
            bodies = frame.get("bodies")
            expected_bodies = 2 if time >= split_time else 1
            if not isinstance(bodies, list) or len(bodies) != expected_bodies:
                raise ValueError("Frame body count does not match the split time")
            split_seen = split_seen or expected_bodies == 2
            for body in bodies:
                _validate_profile(body)
        if not split_seen or previous_time <= split_time:
            raise ValueError("Profile family must contain a complete post-split trajectory")


def compact_bank(bank: dict) -> dict:
    """Round only axial profile coordinates and radii to four decimal places."""
    _validate_bank(bank)
    compact = copy.deepcopy(bank)
    for family in compact["families"]:
        profiles = [family["pinchBody"]]
        profiles.extend(body for frame in family["frames"] for body in frame["bodies"])
        for points in profiles:
            for point in points:
                point[0] = round(point[0], COORDINATE_PLACES)
                point[1] = round(point[1], COORDINATE_PLACES)
            _validate_profile(points)
    return compact


def _safe_svg_value(value: str) -> None:
    for reference in URL_REFERENCE.findall(value):
        if not reference.strip().startswith("#"):
            raise ValueError("SVG contains an external URL reference")


def _clean_svg(path: Path) -> ET.Element:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise ValueError("Cannot parse SVG source %s: %s" % (path, exc)) from exc
    if root.tag != SVG + "svg" or not root.attrib.get("viewBox"):
        raise ValueError("SVG source must have an SVG root with a viewBox: %s" % path)

    for child in list(root):
        if child.tag.rsplit("}", 1)[-1] in ("metadata", "namedview"):
            root.remove(child)

    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag.lower() in ("script", "foreignobject"):
            raise ValueError("SVG source contains an active or foreign element: %s" % tag)
        for name in list(element.attrib):
            if name.startswith("{"):
                namespace = name[1:].split("}", 1)[0]
                if namespace not in (SVG_NS, XML_NS):
                    del element.attrib[name]
        style = element.attrib.pop("style", "")
        for declaration in style.split(";"):
            if not declaration.strip():
                continue
            if ":" not in declaration:
                raise ValueError("SVG source contains a malformed style declaration")
            name, value = (part.strip() for part in declaration.split(":", 1))
            if name.startswith("-inkscape-"):
                continue
            if name in NEUTRAL_STYLE_VALUES and value in NEUTRAL_STYLE_VALUES[name]:
                continue
            if name not in PRESENTATION_ATTRIBUTES:
                raise ValueError("Unsupported SVG style property: %s" % name)
            element.set(name, value)
        for name, value in element.attrib.items():
            _safe_svg_value(value)
            if name.rsplit("}", 1)[-1] == "href" and not value.startswith("#"):
                raise ValueError("SVG source contains an external href")

    return root


def _ids(root: ET.Element) -> Dict[str, ET.Element]:
    return {element.attrib["id"]: element for element in root.iter() if "id" in element.attrib}


def _serialize_svg(root: ET.Element) -> bytes:
    ET.register_namespace("", SVG_NS)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True, short_empty_elements=True) + b"\n"


def _profile_bytes(bank: dict) -> bytes:
    compact = compact_bank(bank)
    profile_bytes = json.dumps(compact, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    if len(gzip.compress(profile_bytes, compresslevel=6)) > PROFILE_GZIP_LIMIT:
        raise ValueError("Compressed profile bank exceeds the 1,200,000-byte gzip budget")
    return profile_bytes


def _read_sources(root: Path) -> Tuple[dict, ET.Element, ET.Element]:
    bank_path = root / BANK_SOURCE
    solver_path = root / SOLVER_SOURCE
    try:
        bank = json.loads(bank_path.read_text(encoding="utf-8"))
        solver_digest = hashlib.sha256(solver_path.read_bytes()).hexdigest()
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Cannot read honey source %s: %s" % (bank_path, exc)) from exc
    metadata = bank.get("generator") if isinstance(bank, dict) else None
    if not isinstance(metadata, dict) or metadata.get("sha256") != solver_digest:
        raise ValueError("Profile bank generator hash does not match %s" % solver_path)
    return bank, _clean_svg(root / NO_DROP_SOURCE), _clean_svg(root / DROP_SOURCE)


def build_assets(root: Path) -> Dict[Path, bytes]:
    """Return all validated generated outputs without writing to the source tree."""
    root = Path(root)
    bank, base, drop = _read_sources(root)
    profile_bytes = _profile_bytes(bank)
    base_ids = _ids(base)
    if not REMOVED_FRONT_IDS.issubset(base_ids):
        raise ValueError("No-drop SVG is missing required foreground elements")
    if "path37" not in base_ids or "path5" not in base_ids:
        raise ValueError("No-drop SVG is missing spoon or glass geometry")

    front = copy.deepcopy(base)
    front_ids = _ids(front)
    for element_id in REMOVED_FRONT_IDS:
        parent = next((node for node in front.iter() if front_ids[element_id] in list(node)), None)
        if parent is None:
            raise ValueError("Cannot find parent for SVG foreground element %s" % element_id)
        parent.remove(front_ids[element_id])

    drop_ids = _ids(drop)
    added_path_ids = {
        element_id for element_id, element in drop_ids.items()
        if element_id not in base_ids and element.tag == SVG + "path"
    }
    if not added_path_ids:
        raise ValueError("Drop SVG has no additional honey path")
    still = copy.deepcopy(drop)
    for element_id, element in _ids(still).items():
        if element_id in added_path_ids:
            element.set("fill", AMBER)

    geometry = {
        "schema": 1,
        "viewBox": base.attrib["viewBox"],
        "spoonPath": base_ids["path37"].attrib.get("d"),
        "glassPath": base_ids["path5"].attrib.get("d"),
        "layers": {
            "base": "assets/img/tpot-honey-base.svg",
            "front": "assets/img/tpot-honey-front.svg",
            "still": "assets/img/tpot-honey-still.svg",
        },
    }
    if not geometry["spoonPath"] or not geometry["glassPath"]:
        raise ValueError("SVG spoon or glass path is empty")
    geometry_bytes = (json.dumps(geometry, indent=2, ensure_ascii=True) + "\n").encode("ascii")

    outputs = {
        root / PROFILE_OUTPUT: profile_bytes,
        root / GEOMETRY_OUTPUT: geometry_bytes,
        root / BASE_OUTPUT: _serialize_svg(base),
        root / FRONT_OUTPUT: _serialize_svg(front),
        root / STILL_OUTPUT: _serialize_svg(still),
    }
    return outputs


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv not in ([], ["--check"]):
        print("usage: python3 -m tpotctl.landing_honey [--check]", file=sys.stderr)
        return 2
    check = argv == ["--check"]
    try:
        outputs = build_assets(REPO)
    except (OSError, ValueError) as exc:
        print("honey assets: %s" % exc, file=sys.stderr)
        return 1

    mismatched = []
    for path, content in outputs.items():
        if check:
            try:
                same = path.read_bytes() == content
            except OSError:
                same = False
            if not same:
                mismatched.append(path)
            continue
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        except OSError as exc:
            print("honey assets: cannot write %s: %s" % (path, exc), file=sys.stderr)
            return 1

    if check:
        if mismatched:
            for path in mismatched:
                print("not generated: %s" % path.relative_to(REPO), file=sys.stderr)
            return 1
        print("honey assets are generated")
        return 0

    for path, content in outputs.items():
        print("wrote %s (%d bytes)" % (path.relative_to(REPO), len(content)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
