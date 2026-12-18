#!/bin/bash
# OpenCode OS first boot: create the kiosk account on the installed system
# (so SELinux labels for /home are applied by the running policy) and add the
# shared exFAT partition to /etc/fstab.
set -euo pipefail

if ! id opencode >/dev/null 2>&1; then
    groups="video,render,input"
    for extra in wheel audio; do
        if getent group "$extra" >/dev/null 2>&1; then
            groups="$groups,$extra"
        fi
    done
    useradd -m -s /bin/bash -G "$groups" opencode
    # Initial documented password; change it with `passwd` after first login.
    echo 'opencode:opencode' | chpasswd
fi

uid="$(id -u opencode)"
gid="$(id -g opencode)"
mkdir -p /mnt/mac-share

if ! grep -q 'OPENCODE-SHARE' /etc/fstab 2>/dev/null; then
    printf 'LABEL=OPENCODE-SHARE /mnt/mac-share exfat defaults,nofail,uid=%s,gid=%s,umask=022,x-systemd.automount,x-systemd.device-timeout=10s 0 0\n' \
        "$uid" "$gid" >> /etc/fstab
    # O systemd-fstab-generator já rodou neste boot; recarrega para criar o
    # ponto de montagem/automount agora, sem precisar de outro reboot.
    systemctl daemon-reload >/dev/null 2>&1 || true
fi

mkdir -p /var/lib/opencode-os
touch /var/lib/opencode-os/firstboot-done
sync
