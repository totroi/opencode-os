#!/bin/bash
# Build the OpenCode OS Fedora Asahi disk image and installer package.
#
# Default: runs KIWI in a privileged Fedora aarch64 Podman container (the same
# model used by the upstream Fedora Asahi image builds). On this Mac there is
# no Podman/Linux, so use the GitHub Actions workflow in this directory.
#
# Direct mode (already inside a Fedora aarch64 build environment with kiwi-ng,
# dnf, 7z, mkfs tools installed):
#   OPENCODE_OS_DIRECT=1 ./build/build-image.sh
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
WORK="${WORK:-$ROOT/work}"
OUT="${OUT:-$ROOT/out}"
SOURCE_LOCK="$ROOT/source.lock.json"
OPENCODE_LOCK="$ROOT/opencode.lock.json"

sha256_file() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    shasum -a 256 "$1" | awk '{print $1}'
  fi
}

file_size() {
  if stat -c%s "$1" >/dev/null 2>&1; then
    stat -c%s "$1"
  else
    stat -f%z "$1"
  fi
}

lock_value() {
  python3 - "$1" "$2" <<'PY'
import json, sys
value = json.load(open(sys.argv[1]))
for key in sys.argv[2].split("."):
    value = value[key]
print(value)
PY
}

UPSTREAM_REPO="$(lock_value "$SOURCE_LOCK" upstream.repository)"
UPSTREAM_BRANCH="$(lock_value "$SOURCE_LOCK" upstream.branch)"
UPSTREAM_COMMIT="$(lock_value "$SOURCE_LOCK" upstream.commit)"
BUILDER_IMAGE="$(lock_value "$SOURCE_LOCK" builder_image)"
OC_URL="$(lock_value "$OPENCODE_LOCK" url)"
OC_FILE="$(lock_value "$OPENCODE_LOCK" file)"
OC_SHA="$(lock_value "$OPENCODE_LOCK" sha256)"
OC_SIZE="$(lock_value "$OPENCODE_LOCK" size)"

mkdir -p "$WORK" "$OUT"
rm -f "$OUT"/opencode-os-*.zip "$OUT"/opencode-os-*.raw.zst "$OUT"/installer_data.json "$OUT"/SHA256SUMS
rm -rf "$OUT/logs"

# 1. Verified OpenCode RPM (pinned by version + size + SHA-256).
RPM="$WORK/$OC_FILE"
if [ ! -f "$RPM" ] || [ "$(sha256_file "$RPM")" != "$OC_SHA" ] || [ "$(file_size "$RPM")" != "$OC_SIZE" ]; then
  echo "==> Baixando OpenCode RPM"
  curl -fL --retry 3 --retry-delay 2 -o "$RPM.part" "$OC_URL"
  mv "$RPM.part" "$RPM"
fi
[ "$(sha256_file "$RPM")" = "$OC_SHA" ] || { echo "ERRO: SHA-256 do OpenCode RPM não confere" >&2; exit 1; }
[ "$(file_size "$RPM")" = "$OC_SIZE" ] || { echo "ERRO: tamanho do OpenCode RPM não confere" >&2; exit 1; }

# 2. Boot picker icon (optional; falls back to no icon if unavailable).
ICON="$WORK/fedora.icns"
if [ ! -s "$ICON" ]; then
  curl -fsSL --retry 2 -o "$ICON" \
    "https://forge.fedoraproject.org/design/packages/raw/branch/master/fedora-logos/bootloader/fedora.icns" \
    || rm -f "$ICON"
fi

# 3. Pinned Fedora Asahi KIWI description.
if [ ! -d "$WORK/upstream/.git" ]; then
  echo "==> Clonando kiwi-descriptions ($UPSTREAM_BRANCH)"
  git clone -q -b "$UPSTREAM_BRANCH" "$UPSTREAM_REPO" "$WORK/upstream"
fi
git -C "$WORK/upstream" fetch -q origin "$UPSTREAM_BRANCH"
git -C "$WORK/upstream" checkout -q --detach "$UPSTREAM_COMMIT"

# 4. Recipe + overlay + verified RPM in description/root.
rm -rf "$WORK/recipe"
python3 "$HERE/prepare-description.py" \
  --upstream "$WORK/upstream" \
  --rpm "$RPM" \
  --output "$WORK/recipe" \
  --source "$ROOT"

BUILD_NAME="${BUILD_NAME:-opencode-os-$(date -u +%Y%m%d)}"
cp "$WORK/recipe/image-inputs.json" "$OUT/image-inputs.json"
cp "$WORK/recipe/recipe-files.json" "$OUT/recipe-files.json"
echo "==> Construindo imagem (profile OpenCode, pacote $BUILD_NAME)"

if [ "${OPENCODE_OS_DIRECT:-0}" = 1 ] && command -v kiwi-ng >/dev/null 2>&1; then
  rm -rf "$WORK/disk"
  mkdir -p "$WORK/disk"
  kiwi-ng --debug --type=oem --profile=OpenCode system build \
    --description "$WORK/recipe/description" --target-dir "$WORK/disk"
  IMAGE="$WORK/disk/OpenCode-OS.aarch64-0.0.0.raw"
  test -f "$IMAGE"
  PACKAGE_ARGS=(--image "$IMAGE" --output "$OUT" --name "$BUILD_NAME")
  if [ -s "$ICON" ]; then
    PACKAGE_ARGS+=(--icon "$ICON")
  fi
  python3 "$HERE/make-package.py" "${PACKAGE_ARGS[@]}"
  mkdir -p "$OUT/logs"
  for f in OpenCode-OS.aarch64-0.0.0.packages OpenCode-OS.aarch64-0.0.0.changes kiwi.result.json build/image-root.log; do
    if [ -f "$WORK/disk/$f" ]; then
      cp "$WORK/disk/$f" "$OUT/logs/"
    fi
  done
  if [ "${KEEP_RAW:-0}" = 1 ]; then
    zstd -T0 -3 "$IMAGE" -o "$OUT/$BUILD_NAME.raw.zst"
  fi
  rm -rf "$WORK/disk"
else
  if ! command -v podman >/dev/null 2>&1; then
    echo "ERRO: podman não encontrado. Use o workflow GitHub Actions (runs-on: ubuntu-24.04-arm) ou uma máquina Linux aarch64." >&2
    exit 1
  fi
  if [ "$(uname -m)" != "arm64" ] && [ "$(uname -m)" != "aarch64" ]; then
    echo "ERRO: o build nativo exige host arm64/aarch64." >&2
    exit 1
  fi
  if [ "$(id -u)" -eq 0 ]; then
    PODMAN=(podman)
  else
    PODMAN=(sudo podman)
  fi

  "${PODMAN[@]}" run --rm --privileged --arch arm64 \
    --mount type=bind,source=/dev,target=/dev \
    --mount "type=bind,source=$ROOT,target=/source,readonly" \
    --mount "type=bind,source=$WORK,target=/work" \
    --mount "type=bind,source=$OUT,target=/output" \
    -e "BUILD_NAME=$BUILD_NAME" \
    -e "KEEP_RAW=${KEEP_RAW:-0}" \
    "$BUILDER_IMAGE" /bin/bash -euo pipefail -c '
      manager=$(command -v dnf5 || command -v microdnf)
      "$manager" install -y --setopt=install_weak_deps=False --setopt=gpgcheck=True \
        python3 git rpm kiwi-cli kiwi-systemdeps-disk-images distribution-gpg-keys \
        qemu-img libselinux-utils util-linux zstd 7zip file curl

      rm -rf /work/disk
      mkdir -p /work/disk
      kiwi-ng --debug --type=oem --profile=OpenCode system build \
        --description /work/recipe/description --target-dir /work/disk

      image=/work/disk/OpenCode-OS.aarch64-0.0.0.raw
      test -f "$image"
      python3 /source/build/make-package.py \
        --image "$image" --output /output --name "$BUILD_NAME" --icon /work/fedora.icns

      mkdir -p /output/logs
      for f in OpenCode-OS.aarch64-0.0.0.packages OpenCode-OS.aarch64-0.0.0.changes kiwi.result.json; do
        if [ -f "/work/disk/$f" ]; then cp "/work/disk/$f" /output/logs/; fi
      done
      if [ -f /work/disk/build/image-root.log ]; then
        cp /work/disk/build/image-root.log /output/logs/
      fi

      if [ "${KEEP_RAW:-0}" = 1 ]; then
        zstd -T0 -3 "$image" -o "/output/${BUILD_NAME}.raw.zst"
      fi
      rm -rf /work/disk/build
      rm -f "$image"
    '

  if [ "$(id -u)" -ne 0 ]; then
    chown -R "$(id -u):$(id -g)" "$OUT" 2>/dev/null || sudo chown -R "$(id -u):$(id -g)" "$OUT"
  fi
fi

echo "==> Artefatos em $OUT"
ls -lh "$OUT"
