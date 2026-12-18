# OpenCode OS — instalador Asahi com OpenCode Desktop embutido

Imagem mínima **Fedora Asahi Remix 45 (perfil Minimal)** com o **OpenCode Desktop
2.6.4 ARM64** instalado, sessão kiosk Wayland (`greetd` + `cage` + Mesa/Asahi) e
fallback de console com o `opencode-cli` embutido. O instalador continua sendo o
`asahi-installer` oficial 0.9.2; o que muda é o pacote de OS (`root.img`/`boot.img`
customizados) e o `installer_data.json` apontando para ele.

> **Limite importante:** o FileVault está ligado e a chave do volume Data do
> macOS é selada no Secure Enclave. O Linux **não** desbloqueia nem monta o
> volume Data. O acesso aos arquivos do Mac é feito por uma partição **exFAT sem
> FileVault** (`OPENCODE`) montada em `/mnt/mac-share`, ou por USB/rede.
> Não coloque segredos nessa partição.

## O que a imagem contém

| Camada | Conteúdo |
|---|---|
| Base | Fedora Asahi Remix 45 `Minimal` (kernel/m1n1/U-Boot/firmware Asahi do KIWI oficial) |
| OpenCode | RPM `opencode` 2.6.4-1.aarch64 (SHA-256 fixo em `opencode.lock.json`): `/usr/bin/opencode` (Desktop) + `/usr/share/opencode/opencode-cli` |
| Sessão gráfica | `greetd` → `cage -s -- /usr/local/bin/opencode-kiosk` em tty1, autologin como `opencode`; `cage` com troca de VT habilitada |
| Fallback | tty2 com getty normal; login `opencode` (senha inicial `opencode`); `opencode-tui` executa `/usr/share/opencode/opencode-cli` |
| Bibliotecas | Mesa (DRI/EGL/gbm + Vulkan/Asahi), `vulkan-loader`, Wayland, libxkbcommon + `xkeyboard-config`, fontes Noto, libs exigidas pelo RPM (asound, cups, nss, atk, cairo, pango, X11 etc.) |
| Primeiro boot | `opencode-firstboot.service` cria o usuário no sistema instalado (rótulos SELinux corretos), adiciona a linha do exFAT no `/etc/fstab` e marca o primeiro boot |
| Rede/arquivos | NetworkManager + `nmtui`, OpenSSH (desabilitado por padrão), `exfatprogs`, `git`, `rsync`, `nano`, `zram-generator` |

Não há GNOME, KDE, Firefox, LibreOffice, Flatpak ou Xorg completo. O Xwayland
não é incluído; o OpenCode Desktop é um app Wayland (Rune).

## Estrutura

```
tools/asahi/opencode-os/
├── README.md
├── source.lock.json              # commit do kiwi-descriptions f45, imagem Fedora 45, asahi-installer v0.9.2
├── opencode.lock.json            # URL/versão/tamanho/SHA-256 do RPM do OpenCode 2.6.4
├── .github/workflows/asahi-opencode-image.yml
├── build/
│   ├── build-image.sh            # Podman+KIWI (ou modo direto em Fedora aarch64)
│   ├── prepare-description.py    # copia upstream f45 + perfil OpenCode + overlay + RPM
│   ├── opencode-profile.xml      # perfil KIWI "OpenCode" (requer Minimal)
│   ├── configure-image.py        # hook no chroot: instala RPM, habilita serviços
│   └── make-package.py           # raw -> zip (esp/, boot.img, root.img) + installer_data.json
├── overlay/                      # arquivos copiados para /root da imagem
│   ├── etc/greetd/config.toml
│   ├── etc/systemd/system/greetd.service.d/...
│   ├── etc/motd
│   ├── usr/lib/systemd/system/opencode-firstboot.service
│   ├── usr/lib/opencode-os/firstboot.sh
│   ├── usr/local/bin/opencode-kiosk
│   ├── usr/local/bin/opencode-tui
│   └── ...
└── installer/
    ├── bootstrap.sh              # macOS: baixa asahi-installer v0.9.2 e roda com o pacote local
    └── preflight.sh              # somente leitura: sistema, FileVault, espaço, layout
```

## Espaço em disco — leia antes de particionar

O `asahi-installer` usa **38 GB decimais** como reserva mínima de espaço livre
no container APFS (constante `MIN_FREE_OS = psize("38GB")`). Depois da
atualização para o macOS 27.3 há cerca de **129,2 GB livres** no container
(≈ 120 GiB no `df`; verificado em 18/12/2026). Logo, o total que pode ser
retirado do container APFS para **Asahi + exFAT** é `129,2 − 38 ≈ 91 GB`:

| Cenário | exFAT `OPENCODE` | Partição do Asahi | macOS livre depois (APFS) | Viável hoje? |
|---|---:|---:|---:|---|
| **Escolhido: 40 GB Asahi + 17 GB exFAT** | 17 GB | 40 GB | ~72 GB | Sim, com folga |
| 50 GB Asahi + 20 GB exFAT | 20 GB | 50 GB | ~59 GB | Sim |
| 60 GB Asahi + 10 GB exFAT | 10 GB | 60 GB | ~59 GB | Sim |
| 50 GB Asahi + 30 GB exFAT | 30 GB | 50 GB | ~49 GB | Sim |
| 60 GB Asahi + 30 GB exFAT | 30 GB | 60 GB | ~39 GB | Sim, mas no limite |

Sempre rode `./preflight.sh` antes de particionar para recalcular o orçamento
com o estado atual do disco (backups, snapshots e atualizações podem alterar o
espaço livre).

A imagem inicial ocupa ~5–6 GB (Minimal ~4,3 GB + OpenCode/deps ~1,5 GB) e o
Root cresce até o tamanho da partição. Para o uso pedido (OpenCode + ferramentas
+ arquivos), **40–50 GB de Asahi são suficientes**. A alocação escolhida foi
40 GB de Asahi + 17 GB de exFAT; 60 GB + 30 GB agora cabem, mas deixam só ~39 GB
livres no macOS (pouca folga sobre a reserva de 38 GB).

> **Atenção à matemática:** a reserva de 38 GB precisa sobrar **dentro do
> container APFS** depois de reduzir. Se você retirar do APFS apenas o tamanho da
> exFAT, não sobra área livre para o Asahi; é preciso retirar `Asahi + exFAT` de
> uma vez (o instalador confere a reserva se você usar a opção de resize).

### Ordem correta das partições (importante)

1. Fazer backup (Time Machine) e conferir `diskutil list` / `df -h /`.
2. Reduzir o container APFS pelo total `Asahi + exFAT + folga`, criando a
   partição **exFAT `OPENCODE`** logo após o container APFS. O que sobrar
   de espaço não alocado depois da exFAT é a área que o instalador usará.
3. Rodar o `asahi-installer` e escolher **Install an OS into free space** (`f`):
   ele cria as partições do Asahi nessa área livre depois da exFAT (stub APFS
   2,5 GB, EFI, Boot e Root expansível). A exFAT continua acessível ao macOS.

**Alocação escolhida (18/12/2026): 40 GB Asahi + 17 GB exFAT (`OPENCODE`)
= 57 GB.** Com o container em `245,1 GB`, reduza para `188g` (reduz ~57,1 GB) e
crie a exFAT com 17 GB; após a atualização para o macOS 27.3 e o resize sobram
cerca de 67,8 GB livres dentro do container APFS (bem acima da reserva de
38 GB). Rode o `preflight.sh` antes para confirmar o orçamento atual:

```sh
# Confira o identificador do container (disk0s2) e os tamanhos antes.
diskutil list internal
diskutil apfs resizeContainer disk0s2 188g
diskutil addPartition disk0s2 exFAT OPENCODE 17g
diskutil list internal
```

> **Estado em 18/12/2026 (já executado):** container `disk0s2` reduzido para
> `188,0 GB` e partição exFAT `disk0s5` (`OPENCODE`, 17,0 GB) criada logo após
> ele, com **40,1 GB de espaço livre** em seguida para o Asahi. O APFS ficou
> com `67,8 GB` livres (`df -h /`: `63Gi`). Não repita o resize/partição: o
> próximo passo é só rodar `./bootstrap.sh` e escolher a área livre.
>
> **Rótulo exFAT:** o macOS 27.3 rejeita hífen (`OPENCODE-SHARE`) e underscore
> (`OPENCODE_SHARE`) no nome do volume exFAT (`diskutil`/`newfs_exfat` retornam
> `does not appear to be a valid volume name`). Por isso o rótulo usado é
> **`OPENCODE`**, e o `firstboot.sh` monta `LABEL=OPENCODE` em `/mnt/mac-share`.
> Se o volume for recriado no Linux, use exatamente `OPENCODE` (ou ajuste o
> `fstab`).

Se quiser mais tarde 50 GB Asahi + 20 GB exFAT (70 GB no total), o container
iria para `175g` e a exFAT teria `20g` (sobram ~59 GB livres no APFS). Use os
números que o `preflight.sh` mostrar no momento.

No Disk Utility (GUI): selecione o container APFS → **Partition** → `+` → nome
`OPENCODE`, formato **exFAT**: ele divide o espaço livre; reduza o
container APFS primeiro em `Asahi + exFAT` e deixe a exFAT imediatamente após
ele. Não crie outras partições entre a exFAT e o espaço livre restante.

No instalador, na pergunta **"How much space should be allocated to the new OS?"**
(`New OS size`), digite `40G` (ou o tamanho do Asahi escolhido). O instalador
mostra "The new OS will be allocated ..., leaving ... of free space"; a exFAT já
deve existir antes. Se a área livre depois da exFAT for um pouco menor que o
digitado, use `max` ou um valor menor (ex.: `39.5G`). Se quiser os 50–60 GB
originais, primeiro libere espaço e recalcule o novo tamanho do container.

## Passo 1 — gerar o instalador customizado (GitHub Actions arm64)

O build roda KIWI + Podman num runner nativo `ubuntu-24.04-arm`. Não há Podman,
Linux ou e2fsprogs neste Mac, por isso o workflow é a rota escolhida.

1. Crie um repositório **separado** (não envie o dump do alvo nem arquivos de
   `01-enum/02-captures`) contendo apenas esta pasta:

   ```sh
   cd tools/asahi/opencode-os
   git init -b main
   git add .
   git commit -m "OpenCode OS: receita KIWI e instalador"
   git remote add origin git@github.com:<seu-usuario>/opencode-os.git
   git push -u origin main
   ```

   Não há `gh` autenticado neste Mac; crie o repositório vazio pela interface do
   GitHub e faça o push.

2. No GitHub: **Actions → Build OpenCode OS image (Fedora Asahi 45) → Run
   workflow**. O job tem `timeout-minutes: 120`.
3. Baixe o artefato `opencode-os-installer` e monte a pasta de instalação:

   ```sh
   mkdir -p ~/opencode-os-installer/os
   cd ~/opencode-os-installer
   cp <repo>/tools/asahi/opencode-os/installer/bootstrap.sh .
   cp <repo>/tools/asahi/opencode-os/installer/preflight.sh .
   unzip ~/Downloads/opencode-os-installer.zip -d artifact
   # normalmente os arquivos ficam na raiz do artifact; se estiverem em artifact/out:
   cp artifact/installer_data.json .
   cp artifact/*.zip os/
   ```

   O layout final é `bootstrap.sh`, `installer_data.json` e `os/<pacote>.zip`.

O workflow instala `kiwi-cli`, `kiwi-systemdeps-disk-images`, `7zip` etc. em um
container `registry.fedoraproject.org/fedora-minimal@sha256:2126697e…` (Fedora 45,
manifesto arm64 fixado em `source.lock.json`), clona `kiwi-descriptions` no
commit `cfca689...` do branch `f45`, aplica o perfil `OpenCode`, baixa o RPM do
OpenCode e confere o SHA-256 fixo, roda `kiwi-ng --type=oem
--profile=OpenCode`, empacota e envia o zip + manifesto + checksums + logs.

Build local (opcional): numa máquina Linux **aarch64** com `podman`:

```sh
./build/build-image.sh
# saída em ./out/ (o raw intermediário é apagado; defina KEEP_RAW=1 para guardar .raw.zst)
```

## Passo 2 — preflight e verificação no macOS

```sh
cd ~/opencode-os-installer
chmod +x bootstrap.sh preflight.sh
./preflight.sh
./bootstrap.sh --verify-only
```

O `preflight.sh` é somente leitura (sem sudo): mostra macOS, FileVault, SIP,
disco, espaço livre, orçamento e alerta sobre macOS 27.

## Passo 3 — instalar

Com o backup feito e a partição exFAT criada:

```sh
./bootstrap.sh
```

O script:

- confere tamanho e SHA-256 do zip;
- baixa o `asahi-installer` oficial **v0.9.2** (`installer-v0.9.2.tar.gz`, SHA-256
  fixo) e o executa com `sudo`;
- aponta `REPO_BASE` para o diretório extraído do instalador, com
  `installer_data.json` local e um link simbólico `os/<pacote>.zip` para o zip
  verificado (sem duplicar o arquivo). Assim o `asahi-installer` lê o pacote
  local sem baixar nada do CDN do Fedora Asahi (só o instalador e o IPSW de
  firmware 14.8.3).

No menu do instalador:

1. Escolha a ação **Install an OS into free space** (`f`).
2. Escolha o sistema **OpenCode OS (Fedora Asahi Remix 45)**.
3. Escolha a área livre que está **depois da partição `OPENCODE`** (o
   instalador mostra o tamanho livre).
4. Em **"How much space should be allocated to the new OS?"** (`New OS size`),
   digite `40G` (ou `50G` se o orçamento permitir). O instalador mostra quanto
   ficará de espaço não alocado depois; a reserva de 38 GB que importa é a que
   já ficou **dentro do container APFS** após o resize manual (veja a seção de
   espaço).
5. Confirme a senha de administrador e prossiga. O instalador cria o stub APFS de
   2,5 GB, EFI FAT32 500 MB, Boot 1 GB e Root expansível, extrai o pacote e
   configura o boot (`bputil`/`kmutil`).
6. Quando pedir, reinicie pressionando e segurando o botão de energia para
   entrar no **boot picker** e selecione **OpenCode OS** (ou "Fedora Linux").
7. Se o instalador pedir para concluir em 1TR/recovery, siga as telas. O
   instalador 0.9.2 aplica a flag `VolBootable`, necessária para o boot picker
   do macOS 27. Se após uma instalação antiga aparecer a ação `7` = **Fix macOS
   27 boot picker compatibility**, ela pode ser executada; numa instalação nova
   com 0.9.2 não deve ser necessária.

O primeiro boot do OpenCode OS:

- `greetd` inicia o kiosk do OpenCode Desktop em tty1;
- `opencode-firstboot.service` cria o usuário `opencode` (senha inicial
  `opencode`) e adiciona a linha da partição exFAT em `/etc/fstab`;
- em tty2 (`Ctrl+Alt+F2`) faça login como `opencode`, troque a senha com
  `passwd` e use `opencode-tui` como fallback;
- copie os arquivos desejados do macOS para o volume `OPENCODE` (aparece
  no Finder) antes de reiniciar; no Linux eles ficam em `/mnt/mac-share`.

## Segurança e limitações conhecidas

- **FileVault/SEP**: o Linux não lê o volume Data do macOS. A exFAT é sem
  criptografia; não guarde segredos nela.
- **RPM do OpenCode sem assinatura**: o build verifica o SHA-256 fixo antes de
  instalar e só relaxa `localpkg_gpgcheck` para esse RPM local; os pacotes
  Fedora/Asahi continuam verificados por assinatura (`rpm-check-signatures=true`).
- **Senha inicial**: `opencode` é pública por documentação. Troque logo após o
  primeiro login; o SSH fica desabilitado por padrão.
- **OpenCode Desktop**: app Wayland/Rune; exige `libwayland-client`, `libxkbcommon`
  e `libvulkan.so.1` em runtime (carregados via `dlopen`, não aparecem no
  `Requires` do RPM). Por isso o perfil inclui `vulkan-loader`,
  `mesa-vulkan-drivers` (Asahi/Honeykrisp; lavapipe como fallback) e
  `xkeyboard-config`, além do compositor `cage`. Se algo falhar na sessão
  gráfica, o `opencode-cli` em tty2 é o fallback. Com 8 GB de RAM compartilhados
  com a GPU, o Desktop pode ficar apertado em projetos grandes; o zram ajuda,
  mas o CLI é mais leve.
- **Sem seletor de arquivos via portal**: não há `xdg-desktop-portal` nem
  navegador externo na imagem; se o Desktop tentar abrir um portal/URL, pode
  falhar silenciosamente. Prefira digitar o caminho do projeto em
  `/mnt/mac-share` ou use o CLI em tty2.
- **macOS 27.3**: suportado pelo instalador 0.9.2 e pelo kernel Asahi ≥ 7.0.12
  (COPR `@asahi/kernel` f45 está em 7.3.4 no momento deste plano). O instalador
  escolhe o IPSW 14.8.3 para firmware independentemente do macOS instalado. Se o
  instalador recusar o firmware do 27.3 ou o `bless` der Code 112, o fallback
  conservador é atualizar para 26.7.4 e repetir; atualizações de firmware são
  permanentes.
- **Build não testado localmente**: não há Podman/Linux/e2fsprogs neste Mac. O
  primeiro build precisa rodar no Actions (ou Fedora aarch64) e a imagem precisa
  ser validada no hardware; o workflow registra logs do KIWI e o
  `image-inputs.json` (hashes da receita/RPM).
- **Fedora repos vivos**: o KIWI resolve os pacotes Fedora/Asahi do dia do build
  (não há snapshot); os logs listam as versões instaladas. O kernel Asahi do
  COPR no momento da pesquisa é 7.3.4.
- **Não altera o macOS antes do instalador**: `preflight.sh` e `bootstrap.sh
  --verify-only` são somente leitura. O redimensionamento/particionamento só
  ocorre quando você executa `bootstrap.sh` e confirma no `asahi-installer`.
- **`opencode` executável**: a sessão kiosk roda `/usr/bin/opencode`; se o
  pacote upstream mudar o caminho, o build falha explicitamente em
  `configure-image.py` (verificação de `/usr/bin/opencode` e
  `/usr/share/opencode/opencode-cli`) em vez de gerar imagem quebrada.
- **Xwayland ausente**: o OpenCode Desktop é Wayland; se algum recurso dele
  depender de X11, ele não funcionará no kiosk. O fallback CLI não depende de
  display.

## Verificação rápida dos artefatos gerados

O build deve produzir em `out/`:

- `opencode-os-YYYYMMDD.zip` — `esp/`, `boot.img`, `root.img`, `fedora.icns`;
- `installer_data.json` — entrada `OpenCode OS (Fedora Asahi Remix 45)`, com
  `sha256`, `size` e partições EFI/Boot/Root (`volume_id` do ESP);
- `SHA256SUMS` — checksums do zip e do manifesto;
- `logs/` — `.packages`, `.changes`, `kiwi.result.json`, `image-root.log`.

O `bootstrap.sh` só aceita um pacote cujo tamanho e SHA-256 batem com o
`installer_data.json`.
