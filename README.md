# T-Pot - The All In One Multi Honeypot Platform

> **Notice:** The branch dev-24.04.2 is no longer developed. Its successor is T-Pot 27.03, available only as a fresh install: https://github.com/telekom-security/tpotce/tree/main

![T-Pot](doc/tpotsocial.png)

T-Pot is the all in one, optionally distributed, multiarch (amd64, arm64) honeypot platform, supporting 20+ honeypots and countless visualization options using the Elastic Stack, animated live attack maps and lots of security tools to further improve the deception experience.
<br><br>

# TL;DR
1. Meet the [system requirements](#system-requirements). The T-Pot installation needs at least 8-16 GB RAM, 128 GB free disk space as well as a working (outgoing non-filtered) internet connection.
2. [Download](#choose-your-distro) or prepare a dedicated Debian 13 host or VM. [Raspberry Pi OS](#raspberry-pi-4-8gb-support) is supported for T-Pot Mobile only.
3. Install the ISO with as minimal packages / services as possible (`ssh` required)
4. On Debian, install `curl` if it is not already present: `$ sudo apt install curl`
5. Run installer as non-root from `$HOME`:
```
env bash -c '
  installer=$(mktemp) || exit
  cleanup() { result=$?; rm -f -- "$installer" || result=1; exit "$result"; }
  trap cleanup EXIT
  curl -fsSL https://github.com/telekom-security/tpotce/raw/master/install.sh -o "$installer" &&
    bash "$installer" "$@"
' --
```
   * It installs what it needs to start (git, Ansible, the Python packages of `tpot`) and opens the installer assistant: system check, edition, web user, first settings, a review of what changes, then the installation with its progress. Reboot at the end.
   * The download is a private temporary file, removed on exit. Passing the entire installer to `bash -c "$(curl ...)"` no longer fits Linux's single-argument limit; use the command above instead. Download and installer failures retain their exit status.

<!-- TOC -->
- [T-Pot - The All In One Multi Honeypot Platform](#t-pot---the-all-in-one-multi-honeypot-platform)
- [TL;DR](#tldr)
- [Disclaimer](#disclaimer)
- [Technical Concept](#technical-concept)
  - [Honeypots and Tools](#honeypots-and-tools)
  - [Technical Architecture](#technical-architecture)
  - [Services](#services)
  - [User Types](#user-types)
- [System Requirements](#system-requirements)
  - [Running in a VM](#running-in-a-vm)
  - [Running on Hardware](#running-on-hardware)
  - [Running in a Cloud](#running-in-a-cloud)
  - [Required Ports](#required-ports)
  - [LLM-Based Honeypots](#llm-based-honeypots)
    - [Beelzebub](#beelzebub)
    - [Galah](#galah)
    - [Ollama](#ollama)
    - [ChatGPT](#chatgpt)
  - [Ddospot, the DDoS Reflection Honeypot](#ddospot-the-ddos-reflection-honeypot)
    - [How reflection attacks work](#how-reflection-attacks-work)
    - [Attackers and victims](#attackers-and-victims)
    - [Answer budget](#answer-budget)
    - [DNS](#dns)
    - [Personas](#personas)
    - [Before you enable it](#before-you-enable-it)
  - [Cowrie Personas](#cowrie-personas)
- [System Placement](#system-placement)
- [Installation](#installation)
  - [Choose your distro](#choose-your-distro)
  - [Raspberry Pi 4 (8GB) Support](#raspberry-pi-4-8gb-support)
  - [Migrating to a Supported Debian Host](#migrating-to-a-supported-debian-host)
  - [T-Pot ISO (preview)](#t-pot-iso-preview)
  - [Get and install T-Pot](#get-and-install-t-pot)
  - [Unattended Installation](#unattended-installation)
  - [Testing a Branch](#testing-a-branch)
  - [macOS \& Windows](#macos--windows)
  - [Installation Types](#installation-types)
    - [Standard / Hive](#standard--hive)
    - [Distributed](#distributed)
  - [Uninstall T-Pot](#uninstall-t-pot)
- [First Start](#first-start)
  - [Standalone First Start](#standalone-first-start)
  - [Distributed Deployment](#distributed-deployment)
    - [Sensor Logs](#sensor-logs)
    - [Sensor Heartbeats](#sensor-heartbeats)
    - [Planning and Certificates](#planning-and-certificates)
    - [Deploying Sensors](#deploying-sensors)
    - [Sensor Status](#sensor-status)
    - [Removing Sensors](#removing-sensors)
  - [Community Data Submission](#community-data-submission)
  - [Opt-In HPFEEDS Data Submission](#opt-in-hpfeeds-data-submission)
- [Remote Access and Tools](#remote-access-and-tools)
  - [SSH](#ssh)
  - [T-Pot Landing Page](#t-pot-landing-page)
  - [Kibana Dashboard](#kibana-dashboard)
  - [Attack Map](#attack-map)
  - [Cyberchef](#cyberchef)
  - [Elasticvue](#elasticvue)
- [Configuration](#configuration)
  - [The T-Pot Manager (tpot)](#the-t-pot-manager-tpot)
    - [What depends on the host and the edition](#what-depends-on-the-host-and-the-edition)
    - [True colours over SSH](#true-colours-over-ssh)
  - [T-Pot Config File](#t-pot-config-file)
  - [Customize T-Pot Honeypots and Services](#customize-t-pot-honeypots-and-services)
  - [Honeytrap Downloads](#honeytrap-downloads)
- [Maintenance](#maintenance)
  - [The T-Pot Scripts](#the-t-pot-scripts)
  - [General Updates](#general-updates)
  - [Automatic Updates (Debian)](#automatic-updates-debian)
  - [Update Script](#update-script)
  - [Elastic Stack Upgrades](#elastic-stack-upgrades)
  - [Updating From an Older Release](#updating-from-an-older-release)
  - [Restore Script](#restore-script)
  - [Build the Images Yourself](#build-the-images-yourself)
  - [Daily Reboot](#daily-reboot)
  - [Known Issues](#known-issues)
    - [Docker Images Fail to Download](#docker-images-fail-to-download)
    - [T-Pot Networking Fails](#t-pot-networking-fails)
    - [Update Script Loops](#update-script-loops)
  - [Start T-Pot](#start-t-pot)
  - [Stop T-Pot](#stop-t-pot)
  - [T-Pot Data Folder](#t-pot-data-folder)
  - [Log Persistence](#log-persistence)
  - [Kibana Objects](#kibana-objects)
  - [Factory Reset](#factory-reset)
  - [Show Containers and Images](#show-containers-and-images)
  - [Blackhole](#blackhole)
  - [Add Users to Nginx (T-Pot WebUI)](#add-users-to-nginx-t-pot-webui)
  - [Import and Export Kibana Objects](#import-and-export-kibana-objects)
    - [Export](#export)
    - [Import](#import)
- [Troubleshooting](#troubleshooting)
  - [Logs](#logs)
  - [RAM and Storage](#ram-and-storage)
- [Contact](#contact)
  - [Issues](#issues)
  - [Discussions](#discussions)
- [Licenses](#licenses)
- [Credits](#credits)
  - [The developers and development communities of](#the-developers-and-development-communities-of)
  - [**The following companies and organizations**](#the-following-companies-and-organizations)
  - [**And of course ***YOU*** for joining the community!**](#and-of-course-you-for-joining-the-community)
- [Testimonials](#testimonials)
- [Thank you 💖](#thank-you-)
<!-- TOC -->
<br><br>

# Disclaimer
- You install and run T-Pot within your responsibility. Choose your deployment wisely as a system compromise can never be ruled out.
- For fast help research the [Issues](https://github.com/telekom-security/tpotce/issues) and [Discussions](https://github.com/telekom-security/tpotce/discussions).
- The software is designed and offered with best effort in mind. As a community and open source project it uses lots of other open source software and may contain bugs and issues. Report responsibly.
- Honeypots - by design - should not host any sensitive data. Make sure you don't add any.
- By default, your data is submitted to [Sicherheitstacho](https://www.sicherheitstacho.eu/start/main). You can disable this in the config (`~/tpotce/docker-compose.yml`) by [removing](#community-data-submission) the `ewsposter` section. But in this case sharing really is caring!
<br><br>

# Technical Concept
T-Pot's main components live in the `tpotinit` Docker image. From 24.04.2, Debian 13 is the only supported general-purpose host platform; Raspberry Pi OS Lite 64-bit is supported for T-Pot Mobile only (see [host support](#choose-your-distro)). Containers depend on the host kernel and networking, so T-Pot runs on Linux only (no Docker Desktop, no WSL2, see [macOS & Windows](#macos--windows)). T-Pot uses [docker](https://www.docker.com/) and [docker compose](https://docs.docker.com/compose/) to reach its goal of running as many honeypots and tools as possible simultaneously and thus utilizing the host's hardware to its maximum.
<br><br>

## Honeypots and Tools
- T-Pot offers docker images for the following honeypots:<br>
[adbhoney](https://github.com/telekom-security/ADBHoney),
[beelzebub](https://github.com/beelzebub-labs/beelzebub),
[ciscoasa](https://github.com/telekom-security/ciscoasa_honeypot),
[citrixhoneypot](https://github.com/telekom-security/citrixhoneypot),
[conpot](http://conpot.org/),
[cowrie](https://github.com/cowrie/cowrie),
[ddospot](https://github.com/telekom-security/ddospot),
[dicompot](https://github.com/nsmfoo/dicompot),
[dionaea](https://github.com/telekom-security/dionaea),
[elasticpot](https://gitlab.com/bontchev/elasticpot),
[endlessh](https://github.com/telekom-security/endlessh),
[galah](https://github.com/0x4D31/galah),
[go-pot](https://github.com/ryanolee/go-pot),
[glutton](https://github.com/mushorg/glutton),
[h0neytr4p](https://github.com/telekom-security/h0neytr4p),
[hellpot](https://github.com/telekom-security/hellpot),
[heralding](https://github.com/telekom-security/heralding),
[honeyaml](https://github.com/telekom-security/honeyaml),
[honeypots](https://github.com/qeeqbox/honeypots),
[honeytrap](https://github.com/telekom-security/honeytrap/),
[ipphoney](https://gitlab.com/bontchev/ipphoney),
[log4pot](https://github.com/thomaspatzke/Log4Pot),
[mailoney](https://github.com/telekom-security/mailoney),
[medpot](https://github.com/schmalle/medpot),
[miniprint](https://github.com/telekom-security/miniprint),
[redishoneypot](https://github.com/telekom-security/redishoneypot),
[rdphoneypot](https://gitlab.com/bontchev/rdphoneypot),
[sentrypeer](https://github.com/SentryPeer/SentryPeer),
[wordpot](https://github.com/telekom-security/wordpot)

Alongside the following tools:
* [Autoheal](https://github.com/willfarrell/docker-autoheal) a tool to automatically restart containers with failed healthchecks.
* [Cyberchef](https://gchq.github.io/CyberChef/) a web app for encryption, encoding, compression and data analysis.
* [Elastic Stack](https://www.elastic.co/videos) to beautifully visualize all the events captured by T-Pot.
* [Elasticvue](https://github.com/cars10/elasticvue/) a web front end for browsing and interacting with an Elasticsearch cluster.
* [T-Pot-Attack-Map](https://github.com/telekom-security/t-pot-attack-map) a beautifully animated attack map for T-Pot.
* [P0f](https://lcamtuf.coredump.cx/p0f3/) is a tool for purely passive traffic fingerprinting.
* [Suricata](https://suricata.io/) a Network Security Monitoring engine.

... to give you the best out-of-the-box experience possible and an easy-to-use multi-honeypot system.
<br><br>


## Technical Architecture
![Architecture](doc/architecture.png)

The source code and configuration files are fully stored in the T-Pot GitHub repository. The docker images are built and preconfigured for the T-Pot environment. 

The individual Dockerfiles and configurations are located in the [docker folder](https://github.com/telekom-security/tpotce/tree/master/docker).
<br><br>

## Services
T-Pot offers a number of services which are basically divided into five groups:
1. System services provided by the OS
    * SSH for secure remote access.
2. Elastic Stack
    * Elasticsearch for storing events.
    * Logstash (on the hive) for ingesting the events of the hive and of its sensors into Elasticsearch.
    * Kibana for displaying events on beautifully rendered dashboards.
3. Tools
    * NGINX provides secure remote access (reverse proxy) to Kibana, CyberChef, Elasticvue, GeoIP AttackMap and allows for T-Pot sensors to securely transmit event data to the T-Pot hive.
    * Fluent Bit sends the honeypot logs and a heartbeat of a T-Pot sensor to the T-Pot hive.
    * CyberChef a web app for encryption, encoding, compression and data analysis.
    * Elasticvue a web front end for browsing and interacting with an Elasticsearch cluster.
    * T-Pot Attack Map a beautifully animated attack map for T-Pot.
4. Honeypots
    * A selection of the 23 available honeypots based on the selected `docker-compose.yml`.
5. Network Security Monitoring (NSM)
    * P0f is a tool for purely passive traffic fingerprinting. T-Pot ships its own fingerprints with an OS family and a confidence from public datasets (`os_family`, `os_confidence`), flags clients whose User-Agent names another OS than their TCP stack (`ua_os_mismatch`, dashboard **P0f**), and the image also reads pcap files: `docker run --rm -v "$PWD:/pcap:ro" dtagdevsec/p0f:24.04.2 -r /pcap/capture.pcap` prints the results as JSON (add `--user "$(id -u):$(id -g)"` for pcaps only you can read, the container runs as uid 2000). Connections the T-Pot host opens itself are not fingerprinted.
    * Suricata a Network Security Monitoring engine.
<br><br>

## User Types
During the installation and during the usage of T-Pot there are two different types of accounts you will be working with. Make sure you know the differences of the different account types, since it is **by far** the most common reason for authentication errors.

| Service          | Account Type | Username / Group | Description                                                        |
|:-----------------|:-------------|:-----------------|:-------------------------------------------------------------------|
| SSH              | OS           | `<OS_USERNAME>`  | The user you chose during the installation of the OS.              |
| Nginx            | BasicAuth    | `<WEB_USER>`     | `<web_user>` you chose during the installation of T-Pot.           |
| CyberChef        | BasicAuth    | `<WEB_USER>`     | `<web_user>` you chose during the installation of T-Pot.           |
| Elasticvue       | BasicAuth    | `<WEB_USER>`     | `<web_user>` you chose during the installation of T-Pot.           |
| Geoip Attack Map | BasicAuth    | `<WEB_USER>`     | `<web_user>` you chose during the installation of T-Pot.           |
| T-Pot            | OS           | `tpot`           | `tpot` (uid / gid `2000`) is reserved for the containers, no login. |
| T-Pot Logs       | BasicAuth    | `<LS_WEB_USER>`  | `LS_WEB_USER` are automatically managed.                           |


<br><br>

# System Requirements

Use a dedicated Debian 13 host or VM without unrelated production services. T-Pot changes host networking, firewall settings and packages. Depending on the hive / sensor role, installing on [real hardware](#running-on-hardware), in a [virtual machine](#running-in-a-vm) or other environments there are different requirements regarding RAM, storage and network. Raspberry Pi OS Lite 64-bit is supported for T-Pot Mobile only. Adjusting `~/tpotce/docker-compose.yml` and `~/tpotce/.env` does not replace the host requirements.
<br><br>

| T-Pot Type | RAM  | Storage   | Description                                                                                      |
|:-----------|:-----|:----------|:-------------------------------------------------------------------------------------------------|
| Hive       | 16GB | 256GB SSD | As a rule of thumb, the more honeypots, sensors & data, the more RAM and storage is needed.      |
| Sensor     | 8GB  | 128GB SSD | Since honeypot logs are persisted (~/tpotce/data) for 30 days, storage depends on attack volume. |

A **Sensor** no longer runs Logstash, whose Java process alone took about 1.6 GiB of RAM there. Fluent Bit sends its logs instead, within a container limit of 512 MB, and keeps what the **Hive** has not taken yet on disk (up to `TPOT_SENSOR_BUFFER_MB`, 512 MB by default, see [Sensor Logs](#sensor-logs)). The **Hive** now parses and enriches the events of its sensors as well, so its CPU load grows with the event rate of its sensors.

T-Pot does require ...
- an IPv4 address via DHCP or statically assigned
- a working, non-proxied, internet connection
... for a successful installation and operation.
<br><br>
*If you need proxy support or otherwise non-standard features, check the Debian and / or [Docker documentation](https://docs.docker.com/).*
<br><br>

## Running in a VM
Run T-Pot in a dedicated [Debian 13](#choose-your-distro) VM. Booting Debian in a VM alone does not verify T-Pot's host kernel and network requirements. The following hypervisors were tested / reported to work:
* [UTM (Intel & Apple Silicon)](https://mac.getutm.app/)
* [VirtualBox](https://www.virtualbox.org/)
* [VMWare Fusion](https://www.vmware.com/products/desktop-hypervisor/workstation-and-fusion) and [VMWare Workstation](https://www.vmware.com/products/desktop-hypervisor/workstation-and-fusion)
* KVM is reported to work as well.

***Some configuration / setup hints:***
- While Intel versions run stable, Apple Silicon (arm64) support has known issues which in UTM may require switching `Display` to `Console Only` during initial installation of the OS and afterwards back to `Full Graphics`.
- During configuration you may need to enable promiscuous mode for the network interface in order for suricata and p0f to work properly.
- If you want to use a wifi card as a primary NIC for T-Pot, please be aware that not all network interface drivers support all wireless cards. In VirtualBox e.g. you have to choose the *"MT SERVER"* model of the NIC.
<br><br>

## Running on Hardware
Check the hardware compatibility of [Debian 13](#choose-your-distro) (Raspberry Pi OS for T-Pot Mobile) and test T-Pot's kernel, firewall, NIC and storage requirements before investing in dedicated hardware. OS hardware support alone is not enough to verify honeypot operation.
<br><br>

## Running in a Cloud
T-Pot is tested on and known to run on ...
* Telekom OTC using the post install method
... others may work, but remain untested. 

Some users report working installations on other clouds and hosters, i.e. Azure and GCP. Hardware requirements may be different. If you are unsure you should research [issues](https://github.com/telekom-security/tpotce/issues) and [discussions](https://github.com/telekom-security/tpotce/discussions) and run some functional tests. With T-Pot 24.04.0 and forward we made sure to remove settings that were known to interfere with cloud based installations. 
<br><br>

## Required Ports
Besides the ports generally needed by the OS, i.e. obtaining a DHCP lease, DNS, etc. T-Pot will require the following ports for incoming / outgoing connections. Review the [T-Pot Architecture](#technical-architecture) for a visual representation. Also some ports will show up as duplicates, which is fine since used in different editions.

| Port                                                                                                                                                | Protocol | Direction | Description                                                                                         |
|:----------------------------------------------------------------------------------------------------------------------------------------------------|:---------|:----------|:----------------------------------------------------------------------------------------------------|
| 80, 443                                                                                                                                             | tcp      | outgoing  | T-Pot Management: Install, Updates, Logs (i.e. OS, GitHub, DockerHub, Sicherheitstacho, etc.        |
| 11434                                                                                                                                               | tcp      | outgoing  | LLM based honeypots: Access your Ollama installation                                                |
| 853                                                                                                                                                 | tcp      | outgoing  | Ddospot DNS over TLS to Quad9 (with DDOSPOT_DNS_RECURSION=on, the default)                          |
| 64294                                                                                                                                               | tcp      | incoming  | T-Pot Management: Sensor data transmission (Fluent Bit) to hive (through NGINX reverse proxy) to 127.0.0.1:64305 |
| 64295                                                                                                                                               | tcp      | incoming  | T-Pot Management: Access to SSH                                                                     |
| 64297                                                                                                                                               | tcp      | incoming  | T-Pot Management Access to NGINX reverse proxy                                                      |
| 5555                                                                                                                                                | tcp      | incoming  | Honeypot: ADBHoney                                                                                  |
| 22, 23, 389, 445, 1433, 1883, 2222, 3306, 3389, 5432, 5900, 6379, 8000, 8081, 8888, 11211                                                           | tcp      | incoming  | Honeypot: Beelzebub (LLM edition, LLM required; added to another edition it publishes 22 only)      |
| 500, 4500                                                                                                                                           | udp      | incoming  | Honeypot: CiscoASA                                                                                  |
| 8443                                                                                                                                                | tcp      | incoming  | Honeypot: CiscoASA                                                                                  |
| 443                                                                                                                                                 | tcp      | incoming  | Honeypot: CitrixHoneypot (with the customizer only)                                                 |
| 102, 502, 1025, 2404, 4840, 5094, 10001, 20000, 48898, 50100                                                                                        | tcp      | incoming  | Honeypot: Conpot                                                                                    |
| 161, 623, 3671, 47808, 48899                                                                                                                        | udp      | incoming  | Honeypot: Conpot                                                                                    |
| 22, 23                                                                                                                                              | tcp      | incoming  | Honeypot: Cowrie                                                                                    |
| 19, 53, 123, 1900                                                                                                                                   | udp      | incoming  | Honeypot: Ddospot (Tarpit edition)                                                                  |
| 53                                                                                                                                                  | tcp      | incoming  | Honeypot: Ddospot (Tarpit edition)                                                                  |
| 104, 11112                                                                                                                                          | tcp      | incoming  | Honeypot: Dicompot                                                                                  |
| 20, 21, 81, 135, 445, 1433, 1723, 1883, 3306, 27017                                                                                             | tcp      | incoming  | Honeypot: Dionaea                                                                                   |
| 69                                                                                                                                                  | udp      | incoming  | Honeypot: Dionaea                                                                                   |
| 9200                                                                                                                                                | tcp      | incoming  | Honeypot: Elasticpot                                                                                |
| 22                                                                                                                                                  | tcp      | incoming  | Honeypot: Endlessh (Tarpit edition)                                                                 |
| 80, 443, 8080, 8443                                                                                                                                 | tcp      | incoming  | Honeypot: Galah (LLM edition, LLM required)                                                         |
| 8080                                                                                                                                                | tcp      | incoming  | Honeypot: Go-pot (Tarpit edition)                                                                   |
| 80, 443, 2087                                                                                                                                       | tcp      | incoming  | Honeypot: H0neytr4p                                                                                 |
| 80                                                                                                                                                  | tcp      | incoming  | Honeypot: Hellpot (Tarpit edition)                                                                  |
| 110, 143, 389, 636, 990, 993, 995, 1080, 5432, 5900, 8883                                                                                           | tcp      | incoming  | Honeypot: Heralding ¹                                                                               |
| 3000                                                                                                                                                | tcp      | incoming  | Honeypot: Honeyaml                                                                                  |
| 21, 22, 23, 25, 53, 80, 110, 123, 143, 161, 389, 443, 445, 631, 1080, 1433, 1521, 3306, 3389, 5060, 5432, 5900, 6379, 6667, 8080, 9100, 9200, 11211 | tcp      | incoming  | Honeypot: qHoneypots (Mini edition)                                                                 |
| 67, 5060                                                                                                                                            | udp      | incoming  | Honeypot: qHoneypots (Mini edition)                                                                 |
| 631                                                                                                                                                 | tcp      | incoming  | Honeypot: IPPHoney                                                                                  |
| 25565                                                                                                                                               | tcp      | incoming  | Honeypot: Log4Pot (Mobile edition)                                                                  |
| 25, 465, 587                                                                                                                                        | tcp      | incoming  | Honeypot: Mailoney                                                                                  |
| 2575                                                                                                                                                | tcp      | incoming  | Honeypot: Medpot                                                                                    |
| 8000, 9100                                                                                                                                          | tcp      | incoming  | Honeypot: Miniprint                                                                                 |
| 6379                                                                                                                                                | tcp      | incoming  | Honeypot: Redishoneypot                                                                             |
| 3389                                                                                                                                                | tcp      | incoming  | Honeypot: RDPHoneypot                                                                               |
| 5060                                                                                                                                                | tcp/udp  | incoming  | Honeypot: SentryPeer                                                                                |
| 8080                                                                                                                                                | tcp      | incoming  | Honeypot: Wordpot                                                                                   |

¹ The Tarpit edition has no Mailoney, there Heralding also takes 21, 23, 25, 443, 445, 465, 587, 1433, 1883, 3306, 3389 and 6379 (tcp) and 5060 (tcp / udp).

The ports are those of the standard edition (`compose/standard.yml`), a honeypot it does not run is listed with the edition it belongs to. Honeytrap (standard edition) and Glutton (with the customizer) publish no port of their own: Honeytrap takes unused TCP ports, Glutton unused IPv4 TCP and UDP ports. Glutton also protects published Compose ports, T-Pot's reserved ports and normal host listeners (see [Glutton catch-all](#glutton-catch-all)).

Ports and availability of SaaS services may vary based on your geographical location.

For some honeypots to reach full functionality (i.e. Cowrie or Log4Pot) outgoing connections are necessary as well, in order for them to download the attacker's malware. Please see the individual honeypot's documentation to learn more by following the [links](#technical-concept) to their repositories.

## LLM-Based Honeypots
We think LLM-Based Honeypots mark the **beginning** of a game change for the deception / honeypot field. Consequently, starting with the release of **T-Pot 24.04.1**, two LLM-based honeypots, **Beelzebub** and **Galah**, have been introduced. These honeypots require an installation of **Ollama**, which needs to be configured in the [T-Pot configuration file](#t-pot-config-file). You can also adjust the settings in this file for **ChatGPT** support, Beelzebub takes the API key from `BEELZEBUB_LLM_API_KEY` and Galah from `GALAH_LLM_API_KEY`.<br><br>
Follow the links in the [Honeypots and Tools](#honeypots-and-tools) section to find out more about **Beelzebub** and **Galah**.

### Beelzebub
Beelzebub is configured through these settings in `~/tpotce/.env`:

| Setting                  | Description                                                                                          |
| :----------------------- | :--------------------------------------------------------------------------------------------------- |
| `BEELZEBUB_LLM_PROVIDER` | `ollama` or `openai`                                                                                 |
| `BEELZEBUB_LLM_MODEL`    | The model served by the provider, `llama3.1:8b` (Ollama, recommended, see [Ollama](#ollama)) or i.e. `gpt-4o-mini` (OpenAI) |
| `BEELZEBUB_LLM_HOST`     | Full URL of the chat endpoint, i.e. `http://ollama.local:11434/api/chat`, empty for the provider default |
| `BEELZEBUB_LLM_API_KEY`  | Only required for `openai`                                                                           |

In the LLM edition Beelzebub publishes every prepared service that Galah does not use: SSH with LLM (`22`), a static SSH service (`2222`), Telnet (`23`), LDAP (`389`), SMB (`445`), MSSQL (`1433`), MQTT (`1883`), MySQL (`3306`), RDP (`3389`), PostgreSQL with LLM (`5432`), VNC (`5900`), Redis (`6379`), MCP (`8000`), HTTP (`8081`, `8888`) and Memcached (`11211`). Its HTTP services on `80` and `8080` stay closed, Galah has `80`, `443`, `8080` and `8443` there. Beelzebub and Galah belong to the LLM edition (the group *LLM honeypots* of the customizer): added to another edition the customizer warns, they need an LLM and Beelzebub only publishes `22` there, its other ports would meet other honeypots. To publish more there, add the port to the `beelzebub` service of `~/tpotce/docker-compose.yml` (or with `p` in the customizer) and make sure no other honeypot uses it.

### Galah
Galah is configured through the `GALAH_LLM_*` settings in `~/tpotce/.env`. Besides Ollama and OpenAI it supports Anthropic, Google AI, GCP Vertex AI and Cohere, see the comments in `~/tpotce/.env`. Galah listens on `80`, `8080` (HTTP) and `443`, `8443` (TLS with a self-signed certificate created on the first start). Requests for `/` are answered with a static page, all other requests are forwarded to the LLM and the responses are cached for 24 hours.

### Ollama
To set up and run **Ollama**, refer to the [Ollama GitHub repository](https://github.com/ollama/ollama) for instructions, then pull the model on it (`ollama pull llama3.1:8b`) and let it listen on an address the containers reach. Ollama has no authentication: run it on a host or interface the internet does not reach, or on the T-Pot host bound only to an address of one of its Docker bridges (`tpot llm detect` looks there), never `OLLAMA_HOST=0.0.0.0` on a T-Pot that faces the internet. T-Pot sets **`llama3.1:8b`** for Beelzebub and Galah (`BEELZEBUB_LLM_MODEL`, `GALAH_LLM_MODEL`):

| Model           | Size     | Use                                                                                                                       |
| :-------------- | :------- | :------------------------------------------------------------------------------------------------------------------------ |
| `llama3.1:8b`   | ~5 GB    | The default. Of the small models it answers shell commands and HTTP requests most believably, runs on a CPU with 8 GB RAM |
| `llama3.2:3b`   | ~2 GB    | Little RAM, i.e. a Raspberry Pi, quicker, but the answers give the honeypot away sooner                                   |
| `qwen3:30b-a3b` | ~18 GB   | Best quality if the RAM is there; a mixture of experts (3B active), so still quick on a CPU                               |
| `gpt-4o-mini`   | (cloud)  | With `openai` as provider, costs per request                                                                              |

The choice follows a 2026 study of LLM based SSH honeypots ([arXiv 2608.18686](https://arxiv.org/html/2608.18686)), in which Llama 3.1 8B was the best of the small models with a structured prompt, and the [Beelzebub FAQ](https://beelzebub.ai/faq/), which names the Llama 3 models. On a CPU an answer takes a few seconds, attackers notice that sooner than with a GPU (i.e. a **Nvidia RTX 4060 Ti 16GB** or AMD with ROCm); as a general rule with LLM-based systems, the better and more hardware you use, the more convincing the honeypots get. The *LLM* page of the [`tpot`](#the-t-pot-manager-tpot) menu finds an Ollama, lists its models and sends a test prompt.

### ChatGPT
ChatGPT support for these honeypots will remain untested in relation to T-Pot.
<br><br>

## Ddospot, the DDoS Reflection Honeypot
[Ddospot](https://github.com/telekom-security/ddospot) offers four services and records who sends them requests: CHARGEN (`19/udp`), DNS (`53/udp`, `53/tcp`), NTP (`123/udp`) and SSDP (`1900/udp`). It is part of the Tarpit edition, the [customizer](#customize-t-pot-honeypots-and-services) adds it to other editions. Its data reads differently from that of the other honeypots: during an attack, the address in the packets Ddospot receives is not the one of the attacker.

### How reflection attacks work
UDP has no handshake. A server that receives a UDP request sends its answer to the source address written in the packet, it cannot tell whether that address belongs to the real sender. In a reflection attack the attacker writes the address of its victim as the source of small requests and sends them to many servers whose answers are larger than the requests, the *reflectors*. All of them answer the victim, which receives traffic it never asked for, from servers it does not know, while the attacker stays hidden behind them.

For Ddospot this means: the source address of the requests it receives during an attack is the **victim**, not the attacker. The attacker itself does not appear in these packets. Ddospot records such addresses as victims and keeps its own answers to them within a small [answer budget](#answer-budget).

### Attackers and victims
Ddospot sorts every source address into one of two roles:
- **Attackers (scanners)** search the internet for reflectors from their real address, i.e. research projects, search engines for internet services, or someone who looks for servers to use in an attack. They send a few packets and expect an answer.
- **Victims** are the forged source addresses of an attack. They show up as many packets from one address, or from many addresses of one network, mostly to the same service.

A new source is held for 60 seconds before Ddospot decides. During that time it gets answers within its budget. A source that stays within its budget is a scanner: Ddospot writes one line with its first request into the log file of the service. A source that sends more packets than its budget is a victim: `targets.log` gets one line when the attack starts (`attack_start`) and one when it ends (`attack_end`), both with the number of packets and the first packet (`first_seen`), the end line also with the last packet (`last_seen`) and the length of the attack (`attack_seconds`). A scanner that later goes beyond its budget is recorded as a victim too. A network (IPv4 /24, IPv6 /48) that sends more packets than its budget gets lines of its own (`net_start`, `net_end`, the end line also with `last_seen` and `attack_seconds`), with the network (`target_net`) and the number of its sources, one per address and service (`sources`). Sources in such a network are not written as scanners. Sources of DNS over TCP are never victims and are written as scanners, also in a blocked network.

Every scanner line has the field `verified`. It is `true` only for DNS over TCP, where the source completed a TCP handshake. Scanners of the UDP services have `verified` `false`: UDP source addresses can be forged, so Ddospot cannot confirm that the source sent the request. They are shown and submitted to the community data submission as scanners like those over TCP, the field `verified` tells them apart in Kibana. A forged address that sends only a few requests stays within its budget and can appear as a scanner, because Ddospot cannot confirm a UDP sender; a filter on `verified: true` in Kibana shows only confirmed scanners (DNS over TCP).

| Role               | What it is                                  | Log file                                                  | `type` in Kibana | Ddospot dashboard section |
| :----------------- | :------------------------------------------ | :-------------------------------------------------------- | :--------------- | :------------------ |
| Attacker (scanner) | source searching for reflectors; UDP addresses are unverified | `chargenpot.log`, `dnspot.log`, `ntpot.log`, `ssdpot.log` | `Ddospot` | Scanners / attackers |
| Victim             | forged source address of an attack          | `targets.log`                                             | `DdospotTarget`  | Reflection victims |

The log files are in `~/tpotce/data/ddospot/log`. Scanners are attackers like those of every other honeypot: they show up in the Attack Map, the attacker panels (source IPs, countries, AS/N, reputation), the attack counts of the T-Pot Manager and the landing page and the [community data submission](#community-data-submission). Sources that go beyond their budget during the hold time, or in a blocked network, are not written as scanners and do not appear in any of these; a scanner that goes beyond its budget later keeps its earlier scanner line and is recorded as a victim too. The single *Ddospot* dashboard keeps these populations in separately filtered sections. *Reflection victims* shows attack starts, victims with their countries and AS/N, services and ports; duration and packet totals use completed attacks, and network totals use completed network observations. Victim events never enter the attacker totals or map.

On an existing installation, updating Kibana objects does not automatically delete the former *Ddospot - Victims* dashboard. Export first, then inspect the proposed removal of old T-Pot objects with `tpot elastic import --prune --dry-run`. This preview covers all obsolete objects, not just Ddospot. For a Ddospot-only cleanup, use Kibana's Saved Objects page to remove only the unchanged victims dashboard identified by the preview, not a bulk prune. An edited dashboard is yours and is retained; removal of an unchanged old dashboard still requires confirmation.

### Answer budget
Every request Ddospot receives counts against these budgets, also one it does not answer (for example an NTP mode the persona does not answer, or an SSDP request without the headers its UPnP daemon needs):

| Budget                                                 | Answered                                  |
| :----------------------------------------------------- | :---------------------------------------- |
| per source address and service                         | the first 5 packets                       |
| per network (IPv4 /24, IPv6 /48), across all services  | the first 20 packets                      |
| all answers together                                   | at most 50 answers and 64 KiB per second  |

The budgets of the source and the network count packets, answered or not: the sixth packet of a source makes it a victim, the 21st packet of a network blocks the network. From then on Ddospot stays silent towards that source or network until 10 minutes have passed without a packet from it, every packet starts the 10 minutes again. Scanners send only a few packets, so they stay within their budget and get answers every time they come back. The tables of sources and networks have a limited size; while they are full, new sources get no answer.

DNS over TCP is counted apart: a TCP connection starts with a handshake, so its source address is the one of the sender. Such a source gets answers to its first 5 queries over TCP, is never a victim and is not counted for its network; the budget of all answers together applies to UDP only. Queries over TCP that go to Quad9 have a share of their own within its rate limit, 2 queries per second with a burst of 5, a query beyond it gets `SERVFAIL`. At most 256 TCP connections are open at a time, 4 of them from one address.

### DNS
With `DDOSPOT_DNS_RECURSION=on`, the default, Ddospot answers DNS queries as a recursive name server: it asks Quad9 (`9.9.9.9`, `149.112.112.112`) over DNS over TLS, which needs outgoing connections to `853/tcp` (see [Required Ports](#required-ports)), checks the certificate of `dns.quad9.net` and caches the answers. The answer budget applies to every answer, the queries to Quad9 have a rate limit of their own (10 per second, burst 20); a query that Quad9 does not answer in time, or one beyond that limit, gets `SERVFAIL`, over UDP and TCP. Choose `on` or `off` on the *Settings* page of the [`tpot`](#the-t-pot-manager-tpot) menu or with `tpot env set DDOSPOT_DNS_RECURSION=off`, then restart T-Pot (`tpot restart`).

With `off`, or while Quad9 cannot be reached (Ddospot checks it once a minute, every 10 seconds while it gets no answer, and prints every change, `docker logs ddospot`), Ddospot refuses queries of class IN (`REFUSED`); `version.bind` is still answered with the version of the persona's name server. UDP answers are kept small: a larger answer is sent with the truncation flag and without records, the client can ask again over TCP and gets the complete answer there.

### Personas
On every start Ddospot takes one coherent host profile and answers as that host on all four services: a release of a Linux distribution (CentOS 6, CentOS 7, Debian 11 or Ubuntu 20.04) with the versions of its NTP daemon, name server and UPnP daemon that belong together. The details of the host are new on every start: host name, LAN address, NTP reference server, UPnP UUIDs, boot time and more. SSDP answers come in the order and with the wait of the UPnP daemon of the persona. The persona of a run is printed at its start (`docker logs ddospot`) and written into every log line (`persona`).

### Before you enable it
Services like these on a public address get noticed: projects that scan the internet record them and may put the address of your T-Pot on their lists, and hosting providers sometimes ask their customers about them. If you are not sure, ask your provider first. If your provider asks: the [answer budget](#answer-budget) limits what Ddospot sends to any address and network, the *Ddospot - Victims* dashboard shows the addresses whose forged requests reached it, and with `DDOSPOT_DNS_RECURSION=off` DNS refuses queries of class IN.
- [Blackhole](#blackhole) (`TPOT_BLACKHOLE=ENABLED`) null routes known mass scanners, so fewer of them see Ddospot and the other honeypots.
- To run the Tarpit edition without Ddospot, leave it out with the [customizer](#customize-t-pot-honeypots-and-services) (*Edition & services* in the `tpot` menu, or `tpot customize --base tarpit --remove ddospot`).
<br><br>

## Cowrie Personas
Cowrie answers on SSH and Telnet as one of 16 systems, its persona: the servers `ubuntu-noble`, `ubuntu-jammy`, `debian-trixie`, `debian-bookworm`, `rhel-9`, `centos-7`, `raspios` and `gpu-ubuntu`, the devices `dlink-dir859`, `tplink-archer-c7`, `zyxel-nas326`, `openwrt`, `qnap-qts`, `synology-dsm`, `ubiquiti-edgerouter-x` and `ipcam`. Each start also draws the identity of that system: host name, release, hardware and uptime. Two settings in `~/tpotce/.env` choose them:
- `COWRIE_PERSONA`: Empty (default) picks one of all personas at random, otherwise the personas to pick from, separated by spaces (i.e. `COWRIE_PERSONA=ubuntu-noble debian-bookworm`).
- `COWRIE_PERSONA_ROTATION`: The days Cowrie keeps its persona (0 to 365). With `0` (default) every start draws a new persona and identity. With i.e. `7` a start within seven days of the draw keeps persona, host name, release, hardware and boot time, so the uptime goes on, as long as `COWRIE_PERSONA` still names the persona. `docker logs cowrie` says why a start drew a new one.

The SSH host keys of each persona and the state of the rotation (`persona-state.json`) are kept in `~/tpotce/data/cowrie/keys`. They stay with `TPOT_PERSISTENCE=off` as well, which only deletes the logs, tty records and downloads of Cowrie on every start (see [Log Persistence](#log-persistence)).

The emulated shell supports line continuation, here-documents and positional arguments in scripts, including quoted `"$@"`; it is not a full shell of the advertised operating system. T-Pot keeps its persona-specific command behavior and bounded arithmetic expansion on top of Cowrie's parser. The optional MalwareBazaar output plugin is disabled by default; upgrading Cowrie does not enable sample uploads.
<br><br>

## Glutton catch-all

Glutton complements the other honeypots by answering on unused IPv4 TCP and UDP ports.
Select it instead of Honeytrap with the customizer (*Edition & services* in the T-Pot
Manager, or `tpot customize --base standard --add glutton --remove honeytrap`).
They cannot run together.

The image uses a pinned Glutton commit, Debian 13 slim and checksummed Zeek Spicy
1.17 packages for amd64 and arm64. It includes upstream's TCP/UDP protocol handlers,
TLS detection, Spicy parsers, reply budgets and storage limits. External producers
remain disabled. The local producer writes one structured event per produced
TCP/UDP session to `data/glutton/log/glutton.log`, after upstream's sanitisation
and event budget. Diagnostic slog messages go to `diagnostic.log` and container
stdout, not into Elasticsearch as attacks. Payloads and samples are stored under
`data/glutton/payloads` and `data/glutton/samples`.

The Glutton dashboard includes transport, protocol stacks, commands, payload
SHA256, scanner attribution, TLS SNI, JA3/JA4, version and ALPN. The session table
also shows duration, frame count and end reason. Missing values mean the session
did not provide that metadata; scanner attribution is heuristic, not verified
identity. Logstash keeps the complete decoded frames in `glutton.decoded` in
`_source`, but does not dynamically index their protocol-dependent shapes.
Base64 payloads and raw TLS ClientHello bytes are likewise not indexed.
Logstash on the HIVE accepts the structured format, from its own logs and from its sensors, and drains legacy logs.

**ewsposter rollout dependency:** the new session format requires
[telekom-security/ewsposter#33](https://github.com/telekom-security/ewsposter/pull/33).
Merge that upstream change and update the ewsposter image pin through the normal
release process before deploying this Glutton update with event submission.
T-Pot carries no ewsposter parser patch or unmerged PR pin. The old parser ignores
the new session records; Kibana ingestion is independent of that PR.
After dashboard changes run `python3 docker/glutton/tools/build_dashboard.py`
(`--check` verifies the generated objects), then regenerate the Kibana manifest
after committing the export.

**tpotinit owns the firewall**, using its own `ip tpot_glutton` nftables table.
Glutton does not add or delete iptables rules, nor change SSH conntrack handling.
The host kernel must support native nftables TPROXY, socket lookup and conntrack.
This is checked by installing the complete ruleset; on failure Glutton refuses to
start, while the other T-Pot services can continue. A working `iptables-nft`
command alone does not prove that the required kernel features are present.

The rules protect SSH (`64295/tcp`), the Web UI (`64297/tcp`), sensor ingest
(`64294/tcp`), T-Pot's reserved ports (`64290-64309`, plus `7634`) and every
explicitly published Compose port, including ranges and UDP. Normal host sockets
take priority dynamically, including services started after Glutton. Compose
bindings with random or unresolved host ports are refused instead of guessed.
Only local IPv4 destinations arriving on the capture interface are candidates;
IPv6, forwarded traffic, other interfaces and loopback are not redirected.

Stopping or killing Glutton closes its transparent listeners. Without a listener,
the native TPROXY rule falls through instead of blackholing the port. tpotinit
removes its own table on shutdown or an edition change; it never flushes the host
ruleset. Exact historical Glutton iptables redirects are removed during migration,
without deleting foreign or modified rules. The image also fixes blocking listener
file descriptors so normal shutdown can interrupt TCP accept and UDP reads.

To test a build, use `docker/_builder/builder.sh -i glutton -a host -T`. The builder
also prepares the tpotinit image needed by the isolated integration test. The test
checks protected TCP/UDP services, dynamically opened sockets, protocol replies,
JSON events, restart, SIGTERM and SIGKILL without modifying the host firewall.

# System Placement
It is recommended to get yourself familiar with how T-Pot and the honeypots work before you start exposing towards the internet. For a quickstart run a T-Pot installation in a virtual machine.
<br><br>
Once you are familiar with how things work you should choose a network you suspect intruders in or from (i.e. the internet). Otherwise T-Pot will most likely not capture any attacks (unless you want to prove a point)! For starters it is recommended to put T-Pot in an unfiltered zone, where all TCP and UDP traffic is forwarded to T-Pot's network interface. To avoid probing for T-Pot's management ports you should put T-Pot behind a firewall and forward all TCP / UDP traffic in the port range of 1-64000 to T-Pot while allowing access to ports > 64000 only from trusted IPs and / or only expose the [ports](#required-ports) relevant to your use-case. If you wish to catch malware traffic on unknown ports you should not limit the ports you forward since glutton and honeytrap dynamically bind any TCP port that is not occupied by other honeypot daemons and thus give you a better representation of the risks your setup is exposed to.
<br><br>

# Installation
[Download](#choose-your-distro) Debian 13, follow the [TL;DR](#tldr) instructions or `git clone` the T-Pot repository and run the installer `~/tpotce/install.sh`. A clean, dedicated host or VM is recommended; an already prepared host must meet the same requirements and be dedicated to T-Pot. Raspberry Pi OS Lite (64-bit) uses the same installer for T-Pot Mobile only. The T-Pot installer will require direct access to the internet as described [here](#required-ports).
<br><br>

## Choose your distro

Starting with T-Pot 24.04.2, the only supported hosts are:

- **Debian GNU/Linux 13**, on x86-64 or arm64, for T-Pot editions.
- **Raspberry Pi OS Lite (64-bit, Debian 13 / Trixie)** for the built-in T-Pot Mobile edition only.

Other operating systems are unsupported from 24.04.2; the installer and updater reject them. An existing T-Pot 24.04.1 installation on Debian can be updated normally. Debian 12 (Bookworm, Raspberry Pi OS Bookworm included) only takes the update to 24.04.2 as a transition; later releases need Debian 13, the way there is the [migration package](#migrating-to-a-supported-debian-host) to a fresh Debian 13 host (Raspberry Pi OS Lite 64-bit / Trixie for T-Pot Mobile). For an existing installation on another operating system, use the [migration package](#migrating-to-a-supported-debian-host) to move supported configuration and identity, optionally with the complete Elasticsearch history and Kibana objects, to a fresh Debian 13 host. Every supported host needs a **64-bit** userland (x86-64 or arm64); a 64-bit kernel does not make a 32-bit Raspberry Pi OS supported. A [T-Pot ISO](#t-pot-iso-preview) based on Debian's netinst is available as a preview to build from source, not as a released download.

**Steps to Follow:**

1. Download Debian 13 for a server or VM, or Raspberry Pi OS Lite 64-bit / Trixie for T-Pot Mobile.
2. During installation choose a **minimum**, **netinstall** or **server** version that will only install essential packages.
3. **Never** install a graphical desktop environment such as Gnome or KDE. T-Pot will fail to work with it due to port conflicts. 
4. Make sure to install SSH, so you can connect to the machine remotely.


| Distribution Name | x64 | arm64 |
|:-------------------|:----|:------|
| [**Debian 13 Network Install**](https://www.debian.org/CD/netinst/index.en.html) | [images](https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/) | [images](https://cdimage.debian.org/debian-cd/current/arm64/iso-cd/) |

<br>

## Raspberry Pi 4 (8GB) Support

Raspberry Pi OS remains supported for **T-Pot Mobile**. Use **Lite, 64-bit, Debian 13 / Trixie**, not a desktop or 32-bit image and not an older Bookworm image. The Mobile edition recommends 8 GB RAM and 128 GB storage. Prepare the OS with Raspberry Pi Imager (enable SSH and create a regular user), then use the same T-Pot installer and select Mobile. This is a prepared-OS installation, not a Debian Installer/preseed ISO.

The Mobile edition includes Honeytrap, so the Pi kernel must provide its NFQUEUE support. Successful OS installation alone does not validate that requirement. No new Pi models or additional edition restrictions are introduced by the support-tier transition.

| Distribution Name                                                | arm64                                                                                                                                               |
|:-----------------------------------------------------------------|:----------------------------------------------------------------------------------------------------------------------------------------------------|
| [Raspberry Pi OS (**64-bit, Lite, Trixie**)](https://www.raspberrypi.com/software/operating-systems/) | [download](https://downloads.raspberrypi.com/raspios_lite_arm64/images/raspios_lite_arm64-2026-10-06/2026-10-06-raspios-trixie-arm64-lite.img.xz) |

<br>

## Migrating to a Supported Debian Host

Updates from T-Pot 24.04.1 continue normally on Debian. An existing T-Pot installation on a
non-Debian host is not updated in place by 24.04.2. Install a fresh Debian 13 host with the same
CPU architecture (Raspberry Pi OS Lite 64-bit / Trixie for a Mobile source), then move the
installation with the migration tools. There are two scopes:

|        | Configuration only | Complete history (`--history`) |
|:-------|:-------------------|:-------------------------------|
| Moves  | `.env` settings, the active Compose selection, access and identity files (web users, sensor access, TLS keys) | the same, plus the Elasticsearch events (`logstash-*`, `tpot-sensor-heartbeat-*`, `tpot-sensor-status`), the Kibana saved objects and the advanced settings of every space |
| Source | keeps running | is stopped for the export and stays stopped, also across a reboot |
| Target | starts with an empty Elasticsearch | restores and verifies the history before T-Pot starts for the first time |

The export always runs on the **old source**, the import always on the **fresh target** before
T-Pot ever ran there. The migration tools require Python 3.9 or later and Docker access; they do
not require installing the T-Pot Manager's virtual environment on the old source.

### When `update.sh` refuses the host

Do not run `update.sh` on a host 24.04.2 does not support. The updater of the installed release runs
first: it stops T-Pot, writes its backup and pulls 24.04.2 before any new code runs, and only then
does 24.04.2 refuse the host. On its way, the updater of 24.04.1 (the tag and the later master
checkouts) stops **all** containers of the host and removes the stopped containers, dangling images
and unused volumes (`docker container prune`, `image prune`, `volume prune`; with Docker 23 and
later only anonymous volumes), those of other projects too. This cannot be undone. The tagged images
of 24.04.1 stay.

After the refusal, `update.sh` puts the checkout, `.env` and `docker-compose.yml` back to the release
before: with the `rollback.txt` of its backup archive (`restore.sh -c`), or, for the tgz backup the
24.04.1 tag and early master checkouts write, with the commit before their `git pull` in the reflog
of `~/tpotce`. It then starts T-Pot again where `tpot.service` is enabled or `-s` was given, and
still exits with 1. Where it cannot name the release before for certain (an emptied reflog, a
checkout of another branch, another version in the backup), it changes nothing more: T-Pot stays
stopped and the summary names the commands for the way back by hand (`git reset --hard`, then
`chmod 600 ~/tpotce/.env` before `.env` and `docker-compose.yml` are written back). Should the
reset or the writing back fail, `update.sh` keeps a private copy of both files in
`~/tpot_rollback.*` and names it. On the source of a history export, the checkout goes back as
well, but T-Pot stays stopped; `tpot migrate resume-source` in the tools checkout you exported with
starts it again (then export anew). Without a safe way back, take the way back by hand first and
only then run `resume-source`; it refuses the checkout of 24.04.2.

Running `update.sh` again repeats the stop, the backup, the refusal and the way back. The tgz
updaters write a full tgz of `~/tpotce`, including `data/`, into your home directory every time:
watch the free space and remove the extra tgz files. `tpot migrate inspect` and
`export` refuse a checkout whose `.env` names another `TPOT_VERSION` than its file `version`, the
state an interrupted update leaves: go back to the release before first, then export.

### 1. Export on the source

Use a separate 24.04.2 tools checkout. Do not replace or update the installed source checkout in
`~/tpotce`; the export reads it and leaves it unchanged.

```bash
git clone https://github.com/telekom-security/tpotce ~/tpot-migration-tools
cd ~/tpot-migration-tools
./tpot migrate inspect --source ~/tpotce
# configuration only, the source keeps running:
./tpot migrate export --source ~/tpotce --output ~/tpot-migration.tar
# or the complete history, while the source T-Pot runs; this stops it:
./tpot migrate export --source ~/tpotce --output ~/tpot-history.tar --history
# If source sudo needs a password, add -B /path/to/private-password-file
# (--history refuses to start without it, a cached sudo login expires mid-export).
```

The *Update & backup* page of the T-Pot Manager, also started from the tools checkout
(`./tpot`), says why `update.sh` would refuse this host, or that a migration holds it, and offers
the same: *Export for a migration ...* writes `~/tpot-migration.tar`, or, on a HIVE after a
question, `~/tpot-history.tar` with the history; *Resume the source* appears while a history
export holds this T-Pot stopped. `inspect`, `validate` and `import` stay on the command line.
On a SENSOR, the configuration export asks first and names the package path and its sensitive
contents; an existing package is never overwritten, and T-Pot keeps running.

If this user cannot inspect the start guard, the page says its state is unknown; polling never
asks for sudo. Choosing Start or Update checks it with sudo first (in the terminal), and a
failed check prevents the action. `update.sh --check-migration-hold [-B FILE]` performs only
that read-only check: exit `0` means absent, `1` means held or not verifiable; it creates no
lock or other file. `tpot start` and `tpot restart`, including the Manager's controls, explain
an active hold and verify the actual systemd start result. Stop remains available.

`--history` plans a maintenance window: it requires confirmation (`-y` for an unattended run),
checks the actual source images, versions and Elasticsearch data mount while the source runs,
then installs a persistent start guard and stops the source. Do not run other administrative
operations or manually start its containers during this window. The daily reboot of T-Pot
24.04.1 does not know this guard and reboots between 00:00 and 04:59: start the export well
outside that time, or disable its line `T-Pot Daily Reboot` with `sudo crontab -e` for the
export. After an interrupting reboot the guard keeps the source stopped and repeating the
command resumes. Only isolated maintenance
containers run, with no published ports or external networking. ILM remains paused while a
complete snapshot, exact event counts, time ranges, document samples and Kibana objects from every
space are recorded, including each space's active advanced settings. Other application indices
are not included. A SENSOR without Elasticsearch has no local history: export that history on its
HIVE.

The history package contains the configuration and identity files, the snapshot repository and
its acceptance inventory, not a copy of the live Elasticsearch data directory. On the source,
allow room for the repository, its inner archive and the final package, plus 512 MiB reserve when
they share a filesystem. External Elasticsearch configuration mounts require separate
qualification; they are never silently dropped. The acceptance inventory is limited to 128 MiB;
exceeding that limit stops the export instead of dropping samples or objects. The snapshot
repository itself has no such size limit. Earlier draft history inventories (schema 1), which could
omit the advanced settings, require a new final export; they are not accepted as complete
inventories.

The source stays stopped after success. While its start guard is there, `update.sh` refuses to
update it (and `--check-data-loss`), so the source stays the one the export inventoried;
`update.sh --backup-only` still writes a backup and leaves T-Pot stopped, also with `-s`.
Repeating the same command resumes packaging from a verified checkpoint; a failed snapshot attempt is retried in a new private repository, after
the repository, files and archives of the earlier failed attempts were removed from the private
migration state. Partial snapshots are not published as successful packages.

Every package is unencrypted. It contains `.env`, the active Compose file and selected access and
identity files, including password hashes and TLS private keys. Transfer it over a trusted,
protected channel, treat it as a secret and remove extra copies after the migration.

### 2. Import on the fresh target

Prepare the target as a regular user with sudo and get the 24.04.2 checkout, but do **not** run the
normal installer first: the import refuses a host where T-Pot is installed, `~/tpotce/.env` or
`~/tpotce/docker-compose.yml` exists or the data folder exists.

```bash
sudo apt install git
git clone https://github.com/telekom-security/tpotce ~/tpotce
cd ~/tpotce
./tpot migrate validate ~/tpot-history.tar
./tpot migrate import ~/tpot-history.tar
./install.sh --migration
```

`import` requires confirmation before staging a private copy of the package; the checkout stays
unchanged. `install.sh --migration` shows the target-side report and asks again before applying
anything. For an unattended run, use `tpot migrate import --yes FILE` and
`./install.sh --migration --migration-yes -s` only when the package and report have already been
reviewed.

The importer preserves the target's T-Pot version, repository, data path and Compose path. It
adapts HIVE/SENSOR Compose through the target release's customizer; Mobile uses the target's
built-in Mobile Compose, so hand-edited Mobile Compose changes are not transferred. Settings
unsupported by the target edition or schema are listed in the report. A configuration-only package
brings no Elasticsearch history, honeypot logs or the rest of `data/`. Failed installations retain
the private package for retry; successful installation removes the staged package.

With a history package, the report also names the indices, events, their time range, the Kibana
objects and spaces, the Elasticsearch upgrade route and the target retention. Before the report,
the installer checks the room it needs: the private staging in `~/.local/share/tpotce/migration`
needs about twice the size of the snapshot repository (four times with an intermediate version),
the data folder once that size, plus 512 MiB reserve on each filesystem, in addition to the staged
package. After the confirmation:

1. A start guard keeps `tpot.service` from starting during the playbook, the image pull and any
   reboot until the history is verified.
2. All images are pulled; a failed pull stops here because the restore runs the target's images.
3. In isolated maintenance containers (internal network, no published ports) the snapshot is
   restored into the target data folder and upgraded where needed (see the routes below).
4. Event counts and time ranges per index, document samples and the Kibana objects and advanced
   settings of every space are compared with the source inventory. Only an exact match releases
   `tpot.service`; T-Pot then starts after the reboot the installer asks for.

On a failure or Ctrl+C, T-Pot stays held and the package stays staged: fix the cause and run
`./install.sh --migration` again, it resumes (`update.sh` refuses to run while the guard is
there). If only the sudo mode fails after the release, run it again before you reboot: once
T-Pot has started, the retry can no longer finish the migration. A small private journal remains
in `~/.local/share/tpotce/migration` after success, so a repeated run does not restore twice. Never
copy Elasticsearch's live data directory to the new host instead; only the verified snapshot route
is supported.

After completion, the staged package, prepared configuration and snapshot working directories are
removed; only the private released history journal and its persistent lock are retained. A
configuration-only import removes its empty staging directory too. Unexpected files are kept and
reported before the staged package is removed. Cleanup errors are never treated as success; an HTTP
request failure and any failures removing its temporary request files are reported together.

**Elasticsearch upgrade routes.** A source on Elasticsearch 8.19 or later (the published 24.04.1
images can already ship 9.x) is restored directly into the target's version. A source before 8.19
with Kibana first passes through the 8.19 version pinned in the target's `update.sh`, in another
maintenance container, so Kibana can migrate its objects. Indices created before Elasticsearch 8
need a separately qualified reindex and are refused, as is a source newer than the target.

**After the migration.** The web users and sensor accounts of the source are kept. Sensors send to
the address in their `TPOT_HIVE_IP` and check the HIVE against its certificate, so a migrated HIVE
should take over the address of the old one (see [Planning and Certificates](#planning-and-certificates)).
With a new address, `tpot sensors hive-address` sets it on the sensors, see
[Changing the HIVE address](#changing-the-hive-address).
The restore keeps each index's creation date on the source, which is what ILM measures the retention
from. If an index is already older than the target retention (`TPOT_ES_RETENTION`, shown in the
report) at the first start, T-Pot keeps all events until you apply it with
`tpot elastic retention --force` or on the *Elastic* page (both ask first; `--sensor-history` for
the sensor history); see [Log Persistence](#log-persistence). The restored
Kibana objects stay as they are: unless the source chose a `TPOT_KIBANA_OBJECTS` mode, the target
gets `keep`, as an update does. `tpot elastic status` shows which objects of this release are new
or would be updated; bring them in on the *Elastic* page or with
`tpot elastic import --mode update` (`--dry-run` first), see [Kibana Objects](#kibana-objects).
Keep the old source stopped and decommission it once the target is accepted.

### Returning to the source

To abandon the cutover of a history export and explicitly restart the original source, including
ILM, from the tools checkout:

```bash
./tpot migrate resume-source --source ~/tpotce
```

It removes the start guard and the export's snapshot repository registration, starts the source
and checks it against its inventory. Do not resume it alongside a productive migrated target.
After resuming, the source changes again: create a **new final export** under a new output
filename before migrating. Retained snapshots and packages are not removed by the recovery
command.

`resume-source` refuses when it cannot prove that the source is the one it stopped, for example
after `.env` or the images changed during the export, or when the private migration state is gone.
To return to the source by hand, remove the start guard, start T-Pot and, once Elasticsearch
answers, restart ILM and remove the export's repository registration if it is still listed with
the location `/snapshots/original`:

```bash
sudo rm /etc/systemd/system/tpot.service.d/90-tpot-migration.conf
sudo systemctl daemon-reload
sudo systemctl start tpot
curl -s -XPOST http://127.0.0.1:64298/_ilm/start
curl -s http://127.0.0.1:64298/_snapshot/migration
curl -s -XDELETE http://127.0.0.1:64298/_snapshot/migration
```

<br>

## T-Pot ISO (preview)

The T-Pot ISO is a **preview you build from source**; there is no released ISO download yet. It is Debian's own current Debian 13 netinst (x86-64 or arm64) with **Install T-Pot** added as the default boot menu entry: it installs Debian 13 and then hands over to the same T-Pot installer as on a prepared Debian.

```bash
git clone https://github.com/telekom-security/tpotce
cd tpotce
installer/iso/build.sh                       # the menu: build an ISO, write one to a USB stick
installer/iso/build.sh -a amd64 -b master    # the same without the menu (-a arm64, -h lists all options)
```

- **Build host:** Linux with `xorriso`, `python3` with `pip`, `git`, `gpg` and `curl`, or Docker (`-D`, the default outside Linux; macOS needs `bash` 4 or newer, e.g. `brew install bash`). The menu (and its [gum](https://github.com/charmbracelet/gum) look) needs a terminal; every choice it makes is also shown as the command line that does the same. Each ISO is written to `installer/iso/out/` with its `.sha256`, `.sha512` and a `.buildinfo` (source and its commit, Debian netinst and its checksum, gum, the Python and the glibc of the wheels, build tool versions).
- **Netinst cache:** downloads stay in `installer/iso/out/cache` (`TPOT_ISO_CACHE`). Every build asks Debian for its signed `SHA512SUMS`: a new point release replaces the cached netinst, a damaged one is downloaded again, a cut-off download is resumed. The Python of the netinst's Debian release is asked once from Debian's archive (`api.ftp-master.debian.org`) and kept there too.
- **Trust:** the netinst is downloaded from `cdimage.debian.org` (or taken from disk with `-i`) and checked against Debian's `SHA512SUMS` and its signature by the [Debian CD signing key](https://www.debian.org/CD/verify) (pinned fingerprint). Debian's kernels, initrds and signed boot loaders stay untouched and its boot records are replayed, preserving Debian's BIOS, UEFI and Secure Boot chain. Like Debian's arm64 netinst, the arm64 ISO boots via UEFI only. A self-built ISO has checksums and build provenance; only the `SHA256SUMS` / `SHA512SUMS` of a release can carry a T-Pot GPG signature.
- **Source:** `-b` and `-r` select the branch and the repository the ISO installs T-Pot from (default: the branch and origin of your checkout, otherwise `master` of this repository). The ISO carries that T-Pot: for the branch and origin of your checkout its last commit (uncommitted changes are not in it, the build warns), otherwise the branch as that repository has it, so it must be pushed there. In the menu, *Source* lists the branches of the repository (`master`, the release, and `dev` first); with gum, type to filter the list. It also takes another repository, e.g. your fork, with its branches. A tag or a commit works too, with a warning: such a T-Pot is not on a branch and `update.sh` cannot update it until it is moved to one (`./update.sh -y -b master`).
- **Changing the source at first start:** when the installer replaces the prepared ISO checkout, it keeps the previous checkout, including local and ignored files, as `~/tpotce.iso-<PID>` and prints that path. A failed clone puts the previous checkout back. Remove the saved copy only after checking that it holds nothing you still need.
- **Offline start:** the ISO carries what the T-Pot installer needs before its first question: T-Pot itself (one commit of its git repository, `update.sh` updates it like a clone), [gum](https://github.com/charmbracelet/gum) for its look and the Python wheels of the T-Pot Manager for the Python and the glibc of the ISO's Debian (3.13 and 2.41 on Debian 13, read from the netinst and Debian's archive at build time), each for the architecture of the ISO; git, Ansible and the other packages of the installer come with the base system from the Debian installer. At the end of the Debian installation T-Pot is put into `~/tpotce` of the user you created, gum and the T-Pot Manager are set up (log: `/var/log/tpot-iso.log`), so the installer starts with its assistant right away. This makes the ISO about 85 MB larger than Debian's netinst; Docker and the T-Pot images still come from the network.

**Write the ISO to a USB stick:** choose *Write an ISO to a USB stick* in the menu, or:

```bash
installer/iso/build.sh -l                                  # the USB sticks and SD cards it may write to
installer/iso/build.sh -w installer/iso/out/<name>.iso     # pick the stick from a list, confirm, write
installer/iso/build.sh -a amd64 -d /dev/sdb                # build and write in one go (asks before it erases)
```

Only USB and removable drives are offered, each with its vendor, model, size, bus and volume names; the disk of the running system, of your home folder and of the ISOs never is. The ISO is checked against its `.sha256` first, written with `dd` (`sudo` only where your user may not write to the stick), read back and compared, then the stick is ejected. On Windows, write the ISO with [Rufus](https://rufus.ie) (DD image mode) or [balenaEtcher](https://etcher.balena.io).

**Release ISOs (maintainers):** `installer/iso/build.sh -R [-s <gpg-key>] [-U <tag>]` (or *Build the ISOs of a release* in the menu) builds `tpot-<version>-debian-<x.y.z>-<arch>.iso` for amd64 and arm64 into `installer/iso/out/release-<version>/`, each with `.sha256`, `.sha512` and `.buildinfo`, plus `SHA256SUMS` and `SHA512SUMS`. The checkout must be clean and its branch (usually `master`) pushed; release ISOs install that branch, because the T-Pot updater needs a branch, not a tag. `-s` signs both SUMS files (`.asc`, detached and armored) and verifies the signatures; `-U` uploads all files to the existing GitHub release of that tag with `gh release upload --clobber`. To verify a download:

```bash
sha256sum -c --ignore-missing SHA256SUMS        # macOS: shasum -a 256 -c --ignore-missing SHA256SUMS
gpg --verify SHA256SUMS.asc SHA256SUMS
```

What the ISO does:

1. **Install T-Pot** starts the regular Debian Installer with a small [preseed](installer/iso/preseed.cfg) that only answers what is safe on any machine: no root login (the user you create gets `sudo`; do not name it `tpot`, that name belongs to the containers and the T-Pot installer stops on it), standard system utilities and an SSH server, basic installation tools, keyboard and console setup, and a small graphical terminal (Xorg, Xfce Terminal without the Xfce desktop, Matchbox, `xprop`, Cascadia Mono and DejaVu fonts). There is **no desktop, display manager or automatic login**. The host name (`t-pot` is pre-filled) and the proxy are still asked, and so are the language, keyboard, time zone, network, **disks**, user and password. For keyboards missed by Debian's legacy detection (such as virtio keyboards in ARM VMs), an [early hook](installer/iso/early.sh) uses udev's keyboard classification and asks for a previously skipped layout after mounting the installation medium. An already answered layout is kept; headless installations are not asked for a keyboard. The ISO never partitions or erases a disk on its own and contains no password or key. Debian's own menu entries stay and install a plain Debian; the accessibility (speech synthesis) entries have no T-Pot variant. Without a key press, the BIOS boot menu starts **Install T-Pot** after 30 seconds (Debian's netinst starts its speech synthesis install there, which stays selectable); this is safe because the installer still asks for the language first and never touches a disk without being asked. The UEFI menu waits for a selection.
2. After the reboot the T-Pot installer starts on its own, **without a login**: `tpot-iso.service` runs it as the user you created on the console (`tty8`, Alt+F8) in a fullscreen graphical terminal (a minimal Xorg with one Xfce Terminal, no desktop) and waits there for the key **S**. Where that terminal cannot start (no graphics device, its packages missing), does not come up within 30 s or nobody presses S within 60 s (a black screen), it stops it and asks on the text console: the graphical terminal again, the text console (kept until the next reboot) or later. On a machine with only a serial console the service does not start; the login prompt says to log in there or via SSH, and the installer starts then. A login on the console or via SSH starts it as well; SSH and serial terminals keep their existing terminal (over SSH it first shows a colour bar and, if it runs smoothly, saves true colour for the T-Pot Manager). Its start dialog names the T-Pot of the ISO (repository, branch and commit) and asks which T-Pot to install: **Enter** takes the one of the ISO; *The newest &lt;branch&gt;* is offered when the repository has a newer commit of that branch and fetches it into `~/tpotce`; *Another branch or repository* tests another branch or a fork: it is checked against the repository, cloned into `~/tpotce`, and the installer of that branch runs. A tag or a commit needs a confirmation (`update.sh` cannot update it), a branch the repository does not have is asked again. After this choice the T-Pot installer goes straight to its questions and asks before it changes anything (see [Get and install T-Pot](#get-and-install-t-pot)). One installer runs at a time: a second one (e.g. via SSH while the console runs it) says where the first runs. If you quit or decline, the system stays a plain Debian and the installer comes back after the next boot and at the next login until T-Pot is installed. Start it by hand with `bash /usr/local/share/tpot-iso/start.sh [-b <branch>] [-r <repository>]`; `sudo systemctl disable tpot-iso.service` stops the start after the boot, `sudo rm /etc/profile.d/tpot-iso.sh` the one at a login.

**Boot artwork and local terminal:** both architectures carry T-Pot boot artwork for the ISO and the installed system. On an ISO installation, a managed GRUB drop-in sets the T-Pot theme and names the boot entries *T-Pot on Debian GNU/Linux* through `update-grub`, without replacing signed loaders or recovery entries; the EFI boot entry and its folder stay Debian's, so Debian's updates of the signed loaders keep reaching them. Existing theme choices and boot options are preserved. Without firmware graphics the menu remains usable as text. After T-Pot is installed, its unchanged ISO login instruction is removed; the installation records its checksum, so a T-Pot of another branch or release recognises it too. Updates reconcile it as well, while keeping edited instructions with a warning. The [graphical terminal](installer/iso/terminal.sh) uses X authentication and disables X11 TCP listening. It shows Cascadia Mono 12 (symbols it lacks come from DejaVu Sans Mono) in the true colours of the T-Pot theme (it says `COLORTERM=truecolor`; a choice in `TPOT_COLORS` or `tpot.json` still wins) and has preferences of its own, so your Xfce settings do not change it and every key reaches the application: F1, F10, F11 and Alt+F4 open no help, menu or new window and do not close it. Closing the application ends its Xorg session; no graphical service remains running. Its packages stay installed for later use.

After a local login, `tpot` without arguments automatically opens the Manager in this graphical terminal where its packages and a graphics device are available. SSH, serial terminals, existing graphical sessions, CLI commands and pipes keep their terminal. The installer's text-console choice is honored until reboot. `tpot-terminal` explicitly retries the graphical terminal; `tpot-terminal -- command [arguments]` runs another command. Run it as your normal user, **not with sudo**. Missing graphical prerequisites cause an explicit text fallback before the command starts. If starting graphics fails, the launcher stops and names its log (`~/.local/state/tpot/terminal.log`, or `$XDG_STATE_HOME/tpot/terminal.log`); it never silently reruns a command that might already have made changes. Updates refresh only a verified, unmodified installed helper and warn about customized copies. An ISO installation of an earlier release that used xterm gets the packages of the new terminal on its update (only those, without Recommends); if they cannot be installed, the previous helper stays and `/var/log/tpot-iso.log` names `sudo apt-get install --no-install-recommends …` and `sudo bash ~/tpotce/installer/iso/prepare.sh --complete` to finish it. To explicitly use the text console instead, prefix the command with `TPOT_TERMINAL=off`, e.g. `TPOT_TERMINAL=off tpot`. That fallback has only 16 colours and limited console-font glyphs; it cannot reproduce the full theme. Its edition selection uses a visible solid background. No text-console palette is reprogrammed and no unsupported Truecolor capability is advertised.

Validation status of the preview: in QEMU, the amd64 ISO boots under BIOS, UEFI and UEFI Secure Boot, the arm64 ISO under UEFI and UEFI Secure Boot, and an automated amd64 installation confirmed the preseed and the hand-off to the T-Pot installer at the first login. The arm64 graphical installer was also checked with virtio-only keyboard input: it asks for the layout, applies the selected German layout and continues normally. Its boot artwork works with Secure Boot, and edition-selection contrast was checked on a Linux text console. The graphical terminal is checked by an automated raster test of the real Xfce Terminal on Debian 13 under Xvfb (`tpotctl/tests/test_terminal_raster.py`): the exact RGB colours of the theme, the logo's block glyphs without seams and every glyph of the T-Pot Manager within its cell. VirtualBox, real hardware, the graphical terminal on a VM console, the start after the boot without a login (`tpot-iso.service`) and a complete T-Pot installation from the ISO still need validation. Boot success does not qualify the host kernel and firewall for the honeypots.

<br><br> 
## Get and install T-Pot
1. Clone the GitHub repository: `$ git clone https://github.com/telekom-security/tpotce` or follow the [TL;DR](#tldr) and skip this section.
2. Change into the **tpotce/** folder: `$ cd tpotce`
3. Run the installer as non-root: `$ ./install.sh`:
   * ⚠️ ***Depending on your Linux distribution of choice the installer will:***
     * Abort if a service occupies the DNS or SMTP ports the honeypots need, before anything is changed
     * Abort, before anything is changed, if it cannot make the user and group `tpot` (uid and gid `2000`) the containers run as: you run it as `tpot`, a user or group `tpot` with another id exists, or the id `2000` belongs to another name. It never renames, migrates or removes an account for you, the message names the way out: `sudo userdel -r tpot` for an account named `tpot` (from another user; this deletes its home directory, copy what you need first) or `sudo groupdel tpot` for such a group
     * Change the SSH port to `tcp/64295`
     * Disable the DNS Stub Listener to avoid port conflicts with honeypots
     * Set SELinux to Monitor Mode
     * Set the firewall target for the public zone to ACCEPT
     * Add Docker's repository and install Docker
     * Install recommended packages
     * Remove packages known to cause issues
     * Add the current user to the docker group (allow docker interaction without `sudo`)
     * Add the [`tpot`](#the-t-pot-manager-tpot) command, with the aliases `dps`, `dpsw` and `dim` for its container and image overviews
     * Add `la`, `ll` and `ls` aliases (for `exa`, a improved `ls` command)
     * Add `mi` (for `micro`, a great alternative to `vi` and / or `nano`)
     * Display open ports on the host (compare with T-Pot [required](https://github.com/telekom-security/tpotce#required-ports) ports)
     * Add and enable `tpot.service` to `/etc/systemd/system` so T-Pot can automatically start and stop
4. Follow the installer: at a terminal it gets what it needs to start (git, Ansible, the Python packages of `tpot`, a clone of the repository in `~/tpotce`) and hands over to the assistant `tpot install`. The assistant checks the host (64-bit system, distribution, sudo, ports, internet, RAM and disk), asks for the edition (or your own selection with the customizer), the web user and a few settings, shows what will change and then runs the installation with its progress. Everything is asked before anything changes; your `sudo` password is asked once and handed to Ansible in a file only you can read, removed afterwards.
5. Reboot at the end of the assistant, or with `$ sudo reboot`

Without the assistant, i.e. when its Python packages cannot be downloaded, the installer asks the same questions in the terminal and goes on as before: `./install.sh -n` does that on purpose. The look of the installer and the other scripts comes from [gum](https://github.com/charmbracelet/gum), a pinned release the scripts download and check against its sha256; without it (or with `TPOT_GUM=off`) they print plain text.

Image progress counts **unique images ready**, including images already present
locally, not layers, bytes or estimated time. Services sharing an image count once;
a skipped service waiting for another service's pull does not count as complete.
Both installer views summarize download/extraction phases and report errors and
retries without streaming layer byte counters. The percentage bar belongs to the
overall installation, not download size. Invalid progress records warn immediately
without changing the last valid image count. The complete
raw output, including download details and errors, is in `~/install_tpot_pull.log`
(`less ~/install_tpot_pull.log`). The classic terminal updates one status line;
redirected output records state changes instead.

For both a HIVE and a SENSOR, choose **More secure** (sudo asks for your password) or
**More convenient** (T-Pot grants passwordless sudo). Neither mode is preselected. An explicit
`--sudo-nopasswd` answers that question in advance. More secure needs a usable account password:
if yours is locked or absent, the installer offers to set one, asks twice and checks its strength.
That password also works for SSH if SSH password login is enabled.

The assistant accepts `tpot install [--classic] [--sudo-nopasswd] [--become-file FILE]
[--user-password-file FILE]` too. A sudo password collected during package preparation is passed
on privately, not asked again. Supplied password files remain yours; only the installer's temporary
copies are removed. A failed cleanup is reported as a failure, with the files to remove manually.

Where `sudo` is [sudo-rs](https://github.com/trifectatechfoundation/sudo-rs), its password prompt is formatted differently. Ansible does not recognise that prompt and privilege escalation times out. The installer detects this and runs Ansible against a traditional sudo installed next to it (`/usr/bin/sudo.ws` or another entry of `update-alternatives --list sudo`) and says so. Without one it stops and names the ways out: install the traditional sudo or set up passwordless sudo.
<br><br>

## Unattended Installation
The installer can run without any interaction, i.e. for automated tests or cloud provisioning:
```
./install.sh -s -t <type> [-u <webuser>] [-P <file> | -p <password>] [-B <file>] [-c <compose file>] [-U] [--sudo-nopasswd]
```
| Option | Description |
|---|---|
| `-s` | Skip the confirmation prompt and every following question |
| `-t` | Installation type: `h` hive, `s` sensor, `l` llm, `i` mini, `m` mobile, `t` tarpit |
| `-u` | Web user name, required for `h`, `l`, `i` and `t` |
| `-P` | Read the web user password from a file (`-` for stdin), required for `h`, `l`, `i` and `t` (or `-p`) |
| `-p` | The web user password itself; it shows up in the process list and the shell history, so prefer `-P` |
| `-B` | Read the `sudo` password from your private file (`chmod 600`), or `-` for stdin, so `-s` works without passwordless `sudo` |
| `-c` | Install your own compose file (e.g. from `tpot customize`): use `-t h` for HIVE, `-t s` for SENSOR or `-t m` for MOBILE (local Logstash, no sensor ingest or web UI). Raspberry Pi OS supports the built-in Mobile edition only. |
| `-U` | No [automatic updates](#automatic-updates-debian) on Debian: writes `TPOT_AUTO_UPDATES=DISABLED` into `~/tpotce/.env` |
| `--sudo-nopasswd` | Keep passwordless sudo through T-Pot's own rule; unattended installations otherwise select the more secure mode |
| `--user <name>` | When started as root from a saved installer file, continue as this existing regular user |
| `--user-password-file <file>` | Private file with a new account password if that account has no usable password and the secure mode is requested |

Password files for `-B` and `--user-password-file` must belong to you, be regular files (not links), have mode `0600` or `0400`,
and contain one nonempty UTF-8 line. A password from stdin is kept in a private temporary file and
removed on success, failure or cancellation. A file you supplied is only read: remove it afterwards
when no longer needed. Only one of `-P` and `-B` can read stdin.

With `-P`, the installer passes the web password to `htpasswd` on stdin. It also writes
the resulting encoded bcrypt verifier to `WEB_USER` without putting it in the writer's
process arguments. The `.env` format used by the T-Pot Manager and nginx is unchanged.

⚠️ ***`-s` requires working passwordless `sudo`, `-B`, or a root start with `--user`.*** The secure
mode prepares a usable account password and another sudo grant before configuring the host, then
removes T-Pot's permanent passwordless rule after the last privileged installation step. Foreign
rules (for example cloud-init rules) are left alone; the reported effective state can therefore
still be passwordless.

Without sudo installed, save the installer and run it as root with the existing normal user's
name. Root starts need a saved file, not the script's contents as an inline shell command, so the exact same installer
can be handed to the user without another download. For example, from a root shell:
```
bash ./install.sh --user operator -s -t s --user-password-file /root/operator-password
```
The new password must pass cracklib and is also used by SSH if password logins are enabled.
It is not changed when the account already has a usable password. The root start installs Python3
if missing so it can use the same sudo checks as the Manager. Root's parent process cleans
up the temporary `/etc/sudoers.d/tpot-install` grant and its private handover files on exit.
The guarded `tpot-install-cleanup.service` covers a killed parent or a power loss, using a private,
hash-checked backend in `/var/lib/tpot-install`. It binds the rule to the originally selected
user and UID and checks the remaining sudo access. Foreign or modified files stay untouched.
If safe removal cannot be proved, the rule is retained with an error instead; passwordless
sudo can therefore remain until access is repaired as root. The installer no longer creates an
unmanaged `/etc/sudoers.d/<user>` rule. Remove password files you provided when no longer needed.
At the end of a later installation, stale temporary grants are removed only after another
sudo path has been verified; an active root installer keeps its grant until its own cleanup.
If safe removal is impossible, a warning identifies the retained grant and the installer's
owned boot-cleanup files are removed so the next reboot cannot lock out the user.

After installation, use `tpot sudo` to inspect sudo and `tpot sudo secure` or
`tpot sudo convenient` to change it. On a HIVE, `tpot sensors sudo [NAME ...] status|secure|convenient`
does the same over SSH using the registry; omit names for all registered sensors.
Changes ask first (`-y` confirms). If a password is needed without a terminal, supply a private
`--become-file FILE`; secure mode also needs `--user-password-file FILE` when the account has no
usable password. The latter sets only missing passwords, never replaces an existing one.
The effective state is reported even when a foreign rule still permits passwordless sudo.
If a sudo group was added, existing local sessions need a new login; SSH connections managed by
the play are refreshed automatically. Failed targets are reported separately and make the command
fail; successful targets can still change. These operations remain available during configuration drift.
In the Manager, use **Settings > Host > Change...** or select a sensor and choose **Sudo mode...**.
The dialog collects passwords before starting the task. The Host line uses only a passwordless
check: if that fails, it reports **unknown**, not an unverified secure state. Detailed checks and
changes run only on request; the Sensors table does not poll SSH for sudo access.
<br><br>

## Testing a Branch
By default T-Pot installs from `master`. To test changes to the installer itself, the installer, the Ansible playbook and the T-Pot repository can be taken from any branch, tag or commit - and from a fork:
```
# from a local clone, the checked out branch is used automatically
git clone -b my-feature https://github.com/telekom-security/tpotce ~/tpotce
~/tpotce/install.sh

# explicitly, works the same for an unattended run
./install.sh -b my-feature -r https://github.com/someuser/tpotce -s -t h -u user -P ~/webpw.txt

# as environment variables, i.e. for cloud provisioning
TPOT_BRANCH=my-feature env bash -c '
  installer=$(mktemp) || exit
  cleanup() { result=$?; rm -f -- "$installer" || result=1; exit "$result"; }
  trap cleanup EXIT
  curl -fsSL https://github.com/telekom-security/tpotce/raw/my-feature/install.sh -o "$installer" &&
    bash "$installer" "$@"
' --

# from a T-Pot ISO: "Another branch or repository" in its start dialog, or
bash /usr/local/share/tpot-iso/start.sh -b my-feature -r https://github.com/someuser/tpotce
```
| Option | Environment | Description |
|---|---|---|
| `-b` | `TPOT_BRANCH` | Branch, tag or commit to install from |
| `-r` | `TPOT_REPO_URL` | Repository to install from, https URL |

The installer takes the first of these it finds: the options, the environment variables, the branch and `origin` of the local clone it runs from, and finally `master` of `https://github.com/telekom-security/tpotce`. It prints what it settled on before it changes anything. Two things to keep in mind:
* With the one-liner the branch appears twice, in the URL you download `install.sh` from and in `TPOT_BRANCH` - they have to match, the script cannot tell where it was downloaded from.
* An existing `~/tpotce` is always used as it is, so the installer stops if it is on a different repository or branch than the one requested. Remove it (`sudo rm -rf ~/tpotce`) and run the installer again.

`update.sh` takes the same two options, so an existing installation can be moved to another branch or fork to test the update procedure itself:
```
# update an existing installation from a branch, -y is still required
~/tpotce/update.sh -y -b my-feature

# the same from a fork, this replaces the URL of 'origin' in ~/tpotce
~/tpotce/update.sh -y -b my-feature -r https://github.com/someuser/tpotce

# back to the released version
~/tpotce/update.sh -y -b master
```
The branch is checked out for good, so every following `update.sh -y` keeps updating from it. Here `-b` names a branch, not a tag or commit, and there are more differences to the installer:
* Without `-b` and `-r` nothing changes, the branch and `origin` of `~/tpotce` are kept - a plain `update.sh -y` behaves as it always has.
* Before it stops T-Pot, `update.sh` asks the repository for that branch. A branch that is gone (e.g. a merged and deleted test branch), a repository out of reach or a checkout that follows no branch (a tag or a commit) stop the update with nothing changed; `update.sh -y -b master` moves such an installation back to the release.
* As long as `~/tpotce` follows another branch than `master` of `https://github.com/telekom-security/tpotce`, every update says so, in its output and in its summary, together with the way back.
* If a branch has moved the version tag on, `update.sh` only warns about it as long as `-b` or `-r` is given. On such an installation keep passing the option, a plain `update.sh -y` refuses to update a version it does not know.
<br><br>

## macOS & Windows
T-Pot runs on [Debian 13](#choose-your-distro) only (Raspberry Pi OS for T-Pot Mobile). Docker Desktop (on macOS, Windows or Linux) and WSL2 are no T-Pot hosts: the honeypots, Suricata, P0f and the firewall rules need the kernel and the network of the host itself, so `tpotinit` stops there, and `install.sh`, `update.sh` and `restore.sh` refuse WSL2. On a Mac or a Windows PC run T-Pot in a [Debian VM](#running-in-a-vm), i.e. the arm64 [T-Pot ISO](#t-pot-iso-preview) in UTM on Apple Silicon; browser and SSH access to a T-Pot host work from any system.

A checkout on macOS still prepares a T-Pot host: the [T-Pot Manager](#the-t-pot-manager-tpot) (`./tpot`) edits the edition and its services, the settings, the LLM backends and the web users there (the pages of a running T-Pot stay locked), `compose/customizer.py` builds a compose file, and the [ISO builder](#t-pot-iso-preview) and the smoke tests of `docker/_tests` (see [Build the Images Yourself](#build-the-images-yourself)) run as well. Update such a checkout with `git pull`. Neither the T-Pot Manager nor the customizer runs on Windows.

If you ran the former MAC_WIN edition with Docker Desktop: export your Kibana objects first (Kibana, *Stack Management*, *Saved Objects*, *Export*), install T-Pot on a Debian 13 host or VM and bring them back with `tpot elastic restore FILE`. The events in Elasticsearch are not carried over. A `docker-compose.yml` of that edition is refused by the customizer with a hint; take an edition with `tpot edition set`.

## Installation Types

### Standard / Hive
With T-Pot Standard / Hive all services, tools, honeypots, etc. will be installed on to a single host which also serves as a Hive endpoint. Make sure to meet the [system requirements](#system-requirements). You can adjust `~/tpotce/docker-compose.yml` to your personal use-case or create your very own configuration with `tpot customize` (`~/tpotce/compose/customizer.py`) for a tailored T-Pot experience to your needs.
Once the installation is finished you can proceed to [First Start](#first-start).
<br><br>

### Distributed
The distributed version of T-Pot requires at least two hosts
- the T-Pot **Hive**, the standard installation of T-Pot (install this first!),
- and a T-Pot **Sensor**, which will host only the honeypots, some tools and transmit log data to the **Hive**.
- The **Sensor** will not start before finalizing the **Sensor** installation as described in [Distributed Deployment](#distributed-deployment).
<br><br>

## Uninstall T-Pot
Uninstallation of T-Pot is available on [Debian](#choose-your-distro) and on the distributions earlier releases installed on.<br>
To uninstall T-Pot run `tpot uninstall` (or *Uninstall ...* on the *Update & backup* page of the menu): it lists what is removed and reverted, offers a full backup to `~/tpot_backups` first (`restore.sh` brings it back after a new installation) and asks you to type the name of the host to confirm, then hands over to `~/tpotce/uninstall.sh`. `uninstall.sh` works on its own as well:
```
~/tpotce/uninstall.sh            # asks first
~/tpotce/uninstall.sh -y -k      # no questions, a full backup first
~/tpotce/uninstall.sh -y -B file # no questions, the sudo password from a file
```
`-y` requires passwordless `sudo` or `-B`, just like `install.sh -s`. Backups in `~/tpot_backups` are kept. Once the uninstall is finished reboot the machine `sudo reboot`

T-Pot's own sudo rule is removed only after the last privileged cleanup, and only if the account
has a usable password and another verified sudo route. Otherwise it stays with a warning.
Foreign rules are never changed. To keep T-Pot's rule explicitly, choose **Keep T-Pot's sudo rule**
in the assistant or add `--keep-sudo-rule` to `tpot uninstall` or `uninstall.sh`.
Stale temporary installer grants are cleaned up only when safe; an active installer keeps its grant.
The `-B` file must be your own regular private file (`chmod 600`). A private copy survives removal
of the checkout and also supplies an optional backup; temporary copies are deleted at the end.
Delete your supplied file when it is no longer needed. After removing passwordless sudo, the reboot
may ask for your account password.
<br><br>

# First Start
Once the T-Pot Installer successfully finishes, the system needs to be rebooted (`sudo reboot`). Once rebooted you can log into the system using the user you setup during the installation of the system. Logins are according to the [User Types](#user-types):

- user: **[`<OS_USERNAME>`]**
- pass: **[password]**

You can login via SSH to access the command line: `ssh -l <OS_USERNAME> -p 64295 <your.ip>`:

- user: **[`<OS_USERNAME>`]**
- pass: **[password, ssh key recommended]**

You can also login from your browser and access the T-Pot WebUI and tools: `https://<your.ip>:64297`
- user: **[`<WEB_USER>`]**
- pass: **[password]**
<br><br>

## Standalone First Start
There is not much to do except to login and check via `dps` if all services and honeypots are starting up correctly. You can use `dim` to review the installed Docker images including their `CREATED` age, then login to Kibana and / or Geoip Attack Map to monitor the attacks.
<br><br>

## Distributed Deployment
A distributed T-Pot is one **Hive** and any number of **Sensors**. Install the **Sensor** with the installer first (type `s`), then manage everything from the **Hive** with [`tpot sensors`](#the-t-pot-manager-tpot), or on the *Sensors* page of the `tpot` menu:

| Command | Does |
|---|---|
| `tpot sensors` | lists sensors with their host, version, last heartbeat, last attack event and state |
| `tpot sensors add` | deploys a sensor over SSH (`./deploy.sh` does the same) |
| `tpot sensors remove NAME` | revokes access and deletes the current heartbeat status, retaining history |
| `tpot sensors set NAME --host … --ssh-user …` | adds where a sensor is, i.e. for sensors of earlier releases |
| `tpot sensors cert` | shows the certificate of the **Hive** (key, issuer, end, the addresses it covers), `--renew` issues a self-signed one anew and reloads nginx, `--distribute` copies it to the sensors |
| `tpot sensors hive-address ADDRESS [NAME ...]` | sets the address the sensors reach the **Hive** on and restarts T-Pot there, see [Changing the HIVE address](#changing-the-hive-address) |
| `tpot sensors import` | gives the sensors of `lswebpasswd` / `lswebpasswd.lost` that `LS_WEB_USER` does not name their access back |
| `tpot sensors update [NAME ...] [--all] [--parallel N|all] [--dry-run] [-y] [--become-file FILE|--no-become-pass] [--accept-data-loss|--accept-data-loss-file FILE] [--resume|--discard]` | prepares and coordinates sensor updates from the **Hive** |

The **Hive** keeps a list of its sensors in `~/tpotce/data/sensors.json` (names, addresses, SSH user, date and version, no passwords). Sensors deployed with an earlier release are taken over from `LS_WEB_USER` the first time `tpot sensors` runs, add their addresses with `tpot sensors set` to manage them as well.

Update the **Hive** before its sensors, see [Sensor Logs](#sensor-logs).
Fleet updates precheck every selected sensor before starting. They run sequentially by default; parallel updates
start only after a successful canary. The *Sensors* page presents the same flow, with per-sensor progress,
failure decisions, resume and discard. `-y` confirms starting or resuming, but never approves reported data loss
or a rollback. A saved run can be continued with `tpot sensors update --resume`; `--discard` removes a stopped
run. A run interrupted during prechecks (`preparing`) cannot be resumed, but can be safely discarded from the
CLI or Sensors page. Fleet state lives outside the checkout at `~/.local/share/tpotce/fleet/` and does not
contain passwords. The Sensors page checks saved runs before asking for sensor sudo credentials, so a stopped
run can be discarded without them; credentials are requested only for prechecks or remote actions that need them.
Once a sensor's update completes, the HIVE waits up to 15 minutes for a fresh heartbeat with the target version;
this extendable window starts after the update, not when it begins.

### Sensor Logs
Fluent Bit on a **Sensor** reads the logs of its honeypots and sends every line unchanged over HTTPS to
`https://<hive>:64294`, with the access of the sensor (`TPOT_HIVE_USER`). Logstash on the **Hive** parses and
enriches these lines like the logs of the **Hive** itself, so a sensor's events in `logstash-*` look the same.
Every event names its sensor in `t-pot_sensor` and the log file it came from in `t-pot_log_path`.

Before it sends anything, Fluent Bit asks the **Hive** whether it takes this format, in two steps: first without the
login of the sensor, and only a **Hive** of this release, whose nginx answers that with HTTP 401 and
`X-TPot-Ingest: login`, is asked again with it, so an older **Hive** never gets the login. An older **Hive**, one whose
Logstash is not ready yet, or one that does not accept the login of the sensor (`TPOT_HIVE_USER`) gets nothing:
Fluent Bit reads no logs meanwhile, asks again every 5 minutes and `docker logs fluentbit` says why it waits.
`update.sh` on the **Sensor** asks the same way and warns in its summary. nginx of the **Hive** answers these
questions at most once a second per address (burst 5), before it checks the login; beyond that it answers HTTP 429,
`docker logs fluentbit` says that the **Hive** is busy (i.e. `The HIVE is busy (HTTP 429), next probe in 27 s.`) and
Fluent Bit asks again after 15 to 45 s, at random. Sensors behind one NAT share this limit, as nginx sees one
address for all of them. A question with the name of a known sensor costs nginx one bcrypt check of its password
(cost 5, about 1.4 ms per request), one with an unknown name none. Only the logs since the last T-Pot start wait on
the **Sensor**: every T-Pot start (also the daily reboot) rotates the logs, so a restart of the **Sensor** before the
**Hive** answers leaves the earlier lines in the rotated log files on the **Sensor**, they are not sent.
While the **Hive** cannot be reached once Fluent Bit sends, it keeps the lines on the disk of the **Sensor**
(`~/tpotce/data/fluentbit/storage`, up to `TPOT_SENSOR_BUFFER_MB`, 512 MB by default) and retries without a limit.
Beyond it the oldest lines are dropped. A single burst of lines larger than the limit before the first send loses
its newest lines, the log of Fluent Bit names it (`no available chunk`). When the **Hive** answers again, most of
the lines wait no longer than a few minutes; lines Fluent Bit already retried often during a long outage wait for
their next retry and can arrive up to about 35 minutes later. Each retry waits longer, at most 2000 s, which spares
a **Hive** that comes back under load.
`TPOT_SENSOR_BUFFER_MB` takes 64 to 1048576 (Fluent Bit counts 1 MB as 10^6 bytes, `tpot env set` or the
*Settings* page); the buffer shares the disk with the logs of the honeypots. A `docker-compose.yml` of your own
needs the line `FLB_STORAGE_LIMIT=${TPOT_SENSOR_BUFFER_MB:-512}M` in the `environment` of `fluentbit`, without it
Fluent Bit keeps 512 MB.
Next to the buffer, the read positions of the log files (`~/tpotce/data/fluentbit/offsets.db.*`) keep about 32
SQLite `-wal` files of about 4 MB each, about 123 MB together. They stay on purpose: they take little space, and
the write-ahead log writes every change once and syncs rarely, so it probably spares the SD card of a small
**Sensor**. This is not measured.
Lines longer than 1 MB are skipped, each with a warning in `docker logs fluentbit`; Logstash had no such limit.

**Update the Hive first.** A **Sensor** of 24.04.1 still sends with Logstash in the old format. The **Hive** refuses
these events, they are not stored, and the *Sensors* page and `tpot sensors list` show the sensor as **update
needed (events refused)** until 15 minutes after the last refusal; the *Status* page counts it as refused. Update such sensors right
after the **Hive** (`tpot sensors update`, or `update.sh` on the **Sensor**). The update puts `fluentbit` in the place
of `logstash` in the **Sensor** edition; a `docker-compose.yml` of your own that still runs Logstash is adapted after
a question at a terminal, with `update.sh --adapt-compose` or with `tpot customize`. Kept as it is, its honeypots go
on running and T-Pot warns that the **Hive** refuses its events. A **Sensor** of this release does not send to an
older **Hive**: the logs since its last T-Pot start wait until the **Hive** is updated, earlier lines stay in the
rotated log files on the **Sensor** and are not sent.

### Sensor Heartbeats
The *Sensors* page and `tpot sensors list` show **Sensor | Host | Version | Heartbeat | Last event | State**.
Fluent Bit on a sensor sends a heartbeat every minute, even without attacks. **Online** means the Hive received
one less than 180 seconds ago; exactly 180 seconds is **offline**. The offline time starts at that threshold.
No heartbeat means **unknown**, not offline, even if attack events are present. **No access** and **to take over**
take precedence. Online confirms the connection from the sensor's Fluent Bit to the Hive, **not** that every
honeypot is healthy. **update needed (events refused)** means the Hive refused events of the sensor in the old
format of 24.04.1 (see [Sensor Logs](#sensor-logs)); it is shown while that refusal is newer than the last
heartbeat and less than 15 minutes old.

Reachability uses the Hive's receive time, not the sensor's clock; a backlog can therefore appear online when
delivery resumes. The status follows the time a heartbeat was made on the sensor: an older heartbeat of the
backlog does not replace a newer one, unless the stored one was received more than 90 seconds before (so a
sensor whose clock went back heals itself). Table timestamps are UTC. *Last event* is independent, using the last seven days by default
(`tpot sensors list --days N`). The Manager refreshes the data every 30 seconds and ages the display every two
seconds without moving the selected row. The *Status* page summarizes online, offline and behind sensors, and
also names any unknown ones or retrieval errors.
On narrow terminals, scroll the table horizontally; the sensor column stays fixed and abbreviates long names.

A heartbeat's version takes precedence over the registry cache. Without a heartbeat, a version read by
`sensors add` over SSH is marked **checked DATE**. Old cache values have no check date and are marked
**not checked**: older Managers copied the Hive's version there. A known version different from the Hive's
configured runtime version is yellow and marked **behind** (including newer or custom tags).
An older sensor without `~/tpotce/version` can still be deployed; the read failure is reported and its version
stays unknown until a heartbeat supplies it. Heartbeats need the Fluent Bit and tpotinit images of this release.

Removing a sensor deletes only its current document in `tpot-sensor-status`, not heartbeat history or attack
events. A failed status deletion is reported as a partial removal; access stays revoked. Heartbeat history has
its own [retention](#log-persistence).

Kibana's **T-Pot Sensors** dashboard has current status, a heartbeat timeline, versions over time,
observed Fluent Bit starts and attack events per sensor. Its status table is independent of the
time picker, so an old offline sensor does not disappear. It includes only sensors that have sent
heartbeats; use the Manager for sensors with no heartbeat or no access.
The charts show their top 20 series. Heartbeat history contains every fifth heartbeat and uses the
sensor's clock; Fluent Bit starts use the time Fluent Bit started on the sensor and count distinct starts, not
samples. Short-lived processes without a fifth heartbeat cannot appear in that history. Attack charts still use
`logstash-*`; heartbeats never enter those indices.
With `TPOT_KIBANA_OBJECTS=keep`, add the dashboard explicitly with `tpot elastic import --mode add`
or the *Elastic* page. This adds missing objects without overwriting yours.

### Planning and Certificates
The **Sensor** checks the **Hive** against `~/tpotce/data/hive.crt`, a copy of `nginx.crt` of the **Hive** (`~/tpotce/data/nginx/cert/nginx.crt`), so the certificate has to cover the address the **Sensor** connects to. **T-Pot Init** only creates a self-signed certificate for one IP of the **Hive** host, which suits simple setups. A **Hive** reachable on more than one address (i.e. RFC 1918 and a public NAT IP) or a domain name needs these as SANs (Subject Alternative Name), otherwise Fluent Bit on the **Sensor** cannot validate the connection. For more details see [issue #1543](https://github.com/telekom-security/tpotce/issues/1543).

New certificates are ECDSA P-384, which costs the **Hive** far less CPU per connection than the RSA 8192 key of earlier releases. An existing **Hive** keeps its RSA certificate until you run `tpot sensors cert --renew --distribute`; `tpot sensors cert` and the *Sensors* page suggest it.

`tpot sensors add` checks the certificate for the address you give and offers to issue it anew if it does not cover it (a self-signed one; with a certificate of a CA it stops, see below). To do it ahead of time:
```
tpot sensors cert                                            # the certificate and the addresses it covers now
tpot sensors cert --renew --add my.primary.domain --add 1.2.3.4
tpot sensors cert --distribute                               # copy it to the sensors you have
```
`tpot sensors cert` shows the key of the certificate, whether it is self-signed or which CA issued it, its end and the addresses it covers, and warns 30 days before it expires; the *Sensors* page shows the same. `--renew` issues a new self-signed certificate (also when `nginx.crt` is missing or empty; one it cannot read it never replaces): it keeps the addresses the certificate has, adds the ones of `--add` and those the sensors use, keeps the old files as `nginx.crt.bak-<time>` and `nginx.key.bak-<time>` and reloads nginx, the honeypots go on running. Without a running nginx, T-Pot uses the new certificate from its next start on; with `--no-restart` nginx is not reloaded and takes it from the next start of T-Pot on (`tpot restart`). Browsers warn about the new certificate once more, and every sensor needs it: `--distribute` copies it over SSH and restarts Fluent Bit there (Logstash on a sensor of an older release; it warns about a sensor of this release whose `docker-compose.yml` still runs Logstash; it asks for the sudo password on the sensors, `--no-become-pass` if they need none). Sensors without a host or a login are skipped (`tpot sensors set NAME --host ... --ssh-user ...` adds where they are), and so are sensors without access to the **Hive** (`tpot sensors import` takes their line of `lswebpasswd` over where T-Pot keeps one, else `tpot sensors add` deploys them again). At the end it names the sensors it skipped or did not reach with the way to do it by hand: copy `nginx.crt` of the **Hive** to `~/tpotce/data/hive.crt` on the sensor, then restart T-Pot there (`sudo systemctl restart tpot`). It exits with 0 when every sensor it could try has the new certificate, also when skipped ones remain (it names them), and with 1 when a copy failed or none of the chosen sensors could be tried (nothing was copied). With no sensors registered there is nothing to copy (exit 0). Without a certificate `--distribute` copies nothing (exit 1), `tpot sensors cert --renew --distribute` issues one and copies it. The *Renew certificate* button of the *Sensors* page runs `tpot sensors cert --renew --distribute`.

The **Sensor** trusts the **Hive** by one rule, the same for Fluent Bit, its question to the **Hive** and `update.sh`: when one of the certificates in `hive.crt` is self-signed (the one of the **Hive**, or the root of your own CA appended to it), it trusts `hive.crt` alone; otherwise (a certificate of a public CA) it trusts the CA certificates of the system. Before it asks the **Hive**, the **Sensor** checks the certificate the way Fluent Bit does; a certificate it does not trust (i.e. an expired one, or a certificate of your own CA without its root) is named with the reason and the way out in `docker logs fluentbit` and in the summary of `update.sh`, and the logs wait.

A certificate of a CA is never replaced by T-Pot: `--renew` refuses it (exit 2) and names its issuer, and `tpot sensors add` stops before it grants the sensor any access if it does not cover the address of the **Hive** (reissue it at that CA with this address, or give `--hive-address` with an address it covers). To use one, put it into `nginx.crt` with its full chain (and its key into `nginx.key`):
- of a public CA (i.e. Let's Encrypt): the full chain;
- of your own CA: the full chain and the root of that CA at its end.

Then copy it to the sensors with `tpot sensors cert --distribute`. Renew it at its CA before it expires and run `tpot sensors cert --distribute` again.

Without `tpot` the certificate can be changed by hand:
```
sudo systemctl stop tpot

# Restrict a legacy key before OpenSSL opens it for rewriting.
if test -f "$HOME/tpotce/data/nginx/cert/nginx.key"; then
    sudo chmod 600 "$HOME/tpotce/data/nginx/cert/nginx.key"
fi
sudo openssl req \
    -nodes \
    -x509 \
    -sha384 \
    -newkey ec \
    -pkeyopt ec_paramgen_curve:P-384 \
    -keyout "$HOME/tpotce/data/nginx/cert/nginx.key" \
    -out "$HOME/tpotce/data/nginx/cert/nginx.crt" \
    -days 3650 \
    -subj '/C=AU/ST=Some-State/O=Internet Widgits Pty Ltd' \
    -addext "subjectAltName = IP:192.168.1.200, IP:1.2.3.4, DNS:my.primary.domain, DNS:my.secondary.domain"
    
sudo chown tpot:tpot "$HOME/tpotce/data/nginx/cert/"{nginx.key,nginx.crt}
sudo chmod 660 "$HOME/tpotce/data/nginx/cert/"{nginx.key,nginx.crt}

sudo systemctl start tpot
```
Then copy `nginx.crt` to `~/tpotce/data/hive.crt` on every sensor and restart T-Pot there.

Upgrade the **tpotinit and nginx images together**, refresh the edition/custom compose file and
recreate its containers. An old tpotinit reopens the permissions; an old nginx worker cannot read
the protected password files. The host `tpot` group (GID 2000) is trusted for administration;
keep membership restricted. The nginx directories must not carry custom access/default ACLs.
The two live password files remain individual read-only binds and are rewritten in place.
If either was manually removed or replaced, recreate nginx: HUP cannot rebind a file.
The root nginx master reads the certificate directory on start/reload;
the worker cannot open the key. Other services mounting all of `/data` must retain the compose
tmpfs masks on `nginx/conf` and `nginx/cert`. If a previous installation exposed credentials,
tightening modes does not revoke copies: rotate affected passwords and the key.

The T-Pot configuration file (`.env`) does allow to disable the SSL verification of the connections from Fluent Bit on the **Sensor** to the **Hive** by setting `LS_SSL_VERIFICATION=none` on the **Sensor** (the default is `full`). For security reasons this is only recommended for lab or test environments. Such a **Sensor** checks no certificate, nothing of the above affects it.

### Changing the HIVE address
A **Sensor** sends to the address in its `TPOT_HIVE_IP` and checks the **Hive** against the certificate in its `~/tpotce/data/hive.crt`. When the **Hive** moves to another address (i.e. a [migration](#migrating-to-a-supported-debian-host) to a host with a new address), change it on all registered sensors from the **Hive**:
```
tpot sensors hive-address <new address> [NAME ...]
```
or with *HIVE address...* on the *Sensors* page (all registered sensors). Options: `--no-become-pass` (sudo on the sensors needs no password), `-y` (do not ask). It
1. checks the address (an IPv4 address or a host name with an IPv4 (A) record, as for `tpot sensors add`), the certificate of the **Hive** and that the **Hive** runs (it waits for the sensors in its Elasticsearch),
2. logs in on each sensor with its SSH key on port `64295` and checks that it is a T-Pot **Sensor** of a known release on Debian, held by no migration and in no update; a sensor of a saved [fleet update](#distributed-deployment) waits until that update is finished (`tpot sensors update --resume`) or dropped (`--discard`). Every sensor it leaves as it is is named with the reason,
3. asks once and, where the certificate of the **Hive** does not cover the new address, issues a self-signed one anew for the old and the new addresses and reloads nginx (a certificate of a CA that does not cover it stops it before any change: get one with the new address from the CA first, see [Planning and Certificates](#planning-and-certificates)),
4. runs the Ansible playbook `installer/install/sensor_hive.yml` on the sensors: it copies the certificate, sets `TPOT_HIVE_IP` and restarts T-Pot there (Ansible asks for the sudo password on the sensors); after a renewal the other sensors of the **Hive** get the new certificate as well (which restarts their Fluent Bit), except those a migration holds, in an update or of a saved fleet update: each is named with `tpot sensors cert --distribute NAME` for when it is done; one it cannot ask is named for by hand,
5. waits up to 5 minutes until the **Hive** hears of each sensor at the new address: a heartbeat of its restarted Fluent Bit, for a sensor of 24.04.1 its refused events,
6. reads `TPOT_HIVE_IP` back on every sensor it changed (also after Ctrl+C), records the new address of each that has it, names what is left to do by hand and the command back to the old address.

After Ctrl+C no further changes are started. The final read-back and report still finish, even after another Ctrl+C; each SSH probe keeps its 15-second timeout. A local registry write failure does not stop the remaining probes or hide the actual sensor state: the report names the failure and the command to repair that entry.
Each probe reads the selected Compose file with `docker compose config --services` (at most 10 seconds),
using the sensor checkout and its `.env`. Networks and volumes do not count as shippers. A missing or
invalid configuration, unavailable Compose or timeout fails the check explicitly; Compose error output
is not forwarded because it may include credentials.

Before the first run from a new **Hive** (i.e. after a migration) it needs a key login on every sensor: `ssh-keygen` once, then `ssh-copy-id -p 64295 <Sensor_SSH_USER>@<Sensor_IP>`. Sensors deployed with an earlier release need their address first: `tpot sensors set NAME --host <Sensor_IP> --ssh-user <Sensor_SSH_USER>`. Change the address of a sensor of 24.04.1 first, then update it with `tpot sensors update`: the update waits for the heartbeat of the sensor on this **Hive**. Exit codes: `0` every sensor it tried sends to the new address and its registry entry was saved, `1` one does not, none could be tried, a registry entry could not be saved or one that should get the new certificate could not be asked, `2` a wrong option, an address or certificate it cannot take or no terminal to ask (use `-y`), `130` cancelled, including after a registry error.

By hand: first on the **Hive**, if `tpot sensors cert` does not list the new address among those the certificate covers (i.e. after a migration, its `nginx.crt` came along with the old address), issue it anew with the new one: `tpot sensors cert --renew --add <new address>` (a certificate of a CA: reissue it there); a **Sensor** refuses a **Hive** whose certificate does not name the address it sends to. Then on the **Sensor**: set `TPOT_HIVE_IP=<new address>` in `~/tpotce/.env`, copy `~/tpotce/data/nginx/cert/nginx.crt` of the **Hive** to `~/tpotce/data/hive.crt` and restart T-Pot (`sudo systemctl restart tpot`). Then on the **Hive**: `tpot sensors set NAME --hive-address <new address>`, which only records the address, it changes nothing on the sensor.

### Deploying Sensors
Once you have rebooted the **Sensor** as instructed by the installer, log into the **Hive** and run:
```
tpot sensors add
```
It asks for the address of the **Sensor** (an IP address or a host name, an alias of your `~/.ssh/config` too), the user T-Pot was installed with there (never `tpot`: that name belongs to the containers and the installer stops on it) and the address the **Sensor** reaches the **Hive** on (proposed from the route to the sensor), or take them as options: `--host`, `--ssh-user`, `--hive-address`, `--ssh-port` (default `64295`, i.e. for a sensor behind NAT), `--no-become-pass` (sudo on the sensor needs no password), `--yes` (do not ask). Then it
1. checks that it can log in with an SSH key on port `64295`, and offers to create a key (`ssh-keygen`) and copy it to the **Sensor** (`ssh-copy-id`, you enter the password of the sensor user once),
2. checks the certificate of the **Hive** covers the address of the **Hive** (see [Planning and Certificates](#planning-and-certificates)): a self-signed one that does not is issued anew after a question and nginx is reloaded, a certificate of a CA that does not stops it here,
3. creates the access of the sensor (a name like `sensor-<adjective>-<noun>` and a random password, added to `LS_WEB_USER` of the **Hive**),
4. runs the Ansible playbook `installer/install/deploy.yml` on the **Sensor**: it stops T-Pot there, copies the certificate, switches to the `SENSOR` edition, sets `TPOT_TYPE`, `TPOT_HIVE_USER` and `TPOT_HIVE_IP` and reboots the **Sensor** (Ansible asks for the sudo password on it),
5. records the sensor and shows its password once - the **Sensor** has it already, keep it only if you want to set the **Sensor** up again by hand.

The address of the **Hive** is an IPv4 address or a host name with an IPv4 (A) record: the **Sensor** sends its logs to `https://<address>:64294`, which does not work with an IPv6 address, and its containers have no IPv6 (the default Docker network) and do not read the `/etc/hosts` of the **Sensor**, so a name with only an IPv6 (AAAA) record does not work either. An IPv6-only **Hive** cannot take sensors yet.

If the deployment fails the access is taken back, the log is in `~/tpotce/data/deploy_sensor.log`. Without `tpot` (i.e. no internet to set up its Python packages) `./deploy.sh` runs the previous interactive deployment; deploy an SSH key to the **Sensor** first then (`ssh-keygen`, `ssh-copy-id -p 64295 <Sensor_SSH_USER>@<Sensor_IP>`).
<br><br>

### Sensor Status
`tpot sensors` shows for every sensor whether it may send (`LS_WEB_USER`), its hostname and when its last event arrived (from Elasticsearch on the **Hive**, the last 7 days, `--days` for more). The **Hive** knows which sensor sent an event because its nginx passes the sensor user on and Logstash stores it as `t-pot_sensor` with every event. The **Hive** refuses the events of a sensor of 24.04.1 until it is updated (see [Sensor Logs](#sensor-logs)). Events the **Hive** stored before its update to this release carry no sensor name, `tpot sensors` lists their hostnames separately.
<br><br>

### Removing Sensors
Run `tpot sensors remove <NAME>` on the **Hive**. It removes the sensor from `LS_WEB_USER` and from the list of sensors, it cannot send to the **Hive** from then on, no restart needed. Nothing is changed on the **Sensor** itself, now you can safely delete the **Sensor** machine.<br>
By hand: decode the entries of `LS_WEB_USER` in `~/tpotce/.env` of the **Hive** (`echo <base64_string> | base64 -d`), remove the one with the name of the sensor and restart T-Pot.
<br><br>

## Community Data Submission
T-Pot is provided in order to make it accessible to everyone interested in honeypots. By default, the captured data is submitted to a community backend. This community backend uses the data to feed [Sicherheitstacho](https://www.sicherheitstacho.eu/).
You may opt out of the submission by removing the `# Ewsposter service` from `~/tpotce/docker-compose.yml` by following these steps:
1. Stop T-Pot services: `systemctl stop tpot`
2. Open `~/tpotce/docker-compose.yml`: `micro ~/tpotce/docker-compose.yml`
3. Remove the following lines, save and exit micro (`CTRL+Q`):
```
# Ewsposter service
  ewsposter:
    container_name: ewsposter
    restart: always
    depends_on:
      tpotinit:
        condition: service_healthy
    networks:
     - ewsposter_local
    environment:
     - EWS_HPFEEDS_ENABLE=false
     - EWS_HPFEEDS_HOST=host
     - EWS_HPFEEDS_PORT=port
     - EWS_HPFEEDS_CHANNELS=channels
     - EWS_HPFEEDS_IDENT=user
     - EWS_HPFEEDS_SECRET=secret
     - EWS_HPFEEDS_TLSCERT=false
     - EWS_HPFEEDS_FORMAT=json
    image: ${TPOT_REPO}/ewsposter:${TPOT_VERSION}
    pull_policy: ${TPOT_PULL_POLICY}
    volumes:
     - ${TPOT_DATA_PATH}:/data
     - ${TPOT_DATA_PATH}/ews/conf/ews.ip:/opt/ewsposter/ews.ip
```
4. Start T-Pot services: `systemctl start tpot`

It is encouraged not to disable the data submission as it is the main purpose of the community approach - as you all know **sharing is caring** 😍
<br><br>

## Opt-In HPFEEDS Data Submission
As an Opt-In it is possible to share T-Pot data with 3rd party HPFEEDS brokers.
1. Follow the instructions [here](#community-data-submission) to stop the T-Pot services and open `~/tpotce/docker-compose.yml`.
2. Scroll down to the `ewsposter` section and adjust the HPFEEDS settings to your needs.
3. If you need to add a CA certificate add it to `~/tpotce/data/ews/conf` and set  `EWS_HPFEEDS_TLSCERT=/data/ews/conf/<your_ca.crt>`.
4. Start T-Pot services: `systemctl start tpot`.
<br><br>

# Remote Access and Tools
Remote access to your host / T-Pot is possible with SSH (on **`tcp/64295`**) and some services and tools come with T-Pot to make some of your research tasks a lot easier.
<br><br>

## SSH
According to the [User Types](#user-types) you can login via SSH to access the command line: `ssh -l <OS_USERNAME> -p 64295 <your.ip>`:

- user: **[`<OS_USERNAME>`]**
- pass: **[password]**
<br><br>

## T-Pot Landing Page 
According to the [User Types](#user-types) you can open the T-Pot Landing Page from your browser via `https://<your.ip>:64297`:

- user: **[`<WEB_USER>`]**
- pass: **[password]**

**Honey** is the default effect on a first visit; the page keeps your saved choice of Honey, Comb or Network.
Honey and Comb open with a wave of hexagons spreading from the T-Pot logo. In Network, light branches
from the logo along the links before the nodes drift on. These animations play when you open the page
or choose a different effect, not when the dashboard refreshes. Reduced motion shows the finished background immediately.
Hover over a tool or focus it with the keyboard to fill its cell. In Honey mode, new attacks feed drops from
the dipper; bursts are grouped. The glass level follows the last 60 seconds on a logarithmic scale up to
10,000 events per minute, regardless of the dashboard time range. Missing readings hold the level rather
than emptying the glass. With reduced motion or without WebGL 2, the glass uses a still SVG and the links
work as usual.

![T-Pot-WebUI](doc/tpotwebui.png)
<br><br>

## Kibana Dashboard
On the T-Pot Landing Page just click on `Kibana` and you will be forwarded to Kibana. You can select from a large variety of dashboards and visualizations all tailored to the T-Pot supported honeypots.

The T-Pot Kibana image disables telemetry (`telemetry.optIn: false`) and its *Help us improve* banner (`telemetry.banner: false`). The generic insecure-cluster notice is separate: select *Don't show again*, then *Dismiss* to remember that choice. It is stored in this browser for the Kibana server path, across spaces; clearing browser storage or using another browser can show it again. Other security errors are not suppressed.

![Dashboard](doc/kibana_a.png)
<br><br>

## Attack Map
On the T-Pot Landing Page just click on `Attack Map` and you will be forwarded to the Attack Map. Since the Attack Map utilizes web sockets you may need to re-enter the `<WEB_USER>` credentials.

The `map` image builds from the upstream [`next` branch](https://github.com/telekom-security/t-pot-attack-map/tree/next), without a commit pin. Rebuild the image without Docker's build cache to pick up newer commits on that branch.

![AttackMap](doc/attackmap.png)
<br><br>

## Cyberchef
On the T-Pot Landing Page just click on `Cyberchef` and you will be forwarded to Cyberchef.

![Cyberchef](doc/cyberchef.png)
<br><br>

## Elasticvue
On the T-Pot Landing Page just click on `Elasticvue` and you will be forwarded to Elasticvue.

![Elasticvue](doc/elasticvue.png)
<br><br>

# Configuration

## The T-Pot Manager (tpot)
**Names:** *T-Pot* is the honeypot platform. The *T-Pot Manager* is the tool that sets it up and runs it, started with the command `tpot` (the installer links it to `/usr/local/bin/tpot`). The service that runs T-Pot is `tpot.service`. So *Restart T-Pot* restarts the honeypots, *Restart the Manager* only starts the menu anew.

**Event counts:** the Manager, `tpot attackers` and the landing page count documents from known
honeypot log types indexed on this HIVE, including connected sensors. These are not unique
attacks. NGINX access logs, NSM observations (Suricata and p0f), Ddospot reflection victims and
unknown service types do not count. Hour totals cover the rolling last hour; source IP counts
use Elasticsearch's approximate cardinality. The minute chart is a rounded display, not the
source of the hour total. Adding a honeypot requires its log type in the shared checks inventory;
catalogue coverage tests enforce this even when that honeypot runs only on a sensor.

After a local login on a host with the [ISO's graphical terminal](#t-pot-iso-preview), `tpot` without arguments opens the fullscreen Manager without a desktop. `TPOT_TERMINAL=off tpot` keeps the text console. SSH and commands with arguments are unchanged.

`tpot` configures and runs T-Pot from one place. Without arguments it opens the grouped T-Pot Manager menu; every menu page has a command as well. *Where* says where a command works: on every host (also on macOS, where it prepares the configuration of a T-Pot host), on a T-Pot host (Linux with systemd, not WSL2) or on a HIVE (not on a SENSOR). The T-Pot Manager does not run on Windows:

The menu, command help and page search use four task groups: *Monitor*
(Status, Checks, Images), *Configure* (Edition & services, LLM, Settings),
*Access* (Sensors, Web users), and *Data & maintenance* (Elastic, Update & backup).
Status stays first. Its *Overview* separates operation (honeypots, NSM and
infrastructure), honeypot events and items needing attention. Check results are
dated historical results, not current container health. *Run* includes running
containers whose healthcheck is starting or unhealthy; *Healthy* counts only
successful healthchecks, so the columns are not added together. The *Services*
tab retains every service; Enter shows its complete status, image and port
mappings. Both tabs scroll independently, with Start/Stop/Restart outside their
scrolling content. At 80x24 the overview is compact; larger terminals add event
and source rankings. At narrow widths Settings uses a two-row
header instead of letting its path squeeze out the form.

Installation and menu tasks keep their phase, result and output regions in place.
Scroll back without new output pulling you to the bottom; **L** expands or shrinks
the scrollable output. Running honeypot/pipeline checks have a separate live table:
Enter shows all seven stage explanations for the selected honeypot. These are
live observations, not a completed result; reporting release and cleanup still
finish before the Checks page reads the final result.

Check cleanup totals describe the **whole run**, not the honeypot selected in the
detail dialog. Identifiable test events disappear from Elasticsearch intentionally;
raw honeypot logs are not deleted. Possible probe events that cannot safely be
distinguished from real traffic remain. The result names source-less event counts
and the types searched for them (for example Dicompot), without assigning those
ambiguous events to a particular probe. `--keep` leaves the test events in Elasticsearch.

| Command | Menu | Where | Does |
|---|---|---|---|
| `tpot` | | every host | the menu |
| **Monitor** | | | |
| `tpot status` | *Status* | T-Pot host | version, edition, type, service state and containers |
| `tpot attackers [--hours H] [--count N] [--plain]` | *Status* (top five) | T-Pot host, HIVE | the source IPs with the most attacks, with country and reputation (`--plain`: only the IPs, one per line) |
| `tpot check honeypots [--only A,B] [--no-geo] [--keep] [--timeout S] [--dry-run] [-B\|--become-file FILE] [-y]` | *Checks* | T-Pot host | probes every honeypot of this host and follows it from the port through its answer, its log line, Elasticsearch and GeoIP (a test event with a fixed test IP) to the Attack Map, a table of the stages at the end (`~/.local/share/tpotce/checks/last.json`); ewsposter sends nothing meanwhile, so real attacks of those minutes are not reported either; asks first (`-y` confirms, without a terminal it needs `-y`, exit 2); the test events are removed from Elasticsearch afterwards in two passes a minute apart, only those that are the check's own beyond doubt (its token, a test IP with its marker port, or a test IP with its type in the window for the four honeypots that log no source port, go-pot, hellpot, h0neytr4p and honeyaml, the probe source with a source port of the probe; never Suricata or P0f), the probe events it cannot tell apart from real ones stay and are counted with a Kibana link (`--keep` leaves them all); a SENSOR checks port, answer and log line; a honeypot whose ewsposter module cannot be held (its idle pass fails, `hold.ack` names it) gets no probe and no test event, its row says why and fails; exit 1 when a stage failed, 3 when ewsposter did not confirm its hold (nothing probed). The *Checks* page runs it in the task screen after its question (the switches *Geo probe* and *Clean up afterwards* are `--no-geo` and `--keep`), shows the stages of the last check from `last.json` with the details of each honeypot on enter (its Kibana link and the cleanup), says whether ewsposter is held or stuck, and also runs the service requests and the nmap scan of `hptest.sh --nmap` |
| `tpot check pipeline [--only A,B] [--keep] [--timeout S] [--dry-run] [-B\|--become-file FILE] [-y]` | *Checks* | T-Pot host, HIVE | the same without the probes: a test event per honeypot from its log through Logstash, Elasticsearch and Redis to the WebSocket of the Attack Map, removed from Elasticsearch afterwards; a SENSOR refuses it (exit 2) |
| `tpot check cleanup [--dry-run] [-y]` | *Checks* | T-Pot host | removes the test events of earlier checks whose cleanup did not run through (Elasticsearch down, a reboot during the check; `~/.local/share/tpotce/checks/pending`), by the rules of their cleanup and in their window, one pass (a file that names more than its run can have sent is refused and kept, nothing of it deleted; while a check runs it does nothing); asks first (`-y` confirms, without a terminal it needs `-y`, exit 2), exit 1 when Elasticsearch failed (the runs stay pending); every check does it first as well, before it takes the hold. The *Checks* page names such runs and has *Remove them now* |
| `tpot images` | *Images* | T-Pot host | Docker images, `dim` is short for it |
| `tpot ps [--watch [SECONDS]]` | *Status* | T-Pot host | containers with status and ports, `dps` / `dpsw` are short for it |
| **Configure** | | | |
| `tpot customize [OPTIONS]` | *Edition & services*, `c` | every host | the [customizer](#customize-t-pot-honeypots-and-services) |
| `tpot edition [list]` / `tpot edition set EDITION` | *Edition & services* | every host | the editions, and switching to another one: T-Pot stops, `docker-compose.yml` is kept in `~/tpot_backups`, the edition takes its place, T-Pot starts again; off a T-Pot host (macOS) only `docker-compose.yml` and `.env` of the checkout change, nothing is started |
| `tpot env [list [--all] [--show-secrets]]` | *Settings* (*All settings*) | every host | the [settings](#t-pot-config-file) in `.env` that matter for this T-Pot, secrets masked |
| `tpot env get KEY` / `tpot env set KEY=VALUE …` | *Settings* | every host | read or change a setting, it is only written if it is valid afterwards |
| `tpot env check` | `ctrl+f` *Check the settings* | every host | checks `.env` as T-Pot does on start, exit code 1 on errors |
| `tpot sudo [status\|secure\|convenient] [-y] [--become-file FILE] [--user-password-file FILE]` | *Settings* (Host) | T-Pot host | checks or changes this login user's sudo mode; foreign rules stay untouched, the effective password requirement is shown |
| `tpot llm [detect [--scan]\|models\|test]` | *LLM* | every host | the LLM backends of Beelzebub and Galah: their settings, find an Ollama (the configured URLs, this host, its Docker bridges and gateways; `--scan` asks every address of the /24 of this host, after a confirmation), list the models, send a short test prompt |
| **Access** | | | |
| `tpot sensors [list\|add\|remove\|set\|cert\|import]` | *Sensors* (`set` is *Edit*, `import` is *Take over*) | T-Pot host, HIVE | the [sensors](#distributed-deployment) of a HIVE |
| `tpot sensors hive-address ADDRESS [NAME ...] [--no-become-pass] [-y]` | *Sensors* (*HIVE address...*) | T-Pot host, HIVE | sets the address the sensors reach the HIVE on (their `TPOT_HIVE_IP`) and restarts T-Pot there, the certificate renewed where it does not cover it, see [Changing the HIVE address](#changing-the-hive-address) |
| `tpot sensors update [NAME ...] [--all] [--parallel N\|all] [--dry-run] [-y] [--become-file FILE\|--no-become-pass] [--accept-data-loss\|--accept-data-loss-file FILE] [--resume\|--discard]` | *Sensors* | T-Pot host, HIVE | prepares all targets first, runs one canary before any parallel updates, verifies service/container health and a fresh heartbeat with the target version; failures can be retried, skipped, rolled back explicitly or resumed, and `-y` never approves data loss |
| `tpot sensors sudo [NAME ...] status\|secure\|convenient [-y] [--become-file FILE] [--user-password-file FILE]` | *Sensors* | T-Pot host, HIVE | the same sudo-mode operation over SSH, on the named registered sensors or all when no names are given; uses their registered login users and ports |
| `tpot users [list\|add\|passwd\|remove\|import]` | *Web users* (`import` is *Take over*) | HIVE | the [web users](#add-users-to-nginx-t-pot-webui), changes count right away |
| **Data & maintenance** | | | |
| `tpot elastic [status]` / `tpot elastic retention [DAYS\|off] [--sensor-history] [--adopt] [--force] [--accept-data-loss]` | *Elastic* | T-Pot host, HIVE | event retention (`TPOT_ES_RETENTION`, policy `tpot`), or with `--sensor-history` heartbeat history (`TPOT_SENSOR_STATUS_RETENTION`, policy `tpot-sensor-status`); a shorter time always asks first (also with `-y`; without a terminal `--accept-data-loss`), T-Pot never shortens it on its own, and lists the indices it deletes; a policy changed in Kibana is left alone until you keep it (`--adopt`, its days go into `.env`) or apply a value to it (`--force` applies the `.env` value, or the given value), `DAYS` alone writes only `.env` then and says so (exit 0), as the pages do; where Elasticsearch cannot be read it says why and writes only `.env`. `status` shows both retentions, `TPOT_KIBANA_OBJECTS` and what an import would bring (new, to update, the same, yours), or why Kibana cannot be read |
| `tpot elastic export [FILE]` / `tpot elastic import [--mode add\|update\|overwrite] [--dry-run] [-y]` / `tpot elastic import --prune [--dry-run] [-y]` / `tpot elastic restore FILE [-y]` | *Elastic* | T-Pot host, HIVE (with Kibana) | T-Pot's [Kibana objects](#kibana-objects): `export` saves every object into `~/tpot_backups` (or into the new `FILE`); `import` brings T-Pot's objects in as the mode does (default `update`: the missing and the unchanged ones, yours stay), `--dry-run` only shows what it would do, `overwrite` lists the objects of yours it replaces and asks first (`-y` confirms, without a terminal it needs `-y`, exit 2); `import --prune` imports nothing, it lists the unchanged objects of earlier releases that this one no longer ships and removes them after an export and its question (default no, `-y` confirms, without a terminal it needs `-y`, exit 2; with `--mode` exit 2); `restore` checks the file, asks and imports every object of it, the advanced settings too; `restore` and `import` with `update` or `overwrite` export first and import nothing if that fails (`add` replaces nothing and makes no export); exit 1 on an error or an object Kibana refused, "This edition runs no Kibana." where it has none |
| `tpot migrate inspect --source DIR` / `export --source DIR --output FILE [--history] [-y] [-B FILE]` / `resume-source --source DIR [-y] [-B FILE]` / `validate FILE` / `import FILE [--yes]` | *Update & backup* (*Export for a migration ...*, *Resume the source*; `inspect`, `validate`, `import` on the command line) | Linux source host; import on a fresh supported Debian 13 target | inspect/export configuration and identity, optionally export a frozen history snapshot, explicitly resume its source, validate a package, or stage it for `install.sh --migration`, which restores and verifies a history before T-Pot starts |
| `tpot install [--classic] [--sudo-nopasswd] [--become-file FILE] [--user-password-file FILE]` | `ctrl+f` *Install T-Pot* | Linux without T-Pot | the installer assistant, see [Get and install T-Pot](#get-and-install-t-pot) (the installer starts it for you) |
| `tpot restore [OPTIONS]` | *Update & backup* | T-Pot host | runs `~/tpotce/restore.sh` with your options; the menu lets you pick the archive and its parts and asks before it replaces `data/` (naming the size of the Elasticsearch data when the archive holds it) |
| `tpot setup [--force] [--wheels DIR]` | *Update & backup* (*Rebuild the Manager's packages*) | every host | sets up or refreshes the Python packages of `tpot`; `--force` builds the venv anew, next to the old one, swapped when it works; `--wheels` installs from a folder of wheels first, without the internet (the T-Pot ISO has them, default `TPOT_WHEELS`), PyPI only when they do not fit |
| `tpot start` / `stop` / `restart` | *Status* | T-Pot host | `sudo systemctl … tpot.service` |
| `tpot uninstall [--keep-sudo-rule]` | *Update & backup* | T-Pot host | removes T-Pot, with a full backup first if you like; keeps its sudo rule on request or if removing it risks access, see [Uninstall T-Pot](#uninstall-t-pot) |
| `tpot update [OPTIONS]` | *Update & backup* | T-Pot host | runs `~/tpotce/update.sh` with your options, i.e. `tpot update -y`; the menu runs it with its phases and log, after `--check-data-loss` and a question if the update would [lose data](#loss-of-data) |

`tpot migrate` runs without the Manager's Textual venv. Its cross-host flow and limitations are documented under [Migrating to a Supported Debian Host](#migrating-to-a-supported-debian-host).

The installer links `~/tpotce/tpot` to `/usr/local/bin/tpot` and `update.sh` keeps it up to date. Most `tpot` commands run from a Python venv of their own in `~/.local/share/tpotce/venv`, set up on first use from pinned and hash-checked packages (it needs pypi.org once, and `python3-venv`, which the installer brings along). `update.sh`, `restore.sh` and the other scripts keep working on their own, `tpot` only calls them. Do not run `tpot` as root, it uses `sudo` where needed.

The menu starts with the T-Pot ANSI logo in the style of the BBS days: its parts come together, it runs its animation once (honey drops, a light over the lettering) while the version and the credits type themselves, then it crumbles into the dark (about eight seconds, any key goes on at once, not in a terminal smaller than 80 x 24, `TPOT_SPLASH=off` leaves it out). The arrow keys move through it, on every page and in every dialog: up / down in the menu on the left, right or enter into the page; on a page up / down go from line to line (a row of buttons is one line, lists and tables first to their end), left / right along the line and between tabs, left at the start of a line back to the menu (in a text field left / right move the cursor and only go on to the button next to it), enter on a list you choose from (editions, backups) takes the choice and goes on to its buttons, on a web user or sensor it offers the actions of that row, esc back to the menu. On the *Settings* page up / down go from setting to setting (the one you are on is framed, changed ones are tagged *changed*), enter or space opens a list or flips a switch, `ctrl+s` saves (on the *LLM* page too, the footer shows it). `ctrl+f` finds every page, action and setting (*find* in the footer), `f2` switches between the icon sets. The default icons are symbols every font has, `nerd` needs a [Nerd Font](https://www.nerdfonts.com) in the terminal you look at (on the other end of an SSH connection that is the font of your own computer), `ascii` uses plain characters only. Your choice is kept in `~/.config/tpotce/tpot.json`, `TPOT_ICONS` (`unicode`, `nerd` or `ascii`) in the environment wins over it. **Colours:** the T-Pot Manager shows its true colours where the terminal says it can: `COLORTERM=truecolor`, a `TERM` of a true colour terminal (kitty, Ghostty, Alacritty, foot, WezTerm, Contour, Rio, `*-direct`) or, outside tmux and screen, a terminal that says who it is (`TERM_PROGRAM` of iTerm2, WezTerm, VS Code, Ghostty, Hyper, Tabby, Rio or Warp, `LC_TERMINAL=iTerm2`, GNOME Terminal and the other VTE terminals by `VTE_VERSION`, Konsole, Windows Terminal). The T-Pot scripts follow the same rule. Where the terminal only says 256 colours (SSH from most terminals, tmux, the Terminal of macOS), the T-Pot Manager takes a palette of its own made for 256 colours (the dark magenta would turn into maroon otherwise), and one made of the 16 ANSI colours where the terminal says only those (`TERM=xterm` as PuTTY sets it, `TERM=screen`). To get the true colours over SSH, see [True colours over SSH](#true-colours-over-ssh), or choose them with `TPOT_COLORS=truecolor` (`auto`, `truecolor`, `256` or `16`, also in the palette, `ctrl+f` *Colours*, from the next start on). The *Status* page counts the services of the compose file in use by group (honeypots, NSM, infrastructure: running, healthy, starting, failed, stopped; other containers on the host are not shown and not counted, `tpot ps` lists them all), names what needs attention and the last check, shows CPU, memory and the disk of the T-Pot data, and on a HIVE the honeypot events from Elasticsearch: per minute of the last hour, the totals of the hour and the day, the source IPs of the hour (an estimate), how long ago the newest event came in and the busiest honeypots; its *Services* tab lists every service with its group, status and number of ports, Enter shows its complete status, image and port mappings. The header on top of every page says what this T-Pot is (type, edition, version and branch, host and checkout, the address of the web UI or, on a SENSOR, of its HIVE) and how it is doing (the service and how long it runs, the containers that are up, the uptime and load of the host, and a disk of the T-Pot data that is more than 90 % full).

### What depends on the host and the edition
The menu shows every page everywhere; a page that cannot work on this host stays in the menu, dimmed with a lock, and says why and what does the job instead:
- **T-Pot host only** (Linux with systemd, not WSL2): *Status*, *Images*, *Checks*, *Update & backup* and *Sensors*. On macOS, where T-Pot does not run, these pages are locked; `ctrl+f` still lists their actions (start, stop, update, ...) and says the same.
- **HIVE only**: *Web users* and *Sensors*. A SENSOR has no web UI and is managed from its HIVE, so both are locked there.
- **Every host**: *Edition & services* (on macOS a switch only prepares `docker-compose.yml` and `.env` of the checkout), *Settings*, *LLM*.
- **Settings follow the edition**: the *Settings* page and `tpot env list` show the settings of the services in your `docker-compose.yml` and of your T-Pot type. *All settings* (`--all`) shows the rest too, tagged *not in your edition* or *only on a SENSOR*.
- **LLM settings are always shown**: those of Beelzebub and Galah, also when they are not in your edition, tagged *not in your edition*, so they are ready when you add them; their problems only warn then (T-Pot does not check them for a service it does not run). The *LLM* page offers *Add … to the edition*.
- `tpot install` is offered (`ctrl+f` *Install T-Pot*) only on a Linux host without T-Pot.

### True colours over SSH
iTerm2 is recognised over SSH by itself: it sets `LC_TERMINAL=iTerm2`, which the ssh of macOS sends along with the other `LC_*` and T-Pot accepts; kitty and Ghostty send a `TERM` of their own, which is enough as well. Other terminals say they can show true colours with `COLORTERM=truecolor`, which SSH does not take along by itself, so on the T-Pot host the T-Pot Manager only learns about 256 colours and uses its palette for them. To bring the true colours along:

1. T-Pot accepts `COLORTERM` and `LC_TERMINAL`: the installer writes `AcceptEnv COLORTERM LC_TERMINAL LC_TERMINAL_VERSION` to `/etc/ssh/sshd_config.d/tpot.conf` (some distributions, e.g. Debian 13, accept them already). On a T-Pot installed before, `update.sh` brings the `AcceptEnv COLORTERM` of an earlier T-Pot to this line (only that file as T-Pot wrote it, checked with `sshd -t`, then SSH is reloaded; a file you changed stays as it is). Without the update, or with a file of your own, add it yourself:
   ```
   echo "AcceptEnv COLORTERM LC_TERMINAL LC_TERMINAL_VERSION" | sudo tee /etc/ssh/sshd_config.d/tpot.conf
   sudo sshd -t && sudo systemctl reload ssh
   ```
2. Your SSH client sends it, in `~/.ssh/config` on your own computer (the ssh of macOS and most Linux distributions only sends `LANG` and `LC_*` by itself):
   ```
   Host my-tpot
     HostName 192.168.1.10
     Port 64295
     SendEnv COLORTERM
   ```
   An SSH connection that is already open (`ControlMaster` / `ControlPersist`) keeps the environment it was opened with: close it once with `ssh -O exit my-tpot`.

Or choose the colours without SSH's help: `TPOT_COLORS=truecolor tpot` (or `export TPOT_COLORS=truecolor` in `~/.bashrc` of the T-Pot host), or `ctrl+f` *Colours: truecolor*, which is kept in `~/.config/tpotce/tpot.json`. Only do so if your terminal can show true colours (iTerm2, GNOME Terminal, Konsole, Windows Terminal, kitty, WezTerm can), otherwise the colours come out wrong. In tmux and GNU screen the terminal outside does not count, because they draw. A tmux on the T-Pot host sets `TMUX`, there `COLORTERM` counts once it reaches the shell in tmux. With a tmux on your own computer and SSH in it, nothing tells the T-Pot host it is tmux, so the default `TERM` of tmux, `screen*`, counts as GNU screen: give tmux `set -g default-terminal tmux-256color` in `~/.tmux.conf`, then `COLORTERM` counts as well. In GNU screen T-Pot ignores `COLORTERM` (screen 4 has no true colours), there only `TPOT_COLORS` (or the choice in `tpot.json`) brings them, for a screen that can show them. With only 16 colours (PuTTY's default terminal type is `xterm`) set *Connection → Data → Terminal-type string* to `xterm-256color` in PuTTY, or use `TPOT_COLORS`.
<br><br>

## T-Pot Config File
T-Pot offers a configuration file providing variables not only for the docker services (i.e. honeypots and tools) but also for the docker compose environment. The configuration file is hidden in `~/tpotce/.env`. There is also an example file (`env.example`) which holds the default configuration. If `.env` is missing, the installer creates it from `env.example`; it writes the file with owner-only permissions. The installer also writes the active `docker-compose.yml` from the selected edition or customizer configuration.<br>
Before the first start add a web user with `tpot users add` or set up the `WEB_USER` manually as described [here](#add-users-to-nginx-t-pot-webui). 

`update.sh` adds settings that are new in `env.example` to your `.env` with their defaults and comments out settings that are no longer used (unless your `docker-compose.yml` still uses them), your values are never changed.

Both runtime files are local and are not tracked by Git. The installation assistant previews defaults without creating either file until you confirm installation.

The generated configuration files carry a fingerprint of their release sources. If those sources change after a manual Git operation, the T-Pot Manager blocks configuration-writing actions and asks you to run `tpot update` first. Changing your local values does not trigger this check; start, stop and restart remain available. Installation and updates install warning-only Git hooks where no hooks of your own exist; foreign hooks and shared hook directories are left unchanged.

A compose file of your own without T-Pot or customizer metadata is **self-managed**: the Manager warns that release compatibility is not checked, rather than blocking it for missing source fingerprints. Its `.env` still has to match the release sources and pass the usual settings checks. Missing compose files and damaged generated metadata are not exempt. When changing `TPOT_DOCKER_COMPOSE`, the Manager checks the new selection before saving it. A customizer file that an update keeps without rebuilding retains its previous source fingerprint.

When the standalone installer targets an older checkout without the generation helpers, it keeps `.env` private (0600) and continues without source fingerprints or Git freshness hooks, with a warning.

The customizer can also validate a fresh checkout before installation: it uses `env.example` and Docker Compose's `--no-env-resolution` option without creating a runtime `.env`. Compose still checks the service definitions.

T-Pot checks `.env` on every start and does not start with an invalid value, all problems are listed at once in the log of `tpotinit` (`docker logs tpotinit`). Settings of a honeypot or tool are only checked if your `docker-compose.yml` runs it. The rules are in `docker/tpotinit/dist/etc/env.schema.yml`, the *Settings* page of the [`tpot`](#the-t-pot-manager-tpot) menu and `tpot env` use the same ones: they only show what matters for your T-Pot, mask passwords and keys, check while you type and only write valid values, keeping the rest of `.env` as it is. `tpot env check` shows the problems without starting T-Pot. The page helps with the values: switches for on / off settings, the registry and the pull policy to choose from (or a value of your own), the capture interface from a list of the interfaces of the host with *Detect* (the one T-Pot picks by itself), the time zone from a searchable list, the LLM models from your Ollama or OpenAI endpoint, *Find* next to the Ollama URL (the Ollama servers that answer on port 11434), and only the LLM fields the chosen provider needs. The LLM settings are shown for every edition, tagged *not in your edition* where Beelzebub or Galah do not run, so they are ready when you add them; the *LLM* page has them too, one tab per honeypot, with *Find Ollama*, *Scan the network* (asks first: it connects to every address of the /24 of this host), *Test the model* (a short prompt from this host, the honeypot asks from its container, where localhost is the container itself, so an Ollama has to listen on an address the containers reach, but not on one the internet reaches: Ollama has no authentication) and *Add … to the edition*. The settings under *Advanced* that come with the release or the installer (`TPOT_VERSION`, `TPOT_DATA_PATH`, the paths of the Docker socket, `.env` and compose file) are fixed; *Unlock* explains what a change does and frees the field until you save or revert, `tpot env set --unlock KEY=VALUE` does the same on the command line. They are checked as always. The web and sensor users are managed with `tpot users` and `tpot sensors`.

Settings for the NSM services (Suricata, P0f, Glutton):
- `TPOT_CAPTURE_INTERFACE`: The interface to capture on. Empty (default) picks the interface of the route to the internet, or without a default route the first interface with a global IPv4 address. Set it if the host has more than one uplink or you capture on a mirror port.
- `SURICATA_RULES_UPDATE`: The Suricata rules are cached in `~/tpotce/data/suricata/rules` and updated once in 24 hours, without internet access the latest cached rules are used. Set it to `off` for isolated deployments to never download rules.

Settings for the honeypots:
- `DIONAEA_BISTREAMS_MAX_MB` (default `2048`, 1 to 1048576), `DIONAEA_BISTREAMS_MAX_FILES` (default `200000`, 1 to 100000000) and `DIONAEA_BINARIES_MAX_MB` (default `1024`, 1 to 1048576): The most Dionaea keeps in its bistreams folder (recorded sessions, in MiB and in files) and in its binaries folder (captured samples, in MiB). At a limit nothing new is stored, so the two folders stay within these sizes. An empty value takes the default. tpotinit checks the values when Dionaea is in the compose file: an invalid value (also `0`) is an error and T-Pot does not start. Dionaea itself would only warn about an invalid value and keep the value of its `dionaea.cfg` / `ihandlers/store.yaml`; with the default log of `dionaea.cfg` turned on, `dionaea.log` names each limit in effect and its source at the start. Unlimited is not possible through `.env`. Whoever wants no limit sets the variables of the fork in the `environment:` of the `dionaea` service of a `docker-compose.yml` of their own to `0` (no limit) instead of the `.env` values: `DIONAEA_STREAMDUMPER_MAX_SIZE`, `DIONAEA_STREAMDUMPER_MAX_FILES` and `DIONAEA_STORE_MAX_SIZE`.
- `REDISHONEYPOT_PROFILE`: The Redis or Valkey server RedisHoneyPot answers as, its replies, `INFO`, `CONFIG GET *` and command table are recorded from that server. `redis74` (default, Redis 7.4.5 in Docker, file writes over `CONFIG SET dir` / `SAVE` proceed), `legacy6` (Redis 6.2.18), `current8` (Redis 8.8.0, refuses protected configs and `MODULE LOAD` like the real one), `redis50` (Redis 5.0.7) or `valkey8` (Valkey 8.1.3).

## Customize T-Pot Honeypots and Services

In `~/tpotce/compose` you will find everything you need to adjust the T-Pot Standard / Hive installation:
```
customizer.py
llm.yml
mini.yml
mobile.yml
sensor.yml
standard.yml
tarpit.yml
tpot_services.yml
```
The `.yml` files are docker compose files, each representing a different set of honeypots and tools with `tpot_services.yml` being the catalog of all services `customizer.py` builds a customized docker compose file from.<br><br>
CitrixHoneypot and Glutton are deliberately optional services available through the
customizer, not part of a shipped edition. CitrixHoneypot's default HTTPS port can
conflict with h0neytr4p; the customizer checks it. Glutton replaces Honeytrap and
never runs beside it.

To switch to another edition run `tpot edition set <edition>` (i.e. `tpot edition set mini`) or choose it on the *Edition & services* page of the `tpot` menu. It stops T-Pot, keeps your `docker-compose.yml` in `~/tpot_backups` (a customized one too), copies the edition in its place and starts T-Pot again. A SENSOR that becomes a HIVE needs a web user (`--web-user NAME`, the menu asks for it), a HIVE that becomes a SENSOR keeps the data of its Elastic Stack in `data/elk` and sends its events once you run `tpot sensors add` on its HIVE.

To activate a compose file by hand follow these steps:
1. Stop T-Pot with `systemctl stop tpot`.
2. Copy the docker compose file `cp ~/tpotce/compose/<dockercompose.yml> ~/tpotce/docker-compose.yml`.
3. Start T-Pot with `systemctl start tpot`.

To create your customized docker compose file:
1. Run `tpot customize`, or open *Edition & services* in the `tpot` menu. `cd ~/tpotce/compose && python3 customizer.py` does the same.
2. Pick the edition to start from (`b`, the installed one is preselected) and switch services on and off with `space`, `enter` folds a group. Dependencies come along on their own (i.e. the Attack Map brings map_data and map_redis, Kibana brings Elasticsearch and Nginx), services that cannot run together and port conflicts are marked with `!`. `p` opens the host ports of a service: change or remove them, or take a suggestion (`v`), i.e. the port another edition uses for it. The status bar counts the Docker networks, Docker's default address pools leave room for about 29. The honeypots share one network, `honeypot_local`, with inter-container communication (ICC) off: they cannot reach each other, only the Elastic Stack and Nginx (`nginx_local`) talk to each other. So an Ollama for Beelzebub / Galah has to run outside of `honeypot_local`, i.e. on the host or another machine.
3. `s` shows a summary and writes `~/tpotce/docker-compose-custom.yml` - only without errors, and only after `docker compose config` accepted it. From the `tpot` menu you can then replace `docker-compose.yml` with it and restart T-Pot right away.
4. To try it first instead: stop T-Pot with `systemctl stop tpot`, run `cd ~/tpotce && docker compose -f docker-compose-custom.yml up`, and if everything works press `CTRL-C` and run `docker compose -f docker-compose-custom.yml down -v`.
5. Replace the docker compose file: `mv ~/tpotce/docker-compose-custom.yml ~/tpotce/docker-compose.yml`.
6. Start T-Pot with `systemctl start tpot`.

The full screen dialog comes from the venv of `tpot`. Only for the headless use and for `update.sh` the customizer is content with PyYAML of Debian / Raspberry Pi OS (`python3-yaml`), which the installer and `update.sh` bring along.

Running the customizer again starts from your current configuration. Without a terminal, without the venv, or with `--text`, it asks the same as numbered lists. It also works without any dialog:
```
python3 customizer.py --base standard --add citrixhoneypot --remove honeytrap --port citrixhoneypot:443=8444
```
`--port SERVICE:HOSTPORT[/udp]=NEWPORT` moves a host port, `=-` removes it, `-o FILE` writes somewhere else, `python3 customizer.py -h` lists everything.

Services are displayed alphabetically within their groups; the catalogue and
generated Compose service order are unchanged. Edition choices use the same
Hive, Sensor, LLM, Mini, Mobile, Tarpit order as the installer. Leaving an
unchanged or fully reverted selection does not ask for confirmation; unsaved
configuration changes still do.

The pipeline-only check requires existing structured honeypot logs. A service
that has not logged its first event is reported with a prerequisite hint:
run `tpot check honeypots --only SERVICE` first. Other available logs are still
checked, but missing logs keep the overall result unsuccessful; no empty log
files are created to manufacture a successful check.

When changing `docker/tpotinit/dist/etc/objects/kibana_export.ndjson`, refresh its
ZIP with `zip -X kibana_export.ndjson.zip kibana_export.ndjson` in that directory,
then regenerate/check the Kibana hash manifest. The Cisco-ASA integration test
checks that the ZIP contains exactly the shipped NDJSON.

Historical helpers in `docker/tpotinit/dist/bin/deprecated/` remain shipped for
legacy reference; they are not the supported Manager or wrapper commands.
`docker/tpotinit/macvlan/docker-compose.yml` is likewise a historical example,
not a maintained edition. Use the current Manager commands and customizer instead.

The JSON log overlays of Elasticpot and IPPHoney preserve their upstream event
format while writing each complete record in append mode. This allows the check's
GeoIP fixtures to be appended without later honeypot writes overwriting them.

The customizer writes the edition and your changes into the header of the file. `update.sh` builds it again from the new release, so new honeypots of the edition and changed service definitions are included. That only works as long as you change the file with the customizer: once you edit it by hand, `update.sh` puts it back unchanged and you have to run the customizer again. A file that `TPOT_DOCKER_COMPOSE` in `.env` points to is never touched by `update.sh`.
<br><br>

## Honeytrap Downloads
Honeytrap is built from [telekom-security/honeytrap v1.1.3](https://github.com/telekom-security/honeytrap/releases/tag/v1.1.3) on Ubuntu 26.04, the same base as Dionaea, following the repository transfer from `t3chn0m4g3`. HTTP downloads use libcurl instead of a shell command. Every HTTP destination and redirect is resolved and checked before connecting, with the connection pinned to the checked address and proxies disabled.

Version 1.1.2 fixes saving attack payloads and downloaded samples on Docker Desktop bind mounts: files are created with the correct `0644` permissions and checked through their open descriptors. Existing files are not overwritten. The smoke test checks that each probe's saved attack file contains exactly the payload recorded in its JSON event.

Version 1.1.3 supports current libcurl without deprecated protocol options and fixes the MD5 formatting bound that aborts with Ubuntu 26.04's fortified libc. NFQUEUE, the log format and T-Pot's management-port exceptions are unchanged.

HTTP, FTP and TFTP downloaders reject private, loopback, link-local, multicast and other non-public destinations by default. For a controlled private test network only, set an explicit IP or CIDR allowlist in [docker/honeytrap/dist/honeytrap.conf](docker/honeytrap/dist/honeytrap.conf):
```
download_allow_private_ips = "192.168.56.0/24,fd00:1234::/48"
```
The shipped value is empty: no non-public destination is allowed. Allowlist entries permit outbound connections to those addresses; keep them as narrow as possible and never include management networks. This is a Honeytrap setting, not a T-Pot `.env` key. The configuration is copied into the image at build time, so rebuild the Honeytrap image and recreate its container after changing it.

FTP and TFTP downloading are enabled in the shipped configuration; HTTP downloading remains disabled unless `plugin-httpDownload = ""` is enabled. The old `http_program` and `http_options` settings are accepted for compatibility but ignored. Source builds require libcurl development headers and library version 7.62.0 or newer; the T-Pot Dockerfile installs them.
<br><br>

# Maintenance
T-Pot is designed to be low maintenance. Since almost everything is provided through docker images there is basically nothing you have to do but let it run. We will upgrade the docker images regularly to reduce the risks of compromise; however you should read this section closely.<br><br>
Should an update fail, opening an issue or a discussion will help to improve things in the future, but the offered solution will ***always*** be to perform a ***fresh install*** as we simply ***cannot*** provide any support for lost data!
<br><br>

## The T-Pot Scripts
`install.sh`, `update.sh`, `restore.sh`, `uninstall.sh`, `deploy.sh` and the image builder look and behave alike:
- At a terminal they start with the T-Pot logo of the T-Pot Manager, sized to the terminal (none below 80 x 24, none when the T-Pot Manager runs them, none with `TPOT_GUM=off`, not for `-h`), in the colours your terminal can show (see [True colours over SSH](#true-colours-over-ssh), `TPOT_COLORS`).
- Questions, choices and long steps go through [gum](https://github.com/charmbracelet/gum) (plain text without a terminal); a long step shows a spinner and writes its output to a log, whose end is shown if it fails. When the T-Pot Manager runs them, the output goes to its screen and into the same log. The logs, each of the last run:
  - `~/install_tpot_prepare.log`: what `install.sh` installs before the playbook (the packages, the clone of T-Pot, the setup of the T-Pot Manager)
  - `~/install_tpot.log`: the Ansible playbook of `install.sh`
  - `~/install_tpot_pull.log`: the image pull at the end of `install.sh`
  - `~/uninstall_tpot.log`: the Ansible playbook of `uninstall.sh` and the removal of `~/tpotce`
  - `~/tpot_backups/update.log`: the steps of `update.sh` (the backup archive, the setup of the T-Pot Manager, the image pull and the removal of old images)
  - `~/tpot_backups/restore.log`: the steps of `restore.sh` (reading the archive, stop and start of T-Pot, the extract of `data/`, the waits for Kibana and Elasticsearch, the Kibana import)
  - `docker/_builder/log/`: a log per image and step of the image builder
- They end with a summary: what was done, what failed, what to do next.
- `-h` shows the options with examples and exits with 0, a wrong option names itself and exits with 1 before anything else is shown (the image builder with 2). `deploy.sh` checks the options of the `tpot` command it hands over to (`tpot sensors add`) the same way; without `tpot` it takes none.
- `update.sh`, `restore.sh`, `uninstall.sh` and the image builder run on Linux only (a T-Pot host, a build host or a VM), elsewhere they stop with a hint; `-h` works everywhere. WSL2 is no T-Pot host: `install.sh`, `update.sh` and `restore.sh` stop there (`update.sh --backup-only` still writes the backup to take T-Pot along, `uninstall.sh` removes an install of an earlier release), the image builder runs there. A checkout on macOS is updated with `git pull`.
- The version they show comes from the file `version` of the checkout, nothing in the scripts carries it.
<br><br>

## General Updates
T-Pot security depends on the updates provided for [Debian](#choose-your-distro). Make sure to review the OS documentation and ensure updates are installed regularly by the OS. On Debian, T-Pot does this for you, see [Automatic Updates (Debian)](#automatic-updates-debian). By default (`~/tpotce/.env`) `TPOT_PULL_POLICY=always` will ensure that at every T-Pot start docker will check for new docker images and download them before creating the containers.
<br><br>

## Automatic Updates (Debian)
On Debian (Raspberry Pi OS 64-bit included) the installer, the [T-Pot ISO](#t-pot-iso-preview) and `update.sh` set up two automatic updates; the nightly [Daily Reboot](#daily-reboot) puts them to use:
- **Debian security updates** once a week: `unattended-upgrades` installs the updates of `Debian-Security` every Sunday between 06:00 and 07:00 (`apt-daily-upgrade.timer`, up to 60 minutes random delay, a missed run is made up at the next start). Point releases and other packages stay with you, as does the rest of `/etc/apt/apt.conf.d/50unattended-upgrades`, which T-Pot leaves as Debian ships it. On Raspberry Pi OS the kernel and firmware come from the Raspberry Pi archive and are not part of it, update them with `sudo apt full-upgrade`.
- **Docker Engine** within its major release: `/etc/apt/preferences.d/tpot-docker.pref` pins Docker Engine to the major release T-Pot is tested with (also for your own `apt upgrade`), a new major release comes with a T-Pot release. In the Daily Reboot of Sunday, while T-Pot is stopped, `tpot-auto-updates docker` installs the newest patch or minor release within it, then checks the Docker daemon, `docker compose` and a container of the `tpotinit` image with a published port. If Docker does not work afterwards it goes back to the previous versions, and that update is not tried again until newer packages arrive. It skips the update while `tpot.service` runs, when `apt-get update` fails (it waits up to 10 minutes for a busy `apt`) or `dpkg` cannot finish an earlier install.

What happened, the update of the Docker Engine included: `journalctl -t tpot-auto-updates`, the security updates: `/var/log/unattended-upgrades/`.

Turn both off with `TPOT_AUTO_UPDATES=DISABLED` in `~/tpotce/.env` (`tpot env set TPOT_AUTO_UPDATES=DISABLED`, *Settings* of the T-Pot Manager, the install assistant on Debian, or `install.sh -U`). The host reads it on every run, T-Pot needs no restart. The pin of the Docker Engine stays either way, so your own updates stay within the tested major release. `uninstall.sh` removes all of it, `unattended-upgrades` only if T-Pot installed it.
<br><br>

## Update Script
T-Pot releases are offered through GitHub and can be pulled using `~/tpotce/update.sh`.<br> 
***If you made any relevant changes to the T-Pot config files make sure to create a backup first!***<br>
***Updates may have unforeseen consequences. Create a backup of the machine or the files most valuable to your work!***<br>

Only one update or `--backup-only` run can operate for the same T-Pot user at a time.
A second run stops before sudo, logging or changes. The lock is
`~/.local/share/tpotce/update.lock`, outside the checkout, and stays held when the
updater restarts itself. Its file remains after the run; the operating system
releases the lock when its holders exit. Do not delete the file to unlock it.
Help and `--check-data-loss` do not acquire a lock or create its directory.

The update script will ...
 - ***mercilessly*** overwrite local changes to be in sync with the branch the installation follows, `master` by default
 - write a backup to `~/tpot_backups/<date>_tpot_backup.tar` before it touches anything
 - update all files in `~/tpotce` to be in sync with that branch
 - restore the T-Pot configuration (`~/tpotce/.env`) from that backup and carry its image tag
   (`TPOT_VERSION`) forward to the one this release ships, so the new compose file does not ask for
   images of the old version. A tag you pinned yourself - `dev`, a branch name - is left alone.
 - move `TPOT_REPO` from `dtagdevsec` to `ghcr.io/telekom-security` if it is still on that old
   default, which avoids the Docker Hub [rate limits](#docker-images-fail-to-download). A registry
   you set yourself is left alone.
 - remove docker images of earlier versions, keeping the tag your `.env` now names
 - detect the installed T-Pot edition (i.e. `SENSOR`, `MINI`, `LLM`, `TARPIT`, `MOBILE`) and restore it, using this release's `~/tpotce/compose/<edition>.yml` so that new honeypots and changes of the release are included.
 - rebuild a `docker-compose.yml` made with `~/tpotce/compose/customizer.py` from this release,
   with the edition and the changes the customizer noted in its header. A file of the customizer
   before v2 (`# T-Pot: CUSTOM EDITION`) is rebuilt from its services with
   `compose/customizer.py --adopt`, without a question; the run lists what it did not carry over.
 - ask about a `docker-compose.yml` of your own (no edition, not from the customizer): the changes of
   a release do not reach it. Before anything is stopped the run lists what an automatic adaptation
   (`compose/customizer.py --adopt`, your file stays in the backup) would not carry over, then asks:
   back up and adapt, or cancel (the default) and adapt it yourself (`tpot edition set <edition>`,
   the customizer, or by hand along `diff -u docker-compose.yml compose/standard.yml`). Without a
   terminal only `--adapt-compose` adapts it, `-y` does not; otherwise the run stops with exit code 1
   and nothing changed. After the update.sh of an earlier release restarted into this one the
   question comes after its pull: a cancel puts the checkout back and starts T-Pot again where
   `tpot.service` is enabled. `--check-data-loss` reports it as `@@tpot loss compose`, the T-Pot
   Manager offers *Adapt* or *Back*.
 - keep your previous `docker-compose.yml` in the backup archive. If you made changes to it by hand
   (i.e. removing the `ewsposter` section) you need to add them again - the run tells you how to
   compare the two.
 - set up or refresh the [automatic updates](#automatic-updates-debian) on Debian, also on an
   installation of an earlier release; `TPOT_AUTO_UPDATES=DISABLED` keeps them off.

The backup holds what git cannot bring back: `~/tpotce/.env`, your `docker-compose.yml`, a patch of
your changes to tracked files, your untracked files, the commit to roll back to, and the files under
`~/tpotce/data` that exist nowhere else - the installation `uuid`, the nginx certificate your sensors
depend on, `hive.crt`, the `ews` configuration and the honeypot host keys. Everything else in
`~/tpotce` is tracked and comes back from git, and an update leaves the honeypot data under
`~/tpotce/data` alone - except for the Elasticsearch data when a release brings a newer Elastic
Stack, see [Elastic Stack Upgrades](#elastic-stack-upgrades). That keeps the archive at roughly a megabyte, which is why it is not
compressed - on a Raspberry Pi compression would cost time for nothing. Add `--full` if you want
`~/tpotce/data` in there as well; be aware that on a busy hive this turns a megabyte into tens of
gigabytes. A `TPOT_DATA_PATH` outside `~/tpotce` is backed up the same way, and files that are hard links of
each other stay hard links in the archive.

Your own Kibana objects and the ILM policy live in Elasticsearch rather than in a file, so they are
exported into the same archive **before** T-Pot is stopped. You no longer need to export them by
hand ahead of an update.

Backups rotate: the last ten regular and the last two `--full` archives are kept, counted
separately, and the newest is never removed. Before writing, the script checks that the archive
still leaves 10% of the partition free - `~/tpot_backups` usually sits on the same filesystem as
your honeypot data. If that does not work out the oldest archives would have to go: that deletes
backups for good, so it only happens after you confirm it (see [Loss of Data](#loss-of-data)).
Without a confirmation the script stops before touching anything and deletes nothing, with exit
code 5, leaving T-Pot up and running rather than filling the disk. That includes `--full`: it is
never quietly swapped for the regular backup.

### Loss of Data
`update.sh` never deletes data for good without your confirmation. Data counts as lost when the backup of the same run cannot bring it back: the Elasticsearch data of an upgrade that the backup has no room for (without `--full` the run adds that data to its backup by itself where there is room, the archive then has the name of a full one), the step of the data of an Elasticsearch before 8.19 through 8.19 on the way to 9 (key `elastic-step`, see [Elastic Stack Upgrades](#elastic-stack-upgrades)), older backups that are deleted to make room for the new one, and images that cannot be pulled again or that the registry does not confirm in time. Before each of these the script asks (default no) and names what goes. Regular rotation of the backups, the rollback of your checkout, the rewrite of `.env` and of an edition or a file of the customizer are no loss of data, they are only mentioned. A compose file of your own is rewritten only after a yes (key `compose`, `--adapt-compose` without a terminal, never `--accept-data-loss`), the old one stays in the archive.

`-y` confirms the update, it does not confirm a loss of data. Without a terminal `--accept-data-loss` confirms every loss (for the command line and cron, where you typed it), `--accept-data-loss-file <file>` only the losses its lines name:
```
./update.sh -y --accept-data-loss
./update.sh --check-data-loss | grep '^@@tpot loss ' > found   # read it, keep what you accept
./update.sh -y --accept-data-loss-file found
```
The file holds the `@@tpot loss <key> <text>` lines of `--check-data-loss` that you accept. A loss of another key is not confirmed. For an Elasticsearch upgrade without a backup of its data (`elastic`), the entire finding must match. Older backups or images are only deleted if the lines name every one of them as a whole name: `cowrie:24.04` does not confirm `cowrie:24.04.1`, `20261010_tpot_backup` does not confirm `20261010_tpot_backup.tar`. What the run finds beyond that counts as not confirmed.

If you decline (or cannot answer):
 - older backups stay where they are, the update stops before it touches anything with exit code 5 and T-Pot keeps running. Free some space, or confirm.
 - the run exits 5 without upgrading the Elasticsearch data. Where rollback succeeds, the checkout and configuration go back and T-Pot can restart on the earlier release. If the checkout stays on the new release, declining does **not** prevent the next start from upgrading the data. Keep T-Pot stopped and copy `elk/data` from your data directory before starting the new release.
 - the step through Elasticsearch 8.19 does not happen: as for the upgrade, the checkout and your configuration go back, the data was never touched, exit code 5, and the run names the `docker run` lines to take the step by hand.
 - a compose file of your own is not adapted and the update stops with exit code 1: before the stop nothing changed, T-Pot keeps running. After the update.sh of an earlier release already pulled (it restarted into this one), the checkout and your configuration go back, or, without a handover, your configuration and your file are back from its backup; T-Pot starts again where `tpot.service` is enabled. In that run the packages the customizer needs (PyYAML, the venv module of Python) are installed before the question and stay installed, the release needs them either way.
 - images that cannot be pulled again are kept, and the update goes on. An image the registry can supply again (it has an image with the same digest) is removed without a question. One built here (no digest, or another one) and one the registry does not confirm within 90 seconds for all images together (not reachable, too slow) are kept unless you confirm their removal.

`update.sh --check-data-loss` lists what the run would lose and changes nothing (a `git fetch` at most); exit code 0 means nothing found, 3 found, 1 it cannot tell. The T-Pot Manager runs this check before an update from its menu and asks first; a yes there confirms the findings it showed and nothing else (`--accept-data-loss-file`), if the check cannot tell it says why.

### Elastic Stack Upgrades
When a release ships a newer Elastic Stack, Elasticsearch and Kibana upgrade their data in
`~/tpotce/data/elk` in place on the first start. ***This cannot be undone*** - the older version
refuses to start on upgraded data. `update.sh` therefore takes `data/elk/data` into the backup of the
run before the upgrade, by itself.

Before it pulls the new images `update.sh` compares the Elasticsearch version that ran so far with
the one of the release and, if they differ,
 - stops if the data partition is 90% full or more - Elasticsearch no longer allocates new indices
   then. The checkout and your configuration are put back to the state before the update, nothing
   was pulled, and T-Pot starts again when `tpot.service` is enabled (or with `-s`).
 - warns at 85% and more.
 - takes the data of an Elasticsearch before 8.19 through 8.19 first when the release ships 9 or
   later: Elasticsearch 9 reads only the data of 8.19. The run says so and asks (default no; without
   a terminal `--accept-data-loss`, or an `elastic-step` line in `--accept-data-loss-file`), puts
   `data/elk/data` into its backup (also when the archive holds it already), checks that the Docker
   root has about 4 GB free for the official images, and then runs Elasticsearch 8.19 once on the
   data until it is yellow or green; where the edition has Kibana, Kibana 8.19 runs as well until it
   has migrated its saved objects (MOBILE gets no Kibana). That takes 20 minutes at most
   (`TPOT_ES_STEP_WAIT=<seconds>`, 60 to 86400, sets another bound; any other value stops the run
   at once), a cluster that answers red for more than two minutes in a row ends it earlier. Its
   containers, its network and the images it pulled are removed afterwards, the data belongs to
   `2000:2000` again, then the update goes on with the new release. A no, Ctrl+C before the step
   begins, no room for the data or the images, or a failed pull is a refusal as below, with the
   commands to take the step by hand. A step that does not go through after Elasticsearch 8.19
   started on the data (a timeout, a red cluster, a stop) puts the checkout back but leaves T-Pot
   stopped; the summary says how the backup of that run puts the data from before the step back
   (`restore.sh -f <archive> -g data`, or by hand with the `restore.sh` of the release before) and
   what to start then. Where the checkout could not go back, the new release cannot read that data:
   put the checkout back as well, or run the update again, it takes the step again. Copy that
   archive elsewhere before you run the update again: the rotation of the full backups may remove
   it. Every refusal of these checks ends with exit code 5, also one that loses nothing.
 - adds `data/elk/data` of the data folder in use (`TPOT_DATA_PATH`) to the backup of the run when
   it is not in it yet (with `--full` it is). That needs room in `~/tpot_backups`: the size of the
   data plus 10 %, the reserve of every backup kept free, and, where the backups share the
   filesystem of the data, that filesystem below 85% afterwards. The archive then has the name of a
   full one. A copy that fails or is stopped leaves the archive as it was. This also holds after the
   update.sh of an earlier release restarted into this one.
 - asks only when there is no room, or the archive already holds a `data/elk/data` of another folder
   (default no), and tells you how to copy it while T-Pot is still stopped. A no, or no terminal
   without `--accept-data-loss`, puts the checkout and your configuration back and ends with exit
   code 5; T-Pot starts again on the previous release when `tpot.service` is enabled (or with `-s`).
   Make room and run the update again, or upgrade without a copy with `--accept-data-loss` (after an
   earlier update.sh restarted into this one: `./update.sh -y -- --accept-data-loss`, an older
   update.sh rejects the option without `--`). `-y` does not answer it. Where the checkout cannot go
   back (it is the new release already, see below), the question says that a no cannot stop the
   next start from upgrading the data: copy `data/elk/data` first, then update again.

The first start after the upgrade takes longer than usual, give it a few minutes. To go back, stop
T-Pot and restore the full archive of that update (`_full` in its name) with `restore.sh -f <archive> -y`: it replaces
`data/elk/data` with the copy from the archive (it asks first; without a terminal `--accept-data-loss`
confirms it) and brings back the checkout and `.env`, so T-Pot starts on the previous images again.

### Updating From an Older Release
When `update.sh` finds a newer version of itself it pulls, restarts, and the new script finishes the
job. Scripts older than this release do not hand anything over when they restart, so the new script
starts from a checkout that has already been reset - your `.env` and your edition are gone by then,
and it will happily restore the upstream defaults instead. Fetch the current `update.sh` first and
run it with `-b master`, then the backup is taken before anything is reset and everything survives.
```
cd ~/tpotce
curl -fsSL -o update.sh https://raw.githubusercontent.com/telekom-security/tpotce/master/update.sh
chmod +x update.sh
./update.sh -y -b master
```
`-b master` is what makes this work, and switching the branch by hand beforehand is not an
alternative: `.env` is tracked, so git refuses to leave a branch while your configuration differs
from it. The script does the switch itself, after the backup has been written, and puts your
configuration back afterwards. It is also what keeps the `update.sh` you just fetched in place -
that file is tracked as well, so resetting the checkout discards it, and only a switch to `master`
brings the very same file back.

Without `-b master` the run stops after restoring your configuration and says so. It has to: your
checkout would still be on the older release, and finishing there would pull that release's images
and remove the ones your installation is running on.

This is only needed once, coming from a release that predates this behaviour. Afterwards a plain
`./update.sh -y` carries everything across on its own.

If the `update.sh` of the tag 24.04.1 already restarted into the new one, its checkout is the new release
before the new script writes its backup, so a rollback is no longer possible. That old script also
reset `.env` and `docker-compose.yml` to the files of the release: the new one takes both back from
the archive the old one wrote to `~/*_tpot_backup.tgz` before it checks or writes anything (only if
the archive is younger than 24 hours, its `.env` names an older version and the `.env` in `~/tpotce`
is still the one of the release, or already the one of the archive after a run that stopped in
between; each file only while it is the one of the release) and says so. It reads both files from
the archive before it writes either; if a write fails, it puts the files of the release back and
stops, the next run takes both. Otherwise it leaves them, and if `.env` is the one of the release
without a web user, it names the archive and the command to take your `.env` from it. A release with
a newer Elasticsearch then takes the archive the old script wrote to `~/*_tpot_backup.tgz` as the
backup of the Elasticsearch data, if it is younger than 24 hours, holds `data/elk/data` of the data
folder and its `.env` names the version that ran before this update (`TPOT_VERSION`): the archive of
an update before that one holds the data of an older release and does not count, and
`update.sh --check-data-loss` (run by the T-Pot Manager on a T-Pot past 24.04.1) never counts it.
Otherwise it says that a no cannot stop the upgrade and how to copy the data first.
The `update.sh` of `master` of 2026-08-24 restarted the same way, without handing anything
over, after it wrote its backup to `~/tpot_backups/*_tpot_backup*.tar` (there `.env` is the
member `env`): the new script takes `.env` and `docker-compose.yml` from the newer of that
archive and `~/*_tpot_backup.tgz`, under the same conditions. A tar there that is older than
24 hours is not opened at all.

From 2026-08-25 on, the `update.sh` of `master` (what installed T-Pots of 24.04.1 run) hands
over to the new one: it stops T-Pot, writes its backup, resets the checkout and pulls, then
starts the new `update.sh`, which goes on from there and restores from that backup. Its archive
in `~/tpot_backups` holds `MANIFEST`, `rollback.txt`, `tracked.patch`, `env`,
`docker-compose.yml`, `untracked/` and the Kibana objects and ILM policy in `elastic/` where
there are any, and the files of `data/` that T-Pot keeps, always from `~/tpotce/data`, whatever
`TPOT_DATA_PATH` says; `data/elk/data` only with `--full` (the new script adds it where there is
room, see above). Its `tracked.patch` has no binary changes: a changed binary file in
`~/tpotce` is not in it, copy it yourself first. The warnings of that first pass are not in the
summary of the new script, read them in its output above. If it handed over no edition
(`TPOT_DOCKER_COMPOSE` names another file, or there was no `docker-compose.yml`), the edition
counts as unknown: it is not read from the reset checkout. The old script rejects the options it
does not know; give the options of this release after `--`, it passes them on, e.g.
`./update.sh -y -- --accept-data-loss`.

To update from a different branch or fork, i.e. to test changes before they are merged, see [Testing a Branch](#testing-a-branch).

## Restore Script
`~/tpotce/restore.sh` puts a backup back.

```
restore.sh -l                     # list the backups and what they hold
restore.sh                        # restore from the newest one, asking per group
restore.sh -f <archive> -y        # restore everything from this archive, no questions
restore.sh -f <archive> -c        # only roll back the checkout and the configuration, no questions
restore.sh -f <archive> -g config,data   # only these groups, no questions but one: data/ asks first
restore.sh -f <archive> -g data --accept-data-loss   # data/ without a terminal
```

Without `-y` the groups come in one list, all of them ticked: untick what should stay as it is, so you can bring back just the configuration without touching anything else. The groups are the rollback of the git checkout (`git`), your
changes to tracked files (`patch`), the configuration (`config`), your untracked files
(`untracked`), the files under `data/` (`data`), and the Kibana objects with the ILM policy
(`elastic`); `-g` takes their names. *Restore a backup* on the *Update & backup* page of the `tpot`
menu shows the archives with what they hold and lets you tick the groups, then runs
`restore.sh -g` with its progress in the menu. A group that does not come back (i.e. a file that cannot be written) does not stop the others, but `restore.sh` names it at the end and exits with 1. `-B <file>` hands the sudo password over in a file
(`update.sh` has it as well), which is how the menu runs both scripts without a terminal of their
own.

T-Pot is stopped for the file part and started again for the Kibana import, because that one needs
a running instance. The files under `data/` are restored with the owner and mode from the archive
(`tpot:tpot`, uid/gid 2000) - without those the containers will not start. If the archive holds the
Elasticsearch data (`--full`), the current `data/elk/data` is removed first: Elasticsearch data cannot
be merged with an older copy. The files under `data/` go into `TPOT_DATA_PATH` of the `.env` in effect
(the restored one, if `config` is part of the run).

Restoring `data/` replaces newer files and log lines, with a `--full` archive the Elasticsearch data
and every event since the backup: `restore.sh` asks first (default no), even with `-y` or `-g`.
Without a terminal `--accept-data-loss` or a `data` line in `--accept-data-loss-file` confirms it; not confirmed, `data/` stays as it is and
the other groups go on (a warning at the end). Where the answer is no for sure (no terminal, no
`--accept-data-loss`, no `data` line in `--accept-data-loss-file`) `restore.sh` skips `data/` before it
stops T-Pot: if no other group needs T-Pot stopped (`restore.sh -f <archive> -g data` alone), T-Pot keeps running. The same holds for an ILM policy of the archive that
keeps the events less long than the current one: putting it back deletes the older events right away,
so not confirmed it is left out and `restore.sh` names the `curl` command to put it back yourself. A
shorter `TPOT_ES_RETENTION` in the restored `.env` waits, T-Pot never shortens the policy on its own
(`tpot elastic retention --force` applies it, it asks first). `--accept-data-loss-file <file>` confirms
only the losses its `@@tpot loss data ...` / `@@tpot loss ilm ...` lines name. The menu asks before it
restores `data/`, names the size of the Elasticsearch data when the archive holds it and after a yes confirms that one
alone (`--accept-data-loss-file` with a `data` line): a shorter ILM policy of the archive is not put back from the menu.

If you would rather do it by hand, the archive is a plain tar: `tar tvf <archive>` lists it,
`MANIFEST` says which edition and commit it came from, and `rollback.txt` holds the commit to go
back to with `cd ~/tpotce && git reset --hard $(cat rollback.txt)`.

## Build the Images Yourself
The builder is not installed as a command in `PATH`: `sudo builder.sh` will not find
it, even in its own folder. The examples below run from the checkout root
(`cd ~/tpotce`). From `docker/_builder`, use `./builder.sh` or `sudo ./builder.sh`;
from any other folder, use the full path, for example
`sudo ~/tpotce/docker/_builder/builder.sh -h`. The builder's `-h` examples run from
`docker/_builder`, as noted in its help.

`docker/_builder/builder.sh` builds the T-Pot images for `linux/amd64` and `linux/arm64` with buildx, as for a release. It is a tool for building releases, not part of the T-Pot Manager. It runs on Linux only: a build host, a VM, or WSL2 on Windows; elsewhere it stops with exit code 3, `-h` works everywhere. It runs for any user Docker answers to: root, a member of the docker group or rootless Docker; only an upload limit while pushing (`-l`, tc) needs root. With rootless Docker, Docker Desktop or any other Docker context or `DOCKER_HOST` than the Docker of the system, `sudo` would talk to another Docker (that of root, with its own builder, cache and login), so push without a limit there (`-l off`, or `--set TPOT_BUILDER_LIMIT=off` for every run; a `DOCKER_HOST` of another host pushes from that host, limit its upload there); setting up QEMU (`--setup`) needs a Docker that runs as root. buildx keeps its builders per user: a run with `sudo` has a `mybuilder` of root, a run without `sudo` one of your user. `--check` and `--uninstall` handle the one of the user they run as and name the other one, so to remove both run `docker/_builder/builder.sh --uninstall` and `sudo docker/_builder/builder.sh --uninstall`. Run with `sudo`, it gives its logs (and a new `.env.local`) back to your user at the end, also behind a symlink, as long as the real folder is in a folder of yours (never one in `/tmp` or of another user).
- **At a terminal, without options**, it shows a menu: build images (all, a group, or picked from a list you can filter), the options one by one (platforms, push to Docker Hub and / or GHCR, upload limit, cache, parallel builds, smoke tests, version and repositories; each in its order with the default of your settings preselected, and *No* the default of each yes / no question), a summary with the same run as a command line, then *Build*; the builder setup (check, set up, remove buildx `mybuilder` and the QEMU emulation); *Settings* (see below). The command line names the builder by its full path and every value that came from the environment or the menu, so it is the same run in cron or under `sudo`. *Back* in the summary asks the options anew (no tag or repository of the round before). Without root, a push in the menu asks whether to push without a limit or to quit and run it again with sudo (with rootless Docker or another Docker context: to push without a limit or to quit).
- **With `-y`, any option, or without a terminal** (cron, CI) it never asks:
```
sudo docker/_builder/builder.sh -y                                  # build everything for both platforms
sudo docker/_builder/builder.sh -y -i cowrie,dionaea -a host -T     # two images for this host, then their smoke tests
sudo docker/_builder/builder.sh -y -g honeypots -p                  # the honeypots, pushed to Docker Hub and GHCR
sudo docker/_builder/builder.sh --push-ghcr -t 24.04.3 -l off       # everything with tag 24.04.3 to GHCR, no upload limit
sudo docker/_builder/builder.sh -a arm64 -p -t 24.04.3-arm64        # arm64 only, pushed: needs a tag of its own
docker/_builder/builder.sh -L                                       # the images by group
sudo docker/_builder/builder.sh --check                            # check the buildx builder
sudo docker/_builder/builder.sh --setup                            # set up the buildx builder
sudo docker/_builder/builder.sh --uninstall                        # remove the buildx builder
docker/_builder/builder.sh --set TPOT_DOCKER_REPO=me --set TPOT_BUILDER_JOBS=4   # your settings from now on
docker/_builder/builder.sh --show-config                            # every setting and where it comes from
```
- Groups: `honeypots`, `nsm`, `elk` (Elastic Stack, Attack Map and its Redis), `tools`, `all`. Pushing needs a `docker login` to the registries beforehand, without one it stops instead of waiting. A push for one platform (`-a amd64`, `arm64` or `host`, or `TPOT_BUILDER_ARCH`) would replace the multi-arch images of the release tag, so it needs a tag of its own (`-t`), no plain version: not `24.04.3` or `v24.04.3` (the tag of a release, also an older one or one of a checkout ahead), but `24.04.3-arm64`; without one the builder refuses it (exit code 2), the menu asks for one again. `-L`, `--check`, `--setup`, `--uninstall`, `--set` and `--unset` build nothing, so an option of a build next to them is a wrong option (exit code 2); `-y` is none, it only says never ask. `CTRL-C` or a `SIGTERM` stops the running builds and pushes before the upload limit is removed.
- **Settings** of your checkout live in `docker/_builder/.env.local`, which is not in git and wins over the tracked `docker/_builder/.env`: `TPOT_DOCKER_REPO`, `TPOT_GHCR_REPO`, `TPOT_BUILDER_ARCH` (`amd64`, `arm64`, `host`, `both`), `TPOT_BUILDER_JOBS` (1-16) and `TPOT_BUILDER_LIMIT` (a tc rate or `off`). Set one with `docker/_builder/builder.sh --set KEY=VALUE`, remove it with `--unset KEY`, or use *Settings* in the menu; `--show-config` lists every value with where it comes from. An option wins over the environment, the environment over `.env.local`, that over `.env`, and that over the built-in default; a wrong key or value is exit code 2 (one of the environment: change or `unset` it there; one of `docker/_builder/.env`: fix it there or override it with `--set`), and a saved setting that the environment of your shell overrides gets a warning. The file is written in place (owner, mode, comments, CRLF and a BOM stay); a write that fails puts the old text back (exit code 3, with a `chown` hint for a file root left behind); a file that is no text (a NUL byte, i.e. UTF-16) stays as it is and stops every run, `--show-config`, `--check` and the menu before they take any setting (exit code 3), save it as UTF-8. The version is not a setting: it is the file `version` of the checkout, `-t` sets it for one run.
- **`-T`** runs the smoke tests of `docker/_tests` after the build. Unless the run builds only this host's platform without pushing, it first builds the tested images for this host into docker. Tests of Glutton, Fluent Bit, nginx and Logstash also need tpotinit: if it was not selected, the builder includes it in that local build even for `-a host`, and passes its matching repository and tag to the tests. Where the run built this host's platform too (both platforms, or pushed), that build takes the images it just built from the cache, also after `-n`. With `-a arm64` on an amd64 host (or the other way round) it is a build of its own, without the cache after `-n`, and the tests test that amd64 build, as the summary says. The overrides for one platform (`-a amd64`, `arm64` or `host`, or `TPOT_BUILDER_ARCH`), a push to one registry and this build need docker compose 2.24.4 or newer; an older one stops the run before any build (exit code 3), and `--check` fails with a `TPOT_BUILDER_ARCH` of one platform.
- With `-T`, a missing external test dependency (such as the pinned upstream Elasticsearch image for the Logstash test) is pulled before the test starts its containers. Images from the current build are never replaced with registry copies. A failed pull is reported in the test log and counts as a failed smoke test (exit code 4).
- The logs are in `docker/_builder/log/`: `builder.log`, one log per image, `load.log` for the build of the smoke tests and `test-<name>.log`. A run empties `builder.log`, the logs of the images it builds, `load.log` when it makes that build and the logs of the tests it runs; the logs of other images stay. It removes the overrides of the last run. Exit codes: 0 done, 1 an image failed, 2 a wrong option or setting, 3 the environment (Linux, Docker, builder, QEMU, login, tc, root for the limit), 4 built but a smoke test failed, 130 interrupted. `setup_builder.sh` is gone, use `docker/_builder/builder.sh --setup` / `--uninstall`.
<br><br>

### Building Logstash with local Listbot maps

To avoid Listbot requests during a Logstash build, place `cve.yaml.bz2` and `iprep.yaml.bz2` in `docker/elk/logstash/listbot/` before building. For example, from the checkout root, with an existing T-Pot data directory:

```bash
mkdir -p docker/elk/logstash/listbot
cp data/elk/listbot/{cve,iprep}.yaml.bz2 docker/elk/logstash/listbot/
```

Both the multi-architecture builder and the standalone Compose build use each local archive when present and download only missing ones. A damaged archive fails the build. The archives are ignored by Git; the image contains the unpacked maps. Logstash's runtime cache is unchanged.

## Daily Reboot
By default T-Pot will add a daily reboot including some cleaning up. You can adjust this line with `sudo crontab -e` 
```
#Ansible: T-Pot Daily Reboot
42 2 * * * bash -c 'test -e /etc/systemd/system/tpot.service.d/90-tpot-migration.conf && exit 0; systemctl stop tpot.service && docker container prune -f; docker image prune -f; docker volume prune -f; /usr/sbin/shutdown -r +1 "T-Pot Daily Reboot"'
```
The first test skips the reboot while the start guard of a migration (`tpot migrate`) is in place, so it does not cut off a running export or restore; keep it if you change the line.
On Debian the line also runs the update of the Docker Engine before the reboot (it does something on Sundays only, see [Automatic Updates (Debian)](#automatic-updates-debian)); keep `/usr/local/sbin/tpot-auto-updates docker /home/<user>/tpotce;` in front of `/usr/sbin/shutdown` if you change it. `update.sh` puts it back there if it is missing.

## Known Issues
The following issues are known, simply follow the described steps to solve them.
<br><br>

### Docker Images Fail to Download
Some time ago Docker introduced download [rate limits](https://docs.docker.com/docker-hub/download-rate-limit/#:~:text=Docker%20Hub%20limits%20the%20number,pulls%20per%206%20hour%20period.). If you are frequently downloading Docker images via a single or shared IP, the IP address might have exhausted the Docker download rate limit. Login to your Docker account to extend the rate limit.
```
sudo su -
docker login
```

### T-Pot Networking Fails
T-Pot is designed to only run on machines with a single NIC. T-Pot will try to grab the interface with the default route, however it is not guaranteed that this will always succeed. At best use T-Pot on machines with only a single NIC.

### Update Script Loops
The `update.sh` shipped with 24.04.0 decides whether to restart itself by comparing its own file
against `origin/master`. That comparison only ever clears on `master`: on any other branch, and on a
detached HEAD after a `git checkout <tag>`, its `update.sh` differs from the one on `master` no
matter how often it pulls, so it keeps restarting itself and writes a backup on every pass. Current
versions restart on a checksum of their own file instead, stop on a detached HEAD before anything is
touched, and never restart into an older script.

Interrupt the loop with `CTRL-C`. Every pass resets the checkout before it restarts, so your `.env`
is back at the branch default by now, and the pass that still had your configuration is the
**first** one. Recover it before doing anything else:
```
ls -ltr ~/*_tpot_backup.tgz
tar xOf ~/<the oldest archive of this run>_tpot_backup.tgz .env > ~/tpotce/.env
grep -E "^(WEB_USER|TPOT_TYPE)=" ~/tpotce/.env
```
Those archive names carry the time down to the minute only, so a loop that stayed within one minute
wrote every pass to the same file and the last one won - if `WEB_USER` comes back empty, the login
has to be created again with `tpot users add`. Then update with the current script, which stops
rather than loops:
```
curl -fsSL -o update.sh https://raw.githubusercontent.com/telekom-security/tpotce/master/update.sh
chmod +x update.sh
./update.sh -y -b master
```

## Start T-Pot
The T-Pot service automatically starts and stops on each reboot (which occurs once on a daily basis as setup in `sudo crontab -l` during installation).
<br>
If you want to manually start the T-Pot service you can do so via `systemctl start tpot` and observe via `dpsw` the startup of the containers.
<br><br>

## Stop T-Pot
The T-Pot service automatically starts and stops on each reboot (which occurs once on a daily basis as setup in `sudo crontab -l` during installation).
<br>
If you want to manually stop the T-Pot service you can do so via `systemctl stop tpot` and observe via `dpsw` the shutdown of the containers.
<br><br>

## T-Pot Data Folder
All persistent log files from the honeypots, tools and T-Pot related services are stored in `~/tpotce/data`. This includes collected artifacts which are not transmitted to the Elastic Stack.
<br><br>

## Log Persistence
All log data is stored in the [T-Pot Data Folder](#t-pot-data-folder) and will be persisted for the number of cycles set for `TPOT_PERSISTENCE_CYCLES=<1-999>` in the T-Pot configuration file `~/tpotce/.env`. It defaults to 30. With `TPOT_PERSISTENCE=off` what the honeypots collect (logs, downloads, payloads, captures and their archives) is deleted on every start instead. The identity and state of the services stay:

| Folder in `~/tpotce/data` | What stays |
| :--- | :--- |
| `beelzebub/key` | the SSH host key of Beelzebub |
| `ciscoasa/identity` | the identity of Ciscoasa |
| `conpot/identity` | the values of this installation for each Conpot template |
| `cowrie/keys` | the SSH host keys of each persona and the state of `COWRIE_PERSONA_ROTATION`, see [Cowrie Personas](#cowrie-personas) |
| `dicompot/images` | the DICOM images you put there for Dicompot |
| `elk/data`, `elk/listbot` | the Elasticsearch data (its retention is `TPOT_ES_RETENTION`) and the translation maps Logstash caches |
| `endlessh/identity` | the identity of Endlessh |
| `fluentbit/storage` | on a **Sensor**, the log lines Fluent Bit has not sent to the **Hive** yet, see [Sensor Logs](#sensor-logs) |
| `galah/cache`, `galah/cert` | the answers of the LLM Galah caches (they save LLM calls) and its TLS certificate |
| `miniprint/data` | the printer identity of this installation |
| `nginx/cert`, `nginx/conf` | the certificate of the web UI and the passwords of its users and sensors |
| `rdphoneypot/cert` | the TLS certificate of RDPHoneypot |
| `suricata/rules` | the rules cache of Suricata (all there is with `SURICATA_RULES_UPDATE=off`) |
<br>
Elasticsearch keeps its events for the number of days set for `TPOT_ES_RETENTION=<1-3650|off>` in `~/tpotce/.env`, it defaults to 30. This offers a good balance between storage and speed. T-Pot sets the Index Lifecycle Policy `tpot` accordingly on every start of a HIVE, `off` keeps the events forever (mind the disk). An empty value leaves an existing policy alone.
<br>
T-Pot never shortens the retention by itself. Change it on the *Elastic* page of the T-Pot Manager or with `tpot elastic retention DAYS`; a shorter time lists the indices it deletes and asks first, `-y` does not confirm it and without a terminal only `--accept-data-loss` does. The Settings page does the same when you save a shorter retention.
<br>
Sensor heartbeat history has its own retention: `TPOT_SENSOR_STATUS_RETENTION=<1-3650|off>` (default 30 days, HIVE only). Choose *Sensor history* on the *Elastic* page or add `--sensor-history` to `tpot elastic retention`; the same safeguards, `--adopt`, `--force` and separate data-loss confirmation apply. Its policy `tpot-sensor-status` applies only to `tpot-sensor-heartbeat-*`, never to the single current-status document per sensor in `tpot-sensor-status` or to attack events in `logstash-*`. `tpot elastic status` shows both policies. When both retentions are shortened on the Settings page, **all** deletion questions must be accepted before any setting or policy is written; declining either saves nothing.
<br>
T-Pot Init writes the index template `logstash` on every start of a HIVE and creates the templates `tpot-sensor-status`, `tpot-sensor-heartbeat` and `tpot-failures` if they are missing; existing ones of these three are kept, not overwritten. Logstash on the HIVE waits for all four before it takes any event, without a time limit, and `docker logs logstash` names the ones it still waits for. Existing unmanaged history indices are not enrolled into deletion automatically. `off` retains history indefinitely; empty leaves an existing policy unchanged, as for event retention.
<br>
Logstash on the HIVE writes the events it cannot parse, and those Elasticsearch rejects, into `tpot-failures-*` instead of dropping them. Each document has `failure.stage` (`parse` or `index`), `failure.reason`, `failure.original` (the line as read, or the rejected event), and `type`, `t-pot_sensor` and `t-pot_log_path` of the event. These indices follow the policy `tpot`, so `TPOT_ES_RETENTION` applies to them too. Kibana has the data view and saved search *T-Pot Failures* for them; `tpot elastic status` and the *Elastic* page show their count of the last 24 hours (`Failures (24 h): N, Kibana: T-Pot Failures`).
<br>
A shorter value that gets into `.env` any other way (by hand, `tpot env set`, `restore.sh`) waits: T-Pot warns about it on every start and keeps the policy as it is until `tpot elastic retention --force` or the *Elastic* page applies it, both ask first. If the policy is missing and `TPOT_ES_RETENTION` is empty, T-Pot creates it to keep everything (`off`). If the value would delete older events that exist, the policy is created to keep everything as well and the value waits.
<br>
A policy that was changed in Kibana (make sure to "Include managed system policies") is detected and left alone, T-Pot warns about it (`tpot elastic status` shows both). *Set* on the *Elastic* page and `tpot elastic retention DAYS` do the same as saving the value on the Settings page: they write `.env` and leave the policy as it is, *Take over from Kibana* keeps the policy and writes its days into `.env`, *Apply .env to the policy* applies the `.env` value to it and asks first when that value is shorter. `tpot elastic retention --adopt` keeps the policy and writes its days into `.env`, `tpot elastic retention --force` applies the `.env` value to it (`--force DAYS` the given value), both show first what a shorter time deletes. A changed policy that keeps the events just as long as `.env` says is adopted on the next start.
![IndexManagement1](doc/kibana_b.png)
<br>
If Elasticsearch answers with something T-Pot cannot read (a policy or an index list of a shape it does not know, no answer at all), T-Pot says why (`Why: ...`) next to the waiting text, writes only `.env` and leaves the policy as it is. A closed index is listed as "closed, size unknown", an open one without its primaries (health red) as "size unknown"; neither is counted in the sizes, both are deleted with the others. tpotinit rejects any other value of `TPOT_ES_RETENTION` than the ones `env.schema.yml` accepts (1 to 3650 days, `off` or empty) in its `.env` check and does not start; `es_retention.sh` never touches the policy for a value that still gets through.
<br>
`update.sh` writes the retention of an existing policy into `.env` once, so an update keeps the time you set in Kibana before; after the update.sh of the release before restarted into the new one it reads the policy that one exported into its backup. If it cannot read the policy or its time is no whole number of days, it leaves `TPOT_ES_RETENTION` empty: T-Pot then leaves the policy as it is, `tpot elastic retention --adopt` lets T-Pot manage it.
![IndexManagement2](doc/kibana_c.png)
<br><br>

## Kibana Objects
T-Pot brings its own Kibana objects: the dashboards, visualizations, saved searches and data views of `~/tpotce/docker/tpotinit/dist/etc/objects/kibana_export.ndjson`. An object in Kibana counts as T-Pot's as long as nobody changed it since T-Pot brought it in: its content is one of the versions T-Pot ever shipped (their hashes are in `kibana_hashes.json` next to it), or its last change in Kibana is T-Pot's own import (T-Pot keeps the time of every import in `~/tpotce/data/kibana_objects/record.json`). Otherwise it is *yours*: you changed it in Kibana, or a restore brought it back. Objects T-Pot does not ship are never touched by an import, also the ones an earlier release shipped and this one no longer does. T-Pot deletes a Kibana object only when you ask: `tpot elastic import --prune` (or *Remove old T-Pot objects* on the *Elastic* page) lists the objects of earlier releases that this one no longer ships, that nobody changed and that nothing staying in Kibana refers to, asks (default no), exports first and then removes them; objects of yours and the ones you changed are never listed, tpotinit never removes anything. You can also remove them in Kibana ("Stack Management", "Saved Objects").
<br>
**The first import.** A fresh install imports all of T-Pot's objects, together with the advanced settings of Kibana (`config`). tpotinit tries it on every start until Kibana has taken them (while `~/tpotce/data/kibana_objects/pending` is there), so a first start that ends before Kibana is ready does not leave you without dashboards. After three attempts it stops trying what Kibana still refuses, until the next release; `tpot elastic import` tries them again. If Kibana holds none of T-Pot's objects at all, T-Pot imports them again on every start that finds none of them, whatever the mode, but never the advanced settings.
<br>
**The modes.** After the first import `TPOT_KIBANA_OBJECTS` in `~/tpotce/.env` (HIVE only) says what T-Pot does on every start. `tpot elastic status` shows the mode and how many of T-Pot's objects are new, to update, the same or yours; the *Elastic* page of the T-Pot Manager shows the same and, for the mode you pick there, its pros and cons and what it would do on the next start:

| Mode | What it does | Pro | Con |
|---|---|---|---|
| `keep` | nothing after the first import; you decide on the *Elastic* page, with `tpot elastic import` or in Kibana | nothing changes without you | new dashboards of a release are missing until you get them |
| `add` | creates missing T-Pot objects, existing ones stay as they are | new dashboards come by themselves, nothing is overwritten | improved versions of existing dashboards do not come; T-Pot objects you deleted come back on every start |
| `update` | creates missing T-Pot objects, brings the unchanged ones up to date, the ones you changed stay; an export comes first | always the current dashboards, your changes stay | T-Pot objects you deleted come back on every start; an object you changed gets no more improvements |
| `overwrite` | brings every T-Pot object to the shipped version, your changes to them are lost; an export always comes first | one known, consistent state | your changes to T-Pot objects are reset on every start, only the export keeps them |

New installs use `update` (the default of `env.example`). An update of an existing install sets `keep`, so nothing changes until you choose; an empty value is `keep` as well. `tpot elastic import --dry-run` shows what an update would bring.
<br>
**The advanced settings** (`config`, `config-global`: the default data view, the theme, ...) are only imported by the first import of a fresh install and by a restore you choose; `add`, `update` and `overwrite` never touch them.
<br>
**An export always comes first.** Before `update`, `overwrite`, a restore or `--prune` change anything, T-Pot exports every object of Kibana; if that export fails, nothing is imported or removed. The exports of the T-Pot Manager go to `~/tpot_backups/kibana_objects_<UTC time>.ndjson` (only for you, mode 0600; T-Pot never removes them), the ones of tpotinit to `~/tpotce/data/kibana_objects/exports/auto_<UTC time>.ndjson` (the newest 10 stay). `add` replaces nothing and needs no export.
<br>
**By hand.** `tpot elastic export [FILE]` saves every object (into `~/tpot_backups`, or into the new file `FILE`). `tpot elastic import` brings T-Pot's objects in as `update` does, `--mode add` or `--mode overwrite` as those do; `overwrite` lists the objects of yours it replaces and asks first (`-y` answers yes). `tpot elastic restore FILE` imports every object of an export, the advanced settings too: objects made after the export stay, Kibana never deletes on import, and a changed object it brings back stays yours (T-Pot forgets its own import time of what was restored). Only one import runs at a time; while tpotinit runs one, the T-Pot Manager says "another Kibana import is running (tpotinit or tpot elastic), try again in a minute". The MOBILE edition runs no Kibana, there these commands say so.
<br>
**On the *Elastic* page** of the T-Pot Manager you pick the mode; *Save* writes it into `.env`, T-Pot uses it from its next start, and `overwrite` asks first. *Export*, *Update*, *Overwrite all* and *Remove old T-Pot objects* do what `tpot elastic export`, `tpot elastic import`, `tpot elastic import --mode overwrite` and `tpot elastic import --prune` do, once: the mode in `.env` stays as it is. *Update* and *Overwrite all* show the counts and the objects of yours (kept or replaced) and ask first, then show what was imported, what Kibana refused and where the export went. The table lists the exports of the T-Pot Manager (*From* Manager, `~/tpot_backups`) and of tpotinit (*From* T-Pot, `~/tpotce/data/kibana_objects/exports`); *Restore* restores the chosen one after the question of `tpot elastic restore`. Without Kibana in the edition the page says so and offers none of this.
<br><br>

## Factory Reset
All log data stored in the [T-Pot Data Folder](#t-pot-data-folder) (except for Elasticsearch indices, of course) can be erased by running `clean.sh`.
Sometimes things might break beyond repair and it has never been easier to reset a T-Pot to factory defaults (make sure to enter `cd ~/tpotce`).
1. Stop T-Pot using `systemctl stop tpot`.
2. Move / Backup the `~/tpotce/data` folder to a safe place (this is optional, just in case).
3. Delete the `~/tpotce/data` folder using `sudo rm -rf ~/tpotce/data`.
4. Reset T-Pot to the last fetched commit:
```
cd ~/tpotce/
git reset --hard
```
5. Now you can run `~/tpotce/install.sh`.
<br><br>

## Show Containers and Images
You can show all containers, including the ones stuck in a restart loop, by running `tpot ps` (or `dps`) and keep watching them with `tpot ps --watch [interval]` (or `dpsw [interval]`), the `interval (s)` defaults to 2. Use `tpot images` (or `dim`) to show locally available Docker images including the `CREATED` column. The menu of `tpot` shows the same on its Status and Images pages.
<br><br>

## Blackhole
Blackhole will run T-Pot in kind of a stealth mode manner without permanent visits of publicly known scanners and thus reducing the possibility of being exposed. While this is of course always a cat and mouse game, the blackhole feature null routes all requests from [known mass scanners](https://raw.githubusercontent.com/stamparm/maltrail/master/data/mass_scanner.txt) while still catching the events through Suricata.
<br>
The feature is activated by setting `TPOT_BLACKHOLE=ENABLED` in `~/tpotce/.env`, then run `systemctl stop tpot` and `systemctl start tpot` or `sudo reboot`.
<br>
Enabling this feature will drastically reduce attackers visibility and consequently result in less activity. However as already mentioned it is neither a guarantee for being completely stealth nor will it prevent fingerprinting of some honeypot services.
<br><br>

## Add Users to Nginx (T-Pot WebUI)
Nginx (T-Pot WebUI) allows you to add as many `<WEB_USER>` accounts as you want (according to the [User Types](#user-types)). Manage them with [`tpot`](#the-t-pot-manager-tpot), on the *Web users* page of its menu or with:
- `tpot users` lists the users, with the hash of each, and marks entries T-Pot would not start with.
- `tpot users add [NAME]` adds a user.
- `tpot users passwd NAME` changes a password, this also repairs an entry T-Pot does not accept.
- `tpot users remove NAME` removes a user, the last working one stays.
- `tpot users import` takes the users of `nginxpasswd` and `nginxpasswd.lost` that `WEB_USER` does not name over into `WEB_USER`.

`WEB_USER` and `LS_WEB_USER` in `.env` decide who has access: on every start T-Pot writes `data/nginx/conf/nginxpasswd` and `lswebpasswd` from them. A user of the old file the `.env` does not name any more (e.g. a `.env` without the key) loses the access, T-Pot keeps the line in `nginxpasswd.lost` / `lswebpasswd.lost` and says so in the log of `tpotinit` (if it cannot keep it there, it leaves the file as it is and does not start); `tpot users import` and `tpot sensors import` (*Take over* on the *Web users* and *Sensors* pages) bring them back. To drop one on purpose, remove its line from the `.lost` file (or the whole file). As long as the file itself holds users the `.env` does not name, `tpot users` and `tpot sensors` change nothing and name the import; lines of a hash T-Pot does not accept go into the `.lost` file as well.

The password is asked twice and checked with cracklib (without cracklib: at least 12 characters), a weak one has to be confirmed (`--allow-weak`). New and changed passwords are stored as bcrypt; users of earlier releases keep working as they are until their password is changed. `--password-stdin` reads the password from stdin for scripts. The change counts right away, no restart needed.

Without `tpot` (i.e. no internet to set up its Python packages) add a user by hand: `WEB_USER` in `~/tpotce/.env` holds one base64 string of `name:htpasswd hash` per user (to make one: `htpasswd -n -i -B NAME | base64 -w0`, the password on stdin; to decode: `echo <base64_string> | base64 -d`), then restart T-Pot (`systemctl restart tpot`) for the change to take effect.
<br><br>

## Import and Export Kibana Objects
Some T-Pot updates bring new or improved Kibana objects, to support new honeypots or to improve existing dashboards and visualizations. How T-Pot keeps them current, and which of them count as yours, is described in [Kibana Objects](#kibana-objects); `TPOT_KIBANA_OBJECTS` chooses it.

### Export
`tpot elastic export` saves every Kibana object into `~/tpot_backups/kibana_objects_<UTC time>.ndjson`, `tpot elastic export FILE` into a new file of your choice. *Export* on the *Elastic* page of the T-Pot Manager does the same. In Kibana: "Stack Management", "Saved Objects", "Export <no.> objects", "Export all" (always a full export, so all references are included).

### Import
`tpot elastic import --dry-run` shows what an import would bring, `tpot elastic import` brings in the missing and the unchanged T-Pot objects and keeps the ones you changed, `tpot elastic import --mode overwrite` replaces yours too (it lists them and asks first). Both export first. `tpot elastic restore FILE` brings an export back, the advanced settings too. The shipped file is `~/tpotce/docker/tpotinit/dist/etc/objects/kibana_export.ndjson`; an import of it in Kibana ("Saved Objects", "Import", "Automatically overwrite conflicts") replaces your changes to T-Pot objects as well, export first.
<br><br>

# Troubleshooting
Generally T-Pot is offered ***as is*** without any commitment regarding support. Issues and discussions can be opened, but be prepared to include basic necessary info, so the community is able to help.
<br><br>

## Logs
* Check if your containers are running correctly: `dps`
* Check locally available Docker images and their age: `dim`
* Check if your system resources are not exhausted: `htop`, `docker stats`
* Check if there is a port conflict:
```
systemctl stop tpot
grc netstat -tulpen
mi ~/tpotce/docker-compose.yml
docker-compose -f ~/tpotce/docker-compose.yml up
CTRL+C
docker-compose -f ~/tpotce/docker-compose.yml down -v
```
* Check individual container logs: `docker logs -f <container_name>`
* Check `tpotinit` log: `cat ~/tpotce/data/tpotinit.log`
<br><br>

## RAM and Storage
The Elastic Stack is hungry for RAM, specifically `logstash` and `elasticsearch`. If the Elastic Stack is unavailable, does not receive any logs or simply keeps crashing it is most likely a RAM or storage issue.<br>
While T-Pot keeps trying to restart the services / containers run `docker logs -f <container_name>` (either `logstash` or `elasticsearch`) and check if there are any warnings or failures involving RAM.

Logstash runs only on the **Hive**. A **Sensor** sends its logs with Fluent Bit (`docker logs fluentbit`), see [Sensor Logs](#sensor-logs).

Logstash reads the logs of the **Hive** from their beginning. If only its container is recreated without a start of T-Pot (i.e. `docker compose up -d` after a change of the `logstash` service alone), it reads the logs since the last start of T-Pot again and Elasticsearch stores those events twice. Restart T-Pot (`sudo systemctl restart tpot`) instead.

Elasticsearch runs with a 2 GB heap (`ES_JAVA_OPTS`) inside a `mem_limit` of 4 GB. On hosts with many CPU cores (about 28 or more) raise both, otherwise free text searches in Kibana over a daily index that holds close to its limit of 3000 fields may fail with `field expansion matches too many fields`. Elasticsearch derives that limit from the heap size and the number of search threads.

Dionaea uses the [T-Pot maintained fork](https://github.com/telekom-security/dionaea), pinned to release 0.12.5. Outbound connections from emulated socket calls and profile-shell callbacks follow the configured download destination policy; rejected connections produce no parent-child connection link. JSON keys and value types and the SQLite schema remain compatible.

Dionaea is limited to 1 GB of memory (no swap), 256 processes and 1 CPU (`mem_limit`, `memswap_limit`, `pids_limit`, `cpus`): a container that reaches its memory limit is restarted, and the host keeps its memory and CPU for the rest.

Kibana runs with a 1 GB Node.js heap inside a `mem_limit` of 2 GB. The heap is set by `KIBANA_HEAP_MB` in `~/tpotce/docker/elk/kibana/Dockerfile` (or `--build-arg KIBANA_HEAP_MB=<MB>`) and has to stay well below the `mem_limit` of the `kibana` service in `docker-compose.yml`. If you use a `docker-compose.yml` of your own, raise its Kibana `mem_limit` to `2g`.

Storage failures can be identified easier via `htop`. 
<br><br>

# Contact
T-Pot is provided ***as is*** open source ***without*** any commitment regarding support ([see the disclaimer](#disclaimer)).

If you are a security researcher and want to responsibly report an issue please get in touch with our [CERT](https://www.telekom.com/en/about-us/data-privacy-and-security/working-together-for-security/telekom-cert).
<br><br>

## Issues
Please report issues (errors) on our [GitHub Issues](https://github.com/telekom-security/tpotce/issues), but [troubleshoot](#troubleshooting) first. Issues not providing information to address the error will be closed or converted into [discussions](#discussions).

Use the search function first, it is possible a similar issue has been addressed or discussed already, with the solution just a search away.
<br><br>

## Discussions
General questions, ideas, show & tell, etc. can be addressed on our [GitHub Discussions](https://github.com/telekom-security/tpotce/discussions).

Use the search function, it is possible a similar discussion has been opened already, with an answer just a search away.
<br><br>

# Licenses
The software that T-Pot is built on uses the following licenses.
<br>GPLv2:
[conpot](https://github.com/mushorg/conpot/blob/master/LICENSE.txt),
[galah](https://github.com/0x4D31/galah?tab=Apache-2.0-1-ov-file#readme),
[dionaea](https://github.com/telekom-security/dionaea/blob/master/LICENSE),
[honeytrap](https://github.com/telekom-security/honeytrap/blob/v1.1.3/LICENSE),
[suricata](https://suricata.io/features/open-source/)
<br>GPLv3:
[adbhoney](https://github.com/telekom-security/ADBHoney),
[elasticpot](https://gitlab.com/bontchev/elasticpot/-/blob/master/LICENSE),
[ewsposter](https://github.com/telekom-security/ewsposter),
[log4pot](https://github.com/thomaspatzke/Log4Pot/blob/master/LICENSE),
[heralding](https://github.com/telekom-security/heralding/blob/master/LICENSE.txt),
[ipphoney](https://gitlab.com/bontchev/ipphoney/-/blob/master/LICENSE),
[miniprint](https://github.com/telekom-security/miniprint/blob/master/LICENSE.md),
[redishoneypot](https://github.com/telekom-security/redishoneypot/blob/main/LICENSE),
[rdphoneypot](https://gitlab.com/bontchev/rdphoneypot/-/blob/master/LICENSE),
[sentrypeer](https://github.com/SentryPeer/SentryPeer/blob/main/LICENSE.GPL-3.0-only)
<br>Apache 2 License:
[cyberchef](https://github.com/gchq/CyberChef/blob/master/LICENSE),
[dicompot](https://github.com/nsmfoo/dicompot/blob/master/LICENSE),
[elasticsearch](https://github.com/elastic/elasticsearch/blob/master/LICENSE.txt),
[fluent-bit](https://github.com/fluent/fluent-bit/blob/master/LICENSE),
[go-pot](https://github.com/ryanolee/go-pot?tab=License-1-ov-file#readme),
[h0neytr4p](https://github.com/telekom-security/h0neytr4p/blob/main/LICENSE),
[logstash](https://github.com/elastic/logstash/blob/main/LICENSE.txt),
[kibana](https://github.com/elastic/kibana/blob/main/LICENSE.txt),
[docker](https://github.com/moby/moby/blob/master/LICENSE)
<br>MIT license:
[autoheal](https://github.com/willfarrell/docker-autoheal?tab=MIT-1-ov-file#readme),
[beelzebub](https://github.com/beelzebub-labs/beelzebub?tab=MIT-1-ov-file#readme),
[ciscoasa](https://github.com/telekom-security/ciscoasa_honeypot/blob/master/LICENSE),
[ddospot](https://github.com/telekom-security/ddospot/blob/master/LICENSE),
[elasticvue](https://github.com/cars10/elasticvue/blob/master/LICENSE),
[glutton](https://github.com/mushorg/glutton/blob/main/LICENSE),
[hellpot](https://github.com/telekom-security/hellpot/blob/main/LICENSE),
[honeyaml](https://github.com/telekom-security/honeyaml?tab=MIT-1-ov-file#readme),
[maltrail](https://github.com/stamparm/maltrail/blob/master/LICENSE)
<br>Unlicense:
[endlessh](https://github.com/telekom-security/endlessh/blob/master/UNLICENSE)
<br>Other:
[citrixhoneypot](https://github.com/telekom-security/citrixhoneypot#licencing-agreement-malwaretech-public-licence),
[cowrie](https://github.com/cowrie/cowrie/blob/main/LICENSE.rst),
[mailoney](https://github.com/telekom-security/mailoney/blob/master/LICENSE),
[Elastic License](https://www.elastic.co/licensing/elastic-license),
[Wordpot](https://github.com/telekom-security/wordpot)
<br>AGPL-3.0:
[honeypots](https://github.com/qeeqbox/honeypots/blob/main/LICENSE)
<br>LGPL 2.1:
[p0f](https://lcamtuf.coredump.cx/p0f3/)
<br>[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), data for the p0f `conf` fields:
[CESNET 2024](https://doi.org/10.5281/zenodo.14703490) (M. Hulák, V. Bartoš, T. Čejka: Transferability of TCP/IP-based OS fingerprinting models, IFIP Networking 2025),
[MUNI 2021](https://doi.org/10.5281/zenodo.7635138) (M. Laštovička et al.: Passive operating system fingerprinting revisited: Evaluation and current challenges, Computer Networks 229, 2023)
<br>[Public Domain (CC)](https://creativecommons.org/publicdomain/zero/1.0/):
[Harvard Dataverse](https://dataverse.harvard.edu/dataverse/harvard/?q=dicom) 
<br><br>

# Credits
Without open source and the development community we are proud to be a part of, T-Pot would not have been possible! Our thanks are extended but not limited to the following people and organizations:
<br><br>

## The developers and development communities of

* [adbhoney](https://github.com/telekom-security/ADBHoney/graphs/contributors),
[beelzebub](https://github.com/beelzebub-labs/beelzebub/graphs/contributors),
[ciscoasa](https://github.com/telekom-security/ciscoasa_honeypot/graphs/contributors),
[citrixhoneypot](https://github.com/telekom-security/citrixhoneypot/graphs/contributors),
[conpot](https://github.com/mushorg/conpot/graphs/contributors),
[cowrie](https://github.com/cowrie/cowrie/graphs/contributors),
[ddospot](https://github.com/telekom-security/ddospot/graphs/contributors),
[dicompot](https://github.com/nsmfoo/dicompot/graphs/contributors),
[dionaea](https://github.com/telekom-security/dionaea/graphs/contributors),
[docker](https://github.com/moby/moby/graphs/contributors),
[elasticpot](https://gitlab.com/bontchev/elasticpot/-/project_members),
[elasticsearch](https://github.com/elastic/elasticsearch/graphs/contributors),
[elasticvue](https://github.com/cars10/elasticvue/graphs/contributors),
[endlessh](https://github.com/skeeto/endlessh/graphs/contributors),
[ewsposter](https://github.com/armedpot/ewsposter/graphs/contributors),
[fluent-bit](https://github.com/fluent/fluent-bit/graphs/contributors),
[galah](https://github.com/0x4D31/galah/graphs/contributors),
[glutton](https://github.com/mushorg/glutton/graphs/contributors),
[go-pot](https://github.com/ryanolee/go-pot/graphs/contributors),
[h0neytr4p](https://github.com/telekom-security/h0neytr4p/graphs/contributors),
[hellpot](https://github.com/telekom-security/hellpot/graphs/contributors),
[heralding](https://github.com/telekom-security/heralding/graphs/contributors),
[honeyaml](https://github.com/telekom-security/honeyaml/graphs/contributors),
[honeypots](https://github.com/qeeqbox/honeypots/graphs/contributors),
[honeytrap](https://github.com/telekom-security/honeytrap/graphs/contributors),
[ipphoney](https://gitlab.com/bontchev/ipphoney/-/project_members),
[kibana](https://github.com/elastic/kibana/graphs/contributors),
[logstash](https://github.com/elastic/logstash/graphs/contributors),
[log4pot](https://github.com/thomaspatzke/Log4Pot/graphs/contributors),
[mailoney](https://github.com/telekom-security/mailoney/graphs/contributors),
[maltrail](https://github.com/stamparm/maltrail/graphs/contributors),
[medpot](https://github.com/schmalle/medpot/graphs/contributors),
[miniprint](https://github.com/sa7mon/miniprint/graphs/contributors),
[p0f](https://lcamtuf.coredump.cx/p0f3/),
[redishoneypot](https://github.com/telekom-security/redishoneypot/graphs/contributors),
[rdphoneypot](https://gitlab.com/bontchev/rdphoneypot/-/project_members),
[sentrypeer](https://github.com/SentryPeer/SentryPeer/graphs/contributors),
[suricata](https://github.com/OISF/suricata/graphs/contributors),
[wordpot](https://github.com/telekom-security/wordpot/graphs/contributors)
<br><br>

## **The following companies and organizations**
* [docker](https://www.docker.com/),
[elastic.io](https://www.elastic.co/),
[honeynet project](https://www.honeynet.org/)
<br><br>

## **And of course ***YOU*** for joining the community!**
<br>

# Testimonials
One of the greatest feedback we have gotten so far is by one of the Conpot developers:<br>
***"[...] I highly recommend T-Pot which is ... it's not exactly a swiss army knife .. it's more like a swiss army soldier, equipped with a swiss army knife. Inside a tank. A swiss tank. [...]"***
<br><br>

And from @robcowart (creator of [ElastiFlow](https://github.com/robcowart/elastiflow)):<br>
***"#TPot is one of the most well put together turnkey honeypot solutions. It is a must-have for anyone wanting to analyze and understand the behavior of malicious actors and the threat they pose to your organization."***
<br><br>

# Thank you 💖

Ciscoasa emulates Cisco ASA/FTD WebVPN, AnyConnect, minimal ASDM and IKE (8443/tcp, 500/udp, 4500/udp). Identity and inert uploads persist below `data/ciscoasa/`; logins are always rejected. Events are JSON lines in `data/ciscoasa/log/ciscoasa.json`. The Ciscoasa dashboard includes credentials, CVE matches, VPN groups, client versions and upload hashes.
