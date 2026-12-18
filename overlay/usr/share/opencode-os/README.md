# OpenCode OS — guia rápido (dentro do Linux)

## Sessão padrão

- **tty1**: OpenCode Desktop em tela cheia, iniciado pelo `greetd` com
  `cage -s -- /usr/local/bin/opencode-kiosk` como usuário `opencode`.
- **tty2** (Ctrl+Alt+F2): login `opencode` / senha inicial `opencode`. Troque a
  senha com `passwd`. Para o CLI/TUI embutido:

  ```sh
  opencode-tui        # /usr/share/opencode/opencode-cli
  ```

## Arquivos do Mac

O volume Data do macOS tem FileVault ligado e chave selada no Secure Enclave;
o Linux não consegue desbloqueá-lo. Use a partição exFAT `OPENCODE-SHARE`
criada no disco interno (ou um USB exFAT):

```sh
lsblk -f
ls /mnt/mac-share
```

O `/etc/fstab` é criado no primeiro boot com `nofail,x-systemd.automount`, então
o boot não falha se a partição ainda não existir.

## Rede

```sh
nmtui               # interface de texto do NetworkManager
nmcli device wifi list
sudo systemctl enable --now sshd
```

Se o SSH for ativado, adicione uma chave em `~/.ssh/authorized_keys` antes de
expor a rede (a autenticação por senha não é habilitada por padrão).

## Diagnóstico

```sh
systemctl status greetd opencode-firstboot
journalctl -b -u greetd -u opencode-firstboot
ls -l /usr/bin/opencode /usr/share/opencode/opencode-cli
cat /usr/share/opencode-os/image.json
```

Se o kiosk não abrir, entre em tty2 e rode `cage -s -- opencode-kiosk` para ver
o erro no terminal. Se precisar de administração, `sudo -i` usa a senha de
`opencode`.
