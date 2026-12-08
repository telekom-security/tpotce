# Docker Smoke Tests

This directory contains post-build smoke tests for T-Pot Docker images.

Direct runs expect the images under test to exist locally. With `builder.sh -T`,
the `logstash_es` preflight pulls its pinned upstream Elasticsearch image only
if it is missing. Images built by the current run are never replaced with
registry copies. The tests do not build images or touch production `data/` or
`data_backup/` paths.

## Usage

```bash
./docker/_tests/run.sh --list
./docker/_tests/run.sh
./docker/_tests/run.sh adbhoney
./docker/_tests/run.sh ciscoasa
./docker/_tests/run.sh citrixhoneypot
./docker/_tests/run.sh conpot
./docker/_tests/run.sh cowrie
./docker/_tests/run.sh ddospot
./docker/_tests/run.sh dionaea
./docker/_tests/run.sh dicompot
./docker/_tests/run.sh elasticpot
./docker/_tests/run.sh endlessh
./docker/_tests/run.sh ewsposter
./docker/_tests/run.sh fluentbit
./docker/_tests/run.sh glutton
./docker/_tests/run.sh go-pot
./docker/_tests/run.sh h0neytr4p
./docker/_tests/run.sh hellpot
./docker/_tests/run.sh heralding
./docker/_tests/run.sh honeyaml
./docker/_tests/run.sh honeypots
./docker/_tests/run.sh honeytrap
./docker/_tests/run.sh log4pot
./docker/_tests/run.sh logstash_es
./docker/_tests/run.sh logstash_fixtures
./docker/_tests/run.sh mailoney
./docker/_tests/run.sh medpot
./docker/_tests/run.sh miniprint
./docker/_tests/run.sh nginx
./docker/_tests/run.sh p0f
./docker/_tests/run.sh redis
./docker/_tests/run.sh redishoneypot
./docker/_tests/run.sh rdphoneypot
./docker/_tests/run.sh sensor_parity
./docker/_tests/run.sh sentrypeer
./docker/_tests/run.sh suricata
./docker/_tests/run.sh tpotinit_env
./docker/_tests/run.sh tpotinit_users
./docker/_tests/run.sh wordpot
```

Common options:

```bash
./docker/_tests/run.sh --timeout 45 --bind-ip 127.0.0.1
./docker/_tests/run.sh --keep-artifacts adbhoney
./docker/_tests/run.sh --quick fluentbit
```

`--quick` skips the long cases of a test (fluentbit case 13, which can add
about 42 minutes: 360 s of load, 30 s before recovery, and up to 2100 s for
held chunks to arrive); a case named with `--cases` still runs.

The runner checks common and test-specific dependencies before starting
containers, and fails early with a list of missing tools.

Individual tests can also be run directly:

```bash
./docker/_tests/tests/adbhoney.sh
./docker/_tests/tests/adbhoney.sh --image dtagdevsec/adbhoney:24.04 --host-port 15555
./docker/_tests/tests/ciscoasa.sh --https-port 18443 --ike-port 15000 --natt-port 14500
./docker/_tests/tests/citrixhoneypot.sh --https-port 1443
./docker/_tests/tests/conpot.sh --guardian-ast-port 11001 --ipmi-port 1623
./docker/_tests/tests/cowrie.sh
./docker/_tests/tests/cowrie.sh --ssh-port 2222 --telnet-port 2323
./docker/_tests/tests/cowrie.sh --persona debian-bookworm
./docker/_tests/tests/cowrie.sh --persona openwrt
./docker/_tests/tests/cowrie.sh --all-personas
./docker/_tests/tests/ddospot.sh
./docker/_tests/tests/ddospot.sh --chargen-port 10019 --dns-port 1053 --dns-tcp-port 1053 --ntp-port 1123 --ssdp-port 19000
./docker/_tests/tests/ddospot.sh --recursion
./docker/_tests/tests/dionaea.sh
./docker/_tests/tests/dionaea.sh --ftp-port 2121
./docker/_tests/tests/dicompot.sh
./docker/_tests/tests/dicompot.sh --host-port 11112
./docker/_tests/tests/elasticpot.sh
./docker/_tests/tests/elasticpot.sh --http-port 19200
./docker/_tests/tests/endlessh.sh
./docker/_tests/tests/endlessh.sh --ssh-port 2222
./docker/_tests/tests/ewsposter.sh
./docker/_tests/tests/ewsposter.sh --image dtagdevsec/ewsposter:24.04.2
./docker/_tests/tests/glutton.sh --image dtagdevsec/glutton:24.04.2 --init-image dtagdevsec/tpotinit:24.04.2
./docker/_tests/tests/go-pot.sh
./docker/_tests/tests/go-pot.sh --http-port 18080
./docker/_tests/tests/h0neytr4p.sh
./docker/_tests/tests/h0neytr4p.sh --http-port 18080 --https-port 18443
./docker/_tests/tests/hellpot.sh
./docker/_tests/tests/hellpot.sh --http-port 18080
./docker/_tests/tests/heralding.sh
./docker/_tests/tests/heralding.sh --image dtagdevsec/heralding:24.04.2
./docker/_tests/tests/honeyaml.sh
./docker/_tests/tests/honeyaml.sh --image dtagdevsec/honeyaml:24.04.2
./docker/_tests/tests/honeypots.sh
./docker/_tests/tests/honeypots.sh --image dtagdevsec/honeypots:24.04.2
./docker/_tests/tests/honeytrap.sh --image dtagdevsec/honeytrap:24.04.2
./docker/_tests/tests/log4pot.sh
./docker/_tests/tests/log4pot.sh --image log4pot:alpine-check --http-port 18080
./docker/_tests/tests/logstash_fixtures.sh
./docker/_tests/tests/logstash_fixtures.sh --image docker.elastic.co/logstash/logstash:9.5.4
./docker/_tests/tests/logstash_fixtures.sh --golden write
./docker/_tests/tests/mailoney.sh
./docker/_tests/tests/mailoney.sh --image mailoney:test --smtp-port 10025 --smtps-port 10465 --submission-port 10587
./docker/_tests/tests/medpot.sh
./docker/_tests/tests/medpot.sh --image dtagdevsec/medpot:24.04.2 --host-port 12575
./docker/_tests/tests/miniprint.sh
./docker/_tests/tests/miniprint.sh --image dtagdevsec/miniprint:24.04.2 --raw-port 19100 --http-port 18000
./docker/_tests/tests/nginx.sh
./docker/_tests/tests/nginx.sh --image dtagdevsec/nginx:24.04.2 --init-image dtagdevsec/tpotinit:24.04.2 --https-port 16429
./docker/_tests/tests/p0f.sh
./docker/_tests/tests/p0f.sh --image dtagdevsec/p0f:24.04.2
./docker/_tests/tests/p0f.sh --skip-scanners
./docker/_tests/tests/redis.sh
./docker/_tests/tests/redishoneypot.sh
./docker/_tests/tests/redishoneypot.sh --redis-port 16379
./docker/_tests/tests/redishoneypot.sh --profile valkey8
./docker/_tests/tests/rdphoneypot.sh
./docker/_tests/tests/rdphoneypot.sh --rdp-port 13389
./docker/_tests/tests/sentrypeer.sh
./docker/_tests/tests/sentrypeer.sh --tcp-port 15060 --udp-port 15060
./docker/_tests/tests/suricata.sh
./docker/_tests/tests/wordpot.sh
./docker/_tests/tests/wordpot.sh --http-port 18080
```

Cowrie's smoke test can run as an ordinary user with Docker access. After
stopping its containers, it uses the tested image in a networkless, read-only
helper container to return ownership of its temporary SSH-key directory to
that user. A failure keeps the artifacts and makes the test fail; no `sudo`
or additional cleanup image is needed.

The Honeytrap test configures NFQUEUE only inside its container network
namespace. A second container probes 2222, 2323 and 31337/tcp; each probe must
receive a response, produce JSON and attacker.log entries, and save a payload
identical to the JSON event. It also checks for runtime errors. This does not
test host firewall rules: validate `tpotinit`'s `rules.sh` and host-network
Honeytrap in a disposable Linux VM, including SSH on 64295, the web UI on
64297, sensor ingest on 64294, the other reserved management ports, published
honeypot ports, restart and rule removal. Never run host-rule experiments on
a production T-Pot or the development host.

The Glutton test needs both the Glutton and tpotinit images locally
(`--image` and `--init-image`). It runs the actual tpotinit firewall helper in a
shared, isolated container network namespace, publishing only dynamic IPv4 loopback
ports. It checks reserved and Compose ports, existing and newly opened host
listeners, an established SSH-port connection, TCP/UDP protocol replies, JSON logs,
legacy-rule migration where supported, SIGTERM, SIGKILL and both shutdown orders.
It verifies structured TCP/UDP sessions, real TLS JA3/JA4 and nested protocol
stacks, and keeps diagnostic messages out of the session log.
Native nftables TPROXY support is mandatory: the integration test fails rather than
skipping it. `docker/_builder/builder.sh -i glutton -a host -T` also builds its
tpotinit dependency automatically.

The Dionaea test maps the tested service ports to temporary loopback ports,
mounts a temporary config without `services/sip.yaml`, and skips the SIP ports
`5060/tcp`, `5060/udp`, and `5061/tcp`. The `--ftp-port` option pins only the
host-side FTP control port; every other tested Dionaea port remains dynamically
assigned. The roots of the FTP, TFTP, HTTP and UPnP services are mounted
read-only as in T-Pot. The test checks the sample store with a Python probe
inside the container (FTP passive data and TFTP answers do not pass the
published ports): it uploads a sample over FTP (`STOR`) and over an HTTP
multipart `POST` (port 81), expects both in `binaries/` with mode `0440`, and
then tries to get each file back from a second connection over FTP `RETR`
(`550`), HTTP `GET` (`404`) and TFTP `RRQ` (`ERROR`). A TFTP `WRQ` must be
rejected, the four roots must stay empty, and the logs must have no `Traceback`
or `LoaderError`. The image uses Dionaea 0.12.5 with the sample store (`store`
option `max_size`, samples `0440`).

The Logstash fixture test renders the sample event of every honeypot
(`tpotctl/checks/fixtures`, the line a `tpot check` writes into the honeypot's
log) and feeds each through the pipelines `files` and `process` of
`docker/elk/logstash/dist/pipelines.yml` on the part files of `dist/pipeline/`
of the checkout, with its inputs and filters as they are and a file as output,
in a container without network. Every event must keep the type of its input, carry
no tag ending in `failure` (grok, json, csv, date, GeoIP) and no `columnNN`
field, have `src_ip`, the token or marker port of the check, the time of the
line as `@timestamp` and a GeoIP location. It takes the T-Pot Logstash image
when it is built here, otherwise the official image of its `LS_VER`. It always
uses small stand-ins for the Listbot dictionaries, in any image, so the output
does not depend on the Listbot data of the day. The SENSOR side (Fluent Bit) has
tests of its own, `fluentbit` and `sensor_parity` below.

The fixtures are rendered with fixed values (time, source address and port,
token), so the output of the HIVE pipeline is the same on every run. After the
checks above it is compared with the golden documents in
`docker/_tests/golden/logstash_fixtures.jsonl` (`docker/_tests/lib/golden.py`:
one line per fixture, without the fields of the run such as `@version`, `host`
and the file it was read from, except where the fixture's own JSON line has
them, as go-pot's `host` or log4pot's `headers`); a field that differs fails
the test. A change of the pipeline on purpose records them anew with
`./docker/_tests/tests/logstash_fixtures.sh --golden write` (only after every
fixture was read cleanly; `run.sh` takes no options of a test). Both compare
and write use the GeoIP database of the image, so a new `LS_VER` may change the
GeoIP fields.

`./docker/_tests/run.sh logstash_es` checks that the index templates come from
tpotinit and that Logstash waits for them. The HIVE pipelines of the checkout
run through its Logstash entrypoint in the official Logstash image (`--image`
for another), `es_retention.sh` of the checkout in the tpotinit image
(`--tpotinit-image`). Its cases: (a) Logstash without templates waits, stays
healthy and names the missing ones; (f) `es_retention.sh` started while
Elasticsearch is still down writes the policies and templates once it answers;
(b) then Logstash starts; (c) the template `logstash` carries
`_meta.tpot_version`; (e) Logstash created no template of its own; (d) a
template `logstash` changed by hand is overwritten by the next run; (g) an
event Elasticsearch rejects goes through the dead letter queue of `process`
into `tpot-failures-*` as a document of stage `index`. The network is internal,
Listbot is never reached (a fresh cache and stand-in dictionaries).

`./docker/_tests/run.sh fluentbit` runs the Fluent Bit image of a SENSOR
against a stub of the HIVE's ingest endpoint (`docker/_tests/lib/hive_stub.py`,
HTTPS with a test CA, in the tpotinit image, `--init-image` for another). Its
cases 1–15 cover: every fixture arrives once as its raw line with its type and
`t-pot_log_path`, gzipped, with Basic auth and `X-TPot-Ingest: 2`; the first
two heartbeats; a 2 MB line skipped with a warning; an invalid byte as U+FFFD;
503 answers and a restart without loss or duplicates; files made after the
start; `FLB_STORAGE_LIMIT` reached; TLS verification by address and name; uid
2000, a read-only root and the entrypoint's refusals; the two-stage probe of
`/tpot-ingest`, first without the SENSOR's login and with it only after `401`
with `X-TPot-Ingest: login` (an old HIVE that never gets the login, a HIVE
whose Logstash is not ready, a busy one, then one that takes the format, and
one that does not accept the login); and an outage under load without loss;
the trust file: `hive.crt` pinned when one of its certificates verifies itself
(the HIVE's own, or a leaf with the root of its CA appended), else the system
store, and the TLS verdict for a leaf whose CA it lacks.
`--cases 3,7` runs only some. Allow about 47 minutes for all cases; case 13
alone can take about 42 minutes (360 s of load, 30 s before the HIVE answers,
then up to 2100 s for held chunks to arrive).

The image builder's `-T` runs `logstash_fixtures` and `logstash_es` against the
Logstash image it just built, `fluentbit` against its Fluent Bit image, and
`nginx` and `nginx-package` against its nginx image.
`glutton`, `fluentbit`, `nginx` and `logstash_es` also take the tpotinit image of the run
(`--init-image`, `--tpotinit-image`), which the builder then builds for them
too, with the same repository and tag, even for `-i nginx -a host -T`.
The nginx test uses Python in tpotinit as a Logstash stand-in for the sensor-ingest
checks; it does not start tpotinit's normal entrypoint. When running it directly,
both images must already exist locally; use `--init-image` if the tpotinit image
has a different name from the standalone Compose default.

`./docker/_tests/run.sh sensor_heartbeat` tests the HIVE's real HTTP input and
Elasticsearch outputs with the local official images pinned by the Dockerfiles,
plus a local tpotinit image for its retention job. The standalone test accepts
`--tpotinit-image IMAGE` to override that tool image.
It verifies authenticated sensor names, separate sensor/receive timestamps, one
current status per sensor, every fifth heartbeat in history, malformed-message
rejections, unchanged normal-event routing and protection against out-of-order
status writes, keyword mappings (including date-like names/tags) and lifecycle
assignment only to history. It runs the actual tpotinit job to check policy and
missing-template creation, preservation of existing templates and unmanaged indices,
and refusal to shorten history retention on restart. The Manager reads more than 1000
real status documents through pagination, keeps attacks and both clocks separate,
normalizes optional null metadata at ingestion and when reading legacy documents,
and deletes only the selected status document while leaving history intact.
The containers use a temporary
internal network without published ports; HTTP requests use the Elasticsearch image's curl.

`./docker/_tests/run.sh sensor_dashboard` uses local Elasticsearch and Kibana images at the Dockerfile
versions (the standalone test's `--image` overrides Kibana). It verifies the shipped dashboard's Painless
runtime fields against current, stale and missing receipt times, version series including unknown versions,
distinct process starts rather than sample counts, and Kibana import plus real data-view field discovery.
It uses a disposable internal network with no published ports and ignores local Compose environment files.
Startup has a minimum allowance of 240 seconds. The browser check is separate: open *T-Pot Sensors*, verify
all five views, and choose a one-minute range; old status rows must remain while old history disappears.

`./docker/_tests/run.sh sensor_parity` checks that a SENSOR's logs reach the HIVE as the HIVE's own: the
39 fixtures go into a HIVE and a SENSOR data folder, the official Logstash image at the Dockerfile version
(the shipped pipelines, the Elasticsearch outputs as files) reads the HIVE's, the local Fluent Bit and nginx
images (`--fluentbit-image`, `--nginx-image`) send the SENSOR's through `lsweb.conf`, and both ways must
equal `golden/logstash_fixtures.jsonl`. Every special case is its own `[OK]` line: lines written before
the HIVE took the SENSOR's format, new files of the ddospot / honeypots globs, Heralding's CSV header, a
2 MB line (skipped, named by Fluent Bit), an invalid byte (U+FFFD on both ways), a 3 MB batch (no 413 /
429), Logstash stopped for 60 s, Fluent Bit and Logstash restarted alone, and a T-Pot start with the
rotation of `clean.sh`, with and without persistence; each line arrives exactly once. A run takes about
6 minutes; `--cases 4,6` runs only some of the cases 1–8 (the early lines and the golden compare always
run). For the other platform build the two images with `docker buildx build --platform linux/amd64
--load -t <test tag>` (never onto the release tags) and pass them with the two options; under emulation
only the timing differs. Docker Desktop on macOS shares only some folders: run it with `TMPDIR` under
your home folder.

`sensor_heartbeat`, `sensor_dashboard` and `sensor_parity` are cross-service source integration tests,
not image-builder smokes: run them separately with the pinned upstream images available locally. The
builder's `-T` does not pull those additional images or run these three tests.

The Conpot test starts all nine deployed templates in one Docker network on
dynamic loopback ports (`--<key>-port` pins one, see `--help`). The probes
compare each answer with the rendered template and the stored identity and
reject Conpot / upstream default strings. The test also checks that the
identity survives a restart, abuses every TCP service with half-open, partial
and oversized frames and expects no container to stay busy afterwards, and
validates the JSON events against the Conpot 1.0 event schema. The OPC UA probe
runs the `asyncua` client of the image inside the container's network namespace.

The EWSPoster test runs the image with its real entrypoint (the loop of
`ews.py` passes) and sends EWS submissions to a local sink container that keeps
every POST. The first pass without Honeytrap, Endlessh, Heralding, IPPHoney
and Cowrie logs sends nothing; then line 1 of the Honeytrap and IPPHoney logs
and three Cowrie sessions (labelled SSH or Telnet) must arrive. A line written
right before the hold marker `data/ews/hold` is still sent by the normal pass
the hold starts with; then EWSPoster writes `data/ews/hold.ack`, its indexes
move on and nothing is sent, also after a restart of the container in the hold;
after the hold only the new line arrives, never those of the hold. A marker older than 30 minutes is ignored, and `docker stop` ends the
container at once. The container needs outbound network access, EWSPoster looks
up the external IP via `api.ipify.org` on every pass.

The Dicompot test additionally requires DCMTK client tools on the host:
`echoscu`, `getscu`, `dcmdump`, and either `setscu` or `storescu`.

The DDoSPot test starts a new container for each group of checks, because the
response budgets are kept in memory and every probe comes from one source
address. It runs with DNS recursion off; `--recursion` adds a check of DNS
recursion over UDP and TCP and needs outbound access to `9.9.9.9:853` and
`149.112.112.112:853`. The host ports are dynamic unless set with
`--chargen-port`, `--dns-port` (UDP), `--dns-tcp-port` (TCP), `--ntp-port` and
`--ssdp-port`.

The p0f test sends HTTP requests from a client container to a listener in the
p0f container and verifies that p0f writes matching `syn` (label
`Linux 4.19 or newer`) and `http request` JSON events, but no `syn` for
connections the p0f container opens itself, also from an address added after
p0f started. It then scans the p0f container with `nmap -sS` and
masscan and expects both to be recognised as tools; the scanners are installed
with apk, so this part needs network access (`--skip-scanners` leaves it out).
The Linux SYN has to carry `os_family`, `os_confidence` and `os_samples` from the
`conf` field of `p0f.fp`, the scanners `os_family: Scanner`, and p0f has to refuse
a `p0f.fp` with malformed `conf` or `ua_family` fields. HTTP requests with a
Windows, Android, forged Chrome, curl, FreeBSD, non-UTF-8 and proxied
(X-Forwarded-For) User-Agent check `ua_os`, `ua_os_mismatch`, `ua_dishonest`,
`user_agent` and `http_proxy`. Finally the offline mode
(`docker run <image> -r <pcap>`) has to write only NDJSON (nothing else on
stderr unless there is an error), with the
time stamps of the pcap, fingerprint SYNs with 802.1Q and QinQ tags, and honour a BPF filter.

The RDPHoneypot test also verifies that `server.pem` is written to the
persistent cert volume and remains unchanged after a container restart.

The SentryPeer test sends SIP OPTIONS probes over TCP and UDP, verifies SIP
responses, and checks matching JSON events in `sentrypeer.json`.

The Suricata test replays a generated HTTP PCAP and verifies a matching HTTP
event in `eve.json` plus the Suricata runtime log.

The Nginx test starts the web UI read-only with a throwaway certificate and web
user and checks the landing page: 401 with `WWW-Authenticate` and the neutral
error page before the login, the page and its assets behind it with their
Content-Security-Policy, Referrer-Policy and `Cache-Control: no-cache` (once)
while HSTS and X-Frame-Options of the server block stay, and neutral error
pages for 405 and 502 (no Elasticsearch behind `/es/`).

The smoke test also requests the Honey renderer, SVG layers, geometry and gzip-compressed
profiles. With `docker/_tests/tests/nginx.sh --browser`, it opens the freshly built image in
a local test browser using the throwaway login and simulated Elasticsearch replies.
For the source-level checks, use `python3 -m tpotctl.landing --check` (queries),
`python3 -m tpotctl.landing_honey --check` (SVGs and profiles), `node --test docker/nginx/tests/honey.test.cjs`
and `npm --prefix docker/nginx/tests run test:browser` (after `npm --prefix docker/nginx/tests ci`
and installing the Playwright browser). The scientific profile solver is not a build or runtime dependency.

The Redis test runs the image of the Attack Map's `map_redis` read-only and
without a host port, checks PING, SET / GET, uid 2000 and that it keeps its
data in memory only (`/etc/redis.conf`).

## Load and measurement tools (`perf/`)

Unlike the smoke tests, these run on an installed T-Pot host (HIVE or SENSOR)
and `perf/load.py` writes into its `data/`, so use them on test hosts only:
the lines reach Elasticsearch and the Attack Map like real attacks, from the
addresses of others. EWSPoster would send them to the community feed, so
remove it from the compose file and its container (`docker rm -f ewsposter`)
first; `load.py` refuses to start while a container `ewsposter` exists,
running or stopped, or Docker cannot tell. The hold of the checks
(`ews_hold.sh`) is no way around it: it leaves the honeypots of modules it
cannot hold to its caller, and the load writes to all of them.

```bash
sudo python3 docker/_tests/perf/load.py --rate 50 --seconds 900
python3 docker/_tests/perf/measure.py --containers logstash --minutes 15 --interval 10 --out idle.csv
python3 docker/_tests/perf/measure.py --startup --out start.csv
```

`load.py` appends the fixtures of `tpotctl/checks/fixtures` round-robin to the
log files their Logstash inputs read (`--data`, default `~/tpotce/data` of the
user who runs sudo), each with the current time, a token of its own and a
source from a fixed pool of global IPv4 addresses. Honeypots without a log
folder are left out and named. `measure.py` samples the largest process's
RSS (host `/proc` of the PIDs `docker top` names), the memory and CPU of
`docker stats` and, for Logstash, the used heap of its API into a CSV file and
prints mean and maximum per container. `--startup` gives the seconds from the
start of tpotinit to the marks of `STARTUP_MARKS` in the containers' logs and to
the start of Logstash. Their tests are `tpotctl/tests/test_perf_tools.py`.

## Conventions

- Put one executable test script per honeypot in `tests/<service>.sh`.
- Source `lib/common.sh` for Docker, Compose, cleanup, and artifact helpers.
- If container-owned artifacts need ownership repair, define `test_release_artifacts`;
  it runs after Compose teardown. A nonzero return preserves artifacts and fails cleanup.
- Use temporary directories under `/tmp` for logs and downloads.
- Bind host ports to loopback by default and prefer dynamic host ports.
- Fail with a clear image build hint when the target image is missing.

Ciscoasa v2 uses dynamic host ports by default and probes HTTPS, AnyConnect, ASDM, JSON credentials, inert uploads and IKE on both UDP listeners. Its identity is checked again after restart.

### Dionaea 0.12.5

The Dionaea smoke test uses only the Python standard library. It checks that nothing listens on 42/tcp (the mirror service is not enabled) and TFTP
responses, passive and active FTP uploads, sample store with mode 0440, and
SMB2 2.02/2.10 with NTLMv1/v2: rejected logins must appear in JSON and SQLite
with username, domain, workstation, dialect and variant, and empty passwords.
Runtime logs must contain no traceback or loader error, and `dionaea-errors.log`
must have no `-critical:` line and no warning message more than 5 times (a summary
warning once per started minute of the run plus one); the test checks that the
shipped `dionaea.cfg` has `critical` in `errors.levels`. The test turns the default log on in its copy of `dionaea.cfg`; after dionaea stopped, `dionaea.log`
must have the three lines of the storage limits as whole messages, once with
`DIONAEA_STREAMDUMPER_MAX_SIZE`, `DIONAEA_STREAMDUMPER_MAX_FILES` and
`DIONAEA_STORE_MAX_SIZE` set (`streamdumper: max_size 48 MiB (from
DIONAEA_STREAMDUMPER_MAX_SIZE)`, ...) and once, in a second start without them,
with the values T-Pot ships (`streamdumper: max_size 2048 MiB (from dionaea.cfg)`,
`streamdumper: max_files 200000 (from dionaea.cfg)`, `store: max_size 1024 MiB
(from store.yaml)`). An image that does not write these lines fails the test.

To test a change of the fork before it is tagged, build from a local checkout of
the pinned commit (`DIONAEA_COMMIT` of `docker/dionaea/Dockerfile`):

```sh
docker build --build-context dionaea-src=<path to a checkout of the fork> \
  -t dtagdevsec/dionaea:24.04.2 docker/dionaea
./docker/_tests/run.sh dionaea
```

The default source stage clones [telekom-security/dionaea](https://github.com/telekom-security/dionaea)
and checks tag `0.12.5` against `DIONAEA_COMMIT`. This release applies the download
destination policy to emulated outbound connections and profile-shell callbacks;
closed or released children produce no parent-child connection link.

`./docker/_tests/tests/dionaea.sh --self-test-warnings` checks without Docker how the
test counts warnings (a summary whose last text holds the words of a summary is one
key); the full run does the same check as well.

The ewsposter compatibility helper uses the installed reader and sample checker,
with a stub for message output. Run it against functional-suite artifacts;
the database and sample mounts are read-only and networking is disabled:

```sh
docker run --rm --network none --read-only --tmpfs /tmp \
  -e PYTHONPATH=/opt/ewsposter \
  -v "$PWD/docker/_tests/lib/dionaea_ewsposter.py:/compatibility.py:ro" \
  -v "$DIONAEA_ARTIFACTS:/fixture:ro" \
  --entrypoint python3 dtagdevsec/ewsposter:24.04.2 /compatibility.py \
  --sqlite /fixture/var-log/dionaea.sqlite \
  --binaries /fixture/var-dionaea/binaries
```
