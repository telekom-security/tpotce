"""The landing page of the web UI (docker/nginx/dist/html): its queries, its colours, and the rules that
keep it safe. The data it shows comes from attackers, so it sets text only, runs no inline code, loads
nothing from elsewhere and checks every file it loads by its hash; the error page is seen before the
login and must not tell that this is a T-Pot.
"""

import base64
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from tpotctl import events, landing, landing_honey  # noqa: E402

ROOT = Path(landing.REPO)
HTML = ROOT / "docker" / "nginx" / "dist" / "html"
CONF = ROOT / "docker" / "nginx" / "dist" / "conf" / "tpotweb.conf"
PAGE = HTML / "index.html"
ERROR = HTML / "error.html"
CSS = HTML / "assets" / "css" / "tpot.css"
JS = sorted((HTML / "assets" / "js").glob("*.js"))

# the links that may leave the page
OUTSIDE = ("https://sicherheitstacho.eu/", "https://github.com/telekom-security/tpotce/",
           "https://github.com/telekom-security/tpotce/blob/master/README.md")
# what the page left behind with the former landing page
GONE = ("assets/js/particles.min.js", "assets/js/particles_conf.js", "assets/js/clock.js", "assets/fonts/awesome")


def read(path):
    return Path(path).read_text(encoding="utf-8")


def walk(node):
    """Every dict in a query, depth first."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


class QueriesTest(unittest.TestCase):

    def test_queries_json_is_the_generated_one(self):
        self.assertEqual(landing.main(["--check"]), 0, "run python3 -m tpotctl.landing")

    def test_every_range_has_its_queries(self):
        data = json.loads(read(landing.QUERIES))
        self.assertIn(data["default"], data["ranges"])
        self.assertEqual(set(data["ranges"]), {r["key"] for r in landing.RANGES})
        for key, r in data["ranges"].items():
            with self.subTest(range=key):
                self.assertEqual(set(r) & {"overview", "sources", "sensors"}, {"overview", "sources", "sensors"})
                self.assertGreater(r["points"], 1)

    def test_only_honeypot_events_count_in_every_range(self):
        for r in landing.RANGES:
            for name, query in (("overview", landing.overview(r)), ("sources", landing.sources(r))):
                with self.subTest(range=r["key"], query=name):
                    clause = query["query"]["bool"]["filter"][1]
                    self.assertIn("terms", clause)
                    allowed = clause["terms"]["type.keyword"]
                    self.assertIn("Cowrie", allowed)
                    self.assertIn("Beelzebub", allowed)
                    for kind in ("NGINX", "Suricata", "P0f", "DdospotTarget", "UnknownService"):
                        self.assertNotIn(kind, allowed)
                    self.assertEqual(clause, events.query()["query"]["bool"]["filter"][1])

    def test_overview_has_fixed_activity_minute_in_every_range(self):
        expected = {"filter": {"range": {"@timestamp": {"gte": "now-60s", "lt": "now"}}}}
        for r in landing.RANGES:
            with self.subTest(range=r["key"]):
                aggs = landing.overview(r)["aggs"]
                self.assertIn("activity", aggs)
                self.assertEqual(aggs["activity"], expected)

    def test_the_sources_are_the_query_of_the_manager(self):
        self.assertEqual(landing.sources(landing.RANGES[0]), events.sources_query(24, 12))


class HoneyAssetsTest(unittest.TestCase):

    SOURCES = (
        Path("docker/nginx/tools/honey-profile-bank.json"),
        Path("docker/nginx/tools/honey_profiles.py"),
        Path("docker/nginx/dist/html/assets/img/tpot_nodrop.svg"),
        Path("docker/nginx/dist/html/assets/img/tpot_drop.svg"),
    )

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        for relative in self.SOURCES:
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)

    def tearDown(self):
        self.temporary.cleanup()

    def test_compacted_profiles_preserve_trajectories_within_budget(self):
        source = json.loads((self.root / self.SOURCES[0]).read_text(encoding="utf-8"))
        original_bytes = {(self.root / path): (self.root / path).read_bytes() for path in self.SOURCES}
        assets = landing_honey.build_assets(self.root)
        self.assertEqual(assets, landing_honey.build_assets(self.root))

        profile_path = self.root / "docker/nginx/dist/html/assets/honey/profiles.json"
        profile_bytes = assets[profile_path]
        self.assertLessEqual(len(gzip.compress(profile_bytes, compresslevel=6)), 1_200_000)
        compact = json.loads(profile_bytes)
        self.assertEqual([family["id"] for family in compact["families"]],
                         [family["id"] for family in source["families"]])
        self.assertEqual(compact["schema"], source["schema"])

        max_coordinate_error = 0.
        for original_family, compact_family in zip(source["families"], compact["families"]):
            self.assertEqual(compact_family["splitTime"], original_family["splitTime"])
            self.assertEqual([frame["time"] for frame in compact_family["frames"]],
                             [frame["time"] for frame in original_family["frames"]])
            self.assertEqual([len(frame["bodies"]) for frame in compact_family["frames"]],
                             [len(frame["bodies"]) for frame in original_family["frames"]])
            profile_pairs = [(original_family["pinchBody"], compact_family["pinchBody"])]
            profile_pairs.extend(
                (old_body, new_body)
                for old_frame, new_frame in zip(original_family["frames"], compact_family["frames"])
                for old_body, new_body in zip(old_frame["bodies"], new_frame["bodies"])
            )
            for old_body, new_body in profile_pairs:
                self.assertEqual(len(old_body), len(new_body))
                for old_point, new_point in zip(old_body, new_body):
                    self.assertTrue(math.isfinite(new_point[0]) and math.isfinite(new_point[1]))
                    self.assertGreaterEqual(new_point[1], 0)
                    max_coordinate_error = max(
                        max_coordinate_error,
                        abs(old_point[0] - new_point[0]),
                        abs(old_point[1] - new_point[1]),
                    )
                self.assertTrue(all(new_body[i][0] < new_body[i + 1][0] for i in range(len(new_body) - 1)))
        self.assertLessEqual(max_coordinate_error, 0.0000500001)
        for path, content in original_bytes.items():
            self.assertEqual(content, path.read_bytes())

    def test_svg_layers_are_safe_and_keep_the_v8_geometry(self):
        assets = landing_honey.build_assets(self.root)
        html = Path("docker/nginx/dist/html")
        geometry = json.loads(assets[self.root / html / "assets/honey/geometry.json"])
        self.assertEqual(geometry["schema"], 1)
        self.assertEqual(set(geometry["layers"]), {"base", "front", "still"})
        self.assertEqual(set(geometry) & {"viewBox", "spoonPath", "glassPath"},
                         {"viewBox", "spoonPath", "glassPath"})

        def parse_layer(name):
            relative = Path(geometry["layers"][name])
            self.assertFalse(relative.is_absolute())
            self.assertTrue(relative.as_posix().startswith("assets/img/"))
            root = ET.fromstring(assets[self.root / html / relative])
            self.assertEqual(root.attrib["viewBox"], geometry["viewBox"])
            for element in root.iter():
                tag = element.tag.rsplit("}", 1)[-1]
                self.assertNotIn(tag.lower(), {"script", "foreignobject"})
                self.assertNotIn("style", element.attrib)
                for key, value in element.attrib.items():
                    if key.endswith("href"):
                        self.assertTrue(value.startswith("#"))
                    self.assertNotRegex(value, r"url\((?!#)")
            return root

        base = parse_layer("base")
        front = parse_layer("front")
        parse_layer("still")
        elements = {element.attrib["id"]: element for element in base.iter() if "id" in element.attrib}
        front_ids = {element.attrib["id"] for element in front.iter() if "id" in element.attrib}
        self.assertEqual(front_ids, set(elements) - {"polygon3801", "path5", "path7"})
        self.assertEqual(geometry["spoonPath"], elements["path37"].attrib["d"])
        self.assertEqual(geometry["glassPath"], elements["path5"].attrib["d"])

    def test_invalid_profile_source_is_rejected_before_assets_are_written(self):
        source = self.root / self.SOURCES[0]
        source.write_text("{invalid json", encoding="utf-8")
        with self.assertRaises((ValueError, json.JSONDecodeError)):
            landing_honey.build_assets(self.root)
        self.assertFalse((self.root / "docker/nginx/dist/html/assets/honey/geometry.json").exists())


class LookTest(unittest.TestCase):

    def test_the_colours_are_the_tokens_of_the_theme(self):
        """theme.py needs Textual, so its colours are read from the source."""
        source = read(ROOT / "tpotctl" / "theme.py")
        tokens = dict(re.findall(r'^([A-Z_]+) = "(#[0-9A-Fa-f]{6})"', source, re.M))
        ok, warn, error = re.search(r'^OK, WARN, ERROR = "(#\w+)", "(#\w+)", "(#\w+)"', source, re.M).groups()
        tokens.update(OK=ok, WARN=warn, ERROR=error)
        css = dict(re.findall(r"--([a-z-]+):\s*(#[0-9A-Fa-f]{6});", read(CSS)))
        for name in ("INK", "COMB", "COMB_LIT", "WAX", "MAGENTA", "PETROL", "GLASS", "MIST", "KEY", "ASH",
                     "OK", "WARN", "ERROR"):
            with self.subTest(token=name):
                self.assertEqual(css[name.lower().replace("_", "-")].upper(), tokens[name].upper())


class PageTest(unittest.TestCase):

    def setUp(self):
        self.page = read(PAGE)

    def test_header_mark_is_local_and_separate_from_the_honey_effect(self):
        header = self.page.split("<header", 1)[1].split("</header>", 1)[0]
        mark = re.search(r'<img\b[^>]*\balt="Telekom"[^>]*>', header)
        self.assertIsNotNone(mark, "missing Telekom mark in the header")
        src = re.search(r'src="(assets/img/[^"]+)"', mark[0])
        self.assertIsNotNone(src)
        self.assertTrue((HTML / src[1]).is_file())
        for link in re.findall(r"<a\b[^>]*>.*?</a>", header, re.S):
            self.assertNotIn(mark[0], link)
        images = re.findall(r'<img\b[^>]*\bclass="([^"]*)"[^>]*src="([^"]+)"[^>]*>', self.page)
        self.assertEqual([src for classes, src in images if "logo" in classes.split()], ["assets/img/logo.webp"])

    def test_every_script_and_stylesheet_is_checked_by_its_hash(self):
        refs = re.findall(r'<(?:script|link)\b[^>]*?(?:src|href)="(assets/(?:js|css)/[^"]+)"[^>]*>', self.page)
        self.assertEqual(sorted(refs), sorted(["assets/css/tpot.css"] + ["assets/js/" + p.name for p in JS]))
        for tag in re.findall(r'<(?:script|link rel="stylesheet")\b[^>]*>', self.page):
            with self.subTest(tag=tag[:60]):
                path = re.search(r'(?:src|href)="([^"]+)"', tag).group(1)
                digest = base64.b64encode(hashlib.sha384((HTML / path).read_bytes()).digest()).decode()
                self.assertIn(f'integrity="sha384-{digest}"', tag,
                              f"{path} changed: openssl dgst -sha384 -binary {path} | openssl base64 -A")
                self.assertIn('crossorigin="anonymous"', tag)

    def test_no_inline_code(self):
        """The CSP allows the files only: no script or style in the page, no style attributes."""
        self.assertIsNone(re.search(r"<script\b(?![^>]*\bsrc=)", self.page))
        self.assertNotIn("<style", self.page)
        self.assertIsNone(re.search(r"\sstyle=", self.page))
        self.assertIsNone(re.search(r"\son[a-z]+=", self.page))
        self.assertNotIn("http-equiv", self.page.lower())

    def test_links_that_leave_the_page(self):
        urls = re.findall(r'(?:src|href)="((?:https?:)?//[^"]+)"', self.page)
        self.assertTrue(urls)
        for url in urls:
            with self.subTest(url=url):
                self.assertIn(url, OUTSIDE)
        for tag in re.findall(r"<a\b[^>]*>", self.page):
            if 'target="_blank"' in tag:
                with self.subTest(tag=tag[:60]):
                    self.assertIn('rel="noopener noreferrer"', tag)

    def test_the_scripts_set_text_only(self):
        forbidden = re.compile(r"\.innerHTML|\.outerHTML|insertAdjacentHTML|document\.write|\beval\s*\(|"
                               r"new Function|setTimeout\(\s*['\"]|setInterval\(\s*['\"]")
        for path in JS:
            with self.subTest(file=path.name):
                text = path.read_bytes()
                self.assertTrue(all(b < 128 for b in text), "only ASCII (escape the rest as \\uXXXX)")
                self.assertIsNone(forbidden.search(text.decode()))

    def test_git_ignores_no_file_of_the_page(self):
        """The .gitignore drops every data/ folder; a file of the page there would be missing in a checkout."""
        if not (ROOT / ".git").exists() or shutil.which("git") is None:
            self.skipTest("no git checkout")
        files = [str(p.relative_to(ROOT)) for p in HTML.rglob("*")
                 if p.is_file() and "cyberchef" not in p.parts and "esvue" not in p.parts and p.name != ".DS_Store"]
        result = subprocess.run(["git", "check-ignore", "--no-index", "--stdin"], cwd=ROOT, input="\n".join(files),
                                capture_output=True, text=True)
        self.assertEqual(result.stdout.split(), [])

    def test_the_former_page_is_gone(self):
        for rel in GONE:
            with self.subTest(path=rel):
                self.assertFalse((HTML / rel).exists())
                self.assertNotIn(rel, self.page)


class ServerTest(unittest.TestCase):

    def setUp(self):
        self.conf = read(CONF)
        self.landing = self.conf[self.conf.index("    location / {"):]
        self.landing = self.landing[:self.landing.index("\n    }\n")]
        self.error = self.conf[self.conf.index("    location = /error.html {"):]
        self.error = self.error[:self.error.index("\n    }\n")]

    def test_the_landing_page_has_its_policy(self):
        for directive in ("default-src 'none'", "script-src 'self'", "style-src 'self'", "connect-src 'self'",
                          "base-uri 'none'", "form-action 'none'", "frame-ancestors 'self'"):
            with self.subTest(directive=directive):
                self.assertIn(directive, self.landing)
        self.assertIn('"Referrer-Policy: no-referrer"', self.landing)
        self.assertIn('"Cache-Control: no-cache"', self.landing)

    def test_no_add_header_in_the_locations_of_the_page(self):
        """An add_header in a location drops every add_header of the server block (HSTS and the rest)."""
        for block in (self.landing, self.error):
            self.assertNotIn("add_header", block)

    def test_the_error_page_is_neutral(self):
        page = read(ERROR)
        self.assertNotRegex(page, re.compile(r"t-?pot|telekom|nginx|honeypot", re.I))
        self.assertNotRegex(page, re.compile(r"<(?:script|img|link|svg)\b", re.I))
        self.assertEqual(set(re.findall(r'echo var="(\w+)"', page)), {"status"})
        self.assertNotRegex(page, re.compile(r"\$(?:uri|request|args|arg_|http_|host)", re.I))
        for directive in ("internal;", "ssi on;", "auth_basic off;"):
            self.assertIn(directive, self.error)

    def test_the_login_survives_the_error_page(self):
        """The redirect of a 401 to the error page drops the challenge of auth_basic; the error page sets it
        again with the same realm, or no browser would ask for the login."""
        realms = set(re.findall(r'^\s*auth_basic\s+"([^"]+)";', self.conf, re.M))
        self.assertEqual(len(realms), 1, realms)
        self.assertIn(f"more_set_headers -s 401 'WWW-Authenticate: Basic realm=\"{realms.pop()}\"';", self.error)

    def test_no_default_page_of_nginx(self):
        """The default error pages name nginx: every status nginx answers itself gets the neutral page."""
        codes = set(re.search(r"^\s*error_page ([\d ]+) /error.html;", self.conf, re.M).group(1).split())
        self.assertLessEqual({"400", "401", "403", "404", "405", "408", "413", "414", "429", "500", "502", "503", "504"},
                             codes)

    def test_the_style_of_the_error_page_is_allowed_by_its_hash(self):
        style = re.search(r"<style>(.*?)</style>", read(ERROR), re.S).group(1)
        digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()
        self.assertIn(f"style-src 'sha256-{digest}'", self.error)


if __name__ == "__main__":
    unittest.main()
