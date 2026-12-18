#!/usr/bin/env python3
"""Prepare a KIWI description for OpenCode OS from pinned Fedora Asahi inputs.

The upstream Fedora Asahi KIWI description owns boot, firmware, kernel and the
partition layout. This script copies that pinned tree, adds one small profile
requiring the upstream `Minimal` profile, appends the OpenCode packages and
drops the kiosk overlay + verified OpenCode RPM into the image's /root tree.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git(folder, *args):
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={folder}", "-C", str(folder), *args],
        text=True,
    ).strip()


def fail(message):
    raise SystemExit("prepare-description: " + message)


def write_profile(description, source):
    profile = source / "build" / "opencode-profile.xml"
    if not profile.is_file():
        fail("missing profile template: " + str(profile))
    shutil.copyfile(profile, description / "platforms" / "opencode.xml")


def patch_config_xml(description, fedora_release):
    config = description / "config.xml"
    tree = ET.parse(config)
    root = tree.getroot()
    if root.get("name") != "Fedora-Asahi-Remix":
        fail("unexpected upstream image name")
    if root.findtext("preferences/release-version") != fedora_release:
        fail("upstream Fedora release does not match source.lock.json")
    if root.findtext("preferences/rpm-check-signatures") != "true":
        fail("upstream no longer enforces RPM signatures")
    root.set("name", "OpenCode-OS")
    root.set("displayname", "OpenCode OS")
    spec = root.find("description/specification")
    if spec is None:
        fail("upstream config.xml lost its specification element")
    spec.text = "Minimal OpenCode kiosk on Fedora Asahi Remix"
    ET.SubElement(root, "include", {"from": "this://./platforms/opencode.xml"})
    ET.indent(tree, space="  ")
    tree.write(config, encoding="utf-8", xml_declaration=True)


def patch_config_sh(description):
    script = description / "config.sh"
    text = script.read_text()
    if text.count("\nexit 0\n") != 1:
        fail("upstream config.sh exit hook changed")
    if "update-m1n1 /boot/efi/m1n1/boot.bin" not in text:
        fail("upstream config.sh boot hook changed")
    # Upstream enables initial-setup on every non-GNOME/non-KDE image. We
    # provide our own first-boot service, so skip the block (otherwise
    # `systemctl enable initial-setup` would start a text wizard on tty1).
    # Note: the package still has to be installed because upstream Minimal
    # lists it explicitly; KIWI cannot both install and ignore it (dnf5 fails
    # with "matches only excluded packages"). The chroot hook disables it too.
    old_guard = (
        'if [[ "$kiwi_profiles" != *"GNOME"* ]] && [[ "$kiwi_profiles" != *"KDE"* ]]; then\n'
        "\t## Enable initial-setup\n"
    )
    new_guard = (
        'if [[ "$kiwi_profiles" != *"GNOME"* ]] && [[ "$kiwi_profiles" != *"KDE"* ]] && [[ "$kiwi_profiles" != *"OpenCode"* ]]; then\n'
        "\t## Enable initial-setup\n"
    )
    if text.count(old_guard) != 1:
        fail("upstream config.sh initial-setup guard changed")
    text = text.replace(old_guard, new_guard)
    hook = (
        "\n# OpenCode OS: install the verified OpenCode RPM and configure the kiosk.\n"
        "OPENCODE_OS_IMAGE_BUILD=1 python3 /var/tmp/opencode-image-input/configure-image.py\n"
    )
    script.write_text(text.replace("\nexit 0\n", hook + "\nexit 0\n"))


def overlay_mode(relative):
    if relative.parts[:3] == ("usr", "local", "bin"):
        return 0o755
    if relative.parts[:3] == ("usr", "lib", "opencode-os") and relative.suffix == ".sh":
        return 0o755
    return 0o644


def copy_overlay(description, source):
    overlay = source / "overlay"
    if not overlay.is_dir():
        fail("missing overlay directory: " + str(overlay))
    copied = {}
    for path in sorted(overlay.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(overlay)
        target = description / "root" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        target.chmod(overlay_mode(relative))
        copied[str(relative)] = {"sha256": sha256(target), "mode": oct(overlay_mode(relative))}
    return copied


def copy_upstream(upstream, description):
    listed = git(upstream, "ls-files", "-z").split("\0")
    for name in listed:
        if not name:
            continue
        relative = Path(name)
        origin = upstream / relative
        if relative.is_absolute() or ".." in relative.parts or not origin.is_file():
            fail("unexpected upstream entry: " + name)
        target = description / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if origin.is_symlink():
            link = origin.readlink()
            if link.is_absolute() or ".." in link.parts:
                fail("unsafe upstream symlink: " + name)
            target.symlink_to(link)
        else:
            shutil.copy2(origin, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", required=True, type=Path)
    parser.add_argument("--rpm", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()

    source = args.source.resolve()
    upstream = args.upstream.resolve()
    rpm = args.rpm.resolve()
    output = args.output.resolve()

    source_lock = json.loads((source / "source.lock.json").read_text())
    opencode_lock = json.loads((source / "opencode.lock.json").read_text())
    upstream_lock = source_lock["upstream"]

    if not (upstream / ".git").exists():
        fail("upstream checkout is not a git repository: " + str(upstream))
    head = git(upstream, "rev-parse", "HEAD")
    if head != upstream_lock["commit"]:
        fail(f"upstream commit {head} != pinned {upstream_lock['commit']}")
    if git(upstream, "status", "--porcelain"):
        fail("upstream checkout is dirty")

    if not rpm.is_file() or rpm.is_symlink():
        fail("OpenCode RPM not found: " + str(rpm))
    if rpm.stat().st_size != opencode_lock["size"]:
        fail("OpenCode RPM size mismatch")
    if sha256(rpm) != opencode_lock["sha256"]:
        fail("OpenCode RPM SHA-256 mismatch")

    if output.exists():
        fail("output already exists (remove it first): " + str(output))
    description = output / "description"
    description.mkdir(parents=True)

    copy_upstream(upstream, description)
    write_profile(description, source)
    patch_config_xml(description, source_lock["fedora_release"])
    patch_config_sh(description)
    overlay = copy_overlay(description, source)

    inputs = description / "root" / "var" / "tmp" / "opencode-image-input"
    inputs.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(rpm, inputs / opencode_lock["file"])
    shutil.copyfile(source / "build" / "configure-image.py", inputs / "configure-image.py")
    (inputs / "configure-image.py").chmod(0o644)

    identity = {
        "schema": 1,
        "kind": "opencode-os-image",
        "architecture": "aarch64",
        "fedora_release": source_lock["fedora_release"],
        "upstream": upstream_lock,
        "builder_image": source_lock["builder_image"],
        "opencode": {
            "version": opencode_lock["version"],
            "release": opencode_lock["release"],
            "file": opencode_lock["file"],
            "size": rpm.stat().st_size,
            "sha256": sha256(rpm),
        },
        "overlay": overlay,
    }
    (inputs / "image.json").write_text(json.dumps(identity, indent=2) + "\n")
    (output / "image-inputs.json").write_text(json.dumps(identity, indent=2) + "\n")

    recipe_files = {}
    for path in sorted(description.rglob("*")):
        if path.is_file() or path.is_symlink():
            key = str(path.relative_to(description))
            recipe_files[key] = (
                {"symlink": str(path.readlink())}
                if path.is_symlink()
                else {"sha256": sha256(path)}
            )
    (output / "recipe-files.json").write_text(json.dumps(recipe_files, indent=2) + "\n")

    print(json.dumps({
        "profile": "OpenCode",
        "fedora_release": source_lock["fedora_release"],
        "upstream_commit": head,
        "opencode_version": opencode_lock["version"],
        "opencode_sha256": opencode_lock["sha256"],
        "description": str(description),
    }, indent=2))


if __name__ == "__main__":
    main()
