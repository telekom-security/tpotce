"""Exercise the builder's release planning against private Git origins and a Docker stub."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
from pathlib import Path
from unittest.mock import patch

from tpotctl import release_sign
from tpotctl.release_git import git
from tpotctl.tests import release_tree
from tpotctl.tests.test_scripts_builder import BuilderHarness, at_terminal


class BuilderMenuTest(BuilderHarness):

    def test_menu_offers_the_targets_and_prints_the_command_line(self):
        tree = self.fresh_tree()
        env = self.terminal_env(TPOT_BUILDER_ROOT=tree.root, STUB_SERVICES="cowrie", TPOT_BUILDER_ARCH="host")
        # Git, both registries, default limit and build options, Build.
        rc, out = at_terminal([], env, answers="1\n1\n3\n" + "\n" * 6 + "1\n", cwd=self.home)
        self.assertEqual(rc, 0, out)
        self.assertIn("local: build and load on this host", out)
        self.assertIn("url: push, write a signed manifest file", out)
        self.assertIn("git: push, tag dev/26.12-bN", out)
        self.assertNotIn("### Platforms", out)
        self.assertIn("Target: git, label: 26.12-bN, tag: dev/26.12-bN", out)
        self.assertRegex(out, r"builder\.sh -y -a both --target git\n")
        self.assertEqual(self.plan()["registries"], ["docker.io/dtagdevsec", "ghcr.io/telekom-security"])
        self.assertEqual(git(tree.origin, "tag", env=tree.env).stdout.strip(), "dev/26.12-b1")

    def test_menu_url_asks_for_the_manifest_file(self):
        Path(self.local).write_text("TPOT_BUILDER_ARCH=host\n")
        env = self.terminal_env(STUB_SERVICES="cowrie")
        # URL, missing file, retry with a space in the name, GHCR only, defaults, Build.
        rc, out = at_terminal([], env, answers="1\n1\n2\n\nmy build.json\n3\n" + "\n" * 5 + "1\n",
                              cwd=self.home)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("### Manifest file:"), 2)
        self.assertNotIn("### Platforms", out)
        self.assertIn("Target: url, label: 26.12-url.", out)
        # The command line runs from any folder: the menu names the file by its full path.
        match = re.search(r"builder\.sh -y -a both --target url --manifest-out (/\S+)/my\\ build\.json --push-ghcr\n", out)
        self.assertIsNotNone(match, out)
        self.assertEqual(os.path.realpath(match.group(1)), os.path.realpath(self.home))
        self.assertEqual(self.plan()["registries"], ["ghcr.io/telekom-security"])
        self.assertEqual(self.plan()["platforms"], ["linux/amd64", "linux/arm64"])
        self.assertTrue(Path(self.home, "my build.json.sig").is_file())

    def test_menu_local_compose_local_defaults_to_no(self):
        env = self.terminal_env()
        rc, out = at_terminal([], env, answers="1\n1\n" + "\n" * 8 + "1\n", cwd=self.home)
        self.assertEqual(rc, 0, out)
        self.assertIn("Manifest file (empty: only the log)", out)
        self.assertIn("Write compose.local.yml? T-Pot then runs the images of this build. (y/N)", out)
        self.assertIn("Target: local, label: 26.12-dev.", out)
        self.assertRegex(out, r"builder\.sh -y --target local\n")
        self.assertFalse(self.plan()["compose_local"])
        self.assertIsNone(self.plan()["manifest_out"])

    def test_menu_testing_requires_both_registries_and_smoke_tests(self):
        tree = self.fresh_tree(branch="maint-26.12")
        env = self.terminal_env(TPOT_BUILDER_ROOT=tree.root)
        # Git, default limit, cache, jobs and repositories, Back, Quit.
        rc, out = at_terminal([], env, answers="1\n1\n3\n" + "\n" * 4 + "2\n4\n", cwd=self.home)
        self.assertEqual(rc, 0, out)
        self.assertIn("git: push, tag testing/26.12-bN", out)
        self.assertNotIn("Docker Hub only", out)
        self.assertNotIn("Run the smoke tests", out)
        self.assertIn("push to Docker Hub and GHCR", out)
        self.assertRegex(out, r"builder\.sh -y --target git -T\n")
        self.assertEqual(self.builds(), [])

    def test_menu_back_forgets_the_push_without_contacting_origin(self):
        tree = self.fresh_tree(branch="feat/something")
        trace = Path(self.home, "git.log")
        env = self.terminal_env(TPOT_BUILDER_ROOT=tree.root, GIT_TRACE=str(trace))
        # URL, Hub only, no limit, defaults, Back; local defaults, Back, Quit.
        answers = "1\n1\n2\n~/out.json\n2\n2\n" + "\n" * 4 + "2\n1\n1\n" + "\n" * 8 + "2\n4\n"
        rc, out = at_terminal([], env, answers=answers, cwd=self.home)
        self.assertEqual(rc, 0, out)
        self.assertIn("git: push, tag build/26.12-bN", out)
        first, second = out.split("### Ready to build")[1:]
        self.assertIn(f"--target url --manifest-out {self.home}/out.json --push-hub -l off", first)
        self.assertRegex(second, r"builder\.sh -y --target local\n")
        self.assertNotIn("push to Docker Hub", second)
        self.assertNotRegex(trace.read_text(), r"\bgit (?:fetch|ls-remote|push)\b")
        self.assertFalse(self.state.exists())

    def test_help_names_the_new_options(self):
        rc, out = self.builder("-h")
        self.assertEqual(rc, 0, out)
        for option in ("--target", "--manifest-out", "--compose-local", "--rebuild", "--local-repo NAME=PATH",
                       "--signing-setup agent|file|vtpm", "--principal NAME"):
            self.assertIn(f"\n  {option}", out)
        self.assertNotIn(" -t ", out)
        self.assertEqual([line for line in out.splitlines() if len(line) > 76], [])


class BuilderSigningTest(BuilderHarness):
    """--signing-setup with throwaway keys, a real ssh-agent of the test and stubs for gh, sudo and the vTPM."""

    def setUp(self):
        super().setUp()
        self.gh("alice")

    def gh(self, answer, rc=0):
        self.stub("gh", f'#!/bin/sh\necho "gh $*" >> "$HOME/calls"\necho {answer}\nexit {rc}\n')

    def agent(self, *keys, socket=None):
        """A real ssh-agent with the keys, ended after the test; its socket."""
        socket = socket or os.path.join(self.home, "agent.sock")
        os.makedirs(os.path.dirname(socket), exist_ok=True)
        started = subprocess.run(["ssh-agent", "-a", socket, "-s"], capture_output=True, text=True, check=True,
                                 env=dict(os.environ, HOME=self.home))
        pid = int(re.search(r"SSH_AGENT_PID=(\d+)", started.stdout).group(1))
        self.addCleanup(os.kill, pid, signal.SIGTERM)
        for key in keys:
            subprocess.run(["ssh-add", "-q", key], env=dict(os.environ, SSH_AUTH_SOCK=socket, HOME=self.home),
                           check=True, capture_output=True)
        return socket

    def setting(self):
        if not os.path.exists(self.local):
            return []
        return [line for line in Path(self.local).read_text().splitlines() if line.startswith("TPOT_BUILDER_SIGNING_KEY=")]

    def test_signing_setup_agent_writes_the_public_line(self):
        socket = self.agent(self.key)
        rc, out = self.builder("--signing-setup", "agent", "-y", SSH_AUTH_SOCK=socket, TPOT_BUILDER_SIGNING_KEY="")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.setting(), [f"TPOT_BUILDER_SIGNING_KEY={self.public}"])
        self.assertIn(f'alice namespaces="git,tpot-manifest" {self.public}\n', out)
        self.assertIn("Send this line to a maintainer for release/allowed_signers.", out)
        self.assertIn("gh api user --jq .login", self.calls())

    def test_the_principal_is_a_github_name(self):
        # a given name is checked, an empty one too: gh is not asked
        for name in ("a b", ""):
            with self.subTest(principal=name):
                rc, out = self.builder("--signing-setup", "file", "--principal", name)
                self.assertEqual(rc, 2, out)
                self.assertIn(f"Not a GitHub name: {name!r}", out)
        self.assertEqual(self.calls(), [])
        # gh answers no name, or none at all; no terminal to ask
        for answer, rc in (("a--b", 0), ("", 1)):
            with self.subTest(gh=answer):
                self.gh(answer, rc)
                rc, out = self.builder("--signing-setup", "file")
                self.assertEqual(rc, 2, out)
                self.assertIn("--principal", out)
        self.assertEqual(self.setting(), [])

    def test_a_private_key_is_never_a_setting(self):
        rc, out = self.builder("--set", "TPOT_BUILDER_SIGNING_KEY=-----BEGIN OPENSSH PRIVATE KEY-----")
        self.assertEqual(rc, 2)
        self.assertNotIn("BEGIN", Path(self.local).read_text() if os.path.exists(self.local) else "")
        # typed into the question of the file way: refused, never written
        rc, out = at_terminal(["--signing-setup", "file", "--principal", "alice"], self.terminal_env(),
                              answers="-----BEGIN OPENSSH PRIVATE KEY-----\n")
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.setting(), [])
        # one in the file by hand: never shown
        Path(self.local).write_text("TPOT_BUILDER_SIGNING_KEY=-----BEGIN OPENSSH PRIVATE KEY----- b3Blbn\n")
        for args in (["--show-config"], ["-i", "cowrie"]):
            with self.subTest(args=args):
                rc, out = self.builder(*args, TPOT_BUILDER_SIGNING_KEY="")
                self.assertNotIn("b3Blbn", out)
        self.assertEqual(rc, 2, out)

    def test_check_shows_the_signing_block(self):
        rc, out = self.builder("--check")
        self.assertEqual(rc, 0, out)
        block = out.split("Signing", 1)[1]
        for name in ("key", "signs", "git config", "allowed", "push"):
            self.assertRegex(block, rf"\n### \[(OK|FAILED|WARNING)\] - {name}: |\n### {name}: ")
        self.assertIn("[OK] - signs: ", block)
        # display only: a key that cannot sign leaves the rc of the check as it is
        rc, out = self.builder("--check", TPOT_BUILDER_SIGNING_KEY=os.path.join(self.home, "missing"))
        self.assertEqual(rc, 0, out)
        self.assertIn("[FAILED] - signs: ", out)

    def test_setup_writes_no_git_config(self):
        config = Path(self.tree.env["GIT_CONFIG_GLOBAL"])
        before = [self.digest(str(config)), self.digest(os.path.join(self.tree.root, ".git/config")),
                  self.digest(os.path.join(self.tree.root, "release/allowed_signers"))]
        rc, out = self.builder("--signing-setup", "file", "-y")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.setting(), [f"TPOT_BUILDER_SIGNING_KEY={self.key}"])
        self.assertIn("passphrase", out)
        self.assertIn(f'alice namespaces="git,tpot-manifest" {self.public}\n', out)
        self.assertEqual([self.digest(str(config)), self.digest(os.path.join(self.tree.root, ".git/config")),
                          self.digest(os.path.join(self.tree.root, "release/allowed_signers"))], before)

    def test_signing_setup_is_an_action_of_its_own(self):
        alone = "--principal goes with --signing-setup only."
        for args, text in ((["--principal", "alice"], alone), (["--principal", ""], alone),
                           (["--principal", "alice", "--set", "TPOT_BUILDER_JOBS=4"], alone),
                           (["--signing-setup", "agent", "-i", "cowrie"],
                            "-i is an option of a build, --signing-setup builds nothing"),
                           (["--signing-setup", "nope"], "--signing-setup needs agent, file or vtpm."),
                           (["--signing-setup", "file", "--check"], "Only one of -L, --check, --setup, --signing-setup")):
            with self.subTest(args=args):
                rc, out = self.builder(*args)
                self.assertEqual(rc, 2, out)
                self.assertIn(text, " ".join(out.split()))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.setting(), [])

    def test_agent_without_a_choice(self):
        rc, out = self.builder("--signing-setup", "agent", "-y", SSH_AUTH_SOCK=os.path.join(self.home, "none.sock"))
        self.assertEqual(rc, 3, out)
        self.assertIn("ssh -A", out)
        self.assertIn("--preserve-env=SSH_AUTH_SOCK", out)
        other, public = release_tree.make_key(self.home)
        socket = self.agent(self.key, other)
        rc, out = self.builder("--signing-setup", "agent", "-y", SSH_AUTH_SOCK=socket, TPOT_BUILDER_SIGNING_KEY="")
        self.assertEqual(rc, 2, out)
        self.assertIn("--set TPOT_BUILDER_SIGNING_KEY=", out)
        self.assertEqual(self.setting(), [])

    def test_a_key_of_the_settings_file_signs_a_run(self):
        Path(self.local).write_text(f"TPOT_BUILDER_SIGNING_KEY={self.key}\n")
        rc, out = self.push("-y", TPOT_BUILDER_SIGNING_KEY="")
        self.assertEqual(rc, 0, out)
        self.assertTrue(Path(self.home, "m.json.sig").is_file())

    def test_vtpm_needs_a_user_and_a_terminal(self):
        rc, out = self.builder("--signing-setup", "vtpm", "--principal", "alice")
        self.assertEqual(rc, 3, out)
        self.assertIn("as your user", out)
        rc, out = self.builder("--signing-setup", "vtpm", "--principal", "alice", STUB_USER="tester")
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.calls(), [])

    def test_vtpm_sets_up_the_agent_after_a_new_login(self):
        # ssh-tpm-agent of an earlier run (its marker): no download; stubs for its binaries
        tools = Path(self.home, ".local/share/tpotce/bin")
        tools.mkdir(parents=True)
        log = 'echo "$(basename "$0") $*" >> "$HOME/calls"\n'
        self.stub("ssh-tpm-agent", "#!/bin/sh\n" + log, folder=str(tools))
        self.stub("ssh-tpm-keygen", "#!/bin/sh\n" + log + 'touch "$HOME/.ssh/id_ecdsa.tpm"\n', folder=str(tools))
        (tools / "ssh-tpm-agent.sha256").write_text(
            "74a36e384b1898693b1434220ffa51adc50846fe94f24668d4b484daa0bebb1a  ssh-tpm-agent-v0.9.0-linux-amd64.tar.gz\n")
        for name in ("apt-get", "usermod"):
            self.stub(name, "#!/bin/sh\n" + log)
        self.stub("curl", "#!/bin/sh\n" + log + "exit 1\n")
        os.makedirs(os.path.join(self.home, ".ssh"), mode=0o700)
        run = os.path.join(self.home, "run")
        env = self.terminal_env(STUB_USER="tester", XDG_RUNTIME_DIR=run, TPOT_BUILDER_SIGNING_KEY="")
        rc, out = at_terminal(["--signing-setup", "vtpm", "--principal", "alice"], env)
        self.assertEqual(rc, 0, out)
        self.assertIn("apt-get install -y keyutils", self.calls())
        self.assertIn("usermod -aG tss tester", self.calls())
        self.assertRegex(out, r"log in again.*builder\.sh --signing-setup vtpm --principal alice")
        self.assertEqual(self.setting(), [])
        self.calls_reset()
        socket = self.agent(self.key, socket=os.path.join(run, "ssh-tpm-agent.sock"))
        rc, out = at_terminal(["--signing-setup", "vtpm"], dict(env, STUB_GROUPS="tester tss"))
        self.assertEqual(rc, 0, out)
        self.assertIn("ssh-tpm-keygen -t ecdsa", "\n".join(self.calls()))
        self.assertIn("ssh-tpm-agent --install-user-units", self.calls())
        self.assertIn("systemctl --user enable --now ssh-tpm-agent.socket", self.calls())
        self.assertNotIn("curl", "\n".join(self.calls()))
        self.assertEqual(self.setting(), [f"TPOT_BUILDER_SIGNING_KEY={self.public}"])
        self.assertIn(f'alice namespaces="git,tpot-manifest" {self.public}\n', out)
        self.assertIn(f"export SSH_AUTH_SOCK={socket}", out)
        # a key of an earlier run is never made again
        self.calls_reset()
        rc, out = at_terminal(["--signing-setup", "vtpm"], dict(env, STUB_GROUPS="tester tss"))
        self.assertEqual(rc, 0, out)
        self.assertNotIn("ssh-tpm-keygen", "\n".join(self.calls()))

    def test_menu_signing_key(self):
        socket = self.agent(self.key)
        # Builder setup, Signing key, agent, the one key; Quit
        rc, out = at_terminal([], self.terminal_env(SSH_AUTH_SOCK=socket, TPOT_BUILDER_SIGNING_KEY=""),
                              answers="2\n4\n1\n1\n4\n")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.setting(), [f"TPOT_BUILDER_SIGNING_KEY={self.public}"])
        # the principal came from gh: the same without the menu asks gh again
        self.assertRegex(out, r"builder\.sh --signing-setup agent\n")


class BuilderGateTest(BuilderHarness):
    args = ("--target", "git", "-T")
    vm = "Next: test the update from the stable build in a VM before the promotion."

    def fixture(self, branch="main", services="cowrie"):
        tree = self.fresh_tree(branch=branch)
        for service in services.split():
            self.stub(f"{service}.sh", '#!/bin/sh\nexit "${STUB_SMOKE_RC:-0}"\n')
        return tree, dict(TPOT_BUILDER_ROOT=tree.root, STUB_SERVICES=services, TPOT_BUILDER_TESTS_DIR=self.bin)

    def test_gate_after_login_before_build(self):
        tree, env = self.fixture(branch="maint-26.12")
        log = Path(self.home, "ci-calls")
        rc, out = self.builder(*self.args, "-y", STUB_LOGIN_RC="1", **env)
        self.assertEqual(rc, 3, out)
        self.assertFalse(log.exists())
        rc, out = self.builder(*self.args, "-y", STUB_CI_RC="17", **env)
        self.assertEqual(rc, 4, out)
        self.assertIn("release/ci.sh --strict failed (rc 17): no testing/26.12-b1", out)
        self.assertEqual(log.read_text(), "--strict\n")
        self.assertEqual(self.builds(), [])
        self.assertNotIn(self.vm, out)
        self.assertEqual(git(tree.origin, "tag", env=tree.env).stdout, "")

    def test_untested_images_need_a_yes(self):
        tree, env = self.fixture(services="cowrie adbhoney")
        rc, out = self.builder(*self.args, **env)
        self.assertEqual(rc, 2, out)
        rc, out = at_terminal(self.args, self.terminal_env(**env), answers="\n", cwd=self.home)
        self.assertEqual(rc, 2, out)
        self.assertIn("2 images were built in this run and tested in no dev or feature build: "
                      "cowrie, adbhoney. Tag them anyway? (y/N)", out)
        self.assertEqual(git(tree.origin, "tag", env=tree.env).stdout, "")
        rc, out = self.builder(*self.args, "-y", **env)
        self.assertEqual(rc, 0, out)
        self.assertEqual(git(tree.origin, "tag", env=tree.env).stdout.strip(), "testing/26.12-b1")

    def test_stale_images_on_main_need_a_person(self):
        tree, env = self.fixture(services="cowrie adbhoney")
        rc, out = self.builder(*self.args, "-y", **env)
        self.assertEqual(rc, 0, out)
        self.calls_reset()
        args = (*self.args, "-y", "-i", "adbhoney")
        rc, out = self.builder(*args, STUB_CI_RC="1", **env)
        self.assertEqual(rc, 4, out)
        self.assertNotIn("imagetools create", "\n".join(self.calls()))
        release_tree.commit(tree, files={"docker/cowrie/dist/run.sh": "changed\n"})
        release_tree.push(tree)
        rc, out = self.builder(*args, **env)
        self.assertEqual(rc, 2, out)
        self.assertIn("changed but not chosen on main: cowrie; choose them or answer at a terminal", out)
        rc, out = at_terminal(args, self.terminal_env(**env), answers="\n", cwd=self.home)
        self.assertEqual(rc, 2, out)
        self.assertEqual(git(tree.origin, "tag", env=tree.env).stdout.strip(), "testing/26.12-b1")
        rc, out = at_terminal(args, self.terminal_env(**env), answers="y\n", cwd=self.home)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.builds(), [])
        self.assertIn("testing/26.12-b2", git(tree.origin, "tag", env=tree.env).stdout)

    def test_main_names_the_vm_test_only_after_success(self):
        _, env = self.fixture()
        rc, out = self.builder(*self.args, "-y", STUB_SMOKE_RC="1", **env)
        self.assertEqual(rc, 4, out)
        self.assertNotIn(self.vm, out)
        rc, out = at_terminal(self.args, self.terminal_env(**env), answers="y\n", cwd=self.home)
        self.assertEqual(rc, 0, out)
        self.assertIn("no stable build yet", out)
        self.assertTrue(out.rstrip().endswith(self.vm), out)

    def test_testing_needs_repo_commits_on_main(self):
        tree, env = self.fixture()
        repos = json.loads(Path(tree.root, "release/repos.json").read_text(encoding="utf-8"))
        side = self.upstream_commit(tree, "ewsposter", "side")
        repos["repos"]["ewsposter"]["ref"] = side
        release_tree.commit(tree, files={"release/repos.json": json.dumps(repos)})
        release_tree.push(tree)
        rc, out = self.builder(*self.args, "-y", **env)
        self.assertEqual(rc, 2, out)
        self.assertIn(f"ewsposter: testing needs a commit reachable from {repos['repos']['ewsposter']['main']}", out)
        self.assertEqual(self.builds(), [])
        self.assertEqual(git(tree.origin, "tag", env=tree.env).stdout, "")

    def test_smoke_tests_are_recommended_for_dev(self):
        _, env = self.fixture(branch="dev-26.12")
        rc, out = self.builder("--target", "git", **env)
        self.assertEqual(rc, 0, out)
        self.assertIn("Smoke tests are recommended for dev builds (-T).", out)
        self.assertNotIn(self.vm, out)
        self.assertFalse(Path(self.home, "ci-calls").exists())


class BuilderReleaseTest(BuilderHarness):

    def test_t_is_gone(self):
        rc, out = self.builder("-y", "-t", "26.12-x", "-i", "cowrie")
        self.assertEqual(rc, 2, out)
        self.assertIn("-t is gone: the label follows the build (see --target)", out)

    def test_push_needs_a_target(self):
        for option in ("-p", "--push-hub", "--push-ghcr"):
            with self.subTest(option=option):
                rc, out = self.builder("-y", option, "-i", "cowrie")
                self.assertEqual(rc, 2, out)
                self.assertIn("--target url", out)
                self.assertEqual(self.calls(), [])

    def test_a_local_build_is_loaded_under_its_local_name(self):
        rc, out = self.builder("-y", "-i", "cowrie")
        self.assertEqual(rc, 0, out)
        for file in ("override.yml", "override-load.yml"):
            override = self.override(file)
            self.assertRegex(override, r"image: tpot-local/cowrie:26\.12-dev\.\d{8}T\d{6}")
            self.assertIn("tags: !reset []", override)
            self.assertNotIn("map:", override)
        self.assertEqual(self.builds(), ["cowrie"])
        calls = self.calls()
        self.assertIn("image inspect tpot-local/cowrie:", "\n".join(calls))
        self.assertLess(next(i for i, c in enumerate(calls) if "override-load.yml" in c),
                        next(i for i, c in enumerate(calls) if "image inspect tpot-local/cowrie:" in c))
        self.assertNotIn("--push", "\n".join(self.calls()))
        self.assertNotIn("docker login", "\n".join(self.calls()))

    def test_the_version_comes_from_the_tree_only(self):
        tree = self.fresh_tree(version="26.12")
        rc, out = self.builder("-y", "-i", "cowrie", TPOT_BUILDER_ROOT=tree.root, TPOT_VERSION="24.04.2")
        self.assertEqual(rc, 0, out)
        self.assertIn("26.12-dev.", self.override("override-load.yml"))
        self.assertTrue(all("TPOT_VERSION=26.12-dev." in c for c in self.calls() if " build " in c))

    def refused(self, tree, reason):
        self.calls_reset()
        rc, out = self.builder("-y", "-g", "all", "--target", "git", TPOT_BUILDER_ROOT=tree.root)
        self.assertEqual(rc, 2, out)
        self.assertIn(reason, out)
        self.assertEqual(self.builds(), [])
        self.assertNotIn("imagetools", "\n".join(self.calls()))
        self.assertNotIn("docker login", "\n".join(self.calls()))

    def test_a_version_off_the_branch_builds_nothing(self):
        for version, branch in (("24.04.2", "dev-26.12"), ("26.12", "dev-27.01")):
            with self.subTest(version=version):
                self.refused(self.fresh_tree(version=version, branch=branch), "version")

    def test_git_target_needs_the_pushed_head(self):
        tree = self.fresh_tree()
        Path(tree.root, "new").touch()
        self.refused(tree, "uncommitted changes")
        release_tree.commit(tree)
        self.refused(tree, "is not origin/dev-26.12")
        git(tree.root, "checkout", "--detach", env=tree.env)
        self.refused(tree, "HEAD is detached")

    def test_named_contexts_reach_the_override(self):
        rc, out = self.builder("-y", "-i", "map")
        self.assertEqual(rc, 0, out)
        for file in ("override.yml", "override-load.yml"):
            self.assertRegex(self.override(file), r"additional_contexts:\n"
                             r"        map: https://github\.com/telekom-security/t-pot-attack-map\.git#[0-9a-f]{40}")

    def test_local_paths_are_relative_to_the_caller_and_survive_compose_interpolation(self):
        tree = self.fresh_tree()
        for name in ("map #1's $dir", "ews"):
            Path(self.home, name).symlink_to(tree.root)
        rc, out = self.builder("--target=local", "-i", "map,ewsposter", "--compose-local",
                               "--local-repo", "map=map #1's $dir", "--local-repo=ewsposter=ews",
                               TPOT_BUILDER_ROOT=tree.root)
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.plan()["compose_local"])
        self.assertIn("map #1''s $$dir'", self.override())
        self.assertIn(self.home + "/ews", self.override("override-load.yml"))

    def test_python3_is_required(self):
        self.stub("python3", "#!/bin/sh\necho 'Python 3.8.1'\n")
        rc, out = self.builder("-y", "-i", "cowrie")
        self.assertEqual(rc, 3, out)
        self.assertIn("3.9", out)
        self.assertEqual(self.calls(), [])

    def test_selection_never_expands_files_of_the_caller(self):
        Path(self.home, "cowrie").touch()
        Path(self.home, "nsm").touch()
        for option, value in (("-i", "cow*"), ("-g", "ns?")):
            with self.subTest(option=option):
                rc, out = self.builder(option, value)
                self.assertEqual(rc, 2, out)
                self.assertEqual(self.builds(), [])

    def test_service_names_are_not_image_names(self):
        tree = self.fresh_tree()
        path = Path(tree.root).parent / "compose.json"
        compose = json.loads(path.read_bytes())
        compose["services"]["cowrie"]["image"] = "owner/ssh-server:old"
        path.write_text(json.dumps(compose), encoding="utf-8")
        self.stub("cowrie.sh", '#!/bin/sh\necho "test $*" >> "$HOME/calls"\n')
        rc, out = self.push("-p", "--push-ghcr", "-T", TPOT_BUILDER_ROOT=tree.root,
                            TPOT_BUILDER_TESTS_DIR=self.bin)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.builds(), ["cowrie"])
        label = self.plan()["label"]
        self.assertIn(f"  cowrie:\n    image: ghcr.io/telekom-security/ssh-server:{label}", self.override())
        self.assertIn(f"test --image tpot-local/ssh-server:{label}", self.calls())
        self.assertEqual(self.plan()["registries"], ["ghcr.io/telekom-security"])
        self.assertTrue(Path(self.home, "registry/ghcr.io/telekom-security", f"ssh-server:{label}").is_file())
        manifest = Path(self.log, "manifest.json")
        self.assertTrue(manifest.is_file())
        self.assertEqual(list(json.loads(manifest.read_bytes())["images"]), ["ssh-server"])

    def test_adopted_images_are_not_built_loaded_or_tested(self):
        tree = self.fresh_tree()
        env = dict(TPOT_BUILDER_ROOT=tree.root, STUB_SERVICES="cowrie adbhoney", TPOT_BUILDER_TESTS_DIR=self.bin)
        rc, out = self.builder("--target", "git", **env)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.plan()["label"], "26.12-b1")
        self.stub("cowrie.sh", '#!/bin/sh\necho "test $*" >> "$HOME/calls"\n')
        self.calls_reset()
        rc, out = self.builder("--target", "git", "-i", "cowrie", "-T", **env)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.plan()["build_images"], [])
        self.assertFalse(any(" build " in c or c.startswith("test ") for c in self.calls()), self.calls())
        self.assertIn("docker login", "\n".join(self.calls()))
        self.assertIn("imagetools create -t docker.io/dtagdevsec/cowrie:26.12-b2", "\n".join(self.calls()))
        self.assertEqual(git(tree.origin, "tag", env=tree.env).stdout.splitlines(), ["dev/26.12-b1", "dev/26.12-b2"])
        rc, out = self.builder("-i", "cowrie", "-T", "--rebuild", **env)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.builds(), ["cowrie"])
        self.assertNotIn("adbhoney", self.override("override-load.yml"))
        self.assertIn("test --image tpot-local/cowrie:", "\n".join(self.calls()))

    def test_a_failed_smoke_test_leaves_no_tag(self):
        tree = self.fresh_tree()
        self.stub("cowrie.sh", '#!/bin/sh\n[ "$STUB_TEST_FAIL" != cowrie ]\n')
        manifest = Path(self.log, "manifest.json")
        manifest.parent.mkdir()
        manifest.write_text("old")
        rc, out = self.builder("-y", "-g", "all", "--target", "git", "-T", TPOT_BUILDER_ROOT=tree.root,
                               STUB_SERVICES="cowrie", TPOT_BUILDER_TESTS_DIR=self.bin, STUB_TEST_FAIL="cowrie")
        self.assertEqual(rc, 4, out)
        self.assertEqual(git(tree.origin, "tag", env=tree.env).stdout, "")
        self.assertFalse(manifest.exists())
        self.assertNotIn("Pushed:", out)
        self.assertNotIn("pushed to", out)

    def test_a_git_run_tags_the_commit(self):
        tree = self.fresh_tree()
        rc, out = self.builder("-y", "-g", "all", "--target", "git", TPOT_BUILDER_ROOT=tree.root,
                               STUB_SERVICES="cowrie")
        self.assertEqual(rc, 0, out)
        self.assertEqual(git(tree.origin, "tag", env=tree.env).stdout.splitlines(), ["dev/26.12-b1"])
        with patch.dict(os.environ, tree.env, clear=True):
            self.assertTrue(release_sign.verify_tag(tree.root, "dev/26.12-b1"))

    def test_push_uses_compose_print_and_bake_per_selected_service(self):
        rc, out = self.push("-n", "-j", "2", STUB_SERVICES="cowrie adbhoney", TPOT_BUILDER_LOG_DIR="build logs")
        self.assertEqual(rc, 0, out)
        printed = [c for c in self.calls() if " build --print " in c]
        self.assertEqual(len(printed), 1, self.calls())
        self.assertIn(f"--env-file {self.test_envfile} -f {self.test_compose}", printed[0])
        self.assertEqual(set(printed[0].split(" | ")[0].split("--print ")[1].split()), {"cowrie", "adbhoney"})
        pushes = [c for c in self.calls() if " --push " in c]
        self.assertEqual(len(pushes), 2)
        for call in pushes:
            self.assertIn("docker buildx bake --builder mybuilder", call)
            self.assertIn("--no-cache", call)
            self.assertIn("--metadata-file /", call)
        self.assertEqual(sorted(self.builds()), ["adbhoney", "cowrie"])
        self.assertNotIn("imagetools create", "\n".join(self.calls()))
        self.assertTrue(Path(self.home, "build logs/manifest.json").is_file())

    def test_missing_print_or_metadata_support_stops_before_push(self):
        for stub, option in (("STUB_NO_PRINT", "--print"), ("STUB_NO_METADATA", "--metadata-file")):
            with self.subTest(option=option):
                self.calls_reset()
                rc, out = self.push(**{stub: "1"})
                self.assertEqual(rc, 3, out)
                self.assertIn(option, out)
                self.assertNotIn(" --push ", "\n".join(self.calls()))
                self.assertFalse(Path(self.home, "m.json.sig").exists())

    def test_a_new_run_never_signs_with_old_metadata(self):
        rc, out = self.push()
        self.assertEqual(rc, 0, out)
        signature = Path(self.home, "m.json.sig")
        signature.unlink()
        rc, out = self.push(STUB_SKIP_METADATA="cowrie")
        self.assertEqual(rc, 1, out)
        self.assertIn("metadata", out)
        self.assertFalse(signature.exists())
        self.assertFalse(Path(self.log, "manifest.json").exists())

    def test_the_summary_names_the_published_label_after_a_collision(self):
        tree = self.fresh_tree()
        other = self.fresh_tree()
        image = {"image": "cowrie", "built_in": "26.12-b1", "platforms": ["linux/amd64", "linux/arm64"],
                 "source_hash": "sha256:" + "a" * 64, "digest": "sha256:" + "c" * 64}
        manifest = release_tree.manifest_for(other, "26.12", 1, "dev", {"cowrie": image})
        release_tree.tag(other, "dev/26.12-b1", manifest, self.key)
        self.stub("cowrie.sh", '#!/bin/sh\ngit -C "$OTHER" push "$ORIGIN" refs/tags/dev/26.12-b1\n')
        rc, out = self.builder("--target", "git", "-T", TPOT_BUILDER_ROOT=tree.root, STUB_SERVICES="cowrie",
                               TPOT_BUILDER_TESTS_DIR=self.bin, OTHER=other.root, ORIGIN=tree.origin)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.plan()["label"], "26.12-b2")
        self.assertIn("Version 26.12-b2,", out)

    def test_compose_local_is_ignored_by_git(self):
        self.assertIn("compose.local.yml", (release_tree.ROOT / ".gitignore").read_text().split())

    def test_bad_compose_clears_stale_plan_but_keeps_other_files(self):
        self.state.mkdir(parents=True)
        for name in ("plan.json", "compose.json", "other.json"):
            (self.state / name).write_text("old")
        Path(self.log, "override-mine.yml").touch()
        rc, out = self.push(STUB_COMPOSE_JSON=str(self.state / "absent"))
        self.assertEqual(rc, 3, out)
        self.assertIn("compose", out)
        self.assertFalse((self.state / "plan.json").exists())
        self.assertEqual((self.state / "other.json").read_text(), "old")
        self.assertTrue(Path(self.log, "override-mine.yml").exists())
        self.assertNotIn("docker login", "\n".join(self.calls()))
        self.assertEqual(self.builds(), [])

    def test_unsafe_or_unclearable_state_stops_the_run(self):
        target = Path(self.home, "other")
        target.mkdir()
        (target / "plan.json").write_text("mine")
        self.state.parent.mkdir()
        self.state.symlink_to(target)
        rc, out = self.builder("-i", "cowrie")
        self.assertEqual(rc, 3, out)
        self.assertEqual((target / "plan.json").read_text(), "mine")
        self.state.unlink()
        self.state.mkdir()
        (self.state / "plan.json").mkdir()
        rc, out = self.builder("-i", "cowrie")
        self.assertEqual(rc, 3, out)
        self.assertIn("plan.json", out)
        self.assertEqual(self.builds(), [])
