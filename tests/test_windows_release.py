import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.windows_release import ROOT, build_manifest, release_tag, release_version, stamp_version
from unittest.mock import patch


class WindowsReleaseTests(unittest.TestCase):
    def test_only_deliberate_pushes_publish(self):
        self.assertEqual(release_tag("push", "refs/heads/main", "V7.0"), "V7.0")
        self.assertEqual(release_tag("push", "refs/tags/v7.1.2", "other"), "v7.1.2")
        self.assertEqual(release_tag("push", "refs/heads/main", "V7.1 fixes"), "")
        self.assertEqual(release_tag("push", "refs/heads/test", "V7.1"), "")
        self.assertEqual(release_tag("workflow_dispatch", "refs/heads/main", "V7.1"), "")
        self.assertEqual(release_version("V7.10"), "7.10.0")
        self.assertEqual(release_version("v7.1.1"), "7.1.1")
        with self.assertRaises(ValueError):
            release_tag("push", "refs/tags/v7.1-beta", "")

    def test_followup_release_stamps_the_checkout(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ["package.json", "package-lock.json", "src-tauri/tauri.conf.json",
                         "src-tauri/Cargo.toml", "src-tauri/Cargo.lock", "src/shared/version.py",
                         "app.js", "index.html", "data/app_metadata.js", "data/app_metadata.json"]:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, root / name)
            for version, display in [("7.1.0", "v7.1"), ("7.1.2", "v7.1.2")]:
                stamp_version(root, version)
                for name in ("package.json", "package-lock.json", "src-tauri/tauri.conf.json"):
                    self.assertEqual(json.loads((root / name).read_text(encoding="utf8"))["version"], version)
                for name in ("app.js", "src/shared/version.py", "data/app_metadata.js", "index.html"):
                    self.assertIn(display, (root / name).read_text(encoding="utf8"))
                self.assertIn('name = "linelens-sports"\nversion = "' + version + '"',
                              (root / "src-tauri/Cargo.lock").read_text(encoding="utf8"))

    def test_manifest_requires_both_signatures_and_preserves_installer_type(self):
        config = {"version": "7.1.0", "plugins": {"updater": {"pubkey": "test"}}}
        with tempfile.TemporaryDirectory() as folder:
            bundle = Path(folder)
            for kind, suffix in (("msi", ".msi"), ("nsis", ".exe")):
                (bundle / kind).mkdir()
                (bundle / kind / ("LineLens_7.1.0_x64" + suffix)).touch()
            with self.assertRaises(FileNotFoundError):
                build_manifest(bundle, "V7.1", config)
            with self.assertRaises(ValueError):
                build_manifest(bundle, "V7.2", config)
            with patch("scripts.windows_release.checked_signature", return_value="signed") as check:
                feed = build_manifest(bundle, "V7.1", config)
                self.assertEqual(check.call_count, 2)
            for kind, suffix in (("msi", ".msi"), ("nsis", ".exe")):
                target = feed["platforms"]["windows-x86_64-" + kind]
                self.assertTrue(target["url"].endswith("/V7.1/LineLens_7.1.0_x64" + suffix))
                self.assertEqual(target["signature"], "signed")
