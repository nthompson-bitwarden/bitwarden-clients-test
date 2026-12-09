"""Run with python3 -m unittest discover -s e2e/Server/tests -v; no Docker required."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import configure
import server


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="e2e server tests ")
        self.addCleanup(self.temporary.cleanup)
        self.state = Path(self.temporary.name) / "state"
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.lifecycle = server.Server(Path(server.__file__).parent, self.state, "isolated-test")

    def configure(self):
        configure.configure(self.state)

    def test_fresh_configuration_is_private_and_only_writes_candidate_manifest(self):
        self.configure()
        self.assertFalse(self.lifecycle.manifest.exists())
        self.assertTrue(self.lifecycle.candidate.exists())
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)
        for name in ["settings.json", "lite.env", "server.env", "flags.env", "compose.env", "test-environment.pending.json"]:
            self.assertEqual((self.state / name).stat().st_mode & 0o777, 0o600)
        self.assertIn("globalSettings__dataProtection__directory='/etc/bitwarden/data-protection'",
                      (self.state / "server.env").read_text())
        self.assertIn("globalSettings__postgreSql__connectionString=",
                      (self.state / "server.env").read_text())
        self.assertIn("BW_DB_PROVIDER='postgresql'", (self.state / "lite.env").read_text())
        self.assertIn("BW_INSTALLATION_ID=", (self.state / "lite.env").read_text())
        self.assertNotIn("globalSettings__installation__id", (self.state / "lite.env").read_text())
        self.assertIn(
            "globalSettings__fido2__origins__6='chrome-extension://ndcjdkoblkmjmnapkmbolgcmphehfkao/'",
            (self.state / "lite.env").read_text(),
        )

    def test_repeated_configuration_preserves_credentials(self):
        self.configure()
        settings = (self.state / "settings.json").read_bytes()
        os.environ["E2E_SERVER_PORT"] = "29999"
        configure.configure(self.state)
        self.assertEqual((self.state / "settings.json").read_bytes(), settings)

    def test_feature_flags_env_is_written_and_validated(self):
        os.environ["E2E_FEATURE_FLAGS"] = '{"autofill-v2": true, "flag-off": false, "retries": 3}'
        self.configure()
        flags = (self.state / "flags.env").read_text()
        self.assertEqual(
            flags,
            "Features__FlagValues__autofill-v2=true\n"
            "Features__FlagValues__flag-off=false\n"
            "Features__FlagValues__retries=3\n",
        )
        os.environ["E2E_FEATURE_FLAGS"] = "[]"
        with self.assertRaises(ValueError):
            self.configure()
        os.environ["E2E_FEATURE_FLAGS"] = "{bad json"
        with self.assertRaises(ValueError):
            self.configure()

    def test_remote_feature_flags_used_when_flags_blank_and_overridden_when_provided(self):
        os.environ["E2E_FEATURE_FLAGS_URL"] = "https://vault.bitwarden.com/api/config"
        with patch.object(configure, "fetch_remote_feature_flags",
                          return_value={"remote-a": True, "remote-b": 5}) as fetch, \
                redirect_stdout(io.StringIO()):
            self.configure()
        fetch.assert_called_once_with("https://vault.bitwarden.com/api/config")
        self.assertEqual(
            (self.state / "flags.env").read_text(),
            "Features__FlagValues__remote-a=true\n"
            "Features__FlagValues__remote-b=5\n",
        )

        os.environ["E2E_FEATURE_FLAGS"] = "{}"
        with patch.object(configure, "fetch_remote_feature_flags") as fetch:
            self.configure()
        fetch.assert_not_called()
        self.assertEqual((self.state / "flags.env").read_text(), "")

    def test_persisted_configuration_is_validated(self):
        self.configure()
        settings_path = self.state / "settings.json"
        settings = json.loads(settings_path.read_text())
        settings["E2E_MAIL_PORT"] = settings["E2E_SERVER_PORT"]
        settings_path.write_text(json.dumps(settings))
        with self.assertRaises(ValueError):
            configure.configure(self.state)

    def test_fresh_invalid_ports_do_not_persist_settings(self):
        os.environ["E2E_SERVER_PORT"] = "99999"
        with self.assertRaises(ValueError):
            configure.configure(self.state)
        self.assertFalse((self.state / "settings.json").exists())

    def test_lock_rejects_second_owner_and_is_released_after_failure(self):
        with self.assertRaisesRegex(RuntimeError, "test failure"):
            with server.installation_lock(self.state):
                with self.assertRaises(server.StartupError):
                    with server.installation_lock(self.state):
                        self.fail("Second owner acquired lock")
                raise RuntimeError("test failure")
        with server.installation_lock(self.state):
            pass

    def test_missing_prerequisite_does_not_create_state(self):
        os.environ["E2E_STATE_DIR"] = str(self.state)
        with patch.object(server.shutil, "which", return_value=None), redirect_stderr(io.StringIO()) as output:
            self.assertEqual(server.main(["up"]), 1)
        self.assertIn("Missing prerequisite: docker", output.getvalue())
        self.assertFalse(self.state.exists())

    def test_daemon_failure_is_actionable_and_does_not_expose_output(self):
        error = subprocess.CalledProcessError(1, ["docker"], stderr="private daemon details")
        with patch.object(server.shutil, "which", return_value="/test/tool"), \
                patch.object(server, "run", side_effect=[subprocess.CompletedProcess([], 0, stdout="Docker Compose version v5.3.1"), error]):
            with self.assertRaisesRegex(server.StartupError, "Start Docker Desktop") as failure:
                server.preflight("up")
        self.assertNotIn("private daemon details", str(failure.exception))

    def test_old_compose_is_rejected(self):
        with patch.object(server.shutil, "which", return_value="/test/tool"), \
                patch.object(server, "run", return_value=subprocess.CompletedProcess([], 0, stdout="Docker Compose version v1.29.2")):
            with self.assertRaisesRegex(server.StartupError, "Compose v2"):
                server.preflight("up")

    def test_completed_source_is_validated_and_never_reset(self):
        source = self.state / "server"
        self.create_source(source)
        with patch.object(server, "run", return_value=subprocess.CompletedProcess([], 0, stdout="test-revision\n")) as run:
            with redirect_stdout(io.StringIO()):
                server.prepare_source(self.state)
        self.assertEqual(run.call_args.args[0][-2:], ["rev-parse", "HEAD"])
        self.assertEqual(run.call_count, 1)
        self.assertEqual((self.state / "server-revision.txt").read_text(), "test-revision\n")

    def create_source(self, source):
        (source / ".git").mkdir(parents=True)
        for name in server.REQUIRED_SOURCE_FILES:
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()

    def test_interrupted_staging_does_not_block_new_source_checkout(self):
        self.state.mkdir()
        old_staging = self.state / ".server-clone-interrupted"
        old_staging.mkdir()
        (old_staging / "user-marker").touch()
        def git(arguments, **kwargs):
            if arguments[1] == "init":
                self.create_source(Path(arguments[-1]))
            return subprocess.CompletedProcess(arguments, 0, stdout="test-revision\n")
        with patch.object(server, "run", side_effect=git), redirect_stdout(io.StringIO()):
            server.prepare_source(self.state)
        self.assertTrue((self.state / "server/util/SeederApi/SeederApi.csproj").exists())
        self.assertTrue((old_staging / "user-marker").exists())

    def test_failed_clone_removes_only_its_own_staging_directory(self):
        self.state.mkdir()
        marker = self.state / "unrelated"
        marker.touch()
        with patch.object(server, "run", side_effect=subprocess.CalledProcessError(1, ["git"])):
            with self.assertRaises(subprocess.CalledProcessError):
                server.prepare_source(self.state)
        self.assertEqual(list(self.state.iterdir()), [marker])

    def test_incomplete_existing_checkout_is_preserved(self):
        source = self.state / "server"
        source.mkdir(parents=True)
        marker = source / "local-edits"
        marker.write_text("preserve")
        with self.assertRaises(server.StartupError):
            server.prepare_source(self.state)
        self.assertEqual(marker.read_text(), "preserve")

    def test_manifest_is_published_only_after_verification(self):
        self.configure()
        with patch.object(server, "configure"), patch.object(server, "prepare_source"), \
                patch.object(self.lifecycle, "compose") as compose, \
                patch.object(self.lifecycle, "build_images"), \
                patch.object(self.lifecycle, "wait_for_migrations") as wait_for_migrations:
            def verify(candidate):
                self.assertEqual(candidate, self.lifecycle.candidate)
                self.assertFalse(self.lifecycle.manifest.exists())
            with patch.object(server, "verify", side_effect=verify), redirect_stdout(io.StringIO()):
                self.lifecycle.up()
        self.assertTrue(self.lifecycle.manifest.exists())
        self.assertFalse(self.lifecycle.candidate.exists())
        self.assertEqual(compose.call_count, 3)
        self.assertEqual(wait_for_migrations.call_count, 1)

    def test_skip_build_skips_prepare_source_and_build_images(self):
        os.environ["E2E_SKIP_BUILD"] = "1"
        self.configure()
        with patch.object(server, "configure"), \
                patch.object(server, "prepare_source") as prepare_source, \
                patch.object(self.lifecycle, "compose") as compose, \
                patch.object(self.lifecycle, "build_images") as build_images, \
                patch.object(self.lifecycle, "wait_for_migrations"), \
                patch.object(server, "verify"), redirect_stdout(io.StringIO()):
            self.lifecycle.up()
        prepare_source.assert_not_called()
        build_images.assert_not_called()
        self.assertEqual(compose.call_count, 3)

    def test_wait_for_migrations_waits_for_two_matching_positive_counts(self):
        responses = [
            subprocess.CalledProcessError(1, ["docker"]),
            subprocess.CompletedProcess([], 0, stdout="0\n"),
            subprocess.CompletedProcess([], 0, stdout="42\n"),
            subprocess.CompletedProcess([], 0, stdout="42\n"),
        ]
        with patch.object(self.lifecycle, "compose", side_effect=responses) as compose, \
                patch.object(server.time, "sleep"), redirect_stdout(io.StringIO()):
            self.lifecycle.wait_for_migrations(timeout=30)
        self.assertEqual(compose.call_count, 4)

    def test_failed_build_health_or_verification_cannot_publish_readiness(self):
        for stage in ["source", "config", "build", "lite_health", "migrations", "seeder_health", "verification"]:
            with self.subTest(stage=stage):
                self.configure()
                self.lifecycle.manifest.write_text("stale manifest")
                fail = RuntimeError("private failure details")
                compose_results = [None, None, None]
                if stage in ["config", "lite_health", "seeder_health"]:
                    compose_results[["config", "lite_health", "seeder_health"].index(stage)] = fail
                with patch.object(server, "configure"), \
                        patch.object(server, "prepare_source", side_effect=fail if stage == "source" else None), \
                        patch.object(self.lifecycle, "compose", side_effect=compose_results), \
                        patch.object(self.lifecycle, "build_images", side_effect=fail if stage == "build" else None), \
                        patch.object(self.lifecycle, "wait_for_migrations", side_effect=fail if stage == "migrations" else None), \
                        patch.object(server, "verify", side_effect=fail if stage == "verification" else None), \
                        redirect_stdout(io.StringIO()):
                    with self.assertRaises(RuntimeError):
                        self.lifecycle.up()
                self.assertFalse(self.lifecycle.manifest.exists())
                self.assertFalse(self.lifecycle.candidate.exists())

    def test_reset_removes_readiness_but_down_preserves_settings(self):
        self.configure()
        self.lifecycle.manifest.write_text("test manifest")
        with patch.object(self.lifecycle, "compose") as compose:
            self.lifecycle.execute("down", [])
            self.assertTrue(self.lifecycle.manifest.exists())
            self.lifecycle.execute("reset", [])
        self.assertTrue((self.state / "settings.json").exists())
        self.assertFalse(self.lifecycle.manifest.exists())
        self.assertEqual(compose.call_args.args, ("down", "--volumes", "--remove-orphans"))

    def test_builds_at_most_two_images_at_once_and_skips_profiled_cli(self):
        model = {"services": {"admin": {"build": {}}, "api": {"build": {}},
                              "identity": {"build": {}}, "bitwarden": {"image": "test"},
                              "seeder-cli": {"build": {}, "profiles": ["tools"]}}}
        with patch.object(self.lifecycle, "compose", return_value=subprocess.CompletedProcess([], 0, stdout=json.dumps(model))) as compose:
            self.lifecycle.build_images()
        calls = [call.args for call in compose.call_args_list]
        self.assertEqual(calls, [("config", "--format", "json"), ("build", "admin", "api"), ("build", "identity")])

    def test_isolated_state_and_project_are_passed_to_compose(self):
        with patch.object(server, "run") as run:
            self.lifecycle.compose("ps", "--all")
        arguments = run.call_args.args[0]
        self.assertEqual(arguments[arguments.index("--project-name") + 1], "isolated-test")
        self.assertEqual(run.call_args.kwargs["env"]["E2E_STATE_DIR"], str(self.state))


if __name__ == "__main__":
    unittest.main()
