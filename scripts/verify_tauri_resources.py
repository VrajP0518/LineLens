"""Verify that a Tauri release contains the runtime refresh payload.

Windows CI checks the administrative image of each built MSI. A local build
without an installer can also check the runtime staged next to the executable.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TARGET_DIR = Path(os.environ.get("CARGO_TARGET_DIR") or ROOT / "src-tauri" / "target")
EXPECTED_VERSION = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
EXPECTED_APP_VERSION = "v" + EXPECTED_VERSION.removesuffix(".0")

REQUIRED_FILES = [
    "scripts/bootstrap_env.py",
    "scripts/startup_orchestrator.py",
    "scripts/refresh_data.py",
    "scripts/refresh_nfl_current.py",
    "scripts/score_model_predictions.py",
    "scripts/refresh_pending_results.py",
    "scripts/live_scores.py",
    "scripts/odds_snapshots.py",
    "scripts/refresh_mlb_player_games.py",
    "scripts/refresh_wnba_availability.py",
    "scripts/refresh_player_props_pipeline.py",
    "scripts/score_prop_predictions.py",
    "scripts/update_models.py",
    "scripts/build_model_bundle.py",
    "scripts/build_shared_data_bundle.py",
    "scripts/restore_shared_data_bundle.py",
    "scripts/model_drift_report.py",
    "src/shared/version.py",
    "src/shared/timezones.py",
    "src/nfl/pregame_policy.py",
    "src/mlb/feature_builder_mlb.py",
    "src/wnba/feature_builder_wnba.py",
    "models/mlb_moneyline_model.joblib",
    "models/wnba_moneyline_model.joblib",
    "data/predictions/mlb_predictions.json",
    "data/predictions/nfl_current.json",
    "data/predictions/wnba_predictions.json",
    "data/live/live_heartbeat.json",
    "data/odds/odds_snapshots.json",
    "data/processed/mlb/moneyline_dataset.parquet",
    "requirements.txt",
]


def find_runtime(app_dir: Path) -> Path | None:
    # Match the Windows resource lookup in bundled_source_root in lib.rs.
    for candidate in (app_dir, app_dir / "runtime", app_dir / "resources",
                      app_dir / "resources" / "runtime"):
        if (candidate / "scripts" / "refresh_data.py").is_file():
            return candidate
    return None


def verify_app(app_dir: Path) -> int:
    runtime = find_runtime(app_dir)
    if runtime is None:
        print(f"FAIL: no runtime with scripts/refresh_data.py beside the app in {app_dir}")
        return 1

    missing = [path for path in REQUIRED_FILES if not (runtime / path).is_file()]
    if missing:
        print(f"FAIL: Tauri runtime is missing {len(missing)} required files:")
        for path in missing:
            print(f" - {path}")
        return 1

    env_files = [path for path in app_dir.rglob(".env") if path.is_file()]
    if env_files:
        print("FAIL: Tauri runtime must not bundle a .env file or API key.")
        return 1

    version_file = runtime / "src" / "shared" / "version.py"
    version_text = version_file.read_text(encoding="utf-8")
    if f'APP_VERSION = "{EXPECTED_APP_VERSION}"' not in version_text:
        print(f"FAIL: bundled Python version metadata is not {EXPECTED_APP_VERSION}.")
        return 1

    for config_path in (ROOT / "package.json", ROOT / "src-tauri" / "tauri.conf.json"):
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            print(f"FAIL: unable to read {config_path.relative_to(ROOT)}: {error}")
            return 1
        if str(config.get("version", "")) != EXPECTED_VERSION:
            print(f"FAIL: {config_path.relative_to(ROOT)} is not version {EXPECTED_VERSION}.")
            return 1

    print(f"PASS: Tauri runtime resources verified at {runtime}")
    print(f"PASS: {len(REQUIRED_FILES)} refresh, model, data, and dependency files are bundled")
    print("PASS: no .env file is bundled")
    print(f"PASS: packaged runtime version is {EXPECTED_APP_VERSION}")
    return 0


def verify_image(image: Path) -> int:
    apps = [path for path in image.rglob("*.exe")
            if path.stem.lower() in {"linelens-sports", "linelens sports"}]
    if len(apps) != 1:
        print(f"FAIL: expected one LineLens executable in the MSI image, found {len(apps)}.")
        return 1
    return verify_app(apps[0].parent)


def verify_msi(installer: Path) -> int:
    print(f"Checking installer: {installer}")
    with tempfile.TemporaryDirectory(prefix="ll-msi-") as folder:
        image = Path(folder) / "image"
        image.mkdir()
        # /a creates an administrative image without installing or launching the app.
        try:
            subprocess.run(
                ["msiexec.exe", "/a", str(installer.resolve()), "/qn", "/norestart",
                 f"TARGETDIR={image.resolve()}"],
                check=True, timeout=300,
            )
        except (OSError, subprocess.SubprocessError) as error:
            print(f"FAIL: could not extract {installer.name}: {error}")
            return 1
        return verify_image(image)


def verify_release(release: Path, require_msi: bool) -> int:
    installers = sorted((release / "bundle" / "msi").glob("*.msi"))
    # Local Cargo output can contain older releases alongside the current build.
    current = [path for path in installers if f"_{EXPECTED_VERSION}_" in path.name]
    if current:
        installers = current
    if installers:
        for installer in installers:
            if verify_msi(installer):
                return 1
        return 0
    if require_msi:
        print(f"FAIL: no Windows installer found in {release / 'bundle' / 'msi'}.")
        return 1
    if not (release / "linelens-sports.exe").is_file():
        print(f"FAIL: no built LineLens executable or MSI in {release}. "
              "Run npm run tauri:build first or pass --release-dir for a custom build.")
        return 1
    return verify_app(release)


def release_for_target(target: Path) -> Path:
    # Cargo puts explicit target builds one level deeper than native builds.
    releases = [target / "release", *target.glob("*/release")]
    with_msi = [path for path in releases if any(path.glob("bundle/msi/*.msi"))]
    if len(with_msi) > 1:
        raise ValueError("Multiple release directories contain installers. Specify --release-dir.")
    return with_msi[0] if with_msi else target / "release"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-dir", type=Path)
    parser.add_argument("--require-msi", action="store_true", help="Reject a staging-only build")
    args = parser.parse_args()
    try:
        release = (args.release_dir or release_for_target(TARGET_DIR)).resolve()
    except ValueError as error:
        parser.error(str(error))
    result = verify_release(release, args.require_msi)
    if not result and args.require_msi and os.environ.get("GITHUB_OUTPUT"):
        # Use the same verified bundle for checksums, artifacts and tagged releases.
        bundle = release / "bundle"
        if bundle.is_relative_to(ROOT):
            bundle = bundle.relative_to(ROOT)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"bundle_dir={bundle.as_posix()}", file=output)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
