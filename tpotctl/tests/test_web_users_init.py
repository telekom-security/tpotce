"""The passwd files tpotinit writes from WEB_USER / LS_WEB_USER (create_web_users of
docker/tpotinit/dist/entrypoint.sh): a line whose user the .env no longer names is kept in
<file>.lost, never twice, and the file is written in place. The functions run with the bash of
this host on a temporary data folder; base64 is a stub on PATH (the -w0 of GNU and busybox is
not there on macOS). The smoke test docker/_tests/tests/tpotinit_users.sh runs them in the image."""
import base64
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "docker" / "tpotinit" / "dist" / "entrypoint.sh"
ENV_VALIDATE = ROOT / "docker" / "tpotinit" / "dist" / "bin" / "env_validate.sh"
FUNCTIONS = ("write_passwd_file", "create_web_users", "web_users_hint")

ALICE = "alice:$2y$05$aliceshashaliceshashaliceshashaliceshashaliceshash"
BOB = "bob:$apr1$bobsalt$bobshashbobshash"
OTTER = "sensor-otter:$2y$05$otterhashotterhashotterhashotterhashotterhash"
LYNX = "sensor-lynx:$apr1$lynxsalt$lynxhashlynxhash"


def entry(line):
    return base64.b64encode(line.encode()).decode()


def functions():
    text = ENTRYPOINT.read_text()
    # the hash formats T-Pot takes, as the entrypoint has them from env_validate.sh
    validate = ENV_VALIDATE.read_text()
    found = [re.search(r"^myENV_HTPASSWD=.*$", validate, re.M).group(),
             re.search(r"^fuCOMPOSE_HAS\(\) \{.*?^\}", validate, re.M | re.S).group()]
    for name in FUNCTIONS:
        match = re.search(rf"^{name}\(\) \{{.*?^\}}", text, re.M | re.S)
        assert match, name
        found.append(match.group())
    return "\n".join(found).replace("/opt/tpot/bin/nginx_passwd.py", str(ENV_VALIDATE.with_name("nginx_passwd.py")))


class WebUsersInitTest(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name) / "data"
        (self.data / "nginx" / "conf").mkdir(parents=True)
        self.nginx = self.data / "nginx" / "conf" / "nginxpasswd"
        self.lsweb = self.data / "nginx" / "conf" / "lswebpasswd"
        for path in (self.nginx, self.lsweb):
            path.write_text("")
        self.bin = Path(folder.name) / "bin"
        self.bin.mkdir()
        stub = self.bin / "base64"
        stub.write_text(f"#!/bin/sh\nexec {sys.executable} -c 'import base64,sys; "
                        f"sys.stdout.buffer.write(base64.b64decode(sys.stdin.buffer.read()))'\n")
        stub.chmod(0o755)
        self.compose = Path(folder.name) / "docker-compose.yml"
        self.compose.write_text("services:\n  nginx:\n    image: x\n")

    def run_init(self, web="", lsweb="", kind="HIVE", command=None, code=0, compose=None):
        script = functions() + "\n" + (command or f'create_web_users "{self.data}"') + "\n"
        environ = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", WEB_USER=web, LS_WEB_USER=lsweb,
                       TPOT_TYPE=kind, COMPOSE=str(compose or self.compose))
        done = subprocess.run(["bash", "-c", script], env=environ, capture_output=True, text=True)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout

    def lost(self, path):
        lost = Path(f"{path}.lost")
        return lost.read_text() if lost.exists() else None

    def test_mobile_leaves_existing_and_absent_password_files_alone(self):
        self.nginx.write_text(ALICE)
        self.lsweb.unlink()
        self.run_init(kind="MOBILE")
        self.assertEqual(self.nginx.read_text(), ALICE)
        self.assertFalse(self.lsweb.exists())

    def test_first_mobile_then_first_hive_on_the_same_data(self):
        # Run the real data-folder branch, replacing only the container/system commands.
        text = ENTRYPOINT.read_text().split("# Data folder management\n")[1].split("# A hold of ewsposter")[0]
        clean = r'''
            figlet() { :; }
            uuidgen() { echo first-uuid; }
            openssl() {
              while (( $# )); do case "$1" in -keyout|-out) echo generated > "$2";; esac; shift; done
            }
            ip() { echo 'inet 192.0.2.1/24 brd'; }
        '''
        text = (text.replace("/opt/tpot/bin/clean.sh", "clean").replace("/sbin/ip", "ip")
                .replace("/opt/tpot/bin/kibana_objects.py", str(ROOT / "tpotctl/kibana_objects.py"))
                .replace("/opt/tpot/bin/nginx_passwd.py", str(ENV_VALIDATE.with_name("nginx_passwd.py")))
                .replace("/data", str(self.data)))
        cleaner = (ENTRYPOINT.parent / "bin/clean.sh").read_text()
        nginx = re.search(r"^fuNGINX \(\) \{.*?^\}", cleaner, re.M | re.S).group()
        dispatch = next(line for line in cleaner.splitlines() if "fuNGINX" in line and "()" not in line)
        clean += "\nchown() { :; }\nfuDATA_WEB_MODES() { :; }\n" + nginx.replace("/data/", f"{self.data}/")
        clean += "\nclean() { " + dispatch + "\n}\n"
        text = functions().replace(":-/data", f":-{self.data}") + "\n" + clean + text
        env = dict(os.environ, COMPOSE=str(self.compose), WEB_USER="", LS_WEB_USER="")

        def start(role):
            done = subprocess.run(["bash", "-c", text], env=dict(env, TPOT_TYPE=role),
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertFalse(done.stderr, done.stderr)

        self.nginx.unlink()
        self.lsweb.unlink()
        self.compose.write_text("services:\n  elasticsearch:\n")
        start("MOBILE")
        self.assertFalse(self.nginx.exists())
        self.assertFalse((self.data / "nginx/cert").exists())
        pending = self.data / "kibana_objects/pending"
        self.assertFalse(pending.exists())
        self.compose.write_text("services:\n  nginx:\n  kibana:\n")
        (self.data / "uuid").write_text("keep")
        start("HIVE")
        cert = self.data / "nginx/cert/nginx.crt"
        self.assertTrue(cert.exists())
        self.assertTrue(pending.exists())
        self.assertTrue(self.nginx.exists())
        cert.write_text("custom")
        pending.write_text("already pending")
        start("HIVE")
        self.assertEqual(cert.read_text(), "custom")
        self.assertEqual(pending.read_text(), "already pending")
        self.assertEqual((self.data / "uuid").read_text(), "keep")

    def test_the_files_come_from_the_env(self):
        out = self.run_init(web=f"{entry(ALICE)} {entry(BOB + chr(10) + chr(10))}", lsweb=entry(OTTER))
        self.assertEqual(self.nginx.read_text(), f"{ALICE}\n{BOB}\n")
        self.assertEqual(self.lsweb.read_text(), f"{OTTER}\n")
        self.assertIsNone(self.lost(self.nginx))
        self.assertNotIn("Warning", out)

    def test_private_fresh_and_restarted_files(self):
        self.nginx.unlink()
        self.lsweb.chmod(0o664)
        inode = self.lsweb.stat().st_ino
        self.run_init(web=entry(ALICE), lsweb=entry(OTTER))
        self.assertEqual(self.lsweb.stat().st_ino, inode)
        for path in (self.nginx, self.lsweb):
            self.assertFalse(path.stat().st_mode & 0o007)

    def test_live_link_is_not_rewritten(self):
        self.nginx.unlink()
        target = self.data / "elsewhere"
        target.write_text("preserve")
        self.nginx.symlink_to(target)
        self.run_init(web=entry(ALICE), code=1)
        self.assertEqual(target.read_text(), "preserve")

    def tls_start(self, generator=None):
        text = ENTRYPOINT.read_text()
        modes = ENV_VALIDATE.with_name("data_modes.sh")
        preflight = text.split("# Update permissions\n", 1)[1].split("# T-Pot runs", 1)[0]
        branch = text.split('if [[ "${TPOT_TYPE}" == HIVE ]] && fuCOMPOSE_HAS nginx; then\n')[1].split("\nfi\n", 1)[0]
        script = f'. "{modes}"\n' + re.search(r"^update_permissions\(\) \{.*?^\}", text, re.M | re.S).group()
        script += """
            chown() { :; }
            fuDATA_MODES() { :; }
            ip() { echo 'inet 127.0.0.1/8 brd'; }
        """ + (generator or "") + "\n" + preflight + branch
        script = script.replace("/data/", f"{self.data}/").replace("/sbin/ip", "ip")
        script = script.replace("/opt/tpot/bin/", f"{ENV_VALIDATE.parent}/")
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True)

    def test_failed_initial_tls_issue_does_not_publish_a_partial_pair(self):
        cert = self.data / "nginx/cert"
        cert.mkdir()
        result = self.tls_start("""
            openssl() {
                while (( $# )); do case "$1" in -keyout|-out) echo partial > "$2";; esac; shift; done
                return 1
            }""")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(cert.iterdir()), [])

    def test_tls_restart_at_publication_cuts(self):
        cert = self.data / "nginx/cert"
        stage = cert / ".initial-tls"
        key, crt = "nginx.key", "nginx.crt"
        subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "ec",
                        "-pkeyopt", "ec_paramgen_curve:P-384", "-subj", "/CN=fixture",
                        "-keyout", str(self.data / key), "-out", str(self.data / crt)],
                       check=True, capture_output=True)
        for staged, live in (((), ()), ((key,), ()), ((key, crt), ()), ((key, crt), (key,)),
                             ((key, crt), (key, crt)), ((crt,), (key, crt)), ((), (key, crt))):
            with self.subTest(staged=staged, live=live):
                stage.mkdir(mode=0o700, parents=True)
                for name in set(staged) | set(live):
                    path = (stage if name in staged else cert) / name
                    path.write_bytes((self.data / name).read_bytes())
                    path.chmod(0o600)
                    if name in staged and name in live:
                        os.link(path, cert / name)
                original = {name: (cert / name).stat().st_ino for name in live}
                generator = """openssl() {
                    while (( $# )); do case "$1" in -keyout|-out) echo generated > "$2";; esac; shift; done
                }"""
                try:
                    for _ in range(2):
                        done = self.tls_start(generator)
                        self.assertEqual(done.returncode, 0, done.stderr)
                        self.assertFalse(stage.exists())
                        for name in (key, crt):
                            path = cert / name
                            info = path.stat()
                            self.assertEqual((info.st_nlink, info.st_mode & 0o007), (1, 0))
                            expected = (self.data / name).read_bytes() if live else b"generated\n"
                            self.assertTrue(path.read_bytes() == expected)
                            self.assertEqual(original.setdefault(name, info.st_ino), info.st_ino)
                finally:
                    for parent in (stage, cert):
                        if parent.exists():
                            for path in parent.iterdir():
                                path.unlink()
                            parent.rmdir()

    def test_tls_restart_refuses_ambiguous_or_untrusted_stage(self):
        cert = self.data / "nginx/cert"
        cert.mkdir()
        stage = cert / ".initial-tls"
        outside = self.data / "operator"
        outside.write_text("operator")
        for case in ("linked-stage", "unexpected", "linked-key", "external-hardlink", "unsafe-mode",
                     "unrelated-live", "damaged-pair", "damaged-published-pair"):
            with self.subTest(case=case):
                if case == "linked-stage":
                    stage.symlink_to(self.data)
                else:
                    stage.mkdir(mode=0o700)
                    if case == "unexpected":
                        (stage / "operator-notes").touch()
                    elif case == "linked-key":
                        (stage / "nginx.key").symlink_to(outside)
                    elif case == "external-hardlink":
                        os.link(outside, stage / "nginx.key")
                    elif case == "unsafe-mode":
                        stage.chmod(0o770)
                    elif case == "unrelated-live":
                        (stage / "nginx.key").touch(mode=0o600)
                        (cert / "nginx.key").write_text("operator-key")
                    else:
                        for name in ("nginx.key", "nginx.crt"):
                            path = stage / name
                            path.write_text("damaged")
                            path.chmod(0o600)
                        os.link(stage / "nginx.key", cert / "nginx.key")
                        if case == "damaged-published-pair":
                            os.link(stage / "nginx.crt", cert / "nginx.crt")
                for _ in range(2):
                    done = self.tls_start()
                    self.assertNotEqual(done.returncode, 0)
                    self.assertTrue(stage.exists())
                    self.assertEqual(outside.read_text(), "operator")
                    if case == "unrelated-live":
                        self.assertEqual((cert / "nginx.key").read_text(), "operator-key")
                    self.assertEqual((cert / "nginx.crt").exists(), case == "damaged-published-pair")
                if stage.is_symlink():
                    stage.unlink()
                else:
                    for item in stage.iterdir():
                        item.unlink()
                    stage.rmdir()
                (cert / "nginx.key").unlink(missing_ok=True)
                (cert / "nginx.crt").unlink(missing_ok=True)

    def test_tls_restart_does_not_claim_a_different_issuers_stage(self):
        from unittest.mock import patch
        from tpotctl import nginx_passwd

        cert = self.data / "nginx/cert"
        stage = cert / ".initial-tls"
        stage.mkdir(mode=0o700, parents=True)
        key = stage / "nginx.key"
        key.touch(mode=0o600)
        if os.geteuid() == 0:
            for path in (stage, key):
                os.chown(path, 65534, -1)
                self.assertNotEqual(self.tls_start().returncode, 0)
                self.assertTrue(key.exists())
                self.assertEqual(path.stat().st_uid, 65534)
                os.chown(path, 0, -1)
        else:
            with patch.object(os, "geteuid", return_value=os.geteuid() + 1), self.assertRaises(PermissionError):
                nginx_passwd.initial_tls(cert)
            self.assertTrue(key.exists())

    def test_sigkill_during_real_tls_publication_recovers(self):
        cert = self.data / "nginx/cert"
        cert.mkdir()
        # Interrupt only the publication child at a real filesystem operation.
        hook = self.bin / "cut.py"
        hook.write_text("""
import os, runpy, signal, sys
when, script = sys.argv[1:3]
sys.argv = sys.argv[2:]
op = 'unlink' if when == 'cleanup' else 'link'
real = getattr(os, op)
def interrupt(*args, **kwargs):
    if when == 'before':
        os.kill(os.getpid(), signal.SIGKILL)
    real(*args, **kwargs)
    if args[0] == when or when == 'cleanup':
        os.kill(os.getpid(), signal.SIGKILL)
setattr(os, op, interrupt)
runpy.run_path(script, run_name="__main__")
""")
        for name in ("before", "nginx.key", "nginx.crt", "cleanup"):
            with self.subTest(cut=name):
                cut = f'''python3() {{
                    if [[ "$3" == publish-tls ]]; then
                        "{sys.executable}" -I "{hook}" {name} "$2" "$3" "$4"
                    else command python3 "$@"; fi
                }}'''
                self.assertNotEqual(self.tls_start(cut).returncode, 0)
                key = cert / "nginx.key"
                before = key.stat().st_ino if key.exists() else None
                self.assertEqual(key.exists(), name != "before")
                self.assertTrue((cert / ".initial-tls").is_dir())
                for _ in range(2):
                    done = self.tls_start()
                    self.assertEqual(done.returncode, 0, done.stderr)
                    if before is None:
                        before = key.stat().st_ino
                    self.assertEqual((key.stat().st_ino, key.stat().st_nlink), (before, 1))
                    self.assertEqual((cert / "nginx.crt").stat().st_nlink, 1)
                    self.assertFalse((cert / ".initial-tls").exists())
                key.unlink()
                (cert / "nginx.crt").unlink()

    def test_an_empty_key_keeps_the_lines_and_warns(self):
        self.lsweb.write_text(f"{OTTER}\n{LYNX}\n")
        inode = self.lsweb.stat().st_ino
        out = self.run_init(web=entry(ALICE))
        self.assertEqual(self.lsweb.read_text(), "")
        self.assertEqual(self.lsweb.stat().st_ino, inode, "lswebpasswd is written in place")
        self.assertEqual(self.lost(self.lsweb), f"{OTTER}\n{LYNX}\n")
        self.assertIn(Path(f"{self.lsweb}.lost").stat().st_mode & 0o777, (0o600, 0o660))
        self.assertIn("# Warning: 2 sensor user(s) of lswebpasswd are not in LS_WEB_USER and lose access, they "
                      "are kept in lswebpasswd.lost. Take them back with: tpot sensors import", out)
        # the next start adds nothing, it names what is left there
        out = self.run_init(web=entry(ALICE))
        self.assertEqual(self.lost(self.lsweb), f"{OTTER}\n{LYNX}\n")
        self.assertNotIn("Warning", out)
        self.assertIn("# lswebpasswd.lost holds 2 sensor user(s) LS_WEB_USER does not name, take them back with: "
                      "tpot sensors import (to drop them, remove their lines or the whole file lswebpasswd.lost)", out)

    def test_only_the_missing_name_is_kept(self):
        self.nginx.write_text(f"{ALICE}\n{BOB}\n")
        out = self.run_init(web=entry(ALICE))
        self.assertEqual(self.nginx.read_text(), f"{ALICE}\n")
        self.assertEqual(self.lost(self.nginx), f"{BOB}\n")
        self.assertIn("# Warning: 1 web user(s) of nginxpasswd are not in WEB_USER and lose access, they are kept "
                      "in nginxpasswd.lost. Take them back with: tpot users import", out)
        # a changed password of a name the .env still names is no loss
        self.nginx.write_text("alice:$apr1$older$hash\n")
        self.run_init(web=entry(ALICE))
        self.assertEqual(self.lost(self.nginx), f"{BOB}\n")

    def test_a_hash_in_another_format_is_only_kept(self):
        legacy = "legacy:$1$legacysalt$legacyhashlegacyhash"
        self.lsweb.write_text(f"{OTTER}\n{legacy}\n")
        out = self.run_init(web=entry(ALICE))
        self.assertEqual(self.lost(self.lsweb), f"{OTTER}\n{legacy}\n")
        self.assertIn("# Warning: 1 sensor user(s) of lswebpasswd are not in LS_WEB_USER and lose access", out)
        self.assertIn("# Warning: 1 line(s) of lswebpasswd that LS_WEB_USER does not name lose access, their hash "
                      "is in a format T-Pot does not take, so they are only kept in lswebpasswd.lost", out)
        out = self.run_init(web=entry(ALICE))
        self.assertIn("# lswebpasswd.lost holds 1 sensor user(s) LS_WEB_USER does not name", out)
        self.assertIn("# lswebpasswd.lost keeps 1 line(s) with a hash in a format T-Pot does not take", out)
        # the same line twice counts once, as import names it
        Path(f"{self.lsweb}.lost").write_text(f"{legacy}\r\n{legacy}\n")
        out = self.run_init(web=entry(ALICE))
        self.assertIn("keeps 1 line(s)", out)
        # only such lines: no word of an import
        Path(f"{self.lsweb}.lost").write_text(f"{legacy}\n")
        out = self.run_init(web=entry(ALICE))
        self.assertNotIn("tpot sensors import", out)
        self.assertIn("keeps 1 line(s)", out)

    def test_a_name_counts_once(self):
        Path(f"{self.nginx}.lost").write_text(f"{BOB}\nbob:$apr1$newer$hash\n")
        out = self.run_init(web=entry(ALICE))
        self.assertIn("nginxpasswd.lost holds 1 web user(s)", out)

    def test_the_formats_are_those_of_the_manager(self):
        """env_validate.sh (tpotinit) and users.SCHEMES (the T-Pot Manager) take the same hash formats."""
        from tpotctl import users
        pattern = re.search(r"^myENV_HTPASSWD='(.*)'$", ENV_VALIDATE.read_text(), re.M).group(1)
        bash = re.compile(pattern.replace("[:space:]", r"\s"))
        for prefix, _ in users.SCHEMES:
            self.assertTrue(bash.match(f"x:{prefix}rest"), prefix)
        # and no prefix the Manager does not have: the alternatives of the hash group, [aby] spelled out
        group = re.search(r":\((.*)\)$", pattern).group(1)
        prefixes = set()
        for alternative in group.split("|"):
            alternative = alternative.replace("\\", "")
            choice = re.search(r"\[(\w+)\]", alternative)
            if choice:
                prefixes |= {alternative.replace(choice.group(), c) for c in choice.group(1)}
            else:
                prefixes.add(alternative)
        self.assertEqual(prefixes, {prefix for prefix, _ in users.SCHEMES})
        for other in ("$1$", "{PLAIN}", "{SSHA}", "ab01FAKEdes"):
            self.assertIsNone(bash.match(f"x:{other}rest"), other)

    def test_the_same_content_keeps_nothing(self):
        self.nginx.write_text(f"{ALICE}\n")
        out = self.run_init(web=entry(ALICE))
        self.assertIsNone(self.lost(self.nginx))
        self.assertEqual(out.count("#"), 1, out)      # only the heading

    def test_a_line_already_kept_is_not_added_again(self):
        Path(f"{self.nginx}.lost").write_text(f"{BOB}\n")
        self.nginx.write_text(f"{ALICE}\n{BOB}\n")
        out = self.run_init(web=entry(ALICE))
        self.assertEqual(self.lost(self.nginx), f"{BOB}\n")
        self.assertIn("nginxpasswd.lost holds 1 web user(s)", out)

    def test_a_hive_without_nginx_leaves_the_files(self):
        self.compose.write_text("services:\n  cowrie:\n    image: x\n")
        self.nginx.write_text(f"{BOB}\n")
        self.lsweb.write_text(f"{LYNX}\n")
        out = self.run_init(web=entry(ALICE))
        self.assertEqual((self.nginx.read_text(), self.lsweb.read_text()), (f"{BOB}\n", f"{LYNX}\n"))
        self.assertIsNone(self.lost(self.nginx))
        self.assertIsNone(self.lost(self.lsweb))
        self.assertIn("No nginx in docker-compose.yml, the web users are left as they are.", out)

    def test_an_unreadable_compose_writes_as_before(self):
        out = self.run_init(web=f"{entry(ALICE)} {entry(BOB)}", lsweb=entry(OTTER),
                            compose=self.compose.parent / "missing.yml")
        self.assertEqual(self.nginx.read_text(), f"{ALICE}\n{BOB}\n")
        self.assertEqual(self.lsweb.read_text(), f"{OTTER}\n")
        self.assertNotIn("No nginx", out)

    def test_a_sensor_keeps_nothing_and_says_nothing(self):
        self.compose.write_text("services:\n  fluentbit:\n    image: x\n")
        self.nginx.write_text(f"{ALICE}\n")
        self.lsweb.write_text(f"{OTTER}\n")
        out = self.run_init(kind="SENSOR")
        self.assertEqual((self.nginx.read_text(), self.lsweb.read_text()), ("", ""))
        self.assertIsNone(self.lost(self.nginx))
        self.assertIsNone(self.lost(self.lsweb))
        self.assertNotIn("Warning", out)
        self.assertNotIn("No nginx", out)

    def test_a_link_in_place_of_the_lost_file_stops_the_start(self):
        target = self.data / "target"
        target.write_text("keep\n")
        Path(f"{self.nginx}.lost").symlink_to(target)
        self.nginx.write_text(f"{BOB}\n")
        out = self.run_init(web=entry(ALICE), code=1)
        self.assertEqual(target.read_text(), "keep\n")
        self.assertEqual(self.nginx.read_text(), f"{BOB}\n")
        self.assertIn(f"# Error: the lines of {self.nginx} that WEB_USER does not name cannot be kept in "
                      f"{self.nginx}.lost (it is a link), nginxpasswd stays as it is.", out)
        self.assertNotIn("kept in nginxpasswd.lost", out)

    def test_a_folder_in_place_of_the_lost_file_stops_the_start(self):
        Path(f"{self.lsweb}.lost").mkdir()
        self.lsweb.write_text(f"{OTTER}\n")
        out = self.run_init(web=entry(ALICE), code=1)
        self.assertEqual(self.lsweb.read_text(), f"{OTTER}\n")
        self.assertIn("(it is not a regular file), lswebpasswd stays as it is.", out)
        self.assertNotIn("Warning", out)
        # nothing to keep: the folder does not matter
        self.run_init(web=entry(ALICE), lsweb=entry(OTTER))
        self.assertEqual(self.lsweb.read_text(), f"{OTTER}\n")

    @unittest.skipIf(os.geteuid() == 0, "root writes into a read-only folder")
    def test_a_lost_file_that_cannot_be_written_stops_the_start(self):
        conf = self.data / "nginx" / "conf"
        self.nginx.write_text(f"{ALICE}\n{BOB}\n")
        lost = Path(f"{self.nginx}.lost")
        for make in ("missing", "read-only"):
            with self.subTest(lost=make):
                if make == "read-only":
                    conf.chmod(0o700)
                    lost.write_text("")
                    lost.chmod(0o400)
                else:
                    conf.chmod(0o500)               # .lost cannot be created
                try:
                    out = self.run_init(web=entry(ALICE), code=1)
                finally:
                    conf.chmod(0o700)
                self.assertEqual(self.nginx.read_text(), f"{ALICE}\n{BOB}\n")
                self.assertIn("(Permission denied), nginxpasswd stays as it is.", out)
                self.assertNotIn("kept in nginxpasswd.lost", out)

    def test_the_entrypoint_stops_when_the_files_cannot_be_written(self):
        text = ENTRYPOINT.read_text()
        self.assertEqual(text.count("    if ! create_web_users;\n      then\n        echo \"# Aborting\"\n"
                                    "        exit 1\n    fi\n"), 2)
        self.assertNotRegex(text, r"\n    create_web_users\n")

    def test_the_hint_before_the_abort(self):
        self.nginx.write_text(f"{ALICE}\nlegacy:$1$salt$hash\n\n")
        out = self.run_init(command=f'web_users_hint "{self.data}"')
        self.assertEqual(out, f"# {self.nginx} still holds 2 line(s), the file stays as it is; the users among them "
                              f"T-Pot accepts are taken over with: tpot users import\n")
        self.assertEqual(self.nginx.read_text(), f"{ALICE}\nlegacy:$1$salt$hash\n\n")
        self.nginx.write_text("\n")
        self.assertEqual(self.run_init(command=f'web_users_hint "{self.data}"'), "")

    def test_the_entrypoint_gives_the_hint_on_a_hive_without_web_user(self):
        text = ENTRYPOINT.read_text()
        report = text[text.index("if ! fuENV_REPORT;"):]
        report = report[:report.index('echo "# Aborting"')]
        self.assertIn('[ "${TPOT_TYPE}" != "SENSOR" ] && [ -z "${WEB_USER//[[:space:]]/}" ]', report)
        self.assertIn("web_users_hint /data", report)


if __name__ == "__main__":
    unittest.main()
