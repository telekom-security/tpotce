"""Exercise the builder's release planning against private Git origins and a Docker stub."""

from __future__ import annotations

import json
from pathlib import Path

from tpotctl.release_git import git
from tpotctl.tests import release_tree
from tpotctl.tests.test_scripts_builder import BuilderHarness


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
        for name in ("map #1's $dir", "ews"):
            Path(self.home, name).symlink_to(self.tree.root)
        rc, out = self.builder("--target=local", "-i", "map,ewsposter", "--compose-local",
                               "--local-repo", "map=map #1's $dir", "--local-repo=ewsposter=ews")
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

    def test_adopted_images_are_not_built_loaded_or_tested(self):
        tree = self.fresh_tree()
        env = dict(TPOT_BUILDER_ROOT=tree.root, STUB_SERVICES="cowrie adbhoney", TPOT_BUILDER_TESTS_DIR=self.bin)
        rc, out = self.builder("--target", "git", **env)
        self.assertEqual(rc, 0, out)
        plan = self.plan()
        self.assertEqual(plan["label"], "26.12-b1")
        images = {name: {"image": name, "platforms": plan["platforms"], "source_hash": image["source_hash"],
                         "digest": "sha256:" + "a" * 64, "built_in": plan["label"]}
                  for name, image in plan["images"].items()}
        manifest = release_tree.manifest_for(tree, "26.12", 1, "dev", images)
        manifest["repos"] = plan["repos"]
        release_tree.tag(tree, "dev/26.12-b1", manifest, self.key)
        self.stub("cowrie.sh", '#!/bin/sh\necho "test $*" >> "$HOME/calls"\n')
        self.calls_reset()
        rc, out = self.builder("-i", "cowrie", "-T", **env)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.plan()["build_images"], [])
        self.assertFalse(any(" build " in c or c.startswith("test ") for c in self.calls()), self.calls())
        rc, out = self.builder("-i", "cowrie", "-T", "--rebuild", **env)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.builds(), ["cowrie"])
        self.assertNotIn("adbhoney", self.override("override-load.yml"))
        self.assertIn("test --image tpot-local/cowrie:", "\n".join(self.calls()))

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
