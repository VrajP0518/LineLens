"""Exercise release checks without requiring Windows Installer in the unit suite."""
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import verify_tauri_resources as resources


class TauriResourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.release = Path(temp.name) / "release"
        self.release.mkdir()
        self.output = io.StringIO()
        output = redirect_stdout(self.output)
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def populate(self, app, prefix="runtime"):
        app.mkdir(exist_ok=True, parents=True)
        (app / "linelens-sports.exe").touch()
        runtime = app / prefix
        for file in resources.REQUIRED_FILES:
            path = runtime / file
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        (runtime / "src/shared/version.py").write_text(f'APP_VERSION = "{resources.EXPECTED_APP_VERSION}"', encoding="utf-8")
        return runtime

    def installer(self):
        msi = self.release / "bundle/msi/LineLens Sports.msi"
        msi.parent.mkdir(parents=True)
        msi.touch()
        return msi

    def test_release_directory_for_native_and_explicit_windows_target(self):
        target = self.release.parent
        self.assertEqual(resources.release_for_target(target), self.release)
        self.release = target / "x86_64-pc-windows-msvc/release"
        self.installer()
        self.assertEqual(resources.release_for_target(target), self.release)
        self.release = target / "release"
        self.installer()
        with self.assertRaisesRegex(ValueError, "Multiple release"):
            resources.release_for_target(target)

    def test_msi_can_pass_without_staged_resources(self):
        installer = self.installer()

        def extract(command, **kwargs):
            self.assertEqual(command[1:3], ["/a", str(installer.resolve())])
            image = Path(command[-1].removeprefix("TARGETDIR="))
            self.populate(image / "Program Files/LineLens Sports")

        with patch.object(resources.subprocess, "run", side_effect=extract) as run:
            self.assertEqual(resources.verify_release(self.release, True), 0)
            run.assert_called_once()

    def test_ci_rejects_missing_msi_even_with_complete_stage(self):
        self.populate(self.release)
        self.assertEqual(resources.verify_release(self.release, False), 0)
        self.assertEqual(resources.verify_release(self.release, True), 1)

    def test_new_build_does_not_automatically_check_old_installers(self):
        old = self.installer()
        current = old.with_name(f"LineLens Sports_{resources.EXPECTED_VERSION}_x64_en-US.msi")
        current.touch()
        with patch.object(resources, "verify_msi", return_value=0) as verify:
            self.assertEqual(resources.verify_release(self.release, True), 0)
            verify.assert_called_once_with(current)

    def test_broken_msi_cannot_fall_back_to_stage(self):
        self.populate(self.release)
        self.installer()
        with patch.object(resources.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "msiexec")):
            self.assertEqual(resources.verify_release(self.release, False), 1)
        with patch.object(resources.subprocess, "run"):
            self.assertEqual(resources.verify_release(self.release, True), 1)

    def test_image_checks_the_installed_layout_and_required_files(self):
        app = self.release / "LineLens Sports"
        runtime = self.populate(app, "resources/runtime")
        self.assertEqual(resources.verify_image(self.release), 0)
        (runtime / "scripts/refresh_nfl_current.py").unlink()
        self.assertEqual(resources.verify_image(self.release), 1)
        self.assertIn("scripts/refresh_nfl_current.py", self.output.getvalue())

    def test_rejects_unreachable_resources_env_and_wrong_version(self):
        app = self.release / "LineLens Sports"
        self.populate(app, "other/runtime")
        self.assertEqual(resources.verify_image(self.release), 1)
        runtime = self.populate(app)
        (app / ".env").touch()
        self.assertEqual(resources.verify_image(self.release), 1)
        (app / ".env").unlink()
        (runtime / "src/shared/version.py").write_text('APP_VERSION = "old"', encoding="utf-8")
        self.assertEqual(resources.verify_image(self.release), 1)
