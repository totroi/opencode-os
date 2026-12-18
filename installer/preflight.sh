#!/bin/bash
# Preflight somente leitura (sem sudo) para o OpenCode OS no macOS.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"

echo "== OpenCode OS / Asahi — preflight =="
date
echo
echo "-- Sistema"
sw_vers || true
echo "arch: $(uname -m)"
echo "modelo: $(sysctl -n hw.model 2>/dev/null || echo desconhecido)"
echo
echo "-- Segurança"
fdesetup status 2>/dev/null || true
csrutil status 2>/dev/null || true
echo
echo "-- Discos"
diskutil list internal || diskutil list || true
echo
df -kh / || true
echo

FREE_KB="$(df -k / | awk 'NR==2 {print $4}')"
# GB decimais, como o asahi-installer (MIN_FREE_OS = 38GB = 38 * 10^9 bytes).
FREE_GB=$(( FREE_KB * 1024 / 1000000000 ))
BUDGET=$(( FREE_GB - 38 ))
echo "-- Espaço (aproximado; o instalador mede o container APFS)"
echo "Livre em /: ${FREE_GB} GB (${FREE_KB} KiB)"
echo "Reserva mínima do macOS após o resize: 38 GB"
if [ "$BUDGET" -ge 57 ]; then
    echo "Sugestão segura: 40 GB Asahi + 17 GB exFAT = 57 GB (folga de ~$(( BUDGET - 57 )) GB sobre a reserva)."
fi
if [ "$BUDGET" -ge 41 ]; then
    echo "Máximo com ~1 GB de folga: 40 GB Asahi + $(( BUDGET - 41 )) GB exFAT = $(( BUDGET - 1 )) GB no total."
fi
if [ "$BUDGET" -ge 51 ]; then
    echo "Mais espaço para o Asahi (mesma folga): 50 GB Asahi + $(( BUDGET - 51 )) GB exFAT = $(( BUDGET - 1 )) GB no total."
fi
if [ "$BUDGET" -lt 0 ]; then
    echo "AVISO: livre abaixo de 38 GB; libere espaço antes de instalar."
fi
echo
if diskutil list internal 2>/dev/null | grep -qiE 'OpenCode|Asahi|Linux'; then
    echo "AVISO: já existem partições internas com nome OpenCode/Asahi/Linux. Não execute o instalador sem revisar o layout."
fi
echo

echo "-- Observações para macOS $(sw_vers -productVersion 2>/dev/null || echo '?')"
echo "Asahi em macOS 27 exige asahi-installer >= 0.8.3 (usamos 0.9.2) e kernel"
echo "Asahi >= 7.0.12; o COPR @asahi/kernel f45 atual está em 7.3.4."
echo "O instalador usa o IPSW 14.8.3 de forma independente do macOS instalado."
echo

if [ -f "$HERE/installer_data.json" ]; then
    echo "-- Verificação do pacote local"
    if [ -x "$HERE/bootstrap.sh" ]; then
        "$HERE/bootstrap.sh" --verify-only || true
    else
        echo "bootstrap.sh não executável; pulei a verificação do pacote."
    fi
else
    echo "installer_data.json ainda não está em $HERE (copie os artefatos do build)."
fi

echo
echo "Próximos passos (manual, veja o README):"
echo "  1. Faça backup."
echo "  2. Reduza o container APFS pelo total (Asahi + exFAT) e crie a partição exFAT OPENCODE-SHARE;"
echo "     ex.: com o container em 245,1 GB, 40 GB Asahi + 17 GB exFAT =>"
echo "     diskutil apfs resizeContainer disk0s2 188g"
echo "     diskutil addPartition disk0s2 exFAT OPENCODE-SHARE 17g (veja o README)."
echo "  3. Rode ./bootstrap.sh."
