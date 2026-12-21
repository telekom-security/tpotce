#!/usr/bin/env bash
# The CI of T-Pot: prepares its tools (the venv of the T-Pot Manager, gum and yq on Linux, ruff
# and the libraries of the cowrie tests in a venv of its own, Cowrie's fs.pickle) and runs the
# test suites through release/ci_run.py. The one command for a maintainer. Never as root.

# an exported CDPATH turns a cd into a search that prints the folder it found ($(cd ... && pwd)
# gives two lines): every cd of this script means the folder it names
unset CDPATH
myDIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
myREPO="$(cd -- "${myDIR}/.." && pwd)"
# the look of the T-Pot scripts (installer/lib/ui.sh), plain text if it is missing
# shellcheck source=../installer/lib/ui.sh
if ! source "${myREPO}/installer/lib/ui.sh" 2>/dev/null;
  then
# >>> plain fallback
    fuUI_INIT () { return 0; }
    fuUI_BANNER () { local myLINE; echo; echo "### T-Pot $1"; shift; for myLINE in "$@"; do echo "### ${myLINE//$'\n'/$'\n'### }"; done; echo; }
    fuUI_INFO () { local myTEXT="$*"; echo "### ${myTEXT//$'\n'/$'\n'### }"; }
    fuUI_ERROR () { echo "### [ERROR] - $*" >&2; }
    fuUI_MARKS_ON () { [ -n "${myMARKS:-}" ] || [ "${TPOT_MARKS:-}" = "1" ]; }
    fuUI_HELP () {
      local myTITLE="$1" myUSAGE="$2" myW=0 myI myLINE myFIRST myREST myPAD
      shift 2
      local -a myABOUT=() myFLAGS=() myTEXTS=() myCMDS=() myCTEXTS=() myNOTES=()
      while [ "$#" -gt 0 ]; do
        case "$1" in
          --about) myABOUT+=("${2:-}"); shift $(( $# < 2 ? $# : 2 )) ;;
          --opt) myFLAGS+=("${2:-}"); myTEXTS+=("${3:-}"); shift $(( $# < 3 ? $# : 3 )) ;;
          --example) myCMDS+=("${2:-}"); myCTEXTS+=("${3:-}"); shift $(( $# < 3 ? $# : 3 )) ;;
          --note) myNOTES+=("${2:-}"); shift $(( $# < 2 ? $# : 2 )) ;;
          *) shift ;;
        esac
      done
      for myI in "${!myFLAGS[@]}"; do
        if [ "${#myFLAGS[myI]}" -gt "${myW}" ] && [ "${#myFLAGS[myI]}" -le 24 ]; then myW="${#myFLAGS[myI]}"; fi
      done
      printf 'T-Pot %s\n\nUsage: %s\n' "${myTITLE}" "${myUSAGE//$'\n'/$'\n'       }"
      for myLINE in "${myABOUT[@]}"; do printf '\n%s\n' "${myLINE}"; done
      if [ "${#myFLAGS[@]}" -gt 0 ]; then
        printf '\nOptions:\n'
        printf -v myPAD '%*s' $((myW + 6)) ''
        for myI in "${!myFLAGS[@]}"; do
          myFIRST="${myTEXTS[myI]%%$'\n'*}"
          myREST=""
          [ "${myFIRST}" = "${myTEXTS[myI]}" ] || myREST="${myTEXTS[myI]#*$'\n'}"
          if [ "${#myFLAGS[myI]}" -le "${myW}" ];
            then printf '  %s%*s    %s\n' "${myFLAGS[myI]}" $((myW - ${#myFLAGS[myI]})) '' "${myFIRST}"
            else printf '  %s\n%s%s\n' "${myFLAGS[myI]}" "${myPAD}" "${myFIRST}"
          fi
          [ -z "${myREST}" ] || printf '%s%s\n' "${myPAD}" "${myREST//$'\n'/$'\n'${myPAD}}"
        done
      fi
      if [ "${#myCMDS[@]}" -gt 0 ]; then
        printf '\nExamples:\n'
        for myI in "${!myCMDS[@]}"; do
          printf '  %s\n' "${myCMDS[myI]}"
          [ -z "${myCTEXTS[myI]}" ] || printf '      %s\n' "${myCTEXTS[myI]//$'\n'/$'\n'      }"
        done
      fi
      if [ "${#myNOTES[@]}" -gt 0 ]; then
        printf '\nNotes:\n'
        for myLINE in "${myNOTES[@]}"; do printf '  %s\n' "${myLINE//$'\n'/$'\n'  }"; done
      fi
      return 0
    }
    fuUI_USAGE_ERROR () {
      echo "### [ERROR] - $1" >&2
      echo "###   ${2:-${0##*/}} -h shows the options." >&2
      return 1
    }
    fuUI_RESULT () {
      case "$1" in
        ok) echo "### [OK] - $2" ;;
        fail) echo "### [FAILED] - $2" ;;
        warn) echo "### [WARNING] - $2" ;;
        next) echo "### [NEXT] - $2" ;;
        *) echo "### $2" ;;
      esac
    }
    fuUI_SUMMARY () {
      local myTITLE="$1" myITEM myKIND myTEXT myRC=0
      shift
      echo
      echo "### ${myTITLE}"
      for myITEM in "$@"; do
        myKIND="${myITEM%%:*}" myTEXT="${myITEM#*:}"
        case "${myKIND}" in ok|fail|warn|next|info) ;; *) myKIND="info" myTEXT="${myITEM}" ;; esac
        [ "${myKIND}" != "fail" ] || myRC=1
        fuUI_RESULT "${myKIND}" "${myTEXT}"
      done
      echo
      return "${myRC}"
    }
    fuUI_SPIN () {
      local myTITLE="$1" myLOG="$2" myRC=0
      shift 2
      echo "### ${myTITLE}"
      if fuUI_MARKS_ON;
        then { "$@" < /dev/null 2>&1 | tee -a "${myLOG}" 2>/dev/null; myRC="${PIPESTATUS[0]}"; } || true
        else "$@" >>"${myLOG}" 2>&1 < /dev/null || myRC=$?
      fi
      if [ "${myRC}" -eq 0 ];
        then echo "### [OK] - ${myTITLE%% ...}"
        else
          if fuUI_MARKS_ON;
            then echo "### [ERROR] - ${myTITLE%% ...} failed" >&2
            else echo "### [ERROR] - ${myTITLE%% ...} failed, the end of ${myLOG}:" >&2; tail -n 15 "${myLOG}" >&2
          fi
      fi
      return "${myRC}"
    }
# <<< plain fallback
fi
fuUI_INIT

myDATA="${XDG_DATA_HOME:-${HOME}/.local/share}/tpotce"
myCACHE="${XDG_CACHE_HOME:-${HOME}/.cache}/tpotce"
myGUM_DIR="${myDATA}/bin"
myCI_VENV="${myCACHE}/ci-venv"
myLOG="${myCACHE}/ci.log"
myCI_PYTHON_MIN="3.10"   # ruff and the cowrie libraries of release/ci-requirements.txt
mySTRICT=()
myCI_YQ_VERSION="4.53.3"   # mikefarah/yq, the yq-go of tpotinit's alpine:3.24
myCI_YQ_SHA256_amd64="fa52a4e758c63d38299163fbdd1edfb4c4963247918bf9c1c5d31d84789eded4"
myCI_YQ_SHA256_arm64="578648e463a11c1b6db6010cbf41eafed6bee79466fcffa1bb446672cf7945ea"
# the fs.pickle of the Cowrie commit of docker/cowrie/Dockerfile (tests.test_upstream_tree)
myCI_COWRIE_COMMIT="085ed091a84ae1cee7f15b6e8aa549d11826a0f7"
myCI_COWRIE_FS_SHA256="c54b9d6d550db961fb003cd94760918e2dce36d87632b3cfcb1205665731f941"
myCI_COWRIE_FS="${myCACHE}/cowrie-fs-${myCI_COWRIE_COMMIT}.pickle"
# the host tools of a strict run, "<command>[ <command>]|<Debian package>": the commands its tests
# skip or fail without (one of them is enough); yq is not among them, ci.sh brings its own
myCI_HOST_TOOLS=("git|git" "curl|curl" "python3|python3" "shellcheck|shellcheck" "jq|jq"
                 "lua luajit|lua5.4" "ruby|ruby" "htpasswd|apache2-utils"
                 "ansible-playbook|ansible-core" "ps|procps")
myCI_PACKAGES="git ca-certificates curl python3 python3-venv shellcheck jq lua5.4 ruby apache2-utils"
myCI_PACKAGES+=" ansible-core procps"

fuHELP () {
  fuUI_HELP "CI" "release/ci.sh [options]" \
    --about "Prepares the tools of the CI and runs the tests of compose/tests, tpotctl/tests,
docker/cowrie/tests and docker/dionaea/tests through release/ci_run.py: the venv of the T-Pot
Manager (tpot setup), gum and yq ${myCI_YQ_VERSION} (mikefarah) on Linux (${myGUM_DIR}), ruff
and the libraries of the cowrie tests in a venv of its own (${myCI_VENV}, Python
${myCI_PYTHON_MIN} or newer), which also runs docker/cowrie/tests, and the fs.pickle of Cowrie
${myCI_COWRIE_COMMIT:0:12} (${myCACHE}). Never as root. The log of the preparation is ${myLOG}." \
    --opt "--strict" "Fail on a skip reason not in release/ci-skips.json (Linux); checks the host
tools of its tests first" \
    --opt "-h, --help" "This help" \
    --note "A strict run needs these packages (Debian 13):
sudo apt-get install --no-install-recommends ${myCI_PACKAGES}" \
    --note "Exit codes: 0 green, 1 the tests are red or a wrong option, 3 the environment
(root, no Python ${myCI_PYTHON_MIN} or newer, a missing host tool with --strict, a download, a
checksum, a venv), 130 cancelled."
}

fuCI_FETCH () {
  # fuCI_FETCH <url> <file> [<seconds>]: the download with curl, else wget (60 s by default); rc 1
  # with the reason on stderr when it fails or gives an empty file
  local myRC=0
  if command -v curl >/dev/null;
    then curl -fsSL --max-time "${3:-60}" -o "$2" "$1" || myRC=$?
    else wget -q -T "${3:-60}" -O "$2" "$1" || myRC=$?
  fi
  if [ "${myRC}" -ne 0 ] || [ ! -s "$2" ];
    then echo "The download of $1 failed." >&2; return 1
  fi
}

fuCI_GUM () {
  # gum of the pinned release of installer/lib/ui.sh into myGUM_DIR, its sha256 checked; rc 1 with
  # the reason on stderr
  local myARCH mySHA myNAME myURL myTMP myVER myRC=0
  if [ -z "${myUI_GUM_VERSION:-}" ];
    then echo "installer/lib/ui.sh is missing: no gum release to take." >&2; return 1
  fi
  # gum --version prints "gum version <version> (<commit>)"
  myVER=$("${myGUM_DIR}/gum" --version 2>/dev/null)
  if [[ "${myVER}" =~ ^gum\ version\ v?([0-9][0-9.]*)([[:space:]]|$) ]] \
     && [ "${BASH_REMATCH[1]}" = "${myUI_GUM_VERSION}" ];
    then echo "gum ${myUI_GUM_VERSION} is there."; return 0
  fi
  case "$(uname -m)" in
    x86_64|amd64) myARCH="x86_64"; mySHA="${myUI_GUM_SHA256_x86_64}" ;;
    aarch64|arm64) myARCH="arm64"; mySHA="${myUI_GUM_SHA256_arm64}" ;;
    *) echo "No gum release for $(uname -m)." >&2; return 1 ;;
  esac
  myNAME="gum_${myUI_GUM_VERSION}_Linux_${myARCH}"
  myURL="https://github.com/charmbracelet/gum/releases/download/v${myUI_GUM_VERSION}/${myNAME}.tar.gz"
  mkdir -p "${myGUM_DIR}" && myTMP=$(mktemp -d "${myCACHE}/gum.XXXXXX") \
    || { echo "No folder for gum in ${myCACHE}." >&2; return 1; }
  if ! fuCI_FETCH "${myURL}" "${myTMP}/gum.tgz";
    then myRC=1
  elif ! echo "${mySHA}  ${myTMP}/gum.tgz" | sha256sum -c --status;
    then echo "The sha256 of ${myNAME}.tar.gz is not the one of installer/lib/ui.sh." >&2; myRC=1
  elif ! tar xzf "${myTMP}/gum.tgz" -C "${myTMP}" "${myNAME}/gum" \
       || ! install -m 0755 "${myTMP}/${myNAME}/gum" "${myGUM_DIR}/gum";
    then echo "gum could not be unpacked into ${myGUM_DIR}." >&2; myRC=1
  fi
  rm -rf "${myTMP}"
  return "${myRC}"
}

fuCI_YQ () {
  # mikefarah yq of myCI_YQ_VERSION (the yq of tpotinit) into myGUM_DIR, its sha256 checked; it
  # comes before a yq of the distribution (Debian's is another program); rc 1 with the reason on
  # stderr
  local myARCH mySHA myURL myTMP myVER myRC=0
  # yq --version prints "yq (https://github.com/mikefarah/yq/) version v4.53.3"
  myVER=$("${myGUM_DIR}/yq" --version 2>/dev/null)
  if [[ "${myVER}" =~ ^yq\ .*version\ v([0-9][0-9.]*)$ ]] && [ "${BASH_REMATCH[1]}" = "${myCI_YQ_VERSION}" ];
    then echo "yq ${myCI_YQ_VERSION} is there."; return 0
  fi
  case "$(uname -m)" in
    x86_64|amd64) myARCH="amd64"; mySHA="${myCI_YQ_SHA256_amd64}" ;;
    aarch64|arm64) myARCH="arm64"; mySHA="${myCI_YQ_SHA256_arm64}" ;;
    *) echo "No yq release for $(uname -m)." >&2; return 1 ;;
  esac
  myURL="https://github.com/mikefarah/yq/releases/download/v${myCI_YQ_VERSION}/yq_linux_${myARCH}"
  mkdir -p "${myGUM_DIR}" && myTMP=$(mktemp -d "${myCACHE}/yq.XXXXXX") \
    || { echo "No folder for yq in ${myCACHE}." >&2; return 1; }
  if ! fuCI_FETCH "${myURL}" "${myTMP}/yq";
    then myRC=1
  elif ! echo "${mySHA}  ${myTMP}/yq" | sha256sum -c --status;
    then echo "The sha256 of yq_linux_${myARCH} is not the one of release/ci.sh." >&2; myRC=1
  elif ! install -m 0755 "${myTMP}/yq" "${myGUM_DIR}/yq";
    then echo "yq could not be put into ${myGUM_DIR}." >&2; myRC=1
  fi
  rm -rf "${myTMP}"
  return "${myRC}"
}

fuSHA256_OK () {
  # fuSHA256_OK <sha256> <file>: the file has that sha256
  local mySUM
  mySUM=$(fuSHA256 "$2") || return 1
  [ "${mySUM}" = "$1" ]
}

fuCI_COWRIE_FS () {
  # Cowrie's fs.pickle of myCI_COWRIE_COMMIT (by the commit, never a tag) into myCI_COWRIE_FS, its
  # sha256 checked; the tests read it as data only; rc 1 with the reason on stderr
  local myURL myTMP myRC=0
  if [ -f "${myCI_COWRIE_FS}" ] && fuSHA256_OK "${myCI_COWRIE_FS_SHA256}" "${myCI_COWRIE_FS}";
    then echo "The fs.pickle of Cowrie ${myCI_COWRIE_COMMIT} is there."; return 0
  fi
  myURL="https://raw.githubusercontent.com/cowrie/cowrie/${myCI_COWRIE_COMMIT}/src/cowrie/data/fs.pickle"
  myTMP=$(mktemp "${myCACHE}/cowrie-fs.XXXXXX") \
    || { echo "No temporary file for the fs.pickle in ${myCACHE}." >&2; return 1; }
  if ! fuCI_FETCH "${myURL}" "${myTMP}" 120;
    then myRC=1
  elif ! fuSHA256_OK "${myCI_COWRIE_FS_SHA256}" "${myTMP}";
    then echo "The sha256 of the fs.pickle is not the one of release/ci.sh." >&2; myRC=1
  elif ! mv -f "${myTMP}" "${myCI_COWRIE_FS}";
    then echo "The fs.pickle could not be put into ${myCACHE}." >&2; myRC=1
  fi
  rm -f "${myTMP}"
  return "${myRC}"
}

fuSHA256 () {
  # fuSHA256 <file>: its sha256 on stdout (sha256sum, else shasum of macOS)
  local mySUM
  if command -v sha256sum >/dev/null;
    then mySUM=$(sha256sum "$1" 2>/dev/null) || return 1
    else mySUM=$(shasum -a 256 "$1" 2>/dev/null) || return 1
  fi
  echo "${mySUM%% *}"
}

fuCI_RUFF () {
  # the ci-venv: ruff and the libraries of the cowrie tests (release/ci-requirements.txt, hashes and
  # wheels only); pip runs only while the stamp in the venv is not the sha256 of that file
  local myREQ="${myREPO}/release/ci-requirements.txt" mySUM
  local mySTAMP="${myCI_VENV}/.tpot-ci-requirements.sha256"
  if [ ! -x "${myCI_VENV}/bin/python" ] && ! python3 -m venv "${myCI_VENV}";
    then echo "The venv ${myCI_VENV} could not be made (python3 -m venv)." >&2; return 1
  fi
  mySUM=$(fuSHA256 "${myREQ}") || { echo "${myREQ} cannot be read." >&2; return 1; }
  if [ -f "${mySTAMP}" ] && [ "$(cat "${mySTAMP}")" = "${mySUM}" ];
    then echo "The ci-venv has the packages of release/ci-requirements.txt."; return 0
  fi
  rm -f "${mySTAMP}"
  if ! "${myCI_VENV}/bin/python" -m pip install --quiet --disable-pip-version-check --require-hashes \
         --only-binary :all: -r "${myREQ}";
    then echo "ruff and the libraries of the cowrie tests could not be installed into" \
              "${myCI_VENV}." >&2; return 1
  fi
  echo "${mySUM}" > "${mySTAMP}"
}

fuCI_PYTHON_OK () {
  # the interpreter of the ci-venv (python3 while there is none) is myCI_PYTHON_MIN or newer; else
  # the reason on stderr and rc 1
  local myPY="python3" myVER
  [ -x "${myCI_VENV}/bin/python" ] && myPY="${myCI_VENV}/bin/python"
  if [ "${myPY}" = "python3" ] && ! command -v python3 >/dev/null;
    then echo "The checks need Python ${myCI_PYTHON_MIN} or newer; python3 is missing." >&2; return 1
  fi
  myVER=$("${myPY}" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null)
  if [[ ! "${myVER}" =~ ^([0-9]+)\.([0-9]+)\.[0-9]+$ ]];
    then echo "The checks need Python ${myCI_PYTHON_MIN} or newer; ${myPY} does not run." >&2; return 1
  fi
  if [ "${BASH_REMATCH[1]}" -lt "${myCI_PYTHON_MIN%%.*}" ] \
     || { [ "${BASH_REMATCH[1]}" -eq "${myCI_PYTHON_MIN%%.*}" ] && [ "${BASH_REMATCH[2]}" -lt "${myCI_PYTHON_MIN#*.}" ]; };
    then echo "The checks need Python ${myCI_PYTHON_MIN} or newer (ruff and the cowrie libraries of" \
              "release/ci-requirements.txt); ${myPY} is ${myVER}." >&2
       [ "${myPY}" = "python3" ] || echo "A newer python3 makes a new ci-venv after: rm -rf ${myCI_VENV}" >&2
       return 1
  fi
}

fuCI_HOST_TOOLS () {
  # --strict: the commands of myCI_HOST_TOOLS and python3's venv module are there; else the missing
  # ones and the apt line on stderr and rc 1
  local myENTRY myCMD myFOUND myLIST="" myMISSING=()
  for myENTRY in "${myCI_HOST_TOOLS[@]}"; do
    myFOUND=""
    for myCMD in ${myENTRY%%|*}; do command -v "${myCMD}" >/dev/null && myFOUND=1; done
    [ -n "${myFOUND}" ] || myMISSING+=("${myENTRY%%|*}")
  done
  if command -v python3 >/dev/null && ! python3 -c 'import ensurepip, venv' 2>/dev/null;
    then myMISSING+=("python3 -m venv")
  fi
  [ "${#myMISSING[@]}" -eq 0 ] && return 0
  for myENTRY in "${myMISSING[@]}"; do
    [ "${myENTRY}" = "python3 -m venv" ] || myENTRY="${myENTRY// / or }"
    myLIST+="${myLIST:+, }${myENTRY}"
  done
  echo "A strict run needs host tools that are missing: ${myLIST}. On Debian 13:" >&2
  echo "sudo apt-get install --no-install-recommends ${myCI_PACKAGES}" >&2
  return 1
}

fuSTEP () {
  # fuSTEP <title> <command> ...: a step of the preparation; a failed one ends the script with
  # exit 3 (130 when cancelled)
  local myRC=0
  fuUI_SPIN "$1" "${myLOG}" "${@:2}" || myRC=$?
  [ "${myRC}" -eq 0 ] && return 0
  [ "${myRC}" -eq 130 ] && exit 130
  exit 3
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    -h|--help) fuHELP; exit 0 ;;
    --strict) mySTRICT=(--strict) ;;
    *) fuUI_USAGE_ERROR "Unknown option: $1." release/ci.sh; exit 1 ;;
  esac
  shift
done

if [ "$(id -u)" = "0" ];
  then fuUI_ERROR "release/ci.sh does not run as root: start it as a regular user."; exit 3
fi
fuUI_BANNER "CI"
if [ "${#mySTRICT[@]}" -gt 0 ] && ! myWHY=$(fuCI_HOST_TOOLS 2>&1);
  then fuUI_ERROR "${myWHY}"; exit 3
fi
if ! mkdir -p "${myCACHE}" || ! : > "${myLOG}";
  then fuUI_ERROR "The log ${myLOG} cannot be written."; exit 3
fi
cd "${myREPO}" || exit 3
if ! myWHY=$(fuCI_PYTHON_OK 2>&1);
  then fuUI_ERROR "${myWHY}"; exit 3
fi

fuSTEP "The venv of the T-Pot Manager ..." "${myREPO}/tpot" setup
if [ "$(uname -s)" = "Linux" ]; then fuSTEP "gum ..." fuCI_GUM; fuSTEP "yq ..." fuCI_YQ; fi
fuSTEP "ruff ..." fuCI_RUFF
fuSTEP "Cowrie fs.pickle ..." fuCI_COWRIE_FS
export TPOT_COWRIE_FS_PICKLE="${myCI_COWRIE_FS}"
export PATH="${myCI_VENV}/bin:${myGUM_DIR}:${PATH}"

myPYTHON="${myDATA}/venv/bin/python"
if [ ! -x "${myPYTHON}" ];
  then fuUI_ERROR "${myPYTHON} is missing after tpot setup."; exit 3
fi
fuUI_INFO "The tests ..."
myRC=0
"${myPYTHON}" release/ci_run.py "${mySTRICT[@]}" --python docker/cowrie/tests="${myCI_VENV}/bin/python" \
  compose/tests tpotctl/tests docker/cowrie/tests=docker/cowrie \
  docker/dionaea/tests \
  || myRC=$?
[ "${myRC}" -eq 130 ] && exit 130
if [ "${myRC}" -eq 0 ];
  then fuUI_SUMMARY "CI" "ok:The tests are green."
  else fuUI_SUMMARY "CI" "fail:The tests are red (release/ci_run.py ended with ${myRC})."
fi
[ "${myRC}" -eq 0 ] || exit 1
exit 0
