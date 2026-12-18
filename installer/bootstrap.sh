#!/bin/sh
# Bootstrap macOS do instalador OpenCode OS (asahi-installer 0.9.2 + pacote local).
#
# Uso:
#   ./bootstrap.sh --verify-only   # só confere tamanho/SHA-256 do pacote
#   ./bootstrap.sh                 # baixa o instalador oficial e roda ./install.sh
#
# Layout esperado nesta pasta:
#   bootstrap.sh
#   installer_data.json
#   os/<pacote>.zip
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$HERE"

fail() {
    echo "ERRO: $*" >&2
    exit 1
}

[ -e /System ] || fail "rode este script no macOS"
[ "$(uname -m)" = "arm64" ] || fail "este instalador exige um Mac Apple Silicon (arm64)"
command -v python3 >/dev/null 2>&1 || fail "python3 não encontrado"
[ -f installer_data.json ] || fail "installer_data.json não encontrado em $HERE"

manifest_value() {
    python3 - "$HERE/installer_data.json" "$1" <<'PY'
import json, sys
value = json.load(open(sys.argv[1]))
for key in sys.argv[2].split("."):
    value = value[int(key)] if isinstance(value, list) else value[key]
print(value)
PY
}

PKG=$(manifest_value os_list.0.package)
EXPECTED_SHA=$(manifest_value os_list.0.sha256)
EXPECTED_SIZE=$(manifest_value os_list.0.size)

if [ -f "os/$PKG" ]; then
    PKG_SRC="$HERE/os/$PKG"
elif [ -f "$PKG" ]; then
    PKG_SRC="$HERE/$PKG"
else
    fail "pacote $PKG não encontrado (coloque-o em $HERE/os/)"
fi

ACTUAL_SIZE=$(wc -c < "$PKG_SRC" | tr -d ' ')
[ "$ACTUAL_SIZE" = "$EXPECTED_SIZE" ] || fail "tamanho do pacote não confere: $ACTUAL_SIZE != $EXPECTED_SIZE"
ACTUAL_SHA=$(shasum -a 256 "$PKG_SRC" | awk '{print $1}')
[ "$ACTUAL_SHA" = "$EXPECTED_SHA" ] || fail "SHA-256 do pacote não confere"

echo "Pacote OK: $PKG"
echo "  tamanho: $ACTUAL_SIZE bytes"
echo "  sha256:  $ACTUAL_SHA"

if [ "${1:-}" = "--verify-only" ]; then
    exit 0
fi

[ "$(id -u)" -ne 0 ] || [ -n "${OPENCODE_OS_ALLOW_ROOT:-}" ] || fail "rode como usuário normal; o script chama sudo apenas para o instalador"

INSTALLER_VERSION="${INSTALLER_VERSION:-v0.9.2}"
INSTALLER_URL="https://cdn.asahilinux.org/installer/installer-${INSTALLER_VERSION}.tar.gz"
if [ "$INSTALLER_VERSION" = "v0.9.2" ]; then
    INSTALLER_SHA="${INSTALLER_SHA:-484d999e53b4aef27d17c4478e49567e96842f8a6cb35c073a0df5bf0bbe8276}"
else
    INSTALLER_SHA="${INSTALLER_SHA:-}"
fi

cat <<'EOF'

ATENÇÃO — antes de continuar:
  * Faça backup (Time Machine) do Mac.
  * O asahi-installer vai redimensionar o container APFS e criar partições
    (stub APFS, EFI, Boot e Root) no espaço livre. Operação irreversível sem
    backup.
  * O FileVault continua ligado no macOS. O Linux NÃO consegue ler o volume
    Data do Mac; use a partição exFAT OPENCODE-SHARE para os arquivos.
  * O instalador pede a senha de administrador e depois reinicia em 1TR para
    concluir a instalação.

EOF

TMP=$(mktemp -d "${TMPDIR:-/tmp}/opencode-os-installer.XXXXXX")
echo "==> Baixando asahi-installer $INSTALLER_VERSION"
curl -fL --retry 3 --retry-delay 2 -o "$TMP/installer.tar.gz" "$INSTALLER_URL"
if [ -n "$INSTALLER_SHA" ]; then
    GOT_SHA=$(shasum -a 256 "$TMP/installer.tar.gz" | awk '{print $1}')
    [ "$GOT_SHA" = "$INSTALLER_SHA" ] || fail "SHA-256 do asahi-installer não confere"
fi
tar -xzf "$TMP/installer.tar.gz" -C "$TMP"
[ -f "$TMP/install.sh" ] || fail "tarball do instalador sem install.sh"

cp installer_data.json "$TMP/installer_data.json"

# O pacote zip pode ter vários GB; em vez de copiá-lo, apontamos REPO_BASE
# para o diretório do instalador com um link simbólico os/<pacote> -> origem.
mkdir -p "$TMP/os"
ln -s "$PKG_SRC" "$TMP/os/$PKG"

echo "==> Iniciando o asahi-installer (sudo)"
cd "$TMP"
export REPO_BASE="$TMP"
if command -v caffeinate >/dev/null 2>&1; then
    caffeinate -dis sudo -E ./install.sh
else
    sudo -E ./install.sh
fi
echo
echo "Instalador finalizado. Log em: $TMP/installer.log"
