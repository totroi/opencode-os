#!/usr/bin/python3
"""KIWI chroot hook: install OpenCode and turn Fedora Asahi Minimal into a kiosk.

This script runs *inside* the KIWI build chroot, never on the Mac and never on
an installed system. It is copied to /var/tmp/opencode-image-input/ by
prepare-description.py together with the verified OpenCode RPM.
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

INPUT = Path("/var/tmp/opencode-image-input")
DEVNULL = subprocess.DEVNULL


def run(args, **kwargs):
    print("+", " ".join(str(a) for a in args), flush=True)
    return subprocess.run(args, check=True, **kwargs)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_build_chroot():
    release = platform.freedesktop_os_release()
    context = {
        "enabled": os.environ.get("OPENCODE_OS_IMAGE_BUILD") == "1",
        "uid": os.geteuid(),
        "arch": platform.machine(),
        "kiwi": Path("/.kconfig").is_file(),
        "id": release.get("ID"),
        "version": release.get("VERSION_ID"),
    }
    valid = (
        context["enabled"]
        and context["uid"] == 0
        and context["arch"] == "aarch64"
        and context["kiwi"]
        and context["id"] in ("fedora", "fedora-asahi-remix")
        and context["version"] == "45"
    )
    if not valid:
        raise RuntimeError(
            "This hook only runs in a Fedora Asahi 45 aarch64 KIWI chroot: "
            + json.dumps(context)
        )


def install_opencode(identity):
    rpm = INPUT / identity["opencode"]["file"]
    if rpm.is_symlink() or not rpm.is_file():
        raise RuntimeError("OpenCode RPM is missing: " + str(rpm))
    if rpm.stat().st_size != identity["opencode"]["size"]:
        raise RuntimeError("OpenCode RPM size changed")
    if sha256(rpm) != identity["opencode"]["sha256"]:
        raise RuntimeError("OpenCode RPM SHA-256 changed")

    if shutil.which("dnf5"):
        manager = ["dnf5", "-y"]
    elif shutil.which("dnf"):
        manager = ["dnf", "-y"]
    else:
        raise RuntimeError("dnf5/dnf not found in KIWI chroot")

    # Fedora/Asahi packages come from signed repositories. The OpenCode RPM is
    # unsigned upstream, so only its local package GPG check is relaxed; its
    # exact SHA-256 was verified above before dnf sees it.
    run(
        manager
        + [
            "--setopt=install_weak_deps=False",
            "--setopt=localpkg_gpgcheck=False",
            "install",
            str(rpm),
        ]
    )
    run(["rpm", "-q", "opencode"])
    for path in ("/usr/bin/opencode", "/usr/share/opencode/opencode-cli"):
        if not Path(path).is_file():
            raise RuntimeError("Expected OpenCode payload missing: " + path)

    # Convenience link for the tty2 fallback shell.
    link = Path("/usr/local/bin/opencode-cli")
    if not link.exists() and not link.is_symlink():
        link.symlink_to("/usr/share/opencode/opencode-cli")


def configure_services():
    # We provide our own first-boot account provisioning and kiosk.
    for unit in (
        "initial-setup.service",
        "initial-setup-reconfiguration.service",
        "getty@tty1.service",
    ):
        subprocess.run(
            ["systemctl", "disable", unit],
            check=False,
            stdout=DEVNULL,
            stderr=DEVNULL,
        )
    Path("/etc/reconfigSys").unlink(missing_ok=True)

    for unit in (
        "opencode-firstboot.service",
        "greetd.service",
        "NetworkManager.service",
    ):
        run(["systemctl", "enable", unit])

    run(["systemctl", "set-default", "graphical.target"])

    # greetd is the display manager and owns tty1; tty2 stays available as a
    # normal getty for console login and the OpenCode CLI/TUI fallback.
    run(["systemctl", "enable", "getty@tty2.service"])


def write_identity(identity):
    out = Path("/usr/share/opencode-os")
    out.mkdir(parents=True, exist_ok=True)
    (out / "image.json").write_text(json.dumps(identity, indent=2) + "\n")
    (Path("/etc/hostname")).write_text("opencode-os\n")
    (Path("/etc/opencode-os-release")).write_text(
        "NAME=OpenCode OS\n"
        "ID=opencode-os\n"
        "VERSION_ID=45\n"
        "PRETTY_NAME=\"OpenCode OS (Fedora Asahi Remix 45)\"\n"
    )


def main():
    require_build_chroot()
    identity = json.loads((INPUT / "image.json").read_text())
    if identity.get("kind") != "opencode-os-image":
        raise RuntimeError("Missing OpenCode OS build identity")
    install_opencode(identity)
    configure_services()
    write_identity(identity)
    shutil.rmtree(INPUT)
    print("OpenCode OS chroot configuration complete.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # make KIWI fail loudly with the real reason
        print("OpenCode OS build hook failed: " + str(exc), file=sys.stderr)
        raise
