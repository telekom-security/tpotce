"""install.sh, uninstall.sh and deploy.sh look like the other T-Pot scripts: the T-Pot
logo at a terminal (never in the marks mode), the help in one style, usage errors with a hint,
spinners for the long steps and a summary at the end.

Every run has a temporary HOME with stubs for sudo, docker, systemctl, ansible-playbook, ss, grc and
gum, and the os-release of a Debian 13 (an awk that reads $HOME/os-release instead of the host's):
nothing touches the host, the real checkout, its .env or ~/.config/tpotce, nothing calls docker.
"""

import base64
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from tpotctl.tests import test_scripts as base
from tpotctl.tests import test_ui as ui
from tpotctl.tests.test_installer import OS_RELEASES, SUPPORT_POLICY

from tpotctl import generated, installer

REPO = base.REPO
UNAME = base.UNAME               # Linux, FAKE_UNAME_S says otherwise
AWK = shutil.which("awk") or "/usr/bin/awk"
GUM_VERSION = re.search(r'myUI_GUM_VERSION="([^"]+)"', base.read("installer/lib/ui.sh")).group(1)
NEW = "99.1.0"
# the accounts and ids T-Pot cannot take over, and what to do about it: one table for install.sh, the
# assistant and the playbook
ACCOUNTS = json.loads(base.read("tpotctl/tests/account_cases.json"))
ACCOUNT_CASES, ACCOUNT_WORDS = ACCOUNTS["cases"], ACCOUNTS["words"]

STUBS = {
    # the os-release of the test, not the one of the host
    "awk": "#!/bin/sh\nn=$#\nwhile [ \"$n\" -gt 0 ]; do\n  a=$1; shift; n=$((n - 1))\n"
           "  [ \"$a\" = /etc/os-release ] && a=\"$HOME/os-release\"\n  set -- \"$@\" \"$a\"\ndone\n"
           f"exec {AWK} \"$@\"\n",
    "ss": "#!/bin/sh\nexit 0\n",
    # the accounts of the test: getent answers from $HOME/etc/passwd and $HOME/etc/group (none exist by
    # default), by name or by id as the real one does; whoami says FAKE_WHOAMI, else the real login
    "getent": "#!/bin/sh\n[ -r \"$HOME/etc/$1\" ] || exit 2\n"
              "awk -F: -v key=\"$2\" '$1 == key || $3 == key { print; found = 1; exit } END { exit !found }' "
              "\"$HOME/etc/$1\"\n",
    "whoami": "#!/bin/sh\n[ -z \"$FAKE_WHOAMI\" ] || { echo \"$FAKE_WHOAMI\"; exit 0; }\nexec id -un\n",
    "passwd": '#!/bin/sh\n[ "${FAKE_PASSWORD_STATE:-P}" != error ] || exit 1\n'
              'printf "%s %s 01/01/2020 0 99999 7 -1\\n" "$2" "${FAKE_PASSWORD_STATE:-P}"\n',
    # the packages of the host: none (dpkg-query fails), with FAKE_DPKG=ii all of them
    "dpkg-query": "#!/bin/sh\n[ -n \"$FAKE_DPKG\" ] || exit 1\nshift 2\nfor p; do echo \"$FAKE_DPKG \"; done\n",
    "apt": "#!/bin/sh\necho \"apt $*\" >> \"$HOME/calls\"\n",
    "grc": "#!/bin/sh\necho \"grc $*\" >> \"$HOME/calls\"\n",
    "shuf": "#!/bin/sh\necho honey\n",
    "htpasswd": "#!/bin/sh\nread -r pw\necho \"$4:\\$2y\\$05\\$hash\"\n",
    "ansible-playbook": "#!/bin/sh\necho \"ansible-playbook $*\" >> \"$HOME/calls\"\n"
                        "case \" $* \" in *\" --list-tasks \"*)\n"
                        "  printf '      Task one\\tTAGS: [Debian]\\n      Task two\\tTAGS: [Debian]\\n'; exit 0 ;;\nesac\n"
                        "echo 'PLAY [T-Pot] ****'\necho 'TASK [Task one] ****'\necho 'ok: [127.0.0.1]'\n"
                        "echo 'TASK [Task two] ****'\n"
                        "if [ -n \"$FAKE_PLAYBOOK_RC\" ] && [ \"${1##*/}\" = tpot.yml ]; then echo 'fatal: [127.0.0.1]: FAILED! => {}'; "
                        "exit \"$FAKE_PLAYBOOK_RC\"; fi\necho 'changed: [127.0.0.1]'\n",
    # the plan of the compose file names an image once per service (cowrie twice here), the pull of Compose
    # v5 reports every image once; a slow pull says when it started ($HOME/pull-started)
    "docker": "#!/bin/sh\necho \"docker $*\" >> \"$HOME/calls\"\ncase \"$*\" in\n"
              "  *'compose --help'*) echo '      --progress string   Set type of progress output (auto, tty, plain, quiet)' ;;\n"
              "  *'config --format json'*) echo '{\"services\": {\"cowrie\": {\"image\": \"ghcr.io/t/cowrie:1\"}, "
              "\"nginx\": {\"image\": \"ghcr.io/t/nginx:1\"}, \"cowrie2\": {\"image\": \"ghcr.io/t/cowrie:1\"}}}' ;;\n"
              "  *'config --images'*) printf 'ghcr.io/t/cowrie:1\\nghcr.io/t/nginx:1\\nghcr.io/t/cowrie:1\\n' ;;\n"
              "  *' pull'*) if [ -n \"$FAKE_PULL_SLOW\" ]; then touch \"$HOME/pull-started\"; sleep 2; touch \"$HOME/marker\"; fi\n"
              "             echo ' cowrie Pulled' >&2; echo ' nginx Pulled' >&2; exit \"${FAKE_PULL_RC:-0}\" ;;\n"
              "esac\n",
}
# a gum that confirms with FAKE_GUM_CONFIRM (no by default), styles plain text and spins in the foreground;
# a spin whose title has FAKE_GUM_STOP ends at once with 130, as gum does on Ctrl+C
GUM = ("#!/bin/sh\ncase \"$1\" in\n"
       f"  --version) echo 'gum version v{GUM_VERSION}' ;;\n"
       "  confirm) echo confirm >> \"$HOME/gum.calls\"; exit \"${FAKE_GUM_CONFIRM:-1}\" ;;\n"
       "  style) while [ \"$#\" -gt 0 ] && [ \"$1\" != \"--\" ]; do shift; done; shift\n"
       "         for a in \"$@\"; do echo \"$a\"; done ;;\n"
       "  spin) if [ -n \"$FAKE_GUM_STOP\" ]; then case \"$*\" in *\"$FAKE_GUM_STOP\"*) exit 130 ;; esac; fi\n"
       "        while [ \"$#\" -gt 0 ] && [ \"$1\" != \"--\" ]; do shift; done; shift; exec \"$@\" ;;\n"
       "esac\nexit 0\n")


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as out:
        out.write(text)
    os.chmod(path, mode)


def old_bash():
    """A bash 3 (/bin/bash of macOS is 3.2): what `bash -c "$(curl ...install.sh)"` may run with there."""
    for path in ("/bin/bash", "/usr/local/bin/bash3", "/opt/bash3/bin/bash"):
        if os.access(path, os.X_OK):
            out = subprocess.run([path, "-c", "echo ${BASH_VERSINFO[0]}"], capture_output=True,
                                 universal_newlines=True).stdout.strip()
            if out == "3":
                return path
    return None


# what bash 3.2 does not know: negative subscripts (4.3), case changes (4.0), mapfile, associative
# arrays and namerefs, the fall-through of case, |& and &>>, coproc, ${x@Q}
BASH4 = re.compile(r"\[-\d+\]|\$\{[^}]*(,,|\^\^|,|\^)\}|\b(mapfile|readarray|coproc)\b|\b(declare|local) -[a-z]*[An]|"
                   r";;&|;&|\|&|&>>|\$\{[^}]*@[QEPAKa]\}")


def body_without_ui(script):
    """Shell only, excluding the separately tested UI and embedded Python data."""
    text = base.read(script)
    if "# >>> tpot ui >>>" in text:
        text = text[:text.index("# >>> tpot ui >>>")] + text[text.index("# <<< tpot ui <<<"):]
    if "# >>> tpot sudo backend >>>" in text:
        text = text[:text.index("# >>> tpot sudo backend >>>")] + text[text.index("# <<< tpot sudo backend <<<"):]
    return text


def options_of(script):
    """The letters of the getopts string of a script."""
    return re.sub(r"[^A-Za-z]", "", re.search(r'getopts ":([^"]+)"', base.read(script)).group(1))


class Scripts(base.Harness):
    """The harness of test_scripts plus the stubs, a gum, a Debian 13 and a ~/tpotce."""

    def setUp(self):
        super().setUp()
        for name, text in STUBS.items():
            write(os.path.join(self.bin, name), text, 0o755)
        write(os.path.join(self.bin, "uname"), UNAME, 0o755)        # Linux, FAKE_UNAME_S says otherwise
        write(os.path.join(self.home, "os-release"), 'NAME="Debian GNU/Linux"\nID=debian\nVERSION_ID="13"\n')
        self.data = os.path.join(self.home, ".local", "share")
        write(os.path.join(self.data, "tpotce", "bin", "gum"), GUM, 0o755)
        self.tpotce = os.path.join(self.home, "tpotce")

    def calls(self):
        path = os.path.join(self.home, "calls")
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def env(self, **extra):
        env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": self.home, "LANG": "en_US.UTF-8",
               "XDG_CONFIG_HOME": os.path.join(self.home, "config"), "XDG_DATA_HOME": self.data,
               "TERM": "xterm-256color", "COLORTERM": "truecolor", "TPOT_FAREWELL": "off"}
        env.update(extra)
        return env

    def run_merged(self, script, *args, **env):
        """stdout and stderr in one, as the assistant reads install.sh -M (tpotctl/engine.py)."""
        return subprocess.run(["bash", script] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True, env=self.env(TPOT_GUM="off", **env), cwd=self.home,
                              stdin=subprocess.DEVNULL, timeout=60)

    def at_terminal(self, script, *args, cols=120, rows=49, **env):
        quoted = " ".join("'" + a.replace("'", "'\\''") + "'" for a in (script,) + args)
        return ui.at_terminal(f"exec bash {quoted}", self.env(**env), cols, rows, source="/dev/null", timeout=60)

    def assert_help(self, script, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        for head in ("Usage:", "Options:", "Examples:"):
            self.assertIn(head, result.stdout)
        for letter in options_of(script):
            self.assertRegex(result.stdout, rf"\n  -{letter}[ \n]", letter)

    def assert_usage_error(self, result, text, script):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(text, result.stderr)
        self.assertIn(f"{script} -h shows the options.", result.stderr)
        self.assertNotIn("Options:", result.stdout + result.stderr)


class InstallShTest(Scripts):

    def setUp(self):
        super().setUp()
        # the clone the playbook would make: the installer finds its playbook, nothing is cloned
        write(os.path.join(self.tpotce, "installer", "install", "tpot.yml"), "- hosts: all\n")
        shutil.copy(os.path.join(REPO, "installer", "install", "sudo_mode.yml"),
                    os.path.join(self.tpotce, "installer", "install", "sudo_mode.yml"))
        for edition in ("standard", "sensor", "mobile"):
            write(os.path.join(self.tpotce, "compose", f"{edition}.yml"),
                  f"# T-Pot: {edition.upper()}\nservices: {{}}\n")
        os.makedirs(os.path.join(self.tpotce, "tpotctl"), exist_ok=True)
        shutil.copy(os.path.join(REPO, "env.example"), os.path.join(self.tpotce, "env.example"))
        for name in ("generated.py", "git_hooks.py", "runlog.py", "__init__.py", "bootstrap.py", "requirements.txt",
                     "prefs.py", "say.py"):
            shutil.copy(os.path.join(REPO, "tpotctl", name), os.path.join(self.tpotce, "tpotctl", name))
        for name in ("customizer.py", "customizer_core.py"):
            shutil.copy(os.path.join(REPO, "compose", name), os.path.join(self.tpotce, "compose", name))
        write(os.path.join(self.tpotce, ".env"), "TPOT_TYPE=HIVE\nWEB_USER=\n")
        # install.sh as it runs from a download: no clone around it
        self.script = os.path.join(self.home, "src", "install.sh")
        write(self.script, base.read("install.sh"), 0o755)

    def install(self, *args, **env):
        return self.run_merged(self.script, *args, TPOT_INSTALL_PACKAGES_DONE="1", **env)

    def expected_env(self, text):
        fingerprint = generated.configuration_fingerprint(text, self.tpotce, "env")
        return generated.stamp_text(text, fingerprint)

    def test_install_stops_with_the_farewell(self):
        farewell = ("The branch dev-24.04.2 is no longer developed. Its successor is T-Pot 27.03, "
                    "available only as a fresh install")
        result = self.install("-s", "-t", "h", TPOT_FAREWELL="")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(farewell, result.stdout)
        self.assertEqual(self.calls(), "")

    def migration_fixture(self):
        migration = importlib.import_module("tpotctl.migration")
        migration_import = importlib.import_module("tpotctl.migration_import")
        os.unlink(os.path.join(self.tpotce, ".env"))
        write(os.path.join(self.tpotce, "version"), "24.04.2\n")
        os.makedirs(os.path.join(self.tpotce, ".git"), exist_ok=True)
        os.makedirs(os.path.join(self.tpotce, "docker", "tpotinit", "dist", "etc"), exist_ok=True)
        shutil.copy(os.path.join(REPO, "compose", "tpot_services.yml"),
                    os.path.join(self.tpotce, "compose", "tpot_services.yml"))
        shutil.copy(os.path.join(REPO, "docker", "tpotinit", "dist", "etc", "env.schema.yml"),
                    os.path.join(self.tpotce, "docker", "tpotinit", "dist", "etc", "env.schema.yml"))
        for name in ("migration.py", "migration_import.py", "envfile.py", "envschema.py", "ops.py",
                     "installer.py", "runlog.py", "say.py", "prefs.py"):
            shutil.copy(os.path.join(REPO, "tpotctl", name),
                        os.path.join(self.tpotce, "tpotctl", name))
        with open(os.path.join(self.tpotce, "tpotctl", "migration_import.py"), "a", encoding="utf-8") as handle:
            handle.write(
                "\nif os.environ.get('TPOT_TEST_MIGRATION_PLATFORM') == '1':\n"
                "    installer.os_release = lambda: {'NAME': 'Debian GNU/Linux', 'ID': 'debian', "
                "'VERSION_ID': '13'}\n"
                "    installer.is_raspberry_pi_os = lambda: False\n"
                "    installer.SERVICE_FILE = os.path.join(os.path.dirname(__file__), 'tpot.service')\n"
                "    installer.installed = lambda: os.path.exists(installer.SERVICE_FILE)\n"
            )
        customizer = os.path.join(self.tpotce, "compose", "customizer.py")
        write(customizer, """import sys
output = sys.argv[sys.argv.index("-o") + 1]
with open(output, "w", encoding="utf-8") as handle:
    handle.write("# T-Pot: CUSTOM\\n# customizer: version=2 base=STANDARD\\n"
                 "# customizer: add=\\n# customizer: remove=\\n# customizer: port=\\n"
                 "services:\\n  tpotinit:\\n    image: target/tpotinit\\n  nginx: {}\\n")
print("new: target-service")
""")
        source_dir = os.path.join(self.home, "migration-source")
        os.makedirs(source_dir)
        source_env = os.path.join(source_dir, "env")
        web_user = base64.b64encode(b"admin:$2y$05$testhash\n").decode("ascii")
        write(source_env, "TPOT_TYPE=HIVE\nTPOT_DATA_PATH=/source/tpot-data\nTPOT_VERSION=24.04.1\n"
              f"TPOT_REPO=source-registry\nWEB_USER={web_user}\n", 0o600)
        source_compose = os.path.join(source_dir, "compose.yml")
        write(source_compose, "# T-Pot: STANDARD\nservices:\n  tpotinit:\n    image: old/tpotinit\n  nginx: {}\n", 0o600)
        identity = os.path.join(source_dir, "uuid")
        write(identity, "source-uuid\n", 0o600)
        machine = __import__("platform").machine().lower()
        architecture = "arm64" if machine in ("aarch64", "arm64") else "amd64"
        package = os.path.join(self.home, "migration.tar")
        migration.create_package(
            package,
            {
                "release": "24.04.1",
                "commit": "a" * 40,
                "role": "HIVE",
                "edition": "STANDARD",
                "os_id": "debian",
                "os_version": "12",
                "architecture": architecture,
                "userland_bits": 64,
                "elasticsearch_version": "8.16.1",
                "kibana_version": "8.16.1",
                "image_digests": {"elasticsearch": "sha256:" + "b" * 64},
                "data_path": "/source/tpot-data",
            },
            ["configuration", "identity"],
            {"configuration/.env": source_env, "configuration/compose.yml": source_compose,
             "identity/uuid": identity},
        )
        state = os.path.join(self.data, "tpotce", "migration")
        with mock.patch.object(migration_import.installer, "os_release",
                               return_value={"NAME": "Debian GNU/Linux", "ID": "debian", "VERSION_ID": "13"}), \
                mock.patch.object(migration_import.installer, "is_raspberry_pi_os", return_value=False), \
                mock.patch.object(migration_import.installer, "installed", return_value=False):
            migration_import.stage_import(package, self.tpotce, state)
        return state, web_user

    def assert_migration_inputs_applied_before_playbook(self, install_service_on_failure=False):
        playbook = os.path.join(self.bin, "ansible-playbook")
        extra = '''if [ "${1##*/}" = tpot.yml ]; then
  grep -q '^TPOT_DATA_PATH=./data$' "$HOME/tpotce/.env" || exit 8
  grep -q '^TPOT_VERSION=24.04.2$' "$HOME/tpotce/.env" || exit 9
  grep -q '^TPOT_REPO=ghcr.io/telekom-security$' "$HOME/tpotce/.env" || exit 10
  grep -q '^WEB_USER=' "$HOME/tpotce/.env" || exit 11
  grep -q 'target/tpotinit' "$HOME/tpotce/docker-compose.yml" || exit 12
  [ "$(cat "$HOME/tpotce/data/uuid")" = source-uuid ] || exit 13
fi
'''
        if install_service_on_failure:
            extra += '''if [ "$FAKE_PLAYBOOK_RC" = 1 ] && [ "${1##*/}" = tpot.yml ]; then
  touch "$HOME/tpotce/tpotctl/tpot.service"
fi
'''
        write(playbook, STUBS["ansible-playbook"].replace("#!/bin/sh\n", "#!/bin/sh\n" + extra), 0o755)
        return playbook

    def test_help(self):
        self.assert_help("install.sh", self.run_script(self.script, "-h"))

    def test_migration_installs_imported_role_configuration_and_identity(self):
        state, web_user = self.migration_fixture()
        self.assert_migration_inputs_applied_before_playbook()

        python_path = os.path.dirname(sys.executable)
        result = self.install("--migration", "--migration-yes", "-s", TPOT_TEST_MIGRATION_PLATFORM="1",
                              PATH=f"{self.bin}:{python_path}:{os.environ['PATH']}")

        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("admin:$2y$", result.stdout + self.calls())
        self.assertNotIn("htpasswd ", self.calls())
        actual_web_user = next(
            line.split("=", 1)[1] for line in base.read(os.path.join(self.tpotce, ".env")).splitlines()
            if line.startswith("WEB_USER=")
        )
        self.assertEqual(actual_web_user, web_user)
        self.assertFalse(os.path.exists(os.path.join(state, "pending.json")))
        self.assertFalse(os.path.exists(os.path.join(state, "package.tar")))

    def test_failed_migration_install_keeps_pending_package_for_retry(self):
        state, _web_user = self.migration_fixture()
        self.assert_migration_inputs_applied_before_playbook(install_service_on_failure=True)

        python_path = os.path.dirname(sys.executable)
        result = self.install("--migration", "--migration-yes", "-s", FAKE_PLAYBOOK_RC="1",
                              TPOT_TEST_MIGRATION_PLATFORM="1",
                              PATH=f"{self.bin}:{python_path}:{os.environ['PATH']}")

        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("The playbook failed", result.stdout)
        self.assertIn("ansible-playbook", self.calls())
        self.assertTrue(os.path.isfile(os.path.join(state, "pending.json")))
        self.assertTrue(os.path.isfile(os.path.join(state, "package.tar")))

        python_path = os.path.dirname(sys.executable)
        retry = self.install("--migration", "--migration-yes", "-s",
                             TPOT_TEST_MIGRATION_PLATFORM="1",
                             PATH=f"{self.bin}:{python_path}:{os.environ['PATH']}")
        self.assertEqual(retry.returncode, 0, retry.stdout)
        self.assertFalse(os.path.exists(os.path.join(state, "pending.json")))
        self.assertFalse(os.path.exists(os.path.join(state, "package.tar")))

    def migration_history_fixture(self):
        state, web_user = self.migration_fixture()
        with open(os.path.join(self.tpotce, "tpotctl", "migration_import.py"), "a", encoding="utf-8") as handle:
            handle.write(
                "\nif os.environ.get('TPOT_TEST_MIGRATION_HISTORY') == '1':\n"
                "    _prepare_without_history = prepare_import\n"
                "    def prepare_import(target_dir, state_dir, run=subprocess.run):\n"
                "        report = _prepare_without_history(target_dir, state_dir, run)\n"
                "        report['history'] = {'route': ['8.19.23', '9.5.4'], 'indices': 2, 'documents': 1234,\n"
                "            'first': '2024-05-01T00:00:00Z', 'last': '2026-01-31T23:59:59Z', 'spaces': 1,\n"
                "            'objects': 7, 'ignored_indices': 1, 'storage': {},\n"
                "            'retention': {'events': '30', 'sensor_history': '30'}}\n"
                "        return report\n"
            )
        write(os.path.join(self.tpotce, "tpotctl", "migration_history.py"), """import os
from tpotctl.migration import MigrationError


def _log(action, become_file):
    with open(os.path.join(os.environ["HOME"], "calls"), "a", encoding="utf-8") as handle:
        handle.write(f"migration_history {action} become={bool(become_file)}\\n")


def hold_history(target_dir, state_dir, become_file=None):
    _log("hold", become_file)
    return True


def restore_history(target_dir, state_dir, become_file=None):
    _log("restore", become_file)
    if os.environ.get("FAKE_HISTORY_RC") == "1":
        raise MigrationError("history restore failed; the target start guard remains in place: differs")
    return {"phase": "released"}
""")
        return state, web_user

    def install_history(self, *args, **env):
        python_path = os.path.dirname(sys.executable)
        return self.install("--migration", "--migration-yes", "-s", *args, TPOT_TEST_MIGRATION_PLATFORM="1",
                            TPOT_TEST_MIGRATION_HISTORY="1",
                            PATH=f"{self.bin}:{python_path}:{os.environ['PATH']}", **env)

    def test_migration_history_is_held_before_the_playbook_and_restored_after_the_pull(self):
        state, _web_user = self.migration_history_fixture()
        password = os.path.join(self.home, "sudo-pw")
        write(password, "test password\n", 0o600)
        result = self.install_history("-B", password)

        self.assertEqual(result.returncode, 0, result.stdout)
        calls = self.calls().splitlines()
        def first(text):
            return next(index for index, line in enumerate(calls) if text in line)
        self.assertLess(first("migration_history hold become=True"), first("tpot.yml"))
        self.assertLess(first(" pull"), first("migration_history restore become=True"))
        self.assertLess(first("migration_history restore"), first("tpot_sudo_prepare=false"))
        for text in ("Elastic history: 2 indices, 1234 documents, 2024-05-01T00:00:00Z to 2026-01-31T23:59:59Z",
                     "Elasticsearch upgrade route: 8.19.23 -> 9.5.4",
                     "Kibana: 7 saved objects in 1 space(s)", "Indices not migrated: 1",
                     "Target retention: events 30 days, sensor history 30 days",
                     "Restored indices age from their creation on the source",
                     "T-Pot keeps all of them until you apply the retention with tpot elastic retention --force",
                     "The Elastic history was restored and verified"):
            self.assertIn(text, result.stdout)
        # es_retention.sh never creates a policy that deletes existing indices at the first start
        self.assertNotIn("deletes restored data older than this retention once T-Pot runs", result.stdout)
        self.assertFalse(os.path.exists(os.path.join(state, "pending.json")))

    def test_migration_history_is_not_restored_without_all_images(self):
        state, _web_user = self.migration_history_fixture()
        result = self.install_history(FAKE_PULL_RC="1")

        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("migration_history hold", self.calls())
        self.assertNotIn("migration_history restore", self.calls())
        self.assertNotIn("tpot_sudo_prepare=false", self.calls())
        self.assertIn("could not all be pulled", result.stdout)
        self.assertTrue(os.path.isfile(os.path.join(state, "pending.json")))

    def test_a_failed_history_restore_keeps_the_target_held_and_staged(self):
        state, _web_user = self.migration_history_fixture()
        result = self.install_history(FAKE_HISTORY_RC="1")

        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("The Elastic history could not be restored", result.stdout)
        self.assertIn("start guard remains in place", result.stdout)
        self.assertNotIn("tpot_sudo_prepare=false", self.calls())
        self.assertTrue(os.path.isfile(os.path.join(state, "pending.json")))

        retry = self.install_history()
        self.assertEqual(retry.returncode, 0, retry.stdout)
        self.assertEqual(self.calls().count("migration_history restore"), 2)
        self.assertFalse(os.path.exists(os.path.join(state, "pending.json")))

    def test_a_failed_sudo_mode_after_the_release_asks_for_the_retry_before_a_reboot(self):
        # after a reboot T-Pot starts and fills its data folder, a retry could no longer finish the stage
        state, _web_user = self.migration_history_fixture()
        playbook = os.path.join(self.bin, "ansible-playbook")
        write(playbook, STUBS["ansible-playbook"].replace("#!/bin/sh\n", """#!/bin/sh
case " $* " in *tpot_sudo_prepare=false*) [ -z "$FAKE_SUDO_RC" ] || { echo "ansible-playbook $*" >> "$HOME/calls"; exit 1; } ;; esac
"""), 0o755)
        result = self.install_history(FAKE_SUDO_RC="1")

        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("The requested sudo mode could not be applied", result.stdout)
        self.assertIn("Run ./install.sh --migration again before you reboot", result.stdout)
        self.assertTrue(os.path.isfile(os.path.join(state, "pending.json")))

        retry = self.install_history()
        self.assertEqual(retry.returncode, 0, retry.stdout)
        self.assertFalse(os.path.exists(os.path.join(state, "pending.json")))

    def test_migration_without_history_needs_no_history_step(self):
        self.migration_fixture()
        python_path = os.path.dirname(sys.executable)
        result = self.install("--migration", "--migration-yes", "-s", TPOT_TEST_MIGRATION_PLATFORM="1",
                              PATH=f"{self.bin}:{python_path}:{os.environ['PATH']}")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("migration_history", self.calls())
        self.assertNotIn("Elastic history", result.stdout)

    def classic(self, answers, **env):
        return subprocess.run(["bash", self.script, "-n", "-t", "s"], input=answers,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=self.home,
                              env=self.env(TPOT_GUM="off", TPOT_INSTALL_CONFIRMED="1",
                                           TPOT_INSTALL_PACKAGES_DONE="1", **env), timeout=30)

    def test_classic_requires_an_explicit_sudo_choice(self):
        result = self.classic("\n1\n3\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertGreaterEqual(result.stdout.count("Choose how sudo works"), 2)
        self.assertIn("More secure", result.stdout)
        self.assertIn("More convenient", result.stdout)
        self.assertIn("tpot_sudo_action=convenient", self.calls())
        self.assertNotIn("tpot_sudo_action=secure", self.calls())

    def test_unattended_locked_account_refuses_before_changes(self):
        result = self.install("-s", "-t", "s", FAKE_PASSWORD_STATE="L")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("--user-password-file", result.stdout)
        self.assertNotIn("ansible-playbook", self.calls())
        self.assertEqual(base.read(os.path.join(self.tpotce, ".env")), "TPOT_TYPE=HIVE\nWEB_USER=\n")

    def test_an_unknown_password_state_is_not_treated_as_usable(self):
        for state in ("error", "unexpected"):
            with self.subTest(state=state):
                result = self.install("-s", "-t", "s", FAKE_PASSWORD_STATE=state)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("password state", result.stdout)
                self.assertNotIn("ansible-playbook", self.calls())

    def test_weak_new_password_file_is_refused_before_configuration(self):
        path = os.path.join(self.home, "user-password")
        write(path, "short\n", 0o600)
        result = self.install("-s", "-t", "s", "--user-password-file", path, FAKE_PASSWORD_STATE="L")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("too weak", result.stdout)
        self.assertNotIn("ansible-playbook", self.calls())
        self.assertEqual(base.read(os.path.join(self.tpotce, ".env")), "TPOT_TYPE=HIVE\nWEB_USER=\n")

    def test_classic_sets_a_locked_accounts_password_through_a_private_file(self):
        playbook = os.path.join(self.bin, "ansible-playbook")
        write(playbook, STUBS["ansible-playbook"].replace("#!/bin/sh\n", """#!/bin/sh
if [ "${1##*/}" = sudo_mode.yml ]; then
  python3 - "$@" <<'PY'
import json, os, stat, sys
for arg in sys.argv[1:]:
    if arg.startswith("{"):
        path = json.loads(arg).get("tpot_user_password_file")
        if path:
            assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
            with open(path) as secret:
                assert secret.read() == "  Truly-different horse 874!  \\n"
            with open(os.path.join(os.environ["HOME"], "password-path"), "w") as out:
                out.write(path)
PY
  [ "$?" -eq 0 ] || exit 1
fi
"""), 0o755)
        result = self.classic("2\ny\nshort\nshort\n  Truly-different horse 874!  \n"
                              "not-the-same\n  Truly-different horse 874!  \n"
                              "  Truly-different horse 874!  \n", FAKE_PASSWORD_STATE="L")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("SSH", result.stdout)
        self.assertIn("Passwords do not match", result.stdout)
        self.assertNotIn("Truly-different", result.stdout + self.calls())
        path_file = os.path.join(self.home, "password-path")
        self.assertTrue(os.path.isfile(path_file), result.stdout)
        self.assertFalse(os.path.exists(base.read(path_file)))

    def test_classic_collects_the_sudo_password_only_once(self):
        write(os.path.join(self.bin, "sudo"), """#!/bin/sh
case "$*" in
  '-n -k true') exit 1 ;;
  '-S -p  -v'|'-S -k -p  -v')
    IFS= read -r password
    [ "$password" = '  Existing-access 874!  ' ]; exit $? ;;
  '-v') echo 'unexpected interactive sudo' >&2; exit 1 ;;
esac
""" + base.SUDO.partition("\n")[2], 0o755)
        code, output = base.at_terminal(
            ["bash", self.script, "-n", "-t", "s"],
            self.env(TPOT_GUM="off", TPOT_INSTALL_CONFIRMED="1", TPOT_INSTALL_PACKAGES_DONE="1"),
            self.home, answers=[("Choice (1-3", b"2\n"),
                                ("Enter your sudo password:", b"  Existing-access 874!  \n")])
        self.assertEqual(code, 0, output)
        self.assertEqual(output.count("Enter your sudo password"), 1, output)
        self.assertNotIn("Existing-access", output + self.calls())
        self.assertEqual(self.calls().count("--become-password-file -"), 3, self.calls())

    def test_sudo_mode_runs_after_the_last_privileged_install_step(self):
        for flags, action in (((), "secure"), (("--sudo-nopasswd",), "convenient")):
            with self.subTest(action=action):
                write(os.path.join(self.home, "calls"), "")
                result = self.install("-s", "-t", "s", *flags)
                self.assertEqual(result.returncode, 0, result.stdout)
                calls = self.calls().splitlines()
                mode = [line for line in calls if "ansible-playbook" in line and "sudo_mode.yml" in line]
                self.assertEqual(len(mode), 2, self.calls())
                self.assertIn(f"tpot_sudo_action={action}", mode[1])
                self.assertIn("tpot_cleanup_install=true", mode[1])
                self.assertIn("tpot_cleanup_install=false", mode[0])
                self.assertGreater(calls.index(mode[1]), next(i for i, line in enumerate(calls) if "grc netstat" in line))
                main = next(i for i, line in enumerate(calls) if "ansible-playbook" in line and "/tpot.yml" in line)
                self.assertLess(calls.index(mode[0]), main)
                self.assertIn("tpot_sudo_prepare=true", mode[0])
                self.assertNotIn("--tags", mode[1])

    def test_sudo_mode_failure_is_not_an_installation_success(self):
        path = os.path.join(self.bin, "ansible-playbook")
        write(path, STUBS["ansible-playbook"].replace(
            "#!/bin/sh\n", '#!/bin/sh\ncase "$*" in *tpot_sudo_prepare=false*) echo "sudo mode refused"; exit 1 ;; esac\n'),
            0o755)
        result = self.install("-s", "-M", "-t", "s")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertNotIn("T-Pot is installed", result.stdout)
        self.assertIn("sudo", result.stdout)
        self.assertEqual(self.marks(result.stdout)[-2:], ["@@tpot fail sudo", "@@tpot phase failed"])

    def test_user_password_path_is_forwarded_to_the_final_play(self):
        secret = os.path.join(self.home, "new user password")
        write(secret, "Distant-Otters!swim-47\n", 0o600)
        result = self.install("-s", "-t", "s", "--user-password-file", secret)
        self.assertEqual(result.returncode, 0, result.stdout)
        mode = [line for line in self.calls().splitlines() if "sudo_mode.yml" in line]
        self.assertEqual(len(mode), 2, self.calls())
        data = json.loads(mode[1][mode[1].index("{"):])
        self.assertEqual(data["tpot_user_password_file"], secret)
        self.assertNotIn("Distant-Otters!swim-47", self.calls() + result.stdout)

    def test_prepare_failure_prevents_host_reconfiguration(self):
        path = os.path.join(self.bin, "ansible-playbook")
        write(path, STUBS["ansible-playbook"].replace(
            "#!/bin/sh\n", '#!/bin/sh\ncase "$*" in *tpot_sudo_prepare=true*) echo "password refused"; exit 1 ;; esac\n'),
            0o755)
        result = self.install("-s", "-M", "-t", "s")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertNotIn("/tpot.yml", self.calls())
        self.assertNotIn(" pull", self.calls())
        self.assertIn("password refused", result.stdout)
        self.assertEqual(self.feed(result.stdout).step, "sudo_prepare")

    def test_missing_sudo_uses_the_explicit_root_handover_not_a_personal_rule(self):
        text = base.read("install.sh").replace(
            "unset CDPATH", """unset CDPATH
type () {
  [ "$*" != "-P sudo" ] || return 1
  builtin type "$@"
}""", 1)
        write(self.script, text, 0o755)
        write(os.path.join(self.bin, "su"), '#!/bin/sh\necho legacy-su >> "$HOME/calls"\nexit 1\n', 0o755)
        result = self.run_merged(self.script, "-s", "-t", "s")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--user", result.stdout)
        self.assertNotIn("legacy-su", self.calls())
        self.assertNotIn("ansible-playbook", self.calls())

    def sudo_from_file(self):
        write(os.path.join(self.bin, "sudo"), '#!/bin/sh\n'
              '[ "$*" != "-n -k true" ] || exit 1\n' + base.SUDO.split("\n", 1)[1], 0o755)
        script = STUBS["ansible-playbook"]
        capture = '''python3 - "$@" 3<&0 <<'PY'
import hashlib, json, os, stat, sys
args = sys.argv[1:]
if "--become-password-file" in args:
    path = args[args.index("--become-password-file") + 1]
    with os.fdopen(os.dup(3), "rb") if path == "-" else open(path, "rb") as stream:
        digest = hashlib.sha256(stream.read()).hexdigest()
        info = os.fstat(stream.fileno())
    temporary = [os.path.join(os.environ["HOME"], name) for name in os.listdir(os.environ["HOME"])
                 if name.startswith("tpot-install-password.")]
    with open(os.path.join(os.environ["HOME"], "become-observed.json"), "w") as stream:
        json.dump(dict(path=path, mode=stat.S_IMODE(info.st_mode), inode=info.st_ino,
                       digest=digest, temporary=temporary), stream)
PY
'''
        write(os.path.join(self.bin, "ansible-playbook"), script.replace("#!/bin/sh\n", "#!/bin/sh\n" + capture), 0o755)

    def test_readable_sudo_password_file_is_refused_before_installation(self):
        path = os.path.join(self.home, "sudo-pw")
        write(path, "test password\n", 0o644)
        result = self.install("-s", "-t", "s", "-B", path)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("chmod 600", result.stdout)
        self.assertNotIn("ansible-playbook", self.calls())
        self.assertNotIn("apt ", self.calls())

    def test_sudo_password_path_with_spaces_reaches_ansible_unchanged(self):
        self.sudo_from_file()
        path = os.path.join(self.home, "sudo password")
        write(path, "a test password\n", 0o600)
        result = self.install("-s", "-t", "s", "-B", path)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.home, "become-observed.json")), result.stdout)
        with open(os.path.join(self.home, "become-observed.json")) as stream:
            observed = json.load(stream)
        self.assertEqual(observed["path"], "-")
        self.assertEqual(observed["inode"], os.stat(path).st_ino)
        self.assertEqual(observed["digest"], hashlib.sha256(b"a test password\n").hexdigest())
        self.assertTrue(os.path.exists(path))
        self.assertIn("Remove the password file", result.stdout)

    def test_become_file_is_available_if_passwordless_sudo_changes_during_install(self):
        self.sudo_from_file()
        write(os.path.join(self.bin, "sudo"), base.SUDO, 0o755)
        path = os.path.join(self.home, "sudo-pw")
        write(path, "a test password\n", 0o600)
        result = self.install("-s", "-t", "s", "-B", path)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.home, "become-observed.json")),
                        "Ansible must receive -B even when sudo initially needs no password.")

    def test_sudo_password_stdin_is_private_and_removed_after_success_or_failure(self):
        self.sudo_from_file()
        password = "a synthetic password\n"
        for playbook_rc in ("0", "1"):
            with self.subTest(playbook_rc=playbook_rc):
                result = subprocess.run(["bash", self.script, "-s", "-t", "s", "-B", "-"],
                                        input=password, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        cwd=self.home, timeout=60,
                                        env=self.env(TPOT_GUM="off", TPOT_INSTALL_PACKAGES_DONE="1", TMPDIR=self.home,
                                                     FAKE_PLAYBOOK_RC=playbook_rc if playbook_rc != "0" else ""))
                self.assertEqual(result.returncode, int(playbook_rc), result.stdout)
                self.assertTrue(os.path.exists(os.path.join(self.home, "become-observed.json")), result.stdout)
                with open(os.path.join(self.home, "become-observed.json")) as stream:
                    observed = json.load(stream)
                self.assertEqual(observed["mode"], 0o600)
                self.assertEqual(observed["digest"], hashlib.sha256(password.encode()).hexdigest())
                self.assertEqual(len(observed["temporary"]), 1)
                self.assertFalse(os.path.exists(observed["temporary"][0]))
                self.assertNotIn(password.strip(), result.stdout + self.calls())

    def test_term_while_reading_stdin_removes_the_private_file(self):
        write(os.path.join(self.bin, "cat"), '#!/bin/sh\ntouch "$HOME/cat-ready"\nexec /bin/cat "$@"\n', 0o755)
        proc = subprocess.Popen(["bash", self.script, "-s", "-t", "s", "-B", "-"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, start_new_session=True, cwd=self.home,
                                env=self.env(TPOT_GUM="off", TMPDIR=self.home))
        try:
            until = time.monotonic() + 5
            while not os.path.exists(os.path.join(self.home, "cat-ready")) and time.monotonic() < until:
                time.sleep(0.01)
            self.assertTrue(os.path.exists(os.path.join(self.home, "cat-ready")))
            proc.send_signal(signal.SIGTERM)
            try:
                result = proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.fail("The installer did not cancel while its stdin reader was waiting.")
            self.assertEqual(result, 130)
            self.assertFalse([name for name in os.listdir(self.home) if name.startswith("tpot-install-password.")])
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate(timeout=5)

    def test_private_password_does_not_leak_through_shell_tracing(self):
        path = os.path.join(self.home, "sudo-pw")
        write(path, "trace-must-not-show-this\n", 0o600)
        result = subprocess.run(["bash", "-x", self.script, "-s", "-t", "s", "-B", path],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                stdin=subprocess.DEVNULL, cwd=self.home, timeout=60,
                                env=self.env(TPOT_GUM="off", TPOT_INSTALL_PACKAGES_DONE="1"))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("trace-must-not-show-this", result.stdout)

    def test_missing_freshness_hooks_are_named_in_the_final_summary(self):
        result = self.install("-s", "-t", "s")
        self.assertEqual(result.returncode, 0, result.stdout)
        summary = result.stdout[result.stdout.rindex("T-Pot is installed"):]
        self.assertIn("Git freshness hooks could not be installed", summary)

    def link_manager(self):
        """tpot on PATH is the launcher of this checkout, as the playbook links it."""
        write(os.path.join(self.tpotce, "tpot"), "#!/bin/sh\nexit 0\n", 0o755)
        os.symlink(os.path.join(self.tpotce, "tpot"), os.path.join(self.bin, "tpot"))

    def test_manager_without_venv_warns(self):
        self.link_manager()
        result = self.install("-s", "-t", "s")
        self.assertEqual(result.returncode, 0, result.stdout)
        summary = result.stdout[result.stdout.rindex("T-Pot is installed"):]
        self.assertNotIn("The T-Pot Manager is ready", summary)
        self.assertIn("### [WARNING] - The T-Pot Manager is linked, but its Python environment is not ready. "
                      "Run: tpot setup", summary)
        self.assertNotIn("Traceback", result.stdout)

    def test_manager_with_venv_is_ready(self):
        self.link_manager()
        venv = os.path.join(self.data, "tpotce", "venv")
        write(os.path.join(venv, "bin", "python3"), "#!/bin/sh\nexit 0\n", 0o755)
        with open(os.path.join(self.tpotce, "tpotctl", "requirements.txt"), "rb") as handle:
            write(os.path.join(venv, "tpot-requirements.sha256"), hashlib.sha256(handle.read()).hexdigest() + "\n")
        result = self.install("-s", "-t", "s")
        self.assertEqual(result.returncode, 0, result.stdout)
        summary = result.stdout[result.stdout.rindex("T-Pot is installed"):]
        self.assertIn("The T-Pot Manager is ready, run it with: tpot", summary)
        self.assertNotIn("Python environment is not ready", summary)

    def test_installing_a_checkout_without_generated_configuration_helpers(self):
        for name in ("generated.py", "git_hooks.py"):
            os.unlink(os.path.join(self.tpotce, "tpotctl", name))
        path = os.path.join(self.tpotce, ".env")
        for existing in (True, False):
            with self.subTest(existing=existing):
                write(os.path.join(self.home, "calls"), "")
                write(path, "TPOT_TYPE=HIVE\nWEB_USER=\nLOCAL_VALUE=keep\n", 0o644)
                if not existing:
                    os.unlink(path)
                result = self.install("-s", "-t", "s")
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn("ansible-playbook", self.calls())
                self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
                with open(path, encoding="utf-8") as handle:
                    text = handle.read()
                if existing:
                    self.assertIn("LOCAL_VALUE=keep", text)
                self.assertNotIn("T-Pot sources sha256:", text)
                self.assertIn("source fingerprints are not available", result.stdout)
                self.assertNotIn("can't open file", result.stdout)
                with open(os.path.join(self.tpotce, "docker-compose.yml"), encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), "# T-Pot: SENSOR\nservices: {}\n")

    def test_an_older_checkout_without_the_pull_reader_still_pulls(self):
        """-b an older branch: its tpotctl/runlog.py is missing or has no command line (pull-output), the
        pull runs under the spinner of before and the assistant still counts the images."""
        helper = os.path.join(self.tpotce, "tpotctl", "runlog.py")
        for variant in ("missing", "no command line"):
            if variant == "missing":
                os.unlink(helper)
            else:
                write(helper, "PREFIX = '@@tpot '\n")
            for marks in ([], ["-M"]):
                with self.subTest(variant=variant, marks=marks):
                    write(os.path.join(self.home, "calls"), "")
                    result = self.install("-s", "-t", "s", *marks)
                    self.assertEqual(result.returncode, 0, result.stdout[-800:])
                    self.assertIn(" pull", self.calls())
                    self.assertNotIn("can't open file", result.stdout)
                    self.assertNotIn("Not all images could be pulled", result.stdout)
                    self.assertIn("### [OK] - Pulling the images", result.stdout)
                    with open(os.path.join(self.home, "install_tpot_pull.log"), encoding="utf-8") as handle:
                        self.assertIn(" cowrie Pulled", handle.read())
                    if marks:
                        progress = self.feed(result.stdout)
                        self.assertEqual((progress.images, progress.images_done), (2, 2))

    def test_a_failing_present_stamp_helper_is_not_treated_as_an_old_checkout(self):
        write(os.path.join(self.tpotce, "tpotctl", "generated.py"), "raise SystemExit(1)\n")
        result = self.install("-s", "-t", "s")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertNotIn("ansible-playbook", self.calls())
        self.assertIn("config file could not be secured", result.stdout)

    def test_support_tiers_in_classic_and_assistant_engine_runs(self):
        for name, (text, state) in OS_RELEASES.items():
            for marks in ([], ["-M"]):
                with self.subTest(distribution=name, marks=marks):
                    write(os.path.join(self.home, "os-release"), text)
                    write(os.path.join(self.home, "calls"), "")
                    result = self.install("-s", "-t", "s", *marks)
                    self.assertEqual(result.returncode, 1 if state == "fail" else 0, result.stdout)
                    if state == "fail":
                        self.assertNotIn("ansible-playbook", self.calls())
                        self.assertNotIn("best effort", result.stdout)
                    else:
                        self.assertIn(SUPPORT_POLICY, result.stdout)
                        self.assertIn("ansible-playbook", self.calls())
                        self.assertLess(result.stdout.index(SUPPORT_POLICY),
                                        result.stdout.index("PLAY [T-Pot]"))
                        self.assertNotIn("best effort", result.stdout)

    def test_mobile_installs_on_debian_and_32bit_raspbian_is_refused(self):
        if sys.platform == "darwin":
            # The fixture emulates Debian, where sed -i takes no backup suffix.
            write(os.path.join(self.bin, "sed"), '#!/bin/sh\nif [ "$1" = -i ]; then shift; '
                  'exec /usr/bin/sed -i "" "$@"; fi\nexec /usr/bin/sed "$@"\n', 0o755)
        mobile_compose = "# T-Pot: MOBILE\nservices:\n  mobile: {}\n"
        write(os.path.join(self.tpotce, "compose", "mobile.yml"), mobile_compose)
        write(os.path.join(self.home, "os-release"), OS_RELEASES["pi with debian identity"][0])
        result = self.install("-s", "-t", "m")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("best effort", result.stdout)
        self.assertIn("T-Pot mobile is installed (MOBILE)", result.stdout)
        from tpotctl.envfile import EnvFile
        self.assertEqual(EnvFile(os.path.join(self.tpotce, ".env")).values()["TPOT_TYPE"], "MOBILE")
        ansible = next(line for line in self.calls().splitlines() if "ansible-playbook" in line
                       and "/tpot.yml" in line)
        self.assertIn("-e tpot_install_type=m", ansible)
        with open(os.path.join(self.tpotce, "docker-compose.yml"), encoding="utf-8") as handle:
            compose = handle.read()
        fingerprint = generated.configuration_fingerprint(mobile_compose, self.tpotce, "compose")
        self.assertEqual(compose, generated.stamp_text(mobile_compose, fingerprint))
        write(os.path.join(self.home, "os-release"), OS_RELEASES["raspbian"][0])
        write(os.path.join(self.home, "calls"), "")
        result = self.install("-s", "-t", "m")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("Only the following distributions are supported", result.stdout)
        self.assertNotIn("Raspbian", result.stdout)
        self.assertNotIn("ansible-playbook", self.calls())

    def test_custom_mobile_checks_before_writing_and_installs_without_web_user(self):
        if sys.platform == "darwin":
            write(os.path.join(self.bin, "sed"), '#!/bin/sh\nif [ "$1" = -i ]; then shift; '
                  'exec /usr/bin/sed -i "" "$@"; fi\nexec /usr/bin/sed "$@"\n', 0o755)
        compose = Path(self.tpotce, "docker-compose.yml")
        env = Path(self.tpotce, ".env")
        before = env.read_bytes()
        custom = Path(self.home, "custom.yml")
        valid = ("services:\n  tpotinit: {}\n  elasticsearch: {}\n  logstash:\n"
                 "    environment: [TPOT_TYPE=MOBILE]\n")
        custom.write_text(valid + "  nginx: {}\n")
        args = ("-s", "-t", "m", "-c", str(custom))
        rejected = self.install(*args)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("nginx", rejected.stdout)
        self.assertEqual(env.read_bytes(), before)
        self.assertFalse(compose.exists())
        custom.write_text(valid)
        accepted = self.install(*args)
        self.assertEqual(accepted.returncode, 0, accepted.stdout)
        self.assertEqual(compose.read_text(), valid)
        from tpotctl.envfile import EnvFile
        values = EnvFile(str(env)).values()
        self.assertEqual((values["TPOT_TYPE"], values["WEB_USER"]), ("MOBILE", ""))

    def test_install_platform_function_matches_shared_install_matrix(self):
        source = base.read("install.sh")
        match = re.search(r"^fuCHECK_INSTALL_PLATFORM\(\) \{\n.*?^\}", source, re.M | re.S)
        self.assertIsNotNone(match, "install.sh must expose its platform decision as fuCHECK_INSTALL_PLATFORM")
        code = ("fuUI_ERROR() { printf 'ERROR: %s\\n' \"$*\" >&2; }\n"
                "fuUI_INFO() { :; }\n" + match.group(0) + "\nfuCHECK_INSTALL_PLATFORM \"$@\"\n")
        edition_letters = {"standard": "h", "sensor": "s", "llm": "l", "mini": "i",
                           "mobile": "m", "tarpit": "t"}
        cases = json.loads(base.read("tpotctl/tests/platform_cases.json"))
        for case in cases:
            if case["operation"] != "install":
                continue
            with self.subTest(name=case["name"]):
                args = ["debian" if case["os_id"] == "debian" else case["os_id"],
                        "Debian GNU/Linux" if case["os_id"] == "debian" else case["os_id"],
                        "" if case["os_major"] is None else str(case["os_major"]),
                        case["machine"], str(case["userland_bits"]),
                        "1" if case["raspberry_pi_os"] else "0",
                        edition_letters[case["edition"]], "0"]
                result = subprocess.run(["bash", "-c", code, "test", *args], capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, case["expected"] == "allow", result.stderr)

    def test_install_platform_function_refuses_nonmobile_and_custom_pi_editions(self):
        source = base.read("install.sh")
        match = re.search(r"^fuCHECK_INSTALL_PLATFORM\(\) \{\n.*?^\}", source, re.M | re.S)
        self.assertIsNotNone(match, "install.sh must expose its platform decision as fuCHECK_INSTALL_PLATFORM")
        code = ("fuUI_ERROR() { printf 'ERROR: %s\\n' \"$*\" >&2; }\n"
                "fuUI_INFO() { :; }\n" + match.group(0) + "\nfuCHECK_INSTALL_PLATFORM \"$@\"\n")
        for edition, custom, allowed in (("m", "0", True), ("h", "0", False), ("m", "1", False)):
            with self.subTest(edition=edition, custom=custom):
                args = ["debian", "Debian GNU/Linux", "13", "aarch64", "64", "1", edition, custom]
                result = subprocess.run(["bash", "-c", code, "test", *args], capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, allowed, result.stderr)

    def test_selected_edition_is_rechecked_before_install_questions(self):
        source = base.read("install.sh")
        selected = source.rfind("\nask_type\n")
        gate = source.rfind("if ! fuCHECK_INSTALL_PLATFORM")
        next_question = source.find("\nask_web_user\n", selected)
        self.assertGreater(selected, 0)
        self.assertGreater(gate, selected)
        self.assertGreater(next_question, gate)

    def test_install_script_raspberry_pi_marker_is_explicit(self):
        source = base.read("install.sh")
        match = re.search(r"^fuIS_RPI_OS\(\) \{\n.*?^\}", source, re.M | re.S)
        self.assertIsNotNone(match, "install.sh must expose its Raspberry Pi OS marker check as fuIS_RPI_OS")
        with tempfile.TemporaryDirectory() as tmp:
            marker = os.path.join(tmp, "rpi-issue")
            with open(marker, "w", encoding="utf-8") as handle:
                handle.write("Raspberry Pi OS release\n")
            code = match.group(0) + '\nfuIS_RPI_OS "$1"\n'
            self.assertEqual(subprocess.run(["bash", "-c", code, "test", marker]).returncode, 0)
            with open(marker, "w", encoding="utf-8"):
                pass
            self.assertEqual(subprocess.run(["bash", "-c", code, "test", marker]).returncode, 2)
            self.assertEqual(subprocess.run(["bash", "-c", code, "test", os.path.join(tmp, "missing")])
                             .returncode, 1)

    def test_32bit_systems_stop_before_anything_happens(self):
        """The userland counts, not the kernel: a 32-bit Raspberry Pi OS boots an aarch64 kernel on a Pi 4/5
        (getconf LONG_BIT says 32 there). An unknown userland bitness is not treated as 64-bit."""
        write(os.path.join(self.bin, "uname"),
              '#!/bin/sh\ncase "$*" in\n  -m) echo "${FAKE_UNAME_M}"; exit 0 ;;\nesac\n'
              f'exec {os.path.join(self.bin, "uname.real")} "$@"\n', 0o755)
        write(os.path.join(self.bin, "uname.real"), UNAME, 0o755)
        write(os.path.join(self.bin, "getconf"),
              '#!/bin/sh\n[ -n "${FAKE_LONG_BIT}" ] || exit 1\necho "${FAKE_LONG_BIT}"\n', 0o755)
        for machine, bits, ok in (("aarch64", "32", False), ("armv7l", "32", False), ("i686", "32", False),
                                  ("x86_64", "32", False), ("riscv64", "64", False),
                                  ("aarch64", "64", True), ("x86_64", "64", True), ("x86_64", "", False)):
            for marks in ([], ["-M"]):
                with self.subTest(machine=machine, bits=bits, marks=marks):
                    write(os.path.join(self.home, "calls"), "")
                    result = self.install("-s", "-t", "s", *marks, FAKE_UNAME_M=machine, FAKE_LONG_BIT=bits)
                    if ok:
                        self.assertEqual(result.returncode, 0, result.stdout[-800:])
                        self.assertNotIn("64-bit system", result.stdout)
                        continue
                    self.assertEqual(result.returncode, 1, result.stdout[-800:])
                    expected = f"T-Pot needs a 64-bit system (x86-64 or arm64), this one is {machine}"
                    if bits:
                        expected += f" with a {bits}-bit userland"
                    self.assertIn(expected + ".", result.stdout)
                    self.assertNotIn("Only the following distributions", result.stdout)
                    self.assertEqual(self.calls(), "")
                    if marks:
                        self.assertEqual(self.marks(result.stdout)[-2:],
                                         ["@@tpot fail checks", "@@tpot phase failed"])

    def test_wsl2_stops_before_anything_happens(self):
        """WSL2 is Linux to uname -s, its kernel release names Microsoft: no T-Pot host."""
        for release, ok in (("5.15.153.1-microsoft-standard-WSL2", False), ("4.4.0-19041-Microsoft", False),
                            ("6.12.48+deb13-amd64", True)):
            for marks in ([], ["-M"]):
                with self.subTest(release=release, marks=marks):
                    write(os.path.join(self.home, "calls"), "")
                    result = self.install("-s", "-t", "s", *marks, FAKE_UNAME_R=release)
                    if ok:
                        self.assertEqual(result.returncode, 0, result.stdout[-800:])
                        self.assertNotIn("WSL2", result.stdout)
                        continue
                    self.assertEqual(result.returncode, 1, result.stdout[-800:])
                    self.assertIn("T-Pot does not run on WSL2, it needs a Linux host of its own.", result.stdout)
                    self.assertNotIn("Only the following distributions", result.stdout)
                    self.assertEqual(self.calls(), "")
                    if marks:
                        self.assertEqual(self.marks(result.stdout)[-2:],
                                         ["@@tpot fail checks", "@@tpot phase failed"])

    # T-Pot runs its containers as uid and gid 2000, the playbook makes the user and group tpot for them.
    # The cases are tpotctl/tests/account_cases.json, the assistant and the playbook follow the same ones
    # (test_installer.py).
    def accounts(self, passwd=(), group=()):
        """The accounts of the host: the getent stub answers from these lines, nothing else exists."""
        for database, lines in (("passwd", passwd), ("group", group)):
            write(os.path.join(self.home, "etc", database), "".join(line + "\n" for line in lines))

    def test_a_foreign_tpot_account_stops_before_anything_happens(self):
        """The containers of T-Pot need uid and gid 2000, the playbook makes the user and group tpot for them. A
        login or account of that name, or a uid or gid 2000 of another name, stops here with the cause and the
        way out, before a package is installed. On a real Debian the playbook turned an existing login tpot
        into that system account without a word and stopped on a taken uid 2000 only after it had installed
        Docker (the evidence of the stage 3 plan)."""
        for case in ACCOUNT_CASES:
            if not case["stop"]:
                continue
            for marks in ([], ["-M"]):
                with self.subTest(case=case["case"], marks=marks):
                    write(os.path.join(self.home, "calls"), "")
                    self.accounts(case["passwd"], case["group"])
                    result = self.install("-s", "-t", "s", *marks, FAKE_WHOAMI=case["login"])
                    self.assertEqual(result.returncode, 1, result.stdout[-800:])
                    for text in [ACCOUNT_WORDS[case["stop"]]] + case["says"]:
                        self.assertIn(text, result.stdout)
                    for tool in ("userdel", "groupdel"):
                        if case["fix"] and tool in case["fix"]:
                            self.assertIn(case["fix"], result.stdout)
                        else:
                            self.assertNotIn(tool, result.stdout)
                    if case["fix"] and "userdel" in case["fix"]:
                        self.assertIn(ACCOUNTS["home"], result.stdout)
                    else:
                        self.assertNotIn(ACCOUNTS["home"], result.stdout)
                    for text in case.get("silent", []):
                        self.assertNotIn(text, result.stdout)
                    self.assertEqual(self.calls(), "")
                    if marks:
                        self.assertEqual(self.marks(result.stdout)[-2:],
                                         ["@@tpot fail checks", "@@tpot phase failed"])

    def test_the_account_of_the_containers_and_free_names_pass(self):
        """An installed T-Pot (update, reinstall) has the user and group tpot with uid and gid 2000, a stale group
        of an interrupted run has gid 2000 too: nothing to stop. The accounts of others do not matter."""
        for case in ACCOUNT_CASES:
            if case["stop"]:
                continue
            with self.subTest(case=case["case"]):
                write(os.path.join(self.home, "calls"), "")
                self.accounts(case["passwd"], case["group"])
                result = self.install("-s", "-t", "s", FAKE_WHOAMI=case["login"])
                self.assertEqual(result.returncode, 0, result.stdout[-800:])
                self.assertIn("ansible-playbook", self.calls())

    def test_the_login_is_checked_even_where_getent_gives_no_answer(self):
        """Only the login is known without account data (no getent, a broken NSS): tpot is refused, any other
        login goes on, nothing else is guessed."""
        write(os.path.join(self.bin, "getent"), "#!/bin/sh\nexit 127\n", 0o755)
        write(os.path.join(self.home, "calls"), "")
        result = self.install("-s", "-t", "s", FAKE_WHOAMI="tpot")
        self.assertEqual(result.returncode, 1, result.stdout[-800:])
        self.assertIn("as tpot", result.stdout)
        self.assertEqual(self.calls(), "")
        result = self.install("-s", "-t", "s", FAKE_WHOAMI="analyst")
        self.assertEqual(result.returncode, 0, result.stdout[-800:])
        self.assertIn("ansible-playbook", self.calls())

    def test_an_exported_cdpath_changes_neither_the_source_nor_the_files(self):
        """r3-RB 5: started as co/install.sh from the folder above its clone with an exported CDPATH,
        the installer still takes branch and origin of that clone (not master of telekom-security) and
        the relative -B / -c files it was given (not a search that prints the folder twice)."""
        work = os.path.join(self.home, "work")
        clone = os.path.join(work, "co")
        write(os.path.join(clone, "install.sh"), base.read("install.sh"), 0o755)
        write(os.path.join(clone, "version"), NEW + "\n")
        git = ["git", "-C", clone, "-c", "user.name=T-Pot", "-c", "user.email=tpot@example.invalid"]
        for args in (["init", "-q", "-b", "cdpath-test"], ["commit", "-q", "--allow-empty", "-m", "test"],
                     ["remote", "add", "origin", "https://example.invalid/fork/tpotce"]):
            subprocess.run(git + args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        write(os.path.join(work, "files", "sudo-pw"), "Sudo-pw-0815\n", 0o600)
        write(os.path.join(work, "files", "my.yml"), "services: {}\n")
        write(os.path.join(self.bin, "sudo"), '#!/bin/sh\nfor a in "$@"; do [ "$a" = -S ] && cat > "$HOME/sudo.in"; done\n'
              + base.SUDO.split("\n", 1)[1], 0o755)
        result = subprocess.run(["bash", "co/install.sh", "-s", "-t", "s", "-B", "files/sudo-pw", "-c", "files/my.yml"],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                                env=self.env(TPOT_GUM="off", TPOT_INSTALL_PACKAGES_DONE="1",
                                             CDPATH=".:/nonexistent-tpot-cdpath"),
                                cwd=work, stdin=subprocess.DEVNULL, timeout=60)
        out = result.stdout
        self.assertEqual(result.returncode, 0, out)
        self.assertIn("Source: https://example.invalid/fork/tpotce at cdpath-test", out)
        self.assertNotIn("No such file", out)
        with open(os.path.join(self.home, "sudo.in"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "Sudo-pw-0815\n")
        self.assertNotIn("Sudo-pw-0815", out + self.calls())
        installed = re.search(r"Installing your own compose file (.*)\.\n", out).group(1)
        self.assertEqual(os.path.realpath(installed), os.path.realpath(os.path.join(work, "files", "my.yml")))
        with open(os.path.join(self.tpotce, "docker-compose.yml"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "services: {}\n")

    def test_the_readme_recommends_P_over_p(self):
        """known r3: -p puts the web password into the argv of install.sh (ps, /proc/<pid>/cmdline,
        the shell history), -P reads it from a file or stdin: the README names -P first, says why and
        no example of it hands a password with -p."""
        readme = base.read("README.md")
        section = readme[readme.index("## Unattended Installation"):]
        section = section[:section.index("\n## ", 1)]
        usage = re.search(r"\./install\.sh -s -t <type> [^\n]*", section).group(0)
        self.assertIn("[-P <file> | -p <password>]", usage)
        rows = {m.group(1): m.group(2) for m in re.finditer(r"^\| `(-\w)` \| (.*) \|$", section, re.M)}
        self.assertLess(list(rows).index("-P"), list(rows).index("-p"))
        self.assertIn("process list", rows["-p"])
        self.assertIn("`-P`", rows["-p"])
        for block in re.findall(r"```\n(.*?)```", readme, re.S):
            for line in block.splitlines():
                if "install.sh" in line:
                    self.assertNotRegex(line, r"\s-p\s+(?!<password>)", line)     # the usage line names it

    def test_usage_errors(self):
        for args, text in ((["-Z"], "Unknown option -Z."), (["-t"], "Option -t requires an argument."),
                           (["--user"], "--user requires an argument"),
                           (["--user-password-file="], "--user-password-file requires an argument"),
                           (["-t", "x"], "Invalid installation type: x"),
                           (["-s"], "-t is required"), (["-s", "-t", "h"], "-u and -p (or -P) are required"),
                           (["-c", os.path.join(self.home, "missing.yml")], "does not exist"),
                           (["-c", self.script, "-t", "i"], "With -c the type is h")):
            with self.subTest(args=args):
                self.assert_usage_error(self.run_script(self.script, *args, env=self.env()), text, "install.sh")

    def feed(self, text):
        progress = installer.Progress()
        for line in text.splitlines():
            progress.feed(line)
        return progress

    def test_marks_run_feeds_the_progress(self):
        result = self.install("-s", "-M", "-t", "s")
        self.assertEqual(result.returncode, 0, result.stdout)
        progress = self.feed(result.stdout)
        self.assertEqual((progress.phase, progress.tasks, progress.tasks_done), ("done", 2, 2))
        self.assertEqual((progress.images, progress.images_done), (2, 2))
        self.assertEqual((progress.failed_task, progress.warnings, progress.fraction), ("", [], 1.0))
        # the pull progress reaches the assistant after its mark; the raw docker lines only go into the log
        self.assertLess(result.stdout.index("@@tpot phase pull"), result.stdout.index("@@tpot pull "))
        self.assertNotIn(" cowrie Pulled", result.stdout)
        self.assertNotIn("\x1b", result.stdout)
        self.assertNotIn("telekom security", result.stdout)
        self.assertLess(result.stdout.index("@@tpot phase done"), result.stdout.index("### T-Pot is installed"))

    def test_marks_run_keeps_the_log_of_a_failed_package_step(self):
        """install.sh -s -M (the assistant): the package step goes through for the assistant and into
        ~/install_tpot_prepare.log as well, which the summary names (fuUI_SPIN tees in the marks mode)."""
        write(os.path.join(self.bin, "apt"), "#!/bin/sh\necho \"E: Unable to locate package $*\"\nexit 100\n",
              0o755)
        result = self.run_merged(self.script, "-s", "-M", "-t", "s")
        self.assertEqual(result.returncode, 1, result.stdout)
        log = os.path.join(self.home, "install_tpot_prepare.log")
        self.assertTrue(os.path.exists(log), result.stdout[-600:])
        with open(log, encoding="utf-8") as handle:
            self.assertIn("E: Unable to locate package", handle.read())
        self.assertIn("E: Unable to locate package", result.stdout)          # the assistant sees it too
        summary = result.stdout[result.stdout.index("### T-Pot is not installed"):]
        self.assertIn("### [FAILED] - The packages the installer needs could not be installed", summary)
        self.assertIn(f"Review {log}", summary)
        self.assertNotIn("ansible-playbook", self.calls())

    def test_marks_run_keeps_the_log_of_the_pull(self):
        """The pull in the marks mode: in ~/install_tpot_pull.log, and the progress still counts it."""
        result = self.install("-s", "-M", "-t", "s")
        self.assertEqual(result.returncode, 0, result.stdout)
        with open(os.path.join(self.home, "install_tpot_pull.log"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(" cowrie Pulled", text)
        self.assertIn(" nginx Pulled", text)
        progress = self.feed(result.stdout)
        self.assertEqual((progress.images, progress.images_done), (2, 2))

    def test_marks_run_warns_about_the_pull(self):
        result = self.install("-s", "-M", "-t", "s", FAKE_PULL_RC="1")
        self.assertEqual(result.returncode, 0, result.stdout)
        progress = self.feed(result.stdout)
        self.assertEqual(len(progress.warnings), 1)
        self.assertEqual(progress.phase, "done")
        self.assertIn("### [WARNING] - Not all images could be pulled", result.stdout)

    def test_plain_run_ends_with_a_summary(self):
        result = self.install("-s", "-t", "s")
        self.assertEqual(result.returncode, 0, result.stdout)
        out = result.stdout
        self.assertIn("### Pulling the images", out)
        self.assertIn("2 of 2 images ready", out)
        self.assertIn("### [OK] - Images pulled", out)
        self.assertEqual(out.count("install_tpot_pull.log"), 1, out)   # the log is named once
        # the raw output of the pull is in its log, not on the screen
        self.assertNotIn("cowrie Pulled", out)
        with open(os.path.join(self.home, "install_tpot_pull.log"), encoding="utf-8") as handle:
            self.assertIn("cowrie Pulled", handle.read())
        summary = out[out.index("### T-Pot is installed"):]
        self.assertIn("### [OK] - T-Pot sensor is installed (SENSOR)", summary)
        self.assertIn("### [NEXT] - Reboot, then re-connect via SSH on tcp/64295", summary)
        self.assertIn("tpot sensors add", summary)
        self.assertIn("The honeypots start only after the SENSOR is added on the HIVE.", summary)
        self.assertIn("grc netstat -tulpen", self.calls())

    def test_a_failed_playbook_ends_with_a_summary(self):
        result = self.install("-s", "-t", "s", FAKE_PLAYBOOK_RC="2")
        self.assertEqual(result.returncode, 1, result.stdout)
        summary = result.stdout[result.stdout.index("### T-Pot is not installed"):]
        self.assertIn("### [FAILED] - The playbook failed", summary)
        self.assertIn("install_tpot.log", summary)
        self.assertNotIn(" pull", self.calls())
        marks = self.install("-s", "-M", "-t", "s", FAKE_PLAYBOOK_RC="2")
        self.assertEqual(marks.returncode, 1)
        progress = self.feed(marks.stdout)
        self.assertEqual((progress.phase, progress.failed_task), ("failed", "Task two"))

    def marks(self, out):
        return [line for line in out.splitlines() if line.startswith("@@tpot ")]

    def assert_failed_in(self, result, phase, rc=1):
        """The run says which phase failed (@@tpot fail <phase>, runlog) and that it failed (@@tpot phase
        failed, installer.Progress), both before its summary; the assistant's view keeps that phase."""
        self.assertEqual(result.returncode, rc, result.stdout[-800:])
        marks = self.marks(result.stdout)
        self.assertEqual(marks[-2:], [f"@@tpot fail {phase}", "@@tpot phase failed"], marks)
        self.assertEqual(marks.count("@@tpot phase failed"), 1)
        self.assertLess(result.stdout.index("@@tpot phase failed"), result.stdout.index("### T-Pot is not installed")
                        if rc == 1 else result.stdout.index("### The installation was stopped"))
        progress = self.feed(result.stdout)
        self.assertEqual(progress.phase, "failed")
        last = [m.split()[2] for m in marks if m.startswith("@@tpot phase ") and m != "@@tpot phase failed"]
        self.assertEqual(last[-1], phase)
        from tpotctl import runlog
        run = runlog.Run()
        for line in result.stdout.splitlines():
            run.feed(line)
        self.assertEqual(run.failed, {phase})

    def test_every_failure_marks_its_phase(self):
        """K: not only the playbook: a failed check, package step, clone or pull stop says so in the marks,
        so the assistant does not show the phase as running (install_failed / install_stopped)."""
        playbook = os.path.join(self.tpotce, "installer", "install", "tpot.yml")
        ports = "#!/bin/sh\necho 'LISTEN 0 100 0.0.0.0:25 0.0.0.0:*'\n"
        apt = "#!/bin/sh\necho 'E: Unable to locate package'\nexit 100\n"
        git = "#!/bin/sh\necho 'fatal: repository not found' >&2\nexit 128\n"
        # step, the stubs it needs (None: removed), its run, the phase that failed, the exit code
        cases = (("checks", {"ss": ports}, lambda: self.install("-s", "-M", "-t", "s"), "checks", 1),
                 ("packages", {"apt": apt}, lambda: self.run_merged(self.script, "-s", "-M", "-t", "s"),
                  "packages", 1),
                 # the clone goes into the log of the packages, so it is their phase
                 ("clone", {"git": git, playbook: None}, lambda: self.install("-s", "-M", "-t", "s"), "packages", 1),
                 ("playbook", {}, lambda: self.install("-s", "-M", "-t", "s", FAKE_PLAYBOOK_RC="2"), "playbook", 1),
                 ("pull stopped", {}, lambda: self.install("-s", "-M", "-t", "s", FAKE_PULL_RC="130"), "pull", 130))
        for step, stubs, run, phase, rc in cases:
            with self.subTest(step=step):
                for name, text in stubs.items():
                    path = name if os.path.isabs(name) else os.path.join(self.bin, name)
                    if text is None:
                        os.remove(path)
                    else:
                        write(path, text, 0o755)
                try:
                    self.assert_failed_in(run(), phase, rc)
                finally:
                    for name in stubs:
                        if name == playbook:
                            write(playbook, "- hosts: all\n")
                        elif name in STUBS:
                            write(os.path.join(self.bin, name), STUBS[name], 0o755)
                        else:
                            os.remove(os.path.join(self.bin, name))

    def test_an_early_stop_marks_the_checks(self):
        """As root, on another distribution or release: the marks say the checks failed."""
        write(os.path.join(self.home, "os-release"), 'NAME="Debian GNU/Linux"\nVERSION_ID="12"\n')
        result = self.install("-s", "-M", "-t", "s")
        self.assertEqual(result.returncode, 1, result.stdout[-800:])
        self.assertEqual(self.marks(result.stdout)[-2:], ["@@tpot fail checks", "@@tpot phase failed"])
        self.assertEqual(self.feed(result.stdout).phase, "failed")

    def test_root_and_another_distribution_mark_the_checks(self):
        """r2-RA 8: the root check and the distribution check mark the checks as failed as well (without
        mark_failed there the assistant shows the checks still running). Root is a copy of install.sh whose
        root check takes 0 for EUID (the tests do not run as root)."""
        line = "if [ ${EUID} -eq 0 ];"
        text = base.read("install.sh")
        self.assertEqual(text.count(line), 1)
        root = os.path.join(self.home, "src", "install_root.sh")
        write(root, text.replace(line, "if [ 0 -eq 0 ];"), 0o755)
        result = self.run_merged(root, "-s", "-M", "-t", "s", TPOT_INSTALL_PACKAGES_DONE="1")
        self.assertEqual(result.returncode, 1, result.stdout[-800:])
        self.assertIn("This script should not be run as root.", result.stdout)
        self.assertEqual(self.marks(result.stdout)[-2:], ["@@tpot fail checks", "@@tpot phase failed"])
        write(os.path.join(self.home, "os-release"), 'NAME="Gentoo"\nVERSION_ID="2.17"\n')
        result = self.install("-s", "-M", "-t", "s")
        self.assertEqual(result.returncode, 1, result.stdout[-800:])
        self.assertIn("Only the following distributions are supported", result.stdout)
        self.assertEqual(self.marks(result.stdout)[-2:], ["@@tpot fail checks", "@@tpot phase failed"])

    def test_the_comment_of_mark_failed_says_what_the_assistant_does(self):
        """r2-RA 9: installer.Progress does not keep the phase it was in, the assistant marks the step that
        failed (@@tpot fail <phase>)."""
        function = re.search(r"^mark_failed\(\) \{\n(.*?)^\}", base.read("install.sh"), re.M | re.S).group(1)
        self.assertNotIn("keeps the phase it was in", function)
        self.assertIn("the assistant marks the step that failed", " ".join(function.replace("#", " ").split()))

    def test_no_os_release(self):
        """r2-RA 11: macOS has no /etc/os-release (the awk of the tests reads $HOME/os-release for it): no
        awk error on stderr, the message about the distributions."""
        os.remove(os.path.join(self.home, "os-release"))
        result = subprocess.run(["bash", self.script, "-s", "-t", "s"], capture_output=True, universal_newlines=True,
                                env=self.env(TPOT_GUM="off", TPOT_INSTALL_PACKAGES_DONE="1"), cwd=self.home,
                                stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("### [ERROR] - Only the following distributions are supported", result.stderr)
        self.assertEqual([line for line in result.stderr.splitlines() if not line.startswith("###")], [],
                         result.stderr)

    def spy_on_the_children(self, verifier):
        """Every stub and a few real tools write down whether the web password is in their environment."""
        real = {name: shutil.which(name) for name in ("sed", "cp", "base64", "git", "tr", "whoami", "grep")}
        # the real env and grep: a spy in the grep stub must not call itself
        spy = (f'{shutil.which("env") or "/usr/bin/env"} | {real["grep"] or "/usr/bin/grep"} -q "^myWEB_PW=" '
               '&& echo "${0##*/}" >> "$HOME/saw_pw"\necho "${0##*/}" >> "$HOME/ran"\n'
               f'case "$*" in *{verifier}*) echo "${{0##*/}}" >> "$HOME/saw_pw" ;; esac\n')
        for name in os.listdir(self.bin):
            path = os.path.join(self.bin, name)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            head, rest = text.split("\n", 1)
            write(path, head + "\n" + spy + rest, 0o755)
        for name, path in real.items():
            if path and not os.path.exists(os.path.join(self.bin, name)):
                # Emulate Debian's sed -i on a macOS host, after inspecting the original argv.
                adapt = ('if [ "$1" = -i ]; then shift; set -- -i "" "$@"; fi\n'
                         if name == "sed" and sys.platform == "darwin" and path == "/usr/bin/sed" else "")
                write(os.path.join(self.bin, name), "#!/bin/sh\n" + spy + adapt + f'exec {path} "$@"\n', 0o755)

    def saw_pw(self):
        path = os.path.join(self.home, "saw_pw")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as handle:
            return sorted(set(handle.read().split()))

    def test_no_child_sees_the_web_password(self):
        """r2-RA 12: the web password goes to htpasswd on stdin only; no child (the playbook, docker, sudo,
        htpasswd itself, sed, ...) has it in its environment, whether it came with -p, -P or the
        environment install.sh was started with."""
        verifier = base64.b64encode(b"admin:$2y$05$hash").decode()
        self.spy_on_the_children(verifier)
        password = "Secret-pw-4711"
        pw_file = os.path.join(self.home, "pw")
        write(pw_file, password + "\n", 0o600)
        for args, extra in ((["-p", password], {}), (["-P", pw_file], {}),
                            (["-P", pw_file], {"myWEB_PW": "Other-pw-0815"})):
            with self.subTest(args=args[0], environment=bool(extra)):
                for path in ("saw_pw", "calls", "ran"):
                    if os.path.exists(os.path.join(self.home, path)):
                        os.remove(os.path.join(self.home, path))
                write(os.path.join(self.tpotce, ".env"), "TPOT_TYPE=HIVE\nWEB_USER=\n")
                result = self.install("-s", "-t", "h", "-u", "admin", *args, **extra)
                self.assertEqual(result.returncode, 0, result.stdout[-1500:])
                self.assertIn("ansible-playbook", self.calls())
                with open(os.path.join(self.home, "ran"), encoding="utf-8") as handle:
                    ran = handle.read().split()
                for child in ("htpasswd", "ansible-playbook", "docker", "sudo", "sed"):
                    self.assertIn(child, ran)
                self.assertEqual(self.saw_pw(), [])
                self.assertNotIn(verifier, result.stdout)
                from tpotctl.envfile import EnvFile
                env_path = os.path.join(self.tpotce, ".env")
                self.assertEqual(EnvFile(env_path).get("WEB_USER"), verifier)
                self.assertEqual(os.stat(env_path).st_mode & 0o777, 0o600)

    def test_a_missing_web_user_line_is_added(self):
        """A .env without the WEB_USER line gets one at the end (a sed of the line would change nothing)."""
        import base64
        entry = base64.b64encode(b"admin:$2y$05$hash").decode()
        env = os.path.join(self.tpotce, ".env")
        for text in ("TPOT_TYPE=HIVE\n", "TPOT_TYPE=HIVE"):
            with self.subTest(text=text):
                write(env, text)
                result = self.install("-s", "-t", "h", "-u", "admin", "-p", "Secret-pw-4711")
                self.assertEqual(result.returncode, 0, result.stdout[-1500:])
                with open(env, encoding="utf-8") as handle:
                    expected = f"TPOT_TYPE=HIVE\nWEB_USER={entry}\n"
                    self.assertEqual(handle.read(), self.expected_env(expected))

    def test_U_turns_the_automatic_updates_off_before_the_playbook(self):
        """-U writes TPOT_AUTO_UPDATES=DISABLED into .env before the playbook sets the updates up (a run
        that fails later keeps it); an existing line changes in place. Without -U .env stays as it is."""
        env = os.path.join(self.tpotce, ".env")
        cases = [("TPOT_TYPE=HIVE\nWEB_USER=\n", "TPOT_TYPE=HIVE\nWEB_USER=\nTPOT_AUTO_UPDATES=DISABLED\n")]
        # in place is sed -i of GNU sed; a BSD sed (macOS) does not take -i without a suffix
        if subprocess.run(["sed", "--version"], capture_output=True).returncode == 0:
            cases.append(("TPOT_AUTO_UPDATES=ENABLED\nWEB_USER=\n", "TPOT_AUTO_UPDATES=DISABLED\nWEB_USER=\n"))
        for text, after in cases:
            with self.subTest(text=text):
                write(env, text)
                result = self.install("-s", "-t", "s", "-U")
                self.assertEqual(result.returncode, 0, result.stdout[-1500:])
                with open(env, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), self.expected_env(after))
                self.assertLess(result.stdout.index("TPOT_AUTO_UPDATES=DISABLED"), result.stdout.index("PLAY [T-Pot]"))
        write(env, "TPOT_TYPE=HIVE\nWEB_USER=\n")
        result = self.install("-s", "-t", "s")
        self.assertEqual(result.returncode, 0, result.stdout[-1500:])
        self.assertNotIn("TPOT_AUTO_UPDATES", result.stdout)
        with open(env, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), self.expected_env("TPOT_TYPE=HIVE\nWEB_USER=\n"))
        self.assertIn("-U", self.run_script(self.script, "-h").stdout)

    def test_a_port_conflict_ends_with_a_summary(self):
        write(os.path.join(self.bin, "ss"), "#!/bin/sh\necho 'LISTEN 0 100 0.0.0.0:25 0.0.0.0:*'\n", 0o755)
        result = self.install("-s", "-t", "s")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("### T-Pot is not installed", result.stdout)
        self.assertIn("### [NEXT] - ", result.stdout)
        self.assertNotIn("ansible-playbook", self.calls())

    def test_logo_at_a_terminal(self):
        for (cols, rows), shown in (((120, 49), True), ((80, 24), True), ((79, 24), False)):
            with self.subTest(size=(cols, rows)):
                out = ui.plain(self.at_terminal(self.script, cols=cols, rows=rows))
                self.assertEqual("telekom security" in out, shown, out[-400:])
                self.assertIn("T-Pot Installer", out)
                self.assertIn("Aborting!", out)
        out = ui.plain(self.at_terminal(self.script))
        self.assertIn("[ t-pot ]", out)
        # the logo comes before the title
        self.assertLess(out.index("telekom security"), out.index("T-Pot Installer"))

    def test_the_start_question_is_short(self):
        """At a terminal: what comes first as an info line, then the short question (80 columns)."""
        out = ui.plain(self.at_terminal(self.script, cols=80, rows=24))
        self.assertIn("It first installs git, Ansible and the Python packages it needs.", out)
        self.assertLess(out.index("It first installs git"), out.index("Aborting!"))
        self.assertIn('fuUI_CONFIRM "Start the T-Pot installer?" "Start" "Abort"', base.read("install.sh"))

    def test_what_is_there_is_not_installed_again(self):
        """The T-Pot ISO brings the packages, the clone and the venv: no apt run, no info
        line about a bootstrap, no clone; the assistant starts at once."""
        result = self.run_merged(self.script, "-s", "-t", "s", FAKE_DPKG="ii")
        self.assertEqual(result.returncode, 0, result.stdout[-1500:])
        self.assertIn("The packages the installer needs are there.", result.stdout)
        self.assertNotIn("apt ", self.calls())
        write(os.path.join(self.home, "calls"), "")
        sudo = os.path.join(self.bin, "sudo")
        write(sudo, "#!/bin/sh\necho \"sudo $*\" >> \"$HOME/calls\"\n", 0o755)
        self.run_merged(self.script, "-s", "-t", "s", FAKE_DPKG="un")
        self.assertIn("NEEDRESTART_SUSPEND=1 apt install -y ", self.calls())
        write(sudo, base.SUDO, 0o755)
        write(os.path.join(self.home, "calls"), "")
        # the assistant: a clone of the source, the venv, a tpot that only says what it was asked
        os.remove(os.path.join(self.tpotce, ".env"))
        base_git = ["git", "-C", self.tpotce, "-c", "user.name=T", "-c", "user.email=t@example.org"]
        for args in (["init", "-q", "-b", "master"], ["remote", "add", "origin",
                     "https://github.com/telekom-security/tpotce"], ["add", "-A"], ["commit", "-q", "-m", "iso"]):
            subprocess.run(base_git + args, check=True, capture_output=True)
        write(os.path.join(self.tpotce, "tpot"), '#!/bin/sh\necho "TPOT $*"\n', 0o755)
        write(os.path.join(self.data, "tpotce", "venv", "bin", "python"), "#!/bin/sh\n", 0o755)
        out = ui.plain(self.at_terminal(self.script, FAKE_DPKG="ii", FAKE_GUM_CONFIRM="0"))
        self.assertNotIn("It first installs git", out)
        self.assertIn("The packages the installer needs are there.", out)
        self.assertIn(f"T-Pot from https://github.com/telekom-security/tpotce at master is in {self.tpotce}.", out)
        self.assertNotIn("Getting T-Pot", out)
        self.assertIn("TPOT install", out)
        self.assertNotIn("apt ", self.calls())
        # without the venv it says what comes first
        os.remove(os.path.join(self.data, "tpotce", "venv", "bin", "python"))
        out = ui.plain(self.at_terminal(self.script, FAKE_DPKG="ii"))
        self.assertIn("It first installs git, Ansible and the Python packages it needs.", out)

    def test_the_start_dialog_of_the_iso_asked_already(self):
        """installer/iso/start.sh asked which T-Pot (TPOT_INSTALL_CONFIRMED=1): no second question, in the
        assistant or the classic mode; the variable goes no further."""
        base_git = ["git", "-C", self.tpotce, "-c", "user.name=T", "-c", "user.email=t@example.org"]
        os.remove(os.path.join(self.tpotce, ".env"))
        for args in (["init", "-q", "-b", "master"], ["remote", "add", "origin",
                     "https://github.com/telekom-security/tpotce"], ["add", "-A"], ["commit", "-q", "-m", "iso"]):
            subprocess.run(base_git + args, check=True, capture_output=True)
        write(os.path.join(self.tpotce, "tpot"), '#!/bin/sh\necho "TPOT $* confirmed=${TPOT_INSTALL_CONFIRMED-unset}"\n',
              0o755)
        write(os.path.join(self.data, "tpotce", "venv", "bin", "python"), "#!/bin/sh\n", 0o755)
        calls = os.path.join(self.home, "gum.calls")
        out = ui.plain(self.at_terminal(self.script, FAKE_DPKG="ii", TPOT_INSTALL_CONFIRMED="1"))
        self.assertIn("TPOT install confirmed=unset", out)
        self.assertNotIn("Aborting!", out)
        self.assertFalse(os.path.exists(calls) and "confirm" in base.read(calls))
        # without it: the question (the fake gum says no)
        out = ui.plain(self.at_terminal(self.script, FAKE_DPKG="ii"))
        self.assertIn("Aborting!", out)
        self.assertIn("confirm", base.read(calls))
        self.assertIn('if [ "${TPOT_INSTALL_CONFIRMED:-}" = "1" ]; then\n  unset TPOT_INSTALL_CONFIRMED\n  myQST="y"\n',
                      base.read("install.sh"))

    def test_assistant_keeps_explicit_sudo_mode_and_password_files(self):
        base_git = ["git", "-C", self.tpotce, "-c", "user.name=T", "-c", "user.email=t@example.org"]
        for args in (["init", "-q", "-b", "master"], ["remote", "add", "origin",
                     "https://github.com/telekom-security/tpotce"], ["add", "-A"], ["commit", "-q", "-m", "iso"]):
            subprocess.run(base_git + args, check=True, capture_output=True)
        write(os.path.join(self.tpotce, "tpot"), """#!/bin/sh
if [ "$1" = install ] && [ "$2" != --help ]; then
  printf '%s\\n' "$@" > "$HOME/assistant-args"
fi
""", 0o755)
        write(os.path.join(self.data, "tpotce", "venv", "bin", "python"), "#!/bin/sh\n", 0o755)
        become, user = (os.path.join(self.home, name) for name in ("become file", "user file"))
        write(become, "  Existing password 974!  \n", 0o600)
        write(user, "  New password 947!  \n", 0o600)
        output = ui.plain(self.at_terminal(self.script, "--sudo-nopasswd", "-B", become,
                                          "--user-password-file", user, FAKE_DPKG="ii",
                                          TPOT_INSTALL_CONFIRMED="1"))
        self.assertEqual(base.read(os.path.join(self.home, "assistant-args")).splitlines(),
                         ["install", "--sudo-nopasswd", "--become-file", become, "--user-password-file", user])
        self.assertNotIn("password 974!", output)
        self.assertTrue(os.path.exists(become))
        self.assertTrue(os.path.exists(user))

    def test_the_version_of_the_logo(self):
        # an older clone in ~/tpotce says nothing about what this installer installs
        write(os.path.join(self.tpotce, "version"), "99.9.9\n")
        self.assertNotIn("99.9.9", ui.plain(self.at_terminal(self.script, "-b", "feature-x")))
        self.assertIn("[ t-pot ]", ui.plain(self.at_terminal(self.script, "-b", "feature-x")))
        # a tag
        self.assertIn("[ t-pot 99.3.0 ]", ui.plain(self.at_terminal(self.script, "-b", "99.3.0")))
        self.assertIn("[ t-pot 99.3.0 ]", ui.plain(self.at_terminal(self.script, "-b", "v99.3.0")))
        # the clone this script runs from wins
        write(os.path.join(self.home, "src", "version"), NEW + "\n")
        self.assertIn(f"[ t-pot {NEW} ]", ui.plain(self.at_terminal(self.script, "-b", "99.3.0")))

    def test_ctrl_c_stops_the_pull(self):
        """A real Ctrl+C at the terminal reaches the pull and its progress reader (no spinner there):
        the run ends with its own summary, not the bare trap, and nothing goes on."""
        out = ui.plain(interrupted(self, self.script, "-s", "-t", "s", TPOT_INSTALL_PACKAGES_DONE="1",
                                   FAKE_PULL_SLOW="1"))
        self.assertIn("rc=130", out)
        self.assertIn("The installation was stopped", out)
        self.assertIn("Stopped during the image pull", out)
        self.assertNotIn("Traceback", out)
        self.assertRegex(out, r"(?m)^\W*The installation was stopped")   # not glued to the status line
        self.assertFalse(re.search(r"^ *T-Pot is installed *$", out, re.M), out[-800:])   # not its summary
        self.assertNotIn("Not all images could be pulled", out)
        self.assertNotIn("grc netstat", self.calls())
        went_no_further(self)

    def test_ctrl_c_stops_the_pull_of_an_older_checkout(self):
        os.unlink(os.path.join(self.tpotce, "tpotctl", "runlog.py"))
        out = ui.plain(stopped(self, self.script, "-s", "-t", "s", TPOT_INSTALL_PACKAGES_DONE="1",
                               FAKE_GUM_STOP="Pulling the images", FAKE_PULL_SLOW="1"))
        self.assertIn("rc=130", out)
        self.assertIn("Stopped: Pulling the images", out)
        self.assertIn("The installation was stopped", out)
        self.assertFalse(re.search(r"^ *T-Pot is installed *$", out, re.M), out[-800:])   # not its summary
        self.assertNotIn("Not all images could be pulled", out)
        self.assertNotIn("grc netstat", self.calls())
        went_no_further(self)

    def test_no_logo_in_the_marks_mode(self):
        out = ui.plain(self.at_terminal(self.script, "-s", "-M", "-t", "s", TPOT_INSTALL_PACKAGES_DONE="1"))
        self.assertNotIn("telekom security", out)
        self.assertIn("@@tpot phase done", out)
        self.assertIn("@@tpot pull ", out)
        self.assertIn("2 of 2 images ready", out)
        out = ui.plain(self.at_terminal(self.script, TPOT_MARKS="1"))
        self.assertNotIn("telekom security", out)
        self.assertIn("T-Pot Installer", out)


class DistributionTest(Scripts):
    """install.sh names only Debian; uninstall.sh keeps its legacy host matrix for safe deinstallation."""

    def setUp(self):
        super().setUp()
        write(os.path.join(self.home, "os-release"), 'NAME="Gentoo"\nVERSION_ID="2.17"\n')
        write(os.path.join(self.tpotce, "installer", "lib", "ui.sh"), base.read("installer/lib/ui.sh"))

    @staticmethod
    def names(script):
        text = base.read(script)
        return re.findall(r'"([^"]+)"', re.search(r"mySUPPORTED_DISTRIBUTIONS=\((.*?)\)", text).group(1))

    def test_no_bash_4_up_to_the_distribution_check(self):
        """RA1: install.sh runs from curl with any bash (macOS /bin/bash 3.2), uninstall.sh alike: nothing
        of bash 4 that would break before they say which distributions they run on."""
        for script in ("install.sh", "uninstall.sh"):
            with self.subTest(script=script):
                found = [line.strip() for line in body_without_ui(script).splitlines()
                         if not line.lstrip().startswith("#") and BASH4.search(line)]
                self.assertEqual(found, [])
        # the pattern finds what it is for
        for line in ('x="${a[-1]}"', 'x="${OPTARG,,}"', "mapfile -t a < f", "local -A m", 'echo "${a@Q}"'):
            self.assertTrue(BASH4.search(line), line)
        for line in ('x="${a[${#a[@]}-1]}"', 'x="${a%, }"', 'echo "${a[@]:0:2}"', 'x="${a:-b}"'):
            self.assertFalse(BASH4.search(line), line)

    @unittest.skipUnless(old_bash(), "no bash 3 here (macOS has one as /bin/bash)")
    def test_bash_3_names_every_distribution(self):
        """RA1: bash 3.2 prints each script's supported-distribution list without a bad array subscript."""
        for script, args in (("install.sh", ["-s", "-t", "S"]), ("uninstall.sh", ["-y"])):
            with self.subTest(script=script):
                names = self.names(script)
                listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
                path = os.path.join(self.tpotce, script)
                write(path, base.read(script), 0o755)
                result = subprocess.run([old_bash(), path] + args, capture_output=True, universal_newlines=True,
                                        env=self.env(TPOT_GUM="off"), cwd=self.home, stdin=subprocess.DEVNULL,
                                        timeout=60)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(f"### [ERROR] - Only the following distributions are supported: {listed}.",
                              result.stderr)
                self.assertEqual([line for line in result.stderr.splitlines() if not line.startswith("###")], [])
                self.assertNotIn("bad ", result.stdout + result.stderr)

    def test_uninstall_sh_without_os_release(self):
        """r2-RA 11 for uninstall.sh: no awk error on stderr without /etc/os-release, the message."""
        os.remove(os.path.join(self.home, "os-release"))
        path = os.path.join(self.tpotce, "uninstall.sh")
        write(path, base.read("uninstall.sh"), 0o755)
        result = subprocess.run(["bash", path, "-y"], capture_output=True, universal_newlines=True,
                                env=self.env(TPOT_GUM="off"), cwd=self.home, stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Only the following distributions are supported", result.stderr)
        self.assertEqual([line for line in result.stderr.splitlines() if not line.startswith("###")], [],
                         result.stderr)

    def test_the_lists_are_the_supported_ones(self):
        self.assertEqual(sorted(self.names("install.sh")), sorted(installer.SUPPORTED))
        self.assertIn("Ubuntu", self.names("uninstall.sh"))

    def test_an_unsupported_distribution_names_all_of_them(self):
        for script in ("install.sh", "uninstall.sh"):
            names = self.names(script)
            listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
            with self.subTest(script=script):
                path = os.path.join(self.tpotce, script)
                write(path, base.read(script), 0o755)
                result = self.run_merged(path, "-s", "-t", "s") if script == "install.sh" \
                    else self.run_merged(path, "-y")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(f"Only the following distributions are supported: {listed}.", result.stdout)
                for name in names:
                    self.assertIn(name, result.stdout)
                self.assertNotIn("ansible-playbook", self.calls())


class UninstallShTest(Scripts):

    def setUp(self):
        super().setUp()
        # uninstall.sh runs from ~/tpotce, as on a T-Pot host
        self.script = os.path.join(self.tpotce, "uninstall.sh")
        write(self.script, base.read("uninstall.sh"), 0o755)
        write(os.path.join(self.tpotce, "installer", "lib", "ui.sh"), base.read("installer/lib/ui.sh"))
        write(os.path.join(self.tpotce, "version"), NEW + "\n")
        write(os.path.join(self.tpotce, "update.sh"),
              "#!/bin/sh\necho \"update.sh $*\" >> \"$HOME/calls\"\nexit \"${FAKE_BACKUP_RC:-0}\"\n", 0o755)
        for name in ("tpotctl/sudo_mode.py", "installer/install/sudo_mode.yml",
                     "installer/install/sudo_reconnect.yml", "installer/install/library/tpot_sudo.py",
                     "installer/remove/tpot.yml"):
            write(os.path.join(self.tpotce, name), base.read(name))

    def test_safe_remove_runs_from_staging_after_checkout_removal(self):
        write(os.path.join(self.bin, "ansible-playbook"), """#!/usr/bin/env python3
import json, os, pathlib, sys
home = pathlib.Path.home()
args = sys.argv[1:]
with (home / "calls").open("a") as stream:
    stream.write("ansible-playbook " + " ".join(args) + "\\n")
play = pathlib.Path(args[0])
if play.name == "sudo_mode.yml":
    assert not (home / "tpotce").exists(), "sudo must stay until the last privileged removal"
    assert play.is_file() and (play.parent / "sudo_reconnect.yml").is_file()
    assert (play.parent / "library/tpot_sudo.py").is_file()
    variables = json.loads(pathlib.Path(args[args.index("-e") + 1][1:]).read_text())
    assert variables["tpot_sudo_action"] == "safe_remove"
    assert variables["tpot_cleanup_install"] is True
    assert variables["tpot_keep_sudo_rule"] is True
    (home / "sudo-stage").write_text(str(play.parent))
""", 0o755)
        result = self.run_merged(self.script, "-y", "--keep-sudo-rule")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("sudo_mode.yml", self.calls())
        stage = Path(self.home, "sudo-stage").read_text()
        self.assertFalse(os.path.exists(stage), "The uninstaller must remove its private staging directory.")

    def test_uninstall_rejects_public_password_files_before_any_removal(self):
        password = os.path.join(self.home, "sudo-password")
        write(password, "not-a-real-password\n", 0o644)
        result = self.run_merged(self.script, "-y", "-B", password)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("chmod 600", result.stdout)
        self.assertTrue(os.path.isdir(self.tpotce))
        self.assertNotIn("ansible-playbook", self.calls())

    def test_password_cleanup_failure_is_reported_and_fails_the_run(self):
        password = os.path.join(self.home, "handover-password")
        write(password, "not-a-real-password\n", 0o600)
        write(os.path.join(self.bin, "rm"), '#!/bin/sh\ncase "$*" in *"/handover-password") exit 1 ;; esac\n'
              f'exec {shutil.which("rm")} "$@"\n', 0o755)
        result = self.run_merged(self.script, "-y", "-B", password, TPOT_REMOVE_BECOME_FILE="1")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("temporary password file", result.stdout)
        self.assertTrue(os.path.isfile(password))
        self.assertNotIn("not-a-real-password", result.stdout)

    def test_backup_receives_the_private_password_copy(self):
        password = os.path.join(self.tpotce, "sudo-password")
        write(password, "  not-a-real-password  \n", 0o600)
        write(os.path.join(self.tpotce, "update.sh"), """#!/usr/bin/env python3
import pathlib, sys
args = sys.argv[1:]
assert "-B" in args, "backup needs the same sudo credential"
path = pathlib.Path(args[args.index("-B") + 1])
assert path.stat().st_mode & 0o777 == 0o600
assert path.read_text() == "  not-a-real-password  \\n"
assert "tpotce" not in path.parts, "the private copy must survive checkout removal"
(pathlib.Path.home() / "backup-ran").touch()
""", 0o755)
        result = self.run_merged(self.script, "-y", "-k", "-B", password)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue(os.path.isfile(os.path.join(self.home, "backup-ran")))

    def test_lost_passwordless_access_never_prompts_in_an_unattended_run(self):
        write(os.path.join(self.bin, "sudo"), """#!/bin/sh
if [ "$*" = "-n -k true" ]; then
  if [ -e "$HOME/sudo-checked" ]; then exit 1; fi
  touch "$HOME/sudo-checked"
  exit 0
fi
exit 0
""", 0o755)
        result = self.run_merged(self.script, "-y")
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("sudo access changed", result.stdout)
        self.assertNotIn("ansible-playbook", self.calls())
        self.assertTrue(os.path.isdir(self.tpotce))

    def test_failed_final_sudo_cleanup_cannot_report_success(self):
        write(os.path.join(self.bin, "ansible-playbook"),
              '#!/bin/sh\ncase "$1" in */sudo_mode.yml) echo "Sudo cleanup refused"; exit 1 ;; esac\nexit 0\n', 0o755)
        result = self.run_merged(self.script, "-y")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("[FAILED] - Sudo cleanup failed", result.stdout)
        self.assertNotIn("[OK] - Sudo access checked", result.stdout)
        self.assertFalse(os.path.isdir(self.tpotce))

    def test_gum_remains_available_through_the_final_summary(self):
        output = ui.plain(self.at_terminal(self.script, "-y"))
        self.assertIn("T-Pot is uninstalled", output)
        self.assertIn("Backups in ~/tpot_backups stay", output)
        self.assertNotIn("No such file or directory", output)

    def test_help(self):
        result = self.run_script(self.script, "-h")
        self.assert_help("uninstall.sh", result)
        self.assertIn("--accept-data-loss", result.stdout)
        self.assert_help("uninstall.sh", self.run_script(self.script, "--help"))

    def test_usage_errors(self):
        for args, text in ((["-Z"], "Unknown option -Z."), (["-B"], "Option -B requires an argument."),
                           (["--keep"], "Unknown option --keep."),
                           (["-B", os.path.join(self.home, "missing")], "Cannot read the sudo password")):
            with self.subTest(args=args):
                self.assert_usage_error(self.run_script(self.script, *args), text, "uninstall.sh")

    def test_it_stops_outside_linux(self):
        """Outside Linux (uname -s) it stops after the options, before sudo, Ansible or the removal;
        -h and a wrong option work everywhere."""
        write(os.path.join(self.bin, "sudo"), "#!/bin/sh\necho \"sudo $*\" >> \"$HOME/calls\"\n", 0o755)
        for args in (["-y"], ["-y", "-k"], []):
            with self.subTest(args=args):
                result = self.run_script(self.script, *args, env={"FAKE_UNAME_S": "Darwin"})
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("### [ERROR] - uninstall.sh does not run on macOS.", result.stderr)
                self.assertIn("uninstall.sh runs on Linux: a T-Pot host", result.stderr)
                self.assertNotIn("T-Pot Uninstaller", result.stdout)
                self.assertEqual(self.calls(), "")
                self.assertTrue(os.path.exists(self.tpotce))
        self.assert_help("uninstall.sh", self.run_script(self.script, "-h", env={"FAKE_UNAME_S": "Darwin"}))
        self.assert_usage_error(self.run_script(self.script, "-Z", env={"FAKE_UNAME_S": "Darwin"}),
                                "Unknown option -Z.", "uninstall.sh")

    def test_a_run_removes_the_checkout_with_a_spinner(self):
        result = self.run_merged(self.script, "-y")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertFalse(os.path.exists(self.tpotce))
        out = result.stdout
        self.assertIn(f"### Removing {self.tpotce} ...", out)
        self.assertIn(f"### [OK] - Removing {self.tpotce}", out)
        summary = out[out.index("### T-Pot is uninstalled"):]
        self.assertIn("### [NEXT] - Reboot, then re-connect via SSH on tcp/22", summary)
        self.assertIn("~/tpot_backups", summary)
        self.assertNotIn("update.sh", self.calls())

    def test_a_backup_first(self):
        result = self.run_merged(self.script, "-y", "-k")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("update.sh -y --backup-only --full", self.calls())
        self.assertIn("### [OK] - A full backup is in ~/tpot_backups", result.stdout)

    def test_accept_data_loss_goes_to_the_backup(self):
        result = self.run_merged(self.script, "-y", "-k", "--accept-data-loss")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("update.sh -y --backup-only --full --accept-data-loss", self.calls())

    def test_the_file_of_confirmed_losses_goes_to_the_backup(self):
        confirmed = os.path.join(self.home, "confirmed")
        write(confirmed, "@@tpot loss backups Making room deletes 1 older backup(s) in x: a.tar (1 MB).\n")
        self.assert_usage_error(self.run_script(self.script, "-y", "--accept-data-loss-file"),
                                "Option --accept-data-loss-file requires a file.", "uninstall.sh")
        self.assertIn("--accept-data-loss-file <file>", self.run_script(self.script, "-h").stdout)
        result = self.run_merged(self.script, "-y", "-k", "--accept-data-loss-file", confirmed)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(f"update.sh -y --backup-only --full --accept-data-loss-file {confirmed}\n", self.calls())
        self.assertNotIn("--accept-data-loss ", self.calls())

    def test_a_loss_of_data_not_confirmed_keeps_tpot(self):
        result = self.run_merged(self.script, "-y", "-k", FAKE_BACKUP_RC="5")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("update.sh -y --backup-only --full\n", self.calls())
        summary = result.stdout[result.stdout.index("### T-Pot is not uninstalled"):]
        self.assertIn("### [FAILED] - The backup would lose data that was not confirmed", summary)
        self.assertIn("--accept-data-loss", summary)
        self.assertNotIn("ansible-playbook", self.calls())
        self.assertTrue(os.path.exists(self.tpotce))

    def test_a_failed_backup_ends_with_a_summary(self):
        result = self.run_merged(self.script, "-y", "-k", FAKE_BACKUP_RC="1")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("### T-Pot is not uninstalled", result.stdout)
        self.assertIn("### [FAILED] - The backup failed", result.stdout)
        self.assertNotIn("ansible-playbook", self.calls())
        self.assertTrue(os.path.exists(self.tpotce))

    def test_a_failed_playbook_ends_with_a_summary(self):
        result = self.run_merged(self.script, "-y", FAKE_PLAYBOOK_RC="2")
        self.assertEqual(result.returncode, 1, result.stdout)
        summary = result.stdout[result.stdout.index("### T-Pot is not uninstalled"):]
        self.assertIn("### [FAILED] - The playbook failed", summary)
        self.assertIn("uninstall_tpot.log", summary)
        self.assertTrue(os.path.exists(self.tpotce))

    def test_logo_at_a_terminal(self):
        out = ui.plain(self.at_terminal(self.script))
        self.assertIn(f"[ t-pot {NEW} ]", out)
        self.assertLess(out.index("telekom security"), out.index("T-Pot Uninstaller"))
        self.assertIn("Aborting!", out)
        self.assertTrue(os.path.exists(self.tpotce))
        out = ui.plain(self.at_terminal(self.script, TPOT_MARKS="1"))
        self.assertNotIn("telekom security", out)
        self.assertIn("T-Pot Uninstaller", out)

    def test_ctrl_c_stops_the_removal(self):
        write(os.path.join(self.bin, "rm"), "#!/bin/sh\ncase \"$*\" in *\"/tpotce\")\n"
              "  sleep 2; touch \"$HOME/marker\"; exit 0 ;;\nesac\n"
              f"exec {shutil.which('rm')} \"$@\"\n", 0o755)
        out = ui.plain(stopped(self, self.script, "-y", FAKE_GUM_STOP="Removing"))
        self.assertIn("rc=130", out)
        self.assertIn(f"Stopped: Removing {self.tpotce}", out)
        self.assertIn("The uninstallation was stopped", out)
        self.assertIn(f"sudo rm -rf {self.tpotce}", out)
        self.assertNotIn("T-Pot is uninstalled", out)
        went_no_further(self)


def stopped(case, script, *args, **env):
    """The script at a terminal (120 x 49) and its exit code as rc=<n>, the spin of FAKE_GUM_STOP
    ends at once with 130 like gum on Ctrl+C. A hang ends at the deadline of the pty (60 s), how
    long the run takes otherwise depends on the machine."""
    quoted = " ".join("'" + a.replace("'", "'\\''") + "'" for a in (script,) + args)
    return ui.at_terminal(f'bash {quoted}; echo "rc=$?"', case.env(**env), 120, 49, source="/dev/null", timeout=60)


def interrupted(case, script, *args, **env):
    """The script at a terminal (120 x 49) that is its controlling terminal, so Ctrl+C is a SIGINT
    of its foreground group as for a person: typed once the slow pull stub has started
    ($HOME/pull-started, FAKE_PULL_SLOW). Its output and its exit code as rc=<n>."""
    import fcntl
    import pty
    import select
    import struct
    import termios
    started = os.path.join(case.home, "pull-started")
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 49, 120, 0, 0))

    def terminal():
        # Ctrl+C as for a person: not ignored, even when the tests run as `... &` (SIG_IGN inherited)
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)

    proc = subprocess.Popen(["bash", script] + list(args), stdin=slave, stdout=slave, stderr=slave,
                            preexec_fn=terminal, env=case.env(**env), cwd=case.home)
    os.close(slave)
    out, typed = b"", False
    deadline = time.monotonic() + 60
    try:
        while time.monotonic() < deadline:
            if not typed and os.path.exists(started):
                os.write(master, b"\x03")
                typed = True
            if select.select([master], [], [], 0.1)[0]:
                try:
                    data = os.read(master, 65536)
                except OSError:                     # Linux: EIO once the terminal is closed
                    break
                if not data:
                    break
                out += data
            elif proc.poll() is not None:
                break
        case.assertTrue(typed, "the pull never started: " + out.decode("utf-8", "replace")[-800:])
        code = proc.wait(timeout=10)
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        proc.wait(timeout=10)
        os.close(master)
    return out.decode("utf-8", "replace").replace("\r\n", "\n") + f"\nrc={code}\n"


def went_no_further(case):
    """The step under the spinner writes $HOME/marker 2 s after it starts: it is not there when the
    script has ended (the script did not wait for the step) and not 2.5 s later (it did not go on)."""
    marker = os.path.join(case.home, "marker")
    case.assertFalse(os.path.exists(marker), "the script waited for the step")
    time.sleep(2.5)
    case.assertFalse(os.path.exists(marker), "the step went on after Ctrl+C")


class HandoverTest(Scripts):
    """deploy.sh hands over to tpot; at a terminal the T-Pot logo comes first."""

    def setUp(self):
        super().setUp()
        write(os.path.join(self.tpotce, "installer", "lib", "ui.sh"), base.read("installer/lib/ui.sh"))
        write(os.path.join(self.tpotce, "version"), NEW + "\n")
        write(os.path.join(self.tpotce, "tpot"),
              "#!/bin/sh\n[ \"$1\" = setup ] && exit 0\necho \"tpot $*\" >> \"$HOME/calls\"\n", 0o755)

    # an argument it takes: the address of the sensor
    CASES = (("deploy.sh", "sensors add", "T-Pot Sensor deploy", ("--host", "10.0.0.2")),)

    def test_without_a_terminal_it_only_hands_over(self):
        for script, command, _title, args in self.CASES:
            with self.subTest(script=script):
                result = self.run_script(os.path.join(REPO, script), *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn(f"tpot {command} {' '.join(args)}", self.calls())

    def test_logo_at_a_terminal(self):
        for script, command, title, args in self.CASES:
            with self.subTest(script=script):
                out = ui.plain(self.at_terminal(os.path.join(REPO, script), *args))
                self.assertIn(f"[ t-pot {NEW} ]", out)
                self.assertLess(out.index("telekom security"), out.index(title))
                self.assertIn(f"tpot {command} {' '.join(args)}", self.calls())

    def test_no_logo_for_the_help_or_in_the_marks_mode(self):
        for script, command, title, _args in self.CASES:
            with self.subTest(script=script):
                out = ui.plain(self.at_terminal(os.path.join(REPO, script), "-h"))
                self.assertNotIn("telekom security", out)
                self.assertNotIn(title, out)
                self.assertIn(f"tpot {command} -h", self.calls())
                out = ui.plain(self.at_terminal(os.path.join(REPO, script), TPOT_MARKS="1"))
                self.assertNotIn("telekom security", out)


if __name__ == "__main__":
    unittest.main()
