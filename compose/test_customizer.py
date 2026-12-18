import os
import unittest

import yaml

import customizer


class GetHostPortTest(unittest.TestCase):
    def test_host_port_and_protocol(self):
        self.assertEqual(customizer.get_host_port("80:80"), "80/tcp")
        self.assertEqual(customizer.get_host_port("80:8080"), "80/tcp")
        self.assertEqual(customizer.get_host_port("5060:5060/tcp"), "5060/tcp")
        self.assertEqual(customizer.get_host_port("53:53/udp"), "53/udp")
        self.assertEqual(customizer.get_host_port("1234:5678/udp"), "1234/udp")
        self.assertEqual(customizer.get_host_port("127.0.0.1:64298:9200"), "64298/tcp")
        self.assertIsNone(customizer.get_host_port("8080"))


class CheckPortConflictsTest(unittest.TestCase):
    def test_explicit_and_implicit_tcp_conflict(self):
        self.assertTrue(customizer.check_port_conflicts({
            "a": {"ports": ["5060:5060/tcp"]},
            "b": {"ports": ["5060:5060"]},
        }))

    def test_udp_host_port_differs_from_container_port(self):
        self.assertTrue(customizer.check_port_conflicts({
            "a": {"ports": ["1234:5678/udp"]},
            "b": {"ports": ["1234:1234/udp"]},
        }))

    def test_same_port_different_protocol_does_not_conflict(self):
        self.assertFalse(customizer.check_port_conflicts({
            "a": {"ports": ["53:53/udp"]},
            "b": {"ports": ["53:53"]},
        }))

    def test_honeypots_and_sentrypeer_conflict(self):
        config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), customizer.config_filename)
        with open(config_path) as file:
            services = yaml.safe_load(file)["services"]
        self.assertTrue(customizer.check_port_conflicts({
            "honeypots": services["honeypots"],
            "sentrypeer": services["sentrypeer"],
        }))


if __name__ == "__main__":
    unittest.main()
