"""customizer_core: resolution, checks, rendering and rebuild.

Run from the repository root: python3 -m unittest discover compose/tests
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml  # noqa: E402

import customizer_core as core  # noqa: E402
from tpotctl import generated  # noqa: E402

CUSTOMIZER = os.path.join(core.COMPOSE_DIR, "customizer.py")


def errors(result, kind=None):
    return [f.text for f in result.errors if kind in (None, f.kind)]


class CoreTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.catalog = core.Catalog()

    def resolve(self, base, add=(), remove=(), ports=None, **kwargs):
        return core.resolve(self.catalog, core.Selection(base, list(add), list(remove), dict(ports or {})), **kwargs)

    # editions ---------------------------------------------------------------

    def test_every_edition_renders_unchanged(self):
        for edition, compose in self.catalog.editions.items():
            with self.subTest(edition=edition):
                result = self.resolve(edition)
                self.assertEqual(errors(result), [])
                data = yaml.safe_load(core.render(self.catalog, result))
                self.assertEqual(sorted(data["services"]), sorted(compose.services))
                for name, definition in compose.services.items():
                    self.assertEqual(data["services"][name], definition, name)
                self.assertEqual(data.get("networks"), compose.data.get("networks"))

    def test_shared_writer_stamps_ui_output_without_breaking_rebuild(self):
        text = core.render(self.catalog, self.resolve("STANDARD", remove=["cowrie"]))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(core.shutil, "which", return_value=None):
            path = os.path.join(tmp, "custom.yml")
            core.write_output(text, path)
            with open(path, encoding="utf-8") as handle:
                written = handle.read()
        self.assertTrue(generated.configuration_is_current(written, core.REPO_DIR, "compose"))
        self.assertTrue(core.checksum_ok(written))
        self.assertEqual(core.parse_header(written).remove, ["cowrie"])

    @unittest.skipUnless(shutil.which("docker"), "Docker Compose is not installed")
    def test_compose_validation_before_runtime_env_exists(self):
        with tempfile.TemporaryDirectory() as repo:
            with open(os.path.join(repo, "env.example"), "w", encoding="utf-8") as out:
                out.write("TAG=1\n")
            path = os.path.join(repo, "custom.yml")
            text = 'services:\n  demo:\n    image: "example/test:${TAG}"\n    env_file: .env\n'
            with open(path, "w", encoding="utf-8") as out:
                out.write(text)
            self.assertIsNone(core.compose_check(path, repo))
            self.assertFalse(os.path.exists(os.path.join(repo, ".env")))
            with open(path, "w", encoding="utf-8") as out:
                out.write(text + "    not_a_service_option: true\n")
            self.assertIsNotNone(core.compose_check(path, repo))

    # resolution -------------------------------------------------------------

    def test_logstash_pulls_elasticsearch_on_a_hive(self):
        result = self.resolve("STANDARD", remove=["elasticsearch"])
        self.assertTrue(any("elasticsearch cannot be removed, logstash needs it" in e for e in errors(result)))

    def test_sensor_has_no_hive_services(self):
        result = self.resolve("SENSOR")
        self.assertNotIn("elasticsearch", result.services)
        self.assertIn("fluentbit", result.services)
        self.assertFalse(self.catalog.offered("SENSOR", "kibana"))
        self.assertTrue(errors(self.resolve("SENSOR", add=["kibana"]), "service"))

    def test_sensor_base_gets_fluentbit(self):
        self.assertTrue(core.sensor_base("SENSOR"))
        self.assertFalse(core.sensor_base("STANDARD"))
        result = self.resolve("SENSOR")
        self.assertIn("fluentbit", result.services)
        self.assertNotIn("logstash", result.services)
        self.assertTrue(self.catalog.offered("SENSOR", "fluentbit"))
        self.assertFalse(self.catalog.offered("SENSOR", "logstash"))

    def test_hive_base_gets_logstash(self):
        for base in ("STANDARD", "MINI", "LLM", "MOBILE", "TARPIT"):
            with self.subTest(base=base):
                result = self.resolve(base)
                self.assertIn("logstash", result.services)
                self.assertNotIn("fluentbit", result.services)
                self.assertFalse(self.catalog.offered(base, "fluentbit"))

    def test_logstash_on_sensor_is_error(self):
        result = self.resolve("SENSOR", add=["logstash"])
        self.assertEqual(errors(result, "base"),
                         ["logstash does not run on the SENSOR edition, a SENSOR sends its logs with fluentbit"])
        self.assertEqual(errors(result, "service"), [])

    def test_fluentbit_on_hive_is_error(self):
        result = self.resolve("STANDARD", add=["fluentbit"])
        self.assertEqual(errors(result, "base"),
                         ["fluentbit does not run on the STANDARD edition, a HIVE sends its logs with logstash"])

    def test_required_scoped_to_base(self):
        self.assertEqual(errors(self.resolve("STANDARD", remove=["fluentbit"])), [])
        self.assertEqual(errors(self.resolve("SENSOR", remove=["logstash"])), [])
        self.assertTrue(errors(self.resolve("SENSOR", remove=["fluentbit"]), "dependency"))
        self.assertTrue(errors(self.resolve("STANDARD", remove=["logstash"]), "dependency"))
        self.assertTrue(self.catalog.required("SENSOR", "fluentbit"))
        self.assertFalse(self.catalog.required("SENSOR", "logstash"))
        self.assertFalse(self.catalog.required("STANDARD", "fluentbit"))

    def test_attack_map_brings_its_helpers(self):
        result = self.resolve("STANDARD", remove=["map_data", "map_redis"])
        self.assertTrue(errors(result, "dependency"))

    def test_required_cannot_be_removed(self):
        self.assertTrue(errors(self.resolve("STANDARD", remove=["tpotinit"]), "dependency"))

    def test_declared_conflict(self):
        self.assertEqual(errors(self.resolve("STANDARD", add=["glutton"]), "conflict"),
                         ["glutton and honeytrap cannot run at the same time"])

    def test_llm_honeypot_outside_its_edition_warns(self):
        result = self.resolve("STANDARD", add=["beelzebub"], ports={("beelzebub", 22, "tcp"): 2223})
        self.assertEqual(errors(result), [])
        texts = [f.text for f in result.warnings if f.kind == "edition"]
        self.assertEqual(len(texts), 1, texts)
        self.assertTrue("beelzebub belongs to the LLM edition" in texts[0], texts[0])
        self.assertTrue("BEELZEBUB_LLM_" in texts[0], texts[0])
        self.assertEqual([f for f in self.resolve("LLM").warnings if f.kind == "edition"], [])

    def test_removed_mac_win_edition_says_why(self):
        with self.assertRaises(core.CustomizerError) as caught:
            core.resolve(self.catalog, core.Selection("MAC_WIN"), strict=False)
        self.assertIn("Linux only", str(caught.exception))
        self.assertIn("STANDARD", str(caught.exception))

    def test_unknown_service_strict_and_lenient(self):
        self.assertTrue(errors(self.resolve("STANDARD", add=["nope"])))
        lenient = self.resolve("STANDARD", add=["nope"], strict=False)
        self.assertEqual(errors(lenient), [])
        self.assertTrue(lenient.warnings)
        self.assertEqual(lenient.selection.add, [])

    # ports ------------------------------------------------------------------

    def test_port_parsing(self):
        port = core.parse_port("161:161/udp")
        self.assertEqual((port.host, port.container, port.proto), (161, 161, "udp"))
        port = core.parse_port("127.0.0.1:64305:64305")
        self.assertEqual((port.ip, port.host, port.proto), ("127.0.0.1", 64305, "tcp"))
        self.assertIsNone(core.parse_port("8080"))
        for bad in ("1000-1010:1000-1010", "${PORT}:80", "80:80/sctp"):
            with self.assertRaises(core.CustomizerError):
                core.parse_port(bad)

    def test_tcp_and_udp_do_not_clash(self):
        self.assertFalse(core.parse_port("5060:5060/tcp").overlaps(core.parse_port("5060:5060/udp")))
        self.assertTrue(core.parse_port("80:80").overlaps(core.parse_port("127.0.0.1:80:8080")))
        self.assertFalse(core.parse_port("127.0.0.1:80:80").overlaps(core.parse_port("127.0.0.2:80:80")))

    def test_port_conflict_and_suggestions(self):
        selection = core.Selection("MINI", add=["wordpot"])
        self.assertEqual(errors(core.resolve(self.catalog, selection), "port"),
                         ["port 80/tcp is used by honeypots and wordpot"])
        options = core.suggestions(self.catalog, selection, "wordpot")
        self.assertTrue(options)
        selection.ports.update(options[0][1])
        self.assertEqual(errors(core.resolve(self.catalog, selection)), [])

    def test_edition_variant_is_suggested(self):
        # wordpot from the catalog on 80 next to hellpot: STANDARD puts it on 8080
        selection = core.Selection("TARPIT", add=["wordpot"], remove=["go-pot"])
        labels = dict(core.suggestions(self.catalog, selection, "wordpot"))
        self.assertEqual(list(labels), ["host ports as in STANDARD, SENSOR, MOBILE"])
        self.assertEqual(list(labels.values()), [{("wordpot", 80, "tcp"): 8080}])

    def test_override_by_original_host_port(self):
        # log4pot maps five host ports to container port 8080
        result = self.resolve("STANDARD", add=["log4pot"], ports={
            ("log4pot", 80, "tcp"): None, ("log4pot", 443, "tcp"): None, ("log4pot", 8080, "tcp"): 8090,
            ("log4pot", 9200, "tcp"): None})
        self.assertEqual(errors(result), [])
        self.assertEqual([p.raw for p in result.ports["log4pot"]], ["8090:8080", "25565:8080"])
        data = yaml.safe_load(core.render(self.catalog, result))
        self.assertEqual(data["services"]["log4pot"]["ports"], ["8090:8080", "25565:8080"])

    def test_dropping_all_ports_removes_the_key(self):
        result = self.resolve("STANDARD", ports={("wordpot", 8080, "tcp"): None})
        self.assertEqual(errors(result), [])
        data = yaml.safe_load(core.render(self.catalog, result))
        self.assertNotIn("ports", data["services"]["wordpot"])

    def test_unknown_override(self):
        self.assertTrue(errors(self.resolve("STANDARD", ports={("wordpot", 1, "tcp"): 2}), "port"))

    def test_ciscoasa_old_ike_override_is_warned_and_dropped(self):
        for override in (15500, None):
            result = self.resolve("STANDARD", ports={("ciscoasa", 5000, "udp"): override}, strict=False)
            self.assertEqual(errors(result), [])
            self.assertTrue(any("5000/udp, override left out" in f.text for f in result.warnings))
            self.assertNotIn(("ciscoasa", 5000, "udp"), result.selection.ports)
            self.assertEqual({(p.host, p.container, p.proto) for p in result.ports["ciscoasa"]},
                             {(500, 500, "udp"), (4500, 4500, "udp"), (8443, 8443, "tcp")})

    def test_override_syntax(self):
        self.assertEqual(core.parse_overrides("wordpot:80=8080,sentrypeer:5060/udp=-"),
                         {("wordpot", 80, "tcp"): 8080, ("sentrypeer", 5060, "udp"): None})
        for bad in ("wordpot=8080", "wordpot:80=99999", "wordpot:80=127.0.0.1:80"):
            with self.assertRaises(core.CustomizerError):
                core.parse_overrides(bad)

    # networks ---------------------------------------------------------------

    def test_network_limit_counts_default_network(self):
        result = self.resolve("SENSOR")
        self.assertIn("default", result.networks)                 # fluentbit has no networks there
        self.assertTrue(errors(self.resolve("SENSOR", max_networks=len(result.networks) - 1), "network"))
        self.assertEqual(errors(self.resolve("SENSOR", max_networks=len(result.networks))), [])

    def test_network_limit_is_checked_for_the_whole_catalog(self):
        # the honeypots share honeypot_local, the whole catalogue fits into a few networks
        everything = [n for n in self.catalog.order if not self.catalog.flag(n, "hidden")]
        result = self.resolve("STANDARD", add=everything, remove=["glutton"])
        self.assertLessEqual(len(result.networks), 6)
        self.assertEqual(errors(result, "network"), [])
        self.assertTrue(errors(self.resolve("STANDARD", add=everything, remove=["glutton"],
                                            max_networks=len(result.networks) - 1), "network"))

    # rendering --------------------------------------------------------------

    def test_render_keeps_comments_and_drops_banners_and_meta(self):
        text = core.render(self.catalog, self.resolve("STANDARD", add=["ddospot"], remove=["honeytrap"]))
        self.assertIn("# Ddospot service", text)
        self.assertIn("# SentryPeer service", text)
        self.assertIn('#     - "127.0.0.1:8082:8082"', text)         # commented option inside the block
        self.assertIn("#     - ${TPOT_DATA_PATH}/dicompot/images", text)  # trailing comment of a block
        self.assertNotIn("x-tpot", text)
        self.assertNotIn("#### DEV", text)
        self.assertNotIn("#### /ELK", text)
        self.assertIn("#### Conpot (ICS)", text)
        self.assertNotIn("\n  honeytrap:", text)
        for line in text.split("\n"):
            self.assertFalse(line.startswith("   ") and line.strip().endswith(":") and line.startswith("  honeytrap"))

    def test_render_keeps_dionaea_resource_limits(self):
        limits = {"mem_limit": "1g", "memswap_limit": "1g", "pids_limit": 256, "cpus": 1}
        cases = (("TARPIT", ["dionaea"], ["heralding"], {}),    # added from the catalogue
                 ("STANDARD", [], [], {}),                      # taken over from the edition
                 ("STANDARD", [], [], {("dionaea", 445, "tcp"): 4445}))
        for base, add, remove, ports in cases:
            with self.subTest(base=base, add=add, ports=ports):
                result = self.resolve(base, add=add, remove=remove, ports=ports)
                self.assertEqual(errors(result), [])
                service = yaml.safe_load(core.render(self.catalog, result))["services"]["dionaea"]
                for key, value in limits.items():
                    self.assertEqual(service.get(key), value, key)
                self.assertIn("/tmp:uid=2000,gid=2000,size=16m", service.get("tmpfs") or [])

    def test_customizer_output_limits_every_log(self):
        expected = {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}}
        for base, add, remove in (("SENSOR", [], ["ewsposter"]), ("STANDARD", ["ddospot"], [])):
            with self.subTest(base=base, add=add, remove=remove):
                result = self.resolve(base, add=add, remove=remove)
                self.assertEqual(errors(result), [])
                services = yaml.safe_load(core.render(self.catalog, result))["services"]
                for name in add:
                    self.assertIn(name, services)
                for name in remove:
                    self.assertNotIn(name, services)
                for name, service in services.items():
                    self.assertEqual(service.get("logging"), expected, name)

    def test_split_entries(self):
        lines = ["#### Banner", "# Alpha", "  alpha:", "    image: a", "#    x: 1", "    y: 2", "", "# trailing",
                 "", "## Beta", "  beta:", "    image: b", "#### /End", ""]
        blocks = core._split_entries(lines)
        self.assertEqual(blocks["alpha"], ["# Alpha", "  alpha:", "    image: a", "#    x: 1", "    y: 2", "",
                                           "# trailing"])
        self.assertEqual(blocks["beta"], ["## Beta", "  beta:", "    image: b"])

    def test_strip_nested_x_tpot(self):
        block = ["  a:", "    x-tpot:", "      group: tools", "      description: x", "    image: a"]
        self.assertEqual(core._strip_xtpot(block), ["  a:", "    image: a"])

    def test_header_and_checksum(self):
        result = self.resolve("STANDARD", add=["citrixhoneypot"], remove=["honeytrap"],
                              ports={("citrixhoneypot", 443, "tcp"): 8444})
        text = core.render(self.catalog, result)
        self.assertTrue(text.startswith("# T-Pot: CUSTOM\n"))
        self.assertTrue(core.checksum_ok(text))
        self.assertFalse(core.checksum_ok(text.replace("restart: always", "restart: no", 1)))
        selection = core.parse_header(text)
        self.assertEqual((selection.base, selection.add, selection.remove), ("STANDARD", ["citrixhoneypot"],
                                                                            ["honeytrap"]))
        self.assertEqual(selection.ports, {("citrixhoneypot", 443, "tcp"): 8444})
        self.assertIsNone(core.parse_header("# T-Pot: CUSTOM EDITION\nnetworks:\n"))
        self.assertIsNone(core.parse_header("# T-Pot: STANDARD\n"))

    def test_a_comment_of_your_own_above_the_header_keeps_the_edition(self):
        """The first "# T-Pot:" line of the leading comment block names the edition (as update.sh)."""
        text = core.render(self.catalog, self.resolve("MINI", add=["citrixhoneypot"]))
        mine = "# e2e-marker\n\n" + text
        selection = core.parse_header(mine)
        self.assertEqual((selection.base, selection.add), ("MINI", ["citrixhoneypot"]))
        self.assertTrue(core.checksum_ok(mine))                      # the checksum covers the body only
        self.assertEqual(core.edition_of(mine.split("\n")), "CUSTOM")
        self.assertEqual(core.edition_of("# mine\n# T-Pot: STANDARD\nservices: {}\n".split("\n")), "STANDARD")
        # after the first line that is neither empty nor a comment it names nothing
        late = "services: {}\n# T-Pot: STANDARD\n"
        self.assertEqual(core.edition_of(late.split("\n")), "")
        self.assertIsNone(core.parse_header("networks: {}\n" + text))
        # the first "# T-Pot:" line counts, also when it names no edition
        self.assertEqual(core.edition_of("# T-Pot: the platform\n# T-Pot: STANDARD\n".split("\n")), "")
        with tempfile.TemporaryDirectory() as repo:
            with open(os.path.join(repo, "docker-compose.yml"), "w", encoding="utf-8") as out:
                out.write(mine)
            edition, selection = core.current_edition(repo)
            self.assertEqual((edition, selection.base), ("CUSTOM", "MINI"))
            self.assertEqual(core.load_compose(os.path.join(repo, "docker-compose.yml")).edition, "CUSTOM")

    def test_checksum_matches_bash(self):
        text = core.render(self.catalog, self.resolve("MINI"))
        with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as handle:
            handle.write(text)
        try:
            tool = "sha256sum" if subprocess.call(["sh", "-c", "command -v sha256sum >/dev/null"]) == 0 \
                else "shasum -a 256"
            out = subprocess.check_output(
                ["sh", "-c", f"sed '1,/^# customizer: sha256=/d' '{handle.name}' | {tool}"],
                universal_newlines=True)
            expected = [line for line in text.split("\n") if line.startswith("# customizer: sha256=")][0]
            self.assertEqual(out.split()[0], expected.split("=", 1)[1])
        finally:
            os.unlink(handle.name)

    def test_rebuild_is_idempotent_and_drops_gone_services(self):
        text = core.render(self.catalog, self.resolve("STANDARD", add=["ddospot"]))
        selection = core.parse_header(text)
        again = core.render(self.catalog, core.resolve(self.catalog, selection, strict=False))
        self.assertEqual(text, again)
        selection.add.append("spiderfoot")
        result = core.resolve(self.catalog, selection, strict=False)
        self.assertEqual(errors(result), [])
        self.assertEqual(core.render(self.catalog, result), text)


class CliTest(unittest.TestCase):

    def test_check_install_rejects_incompatible_mobile_before_copy(self):
        import customizer
        from pathlib import Path
        mobile = Path(core.COMPOSE_DIR, "mobile.yml").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "input.yml")
            path.write_text(mobile)
            check = ["--check-install", str(path), "--tpot-type"]
            self.assertEqual(customizer.main(check + ["MOBILE"]), 0)
            self.assertNotEqual(customizer.main(check + ["HIVE"]), 0)
            for text in (mobile.replace("  logstash:", "  other:"),
                         mobile.replace("\n  logstash:\n", "\n  logstash:\n    command: ['-f', 'sensors.conf']\n"),
                         mobile.replace("TPOT_TYPE=${TPOT_TYPE:-MOBILE}", "TPOT_TYPE=HIVE"),
                         mobile + "\n  nginx: {}\n"):
                path.write_text(text)
                self.assertNotEqual(customizer.main(check + ["MOBILE"]), 0)

    def test_mobile_create_rebuild_and_conflicts(self):
        import customizer
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(core, "env_value", return_value="HIVE"), \
                mock.patch.object(core.shutil, "which", return_value=None):
            out = Path(tmp, "custom.yml")
            with mock.patch.object(customizer.say, "hint") as hint:
                self.assertEqual(customizer.main(["--base", "mobile", "--port", "cowrie:22=2222", "-o", str(out)]), 0)
                self.assertIn("-t m", " ".join(hint.call_args.args))
            text = out.read_text()
            self.assertTrue(core.Catalog().required("MOBILE", "logstash"))
            self.assertEqual(customizer.main(["--rebuild", str(out)]), 0)
            self.assertEqual(out.read_text(), text)
            self.assertIn("2222:22", text)
            self.assertNotIn("64305:64305", text)
            self.assertEqual(core.parse_header(out.read_text()).base, "MOBILE")
            for service in ("nginx", "kibana", "map_web", "fluentbit"):
                before = out.read_bytes()
                self.assertNotEqual(customizer.main(["--base", "mobile", "--add", service, "-o", str(out)]), 0)
                self.assertEqual(out.read_bytes(), before)
            # A hand edit can introduce a forbidden receiver without touching the selection header.
            edited = text + "\n  nginx: {}\n"
            out.write_text(edited)
            self.assertNotEqual(customizer.main(["--rebuild", str(out)]), 0)
            self.assertEqual(out.read_text(), edited)

    def run_cli(self, *args):
        proc = subprocess.run([sys.executable, CUSTOMIZER] + list(args), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                              env=dict(os.environ, PATH="/usr/bin:/bin"))   # no docker: no compose check
        return proc.returncode, proc.stdout + proc.stderr

    def test_headless_rebuild_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "custom.yml")
            code, text = self.run_cli("--base", "standard", "--add", "citrixhoneypot", "-o", out)
            self.assertEqual(code, 1, text)
            self.assertIn("port 443/tcp", text)
            self.assertFalse(os.path.exists(out))
            code, text = self.run_cli("--base", "standard", "--add", "citrixhoneypot",
                                      "--port", "citrixhoneypot:443=8444", "-o", out)
            self.assertEqual(code, 0, text)
            with open(out, encoding="utf-8") as handle:
                first = handle.read()
            self.assertTrue(generated.configuration_is_current(first, core.REPO_DIR, "compose"))
            edited = first.replace("\n  citrixhoneypot:\n", "\n  citrixhoneypot: # local note\n")
            self.assertTrue(generated.configuration_is_current(edited, core.REPO_DIR, "compose"))
            code, text = self.run_cli("--rebuild", out)
            self.assertEqual(code, 0, text)
            with open(out, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), first)
            standard = self.run_cli("--rebuild", os.path.join(core.COMPOSE_DIR, "standard.yml"))
            self.assertEqual(standard[0], 2)

    def test_rebuild_reports_swap(self):
        catalog = core.Catalog()
        sensor = core.render(catalog, core.resolve(catalog, core.Selection("SENSOR", add=["glutton"],
                                                                                      remove=["honeytrap"])))
        self.assertIn("\n  fluentbit:\n", sensor)
        # a SENSOR file of an earlier release: Logstash where Fluent Bit is now
        old = sensor.replace("\n  fluentbit:\n", "\n  logstash:\n", 1)
        swap = "logstash replaced by fluentbit: a SENSOR sends its logs with Fluent Bit"
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "custom.yml")
            with open(path, "w", encoding="utf-8") as out:
                out.write(old)
            code, text = self.run_cli("--rebuild", path)
            self.assertEqual(code, 0, text)
            self.assertIn(swap, text)
            with open(path, encoding="utf-8") as handle:
                rebuilt = yaml.safe_load(handle)["services"]
            self.assertIn("fluentbit", rebuilt)
            self.assertNotIn("logstash", rebuilt)
            hive = core.render(catalog, core.resolve(catalog, core.Selection("STANDARD", remove=["cowrie"])))
            with open(path, "w", encoding="utf-8") as out:
                out.write(hive)
            code, text = self.run_cli("--rebuild", path)
            self.assertEqual(code, 0, text)
            self.assertNotIn(swap, text)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(generated.without_stamp(handle.read()), hive)

    def test_text_mode_quits_on_eof(self):
        code, text = self.run_cli("--text")
        self.assertEqual(code, 0, text)
        self.assertIn("Nothing written", text)


if __name__ == "__main__":
    unittest.main()
