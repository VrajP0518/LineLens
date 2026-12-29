"""Prepare GitHub Windows builds and the Tauri static update feed."""

import argparse
import base64
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = re.compile(r"[vV]7\.(0|[1-9][0-9]{0,2})(?:\.(0|[1-9][0-9]{0,4}))?")


def release_version(tag):
    match = RELEASE.fullmatch(tag)
    if not match:
        return None
    minor, patch = map(int, (match[1], match[2] or 0))
    if minor > 255 or patch > 65535:
        raise ValueError("Version exceeds Windows Installer limits")
    return f"7.{minor}.{patch}"


def release_tag(event, ref, title):
    if event != "push":
        return ""
    if ref.startswith("refs/tags/"):
        tag = ref.removeprefix("refs/tags/")
        if not release_version(tag):
            raise ValueError("Use a release tag like V7.0 or v7.1.2")
        return tag
    return title if ref == "refs/heads/main" and release_version(title) else ""


def stamp_version(root, version):
    """Stamp just the CI checkout. Never relabel historical model runs."""
    previous = json.loads((root / "package.json").read_text(encoding="utf-8"))["version"]
    display = "v" + version.removesuffix(".0")
    old_display = "v" + previous.removesuffix(".0")
    for filename in ("package.json", "package-lock.json", "src-tauri/tauri.conf.json",
                     "src-tauri/Cargo.toml", "src-tauri/Cargo.lock", "src/shared/version.py",
                     "app.js", "index.html", "data/app_metadata.js", "data/app_metadata.json"):
        path = root / filename
        text = path.read_text(encoding="utf-8")
        if filename == "src-tauri/Cargo.lock":
            old = f'name = "linelens-sports"\nversion = "{previous}"'
            new = old.replace(previous, version)
        elif filename == "src-tauri/Cargo.toml":
            old, new = f'version = "{previous}"', f'version = "{version}"'
        elif filename in ("package.json", "package-lock.json", "src-tauri/tauri.conf.json"):
            old, new = f'"version": "{previous}"', f'"version": "{version}"'
        else:
            old, new = old_display, display
        if old not in text:
            raise ValueError(f"Version metadata missing in {filename}")
        path.write_text(text.replace(old, new, 2 if filename in ("package-lock.json", "index.html") else 1),
                        encoding="utf-8")


def prepare():
    title = subprocess.check_output(["git", "log", "-1", "--format=%s"], cwd=ROOT,
                                    encoding="utf-8").strip()
    tag = release_tag(os.environ["GITHUB_EVENT_NAME"], os.environ["GITHUB_REF"], title)
    version = release_version(tag) or json.loads((ROOT / "package.json").read_text())["version"]
    if tag:
        stamp_version(ROOT, version)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"tag={tag}\nversion={version}", file=output)


def checked_signature(path, public_key, version):
    signature = path.read_text(encoding="ascii").strip()
    lines = base64.b64decode(signature, validate=True).decode().splitlines()
    public = base64.b64decode(base64.b64decode(public_key).splitlines()[1])
    signed = base64.b64decode(lines[1])
    if len(public) != 42 or len(signed) != 74 or public[2:10] != signed[2:10]:
        raise ValueError("The GitHub signing key does not match the app's public key")
    if f"version:{version}" not in lines[2].split("\t"):
        raise ValueError("Missing or incorrect signed release version")
    return signature


def build_manifest(bundle, tag, config):
    version = release_version(tag)
    if not version or version != config["version"]:
        raise ValueError("Release tag and app version disagree")
    platforms = {}
    for kind, suffix in (("msi", ".msi"), ("nsis", ".exe")):
        files = list((bundle / kind).glob(f"*{suffix}"))
        if len(files) != 1 or f"_{version}_x64" not in files[0].name:
            raise ValueError(f"Expected one x64 {kind} installer for {version}")
        installer = files[0]
        if not re.fullmatch(r"[\w.-]+", installer.name, re.ASCII):
            raise ValueError("Use URL-safe release filenames")
        signature = checked_signature(Path(str(installer) + ".sig"), config["plugins"]["updater"]["pubkey"], version)
        platforms[f"windows-x86_64-{kind}"] = {
            "url": f"https://github.com/VrajP0518/LineLens/releases/download/{tag}/{installer.name}",
            "signature": signature,
        }
    return {"version": version, "platforms": platforms}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--tag")
    args = parser.parse_args()
    if args.bundle:
        config = json.loads((ROOT / "src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
        manifest = build_manifest(args.bundle, args.tag, config)
        (args.bundle / "latest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    else:
        prepare()
