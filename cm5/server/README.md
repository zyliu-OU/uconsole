# uConsole Ubuntu 26.04.1 CM5 — Server edition

[Back to CM5](../README.md)

Headless/console Ubuntu Server 26.04.1 for ClockworkPi uConsole with Raspberry Pi CM5.
No desktop, no GDM. It boots to a text console (multi-user.target).

**[Download CM5 Server V1](https://github.com/zyliu-OU/uconsole/releases/tag/cm5-server-v1)** — `uconsole-ubuntu-26.04.1-CM5-server.img.xz`
(SHA256 `f980af6f7f9fc73bda16a3f50e070330fcd31a414949809d14275e6d1083d59f`).

**Status: experimental. Built and validated offline only; not yet boot-tested on CM5 hardware.**

## What it is made from

- **Userspace:** Canonical `ubuntu-26.04.1-preinstalled-server-arm64+raspi.img.xz`
  (SHA256 and Ubuntu signature verified at build time). Packages added:
  `network-manager bluez alsa-utils rfkill iw`.
- **uConsole hardware stack:** copied unchanged from the published
  [CM5 Public V1](https://github.com/zyliu-OU/uconsole/tree/main/cm5) desktop image:
  the boot partition (Rex `7.1.4-v8+` `kernel8.img`, CM5 DTB, `clockworkpi-uconsole-cm5`
  and display/audio overlays, `config.txt`) and the matching `7.1.4-v8+` and
  `7.1.4-v8-16k+` module trees. The four uncompressed Realtek `3625:010b` Wi-Fi/BT
  firmware blobs are regenerated from the image's own package and are byte-identical
  to Public V1's. GPIO11 speaker amplifier service is included.

## Flash

6 GiB image; any 8 GB or larger card. Flash the `.img.xz` unchanged (Raspberry Pi Imager:
"Use custom", **no** OS customisation — cloud-init is disabled in this image).

## First boot

1. The root partition grows to fill the card.
2. tty1 asks for an administrator username and password (no preset account). If
   interrupted, the next boot resumes the same pending account.
3. A normal console login appears. Root stays locked.

Connect Wi-Fi:

```bash
sudo nmtui                       # menu-driven
# or
nmcli device wifi list
sudo nmcli device wifi connect "SSID" --ask
ip -br addr                      # find the address for SSH
```

## SSH

`openssh-server` is installed and **enabled** (Ubuntu's socket activation). Host keys are
generated on first boot, unique per device; the first-boot screen prints their
fingerprints. Password authentication works for your administrator account. For
key-only access, add your key to `~/.ssh/authorized_keys`, then create
`/etc/ssh/sshd_config.d/10-keys-only.conf` with `PasswordAuthentication no`.
To turn SSH off: `sudo systemctl disable --now ssh.socket ssh.service`.

## Networking

Netplan hands everything to NetworkManager (`/etc/netplan/01-network-manager.yaml`);
`systemd-networkd` and its wait-online service are disabled so boot does not stall
without Ethernet. ModemManager is masked (no 4G/GNSS support claimed).

## Updates and kernel maintenance

Ordinary `sudo apt update && sudo apt upgrade` is fine. The stock Raspberry Pi kernel
packages are held, and an APT pin blocks `linux-image-*`, `linux-modules-*`,
`linux-raspi*`, `linux-firmware-raspi` and `flash-kernel`, so updates cannot replace the
matched uConsole kernel/DTB set. Residual flash-kernel hooks are disabled. The custom
kernel does **not** receive Ubuntu kernel security updates.

The kernel cannot load compressed firmware. After `linux-firmware-realtek` updates run:

```bash
sudo /usr/local/sbin/uconsole-refresh-realtek-firmware
```

Automatic EEPROM updating is masked. CM5 EEPROM state is separate from this image (see
the Public V1 README for the recovery notes).

## Console font

The 5" panel makes the default console font small. To enlarge it:
`sudo dpkg-reconfigure console-setup` (e.g. Terminus 12x24 or 16x32).

## Building

On an x86_64 or ARM64 Linux host with `qemu-aarch64` binfmt (F flag), `rsync`,
`dosfstools`, `e2fsprogs`, `device-tree-compiler`, `zstd`, `xz-utils`, network access:

```bash
sudo bash tools/build-server.sh            # -> .server-stage-*/uconsole-ubuntu-26.04.1-CM5-server.img
sudo bash tools/package-server.sh .server-stage-XXXX
```

Inputs in `input/`: the Ubuntu server `.img.xz` + `SHA256SUMS`, and
`donor-cm5-public-V1.img` (decompressed CM5 Public V1 release image, SHA256
`122a5177…e996`). The build never writes to a physical disk or EEPROM.
Kernel source/licences: see the Public V1 release (`uconsole-CM5-public-V1-kernel-source.tar.gz`)
and `tools/licences/`. Offline validation reports from the build are in `validation/`;
the hardware checklist is [HARDWARE-CHECKLIST.md](HARDWARE-CHECKLIST.md).

The image is published as a release asset, not stored in git; this directory holds the build tooling.
