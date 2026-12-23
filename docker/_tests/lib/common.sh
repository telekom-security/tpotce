#!/usr/bin/env bash

set -Eeuo pipefail

# an exported CDPATH makes cd print the folder it found, into the paths below
unset CDPATH
TEST_LIB_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TEST_ROOT="$(cd -- "${TEST_LIB_DIR}/.." && pwd)"
REPO_ROOT="$(cd -- "${TEST_ROOT}/../.." && pwd)"
DOCKER_ROOT="${REPO_ROOT}/docker"

TEST_TIMEOUT="${TEST_TIMEOUT:-30}"
TEST_BIND_IP="${TEST_BIND_IP:-127.0.0.1}"
TEST_KEEP_ARTIFACTS="${TEST_KEEP_ARTIFACTS:-false}"

TEST_TMP_ROOT=""
TEST_HARNESS_COMPOSE=""
TEST_PROJECT_NAME=""
TEST_CONTAINER_NAME=""
TEST_ARTIFACT_LOG_DIR=""

test_info() {
  printf '==> %s\n' "$*"
}

# test_quick_cases CASES GIVEN LONG...: CASES (comma list) without the LONG cases when TPOT_SMOKE_QUICK=1 and
# the cases were not given (GIVEN no); a case named with --cases always runs
test_quick_cases() {
  local cases="$1" given="$2" case="" kept=()
  shift 2
  if [[ "${TPOT_SMOKE_QUICK:-}" != "1" || "${given}" != "no" ]]; then
    printf '%s\n' "${cases}"
    return 0
  fi
  for case in ${cases//,/ }; do
    if [[ " $* " == *" ${case} "* ]]; then
      printf 'Quick run: case %s skipped; --cases %s runs it.\n' "${case}" "${case}" >&2
    else
      kept+=("${case}")
    fi
  done
  (IFS=,; printf '%s\n' "${kept[*]:-}")
}

test_ok() {
  printf '[OK] %s\n' "$*"
}

test_json_log_marker() {
  if [[ "$1" == append ]]; then
    # Write as the honeypot's user: a bind-mounted 0664 log need not be writable by the host user.
    python3 -c 'import json, sys; print(json.dumps({"tpot_smoke_marker": sys.argv[1]}))' "$3" \
      | docker exec -i "${TEST_CONTAINER_NAME}" sh -c 'test -f "$1" && cat >> "$1"' tpot-marker "$2"
    return
  fi
  python3 - "$@" <<'PY'
import json
import sys
from pathlib import Path

mode, filename, token = sys.argv[1:]
marker = {"tpot_smoke_marker": token}
if mode == "check":
    records = [json.loads(line) for line in Path(filename).read_text().splitlines() if line.strip()]
    if marker not in records:
        raise SystemExit("External JSON log marker was overwritten by a honeypot event")
else:
    raise SystemExit("Unknown marker action: " + mode)
PY
}

test_die() {
  printf '[FAIL] %s\n' "$*" >&2
  exit 1
}

test_require_command() {
  command -v "$1" >/dev/null 2>&1 || test_die "Required command not found: $1"
}

test_check_dependencies() {
  [[ -n "${BASH_VERSION:-}" ]] || test_die "This test suite requires bash"
  test_require_command docker
  test_require_command python3
  docker compose version >/dev/null 2>&1 || test_die "Docker Compose plugin is required"
  docker info >/dev/null 2>&1 || test_die "Docker daemon is not accessible"
}

test_validate_timeout() {
  [[ "${TEST_TIMEOUT}" =~ ^[0-9]+$ ]] || test_die "--timeout must be a number"
  (( TEST_TIMEOUT >= 1 )) || test_die "--timeout must be at least 1"
}

test_validate_port() {
  local port="$1"

  [[ "${port}" =~ ^[0-9]+$ ]] || test_die "Port must be a number: ${port}"
  (( port >= 1 && port <= 65535 )) || test_die "Port must be between 1 and 65535: ${port}"
}

test_read_compose_image() {
  local service="$1"
  local fallback="$2"
  local compose_file="${DOCKER_ROOT}/${service}/docker-compose.yml"
  local detected=""

  if [[ -f "${compose_file}" ]]; then
    detected="$(
      sed -n 's/^[[:space:]]*image:[[:space:]]*//p' "${compose_file}" \
        | head -n 1 \
        | tr -d "\"'"
    )"
  fi

  if [[ -n "${detected}" ]]; then
    printf '%s\n' "${detected}"
  else
    printf '%s\n' "${fallback}"
  fi
}

test_require_image() {
  local image="$1"
  local build_hint="$2"

  docker image inspect "${image}" >/dev/null 2>&1 && return 0
  if [[ "${3:-}" == external && "${TPOT_SMOKE_PULL_DEPS:-}" == 1 ]]; then
    test_info "Pulling missing smoke test dependency: ${image}"
    docker pull "${image}" || test_die "Could not pull smoke test dependency: ${image}"
  else
    test_die "Image not found: ${image}. Build it first, for example: ${build_hint}"
  fi
}

test_ensure_port_free() {
  local bind_ip="$1"
  local host_port="$2"

  python3 - "${bind_ip}" "${host_port}" <<'PY'
import socket
import sys

host = sys.argv[1]
port = int(sys.argv[2])

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    sock.bind((host, port))
except OSError as exc:
    print(f"{host}:{port} is not available: {exc}", file=sys.stderr)
    sys.exit(1)
finally:
    sock.close()
PY
}

test_ensure_udp_port_free() {
  local bind_ip="$1"
  local host_port="$2"

  python3 - "${bind_ip}" "${host_port}" <<'PY'
import socket
import sys

host = sys.argv[1]
port = int(sys.argv[2])

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    sock.bind((host, port))
except OSError as exc:
    print(f"{host}:{port}/udp is not available: {exc}", file=sys.stderr)
    sys.exit(1)
finally:
    sock.close()
PY
}

test_prepare_harness() {
  local test_name="$1"

  TEST_TMP_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/tpot-${test_name}.XXXXXX")"
  TEST_HARNESS_COMPOSE="${TEST_TMP_ROOT}/docker-compose.yml"
  TEST_PROJECT_NAME="tpot-${test_name}-$(date +%s)-$$"
  TEST_CONTAINER_NAME="${TEST_PROJECT_NAME}-service"

  chmod 0777 "${TEST_TMP_ROOT}"
}

test_compose() {
  docker compose -f "${TEST_HARNESS_COMPOSE}" -p "${TEST_PROJECT_NAME}" "$@"
}

test_wait_for_container() {
  local deadline=$((SECONDS + TEST_TIMEOUT))
  local state=""

  while (( SECONDS < deadline )); do
    state="$(docker inspect -f '{{.State.Status}}' "${TEST_CONTAINER_NAME}" 2>/dev/null || true)"
    case "${state}" in
      running)
        return 0
        ;;
      exited|dead)
        return 1
        ;;
    esac
    sleep 1
  done

  return 1
}

test_get_mapped_port() {
  local service="$1"
  local container_port="$2"
  local mapping=""
  local deadline=$((SECONDS + TEST_TIMEOUT))

  while (( SECONDS < deadline )); do
    mapping="$(test_compose port "${service}" "${container_port}" 2>/dev/null | tail -n 1 || true)"
    if [[ -z "${mapping}" && -n "${TEST_CONTAINER_NAME}" ]]; then
      mapping="$(docker port "${TEST_CONTAINER_NAME}" "${container_port}" 2>/dev/null | tail -n 1 || true)"
    fi
    if [[ -n "${mapping}" ]]; then
      printf '%s\n' "${mapping##*:}"
      return 0
    fi
    sleep 1
  done

  return 1
}

test_wait_for_file_text() {
  local text="$1"
  local directory="$2"
  local deadline=$((SECONDS + TEST_TIMEOUT))

  while (( SECONDS < deadline )); do
    if grep -R -F -- "${text}" "${directory}" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done

  return 1
}

# A free 192.168.N.0/24 for the network of a harness: no Docker network and no route of the
# host overlaps it (sources in 192.168.0.0/16 for honeypots with a source blacklist).
test_private_subnet() {
  local used=""
  local ids=""
  local routes=""

  ids="$(docker network ls -q 2>/dev/null || true)"
  if [[ -n "${ids}" ]]; then
    # shellcheck disable=SC2086
    used="$(docker network inspect ${ids} --format '{{range .IPAM.Config}}{{.Subnet}} {{end}}' 2>/dev/null || true)"
  fi
  if command -v ip >/dev/null 2>&1; then
    used="${used} $(ip -4 route show 2>/dev/null || true)"
  elif command -v netstat >/dev/null 2>&1; then
    # macOS: no ip, the routes of netstat name their networks in short forms (192.168.200/21, 192.168.248)
    routes="$(netstat -rn -f inet 2>/dev/null || true)"
  fi

  python3 - "$$" "${used}" "${routes}" <<'PY'
import ipaddress
import re
import sys

taken = []
for word in re.findall(r"\b\d+\.\d+\.\d+\.\d+(?:/\d+)?\b", sys.argv[2]):
    try:
        taken.append(ipaddress.ip_network(word, strict=False))
    except ValueError:
        pass
# the destinations of netstat: a.b.c/n with its mask, without one a classful network (a.b.c /24, a.b /16,
# a /8), a.b.c.d a host
for line in sys.argv[3].splitlines():
    match = re.fullmatch(r"(\d+(?:\.\d+){0,3})(?:/(\d+))?", (line.split() or [""])[0])
    if not match:
        continue
    octets = match.group(1).split(".")
    try:
        taken.append(ipaddress.ip_network("{}/{}".format(".".join(octets + ["0"] * (4 - len(octets))),
                                                         match.group(2) or 8 * len(octets)), strict=False))
    except ValueError:
        pass
start = int(sys.argv[1]) % 50
for step in range(50):
    candidate = ipaddress.ip_network("192.168.{}.0/24".format(200 + (start + step) % 50))
    if not any(candidate.overlaps(network) for network in taken):
        print(candidate)
        sys.exit(0)
sys.exit(1)
PY
}

# Waits for a JSON line in DIR/GLOB whose src_ip lies in SUBNET (and that holds TOKEN, if given).
test_wait_for_json_source() {
  local directory="$1"
  local pattern="$2"
  local subnet="$3"
  local token="${4:-}"

  python3 - "${directory}" "${pattern}" "${subnet}" "${token}" "${TEST_TIMEOUT}" <<'PY'
import ipaddress
import json
import sys
import time
from pathlib import Path

directory, pattern, subnet, token = Path(sys.argv[1]), sys.argv[2], ipaddress.ip_network(sys.argv[3]), sys.argv[4]
deadline = time.monotonic() + int(sys.argv[5])
while time.monotonic() < deadline:
    for log_file in sorted(directory.glob(pattern)):
        try:
            lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line_number, line in enumerate(lines, 1):
            if token and token not in line:
                continue
            try:
                event = json.loads(line)
                source = ipaddress.ip_address(str(event.get("src_ip", "")))
            except (AttributeError, ValueError):
                continue
            if source in subnet:
                print("Event of {} found in {}:{}".format(source, log_file, line_number))
                sys.exit(0)
    time.sleep(1)
print("No event with a source in {} found in {}/{}".format(subnet, directory, pattern), file=sys.stderr)
sys.exit(1)
PY
}

test_show_diagnostics() {
  printf '\n[diagnostics] Container state\n' >&2
  if [[ -n "${TEST_CONTAINER_NAME}" ]]; then
    docker inspect -f 'status={{.State.Status}} exit={{.State.ExitCode}} error={{.State.Error}}' "${TEST_CONTAINER_NAME}" >&2 || true
  else
    printf 'No container name available.\n' >&2
  fi

  printf '\n[diagnostics] Docker logs\n' >&2
  if [[ -n "${TEST_HARNESS_COMPOSE}" && -f "${TEST_HARNESS_COMPOSE}" ]]; then
    test_compose logs --no-color --tail=120 >&2 || true
  else
    printf 'No temporary compose file available.\n' >&2
  fi

  if [[ -n "${TEST_ARTIFACT_LOG_DIR}" ]]; then
    printf '\n[diagnostics] Test log artifacts\n' >&2
    if [[ -d "${TEST_ARTIFACT_LOG_DIR}" ]]; then
      find "${TEST_ARTIFACT_LOG_DIR}" -maxdepth 1 -type f -print | sort >&2 || true
      while IFS= read -r file; do
        printf '\n--- %s ---\n' "${file}" >&2
        tail -n 80 "${file}" >&2 || true
      done < <(find "${TEST_ARTIFACT_LOG_DIR}" -maxdepth 1 -type f -print | sort)
    else
      printf 'No temporary log directory available.\n' >&2
    fi
  fi
}

test_cleanup() {
  local status=$?
  trap - EXIT

  if (( status != 0 )); then
    test_show_diagnostics
  fi

  if [[ -n "${TEST_HARNESS_COMPOSE}" && -f "${TEST_HARNESS_COMPOSE}" ]]; then
    test_compose down --volumes --remove-orphans >/dev/null 2>&1 || true
  fi

  if declare -F test_release_artifacts >/dev/null && ! test_release_artifacts; then
    printf '[FAIL] Could not release test artifacts; kept at: %s\n' "${TEST_TMP_ROOT}" >&2
    TEST_KEEP_ARTIFACTS="true"
    (( status != 0 )) || status=1
  fi

  if [[ "${TEST_KEEP_ARTIFACTS}" == "true" ]]; then
    if [[ -n "${TEST_TMP_ROOT}" ]]; then
      printf 'Artifacts kept at: %s\n' "${TEST_TMP_ROOT}" >&2
    fi
  elif [[ -n "${TEST_TMP_ROOT}" && -d "${TEST_TMP_ROOT}" ]]; then
    rm -rf -- "${TEST_TMP_ROOT}"
  fi

  exit "${status}"
}

test_enable_cleanup() {
  trap test_cleanup EXIT
  trap 'exit 130' INT
}
