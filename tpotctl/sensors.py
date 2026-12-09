"""Sensors of a HIVE: who may send, where they are, when they were last seen.

Access is LS_WEB_USER in .env (base64 of name:htpasswd hash per sensor), from which
tpotinit builds data/nginx/conf/lswebpasswd for the ingest on 64294. The sensor
sends with TPOT_HIVE_USER (base64 of name:password, the basic auth of the http output of Fluent Bit,
docker/fluentbit/dist/fluent-bit.yaml; Logstash sent it on a SENSOR before SHIPPER_SINCE) and checks
the HIVE against its copy of data/nginx/cert/nginx.crt (data/hive.crt).

The registry data/sensors.json only holds what the HIVE cannot know otherwise
(address, SSH user, when, which version) and no secrets. It is built from
LS_WEB_USER where it is missing (installations before tpot, a lost file), so the
sensors of 24.04.1 come along. nginx hands the sensor user to Logstash, which puts
it into t-pot_sensor of every event (lsweb.conf, Logstash 20-sensors.conf), that is how the
status ties events to sensors.

A sensor of lswebpasswd that LS_WEB_USER does not name is kept by tpotinit in
lswebpasswd.lost when it writes the file anew; take_over() (tpot sensors import) gives it
its access back. A change of the access refuses while the live file holds sensors
LS_WEB_USER does not name, as users.Store does for nginxpasswd.

The deployment itself stays installer/install/deploy.yml, run over SSH.
"""

import base64
import http.client
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import string
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta, timezone
from stat import S_ISREG
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Tuple

from tpotctl import nginx_passwd, users
from tpotctl.bootstrap import REPO_DIR
from tpotctl.envfile import EnvError, EnvFile

SSH_PORT = 64295
ES_URL = "http://127.0.0.1:64298"
HEARTBEAT_TIMEOUT = 180
REFUSED_WINDOW = 900        # seconds a refusal of the old format counts after its receipt
SENSOR_NAME = re.compile(r"[A-Za-z0-9_.-]{1,512}")
VERSION_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,127}")
# the first release whose SENSORs send with Fluent Bit; the HIVE refuses the events of an older one (Logstash)
SHIPPER_SINCE = "24.04.2"
LOGSTASH_SENSOR = "This SENSOR runs Logstash: the HIVE refuses its events until it is updated (tpot sensors update)."
COLUMNS = ("Sensor", "Host", "Version", "Heartbeat", "Last event", "State")
WORDS = (os.path.join("installer", "install", "a.txt"), os.path.join("installer", "install", "n.txt"))
# the same as tpotinit uses for the first certificate (entrypoint.sh)
CERT_SUBJECT = "/C=AU/ST=Some-State/O=Internet Widgits Pty Ltd"


class SensorsError(Exception):
    """Something that is not done to the sensors."""


class SensorsRoleError(SensorsError):
    """A HIVE-only sensor operation was requested on another T-Pot role."""


@dataclass
class Sensor:
    name: str
    host: str = ""             # address the HIVE reaches it on (SSH)
    ssh_user: str = ""
    ssh_port: int = SSH_PORT   # T-Pot moves sshd there, other ports i.e. behind NAT
    hive_address: str = ""     # address the sensor reaches the HIVE on
    added: str = ""
    version: str = ""
    hostname: str = ""         # t-pot_hostname of its events
    source: str = "migrated"   # deployed | migrated | imported (from lswebpasswd / lswebpasswd.lost)
    access: bool = True        # has an entry in LS_WEB_USER
    version_checked_at: str = ""


@dataclass
class Seen:
    last: str = ""
    hostname: str = ""
    ip_ext: str = ""
    ip_int: str = ""


@dataclass
class Heartbeat:
    received_at: float
    version: str = ""
    started_at: str = ""
    sensor_at: str = ""
    hostname: str = ""
    ip_ext: str = ""
    ip_int: str = ""
    sequence: int = 0


@dataclass
class Probe:
    """What tpotctl/sensor_probe.py reads on a SENSOR (probe_sensor)."""
    version: str
    os_id: str
    hold: bool               # a migration holds T-Pot stopped there
    update_locked: bool      # update.sh runs there
    hive_ip: Optional[str]   # its TPOT_HIVE_IP, None without the line
    services: List[str]      # of its compose file in use
    role: Optional[str]      # its TPOT_TYPE, None without the line


@dataclass
class Status:
    sensors: Dict[str, Seen] = field(default_factory=dict)
    unlinked: Dict[str, Seen] = field(default_factory=dict)   # hostnames of events without t-pot_sensor
    problem: str = ""
    heartbeats: Dict[str, Heartbeat] = field(default_factory=dict)
    refused: Dict[str, float] = field(default_factory=dict)    # HIVE receipt of the last refused old-format event


@dataclass(frozen=True)
class Observation:
    host: str
    version: str
    cached: bool
    checked_at: str
    behind: bool
    heartbeat: Optional[Heartbeat]
    last_event: str
    state: str


def observe(sensor: Sensor, status: Status, hive_version: str, *, takeable: bool = False,
            now: Optional[float] = None) -> Observation:
    heartbeat = status.heartbeats.get(sensor.name)
    seen = status.sensors.get(sensor.name, Seen())
    version = heartbeat.version if heartbeat else sensor.version
    checked_at = "" if heartbeat else sensor.version_checked_at
    # Old registries cached the HIVE's version, not a version read from the sensor.
    verified = heartbeat is not None or bool(checked_at)
    behind = bool(verified and version and hive_version and version != hive_version)
    now = time.time() if now is None else now
    refused_at = status.refused.get(sensor.name)
    if takeable:
        state = "to take over"
    elif not sensor.access:
        state = "no access"
    elif (refused_at is not None and (heartbeat is None or refused_at > heartbeat.received_at)
          and now - refused_at < REFUSED_WINDOW):
        state, behind = "refused", True
    elif heartbeat is None:
        state = "unknown"
    else:
        state = "online" if now - heartbeat.received_at < HEARTBEAT_TIMEOUT else "offline"
    host = sensor.host or (heartbeat.hostname if heartbeat else "") or seen.hostname or sensor.hostname
    return Observation(host, version, heartbeat is None, checked_at, behind, heartbeat, seen.last, state)


def observations(registry: "Registry", status: Status, found=(),
                 now: Optional[float] = None) -> Iterator[Tuple[Sensor, str, Observation]]:
    takeable = {entry.name: entry for entry in found}
    all_sensors = registry.sensors() + [
        Sensor(entry.name, source=entry.source, access=False) for entry in found if entry.name not in registry.records]
    now = time.time() if now is None else now
    for sensor in all_sensors:
        label = sensor.name + ("" if sensor.source == "deployed" else f" ({sensor.source})")
        yield sensor, label, observe(sensor, status, registry.env.get("TPOT_VERSION") or "",
                                     takeable=not sensor.access and sensor.name in takeable, now=now)


def _time_text(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def table_rows(observed: Iterable[Tuple[Sensor, str, Observation]]):
    from rich.text import Text
    from tpotctl import glyphs, theme
    styles = {"online": ("running", "ok"), "offline": ("stopped", "error"), "unknown": ("warn", "warn"),
              "no access": ("fail", "error"), "to take over": ("warn", "warn"), "refused": ("warn", "warn")}
    texts = {"refused": "update needed (events refused)"}
    for sensor, label, item in observed:
        version = item.version or "unknown"
        if item.version and item.cached:
            version += f" (checked {item.checked_at[:10]})" if item.checked_at else " (not checked)"
        if item.behind:
            version += " (behind)"
        version = Text(version, style=theme.color("warn") if item.behind or not item.version else "")
        heartbeat = _time_text(item.heartbeat.received_at) if item.heartbeat else "-"
        icon, color = styles[item.state]
        state = texts.get(item.state, item.state)
        if item.state == "offline" and item.heartbeat is not None:
            state += " since " + _time_text(item.heartbeat.received_at + HEARTBEAT_TIMEOUT)
        yield sensor.name, (label, item.host or "-", version, heartbeat,
                            _time_text(_timestamp(item.last_event)) if item.last_event else "-",
                            Text(f"{glyphs.g(icon)} {state}", style=theme.color(color)))


# ---------------------------------------------------------------------------
# credentials
# ---------------------------------------------------------------------------

def _words(path: str) -> List[str]:
    with open(path, encoding="utf-8") as handle:
        return [w for w in (line.strip() for line in handle) if re.match(r"^[a-z]+$", w)]


def new_name(existing, repo_dir: str = REPO_DIR) -> str:
    adjectives, nouns = (_words(os.path.join(repo_dir, path)) for path in WORDS)
    for _attempt in range(100):
        name = f"sensor-{secrets.choice(adjectives)}-{secrets.choice(nouns)}"
        if name not in existing:
            return name
    raise SensorsError("no free sensor name found")


def new_password(length: int = 32) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def hive_user(name: str, password: str) -> str:
    """TPOT_HIVE_USER of the sensor: base64 of name:password, the basic auth of Fluent Bit's http output."""
    return base64.b64encode(f"{name}:{password}".encode()).decode()


def _ip(address: str):
    """The IP address, None for anything else; a zone (fe80::1%eth0) is no address of another host."""
    if "%" in address:
        return None
    try:
        return ipaddress.ip_address(address)
    except ValueError:
        return None


def _host_name(address: str, extra: str = "") -> bool:
    """Labels of letters, digits, inner dashes (and extra) of 63 characters at most, 253 in all. Digits
    and dots only are a mistyped IPv4 address (999.1.1.1, 1.2.3, 123), no host name: as deploy.sh."""
    chars = "A-Za-z0-9" + extra
    label = f"[{chars}]([{chars}-]{{0,61}}[{chars}])?"
    return (1 <= len(address) <= 253 and bool(re.fullmatch(rf"({label}\.)*{label}", address))
            and not re.fullmatch(r"[0-9.]+", address))


def check_address(address: str) -> str:
    """The address of a SENSOR (ssh, Ansible): an IP or a host name, nothing that could break the commands;
    an alias of ~/.ssh/config may have an _ (sensor_1)."""
    address = (address or "").strip()
    if _ip(address) is not None or _host_name(address, "_"):
        return address
    raise SensorsError(f"'{address}' is not an IP address or a host name")


def check_hive_address(address: str) -> str:
    """The address the SENSOR reaches this HIVE on, its TPOT_HIVE_IP: an IPv4 address or a host name as
    tpotinit takes it there. No IPv6 address: Logstash sends to https://<address>:64294, without brackets
    that URL breaks (and tpotinit rejects ::ffff:192.0.2.1). A host name only works with an A record: the
    containers of the SENSOR have no IPv6 (default bridge of compose/sensor.yml) and do not read the
    /etc/hosts of the host, so an IPv6-only HIVE cannot take sensors yet."""
    address = (address or "").strip()
    found = _ip(address)
    if found is not None and found.version == 4:
        return address
    if found is not None:
        raise SensorsError(f"'{address}' is an IPv6 address, a sensor cannot send to it: give the IPv4 address "
                           f"of this HIVE or a host name with an IPv4 (A) record (an IPv6-only HIVE cannot take "
                           f"sensors yet)")
    if _host_name(address):
        return address
    raise SensorsError(f"'{address}' is not an IPv4 address or a host name of this HIVE")


def check_user(user: str) -> str:
    """A Linux user name: capitals too (useradd of Fedora, RHEL and openSUSE takes them), but not tpot."""
    # fullmatch: $ would match before a final newline, which splits the inventory line (as deploy.sh)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,31}", user or ""):
        raise SensorsError(f"'{user}' is not a user name")
    # the name the playbook gives the system user of the containers (uid 2000, /bin/false, no home):
    # ssh as that user can only end with the key refused, late and without a reason
    if user == "tpot":
        raise SensorsError("'tpot' is the system user of the T-Pot containers (uid 2000, no shell, no home), nobody "
                           "logs in as tpot: give the user T-Pot was installed with on the sensor")
    return user


# ---------------------------------------------------------------------------
# registry and access
# ---------------------------------------------------------------------------

class Registry:

    def __init__(self, repo_dir: str = REPO_DIR, hasher: Callable = users.hash_line):
        self.repo_dir = repo_dir
        self.hasher = hasher
        try:
            self.env = EnvFile(os.path.join(repo_dir, ".env"))
        except OSError as err:
            raise SensorsError(f"cannot read the .env of T-Pot: {err}")
        if (self.env.get("TPOT_TYPE") or "HIVE") != "HIVE":
            raise SensorsRoleError("sensors are managed on the HIVE")
        data = os.path.normpath(os.path.join(repo_dir, self.env.get("TPOT_DATA_PATH") or "./data"))
        self.path = os.path.join(data, "sensors.json")
        self.lswebpasswd = os.path.join(data, "nginx", "conf", "lswebpasswd")
        self.cert = os.path.join(data, "nginx", "cert", "nginx.crt")
        self.key = os.path.join(data, "nginx", "cert", "nginx.key")
        self.records: Dict[str, Sensor] = {}
        try:
            with open(self.path, encoding="utf-8") as handle:
                for item in (json.load(handle).get("sensors") or []):
                    sensor = Sensor(**{k: v for k, v in item.items() if k in Sensor.__dataclass_fields__})
                    if not isinstance(sensor.version_checked_at, str):
                        raise ValueError("version_checked_at must be text")
                    if sensor.version_checked_at:
                        _timestamp(sensor.version_checked_at)
                    self.records[sensor.name] = sensor
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError) as err:
            raise SensorsError(f"{self.path} cannot be read: {err}")
        self.migrated = self._merge()
        if self.migrated:
            self.save()

    def entries(self) -> List[users.WebUser]:
        return users.parse(self.env.get("LS_WEB_USER") or "")

    def _merge(self) -> List[str]:
        """Sensors of LS_WEB_USER the registry does not know yet (24.04.1, a lost file)."""
        names = {u.name for u in self.entries()}
        added = []
        for name in sorted(names - set(self.records)):
            self.records[name] = Sensor(name=name, source="migrated")
            added.append(name)
        for sensor in self.records.values():
            sensor.access = sensor.name in names
        return added

    def sensors(self) -> List[Sensor]:
        return sorted(self.records.values(), key=lambda s: s.name)

    def get(self, name: str) -> Sensor:
        if name not in self.records:
            raise SensorsError(f"there is no sensor {name}, see tpot sensors list")
        return self.records[name]

    def save(self) -> None:
        data = {"version": 1, "sensors": [asdict(s) for s in self.sensors()]}
        directory = os.path.dirname(self.path)
        try:
            os.makedirs(directory, exist_ok=True)
            handle, temp = tempfile.mkstemp(prefix=".sensors-", dir=directory)
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump(data, out, indent=2)
                out.write("\n")
            os.chmod(temp, 0o660)
            os.replace(temp, self.path)
        except OSError as err:
            raise SensorsError(f"cannot write {self.path}: {err}")

    # -- access ----------------------------------------------------------------

    def file_only(self) -> List[users.FileEntry]:
        """The sensors of lswebpasswd and lswebpasswd.lost that LS_WEB_USER does not name."""
        return users.file_only(self.lswebpasswd, {u.name for u in self.entries()})

    def kept_only(self) -> List[users.FileEntry]:
        """The lines of lswebpasswd and lswebpasswd.lost in a hash format T-Pot does not take."""
        return users.kept_only(self.lswebpasswd, {u.name for u in self.entries()})

    def read_problems(self) -> List[str]:
        return users.read_problems(self.lswebpasswd)

    def check_writable(self) -> None:
        """SensorsError while lswebpasswd holds sensors LS_WEB_USER does not name: a change of the
        access would drop them."""
        why = users.refusal(self.lswebpasswd, {u.name for u in self.entries()}, "sensor", "tpot sensors import")
        if why:
            raise SensorsError(why)

    def take_over(self, names) -> str:
        """Give these sensors of file_only() their access in LS_WEB_USER (and lswebpasswd) back, their
        lines leave lswebpasswd.lost; one the registry does not know is noted as imported."""
        names = list(dict.fromkeys(names))
        offered = {e.name: e for e in self.file_only()}
        missing = [n for n in names if n not in offered]
        if missing or not names:
            raise SensorsError(f"{', '.join(missing) or 'nothing'} cannot be taken over, see tpot sensors import")
        note = self._write_access([u.entry for u in self.entries()] + [offered[n].entry for n in names])
        for name in names:
            self.records.setdefault(name, Sensor(name=name, source="imported")).access = True
        self.save()
        try:
            users.drop_lost(self.lswebpasswd, names)
        except OSError as err:
            note += f" (lswebpasswd.lost keeps them: {err.strerror or err})"
        return note

    def _write_access(self, entries: List[str]) -> str:
        known = {u.name for u in self.entries()} | {u.name for u in users.parse(" ".join(entries))}
        why = users.refusal(self.lswebpasswd, known, "sensor", "tpot sensors import")
        if why:
            raise SensorsError(why)
        # the lines the rewrite drops and nobody takes over (T-Pot does not accept them) go into .lost first
        users.keep_or_refuse(self.lswebpasswd, users.foreign_lines(self.lswebpasswd, known), SensorsError)
        try:
            self.env.set("LS_WEB_USER", " ".join(entries))
            self.env.save()
        except EnvError as err:
            raise SensorsError(str(err))
        try:
            return users.write_live(self.lswebpasswd, " ".join(entries))
        except OSError:
            return "it counts from the next start of T-Pot on (tpot restart)"

    def grant(self, name: str, password: str) -> str:
        if any(u.name == name for u in self.entries()):
            raise SensorsError(f"{name} has access already")
        entry = users.encode(self.hasher(name, password, self.repo_dir))
        note = self._write_access([u.entry for u in self.entries()] + [entry])
        self.records.setdefault(name, Sensor(name=name)).access = True
        return note

    def revoke(self, name: str, forget: bool = True) -> str:
        if name not in self.records and not any(u.name == name for u in self.entries()):
            raise SensorsError(f"there is no sensor {name}")
        note = self._write_access([u.entry for u in self.entries() if u.name != name])
        if forget:
            self.records.pop(name, None)
        elif name in self.records:
            self.records[name].access = False
        self.save()
        return note

    def record(self, sensor: Sensor) -> None:
        self.records[sensor.name] = sensor
        self.save()

    def update(self, name: str, host: str = "", ssh_user: str = "", ssh_port="", hive_address: str = "") -> Sensor:
        """Where a sensor is (tpot sensors set, Edit on the Sensors page); empty values stay as they are."""
        sensor = self.get(name)
        if host:
            sensor.host = check_address(host)
        if ssh_user:
            sensor.ssh_user = check_user(ssh_user)
        if hive_address:
            sensor.hive_address = check_hive_address(hive_address)
        if ssh_port:
            sensor.ssh_port = check_port(ssh_port)
        self.record(sensor)
        return sensor

    def hive_addresses(self) -> List[str]:
        return sorted({s.hive_address for s in self.sensors() if s.hive_address})


# ---------------------------------------------------------------------------
# SSH and deployment
# ---------------------------------------------------------------------------

def check_port(port) -> int:
    if not str(port).isdigit() or not 1 <= int(port) <= 65535:
        raise SensorsError(f"'{port}' is not a port")
    return int(port)


def ssh_command(host: str, user: str, *remote: str, port: int = SSH_PORT) -> List[str]:
    return ["ssh", "-p", str(check_port(port)), "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=accept-new", f"{check_user(user)}@{check_address(host)}"] + list(remote)


def check_ssh(host: str, user: str, run: Callable = subprocess.run, port: int = SSH_PORT) -> str:
    """ok, key (reachable, but no key login) or unreachable."""
    proc = run(ssh_command(host, user, "true", port=port), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
               universal_newlines=True)
    if proc.returncode == 0:
        return "ok"
    if "Permission denied" in (proc.stderr or "") or "Too many authentication failures" in (proc.stderr or ""):
        return "key"
    return "unreachable"


def read_version(host: str, user: str, port: int = SSH_PORT, run: Callable = subprocess.run) -> str:
    try:
        proc = run(ssh_command(host, user, 'cat -- "$HOME/tpotce/version"', port=port),
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=15)
    except (OSError, UnicodeError, subprocess.TimeoutExpired) as err:
        raise SensorsError(f"the version of {host} could not be read ({err})") from err
    version = proc.stdout.strip()
    if proc.returncode or not VERSION_TAG.fullmatch(version):
        raise SensorsError(f"the version of {host} could not be read from ~/tpotce/version")
    return version


def _release(version: str) -> Tuple[int, ...]:
    match = re.match(r"\d+(?:\.\d+)*", version)
    return tuple(int(part) for part in match.group(0).split(".")) if match else ()


def runs_logstash(version: Optional[str]) -> bool:
    """A SENSOR of a release before SHIPPER_SINCE; an unknown version is no claim."""
    release = _release(version or "")
    return bool(release) and release < _release(SHIPPER_SINCE)


PROBE_TIMEOUT = 15
# what a sensor says goes into the question and the output: only what its values can be
PROBE_OS_ID = re.compile(r"[a-z0-9._-]{0,64}")
PROBE_ROLE = re.compile(r"[A-Za-z]{0,64}")
PROBE_SERVICE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
PROBE_SERVICES = 256


def _plain(text: str, size: int) -> bool:
    return len(text) <= size and all(" " <= char <= "~" for char in text)


def _probe_answer(answer) -> bool:
    if not isinstance(answer, dict) or set(answer) != {item.name for item in fields(Probe)}:
        return False
    if not (all(isinstance(answer[key], str) for key in ("version", "os_id"))
            and all(isinstance(answer[key], bool) for key in ("hold", "update_locked"))
            and all(answer[key] is None or isinstance(answer[key], str) for key in ("hive_ip", "role"))
            and isinstance(answer["services"], list) and all(isinstance(name, str) for name in answer["services"])):
        return False
    return (bool(PROBE_OS_ID.fullmatch(answer["os_id"])) and _plain(answer["version"], 128)
            and (answer["hive_ip"] is None or _plain(answer["hive_ip"], 253))
            and (answer["role"] is None or bool(PROBE_ROLE.fullmatch(answer["role"])))
            and len(answer["services"]) <= PROBE_SERVICES
            and all(PROBE_SERVICE.fullmatch(name) for name in answer["services"]))


def probe_sensor(sensor: Sensor, run: Callable = subprocess.run, *, protected: bool = False) -> Probe:
    """What the sensor says of itself: tpotctl/sensor_probe.py over SSH to python3 - on its stdin. Its last line
    is the answer (a login file of the sensor may print before it). Protected read-back runs outside the
    terminal's process group; the caller defers SIGINT while this bounded probe completes."""
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sensor_probe.py"), encoding="utf-8") as handle:
        source = handle.read()
    command = ssh_command(sensor.host, sensor.ssh_user, "python3", "-", port=sensor.ssh_port)
    try:
        proc = run(command, input=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                   timeout=PROBE_TIMEOUT, start_new_session=protected)
    except subprocess.TimeoutExpired:
        raise SensorsError(f"{sensor.name} cannot be checked (no answer within {PROBE_TIMEOUT} s)") from None
    except (OSError, UnicodeError) as err:
        raise SensorsError(f"{sensor.name} cannot be checked ({err})") from err
    if proc.returncode:
        last = (proc.stderr or "").strip().splitlines()[-1:]
        said = "".join(char for char in (last[0] if last else "") if char.isprintable()).strip()[:200]
        raise SensorsError(f"{sensor.name} cannot be checked ({said or f'exit code {proc.returncode}'})")
    lines = [line for line in (proc.stdout or "").splitlines() if line.strip()]
    try:
        answer = json.loads(lines[-1]) if lines else None
    except ValueError:
        answer = None
    if not _probe_answer(answer):
        raise SensorsError(f"{sensor.name} cannot be checked (tpotctl/sensor_probe.py gave no valid answer)")
    return Probe(**answer)


def check_kind(probe: Probe) -> str:
    """How the HIVE learns that the sensor took a new address: heartbeat (its Fluent Bit), refused (Logstash
    of a release before SHIPPER_SINCE, the HIVE records the refusal of its events), logstash (a newer release
    whose compose file still names logstash: nothing of it reaches the HIVE), none (no shipper)."""
    if "fluentbit" in probe.services:
        return "heartbeat"
    if "logstash" in probe.services:
        return "refused" if runs_logstash(probe.version) else "logstash"
    return "none"


def hive_skip_reason(probe: Probe, name: str) -> str:
    """Why tpot sensors hive-address leaves the sensor as it is, "" when it sets the new address there."""
    if not VERSION_TAG.fullmatch(probe.version):
        return f"{name}: ~/tpotce/version cannot be read, it is no T-Pot sensor of a known release"
    # a host of the registry may be a HIVE (this one): a restart there would stop its Elasticsearch
    if probe.role is None:
        return f"{name} has no TPOT_TYPE in ~/tpotce/.env, it is no T-Pot sensor, its T-Pot is not restarted"
    if probe.role != "SENSOR":
        return f"{name} is no SENSOR (TPOT_TYPE={probe.role}), its T-Pot is not restarted"
    if probe.os_id != "debian":
        return (f"{name} runs on {probe.os_id or 'an unknown system'}: T-Pot supports only Debian, move it to a "
                f"fresh Debian host (tpot migrate) or add a new one (tpot sensors add)")
    if probe.hold:
        return f"{name} is held stopped by a migration, try again after the migration"
    if probe.update_locked:
        return f"{name}: an update runs there, try again after it"
    return ""


def confirmed(kind: str, name: str, heartbeats: Dict[str, Heartbeat], refused: Dict[str, float], since: float,
              started_before: str) -> bool:
    """The HIVE heard of the sensor at its new address since (the time on this HIVE when the play ended): a
    heartbeat of a Fluent Bit that started anew (one it buffered before the restart still names the start of
    before), or a refusal of its Logstash. Both times are the HIVE's receipt, so the sensor's clock counts not."""
    if kind == "heartbeat":
        beat = heartbeats.get(name)
        return beat is not None and beat.received_at >= since and beat.started_at != started_before
    if kind == "refused":
        return name in refused and refused[name] >= since
    return False


def copy_id_command(host: str, user: str, port: int = SSH_PORT) -> List[str]:
    return ["ssh-copy-id", "-p", str(check_port(port)), f"{check_user(user)}@{check_address(host)}"]


def keygen_command() -> List[str]:
    return ["ssh-keygen", "-t", "ed25519", "-N", "", "-f", os.path.expanduser("~/.ssh/id_ed25519")]


def has_ssh_key() -> bool:
    return any(os.path.exists(os.path.expanduser(f"~/.ssh/{n}")) for n in ("id_ed25519", "id_rsa", "id_ecdsa"))


def deploy_command(host: str, user: str, become_pass: bool = True, repo_dir: str = REPO_DIR,
                   port: int = SSH_PORT) -> List[str]:
    command = ["ansible-playbook", os.path.join(repo_dir, "installer", "install", "deploy.yml"),
               "-i", f"{check_address(host)},", "-c", "ssh", "-u", check_user(user),
               "-e", f"ansible_port={check_port(port)}"]
    return command + (["--ask-become-pass"] if become_pass else [])


def deploy_env(hive_user_value: str, hive_address: str, repo_dir: str = REPO_DIR) -> Dict[str, str]:
    """deploy.yml reads both from the environment, as with deploy.sh."""
    env = dict(os.environ)
    env.update(myTPOT_HIVE_USER=hive_user_value, myTPOT_HIVE_IP=check_hive_address(hive_address),
               ANSIBLE_LOG_PATH=os.path.join(repo_dir, "data", "deploy_sensor.log"))
    return env


def distribute_command(inventory: str, become_pass: bool = True, repo_dir: str = REPO_DIR) -> List[str]:
    command = ["ansible-playbook", os.path.join(repo_dir, "installer", "install", "sensor_cert.yml"), "-i", inventory,
               "-e", f"tpot_shipper_since={SHIPPER_SINCE}"]
    return command + (["--ask-become-pass"] if become_pass else [])


def hive_address_command(inventory: str, address: str, become_pass: bool = True,
                         repo_dir: str = REPO_DIR) -> List[str]:
    command = ["ansible-playbook", os.path.join(repo_dir, "installer", "install", "sensor_hive.yml"), "-i", inventory,
               "-e", f"tpot_hive_address={check_hive_address(address)}"]
    return command + (["--ask-become-pass"] if become_pass else [])


def inventory_text(sensors: List[Sensor]) -> str:
    lines = ["[sensors]"]
    for sensor in sensors:
        lines.append(f"{sensor.name} ansible_host={check_address(sensor.host)} ansible_user={check_user(sensor.ssh_user)} "
                     f"ansible_port={check_port(sensor.ssh_port)}")
    return "\n".join(lines) + "\n"


def default_hive_address(host: str, run: Callable = subprocess.run) -> str:
    """The address of this HIVE on the way to the sensor (ip route get)."""
    try:
        target = socket.gethostbyname(check_address(host))
        proc = run(["ip", "route", "get", target], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                   universal_newlines=True)
        match = re.search(r"\bsrc (\S+)", proc.stdout or "")
        return match.group(1) if match else ""
    except (OSError, SensorsError):
        return ""


# ---------------------------------------------------------------------------
# certificate of the HIVE
# ---------------------------------------------------------------------------

def san_of(address: str) -> str:
    address = check_address(address)
    try:
        ipaddress.ip_address(address)
        return f"IP:{address}"
    except ValueError:
        return f"DNS:{address}"


def parse_sans(text: str) -> List[str]:
    """IP:1.2.3.4 / DNS:name entries of `openssl x509 -ext subjectAltName` or `-text`."""
    sans = []
    for kind, value in re.findall(r"\b(IP Address|DNS):([^\s,]+)", text):
        sans.append(f"{'IP' if kind.startswith('IP') else 'DNS'}:{value}")
    return sans


def cert_sans(path: str, run: Callable = subprocess.run) -> List[str]:
    info = cert_info(path, run=run)
    return info.sans if info else []


EXPIRY_WARNING = 30         # days before the end of the certificate it is warned about


@dataclass
class CertInfo:
    key: str                # ECDSA P-384, RSA 8192, else the algorithm and its size
    self_signed: bool       # the first certificate of the file verifies against itself alone
    issuer: str             # the CN of the issuer, else its RFC 2253 name
    not_after: datetime     # UTC
    sans: List[str]


def _openssl(command: List[str], path: str, run: Callable):
    try:
        return run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    except OSError as err:
        raise SensorsError(f"cannot read the certificate {path}: {err}")


def _first_line(text: str) -> str:
    return next((line.strip() for line in (text or "").splitlines() if line.strip()), "")


def _unescape(value: str) -> str:
    """A value of an RFC 2253 name without its escapes (\\, and \\C3\\84)."""
    out, i = bytearray(), 0
    while i < len(value):
        pair = value[i + 1:i + 3]
        if value[i] == "\\" and len(pair) == 2 and all(c in string.hexdigits for c in pair):
            out.append(int(pair, 16))
            i += 3
        elif value[i] == "\\" and i + 1 < len(value):
            out += value[i + 1].encode()
            i += 2
        else:
            out += value[i].encode()
            i += 1
    return out.decode("utf-8", "replace")


def _issuer_name(name: str) -> str:
    """The first CN of an RFC 2253 name (the most specific one), else the name as it is."""
    attributes, current, i = [], "", 0
    while i < len(name):
        if name[i] == "\\":
            current += name[i:i + 2]
            i += 2
            continue
        if name[i] in ",+":
            attributes.append(current)
            current = ""
        else:
            current += name[i]
        i += 1
    attributes.append(current)
    for attribute in attributes:
        kind, _, value = attribute.partition("=")
        if kind.strip().upper() == "CN" and value.strip():
            return _unescape(value.strip())
    return name


def _key_name(text: str) -> str:
    """ECDSA P-384, RSA 8192, else the algorithm and its size, from the public key of `openssl x509 -text`."""
    _, found, spki = text.partition("Subject Public Key Info:")
    spki = re.split(r"X509v3 extensions:|Signature Algorithm:|Signature Value:", spki, maxsplit=1)[0]
    algorithm = re.search(r"Public Key Algorithm: *(\S+)", spki)
    if not found or not algorithm:
        raise SensorsError("no public key")
    bits = re.search(r"Public-Key: *\((\d+) bit", spki)        # 1.1: RSA Public-Key, 4.x: (384 bit field, ...)
    size = bits.group(1) if bits else ""
    name = {"id-ecPublicKey": "ECDSA", "rsaEncryption": "RSA", "rsassaPss": "RSA-PSS"}.get(algorithm.group(1),
                                                                                         algorithm.group(1))
    if name == "ECDSA":
        curve = re.search(r"NIST CURVE: *(\S+)", spki) or re.search(r"ASN1 OID: *(\S+)", spki)
        size = curve.group(1) if curve else size
    return f"{name} {size}" if size else name


def cert_info(path: str, run: Callable = subprocess.run) -> Optional[CertInfo]:
    """The certificate of the HIVE in `path` (nginx.crt, a CA's one may have its chain after it). None for a
    missing or empty file, SensorsError for anything that cannot be read or parsed: T-Pot replaces only a
    certificate it knows, never one it cannot read."""
    try:
        entry = os.stat(path)
    except FileNotFoundError:
        if os.path.lexists(path):
            raise SensorsError(f"cannot read the certificate {path}: it is a link to nothing")
        return None
    except OSError as err:
        raise SensorsError(f"cannot read the certificate {path}: {err}")
    if not S_ISREG(entry.st_mode):
        raise SensorsError(f"cannot read the certificate {path}: it is no file")
    if entry.st_size == 0:
        return None
    proc = _openssl(["openssl", "x509", "-in", path, "-noout", "-issuer", "-enddate",
                     "-nameopt", "RFC2253,-esc_msb", "-text"], path, run)
    if proc.returncode != 0:
        raise SensorsError(f"cannot read the certificate {path}: {_first_line(proc.stderr) or 'openssl failed'}")
    text = proc.stdout or ""
    issuer = re.search(r"^issuer=(.*)$", text, re.M)
    end = re.search(r"^notAfter=(.*)$", text, re.M)
    try:
        if not issuer or not end:
            raise ValueError("no issuer or end date")
        not_after = datetime.fromtimestamp(ssl.cert_time_to_seconds(end.group(1).strip()), timezone.utc)
        key = _key_name(text)
    except (ValueError, OverflowError, SensorsError) as err:
        raise SensorsError(f"cannot read the certificate {path}: {err}")
    sans = re.search(r"X509v3 Subject Alternative Name:.*\n(.*)", text)
    try:
        with tempfile.TemporaryDirectory(prefix="tpot-cert-") as tmp:
            # the first certificate alone, as the SENSOR checks it: a root after it would verify the whole file
            first = os.path.join(tmp, "first.crt")
            proc = _openssl(["openssl", "x509", "-in", path, "-out", first], path, run)
            if proc.returncode != 0:
                raise SensorsError(f"cannot read the certificate {path}: "
                                   f"{_first_line(proc.stderr) or 'openssl failed'}")
            proc = _openssl(["openssl", "verify", "-no-CApath", "-no-CAstore", "-no_check_time", "-CAfile", first,
                             first], path, run)
    except OSError as err:
        raise SensorsError(f"cannot read the certificate {path}: {err}") from err
    if proc.returncode not in (0, 2):                           # 2: it does not verify against itself
        raise SensorsError(f"cannot check the certificate {path}: {_first_line(proc.stderr) or 'openssl failed'}")
    return CertInfo(key=key, self_signed=proc.returncode == 0, issuer=_issuer_name(issuer.group(1).strip()),
                    not_after=not_after, sans=parse_sans(sans.group(1)) if sans else [])


def days_left(info: CertInfo, now: datetime) -> int:
    """Whole days until the end of the certificate, negative once it expired."""
    return (info.not_after - now) // timedelta(days=1)


def suggests_ecdsa(info: CertInfo) -> bool:
    """T-Pot's own certificate of an earlier release (RSA): an ECDSA one would cost the HIVE far less CPU."""
    return info.self_signed and info.key.startswith("RSA")


def cert_summary(info: Optional[CertInfo], now: datetime, renew: str,
                 *, path: str = "nginx.crt") -> List[Tuple[str, str]]:
    """(level, text) lines on the certificate, level info / warn / hint; `renew` names how to renew it
    (the command, or the button of the page), `path` the file a missing certificate would be."""
    if info is None:
        return [("warn", f"Certificate: none ({path} is missing or empty); tpot sensors cert --renew issues one.")]
    origin = "self-signed" if info.self_signed else f"issued by {info.issuer}"
    date = info.not_after.astimezone(timezone.utc).strftime("%Y-%m-%d")
    lines = [("info", f"Certificate: {info.key}, {origin}, valid until {date}, "
                      f"covers {', '.join(info.sans) or 'nothing'}")]
    left = days_left(info, now)
    if left < EXPIRY_WARNING:
        advice = f"renew it: {renew}" if info.self_signed else \
            f"renew it at {info.issuer}, then tpot sensors cert --distribute"
        lines.append(("warn", f"The certificate expired on {date}; {advice}." if left < 0 else
                      f"The certificate expires in {left} days ({date}); {advice}."))
    if suggests_ecdsa(info):
        lines.append(("hint", f"An ECDSA certificate costs this HIVE far less CPU per connection than RSA: {renew}."))
    return lines


def ca_renew_refusal(info: CertInfo, folder: str) -> str:
    """Why --renew leaves a certificate of a CA alone, and the way to a self-signed one."""
    return (f"The certificate of this HIVE is issued by {info.issuer}; T-Pot does not replace it. Renew it at "
            f"that CA, or move nginx.crt and nginx.key ({folder}) aside, then tpot sensors cert --renew issues a "
            f"self-signed one (--add names its addresses).")


def covers(address: str, sans: List[str]) -> bool:
    return san_of(address) in sans


def renew_command(sans: List[str], key: str, cert: str) -> List[str]:
    return ["openssl", "req", "-nodes", "-x509", "-sha384", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-384",
            "-keyout", key, "-out", cert, "-days", "3650", "-subj", CERT_SUBJECT,
            "-addext", "subjectAltName = " + ",".join(sans)]


def renew_cert(registry: Registry, sans: List[str], run: Callable = subprocess.run) -> str:
    """New key and certificate with these SANs, the old ones are kept as .bak-<time>."""
    directory = os.path.dirname(registry.cert)
    stamp = time.strftime("%Y%m%d%H%M%S")
    try:
        nginx_passwd.check_tree(directory)
        with tempfile.TemporaryDirectory(prefix=".renew-", dir=directory) as work:
            key_tmp, cert_tmp = (os.path.join(work, n) for n in ("nginx.key", "nginx.crt"))
            proc = run(renew_command(sans, key_tmp, cert_tmp), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       universal_newlines=True)
            if proc.returncode:
                raise SensorsError(f"openssl failed: {(proc.stderr or '').strip()}")
            for path in (registry.key, registry.cert):
                if os.path.lexists(path) and (os.path.islink(path) or not os.path.isfile(path)
                                              or os.stat(path).st_nlink != 1):
                    raise OSError(f"not a single-link regular file: {path}")
            had_key = os.path.exists(registry.key)
            key_mode = os.stat(registry.key).st_mode & 0o660 if had_key else 0o640
            with open(key_tmp, "rb") as new:
                nginx_passwd.protect(new.fileno(), key_mode)
                gid = os.fstat(new.fileno()).st_gid
            os.chown(cert_tmp, -1, gid)
            os.chmod(cert_tmp, os.stat(registry.cert).st_mode & 0o666 if os.path.exists(registry.cert) else 0o644)
            # Back up both names before changing either; the mounted directory always
            # contains a pair, even if preparing the second backup fails.
            for current in (registry.key, registry.cert):
                if os.path.exists(current):
                    backup = os.path.join(work, os.path.basename(current) + ".bak")
                    with os.fdopen(nginx_passwd.open_regular(current, os.O_RDONLY), "rb") as src, \
                            os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as dst:
                        shutil.copyfileobj(src, dst)
                        if current == registry.key:
                            nginx_passwd.protect(dst.fileno(), key_mode)
                        else:
                            os.fchown(dst.fileno(), -1, gid)
                            os.fchmod(dst.fileno(), os.fstat(src.fileno()).st_mode & 0o666)
                    os.link(backup, f"{current}.bak-{stamp}")
            os.replace(key_tmp, registry.key)
            try:
                os.replace(cert_tmp, registry.cert)
            except OSError:
                backup = f"{registry.key}.bak-{stamp}"
                if had_key:
                    os.replace(backup, registry.key)
                else:
                    os.unlink(registry.key)
                raise
    except OSError as err:
        raise SensorsError(f"cannot replace the certificate in {directory}: {err}")
    return stamp


# ---------------------------------------------------------------------------
# status from Elasticsearch
# ---------------------------------------------------------------------------

def status_query(days: int) -> dict:
    latest = {"top_hits": {"size": 1, "sort": [{"@timestamp": "desc"}],
                           "_source": ["t-pot_hostname", "t-pot_ip_ext", "t-pot_ip_int", "@timestamp"]}}
    return {
        "size": 0,
        "query": {"range": {"@timestamp": {"gte": f"now-{int(days)}d"}}},
        "aggs": {
            "sensors": {"terms": {"field": "t-pot_sensor.keyword", "size": 1000}, "aggs": {"latest": latest}},
            "unlinked": {"filter": {"bool": {"must_not": {"exists": {"field": "t-pot_sensor"}}}},
                         "aggs": {"hosts": {"terms": {"field": "t-pot_hostname.keyword", "size": 1000},
                                            "aggs": {"latest": latest}}}},
        },
    }


def _seen(bucket: dict) -> Seen:
    hits = (((bucket.get("latest") or {}).get("hits") or {}).get("hits") or [{}])
    source = hits[0].get("_source", {}) if hits else {}
    values = [source.get(key, "") for key in ("@timestamp", "t-pot_hostname", "t-pot_ip_ext", "t-pot_ip_int")]
    values = ["" if value is None else value for value in values]
    if any(not isinstance(value, str) for value in values):
        raise ValueError("invalid events fields")
    if values[0]:
        _timestamp(values[0])
    return Seen(*values)


def parse_status(answer: dict, own_hostname: str = "") -> Status:
    if not isinstance(answer, dict) or not isinstance(answer.get("aggregations"), dict):
        raise ValueError("invalid events response")
    aggs = answer["aggregations"]
    status = Status()
    try:
        for bucket in (aggs.get("sensors") or {}).get("buckets", []):
            status.sensors[bucket["key"]] = _seen(bucket)
        for bucket in ((aggs.get("unlinked") or {}).get("hosts") or {}).get("buckets", []):
            if bucket["key"] != own_hostname:
                status.unlinked[bucket["key"]] = _seen(bucket)
    except (AttributeError, KeyError, TypeError) as err:
        raise ValueError("invalid events response") from err
    return status


def _timestamp(value: str) -> float:
    if not isinstance(value, str):
        raise ValueError("timestamp must be text")
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("timestamp must include its timezone")
    return moment.timestamp()


def _search(url: str, query: dict, opener: Callable) -> dict:
    request = urllib.request.Request(url, data=json.dumps(query).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    with opener(request, timeout=10) as response:
        answer = json.loads(response.read().decode("utf-8"))
    if not isinstance(answer, dict) or answer.get("timed_out"):
        raise ValueError("invalid or timed-out search response")
    shards = answer.get("_shards", {})
    if not isinstance(shards, dict) or shards.get("failed", 0):
        raise ValueError("search has failed shards")
    return answer


def _status_source(hit: dict) -> dict:
    source = hit["_source"]
    name = source["t-pot_sensor"]
    if not isinstance(name, str) or not SENSOR_NAME.fullmatch(name) or hit["_id"] != name:
        raise ValueError("invalid sensor identity")
    return source


def _refused(hit: dict) -> Optional[float]:
    try:
        if "refused" not in hit["_source"]:
            return None
        data = _status_source(hit)["refused"]
        if not isinstance(data, dict):
            raise ValueError("invalid refusal")
        return _timestamp(data["last_at"])
    except (KeyError, TypeError) as err:
        raise ValueError("invalid refusal document") from err


def _heartbeat(hit: dict) -> Optional[Heartbeat]:
    try:
        source = _status_source(hit)
        if "heartbeat" not in source and "refused" in source:
            return None
        data = source["heartbeat"]
        version, sequence = data["version"], data["sequence"]
        if not isinstance(version, str) or (version and not VERSION_TAG.fullmatch(version)):
            raise ValueError("invalid version")
        if type(sequence) is not int or not 1 <= sequence <= 9223372036854775807:
            raise ValueError("invalid sequence")
        _timestamp(source["@timestamp"])
        _timestamp(data["started_at"])
        metadata = [source.get(key, "") for key in ("t-pot_hostname", "t-pot_ip_ext", "t-pot_ip_int")]
        metadata = ["" if value is None else value for value in metadata]
        if any(not isinstance(value, str) or len(value) > 253 for value in metadata):
            raise ValueError("invalid metadata")
        return Heartbeat(_timestamp(data["received_at"]), version, data["started_at"],
                         source["@timestamp"], *metadata, sequence)
    except (KeyError, TypeError) as err:
        raise ValueError("invalid heartbeat document") from err


def _heartbeats(url: str, opener: Callable) -> Tuple[Dict[str, Heartbeat], Dict[str, float]]:
    query = {"size": 1000, "sort": [{"t-pot_sensor": "asc"}], "track_total_hits": False}
    result: Dict[str, Heartbeat] = {}
    refused: Dict[str, float] = {}
    seen = set()
    while True:
        answer = _search(f"{url}/tpot-sensor-status/_search?ignore_unavailable=true", query, opener)
        hits = answer.get("hits")
        if not isinstance(hits, dict) or not isinstance(hits.get("hits"), list):
            raise ValueError("invalid heartbeat search response")
        page = hits["hits"]
        for hit in page:
            heartbeat, refused_at = _heartbeat(hit), _refused(hit)
            name = hit["_id"]
            if name in seen:
                raise ValueError("duplicate heartbeat document during pagination")
            seen.add(name)
            if heartbeat is not None:
                result[name] = heartbeat
            if refused_at is not None:
                refused[name] = refused_at
        if len(page) < query["size"]:
            return result, refused
        after = page[-1].get("sort")
        if after != [page[-1]["_id"]] or (query.get("search_after") and after <= query["search_after"]):
            raise ValueError("invalid heartbeat pagination")
        query["search_after"] = after


def fetch_heartbeats(url: str = ES_URL,
                     opener: Callable = urllib.request.urlopen) -> Tuple[Dict[str, Heartbeat], Dict[str, float]]:
    """The heartbeats and the refusals of the old format per sensor (the status index alone)."""
    try:
        return _heartbeats(url, opener)
    except (OSError, ValueError, http.client.HTTPException) as err:
        raise SensorsError(f"Sensor heartbeats on {url} cannot be asked ({err})") from err


def fetch_status(days: int = 7, url: str = ES_URL, opener: Callable = urllib.request.urlopen) -> Status:
    status, problems = Status(), []
    try:
        answer = _search(f"{url}/logstash-*/_search", status_query(days), opener)
        status = parse_status(answer, socket.gethostname())
    except (OSError, ValueError) as err:
        problems.append(f"Elasticsearch events on {url} cannot be asked ({err})")
    try:
        status.heartbeats, status.refused = _heartbeats(url, opener)
    except (OSError, ValueError) as err:
        problems.append(f"Sensor heartbeats on {url} cannot be asked ({err})")
    status.problem = "\n".join(problems)
    return status


def delete_status(name: str, url: str = ES_URL, opener: Callable = urllib.request.urlopen) -> None:
    if not SENSOR_NAME.fullmatch(name):
        raise SensorsError("invalid sensor name for heartbeat removal")
    identity = urllib.parse.quote(name, safe="").replace(".", "%2E")
    request = urllib.request.Request(f"{url}/tpot-sensor-status/_doc/{identity}", method="DELETE")
    try:
        try:
            response = opener(request, timeout=10)
        except urllib.error.HTTPError as err:
            with err:
                body = json.loads(err.read().decode("utf-8"))
            if err.code == 404 and isinstance(body, dict):
                if body.get("result") == "not_found" or (
                    isinstance(body.get("error"), dict) and
                    body["error"].get("type") == "index_not_found_exception"
                ):
                    return
            raise
        with response:
            body = json.loads(response.read().decode("utf-8"))
        if not isinstance(body, dict) or body.get("result") not in ("deleted", "not_found"):
            raise ValueError("invalid deletion response")
    except (OSError, ValueError) as err:
        raise SensorsError(f"heartbeat status could not be removed ({err})") from err


def remove(registry: Registry, name: str, url: str = ES_URL, opener: Callable = urllib.request.urlopen) -> str:
    note = registry.revoke(name)
    try:
        delete_status(name, url, opener)
    except SensorsError as err:
        raise SensorsError(f"{name}: access and registry entry removed, but {err}. History is unchanged.") from err
    return note


def link_hostnames(registry: Registry, status: Status) -> None:
    """Keep the hostname events tell for a sensor in the registry."""
    changed = False
    for name, seen in status.sensors.items():
        sensor = registry.records.get(name)
        if sensor and seen.hostname and sensor.hostname != seen.hostname:
            sensor.hostname = seen.hostname
            changed = True
    if changed:
        registry.save()
