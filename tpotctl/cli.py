"""tpot sub-commands. Without a command tpot opens its menu (tpotctl.app)."""

import argparse
import os
import stat
import sys
import time
from typing import List, Optional

from tpotctl import bootstrap, menu, ops, say
from tpotctl.bootstrap import REPO_DIR
from tpotctl.elastic import EVENTS, RETENTIONS, Retention
from tpotctl.sudo_mode import SudoError

MAGENTA = "#E20074"
HEALTH_STYLE = {"healthy": "green", "unhealthy": "red", "starting": "yellow"}
# handed over unchanged, `tpot update -h` shows the help of update.sh
PASSTHROUGH = {"update": "update.sh", "restore": "restore.sh"}
CUSTOMIZER = os.path.join(REPO_DIR, "compose", "customizer.py")
# the modes tpot elastic import takes: keep imports nothing
KIBANA_IMPORT_MODES = ("add", "update", "overwrite")
KIBANA_COMMANDS = ("export", "import", "restore")


class HelpFormatter(argparse.HelpFormatter):
    def _format_usage(self, usage, actions, groups, prefix):
        return super()._format_usage(usage, actions, groups, "Usage: " if prefix is None else prefix)

    def _format_action(self, action):
        if isinstance(action, argparse._SubParsersAction) and action.dest == "command":
            choices = {choice.dest: choice for choice in action._choices_actions}
            return "\n".join(
                f"  {title}:\n" + "".join(super(HelpFormatter, self)._format_action(choices[name])
                                         for name in names if name in choices)
                for title, _, names in menu.GROUPS)
        return super()._format_action(action)


class ArgumentParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("formatter_class", HelpFormatter)
        super().__init__(*args, **kwargs)
        self._positionals.title = "Commands" if self.prog == "tpot" else "Arguments"
        self._optionals.title = "Options"

    def format_help(self):
        title = "T-Pot Manager" if self.prog == "tpot" else f"T-Pot Manager: {self.prog}"
        return title + "\n\n" + super().format_help()


def parallelism(value: str):
    if value == "all":
        return value
    if not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("must be 1-1000 or 'all'")
    try:
        count = int(value)
    except ValueError as err:
        raise argparse.ArgumentTypeError("must be 1-1000 or 'all'") from err
    if not 1 <= count <= 1000:
        raise argparse.ArgumentTypeError("must be 1-1000 or 'all'")
    return count


def build_parser() -> argparse.ArgumentParser:
    parser = ArgumentParser(
        prog="tpot", description="Configure and run T-Pot.",
        epilog="Without a command tpot opens the T-Pot Manager, its menu. update, restore and customize hand all their "
               "options to update.sh, restore.sh and compose/customizer.py, i.e. tpot update -h. migrate uses a "
               "standard-library path without the Textual venv. status, ps, "
               "images, start, stop, restart, update, restore, check, uninstall, sudo, sensors and elastic need a T-Pot "
               "host (Linux with systemd); users, sensors and elastic a HIVE.")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.add_parser("status", help="version, edition, service state and containers")
    ps = sub.add_parser("ps", help="containers with status and ports (was: dps)")
    ps.add_argument("-w", "--watch", nargs="?", type=float, const=2.0, metavar="SECONDS",
                    help="refresh every 2 or SECONDS seconds (was: dpsw)")
    sub.add_parser("images", help="docker images (was: dim)")
    for action in ("start", "stop", "restart"):
        sub.add_parser(action, help=f"{action} T-Pot (sudo systemctl {action} tpot.service)")
    sudo = sub.add_parser("sudo", help="check or change this user's sudo mode (default: status)")
    sudo_arguments(sudo)
    sub.add_parser("update", help="update T-Pot, runs update.sh with your options (it asks before a loss of "
                                  "data, without a terminal --accept-data-loss confirms one; a compose file of "
                                  "your own, or one of a SENSOR that still runs Logstash, it adapts after a yes, "
                                  "without a terminal with --adapt-compose)")
    sub.add_parser("restore", help="restore a backup, runs restore.sh with your options")
    migrate = sub.add_parser("migrate", help="inspect, export, validate or stage a private migration package")
    from tpotctl.migration_cli import add_arguments as add_migration_arguments
    add_migration_arguments(migrate)
    sub.add_parser("customize", help="choose edition, services and ports, runs compose/customizer.py")
    install = sub.add_parser("install", help="install T-Pot on this host with the assistant (install.sh -s does it "
                                             "without questions)")
    install.add_argument("--classic", action="store_true", help="the questions of install.sh in the terminal")
    install.add_argument("--sudo-nopasswd", action="store_true", help="choose More convenient explicitly")
    install.add_argument("-B", "--become-file", default="", metavar="FILE", help="private sudo password file")
    install.add_argument("--user-password-file", default="", metavar="FILE",
                         help="private new password for a user without a usable password")
    uninstall = sub.add_parser("uninstall", help="remove T-Pot from this host, with a backup first if you like "
                                     "(uninstall.sh -y does it without questions, a loss of data of the backup "
                                     "needs a yes or --accept-data-loss)")
    uninstall.add_argument("--keep-sudo-rule", action="store_true", help="keep T-Pot's sudo rule after removal")
    env = sub.add_parser("env", help="list, check and change the settings in .env (default: list)")
    actions = env.add_subparsers(dest="env_command", metavar="ACTION")
    listing = actions.add_parser("list", help="the settings of this T-Pot, secrets masked")
    listing.add_argument("--all", action="store_true", help="also the ones of services that do not run here")
    listing.add_argument("--show-secrets", action="store_true", help="do not mask passwords and keys")
    get = actions.add_parser("get", help="print the value of one setting")
    get.add_argument("key")
    change = actions.add_parser("set", help="change settings, only written if they are valid afterwards")
    change.add_argument("assignments", nargs="+", metavar="KEY=VALUE")
    change.add_argument("--unlock", action="store_true",
                        help="also change fixed keys of the system section (TPOT_VERSION, TPOT_DATA_PATH, ...), "
                             "after their warning")
    actions.add_parser("check", help="check .env as tpotinit does on start, exit code 1 on errors")
    elastic = sub.add_parser("elastic", help="how long Elasticsearch keeps the events, and T-Pot's Kibana objects "
                                             "(default: status)")
    elastic_actions = elastic.add_subparsers(dest="elastic_command", metavar="ACTION")
    elastic_actions.add_parser("status", help="event and sensor history retention and their ILM policies, "
                                              "TPOT_KIBANA_OBJECTS and what an import would bring")
    retention = elastic_actions.add_parser("retention", help="show or set TPOT_ES_RETENTION and apply it now")
    retention.add_argument("value", nargs="?", help="days (1-3650) or off; left out: show it")
    retention.add_argument("--sensor-history", action="store_true",
                           help="use TPOT_SENSOR_STATUS_RETENTION for heartbeat history instead of attack events; "
                                "current sensor status never expires")
    retention.add_argument("--adopt", action="store_true",
                           help="keep the policy: its retention goes into .env, T-Pot manages it from then on")
    retention.add_argument("--force", action="store_true",
                           help="apply the value (left out: the one of .env) now, also to a policy changed in "
                                "Kibana (only its delete phase is replaced)")
    retention.add_argument("--accept-data-loss", action="store_true",
                           help="confirm deleting events without a terminal; --yes does not")
    retention.add_argument("-y", "--yes", action="store_true",
                           help="do not ask other questions; it never confirms deleting events")
    kibana_export = elastic_actions.add_parser("export", help="export every Kibana object, into "
                                                              "~/tpot_backups/kibana_objects_<time>.ndjson")
    kibana_export.add_argument("file", nargs="?", metavar="FILE",
                               help="write the export to FILE instead, a new file (mode 0600)")
    kibana_import = elastic_actions.add_parser("import", help="import T-Pot's Kibana objects as a mode of "
                                                              "TPOT_KIBANA_OBJECTS does, an export first; "
                                                              "--prune removes old ones instead")
    kibana_import.add_argument("--mode", choices=KIBANA_IMPORT_MODES, default=None,
                               help="add: only the missing ones; update (default): the missing and the unchanged "
                                    "ones, yours stay; overwrite: all of them, yours too (asks first)")
    kibana_import.add_argument("--prune", action="store_true",
                               help="import nothing, remove the objects of earlier releases that this one no longer "
                                    "ships and nobody changed (asks first, an export first); not with --mode")
    kibana_import.add_argument("--dry-run", action="store_true",
                               help="only show what the mode would import (with --prune: what it would remove)")
    kibana_import.add_argument("-y", "--yes", action="store_true",
                               help="do not ask before overwrite replaces objects of yours or --prune removes old "
                                    "objects (the export keeps them)")
    kibana_restore = elastic_actions.add_parser("restore", help="import every object of an export, the advanced "
                                                                "settings too, after a new export")
    kibana_restore.add_argument("file", metavar="FILE", help="the export, i.e. one in ~/tpot_backups")
    kibana_restore.add_argument("-y", "--yes", action="store_true", help="do not ask")
    users = sub.add_parser("users", help="users of the T-Pot web UI (default: list)")
    user_actions = users.add_subparsers(dest="users_command", metavar="ACTION")
    user_actions.add_parser("list", help="the web users, entries T-Pot would not start with are marked")
    for name, text in (("add", "add a web user"), ("passwd", "change the password of a web user")):
        action = user_actions.add_parser(name, help=text)
        action.add_argument("name", nargs="?", help="asked for if left out" if name == "add" else None)
        action.add_argument("--password-stdin", action="store_true", help="read the password from stdin")
        action.add_argument("--allow-weak", action="store_true", help="accept a password cracklib calls weak")
    remove = user_actions.add_parser("remove", help="remove a web user, not the last working one")
    remove.add_argument("name")
    remove.add_argument("-y", "--yes", action="store_true", help="do not ask")
    importing = user_actions.add_parser("import", help="take the web users of nginxpasswd and nginxpasswd.lost "
                                                       "that WEB_USER does not name over into WEB_USER")
    importing.add_argument("-y", "--yes", action="store_true", help="do not ask")
    sensors = sub.add_parser("sensors", help="sensors of this HIVE (default: list)")
    sensor_actions = sensors.add_subparsers(dest="sensors_command", metavar="ACTION")
    sudo = sensor_actions.add_parser("sudo", help="check or change sudo over SSH on registered sensors")
    sudo_arguments(sudo, remote=True)
    listing = sensor_actions.add_parser("list", help="sensors, their access and when they were last seen")
    listing.add_argument("--days", type=int, default=7, help="look for events of the last DAYS days (default 7)")
    add = sensor_actions.add_parser("add", help="deploy a sensor over SSH (was: deploy.sh)")
    add.add_argument("--host", help="IP or name of the sensor, asked for if left out")
    add.add_argument("--ssh-user", help="user T-Pot was installed with on the sensor")
    add.add_argument("--ssh-port", type=int, default=64295, help="SSH port of the sensor (default 64295, T-Pot's)")
    add.add_argument("--hive-address", help="IPv4 or name the sensor reaches this HIVE on")
    add.add_argument("--no-become-pass", action="store_true", help="sudo on the sensor needs no password")
    add.add_argument("-y", "--yes", action="store_true", help="do not ask, renew the certificate if needed")
    remove = sensor_actions.add_parser("remove", help="revoke the access of a sensor, nothing is done on it")
    remove.add_argument("name")
    remove.add_argument("-y", "--yes", action="store_true", help="do not ask")
    change = sensor_actions.add_parser("set", help="add where a sensor is, i.e. for sensors of earlier releases")
    change.add_argument("name")
    change.add_argument("--host")
    change.add_argument("--ssh-user")
    change.add_argument("--ssh-port", type=int)
    change.add_argument("--hive-address", help="IPv4 or name the sensor reaches this HIVE on; only the registry, "
                                               "the sensor keeps its address: tpot sensors hive-address changes it "
                                               "there")
    cert = sensor_actions.add_parser("cert", help="the certificate the sensors check this HIVE with")
    cert.add_argument("--add", action="append", default=[], metavar="ADDRESS",
                      help="an IP or name of this HIVE the certificate has to cover, repeatable")
    cert.add_argument("--renew", action="store_true", help="issue it anew for its addresses and the --add ones")
    cert.add_argument("--distribute", nargs="*", metavar="NAME",
                      help="copy it to these registered sensors (all if no NAME) and restart their Fluent Bit "
                           "(Logstash on an older SENSOR)")
    cert.add_argument("--no-restart", action="store_true", help="do not reload nginx after --renew")
    cert.add_argument("--no-become-pass", action="store_true", help="sudo on the sensors needs no password")
    cert.add_argument("-y", "--yes", action="store_true", help="do not ask")
    hive_address = sensor_actions.add_parser(
        "hive-address", help="set the address the sensors reach this HIVE on (their TPOT_HIVE_IP) and restart "
                             "T-Pot there, the certificate of this HIVE renewed where it does not cover it",
        epilog="Exit codes: 0 every sensor tried sends to the new address, 1 one did not, none could be tried or "
               "one that should get the new certificate could not be asked, 2 usage, an address or certificate "
               "that cannot be taken, no terminal to ask, 130 cancelled.")
    hive_address.add_argument("address", metavar="ADDRESS", help="IPv4 or name the sensors reach this HIVE on")
    hive_address.add_argument("names", nargs="*", metavar="NAME", help="no names: all registered sensors")
    hive_address.add_argument("--no-become-pass", action="store_true", help="sudo on the sensors needs no password")
    hive_address.add_argument("-y", "--yes", action="store_true", help="do not ask")
    importing = sensor_actions.add_parser("import", help="give the sensors of lswebpasswd and lswebpasswd.lost "
                                                         "that LS_WEB_USER does not name their access back")
    importing.add_argument("-y", "--yes", action="store_true", help="do not ask")
    update = sensor_actions.add_parser("update", help="update registered sensors from this HIVE")
    update.add_argument("names", nargs="*", metavar="NAME", help="no names: sensors behind this HIVE")
    update.add_argument("--all", dest="all_sensors", action="store_true", help="include every accessible sensor")
    update.add_argument("--parallel", type=parallelism, default=1, metavar="1-1000|all",
                        help="updates at once after a successful canary (default 1)")
    update.add_argument("--dry-run", action="store_true", help="run prechecks only and remove their temporary state")
    update.add_argument("-y", "--yes", action="store_true", help="confirm starting and continuing, never data loss")
    become = update.add_mutually_exclusive_group()
    become.add_argument("-B", "--become-file", default="", metavar="FILE", help="private sensor sudo password file")
    become.add_argument("--no-become-pass", action="store_true", help="sudo on every sensor needs no password")
    losses = update.add_mutually_exclusive_group()
    losses.add_argument("--accept-data-loss", action="store_true", help="explicitly accept reported data loss")
    losses.add_argument("--accept-data-loss-file", default="", metavar="FILE",
                        help="private file containing the exact reported data-loss lines")
    control = update.add_mutually_exclusive_group()
    control.add_argument("--resume", action="store_true", default=None, help="resume a saved fleet run")
    control.add_argument("--discard", action="store_true", default=None, help="discard a stopped fleet run")
    edition = sub.add_parser("edition", help="the editions of T-Pot and switching between them (default: list)")
    edition_actions = edition.add_subparsers(dest="edition_command", metavar="ACTION")
    edition_actions.add_parser("list", help="the editions, the one in use marked")
    switch = edition_actions.add_parser("set", help="switch to another edition: stop T-Pot, keep the compose "
                                                    "file in ~/tpot_backups, swap it, start T-Pot")
    switch.add_argument("key", metavar="EDITION", help="standard, sensor, llm, mini, mobile or tarpit")
    switch.add_argument("-y", "--yes", action="store_true", help="do not ask")
    switch.add_argument("--web-user", metavar="NAME", help="the web user a SENSOR needs to become a HIVE")
    switch.add_argument("--password-stdin", action="store_true", help="read its password from stdin")
    switch.add_argument("--password-file", metavar="FILE", default="", help="read its password from FILE")
    switch.add_argument("--become-file", metavar="FILE", default="",
                        help="read the sudo password from FILE (the T-Pot Manager hands one over)")
    llm = sub.add_parser("llm", help="the LLM backends of Beelzebub and Galah: find an Ollama, list the models, "
                                     "test a model (default: their settings)")
    llm_actions = llm.add_subparsers(dest="llm_command", metavar="ACTION")
    detect = llm_actions.add_parser("detect", help="find an Ollama: the configured URLs, this host, its Docker "
                                                   "bridges and gateways, on port 11434")
    detect.add_argument("--scan", action="store_true", help="also ask every address of the /24 of this host, it "
                                                            "looks like a scan to the network")
    detect.add_argument("-y", "--yes", action="store_true", help="scan without asking")
    for name, text in (("models", "the models the backend of a honeypot offers"),
                       ("test", "send a short prompt to the model of a honeypot, from this host")):
        action = llm_actions.add_parser(name, help=text)
        action.add_argument("service", nargs="?", choices=["beelzebub", "galah"], default="galah")
    check = sub.add_parser("check", help="checks of a running T-Pot: every honeypot from its port to the Attack "
                                         "Map")
    check_actions = check.add_subparsers(dest="check_command", metavar="CHECK")
    probe = check_actions.add_parser(
        "honeypots", help="probe every honeypot of this T-Pot and follow it from the port through its answer, "
                          "its log line, Elasticsearch and GeoIP to the Attack Map; ewsposter sends nothing "
                          "meanwhile, the test events are removed from Elasticsearch afterwards",
        description="Probes every honeypot of this T-Pot on the address of this host and follows it: port, "
                    "answer, log line, Elasticsearch, GeoIP / ip_rep of a test event with a fixed test IP, "
                    "Attack Map (Redis, WebSocket), ewsposter held. A SENSOR checks the first three. Exit "
                    "codes: 0 all ok, 1 a stage failed, 2 it cannot ask (no terminal, no --yes), 3 ewsposter "
                    "did not confirm its hold (nothing probed), 130 cancelled (Ctrl+C, SIGTERM, SIGHUP). The "
                    "result is in ~/.local/share/tpotce/checks/last.json, its output in last.log next to it. "
                    "The cleanup removes only events that are the check's own beyond doubt (its token, a "
                    "test IP with its marker port, or with its type in the window for the honeypots that log "
                    "no source port, the probe source with a source port of the probe); one that "
                    "does not run through stays pending (tpot check cleanup), and every check runs the pending "
                    "ones first. A honeypot whose ewsposter module cannot be held gets no probe and no test "
                    "event.")
    pipe = check_actions.add_parser(
        "pipeline", help="only the test events with a fixed test IP: from the honeypot logs through Logstash, "
                         "Elasticsearch and Redis to the WebSocket of the Attack Map (check honeypots without "
                         "probes); removed from Elasticsearch afterwards",
        description="Writes one test event with a fixed test IP into the log of every honeypot and follows it "
                    "through Logstash, Elasticsearch (GeoIP, ip_rep) and Redis to the WebSocket of the Attack "
                    "Map. The same as check honeypots without the probes, with its exit codes. A SENSOR refuses "
                    "it (exit 2): Elasticsearch and the Attack Map are on its HIVE.")
    tidy = check_actions.add_parser(
        "cleanup", help="remove the test events earlier checks could not remove (their cleanup failed or was cut "
                        "off: Elasticsearch down, a reboot); every check does it first as well",
        description="Removes from Elasticsearch the test events of earlier checks whose cleanup did not run "
                    "through (~/.local/share/tpotce/checks/pending): only the check's own events, by the rules of "
                    "its cleanup, in the window of that check. Asks first (-y confirms; without a terminal it "
                    "needs -y, exit 2). While a check runs it does nothing (its events are its own) and ends "
                    "with exit 0. Exit codes: 0 done, nothing to do or a check is running, 1 Elasticsearch failed "
                    "(the runs stay pending), a file is refused or the lock cannot be taken, 2 it cannot ask, 130 "
                    "cancelled.")
    tidy.add_argument("--dry-run", action="store_true", help="show the pending runs and their queries, remove nothing")
    tidy.add_argument("-y", "--yes", action="store_true", help="remove without asking")
    for action in (probe, pipe):
        action.add_argument("--only", "--types", dest="only", metavar="A,B",
                            help="these honeypots only (service names, comma list)")
        if action is probe:
            action.add_argument("--no-geo", action="store_true",
                                help="no test events with a test IP: no GeoIP and no Attack Map stage")
        action.add_argument("--keep", action="store_true", help="leave the test events in Elasticsearch")
        action.add_argument("--timeout", type=float, default=90.0, metavar="SECONDS",
                            help="seconds for Elasticsearch, and again for the Attack Map (default 90)")
        action.add_argument("--dry-run", action="store_true",
                            help="show what the check would do: no hold, no probe, no test event")
        action.add_argument("-B", "--become-file", metavar="FILE", default="",
                            help="the sudo password in a file, for a log only root may read or append to")
        action.add_argument("-y", "--yes", action="store_true", help="start without asking")
    attackers = sub.add_parser("attackers", help="the source IPs with the most attacks, with country and "
                                                 "reputation (was mytopips.sh)")
    attackers.add_argument("--hours", type=int, default=24, help="of the last HOURS hours (default 24)")
    attackers.add_argument("--count", type=int, default=10, help="how many (default 10)")
    attackers.add_argument("--plain", action="store_true", help="only the IPs, one per line")
    setup = sub.add_parser("setup", help="set up or refresh the Python packages of the T-Pot Manager")
    setup.add_argument("--force", action="store_true",
                       help="build the venv anew (next to the old one, swapped when it works)")
    setup.add_argument("--wheels", metavar="DIR",
                       help="install the wheels of this folder first, without the internet (the T-Pot ISO "
                            "has them; default TPOT_WHEELS), PyPI only when they do not fit")
    return parser


# ---------------------------------------------------------------------------
# output
# ---------------------------------------------------------------------------

def _console(stream=None):
    """A Rich console; at a terminal in the colours of the rule of the scripts (prefs.console_color_system:
    TPOT_COLORS, tpot.json, the terminal), i.e. true colour for iTerm2 over SSH, which Rich alone takes
    for 256. In a pipe Rich's own choice: no escapes."""
    from rich.console import Console
    from tpotctl import prefs
    # NO_COLOR counts when it is not empty, as for say and ui.sh (older Rich takes an empty one as set)
    return Console(file=stream, highlight=False, no_color=bool(os.environ.get("NO_COLOR")),
                   color_system=prefs.console_color_system(sys.stdout if stream is None else stream))


def ps_table(containers: List[ops.Container]):
    from rich import box
    from rich.table import Table
    from rich.text import Text
    table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MAGENTA}", pad_edge=False)
    from tpotctl import glyphs
    table.add_column("Name", style="bold", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Ports", overflow="fold")
    for c in containers:
        style = HEALTH_STYLE.get(c.health) or ("red" if c.state != "running" else "")
        status = Text()
        status.append(f"{glyphs.g(ops.cell_state(c)[0])} ", style=style or "green")
        status.append(c.status, style=style)
        table.add_row(c.name, status, c.ports)
    return table


def images_table(images: List[ops.Image]):
    from rich import box
    from rich.table import Table
    table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MAGENTA}", pad_edge=False)
    for column in ("Repository", "Tag", "Image ID", "Size", "Created", "Repository:tag"):
        table.add_column(column, no_wrap=column != "Repository:tag")
    for i in images:
        table.add_row(i.repository, i.tag, i.id, i.size, i.created, i.ref)
    return table


def summary(containers: List[ops.Container]) -> str:
    running = sum(c.state == "running" for c in containers)
    unhealthy = sum(c.health == "unhealthy" for c in containers)
    starting = sum(c.health == "starting" for c in containers)
    restarting = sum(c.state == "restarting" for c in containers)
    parts = [f"{running}/{len(containers)} running"]
    if restarting:
        parts.append(f"{restarting} restarting")
    if unhealthy:
        parts.append(f"{unhealthy} unhealthy")
    if starting:
        parts.append(f"{starting} starting")
    return ", ".join(parts)


def print_ps(watch: Optional[float]) -> int:
    if not sys.stdout.isatty():
        for c in ops.containers():
            print(f"{c.name}\t{c.status}\t{c.ports}")
        return 0
    console = _console()
    if watch is None:
        console.print(ps_table(ops.containers()))
        return 0
    from rich.console import Group
    from rich.live import Live
    from rich.text import Text

    def frame():
        current = ops.containers()
        stamp = Text(f"{time.strftime('%H:%M:%S')}  {summary(current)}  (Ctrl-C ends)", style=MAGENTA)
        return Group(stamp, ps_table(current))
    try:
        with Live(frame(), console=console, auto_refresh=False, screen=False) as live:
            while True:
                time.sleep(max(0.5, watch))
                live.update(frame(), refresh=True)
    except KeyboardInterrupt:
        return 0


def print_images() -> int:
    images = ops.images()
    if not sys.stdout.isatty():
        for i in images:
            print(f"{i.repository}\t{i.tag}\t{i.id}\t{i.size}\t{i.created}")
        return 0
    _console().print(images_table(images))
    return 0


def print_status() -> int:
    state = ops.status()
    console = _console()
    service = state.service if state.since is None else f"{state.service} for {ops.duration(state.since)}"
    rows = [("Version", f"{state.version} ({state.branch} {state.commit})"), ("Edition", state.edition),
            ("Type", state.tpot_type), ("Service", service), ("Checkout", state.repo_dir)]
    if state.address:
        rows.append(("Hive", state.address) if state.tpot_type == "SENSOR"
                    else ("Web UI", f"https://{state.address}:{state.web_port}"))
    for label, value in rows:
        console.print(f"[bold {MAGENTA}]{label:<10}[/] {value}")
    try:
        # as the Status page: T-Pot's services, not the other containers of the host (tpot ps has them)
        current = ops.tpot_containers(ops.containers(), ops.compose_names())
    except ops.OpsError as err:
        console.print(f"[red]Containers: {err}[/]")
        return 1
    console.print(f"[bold {MAGENTA}]{'Containers':<10}[/] {summary(current) if current else 'none'}")
    if current:
        console.print(ps_table(current))
    return 0


def retention_value_problem(value: str, retention: Retention = EVENTS) -> str:
    """"" if value is valid for the retention setting, else the message of the schema."""
    from tpotctl import envschema
    rule = envschema.load_schema()[retention.key]
    problems = envschema.check(rule, {retention.key: value}, {}, check_host=False)
    return problems[0].text if problems else ""


def _human_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""   # not reached


def _retention_shown(value: str) -> str:
    return "forever" if value == "off" else (f"{value} days" if value else "not set")


def _indices(count: int) -> str:
    return f"{count} index" if count == 1 else f"{count} indices"


def _retention_not_applied(new: str, old: str, err, console, retention: Retention = EVENTS) -> int:
    """.env holds the new value but the ILM policy was not written: say so, and how to undo it."""
    say.warn(f"{retention.key}={new} is set in .env, but the ILM policy {retention.policy} was not changed ({err}). "
             "T-Pot applies the value on its next start.", console.file)
    say.hint(f"To undo it: tpot env set {retention.key}={old}", stream=console.file)
    return 1


def confirm_data_loss(question: str, accept: bool) -> bool:
    """Deleting data needs the user's own yes at a terminal or --accept-data-loss; --yes does not count."""
    if accept:
        return True
    if not sys.stdin.isatty():
        fail(f"{question} This deletes data: answer it at a terminal or add --accept-data-loss.", 2)
    return ask(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def _index_line(index) -> str:
    if index.closed:
        return f"{index.name}  closed, size unknown"
    if not index.counted:
        return f"{index.name}  size unknown"
    return f"{index.name}  {index.docs} events  {_human_size(index.size)}"


def _doomed_summary(doomed) -> str:
    """"N indices with E events (S)". An index without counts (closed, or open without its primaries) is
    counted apart and never in E or S: "N indices (E events and S in the K with a known size; U more of
    unknown size)"."""
    counted = [i for i in doomed if i.counted]
    unknown = len(doomed) - len(counted)
    closed = sum(1 for i in doomed if i.closed)
    events, size = sum(i.docs for i in counted), _human_size(sum(i.size for i in counted))
    if not unknown:
        return f"{_indices(len(doomed))} with {events} events ({size})"
    shut = "" if not closed else ("closed" if closed == unknown == 1 else
                                  "all closed" if closed == unknown else f"{closed} of them closed")
    if not counted:
        return f"{_indices(len(doomed))} of unknown size" + (f" ({shut})" if shut else "")
    known = "one" if len(counted) == 1 else str(len(counted))
    return (f"{_indices(len(doomed))} ({events} events and {size} in the {known} with a known size; "
            f"{unknown} more of unknown size{', ' + shut if shut else ''})")


def _retention_preview(chosen, new: str, console) -> None:
    """What applying a shortening plan deletes: the indices ILM removes right away, or the rule from now on."""
    if not chosen.doomed:
        console.print(f"No index is deleted right away; from now on events older than {new} days are deleted.",
                      markup=False)
        return
    console.print(f"{_doomed_summary(chosen.doomed)} "
                  f"{'is' if len(chosen.doomed) == 1 else 'are'} deleted right away:", markup=False)
    for index in chosen.doomed:
        console.print(f"  {_index_line(index)}", markup=False)


def _retention_status(state, console, shown) -> None:
    retention = state.retention
    console.print(f"{retention.key}  {shown(state.value)}", markup=False)
    if state.state == "unreachable":
        say.warn(state.problem, console.file)
        return
    console.print(f"ILM policy {retention.policy}    {shown(state.current) if state.state != 'missing' else 'missing'}"
                  f"  ({state.state})", markup=False)
    if state.state == "foreign" and state.adopts:
        say.warn("The policy was changed in Kibana, T-Pot takes it over on its next start (same duration).",
                 console.file)
    elif state.state == "foreign":
        say.warn("The policy was changed outside of T-Pot, T-Pot leaves it as it is. "
                 f"{retention.command} --adopt keeps it (its retention goes into .env), "
                 f"{retention.command} --force applies .env to it.", console.file)
    elif state.pending:
        say.warn(f"{retention.key}={state.value} waits: T-Pot does not shorten the ILM policy {retention.policy} "
                 f"({shown(state.current)}) on its own; '{retention.command} --force' applies it (asks first), "
                 f"'{retention.command} --adopt' keeps the policy.", console.file)
    elif state.state == "missing" and state.value not in ("", "off"):
        say.warn(f"T-Pot creates the policy on its next start: for {state.value} days if no older events exist, "
                 "otherwise forever (nothing is deleted) and the value waits.", console.file)


def _foreign_kept(new: str, current: str, settings, console, retention: Retention = EVENTS) -> int:
    """VALUE on a policy changed outside of T-Pot, as the Elastic and the Settings page do it: .env takes the
    value, the policy stays as it is until --force applies the value or --adopt keeps the policy."""
    settings.change({retention.key: new})
    say.warn(f"{retention.key}={new} is set in .env. The ILM policy {retention.policy} was changed outside of T-Pot "
             f"(retention: {_retention_shown(current) if current else 'not in days'}), T-Pot leaves it as it is: "
             f"'{retention.command} --force' applies the value to it (it asks first), "
             f"'{retention.command} --adopt' keeps the policy.", console.file)
    return 0


def _unknown_policy(retention: Retention = EVENTS) -> str:
    return (f"T-Pot applies it on its next start if the ILM policy {retention.policy} keeps the events less long; "
            f"a shorter value waits for '{retention.command} --force' (it asks first).")


def _shortens_env(old: str, new: str) -> bool:
    """new deletes events the value in .env keeps. An empty .env value is no retention: it shortens nothing,
    the policy is unknown then."""
    from tpotctl import elastic
    return bool(old) and elastic.shortens(old, new)


KIBANA_TITLES = 20          # objects named one per line, the rest counted


def _objects(count: int, what: str = "Kibana objects") -> str:
    return f"{count} {what.replace('objects', 'object') if count == 1 else what}"


def _kibana_titles(items) -> List[str]:
    lines = [f"  {item.title} ({item.key})" for item in items[:KIBANA_TITLES]]
    if len(items) > KIBANA_TITLES:
        lines.append(f"  … and {len(items) - KIBANA_TITLES} more")
    return lines


def _kibana_counts(chosen) -> str:
    return (f"{len(chosen.new)} new · {len(chosen.update)} to update · {len(chosen.current)} the same · "
            f"{len(chosen.yours)} of yours")


# what the mode overwrite does on every start: the question of the Elastic and the Settings page, the hint of
# tpot env set
KIBANA_OVERWRITE_QUESTION = "Overwrite the Kibana objects on every start?"
KIBANA_OVERWRITE_EVERY_START = ("On every start T-Pot brings each of its Kibana objects back to the shipped "
                                "version: your changes to T-Pot objects are reset each time. An export comes "
                                "first each time (the newest 10 stay in data/kibana_objects/exports), your "
                                "advanced settings stay.")
KIBANA_ABSENT = "no Kibana in this edition"
KIBANA_PENDING = "the first import has not finished yet, tpotinit retries on every start"


class KibanaState:
    """The Kibana objects as tpot elastic status and the Elastic page show them: the mode of .env (empty
    is keep), whether the edition runs Kibana, a pending first import, else the plan or why there is none."""

    def __init__(self, mode: str, kibana: bool = True, pending: bool = False, plan=None, problem: str = "",
                 given_up=None):
        self.mode, self.kibana, self.pending, self.plan, self.problem = mode, kibana, pending, plan, problem
        self.given_up = given_up        # the objects the first import gave up on, None without its marker

    def text(self) -> str:
        if not self.kibana:
            return KIBANA_ABSENT
        if self.pending:
            return KIBANA_PENDING
        text = _kibana_counts(self.plan) if self.plan is not None else self.problem
        if self.given_up is not None:
            text += f" · {kibana_given_up(self.given_up)}"
        return text


def kibana_given_up(refused) -> str:
    """The first import gave up on what Kibana kept refusing (kibana_objects.given_up: [] for a marker that
    cannot be read)."""
    if not refused:
        return "the first import gave up (its marker cannot be read); tpot elastic import retries it"
    return f"the first import gave up on {_objects(len(refused), 'objects')}; tpot elastic import retries them"


def kibana_state(values) -> KibanaState:
    """The state of the Kibana objects; Kibana is read with the short timeout of a status (5 s)."""
    from tpotctl import kibana_objects as ko
    mode = values.get("TPOT_KIBANA_OBJECTS") or "keep"
    if "kibana" not in ops.compose_names():
        return KibanaState(mode, kibana=False)
    data, objects = ops.kibana_dirs(env=values)
    try:
        if ko.pending_state(data) is not None:
            return KibanaState(mode, pending=True)
        return KibanaState(mode, plan=ko.preview(data, objects, timeout=ko.STATUS_TIMEOUT),
                           given_up=ko.given_up(data, objects, tidy=False))
    except ko.KibanaError as err:
        return KibanaState(mode, problem=str(err))


FAILURES_SEARCH = "T-Pot Failures"      # the saved search of tpot-failures-* (tpotctl.failure_dashboard)
FAILURES_UNKNOWN = "Failures (24 h): unknown"


def failures_line(count: int) -> str:
    """The line of tpot elastic status and the Elastic page: Logstash's failures of the last day."""
    return f"Failures (24 h): {count}, Kibana: {FAILURES_SEARCH}"


def _failures_status(console) -> None:
    """The failures of the last day; a count that cannot be read is told, it changes no exit code."""
    from tpotctl import elastic
    try:
        count = elastic.failures_count()
    except elastic.ElasticError as err:
        console.print(FAILURES_UNKNOWN, markup=False)
        say.warn(str(err), console.file)
        return
    console.print(failures_line(count), markup=False)


def _kibana_status(values, console) -> None:
    """The line of the Kibana objects in tpot elastic status: the mode and what an import would bring."""
    state = kibana_state(values)
    console.print(f"{'Kibana objects':<19}TPOT_KIBANA_OBJECTS={state.mode} · {state.text()}", markup=False)


KIBANA_KEPT = "These objects of yours stay as they are:"
KIBANA_REPLACED = "These objects of yours are replaced by the T-Pot version, the export keeps them:"


def kibana_plan_lines(mode: str, chosen) -> List[str]:
    """What `mode` would import of `chosen`, and which objects of yours it keeps or replaces."""
    lines = [f"Kibana objects: {_kibana_counts(chosen)}"]
    todo = len(chosen.to_import(mode))
    if not todo:
        lines.append(f"Mode {mode} has nothing to import.")
    elif mode == "add":
        lines.append(f"Mode add imports the {todo} new ones, the others stay as they are.")
    else:
        lines.append(f"Mode {mode} imports {todo}, an export comes first.")
    if chosen.yours and mode in ("update", "overwrite"):
        lines.append(KIBANA_KEPT if mode == "update" else KIBANA_REPLACED)
        lines += _kibana_titles(chosen.yours)
    return lines


def _kibana_plan(mode: str, chosen, console) -> None:
    for line in kibana_plan_lines(mode, chosen):
        console.print(line, markup=False)


def kibana_result_lines(lines) -> List[str]:
    """The lines of kibana_objects.summary without its log mark, the first one as a sentence: the counts,
    then what failed."""
    from tpotctl import kibana_objects as ko
    plain = [line[len(ko.LOG):] if line.startswith(ko.LOG) else line for line in lines]
    return [plain[0][:1].upper() + plain[0][1:] + "."] + plain[1:]


def kibana_restore_lines(export_path: str, result) -> List[str]:
    """What a restore did, as kibana_objects.summary says it for an import."""
    line = f"{_objects(len(result.imported))} restored"
    if result.errors:
        line += f", {len(result.errors)} failed"
    if export_path:
        line += f" (export: {export_path})"
    return [line] + [f'not imported: {kind}:{ident} "{title}" ({why})' for kind, ident, title, why in result.errors]


def kibana_restore_question(path: str, count: int) -> str:
    return (f"{path}: {_objects(count)}. A restore imports every object of the file, also the advanced settings; "
            "objects made after it stay, Kibana never deletes on import. An export comes first.")


def _kibana_result(lines, ok: bool, console) -> None:
    """The lines of kibana_objects.summary without its log mark: the counts, then what failed."""
    plain = kibana_result_lines(lines)
    (say.ok if ok else say.warn)(plain[0], console.file)
    for line in plain[1:]:
        console.print(f"  {line}", markup=False)


def kibana_export(file: Optional[str] = None):
    """Every Kibana object into ~/tpot_backups (or into the new `file`): (path, count). tpot elastic export
    and Export on the Elastic page."""
    from tpotctl import kibana_objects as ko
    text = ko.export_objects()
    count = len(ko.parse_ndjson(text, "the export of Kibana"))
    if file:
        return ko.save_export_as(text, os.path.abspath(os.path.expanduser(file))), count
    return ko.save_export(text, ops.kibana_export_dir()), count


def _kibana_export(args, console) -> int:
    path, count = kibana_export(args.file)
    say.ok(f"{_objects(count)} exported to {path}.", console.file)
    return 0


KIBANA_PRUNE_TEXT = ("These objects of earlier T-Pot releases are in Kibana: this release no longer ships them, "
                     "nobody changed them and nothing that stays refers to them. An export comes first, a restore "
                     "of it brings them back.")


def kibana_prune_question(count: int) -> str:
    return f"Remove {_objects(count, 'old T-Pot objects')} from Kibana?"


def kibana_prune_lines(old) -> List[str]:
    """The text of the question of --prune and of Remove old T-Pot objects: why these, then every one of them
    (title, type:id), none left out."""
    return [KIBANA_PRUNE_TEXT] + [f"  {item.title} ({item.key})" for item in old]


def _kibana_prune(args, values, console) -> int:
    """tpot elastic import --prune: the old objects (kibana_objects.prune_plan), the question (default no),
    then kibana_objects.run_prune with the objects it named; it imports nothing."""
    from tpotctl import kibana_objects as ko
    data, objects = ops.kibana_dirs(env=values)
    old = ko.prune_preview(data, objects)
    if not old:
        say.ok("Kibana holds no old T-Pot objects, nothing to remove.", console.file)
        return 0
    for line in kibana_prune_lines(old):
        console.print(line, markup=False)
    if args.dry_run:
        say.info("Nothing was changed (--dry-run).", console.file)
        return 0
    if not confirm(kibana_prune_question(len(old)), args.yes):
        say.info("Nothing was changed.", console.file)
        return 1
    done = ko.run_prune(data, objects, ops.kibana_export_dir(), {item.key for item in old})
    _kibana_result(ko.prune_summary(done), not done.failed and not done.problem, console)
    return 1 if done.failed or done.problem else 0


def _kibana_import(args, values, console) -> int:
    from tpotctl import kibana_objects as ko
    if args.prune:
        return _kibana_prune(args, values, console)
    mode = args.mode or "update"
    data, objects = ops.kibana_dirs(env=values)
    confirmed = None
    if args.dry_run or mode == "overwrite":
        chosen = ko.preview(data, objects)
        _kibana_plan(mode, chosen, console)
        if args.dry_run:
            say.info("Nothing was changed (--dry-run).", console.file)
            return 0
        if chosen.yours and not confirm(f"Overwrite {_objects(len(chosen.yours), 'objects of yours')} with "
                                        "the T-Pot version?", args.yes):
            say.info("Nothing was changed.", console.file)
            return 1
        confirmed = {item.key for item in chosen.yours}
    chosen, result, path = ko.run_apply(mode, data, objects, ops.kibana_export_dir(), confirmed=confirmed)
    if not chosen.to_import(mode):
        say.ok(f"Nothing to import ({_kibana_counts(chosen)}).", console.file)
        return 0
    _kibana_result(ko.summary(mode, chosen, result, path), not result.errors, console)
    if mode == "update" and chosen.yours:
        console.print(KIBANA_KEPT, markup=False)
        for line in _kibana_titles(chosen.yours):
            console.print(line, markup=False)
    return 1 if result.errors else 0


def _kibana_restore(args, values, console) -> int:
    from tpotctl import kibana_objects as ko
    path = os.path.abspath(os.path.expanduser(args.file))
    objs = ko.read_export(path)         # before the question and before any request
    data = ops.kibana_dirs(env=values)[0]
    console.print(kibana_restore_question(path, len(objs)), markup=False)
    if not confirm("Restore them?", args.yes):
        say.info("Nothing was changed.", console.file)
        return 1
    export_path, result = ko.run_restore(path, data, ops.kibana_export_dir())
    _kibana_result(kibana_restore_lines(export_path, result), not result.errors, console)
    return 1 if result.errors else 0


def _run_kibana(args, values, console) -> int:
    from tpotctl import kibana_objects as ko
    if args.elastic_command != "export":
        ops.require_config_current()
    if "kibana" not in ops.compose_names():
        error("This edition runs no Kibana.")
        return 1
    run = {"export": lambda: _kibana_export(args, console),
           "import": lambda: _kibana_import(args, values, console),
           "restore": lambda: _kibana_restore(args, values, console)}[args.elastic_command]
    try:
        return run()
    except ko.KibanaError as err:
        error(str(err))
        return 1


def run_elastic(args) -> int:
    from tpotctl import elastic, settings as tsettings
    retention = elastic.SENSOR_HISTORY if getattr(args, "sensor_history", False) else EVENTS
    if getattr(args, "adopt", False) and getattr(args, "value", None):
        error(f"--adopt takes the value of the ILM policy {retention.policy}, it takes no VALUE: "
              f"{retention.command} --adopt, or {retention.command} VALUE")
        return 2
    if getattr(args, "prune", False) and getattr(args, "mode", None):
        error("--prune removes old objects and imports nothing, it takes no --mode: "
              "tpot elastic import --prune, or tpot elastic import --mode MODE")
        return 2
    ops.require_linux_host("tpot elastic")
    current = tsettings.load()
    if current.values.get("TPOT_TYPE", "HIVE") == "SENSOR":
        error("A SENSOR has no Elasticsearch, its events go to its HIVE.")
        return 1
    value = current.values.get(retention.key, "")
    console = _console()
    if getattr(args, "elastic_command", None) in KIBANA_COMMANDS:
        return _run_kibana(args, current.values, console)
    from_env = False
    if (getattr(args, "elastic_command", None) == "retention" and args.force and not args.value
            and not args.adopt):
        if not value:
            error(f"{retention.key} is empty, set a value: {retention.command} DAYS")
            return 1
        args.value = value          # the value of .env, applied now; writing it again changes nothing
        from_env = True
    shown = _retention_shown
    if getattr(args, "elastic_command", None) in (None, "status"):
        states = [elastic.status(current.values.get(scope.key, ""), retention=scope) for scope in RETENTIONS]
        for state in states:
            _retention_status(state, console, shown)
        _failures_status(console)
        _kibana_status(current.values, console)
        return 1 if any(state.state == "unreachable" for state in states) else 0
    state = elastic.status(value, retention=retention)
    if not args.value and not args.adopt:
        _retention_status(state, console, shown)
        return 1 if state.state == "unreachable" else 0
    if args.adopt:
        if state.state not in ("foreign", "managed"):
            error(state.problem or f"There is no ILM policy {retention.policy} to keep.")
            return 1
        if not state.current:
            error(f"The retention of the policy is no whole number of days, set one: {retention.command} DAYS")
            return 1
        new, chosen = state.current, elastic.plan(state.current, force=True, retention=retention)
    else:
        problem = retention_value_problem(args.value, retention)
        if problem:
            error(f"{retention.key}: {problem}")
            return 2
        new, chosen = args.value, elastic.plan(args.value, force=args.force, retention=retention)
    if not chosen.reachable:
        # the status above may have read the policy before Elasticsearch went away: a foreign policy stays
        # foreign, only .env is written
        if (state.state == "foreign" and not args.force and not args.adopt
                and not (state.current and state.current == new)):
            return _foreign_kept(new, state.current, current, console, retention)
        # nothing can be shown or applied: only .env changes, and a shorter value waits for the user's yes
        current.change({retention.key: new})
        if from_env or _shortens_env(value, new):
            say.warn(f"{retention.key}={new} is set in .env, but Elasticsearch is not reachable: T-Pot does not "
                     f"shorten the ILM policy {retention.policy} on its own, the value waits. Once Elasticsearch runs, "
                     f"'{retention.command} --force' applies it (asks first).", console.file)
        else:       # the policy is unknown: only a value that keeps the events less long than it is applied
            say.ok(f"{retention.key}={new} is set.", console.file)
            say.hint(_unknown_policy(retention), stream=console.file)
        if chosen.problem:
            say.hint(f"Why: {chosen.problem}.", stream=console.file)
        return 0
    if chosen.decision.action == "foreign":
        return _foreign_kept(new, chosen.decision.current, current, console, retention)
    if chosen.shortening:
        _retention_preview(chosen, new, console)
        if not confirm_data_loss(f"Keep the {retention.label} {shown(new)}?",
                                 getattr(args, "accept_data_loss", False)):
            say.info("Nothing was changed.", console.file)
            return 1
    current.change({retention.key: new})
    try:
        elastic.apply(chosen)
    except elastic.ElasticError as err:
        return _retention_not_applied(new, value, err, console, retention)
    if args.adopt:
        say.ok(f"{retention.key}={new}, the retention of the ILM policy {retention.policy}, T-Pot manages it now.",
               console.file)
    else:
        say.ok(f"{retention.key}={new}, the ILM policy {retention.policy} keeps the events {shown(new)}.", console.file)
    return 0


def print_problems(problems, console) -> None:
    from rich.text import Text
    for problem in problems:
        style = "red" if problem.level == "error" else "yellow"
        console.print(Text(f"[{problem.level.upper()}] - {problem.key}: {problem.text}", style=style))


def run_env(args) -> int:
    from rich.markup import escape
    from tpotctl import settings as tsettings
    command = args.env_command or "list"
    current = tsettings.load()
    console = _console()
    if command == "get":
        value = current.values.get(args.key)
        if value is None:
            error(f"{args.key} is not set in {current.path}")
            return 1
        print(value)
        return 0
    if command == "check":
        problems = current.problems()
        print_problems(problems, console)
        errors = [p for p in problems if p.level == "error"]
        if errors:
            console.print(f"[red]{len(errors)} error(s), T-Pot will not start like this.[/]")
            return 1
        console.print("[green]All settings seem to be valid.[/]")
        return 0
    if command == "set":
        changes = {}
        for item in args.assignments:
            key, sep, value = item.partition("=")
            if not sep or not key:
                error(f"'{item}' is not KEY=VALUE")
                return 2
            changes[key.strip()] = value
        unlocked = [key for key in changes if current.can_unlock(key)] if args.unlock else []
        old_retentions = {scope.key: current.values.get(scope.key, "") for scope in RETENTIONS}
        for key in unlocked:
            say.warn(f"{key} is unlocked: {current.schema[key].unlock}", console.file)
        try:
            remaining = current.change(changes, unlocked=unlocked)
        except tsettings.SettingsError as err:
            error(str(err))
            return 1
        print_problems(remaining, console)
        for key in changes:
            say.ok(f"{key} is set.", console.file)
        for retention in RETENTIONS:
            if retention.key not in changes:
                continue
            from tpotctl import elastic
            new, old_retention = changes[retention.key], old_retentions[retention.key]
            waits, foreign, asked = False, None, False
            if new and (not old_retention or elastic.shortens(old_retention, new)):
                # only a value shorter than .env had, or an unset .env, needs the policy: it says whether the
                # next start applies the value (a longer value than .env had is applied on the next start)
                state = elastic.status(new, retention=retention)
                asked = state.state != "unreachable"
                if state.state == "foreign":
                    foreign = None if state.adopts else state       # the same duration: taken over, no waiting
                elif state.state == "managed":
                    waits = elastic.shortens(state.current, new)
                else:               # missing, or Elasticsearch does not answer: the value in .env is all we know
                    waits = _shortens_env(old_retention, new)
            if not new:
                say.hint(f"{retention.key} is empty: T-Pot leaves the ILM policy as it is.", stream=console.file)
            elif foreign is not None:
                keeps = _retention_shown(foreign.current) if foreign.current else "not in days"
                say.hint(f"{retention.key}={new} is set, but the ILM policy {retention.policy} was changed outside of T-Pot "
                         f"and keeps its own retention ({keeps}). {retention.command} --adopt keeps it, "
                         f"{retention.command} --force applies .env to it.", stream=console.file)
            elif waits:
                say.hint(f"{retention.key}={new} is not applied by T-Pot on its own; "
                         f"{retention.command} --force applies it (asks first).", stream=console.file)
            elif asked:
                console.print(f"[{MAGENTA}]T-Pot applies {retention.key} on its next start; "
                              f"{retention.command} --force applies it now.[/]")
            else:               # the policy was not read, or Elasticsearch did not answer: it is unknown
                say.hint(f"{retention.key}={new} is set. {_unknown_policy(retention)}", stream=console.file)
        if changes.get("TPOT_KIBANA_OBJECTS") == "overwrite":
            # no question, as for a shorter retention: env set writes what it is told, the hint says what it does
            say.hint(f"TPOT_KIBANA_OBJECTS=overwrite: {KIBANA_OVERWRITE_EVERY_START}", stream=console.file)
        # keys the host reads on its own (restart: false in the schema) need no restart of T-Pot either
        if any(key not in old_retentions and (key not in current.schema or current.schema[key].restart)
               for key in changes):
            console.print(f"[{MAGENTA}]Restart T-Pot to apply it: tpot restart[/]")
        return 0
    # list
    values = current.values
    rules = current.relevant(include_all=getattr(args, "all", False))
    reveal = getattr(args, "show_secrets", False)
    problems = {p.key: p for p in current.problems()}
    if not sys.stdout.isatty():
        for rule in rules:
            print(f"{rule.key}={tsettings.shown(rule, values.get(rule.key, ''), reveal)}")
        return 0
    from rich import box
    from rich.table import Table
    table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MAGENTA}", pad_edge=False)
    table.add_column("Setting", style="bold", no_wrap=True)
    table.add_column("Value", overflow="fold")
    table.add_column("What", overflow="fold")
    section = None
    for rule in rules:
        if rule.section != section:
            section = rule.section
            title = dict(envschema_sections()).get(section, section)
            table.add_row(f"[{MAGENTA}]{title}[/]", "", "")
        value = escape(tsettings.shown(rule, values.get(rule.key, ""), reveal))
        problem = problems.get(rule.key)
        if problem:
            value += f"  [{'red' if problem.level == 'error' else 'yellow'}]! {escape(problem.text)}[/]"
        what = rule.title + ("" if rule.editable else f" [dim]({current.why_fixed(rule.key)})[/]")
        table.add_row(rule.key, value, what)
    console.print(table)
    return 0


def ask(prompt: str) -> str:
    """input() at a terminal; Ctrl+C goes on to main, which ends the command with 130."""
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def ask_for(prompt: str, option: str) -> str:
    """A value the command needs: asked at a terminal, without one exit code 2 (it cannot ask)."""
    if not sys.stdin.isatty():
        fail(f"no terminal to ask for it ({prompt.strip().rstrip(':')}), give it with {option}", 2)
    return ask(prompt)


def read_password(args) -> str:
    import getpass
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\n")
    if not sys.stdin.isatty():
        fail("no terminal to ask for the password, use --password-stdin", 2)
    try:
        first = getpass.getpass("Password: ")
        again = getpass.getpass("Repeat the password: ")
    except EOFError:                # ctrl+d
        sys.stderr.write("\n")
        fail("no password entered")
    if again != first:
        fail("the passwords do not match")
    return first


def call(command: List[str], **kwargs) -> int:
    """A child in the foreground, as subprocess.call. Ctrl+C reaches it as well and it decides; if it
    ends by the ^C, or fails after one (ansible-playbook exits 99, sudo at its password prompt 1),
    so does the command (130), else its exit code comes back (128 + n for signal n)."""
    return bootstrap.run_child(command, **kwargs)


def run_users(args) -> int:
    from rich.text import Text
    from tpotctl import users as tusers
    store = tusers.load()
    console = _console()
    command = args.users_command or "list"
    if command == "import":
        return run_import(store, "web user", "WEB_USER", "They can log in to the web UI then.", args.yes, console,
                          store.passwd_path)
    if command == "list":
        entries = store.users()
        found = store.file_only()
        if not sys.stdout.isatty():
            for user in entries:
                print(f"{user.name}\t{user.scheme or '-'}\t{user.problem or 'ok'}")
            if found:
                say.hint(import_hint(found, "web user", "WEB_USER", "tpot users import"), stream=sys.stderr)
            return 0 if all(u.ok for u in entries) and entries else 1
        from rich import box
        from rich.table import Table
        table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MAGENTA}", pad_edge=False)
        for column in ("User", "Hash", "State"):
            table.add_column(column)
        for user in entries:
            state = Text("ok", style="green") if user.ok else Text(
                f"! {user.problem}, T-Pot will not start - tpot users "
                f"{'passwd' if tusers.NAME_RE.match(user.name) else 'remove'} '{user.name}'", style="bold red")
            table.add_row(user.name, user.scheme or "-", state)
        if entries:
            console.print(table)
        elif not found:
            console.print(Text("No web users, add one with: tpot users add", style="red"))
        else:
            console.print(Text("No web users in WEB_USER.", style="red"))
        if found:
            console.print(Text(import_hint(found, "web user", "WEB_USER", "tpot users import"), style=MAGENTA))
        return 0 if entries and all(u.ok for u in entries) else 1
    # before anything is asked: the change could not be written
    store.check_writable()
    if command == "remove":
        if not args.yes:
            if not sys.stdin.isatty():
                error("add --yes to remove a user without a terminal")
                return 2
            if ask(f"Remove the web user {args.name}? [y/N] ").lower() != "y":
                return 1
        note = store.remove(args.name)
        say.ok(f"{args.name} is removed, {note}.", console.file)
        return 0
    name = args.name or ask_for("Name of the new web user: ", "the NAME argument")
    tusers.check_name(name)
    password = read_password(args)
    weak = tusers.weakness(password)
    if weak and not args.allow_weak:
        if args.password_stdin or not sys.stdin.isatty():          # it cannot ask
            error(f"the password is weak ({weak}), add --allow-weak to keep it anyway")
            return 2
        if ask(f"The password is weak ({weak}). Keep it anyway? [y/N] ").lower() != "y":
            return 1
    note = store.add(name, password) if command == "add" else store.passwd(name, password)
    what = "is added" if command == "add" else "has a new password"
    say.ok(f"{name} {what} (bcrypt), {note}.", console.file)
    return 0


def import_hint(found, kind: str, key: str, command: str) -> str:
    """The line for users of a passwd file (or its .lost) that the .env does not name."""
    sources = " and ".join(dict.fromkeys(e.source for e in found))
    return (f"{sources} {'holds' if ' and ' not in sources else 'hold'} {len(found)} {kind}(s) {key} does not "
            f"name ({', '.join(e.name for e in found)}), take them over with: {command}")


def run_import(source, kind: str, key: str, then: str, yes: bool, console, path: str) -> int:
    """tpot users import / tpot sensors import: the entries of the passwd file at path and its .lost that the .env
    does not name go into it, after a question (--yes: none; it only grants, nothing is removed). source is the
    users.Store or sensors.Registry; a file that cannot be read is named (exit 1), it is not "nothing"; lines with
    a hash in a format T-Pot does not take (kept_only) are named, they cannot come back."""
    problems = source.read_problems()
    if problems:
        for problem in problems:
            error(problem)
        return 1
    found = source.file_only()
    from rich.text import Text
    kept = source.kept_only()
    if kept:
        names = ", ".join(dict.fromkeys(entry.name for entry in kept))
        # one line, so that the path can be copied as it is
        console.print(Text(f"{len(kept)} line(s) {key} does not name have a hash in a format T-Pot does not take "
                           f"({names}): they cannot be taken over and only stay in {path}.lost, remove them there "
                           f"to drop the note of each start.", style="dim"), soft_wrap=True)
    if not found:
        say.info(f"Nothing to take over, {key} names every {kind} of {os.path.basename(path)} and its .lost"
                 f"{' that T-Pot can take' if kept else ''}.", console.file)
        return 0
    for entry in found:
        console.print(Text(f"  {entry.name}  (from {entry.source})"))
    if any(entry.source.endswith(".lost") for entry in found):
        # one line, so that the path can be copied as it is
        console.print(Text(f"To drop one on purpose instead, remove its line from {path}.lost (or the whole file).",
                           style="dim"), soft_wrap=True)
    count = f"{len(found)} {kind}{'s' if len(found) != 1 else ''}"
    if not confirm(f"Take {'this' if len(found) == 1 else 'these'} {count} over into {key}? {then}", yes):
        return 1
    note = source.take_over([entry.name for entry in found])
    say.ok(f"{', '.join(entry.name for entry in found)} {'is' if len(found) == 1 else 'are'} in {key} now, "
           f"{note}.", console.file)
    return 0


def confirm(question: str, yes: bool) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        fail(f"{question} Add --yes to do it without a terminal.", 2)
    return ask(f"{question} [y/N] ").lower() == "y"


def _fleet_password(args) -> str:
    from tpotctl import sudo_mode
    if args.become_file:
        return sudo_mode.read_password_file(args.become_file)
    if args.no_become_pass:
        return ""
    if not sys.stdin.isatty():
        fail("No terminal for the sensor sudo password; provide --become-file or --no-become-pass.", 2)
    import getpass
    password = getpass.getpass("Sensor sudo password: ")
    if not password:
        fail("The sensor sudo password cannot be empty.", 2)
    return password


def _fleet_run(coordinator, resume: bool, discard: bool, console):
    candidates = coordinator.store.list_runs()
    if resume:
        candidates = [run for run in candidates
                      if run["phase"] in ("running", "paused", "aborting", "prepared", "precheck_failed")]
        action = "resume"
    elif discard:
        candidates = [run for run in candidates
                      if run["phase"] in (
                          "preparing", "prepared", "precheck_failed", "paused", "aborted", "completed", "failed")]
        action = "discard"
    else:
        return None
    if not candidates:
        fail(f"There is no saved fleet run to {action}.", 2)
    if len(candidates) == 1:
        return candidates[0]
    if not sys.stdin.isatty():
        fail(f"More than one fleet run can be {action}; run this command at a terminal to choose one.", 2)
    console.print(f"Choose the fleet run to {action}:")
    for run in candidates:
        console.print(f"  {run['run_id']}  {run['phase']}  " +
                      ", ".join(target["name"] for target in run["targets"]))
    chosen = ask("Run ID: ")
    selected = next((run for run in candidates if run["run_id"] == chosen), None)
    if selected is None:
        fail("That run ID is not a valid choice.", 2)
    return selected


def _fleet_losses(state, args, console):
    losses = {target["name"]: target["losses"] for target in state["targets"]}
    reported = sorted({line for items in losses.values() for line in items})
    if not reported:
        return losses
    if args.accept_data_loss:
        return losses
    if args.accept_data_loss_file:
        path = args.accept_data_loss_file
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise OSError("not a regular file")
                raw = stream.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise OSError("file is too large")
            text = raw.decode("utf-8")
        except (OSError, UnicodeError) as err:
            fail(f"Cannot read the data-loss approval file {path}: {err}.", 2)
        approved = text.splitlines()
        if len(approved) != len(set(approved)) or sorted(approved) != reported:
            fail("The data-loss approval file must contain the exact data-loss lines from this run.", 2)
        return losses
    console.print("The sensor update reports these data-loss items:")
    for line in reported:
        console.print(f"  {line}")
    if not confirm_data_loss("Accept every listed data-loss item?", False):
        return None
    return losses


def _fleet_show(state, console):
    for target in state["targets"]:
        console.print(f"{target['name']}: {target['phase']}"
                      f"{' (from ' + target['previous_version'] + ')' if target['previous_version'] else ''}")
        for warning in target.get("warnings", []):
            console.print(f"  Warning: {warning}")
        if target.get("last_error"):
            console.print(f"  Error: {target['last_error']}")
    for warning in state.get("warnings", []):
        console.print(f"Warning: {warning}")


def _fleet_monitor(coordinator, run_id, password, args, console) -> int:
    from tpotctl import fleet as tfleet, sensors as tsensors
    extension_prompted = {}
    while True:
        state = coordinator.store.read(run_id)
        if state["phase"] == "completed":
            _fleet_show(state, console)
            return 0
        if state["phase"] in ("aborted", "failed"):
            _fleet_show(state, console)
            return 1
        active = [target for target in state["targets"]
                  if target["phase"] in ("running", "checking", "rollback_running")]
        if not active and state["phase"] == "prepared":
            accepted = _fleet_losses(state, args, console)
            if accepted is None:
                return 1
            if not confirm(f"Start the fleet update {run_id}?", args.yes):
                return 1
            coordinator.start(run_id, accepted_losses=accepted, password=password)
            continue
        retry = next((target for target in state["targets"]
                      if target["phase"] == "prepared" and target.get("attempt", 1) > 1), None)
        if not active and retry is not None and state["phase"] == "paused":
            accepted = _fleet_losses({"targets": [retry]}, args, console)
            if accepted is None:
                return 1
            if not confirm(f"Start retry for {retry['name']}?", args.yes):
                return 1
            coordinator.start_retry(run_id, retry["name"],
                                    accepted_losses=accepted[retry["name"]], password=password)
            continue
        if not active and state["phase"] in ("paused", "precheck_failed"):
            failed = next((target for target in state["targets"]
                           if target["phase"] in ("failed", "rollback_failed")), None)
            if failed is not None:
                _fleet_show(state, console)
                if not sys.stdin.isatty():
                    say.hint(f"Resume this run interactively with: tpot sensors update --resume", stream=console.file)
                    return 1
                options = ["retry", "skip", "abort"]
                if failed.get("archive"):
                    options.insert(2, "rollback")
                    warning = tfleet.rollback_warning(failed["previous_version"])
                    if warning:
                        say.warn(f"Rolling {failed['name']} back to {failed['previous_version']}: {warning}",
                                 console.file)
                choice = ask(f"{failed['name']} failed; choose {', '.join(options)}: ").lower()
                if choice not in options:
                    console.print("No valid failure action was selected.")
                    return 1
                state = coordinator.resolve_failure(run_id, failed["name"], choice, password=password)
                if choice == "retry":
                    target = next(item for item in state["targets"] if item["name"] == failed["name"])
                    if target["phase"] == "prepared":
                        approved = _fleet_losses({"targets": [target]}, args, console)
                        if approved is None:
                            return 1
                        coordinator.start_retry(run_id, target["name"],
                                                accepted_losses=approved[target["name"]], password=password)
                if choice == "abort" and state["phase"] == "aborted":
                    _fleet_show(state, console)
                    return 1
                continue
        if sys.stdin.isatty():
            now = int(time.time())
            for target in active:
                deadline = target.get("deadline", now)
                if (target["phase"] == "checking" and deadline - now <= 60
                        and extension_prompted.get(target["name"]) != deadline):
                    if confirm(f"Extend {target['name']}'s heartbeat deadline by 15 minutes?", False):
                        coordinator.extend_deadline(run_id, target["name"])
                    extension_prompted[target["name"]] = deadline
        status = tsensors.fetch_status()
        coordinator.resume(run_id, status, password=password)
        current = coordinator.store.read(run_id)
        console.print("Fleet status: " + ", ".join(
            f"{target['name']} {target['phase']}" for target in current["targets"]))
        time.sleep(10)


def run_fleet_update(args, registry, console) -> int:
    from tpotctl import fleet as tfleet, sensors as tsensors
    ops.require_linux_host("tpot sensors update")
    ops.require_config_current()
    if args.names and args.all_sensors:
        fail("Choose sensor names or --all, not both.", 2)
    if args.resume is not None and (args.names or args.all_sensors or args.dry_run):
        fail("--resume cannot be combined with selection or --dry-run.", 2)
    if args.discard is not None and (
            args.names or args.all_sensors or args.dry_run or args.accept_data_loss or args.accept_data_loss_file):
        fail("--discard cannot be combined with selection, dry-run or data-loss options.", 2)
    if not args.yes and not sys.stdin.isatty():
        fail("Sensor fleet updates need a terminal or --yes.", 2)
    coordinator = tfleet.FleetCoordinator(registry=registry)
    if args.resume is not None or args.discard is not None:
        password = _fleet_password(args) if args.resume is not None else ""
        state = _fleet_run(coordinator, args.resume is not None, args.discard is not None, console)
        if args.discard is not None:
            if not confirm(f"Discard saved fleet run {state['run_id']}?", args.yes):
                return 1
            coordinator.discard(state["run_id"])
            console.print(f"Fleet run {state['run_id']} discarded.")
            return 0
        console.print(f"Resuming fleet run {state['run_id']}.")
        return _fleet_monitor(coordinator, state["run_id"], password, args, console)

    password = _fleet_password(args)
    pending = [run for run in coordinator.store.list_runs() if run["phase"] in tfleet.OPEN_PHASES]
    if pending:
        if not sys.stdin.isatty():
            names = ", ".join(run["run_id"] for run in pending)
            action = "discarded" if any(run["phase"] == "preparing" for run in pending) \
                else "resumed or discarded"
            fail(f"Saved fleet run(s) {names} must be {action} before starting another.", 2)
        console.print("Saved fleet runs:")
        for run in pending:
            console.print(f"  {run['run_id']}  {run['phase']}")
        discardable_phases = (
            "preparing", "prepared", "precheck_failed", "paused", "aborted", "completed", "failed")
        can_discard = all(run["phase"] in discardable_phases for run in pending) and not any(
            target["phase"] in ("running", "checking", "rollback_running")
            for run in pending for target in run["targets"]
        )
        can_resume = any(run["phase"] != "preparing" for run in pending)
        choices = (("resume",) if can_resume else ()) + (("discard", "new") if can_discard else ())
        choice = ask(f"Choose {', '.join(choices)}: ").lower()
        if choice not in choices:
            fail(f"Choose {', '.join(choices)}.", 2)
        if choice == "resume":
            state = _fleet_run(coordinator, True, False, console)
            return _fleet_monitor(coordinator, state["run_id"], password, args, console)
        if choice == "new":
            for run in pending:
                if not confirm(f"Discard saved fleet run {run['run_id']}?", False):
                    return 1
                coordinator.discard(run["run_id"])
        elif choice == "discard":
            state = _fleet_run(coordinator, False, True, console)
            if not confirm(f"Discard saved fleet run {state['run_id']}?", False):
                return 1
            coordinator.discard(state["run_id"])
            console.print(f"Fleet run {state['run_id']} discarded.")
            return 0
    repo = (os.environ.get("TPOT_REPO_URL") or registry.env.get("TPOT_REPO_URL")
            or ops.git(registry.repo_dir, "remote", "get-url", "origin"))
    branch = (os.environ.get("TPOT_BRANCH") or registry.env.get("TPOT_BRANCH")
              or ops.git(registry.repo_dir, "branch", "--show-current"))
    version = registry.env.get("TPOT_VERSION") or ""
    if not repo or not branch or not version:
        fail("The HIVE repository, current branch and TPOT_VERSION are required for a fleet update.", 3)
    state = coordinator.prepare(
        registry, tsensors.fetch_status(), repo=repo, branch=branch, version=version,
        names=args.names, all_sensors=args.all_sensors, parallel=args.parallel, password=password,
    )
    _fleet_show(state, console)
    console.print(f"Fleet run: {state['run_id']}")
    if args.parallel != 1:
        console.print("Warning: parallel sensor updates can increase network load; use the sequential default if unsure.")
    if args.dry_run:
        coordinator.discard(state["run_id"])
        console.print("Dry run complete; no sensor was updated.")
        return 0 if state["phase"] == "prepared" else 1
    if state["phase"] == "prepared":
        accepted = _fleet_losses(state, args, console)
        if accepted is None:
            coordinator.discard(state["run_id"])
            return 1
        if not confirm(f"Start the fleet update {state['run_id']}?", args.yes):
            coordinator.discard(state["run_id"])
            return 1
        coordinator.start(state["run_id"], accepted_losses=accepted, password=password)
    return _fleet_monitor(coordinator, state["run_id"], password, args, console)


def sensors_table(registry, status, days: int, found=()):
    """found: the sensors of lswebpasswd / lswebpasswd.lost that can be taken over (Registry.file_only)."""
    from rich import box
    from rich.table import Table
    from tpotctl import sensors as tsensors
    table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MAGENTA}", pad_edge=False)
    for column in tsensors.COLUMNS:
        table.add_column(column, overflow="fold")
    for _key, cells in tsensors.table_rows(tsensors.observations(registry, status, found)):
        table.add_row(*cells)
    return table


def run_sensors(args) -> int:
    from rich.text import Text
    from tpotctl import sensors as tsensors
    command = args.sensors_command or "list"
    if command == "update":
        ops.require_linux_host("tpot sensors update")
        ops.require_config_current()
    if command == "sudo":
        ops.require_linux_host("tpot sensors sudo")
    if command == "hive-address":
        ops.require_linux_host("tpot sensors hive-address")
    if command in ("add", "hive-address") or (command == "cert" and args.distribute is not None):
        ops.require_config_current()
    registry = tsensors.Registry()
    if command == "sudo":
        return run_sudo(args, registry)
    console = _console()
    if registry.migrated:
        console.print(Text(f"Taken over from LS_WEB_USER: {', '.join(registry.migrated)}. Add where they are "
                           f"with: tpot sensors set NAME --host ... --ssh-user ...", style=MAGENTA))
    if command == "import":
        return run_import(registry, "sensor", "LS_WEB_USER", "They can send to this HIVE then.", args.yes, console,
                          registry.lswebpasswd)
    if command == "update":
        return run_fleet_update(args, registry, console)
    if command == "list":
        status = tsensors.fetch_status(args.days)
        tsensors.link_hostnames(registry, status)
        found = registry.file_only()
        if not registry.sensors() and not found:
            console.print("No sensors yet, deploy one with: tpot sensors add")
        else:
            console.print(sensors_table(registry, status, args.days, found))
        if found:
            console.print(Text(import_hint(found, "sensor", "LS_WEB_USER", "tpot sensors import"), style=MAGENTA))
        if status.problem:
            console.print(Text(status.problem, style="yellow"))
        for hostname, seen in sorted(status.unlinked.items()):
            console.print(Text(f"Events from {hostname} ({seen.ip_ext or seen.ip_int}, last {seen.last[:19]}) "
                               f"carry no sensor name: they are older, or the nginx and Logstash images of this "
                               f"HIVE do not pass it on yet (update T-Pot).", style="dim"))
        return 0
    if command == "remove":
        registry.get(args.name)
        registry.check_writable()           # before the question: the access could not be written
        if not confirm(f"Revoke the access of {args.name}? It cannot send to this HIVE any more.", args.yes):
            return 1
        note = tsensors.remove(registry, args.name)
        say.ok(f"{args.name} is removed, {note}. Nothing was done on the sensor itself.", console.file)
        return 0
    if command == "set":
        registry.update(args.name, host=args.host or "", ssh_user=args.ssh_user or "", ssh_port=args.ssh_port or "",
                        hive_address=args.hive_address or "")
        say.ok(f"{args.name} is updated.", console.file)
        return 0
    if command == "cert":
        return run_sensor_cert(args, registry, console)
    if command == "hive-address":
        return run_sensor_hive_address(args, registry, console)
    return run_sensor_add(args, registry, console)


def sudo_arguments(parser, remote: bool = False) -> None:
    if remote:
        parser.add_argument("names", nargs="*", metavar="NAME", help="no names: all registered sensors")
    parser.add_argument("sudo_action", choices=("status", "secure", "convenient"),
                        **({} if remote else {"nargs": "?", "default": "status"}))
    parser.add_argument("-y", "--yes", action="store_true", help="confirm the mode change")
    parser.add_argument("-B", "--become-file", default="", metavar="FILE", help="private sudo password file")
    parser.add_argument("--user-password-file", default="", metavar="FILE",
                        help="private new password, used only for an account without a usable password")


def sudo_become_password(sensor=None) -> str:
    import getpass
    import subprocess
    from tpotctl import installer, sensors as tsensors
    name = sensor.name if sensor else "this host"
    if sensor:
        try:
            proc = subprocess.run(tsensors.ssh_command(sensor.host, sensor.ssh_user, "sudo -n -k true",
                                                       port=sensor.ssh_port),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                  universal_newlines=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired) as err:
            raise SudoError(f"{name}: SSH sudo check failed: {err}") from err
        if proc.returncode == 255:
            raise SudoError(f"{name}: SSH connection failed: {proc.stderr.strip()}")
        needs_password = proc.returncode != 0
    else:
        mode = installer.sudo_mode()
        if mode == "missing":
            raise SudoError("sudo is not installed on this host.")
        needs_password = mode != "passwordless"
    if not needs_password:
        return ""
    if not sys.stdin.isatty():
        fail(f"{name}: no terminal for the sudo password; use --become-file FILE", 2)
    try:
        password = getpass.getpass(f"Sudo password for {name}: ")
    except EOFError:
        raise SudoError("No sudo password entered.") from None
    if not password or any(c in password for c in "\r\n\0"):
        raise SudoError("Enter a nonempty, single-line sudo password.")
    return password


def show_sudo_status(name, status, console) -> None:
    from rich.text import Text
    from tpotctl import sudo_mode
    console.print(Text(f"{name}: {sudo_mode.summary(status)}", style="red" if status.error else ""))
    if not status.error:
        console.print(Text(f"  User: {status.user}; T-Pot rule: {status.own_rule}; "
                           f"temporary installer rule: {status.temporary_rule}"))
    for text in status.changes:
        console.print(Text(f"  {text}"))
    for text in status.warnings:
        console.print(Text(f"  {text}", style="yellow"))


def run_sudo(args, registry=None) -> int:
    import contextlib
    from tpotctl import installer, sensors as tsensors, sudo_mode, users
    ops.require_linux_host("tpot sensors sudo" if registry else "tpot sudo")
    action = args.sudo_action
    selected = ([registry.get(name) for name in dict.fromkeys(args.names)] if args.names else registry.sensors()) \
        if registry else [None]
    if not selected:
        raise SudoError("No registered sensors to manage.")
    if action != "status" and not confirm(
            f"Use {'More secure (sudo asks for a password)' if action == 'secure' else 'More convenient (passwordless sudo)'}"
            f" on {', '.join(s.name if s else 'this host' for s in selected)}?", args.yes):
        return 1
    console = _console()
    become = sudo_mode.read_password_file(args.become_file) if args.become_file else ""
    new_password = sudo_mode.read_password_file(args.user_password_file) if args.user_password_file else ""
    if new_password and action == "secure":
        weak = users.weakness(new_password)
        if weak:
            raise SudoError("The new user password is weak: " + weak)
    failed = False
    prepared = []
    try:
        with contextlib.ExitStack() as stack:
            for sensor in selected:
                name = sensor.name if sensor else "localhost"
                try:
                    inventory = stack.enter_context(tempfile_inventory(tsensors.inventory_text([sensor]))) \
                        if sensor else "localhost,"
                    files = dict(stack.enter_context(installer.secret_files(
                        become=become or sudo_become_password(sensor))))
                    code, results = sudo_mode.execute("status", inventory, [name], local=sensor is None,
                                                      become_file=files.get("become", ""), invoke=call)
                    state = results[name]
                    if code == 130:
                        return 130
                    if code or action == "status":
                        show_sudo_status(name, state, console)
                        failed |= bool(code)
                        continue
                    password = new_password
                    if action == "secure" and not state.password_usable and not password:
                        if not sys.stdin.isatty():
                            fail(f"{name}: no usable user password; supply --user-password-file before changing anything", 2)
                        say.warn(f"Set a new password for {state.user} on {name}. SSH also uses it when password "
                                 "logins are enabled.", console.file)
                        password = read_password(argparse.Namespace(password_stdin=False))
                        if any(c in password for c in "\r\n\0") or users.weakness(password):
                            raise SudoError("The new user password must be a strong, nonempty single line.")
                    if password and action == "secure":
                        files.update(stack.enter_context(installer.secret_files(user=password)))
                    prepared.append((sensor, name, inventory, files))
                except (SudoError, tsensors.SensorsError) as err:
                    error(f"{name}: {err}")
                    failed = True
            for sensor, name, inventory, files in prepared:
                code, results = sudo_mode.execute(action, inventory, [name], local=sensor is None,
                                                  become_file=files.get("become", ""),
                                                  user_password_file=files.get("user", ""), invoke=call)
                show_sudo_status(name, results[name], console)
                if code == 130:
                    return 130
                failed |= bool(code)
    except OSError as err:
        raise SudoError(str(err)) from err
    finally:
        for path in dict.fromkeys((args.become_file, args.user_password_file)):
            if path:
                say.hint(f"Remove the password file you provided when no longer needed: {path}", console.file)
    return int(failed)


CERT_RENEW = "tpot sensors cert --renew --distribute"
HIVE_WAIT = 300         # s after the play of tpot sensors hive-address for the HIVE to hear of each sensor
HIVE_POLL = 10


def certificate_backup_note(registry, stamp: str, *, failed_reload: bool = False) -> str:
    paths = [(registry.cert, f"{registry.cert}.bak-{stamp}"),
             (registry.key, f"{registry.key}.bak-{stamp}")]
    backups = [(path, backup) for path, backup in paths if os.path.exists(backup)]
    if failed_reload:
        if not backups:
            return "the new certificate remains on disk; no prior certificate or key files were present to restore."
        noun = "prior files" if len(backups) > 1 else "prior file"
        moves = " and ".join(f"{backup} to {path}" for path, backup in backups)
        return (f"the new certificate remains on disk; restore the {noun} by moving {moves} before T-Pot is restarted.")
    if not backups:
        return "New certificate; no prior certificate or key files were present to keep."
    retained = " and ".join(os.path.basename(backup) for _path, backup in backups)
    noun = "the prior files are" if len(backups) > 1 else "the prior file is"
    return f"New certificate; {noun} kept as {retained}."


def renew_certificate(registry, addresses, console, yes: bool, reload: bool, *, current: List[str]) -> str:
    """Issues the certificate of this HIVE anew for `current` (the SANs of the one the caller read) and
    `addresses`; only for a self-signed or a missing one (the callers check). "" declined or failed, else
    "reloaded", "not running" (nginx takes it at the next start) or "not reloaded" (without `reload`, the
    caller says when nginx takes it)."""
    from tpotctl import sensors as tsensors
    sans = list(dict.fromkeys(current + [tsensors.san_of(a) for a in addresses]))
    console.print(f"The new certificate covers: {', '.join(sans)}")
    if not confirm("Issue the certificate of this HIVE anew (ECDSA P-384)? Browsers warn about it once more, "
                   "every sensor needs the new one (sensors without access are skipped).", yes):
        return ""
    stamp = tsensors.renew_cert(registry, sans)
    say.ok(certificate_backup_note(registry, stamp), console.file)
    if not reload:
        return "not reloaded"
    try:
        state = ops.nginx_reload()
    except ops.OpsError as err:
        error(f"nginx does not take the new certificate ({err}); "
              f"{certificate_backup_note(registry, stamp, failed_reload=True)}")
        return ""
    if state == "reloaded":
        say.ok("nginx uses the new certificate.", console.file)
    else:
        say.warn("nginx is not running, T-Pot uses the new certificate from its next start on.", console.file)
    return state


def run_sensor_cert(args, registry, console) -> int:
    from datetime import datetime, timezone
    from rich.text import Text
    from tpotctl import sensors as tsensors
    # a certificate that cannot be read ends the command (SensorsError, exit 1): it is never "none"
    info = tsensors.cert_info(registry.cert)
    for level, line in tsensors.cert_summary(info, datetime.now(timezone.utc), CERT_RENEW, path=registry.cert):
        console.print(Text(line, style={"warn": "yellow", "hint": "dim"}.get(level, "")))
    sans = info.sans if info else []
    missing = [a for a in registry.hive_addresses() + args.add if not tsensors.covers(a, sans)]
    if info and missing:
        console.print(Text(f"Not covered: {', '.join(missing)} - sensors checking with full verification "
                           f"cannot connect there.", style="yellow"))
    if args.renew:
        if info and not info.self_signed:
            error(tsensors.ca_renew_refusal(info, os.path.dirname(registry.cert)))
            return 2
        addresses = registry.hive_addresses() + args.add
        if not sans and not addresses:
            error("the new certificate would cover no address of this HIVE, give one with --add")
            return 2
        state = renew_certificate(registry, addresses, console, args.yes, not args.no_restart, current=sans)
        if not state:
            return 1
        if state == "not reloaded":
            say.warn("nginx uses the new certificate from the next start of T-Pot on (tpot restart).", console.file)
    if args.distribute is not None:
        # sensor_cert.yml copies nginx.crt as it is: an empty one would replace the working hive.crt of each
        # sensor (after a declined or failed renew the command has ended above)
        if not info and not args.renew:
            error(f"there is no certificate to copy, {CERT_RENEW} issues one and copies it")
            return 1
        chosen = [registry.get(n) for n in args.distribute] if args.distribute else registry.sensors()
        if not chosen:
            say.info("No sensors are registered, there is nothing to copy.", console.file)
            return 0
        reachable = [s for s in chosen if not sensor_skip_hint(s)]
        for sensor in chosen:
            if sensor not in reachable:
                console.print(Text(sensor_skip_hint(sensor), style="yellow"))
        failed = {s.name for s in copy_certificate(reachable, not args.no_become_pass)} if reachable else set()
        reached = [s.name for s in reachable if s.name not in failed]
        if reached:
            say.ok(f"{', '.join(reached)} {'has' if len(reached) == 1 else 'have'} the new certificate.",
                   console.file)
        missed = [s.name for s in chosen if s.name not in reached]
        if missed:
            say.warn(f"By hand for {', '.join(missed)}: copy {registry.cert} of this HIVE to ~/tpotce/data/hive.crt "
                     f"on the sensor, then restart T-Pot there (sudo systemctl restart tpot).", console.file)
        # skipped ones alone end with 0: the playbook reached every sensor it was given
        if failed or not reachable:
            return 1
    return 0


def hive_address_targets(chosen, address: str, busy, console):
    """The sensors of `chosen` that can take the new address, each with what it said of itself before
    (probe_sensor), the names SSH did not let in and the ones a fleet update, an update or a migration holds;
    every other one is named with the reason."""
    from rich.text import Text
    from tpotctl import sensors as tsensors
    targets, probes, ssh_failed, held = [], {}, set(), set()
    for sensor in chosen:
        name, found = sensor.name, None
        hint = sensor_skip_hint(sensor)
        if not hint and name in busy:
            # a restart would disturb its checks, and its way back would bring the old address again
            hint = (f"{name} is in a saved fleet update, finish it first: tpot sensors update --resume, or drop "
                    f"it: tpot sensors update --discard")
            held.add(name)
        if not hint:
            state = tsensors.check_ssh(sensor.host, sensor.ssh_user, port=sensor.ssh_port)
            if state == "key":
                hint = (f"{name}: no key login on {sensor.ssh_user}@{sensor.host}, run: "
                        + " ".join(tsensors.copy_id_command(sensor.host, sensor.ssh_user, sensor.ssh_port)))
            elif state != "ok":
                hint = f"{name} cannot be reached over SSH ({sensor.host}:{sensor.ssh_port})"
            if hint:
                ssh_failed.add(name)
        if not hint:
            try:
                found = tsensors.probe_sensor(sensor)
            except tsensors.SensorsError as err:
                hint = str(err)
            else:
                hint = tsensors.hive_skip_reason(found, name)
                if found.hold or found.update_locked:
                    held.add(name)
        if hint:
            console.print(Text(hint, style="yellow"))
            continue
        targets.append(sensor)
        probes[name] = found
        if found.hive_ip == address:
            console.print(Text(f"{name}: TPOT_HIVE_IP is {address} already, T-Pot restarts there"))
        else:
            console.print(Text(f"{name}: TPOT_HIVE_IP {found.hive_ip or '(not set)'} becomes {address}"))
    return targets, probes, ssh_failed, held


def certificate_receivers(sensors, held: set, busy, console) -> list:
    """The ones of `sensors` that take the new certificate. sensor_cert.yml restarts
    their Fluent Bit, which would start it where a fleet update, an update or a migration keeps T-Pot
    stopped: those go into `held`, the ones it cannot check are named and left out as well."""
    from rich.text import Text
    from tpotctl import sensors as tsensors
    receivers = []
    for sensor in sensors:
        if sensor_skip_hint(sensor) or sensor.name in held:
            continue
        if sensor.name in busy:
            held.add(sensor.name)
            continue
        try:
            found = tsensors.probe_sensor(sensor)
        except tsensors.SensorsError as err:
            console.print(Text(str(err), style="yellow"))
            continue
        if found.hold or found.update_locked:
            held.add(sensor.name)
            continue
        receivers.append(sensor)
    return receivers


def await_hive_address(pending, kinds, started_before, since: float, done: set, console) -> None:
    """Asks Elasticsearch every HIVE_POLL s, up to HIVE_WAIT s after `since`, until the HIVE heard of each
    of `pending` at its new address; the names it heard of go into `done`, so a Ctrl+C that ends the wait
    leaves the ones heard of so far there."""
    from tpotctl import sensors as tsensors
    pending, warned = list(pending), False
    while pending:
        try:
            beats, refused = tsensors.fetch_heartbeats()
        except tsensors.SensorsError as err:
            if not warned:
                say.warn(f"{err}, asking again", console.file)
                warned = True
        else:
            for name in list(pending):
                if tsensors.confirmed(kinds[name], name, beats, refused, since, started_before.get(name)):
                    pending.remove(name)
                    done.add(name)
        if not pending or time.time() >= since + HIVE_WAIT:
            break
        time.sleep(HIVE_POLL)


def run_sensor_hive_address(args, registry, console) -> int:
    from tpotctl import fleet
    from tpotctl import sensors as tsensors
    try:
        address = tsensors.check_hive_address(args.address)
    except tsensors.SensorsError as err:
        error(str(err))
        return 2
    chosen = [registry.get(n) for n in dict.fromkeys(args.names)] if args.names else registry.sensors()
    if not chosen:
        say.info("No sensors are registered, there is nothing to change.", console.file)
        return 0
    # a certificate that cannot be read ends the command (SensorsError, exit 1): it is never "none"
    info = tsensors.cert_info(registry.cert)
    sans = info.sans if info else []
    renew = not tsensors.covers(address, sans)
    if renew and info and not info.self_signed:
        error(tsensors.ca_renew_refusal(info, os.path.dirname(registry.cert)))
        return 2
    try:
        beats, _refused = tsensors.fetch_heartbeats()
    except tsensors.SensorsError as err:
        error(f"{err}: start T-Pot on this HIVE first")
        return 1
    started_before = {name: beat.started_at for name, beat in beats.items()}
    try:
        busy = fleet.open_targets(fleet.RunStore().list_runs())
    except fleet.FleetError as err:
        error(str(err))
        return 1

    targets, probes, ssh_failed, held = hive_address_targets(chosen, address, busy, console)
    if not targets:
        say.warn("No sensor can take the new address, nothing is changed.", console.file)
        return 1
    names = {s.name for s in targets}
    kinds = {name: tsensors.check_kind(found) for name, found in probes.items()}
    # the new certificate goes to every other sensor this HIVE reaches: they check this HIVE with it too
    chosen_names = {s.name for s in chosen}
    rest = [s for s in registry.sensors() if s.name not in chosen_names]
    receivers = {s.name for s in certificate_receivers(rest, held, busy, console)} if renew else set()
    unchecked = {s.name for s in rest if not sensor_skip_hint(s)} - held - receivers if renew else set()
    others = [s for s in registry.sensors() if s.name in receivers or (
        s.name in chosen_names and not sensor_skip_hint(s) and s.name not in names | ssh_failed | held)]
    if renew:
        console.print(f"The certificate of this HIVE does not cover {address}, it is issued anew first.")
        if others:
            console.print(f"Only the new certificate goes to: {', '.join(s.name for s in others)}")
    if not confirm(f"Set {address} on {len(targets)} sensor(s) and restart T-Pot there?", args.yes):
        return 1
    # the question above was the one, the renew asks no second
    if renew and not renew_certificate(registry, list(dict.fromkeys(registry.hive_addresses() + [address])),
                                       console, True, True, current=sans):
        return 1

    interrupted, failed, cert_failed, done = None, set(), set(), set()

    def record_interrupt(_signum, _frame):
        nonlocal interrupted
        interrupted = interrupted or KeyboardInterrupt()

    def interrupt_change(signum, frame):
        record_interrupt(signum, frame)
        raise KeyboardInterrupt

    try:
        with bootstrap.sigint_to(interrupt_change):
            failed = {s.name for s in play_sensors(
                targets, lambda inventory: tsensors.hive_address_command(inventory, address, not args.no_become_pass),
                "sensor_hive.retry")}
    except KeyboardInterrupt as interrupt:
        interrupted, failed = interrupt, set(names)
    since = time.time()
    if renew and others:
        cert_failed = {s.name for s in others}
        if not interrupted:
            try:
                with bootstrap.sigint_to(interrupt_change):
                    cert_failed = {s.name for s in copy_certificate(others, not args.no_become_pass)}
            except KeyboardInterrupt as interrupt:
                interrupted = interrupt
    pending = [s.name for s in targets if kinds[s.name] in ("heartbeat", "refused") and s.name not in failed]
    if pending and not interrupted:
        try:
            await_hive_address(pending, kinds, started_before, since, done, console)
        except KeyboardInterrupt as interrupt:
            interrupted = interrupt

    # the registry follows what each sensor has now, a Ctrl+C here would leave it behind
    after, errors, registry_errors = {}, {}, {}
    with bootstrap.sigint_to(record_interrupt):
        for sensor in targets:
            try:
                after[sensor.name] = tsensors.probe_sensor(sensor, protected=True).hive_ip
            except tsensors.SensorsError as err:
                errors[sensor.name] = str(err)
                continue
            if after[sensor.name] == address:
                try:
                    registry.update(sensor.name, hive_address=address)
                except tsensors.SensorsError as err:
                    registry_errors[sensor.name] = str(err)

        by_hand, sent = [], set()
        for sensor in sorted(targets, key=lambda s: s.name):
            name, kind = sensor.name, kinds[sensor.name]
            if name in registry_errors:
                say.warn(f"{name}: the sensor has TPOT_HIVE_IP={address}, but its local registry entry could not "
                         f"be saved ({registry_errors[name]}). After fixing the registry, run: "
                         f"tpot sensors set {name} --hive-address {address}", console.file)
            if name in errors:
                say.warn(errors[name], console.file)
                by_hand.append(name)
            elif after[name] != address:
                say.warn(f"{name} keeps TPOT_HIVE_IP={after[name] or '(not set)'}", console.file)
                by_hand.append(name)
            elif name in failed and renew and probes[name].hive_ip == address:
                # the play copies hive.crt before it changes .env: only a changed line says the copy was done
                say.warn(f"{name} had TPOT_HIVE_IP={address} already, but the play stopped there, maybe before it got "
                         f"the new certificate", console.file)
                by_hand.append(name)
            elif name in failed:
                say.warn(f"{name} has TPOT_HIVE_IP={address}, but the play stopped there: T-Pot takes it from its "
                         f"next start (sudo systemctl restart tpot)", console.file)
            elif kind == "logstash":
                say.warn(f"{name} has TPOT_HIVE_IP={address}, but its compose file still names logstash, which sends "
                         f"nothing in this release: on the sensor run ~/tpotce/update.sh --adapt-compose", console.file)
            elif kind == "none":
                say.warn(f"{name} has TPOT_HIVE_IP={address}, but runs nothing that sends to this HIVE: on the sensor "
                         f"run ~/tpotce/update.sh --adapt-compose or tpot customize", console.file)
            elif name in done:
                sent.add(name)
                if kind == "heartbeat":
                    say.ok(f"{name} sends to {address}.", console.file)
                else:
                    say.ok(f"{name} reaches this HIVE, update needed: tpot sensors update {name}", console.file)
            else:
                text = f"{name} is not confirmed yet: this HIVE has not heard of it since its restart"
                if kind == "refused":
                    text += ("; it shows up once it sends an event, tpot sensors list then says update needed "
                             "(events refused)")
                say.warn(text, console.file)
                by_hand.append(name)
        if by_hand:
            say.warn(f"By hand for {', '.join(by_hand)}: set TPOT_HIVE_IP={address} in ~/tpotce/.env on the sensor, "
                     f"copy {registry.cert} of this HIVE to ~/tpotce/data/hive.crt there, restart T-Pot (sudo "
                     f"systemctl restart tpot), then here for each: tpot sensors set NAME --hive-address {address}",
                     console.file)
        if renew:
            reached = [s.name for s in others if s.name not in cert_failed]
            if reached:
                say.ok(f"{', '.join(reached)} {'has' if len(reached) == 1 else 'have'} the new certificate.",
                       console.file)
            missed = [s.name for s in registry.sensors() if s.access and s.name not in names
                      and (s.name in cert_failed | ssh_failed | unchecked or not (s.host and s.ssh_user))]
            if missed:
                say.warn(f"By hand for {', '.join(missed)}: copy {registry.cert} of this HIVE to ~/tpotce/data/hive.crt "
                         f"on the sensor, then restart T-Pot there (sudo systemctl restart tpot).", console.file)
            for name in sorted(held):
                say.warn(f"{name} gets the new certificate once the update or migration there is done: tpot sensors "
                         f"cert --distribute {name}", console.file)
        back = {}
        for sensor in sorted(targets, key=lambda s: s.name):
            before = probes[sensor.name].hive_ip
            if after.get(sensor.name) == address and before and before != address:
                back.setdefault(before, []).append(sensor.name)
        for before, moved in back.items():
            say.info(f"Back to the old address: tpot sensors hive-address {before} {' '.join(moved)}", console.file)
        if interrupted:
            raise interrupted
        return 0 if sent == names and not cert_failed and not unchecked and not registry_errors else 1


def sensor_skip_hint(sensor) -> str:
    """Why a registered sensor cannot be reached from here, "" when it can (access, host and user known)."""
    # sensors set adds where a sensor is, never its access
    if not sensor.access:
        return (f"{sensor.name} is skipped, it has no access to this HIVE: tpot sensors import takes its line of "
                f"lswebpasswd over where T-Pot keeps one, else tpot sensors add deploys it again")
    if not (sensor.host and sensor.ssh_user):
        return f"{sensor.name} is skipped, add where it is: tpot sensors set {sensor.name} --host ... --ssh-user ..."
    return ""


def copy_certificate(sensors, become_pass: bool) -> list:
    """sensor_cert.yml for `sensors`; the ones it did not reach."""
    from tpotctl import sensors as tsensors
    return play_sensors(sensors, lambda inventory: tsensors.distribute_command(inventory, become_pass),
                        "sensor_cert.retry")


def play_sensors(sensors, command, retry: str) -> list:
    """The play command(inventory) over `sensors`; the ones it did not reach. Ansible names the hosts that
    failed or were unreachable in its retry file `retry` (the inventory names are sensor names); a failed run
    without one, or with none of them, counts for all. A Ctrl+C that ends the play goes on to the caller."""
    import shutil
    import tempfile
    from tpotctl import sensors as tsensors
    folder = tempfile.mkdtemp(prefix="tpot-sensors-")
    try:
        env = dict(os.environ, ANSIBLE_RETRY_FILES_ENABLED="True", ANSIBLE_RETRY_FILES_SAVE_PATH=folder)
        with tempfile_inventory(tsensors.inventory_text(sensors)) as inventory:
            if call(command(inventory), cwd=REPO_DIR, env=env) == 0:
                return []
        try:
            with open(os.path.join(folder, retry), encoding="utf-8", errors="replace") as handle:
                names = set(handle.read().split())
        except OSError:
            names = set()
        return [s for s in sensors if s.name in names] or list(sensors)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class tempfile_inventory:
    def __init__(self, text: str):
        self.text = text

    def __enter__(self) -> str:
        import tempfile
        handle, self.path = tempfile.mkstemp(prefix="tpot-sensors-", suffix=".ini")
        with os.fdopen(handle, "w") as out:
            out.write(self.text)
        return self.path

    def __exit__(self, *_exc) -> None:
        os.unlink(self.path)


def run_sensor_add(args, registry, console) -> int:
    from rich.text import Text
    from tpotctl import sensors as tsensors
    # before anything is asked: the access of the new sensor could not be written
    registry.check_writable()
    interactive = sys.stdin.isatty()
    host = tsensors.check_address(args.host or ask_for("IP or name of the sensor: ", "--host"))
    user = tsensors.check_user(args.ssh_user or ask_for("User T-Pot was installed with on the sensor: ",
                                                        "--ssh-user"))
    hive = args.hive_address
    if not hive:
        # none for an SSH alias (sensor_1) without a name this HIVE resolves
        proposal = tsensors.default_hive_address(host)
        question = "IPv4 or name the sensor reaches this HIVE on"
        if interactive:
            hive = ask(f"{question}{f' [{proposal}]' if proposal else ''}: ") or proposal
        else:
            hive = proposal
        if not hive:
            # 2 only when it cannot ask; an empty answer is a wrong value like one for --host (1)
            why = "nothing given" if interactive else "no terminal to ask for it"
            fail(f"no address of this HIVE for the sensor ({why}, none found on the way to {host}), "
                 f"give it with --hive-address", 1 if interactive else 2)
    hive = tsensors.check_hive_address(hive)

    port = tsensors.check_port(args.ssh_port)
    # 1. SSH with a key, on the port T-Pot moves sshd to
    state = tsensors.check_ssh(host, user, port=port)
    if state == "key":
        if not tsensors.has_ssh_key():
            if not confirm("There is no SSH key on this HIVE. Create one?", args.yes):
                return 1
            call(tsensors.keygen_command())
        if not interactive:                     # ssh-copy-id asks for the password of the sensor
            error(f"no key login on {user}@{host}, run: {' '.join(tsensors.copy_id_command(host, user, port))}")
            return 2
        console.print(f"Copying the SSH key to {user}@{host}, enter the password of {user} there.")
        call(tsensors.copy_id_command(host, user, port))
        state = tsensors.check_ssh(host, user, port=port)
    if state != "ok":
        error(f"cannot log in to {user}@{host} on port {port} with a key "
              f"(is T-Pot installed there, is the address right?)")
        return 1
    say.ok(f"SSH to {user}@{host} works.", console.file)

    # 2. the sensor checks this HIVE against its certificate. A reload of nginx before the grant (step 3)
    # takes nothing of the access: nginx reads lswebpasswd per request. A certificate that cannot be read
    # ends the command (SensorsError, exit 1).
    info = tsensors.cert_info(registry.cert)
    sans = info.sans if info else []
    renewed = ""
    if not tsensors.covers(hive, sans):
        if info and not info.self_signed:
            error(f"The certificate of this HIVE is issued by {info.issuer} and does not cover {hive}; reissue "
                  f"it at that CA with this address, or give --hive-address with an address it covers "
                  f"({', '.join(sans) or 'none'}).")
            return 1
        console.print(Text(f"The certificate of this HIVE does not cover {hive}, the sensor would not trust it.",
                           style="yellow"))
        renewed = renew_certificate(registry, registry.hive_addresses() + [hive], console, args.yes, True,
                                    current=sans)
        if not renewed:
            return 1
        others = [s.name for s in registry.sensors()]
        if others:
            console.print(Text(f"Remember: {', '.join(others)} need the new certificate as well: "
                               f"tpot sensors cert --distribute", style="yellow"))

    # 3. access first, so the sensor can send as soon as it is up; taken back if the deployment fails,
    # is interrupted or breaks off in any other way. From the grant to the end a ^C only counts: it can
    # break off nothing halfway (no window between the grant and what takes it back); the playbook gets
    # it from the terminal as well and decides.
    import subprocess
    from datetime import datetime, timezone
    version, checked_at = "", ""
    try:
        version = tsensors.read_version(host, user, port)
        checked_at = datetime.now(timezone.utc).isoformat()
        if tsensors.runs_logstash(version):
            say.warn(tsensors.LOGSTASH_SENSOR, console.file)
    except tsensors.SensorsError as err:
        say.warn(f"{err}. Its version stays unknown until a heartbeat reports it.", console.file)
    name = tsensors.new_name(set(registry.records))
    password = tsensors.new_password()
    interrupts: List[int] = []
    with bootstrap.sigint_to(lambda signum, _frame: interrupts.append(signum)):
        note = registry.grant(name, password)
        code = None
        try:
            if not interrupts:
                console.print(f"Deploying {name} to {host}, this reboots the sensor.")
                proc = subprocess.Popen(tsensors.deploy_command(host, user, not args.no_become_pass, port=port),
                                        env=tsensors.deploy_env(tsensors.hive_user(name, password), hive),
                                        cwd=REPO_DIR)
                code = bootstrap.wait_child(proc, interrupts)
        except BaseException as err:
            take_back(registry, name)
            if not isinstance(err, OSError):
                raise
            error(f"the sensor could not be added ({err}), the access for {name} is taken back")
            return 1
        if code != 0:
            take_back(registry, name)
            if interrupts:
                sys.stderr.write("\n")
                error(f"the deployment was interrupted, the access for {name} is taken back")
                raise bootstrap.Interrupted
            error(f"the deployment failed (see data/deploy_sensor.log), the access for {name} is taken back")
            return 1
        # deployed, it sends already: a failure to note it costs its details, not its access
        try:
            registry.record(tsensors.Sensor(name=name, host=host, ssh_user=user, ssh_port=port, hive_address=hive,
                                            added=time.strftime("%Y-%m-%d %H:%M"),
                                            version=version, version_checked_at=checked_at, source="deployed"))
        except Exception as err:            # noqa: BLE001 - the sensor works, say what is missing
            say.warn(f"{name} could not be noted ({err}), its access stays. Add where it is with: "
                     f"tpot sensors set {name} --host {host} --ssh-user {user} --ssh-port {port} "
                     f"--hive-address {hive}", console.file)
    # lswebpasswd could not be written in place, nginx refuses it until a restart
    if "restart" in note:
        say.warn(f"{name} is deployed to {host}. nginx takes its access from the next start of T-Pot on "
                 f"(tpot restart), it sends to {hive} after that.", console.file)
    # nginx was not running: the renewed certificate counts from its next start
    elif renewed and renewed != "reloaded":
        say.warn(f"{name} is deployed to {host}, it sends to {hive} from the next start of T-Pot on "
                 f"(tpot restart).", console.file)
    else:
        say.ok(f"{name} is deployed to {host} and sends to {hive}.", console.file)
    console.print(Text(f"Its password, shown only now: {password}", style=f"bold {MAGENTA}"))
    console.print("The sensor has it already, keep it only if you want to set the sensor up again by hand.")
    return 0


def take_back(registry, name: str) -> None:
    """registry.revoke(name) that a second Ctrl+C cannot break off, so no access of a sensor stays open."""
    import signal
    try:
        previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    except ValueError:              # not the main thread: nothing to hold off there
        registry.revoke(name)
        return
    try:
        registry.revoke(name)
    finally:
        signal.signal(signal.SIGINT, signal.default_int_handler if previous is None else previous)


def run_edition(args) -> int:
    from tpotctl import editions, glyphs
    if args.edition_command in (None, "list"):
        from rich import box
        from rich.table import Table
        name, base = editions.current()
        table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MAGENTA}", pad_edge=False)
        for column in ("", "Edition", "Key", "Role", "RAM", "Disk", "Description"):
            table.add_column(column, no_wrap=column != "Description")
        for choice in editions.available():
            here = choice.key == name.lower()
            table.add_row(glyphs.g("on") if here else "", choice.title, choice.key, choice.role,
                          f"{choice.ram} GB", f"{choice.disk} GB", choice.description,
                          style=f"bold {MAGENTA}" if here else "")
        console = _console()
        console.print(table)
        console.print(f"In use: {name}{' from ' + base if base else ''}. Switch with: tpot edition set EDITION")
        return 0
    ops.require_config_current()
    if not args.yes and not sys.stdin.isatty():
        error("add --yes to switch the edition without a terminal")
        return 2
    from tpotctl import users as tusers
    try:
        users_ok = any(user.ok for user in tusers.load().users())
    except (tusers.UsersError, OSError):
        users_ok = False
    try:
        plan = editions.plan(args.key, users_ok=users_ok)
        editions.print_plan(plan)
        if plan.needs_web_user and not args.web_user:
            error("a HIVE needs a web user, add one with --web-user NAME (and --password-stdin)")
            return 1
        password = ""
        if plan.needs_web_user:
            tusers.check_name(args.web_user)
            if args.password_file:
                with open(args.password_file, encoding="utf-8") as handle:
                    password = handle.readline().rstrip("\n")
            else:
                password = read_password(args)
        question = f"Switch to the {plan.target.title} edition? T-Pot stops meanwhile." if ops.linux_host() else \
            f"Switch to the {plan.target.title} edition? Only the compose file and .env change, this is no T-Pot host."
        if not confirm(question, args.yes):
            return 1
        # a SENSOR does not serve nginxpasswd: what it holds is kept in nginxpasswd.lost, as tpotinit does
        add_user = (lambda: tusers.load().add(args.web_user, password, keep=True)) if plan.needs_web_user else None
        editions.switch(plan, become_file=args.become_file, add_user=add_user)
    except (editions.EditionError, tusers.UsersError, OSError) as err:
        error(str(err))
        return 1
    return 0


def run_llm(args) -> int:
    from tpotctl import llm, settings as tsettings
    current = tsettings.load()
    values, schema = current.values, current.schema
    if args.llm_command is None:
        for service, (title, _model) in llm.SERVICES.items():
            found = llm.service_settings(service, values, schema)
            where = "in your edition" if service in current.services else "not in your edition"
            say.info(f"{title} ({where}): {found['provider']}, model {found['model'] or '(none)'}, "
                     f"{found['url'] or 'the default endpoint of the provider'}")
        say.hint("tpot llm detect | models SERVICE | test SERVICE, or the LLM page of the T-Pot Manager")
        return 0
    if args.llm_command == "detect":
        if args.scan and not args.yes and not sys.stdin.isatty():
            error("add --yes to scan without a terminal")
            return 2
        found = llm.discover(values)
        if args.scan:
            address = llm.scan_network()
            targets = llm.scan_targets(address) if address else []
            if not targets:
                error("this host has no IPv4 network to scan")
                return 1
            if not confirm(f"Connect to all {len(targets)} addresses around {address} on port 11434? On a "
                           f"honeypot that can look like an attack to the IDS of your network.", args.yes):
                return 1
            known = {hit.url for hit in found}
            found += [hit for hit in llm.scan(targets) if hit.url not in known]
        if not found:
            say.warn("No Ollama answers on port 11434 in the usual places.")
            return 1
        for hit in found:
            line = f"{hit.url}  Ollama {hit.version}, {hit.models} model{'s' if hit.models != 1 else ''}"
            (say.ok if hit.reachable_from_docker else say.warn)(line)
            if hit.note:
                say.hint(hit.note)
        say.hint("Set it with: tpot env set GALAH_LLM_SERVER_URL=<url> BEELZEBUB_LLM_HOST=<url>/api/chat")
        return 0
    found = llm.service_settings(args.service, values, schema)
    if args.llm_command == "models":
        try:
            for name in llm.list_models(found["provider"], found["url"], found["api_key"]):
                print(name)
        except llm.LLMError as err:
            error(str(err))
            return 1
        return 0
    result = llm.test(found["provider"], found["url"], found["model"], found["api_key"])
    if not result.ok:
        error(result.problem)
        return 1
    say.ok(f"{found['model']} answered in {result.seconds:.1f} s: {result.answer}")
    say.hint("Asked from this host; the honeypot asks from its container.")
    return 0


CHECKS = os.path.join(REPO_DIR, "docker", "tpotinit", "dist", "bin")
HPTEST = os.path.join(CHECKS, "hptest.sh")
PIPELINE = os.path.join(CHECKS, "attackmap_pipeline_test.sh")


def check_options(args):
    """The options of tpot check honeypots / pipeline for tpotctl.checks.run."""
    from tpotctl.checks import run as trun
    only = [name.strip() for name in (args.only or "").split(",") if name.strip()]
    if args.timeout <= 0:
        fail("--timeout takes seconds above 0", 2)
    if args.become_file and not os.access(args.become_file, os.R_OK):
        fail(f"cannot read the sudo password from {args.become_file}")
    return trun.Options(only=only, geo=not getattr(args, "no_geo", False),
                        geo_only=args.check_command == "pipeline", keep=args.keep,
                        become_file=os.path.abspath(args.become_file) if args.become_file else "",
                        timeout=args.timeout, dry_run=args.dry_run)


NOTE_MIN_WIDTH = 18     # the note column of the check table: room for words, never 4-character pieces


def check_table(report, ascii_only: bool = False):
    """The stages per honeypot of a check, one row each, the glyphs coloured by their state."""
    from rich import box
    from rich.table import Table
    from rich.text import Text
    from tpotctl.checks import stages as tstages
    colours = {tstages.OK: "green", tstages.FAILED: "red", tstages.NOT_APPLICABLE: "bright_black",
               tstages.NOT_REACHED: "bright_black"}
    shown = tstages.SENSOR_STAGES if report.tpot_type == "SENSOR" else tstages.STAGES
    # 80 columns: the columns are one space apart (the separator of the box, no padding), the note
    # keeps room for whole words and wraps by them
    table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MAGENTA}", pad_edge=False, padding=(0, 0),
                  caption=" ".join(f"{tstages.SHORT_TITLES[name]}: {tstages.TITLES[name]}." for name in shown
                                   if tstages.SHORT_TITLES[name] != tstages.TITLES[name]),
                  caption_justify="left")
    table.add_column("Honeypot", no_wrap=True, overflow="ellipsis")
    for name in shown:
        table.add_column(tstages.SHORT_TITLES[name], justify="center", no_wrap=True)
    table.add_column("Note", overflow="fold", ratio=1, min_width=NOTE_MIN_WIDTH)
    for row in report.rows:
        cells = [Text(row.name)]
        for name in shown:
            state = row.state(name)
            cells.append(Text(tstages.glyph(state, ascii_only), style=colours[state]))
        failed = [f"{tstages.TITLES[name]}: {row.stages[name].detail}" for name in shown
                  if row.state(name) == tstages.FAILED and row.stages[name].detail]
        note = failed[0] if failed else (row.stages["port"].detail if row.external else "")
        # a note that is cut says so
        cells.append(Text(note if len(note) <= 160 else note[:159] + "…", style="red" if failed else "bright_black"))
        table.add_row(*cells)
    return table


PIPELINE_ON_A_SENSOR = "The pipeline test runs on the HIVE (Elasticsearch and the Attack Map are there)."
CLEANUP_QUESTION = ("Earlier checks could not remove their test events ({runs}). Remove them from Elasticsearch "
                    "now? Only the check's own events go: its token, a test IP with its marker port (or with its "
                    "type alone for the honeypots that log no source port), the probe source with a source port "
                    "of the probe, in the window of that check.")


def runs_text(count: int) -> str:
    return f"{count} run{'s' if count != 1 else ''}"


def run_check_cleanup(args) -> int:
    """tpot check cleanup: the cleanups of earlier checks that did not run through."""
    ops.require_linux_host("check cleanup")
    if not args.dry_run:
        ops.require_config_current()
    from tpotctl import system
    from tpotctl.checks import CheckError, run as trun
    from tpotctl.checks.ewshold import EwsHold, LockBusy
    from tpotctl.checks.inventory import inventory
    env = ops.env_values()
    # the lock of the checks first: the pending file of a check that runs is its own
    lock = EwsHold(system.data_path(env, REPO_DIR), [], log=lambda kind, text: None, settle=0)
    try:
        lock.__enter__()
    except LockBusy:
        say.info("A check is running: its test events are its own, nothing to do now.")
        return 0
    except CheckError as err:
        error(f"The lock of the checks cannot be taken: {err}")
        return 1
    try:
        return pending_cleanups(args, trun.read_pending(types=sorted({h.logstash_type for h in inventory(REPO_DIR, env)
                                                                      if h.logstash_type})))
    except CheckError as err:
        error(str(err))
        return 1
    finally:
        lock.__exit__(None, None, None)


def pending_cleanups(args, pending) -> int:
    """tpot check cleanup under the lock of the checks: (found, refused) of run.read_pending."""
    import json as tjson
    from tpotctl.checks import run as trun, stages as tstages
    found, broken = pending
    for problem in broken:
        say.warn(f"A pending cleanup is refused and stays, nothing of it is deleted: {problem} (remove the file "
                 f"once you have looked at it)")
    if not found:
        if broken:
            error(f"No pending cleanup can run: {len(broken)} file(s) refused.")
            return 1
        say.ok("No earlier check left test events behind.")
        return 0
    if args.dry_run:
        for pending in found:
            body = tstages.cleanup_query(pending.started, pending.end, pending.own, pending.with_token)
            print(f"{pending.run_id}: {tstages.iso(pending.started)} to {tstages.iso(pending.end)}: "
                  f"POST logstash-*/_delete_by_query {tjson.dumps(body)}")
        say.info("Nothing was removed (--dry-run).")
        return 0
    text = CLEANUP_QUESTION.format(runs=runs_text(len(found)))
    if not args.yes and not sys.stdin.isatty():
        error(f"{text} Add --yes to remove them without a terminal.")
        return 2
    if not args.yes:
        say.info(text)
        if not confirm("Remove them now?", False):
            say.info("Nothing was removed.")
            return 1
    elastic = trun.Elastic()
    rc = 1 if broken else 0
    for pending in found:
        try:
            deleted, left, sourceless = trun.run_pending(pending, elastic, say.warn)
        except trun.ElasticError as err:
            error(f"Check {pending.run_id}: the test events stay for now: {err}")
            rc = 1
            continue
        say.ok(f"Check {pending.run_id}: {deleted} test events removed"
               + (f"; {trun.left_text(left, sourceless, tstages.sourceless_types(pending.own))}." if left else "."))
    return rc


def run_check(args) -> int:
    if args.check_command is None:
        build_parser().parse_args(["check", "-h"])
        return 2
    if args.check_command == "cleanup":
        return run_check_cleanup(args)
    ops.require_linux_host(f"check {args.check_command}")
    from tpotctl import prefs
    from tpotctl.checks import CheckError, run as trun
    options = check_options(args)
    if not options.dry_run:
        ops.require_config_current()
    try:
        check = trun.Check(options)
        if options.geo_only and check.sensor:
            error(PIPELINE_ON_A_SENSOR)
            return trun.EXIT_CANNOT_ASK
        if options.dry_run:
            for line in check.plan():
                print(line)
            return 0
        text = trun.question(options, check.sensor)
        if not args.yes and not sys.stdin.isatty():
            error(f"{text} Add --yes to start the check without a terminal.")
            return trun.EXIT_CANNOT_ASK
        if not args.yes:
            say.info(text)
            if not confirm("Start the check?", False):
                say.info("Nothing was checked.")
                return 1
        report = check.run()
    except trun.UsageError as err:
        error(str(err))
        return 2
    except CheckError as err:
        error(str(err))
        return 1
    try:
        check_summary(report, prefs.load().icons == "ascii")
        sys.stdout.flush()
    except (OSError, ValueError, SystemExit):
        # stdout closed (Rich ends with SystemExit(1) on a broken pipe): the result is in last.json
        # and last.log, the exit code stays the one of the run
        quiet_stdout()
    return report.exit_code


def quiet_stdout() -> None:
    """A closed stdout must not change the exit code: CPython's last flush of it would fail (120),
    so what is left goes to /dev/null."""
    try:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    except OSError:
        pass


def check_summary(report, ascii_only: bool) -> None:
    if report.result == "error":
        error(report.error)
        return
    _console().print(check_table(report, ascii_only))
    if report.result == "hold failed":
        error(f"Nothing was probed: {report.error}")
    elif report.result == "cancelled":
        say.warn("The check was cancelled; the hold of ewsposter is lifted.")
    cleanup = report.cleanup
    if cleanup.get("state") == "done":
        passes = cleanup.get("passes") or []
        say.ok(f"Removed {cleanup.get('deleted', 0)} test events from Elasticsearch"
               + (f" ({' + '.join(str(n) for n in passes)} in two passes)." if len(passes) > 1 else "."))
        if cleanup.get("left"):
            from tpotctl.checks import run as trun
            left = trun.left_text(cleanup["left"], cleanup.get("left_no_source", 0),
                                  cleanup.get("left_no_source_types", []))
            say.warn(f"{left}; "
                     f"Kibana: {cleanup.get('left_kibana', '')}")
    elif cleanup.get("state") == "failed":
        error(f"The test events are still in Elasticsearch: {cleanup.get('detail')}")
    if report.kibana:
        say.hint(f"Kibana: {report.kibana}")
    if report.written:
        say.hint(f"Result: {report.written}")
    if report.exit_code == 0:
        say.ok("Every stage of every honeypot is ok.")
    elif report.exit_code == 1:
        say.error(f"{len(report.failed)} honeypot(s) with a failed stage: "
                  f"{', '.join(row.name for row in report.failed) or 'the cleanup'}.")


def run_attackers(args) -> int:
    from tpotctl import events
    found = events.top_sources(hours=args.hours, size=args.count)
    if found.problem:
        error(found.problem)
        return 1
    if args.plain:
        for source in found.sources:
            print(source.ip)
        return 0
    from rich import box
    from rich.table import Table
    table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MAGENTA}", pad_edge=False,
                  title=f"Attackers of the last {args.hours} hours", title_justify="left")
    for column in ("Source IP", "Attacks", "Country", "Reputation"):
        table.add_column(column, justify="right" if column == "Attacks" else "left")
    for source in found.sources:
        table.add_row(source.ip, f"{source.count:,}".replace(",", " "), source.country, source.reputation)
    _console().print(table)
    return 0


def envschema_sections():
    from tpotctl import envschema
    return envschema.SECTIONS


def error(text: str) -> None:
    say.error(text)


def fail(text: str, code: int = 1) -> None:
    """The end of a command that cannot go on: exit code 1, 2 if it would have to ask without a terminal."""
    say.error(text)
    raise SystemExit(code)


# ---------------------------------------------------------------------------
# dispatch
# ---------------------------------------------------------------------------

def run_script(name: str, args: List[str]) -> int:
    """update.sh and restore.sh run git relative to the working directory."""
    command = ops.script_command(name, args)
    os.chdir(REPO_DIR)
    os.execv(command[0], command)
    return 0    # not reached


def run_customizer(args: List[str]) -> int:
    if "--setup" not in args and "--dry-run" not in args:
        ops.require_config_current()
    os.execv(sys.executable, [sys.executable, CUSTOMIZER] + list(args))
    return 0    # not reached


def run_install(classic: bool, *, sudo_nopasswd: bool = False, become_file: str = "",
                user_password_file: str = "") -> int:
    from tpotctl import installer
    if not sys.platform.startswith("linux"):
        raise ops.OpsError("tpot install installs T-Pot on Debian 13 (Raspberry Pi OS for T-Pot Mobile), see the README")
    if installer.installed():
        raise ops.OpsError("T-Pot is installed on this host already, update it with: tpot update")
    if classic:
        command = [installer.INSTALL_SH, "-n"]
        if sudo_nopasswd:
            command += ["--sudo-nopasswd"]
        if become_file:
            command += ["-B", become_file]
        if user_password_file:
            command += ["--user-password-file", user_password_file]
        os.execv(installer.INSTALL_SH, command)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        error("the assistant needs a terminal, install without questions with: install.sh -s -t ...")
        return 2
    from tpotctl.screens.install import run_install as assistant
    from tpotctl.sudo_mode import SudoError
    try:
        return assistant(sudo_nopasswd=sudo_nopasswd, become_file=become_file,
                         user_password_file=user_password_file)
    except SudoError as err:
        raise ops.OpsError(str(err)) from err


def run_service(action: str) -> int:
    ops.require_linux_host(action)
    if action == "stop":
        return call(ops.service_command(action))

    def check_hold() -> int:
        from tpotctl import sensor_probe
        hold = ops.migration_hold(ops.installation())
        if hold == "unknown":
            return call(ops.script_command("update.sh", ["--check-migration-hold"]))
        if hold:
            error(ops.MIGRATION_START_HELD.format(guard=sensor_probe.HOLD) + "\n" + "\n".join(ops.MIGRATION_HINTS))
            return 1
        return 0

    code = check_hold()
    if code:
        return code
    code = call(ops.service_command(action))
    if code:
        return code
    code = check_hold()
    if code:
        return code
    problem = ops.service_start_problem()
    if problem:
        error(problem)
        return 1
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        error("do not run tpot as root, it calls sudo itself where needed")
        return 2
    try:
        return dispatch(argv)
    except KeyboardInterrupt as interrupt:      # Ctrl+C at a question or during a child
        return bootstrap.cancelled(interrupt)


def dispatch(argv: List[str]) -> int:
    args = None
    try:
        if argv and argv[0] == "migrate":
            from tpotctl import migration_cli
            return migration_cli.main(argv[1:])
        if argv and argv[0] in PASSTHROUGH:
            ops.require_linux_host(argv[0])
            return run_script(PASSTHROUGH[argv[0]], argv[1:])
        if argv and argv[0] == "customize":
            return run_customizer(argv[1:])
        args = build_parser().parse_args(argv)
        if args.command is None:
            if not (sys.stdin.isatty() and sys.stdout.isatty()):
                build_parser().print_help()
                return 2
            from tpotctl.app import run_app
            return run_app()
        if args.command == "setup":
            python = bootstrap.setup_venv(force=args.force, wheels=args.wheels)
            say.ok(f"The Python packages of the T-Pot Manager are ready ({os.path.dirname(os.path.dirname(python))}).")
            return 0
        if args.command == "env":
            from tpotctl import settings as tsettings
            try:
                return run_env(args)
            except tsettings.SettingsError as err:
                error(str(err))
                return 1
        if args.command == "elastic":
            from tpotctl import elastic as telastic, settings as tsettings
            try:
                return run_elastic(args)
            except (telastic.ElasticError, tsettings.SettingsError) as err:
                error(str(err))
                return 1
        if args.command == "users":
            from tpotctl import users as tusers
            try:
                return run_users(args)
            except tusers.UsersError as err:
                error(str(err))
                return 1
        if args.command == "sensors":
            from tpotctl import fleet as tfleet, sensors as tsensors
            try:
                return run_sensors(args)
            except tsensors.SensorsRoleError as err:
                error(str(err))
                return 3
            except (tsensors.SensorsError, tfleet.FleetError) as err:
                error(str(err))
                return 1
        if args.command == "sudo":
            return run_sudo(args)
        if args.command == "edition":
            return run_edition(args)
        if args.command == "check":
            return run_check(args)
        if args.command == "attackers":
            return run_attackers(args)
        if args.command == "llm":
            from tpotctl import settings as tsettings
            try:
                return run_llm(args)
            except tsettings.SettingsError as err:
                error(str(err))
                return 1
        if args.command == "install":
            return run_install(args.classic, sudo_nopasswd=args.sudo_nopasswd,
                               become_file=args.become_file, user_password_file=args.user_password_file)
        if args.command == "uninstall":
            ops.require_linux_host("uninstall")
            if not (sys.stdin.isatty() and sys.stdout.isatty()):
                error("tpot uninstall asks first and needs a terminal, without questions: uninstall.sh -y")
                return 2
            from tpotctl.screens.uninstall import run_uninstall
            return run_uninstall(keep_sudo_rule=args.keep_sudo_rule)
        if args.command in ("start", "stop", "restart"):
            return run_service(args.command)
        ops.require_linux_host(args.command)
        if args.command == "status":
            return print_status()
        if args.command == "ps":
            return print_ps(args.watch)
        if args.command == "images":
            return print_images()
    except (ops.OpsError, bootstrap.BootstrapError, SudoError) as err:
        error(str(err))
        if isinstance(err, ops.OpsError) and args is not None and args.command == "sensors" \
                and args.sensors_command == "update":
            return 3
        return 1
    return 2
