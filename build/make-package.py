#!/usr/bin/env python3
"""Turn a KIWI raw disk image into an asahi-installer OS package.

The generated zip has the same layout the official Fedora Asahi packages use:
  esp/...   tree copied into the EFI partition
  boot.img  raw Boot partition
  root.img  raw Root partition
  fedora.icns (optional boot picker icon)

It also writes installer_data.json in the format consumed by asahi-installer
0.9.2. The installer may be pointed at a local package: its load_package()
uses REPO_BASE (default ".") + "/os/" + package when the package field is not
an http(s) URL.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ESP_TYPE = bytes.fromhex("28732ac11ff8d211ba4b00a0c93ec93b")
LINUX_TYPE = bytes.fromhex("af3dc60f838472478e793d69d8477de4")
DEFAULT_SUPPORTED_FW = ["12.3", "12.3.1", "13.5", "14.8.3"]


def fail(message):
    raise SystemExit("make-package: " + message)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(8 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_gpt(path):
    size = path.stat().st_size
    with path.open("rb") as stream:
        # Fedora Asahi KIWI uses target_blocksize=4096, which makes the raw
        # image GPT use 4096-byte logical sectors (upstream extracts it with
        # `fdisk -b 4096` + `dd bs=4096`). Support 512-byte images too.
        sector = None
        for candidate in (4096, 512):
            stream.seek(candidate)
            if stream.read(8) == b"EFI PART":
                sector = candidate
                break
        if sector is None:
            fail("not a GPT disk image (missing EFI PART at 512 or 4096)")
        stream.seek(sector)
        header = stream.read(92)
        header_size = struct.unpack_from("<I", header, 12)[0]
        if header_size < 92:
            fail("unsupported GPT header size")
        entry_lba = struct.unpack_from("<Q", header, 72)[0]
        entry_count = struct.unpack_from("<I", header, 80)[0]
        entry_size = struct.unpack_from("<I", header, 84)[0]
        if entry_size < 128 or entry_count == 0:
            fail("invalid GPT partition entry table")
        stream.seek(entry_lba * sector)
        table = stream.read(entry_count * entry_size)

    parts = []
    for index in range(entry_count):
        entry = table[index * entry_size:(index + 1) * entry_size]
        if len(entry) < 56:
            break
        ptype = entry[:16]
        if ptype == b"\0" * 16:
            continue
        first, last = struct.unpack_from("<QQ", entry, 32)
        if last < first:
            fail(f"invalid GPT partition {index + 1}")
        if last * sector + sector > size:
            fail(f"GPT partition {index + 1} extends past the image")
        name = entry[56:128].decode("utf-16le", "replace").split("\0")[0]
        parts.append({
            "index": index + 1,
            "type": ptype,
            "first_lba": first,
            "last_lba": last,
            "sector_size": sector,
            "size": (last - first + 1) * sector,
            "name": name,
        })
    return sector, parts


def extract_partition(image, part, target):
    remaining = part["size"]
    with image.open("rb") as src, target.open("wb") as dst:
        src.seek(part["first_lba"] * part["sector_size"])
        while remaining:
            chunk = src.read(min(remaining, 8 << 20))
            if not chunk:
                fail("short read while extracting partition")
            dst.write(chunk)
            remaining -= len(chunk)


def fat_volume_id(image):
    with image.open("rb") as stream:
        boot = stream.read(512)
    if boot[82:90] == b"FAT32   ":
        offset = 67  # FAT32 BPB_VolID
    elif boot[54:62] in (b"FAT16   ", b"FAT12   "):
        offset = 39  # FAT12/16 BS_VolID
    else:
        offset = 67
    return "0x%08x" % struct.unpack_from("<I", boot, offset)[0]


def find_case_insensitive(base, parts):
    current = base
    for part in parts:
        if not current.is_dir():
            return None
        matches = [entry for entry in current.iterdir() if entry.name.lower() == part.lower()]
        if not matches:
            return None
        current = matches[0]
    return current


def extract_esp(esp_image, target):
    target.mkdir(parents=True)
    tool = shutil.which("7z") or shutil.which("7zz") or shutil.which("7za")
    if tool is None:
        fail("7z/7zz is required to extract the FAT ESP image")
    try:
        subprocess.run(
            [tool, "x", "-y", f"-o{target}", str(esp_image)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        fail("7z failed to extract ESP: " + exc.stderr.decode("utf-8", "replace"))

    grub = find_case_insensitive(target, ["EFI", "fedora", "grub.cfg"])
    if grub is None:
        fail("ESP has no EFI/fedora/grub.cfg")
    text = grub.read_text()
    # Same intent as upstream make-asahi-installer-package.sh
    # (sed 's:source :configfile :' on EFI/fedora/grub.cfg), but only when
    # `source` is a command token (line start or after ; & | then), so words
    # like "resource" in UUIDs/paths are never touched.
    text = re.sub(
        r"(?m)(^[ \t]*|[;&|][ \t]*|[ \t]then[ \t]+)source[ \t]+",
        r"\1configfile ",
        text,
    )
    grub.write_text(text)

    for name in ("grubaa64.efi", "grub.cfg"):
        fallback = find_case_insensitive(target, ["EFI", "BOOT", name])
        if fallback is not None and fallback.is_file():
            fallback.unlink()
    return target


def add_tree_to_zip(archive, directory, prefix):
    # asahi-installer's extract_tree() only creates directories for zip
    # entries that are directories (ZipInfo.is_dir()); it does not create
    # parent directories for plain file entries. Upstream packages produced
    # with `zip -r` therefore include explicit dir entries, so we must too
    # (otherwise copying esp/ fails with FileNotFoundError on the first file).
    directory = Path(directory)
    for root, dirs, files in os.walk(directory):
        dirs.sort()
        root_path = Path(root)
        rel_dir = root_path.relative_to(directory)
        if rel_dir != Path("."):
            arcname = prefix + "/" + rel_dir.as_posix() + "/"
            info = zipfile.ZipInfo(arcname)
            info.external_attr = (0o040755 << 16) | 0x10
            archive.writestr(info, b"")
        for filename in sorted(files):
            path = root_path / filename
            arcname = prefix + "/" + path.relative_to(directory).as_posix()
            archive.write(path, arcname)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--icon", type=Path, default=None)
    parser.add_argument("--supported-fw", default=",".join(DEFAULT_SUPPORTED_FW))
    args = parser.parse_args()

    image = args.image.resolve()
    output = args.output.resolve()
    if not image.is_file():
        fail("raw image not found: " + str(image))
    if not re.fullmatch(r"[A-Za-z0-9._-]+", args.name):
        fail("package name must be a simple file name")
    output.mkdir(parents=True, exist_ok=True)

    _, parts = read_gpt(image)
    esp = [p for p in parts if p["type"] == ESP_TYPE]
    linux = [p for p in parts if p["type"] == LINUX_TYPE]
    if len(esp) != 1:
        fail(f"expected exactly one EFI partition, found {len(esp)}")
    if len(linux) != 2:
        fail(f"expected exactly two Linux partitions (Boot, Root), found {len(linux)}")
    if not (esp[0]["index"] < linux[0]["index"] < linux[1]["index"]):
        fail("unexpected GPT partition order (expected EFI, Boot, Root)")
    if esp[0]["size"] % 4096 or any(p["size"] % 4096 for p in linux):
        fail("partition sizes are not multiples of 4 KiB")

    with tempfile.TemporaryDirectory(prefix="opencode-pack-") as tmp_name:
        tmp = Path(tmp_name)
        esp_img = tmp / "esp.img"
        boot_img = tmp / "boot.img"
        root_img = tmp / "root.img"
        extract_partition(image, esp[0], esp_img)
        extract_partition(image, linux[0], boot_img)
        extract_partition(image, linux[1], root_img)
        esp_tree = extract_esp(esp_img, tmp / "esp")
        volume_id = fat_volume_id(esp_img)

        icon = None
        if args.icon is not None:
            icon = args.icon.resolve()
            if not icon.is_file():
                print("make-package: icon not found, omitting boot picker icon", file=sys.stderr)
                icon = None

        zip_path = output / (args.name + ".zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            add_tree_to_zip(archive, esp_tree, "esp")
            archive.write(boot_img, "boot.img")
            archive.write(root_img, "root.img")
            if icon is not None:
                archive.write(icon, "fedora.icns")

        zip_size = zip_path.stat().st_size
        zip_sha = sha256(zip_path)
        supported_fw = [item.strip() for item in args.supported_fw.split(",") if item.strip()]

        entry = {
            "name": "OpenCode OS (Fedora Asahi Remix 45)",
            "default_os_name": "OpenCode OS",
            "boot_object": "m1n1.bin",
            "next_object": "m1n1/boot.bin",
            "package": zip_path.name,
            "supported_fw": supported_fw,
            "extras": {},
            "partitions": [
                {
                    "name": "EFI",
                    "type": "EFI",
                    "size": f"{esp[0]['size']}B",
                    "format": "fat",
                    "volume_id": volume_id,
                    "copy_firmware": True,
                    "copy_installer_data": True,
                    "source": "esp",
                },
                {
                    "name": "Boot",
                    "type": "Linux",
                    "size": f"{linux[0]['size']}B",
                    "image": "boot.img",
                },
                {
                    "name": "Root",
                    "type": "Linux",
                    "size": f"{linux[1]['size']}B",
                    "expand": True,
                    "image": "root.img",
                },
            ],
            # Extra fields are ignored by asahi-installer but used by our
            # bootstrap/preflight to verify the local package before installing.
            "sha256": zip_sha,
            "size": zip_size,
        }
        if icon is not None:
            entry["icon"] = "fedora.icns"

        manifest = {"os_list": [entry]}
        manifest_path = output / "installer_data.json"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")

        sums = output / "SHA256SUMS"
        sums.write_text(
            f"{zip_sha}  {zip_path.name}\n"
            f"{sha256(manifest_path)}  {manifest_path.name}\n"
        )

        print(json.dumps({
            "package": zip_path.name,
            "size": zip_size,
            "sha256": zip_sha,
            "esp_volume_id": volume_id,
            "boot_size": linux[0]["size"],
            "root_size": linux[1]["size"],
            "manifest": str(manifest_path),
        }, indent=2))


if __name__ == "__main__":
    main()
