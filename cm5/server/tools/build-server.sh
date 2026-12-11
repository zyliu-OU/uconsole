#!/bin/bash
# Build "uConsole Ubuntu 26.04.1 CM5 Server" from:
#   * Canonical's ubuntu-26.04.1-preinstalled-server-arm64+raspi.img.xz (userspace)
#   * the published CM5 Public V1 desktop image (verified uConsole hardware stack:
#     boot partition with Rex 7.1.4-v8+ kernel/DTBs/overlays, matching modules)
# Everything is copied as LIVE files into newly created filesystems inside a new
# regular image file. No physical disk is written; no EEPROM is touched.
#
# Usage: sudo bash build-server.sh [BASE_DIRECTORY]
#   BASE_DIRECTORY defaults to the parent of this tools directory and must contain
#   input/ubuntu-26.04.1-preinstalled-server-arm64+raspi.img.xz, input/SHA256SUMS
#   and input/donor-cm5-public-V1.img.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
export LC_ALL=C
tooling=$(cd -- "$(dirname -- "$0")" && pwd)
base=$(realpath "${1:-$tooling/..}")
[[ $EUID == 0 ]] || { echo 'Run with sudo.' >&2; exit 1; }

name=uconsole-ubuntu-26.04.1-CM5-server
server_xz=$base/input/ubuntu-26.04.1-preinstalled-server-arm64+raspi.img.xz
donor=$base/input/donor-cm5-public-V1.img
donor_sha=122a51770a242ab48986ed4f8802b574559eebc5710abbd654ca82e15049e996
disk_id=5e4c0005
image_bytes=$((6 * 1024 * 1024 * 1024))      # 6 GiB; root grows to card size on first boot
boot_start=2048 boot_size=1048576
root_start=$((boot_start + boot_size))
root_size=$((image_bytes / 512 - root_start))
kver=7.1.4-v8+
kver16k=7.1.4-v8-16k+
extra_packages=(network-manager bluez alsa-utils rfkill iw)
held_packages=(linux-firmware-raspi linux-image-7.0.0-1017-raspi linux-image-raspi
               linux-main-modules-zfs-7.0.0-1017-raspi linux-modules-7.0.0-1017-raspi)

for cmd in unshare losetup mount umount rsync mkfs.vfat mkfs.ext4 sfdisk python3 chroot \
           systemctl zstd fdtoverlay fdtget xz sha256sum fsck.fat e2fsck blkid fstrim cmp; do
    command -v "$cmd" >/dev/null || { echo "Missing host tool: $cmd" >&2; exit 1; }
done
if [[ $(uname -m) != aarch64 ]]; then
    grep -q '^enabled' /proc/sys/fs/binfmt_misc/qemu-aarch64 &&
    grep -q '^flags:.*F' /proc/sys/fs/binfmt_misc/qemu-aarch64 ||
        { echo 'qemu-aarch64 binfmt with F flag is required on non-ARM64 hosts' >&2; exit 1; }
fi
[[ -f $server_xz && -f $base/input/SHA256SUMS && -f $donor && ! -b $donor ]] ||
    { echo "Missing inputs under $base/input" >&2; exit 1; }

if [[ ${UCONSOLE_PRIVATE_BUILD:-0} != 1 ]]; then
    exec unshare --mount --propagation private env UCONSOLE_PRIVATE_BUILD=1 bash "$0" "$base"
fi

stage=$(mktemp -d "$base/.server-stage-$(date +%Y%m%dT%H%M%S)-XXXXXX")
exec > >(tee "$stage/build.log") 2>&1
echo "STAGING=$stage"
mkdir "$stage"/{server-root,server-boot,donor-root,donor-boot,new-root,new-boot}

echo '== Verifying inputs'
gpg_out=$(gpgv --keyring /usr/share/keyrings/ubuntu-archive-keyring.gpg "$base/input/SHA256SUMS.gpg" "$base/input/SHA256SUMS" 2>&1) &&
    [[ $gpg_out == *'Good signature'* ]] || { printf '%s\n' "$gpg_out" >&2; echo 'Ubuntu SHA256SUMS signature not verified' >&2; exit 1; }
echo 'Ubuntu SHA256SUMS signature: good'
(cd "$base/input" && grep ' \*ubuntu-26.04.1-preinstalled-server-arm64+raspi.img.xz$' SHA256SUMS | sha256sum -c -)
echo "$donor_sha  $donor" | sha256sum -c -
xz -dc -T0 "$server_xz" > "$stage/server-source.img"

loops=() mounts=()
cleanup() {
    local failed=0
    set +e
    for ((i=${#mounts[@]}-1; i>=0; i--)); do
        if mountpoint -q "${mounts[i]}"; then umount "${mounts[i]}" || umount -l "${mounts[i]}" || failed=1; fi
    done
    if ((failed)); then
        echo "Unmount failed; staging retained at $stage" >&2
        return 1
    fi
    for loop in "${loops[@]}"; do losetup -d "$loop" || failed=1; done
    return "$failed"
}
trap cleanup EXIT
mnt() { mount "$@"; mounts+=("${@: -1}"); }
attach() {
    local mode=$1 img=$2 loop
    if [[ $mode == ro ]]; then loop=$(losetup --find --show --read-only --partscan "$img")
    else loop=$(losetup --find --show --partscan "$img"); fi
    loops+=("$loop")
    for ((w=0; w<100; w++)); do [[ -b ${loop}p2 ]] && break; sleep .1; done
    [[ -b ${loop}p1 && -b ${loop}p2 ]] || { echo "Partitions missing on $loop" >&2; exit 1; }
    attached=$loop
}

attach ro "$stage/server-source.img"; sl=$attached
mnt -o ro,noload "${sl}p2" "$stage/server-root"
mnt -o ro "${sl}p1" "$stage/server-boot"
attach ro "$donor"; dl=$attached
mnt -o ro,noload "${dl}p2" "$stage/donor-root"
mnt -o ro "${dl}p1" "$stage/donor-boot"

# Sanity: the expected inputs.
grep -aqF 'Linux version 7.1.4-v8+' "$stage/donor-boot/kernel8.img"
[[ -f $stage/donor-root/usr/lib/modules/$kver/modules.dep ]]
grep -q 'VERSION_ID="26.04"' "$stage/server-root/etc/os-release"
[[ ! -e $stage/server-root/etc/ssh/ssh_host_rsa_key ]] || { echo 'Server source unexpectedly has host keys' >&2; exit 1; }

echo '== Creating fresh image'
image=$stage/$name.img
truncate -s "$image_bytes" "$image"
sfdisk "$image" <<PARTITIONS
label: dos
label-id: 0x$disk_id
unit: sectors

start=$boot_start,size=$boot_size,type=c,bootable
start=$root_start,size=$root_size,type=83
PARTITIONS
attach rw "$image"; nl=$attached
mkfs.vfat -F 32 -n system-boot "${nl}p1"
mkfs.ext4 -F -L writable -E lazy_itable_init=0,lazy_journal_init=0 "${nl}p2"
root=$stage/new-root
mnt "${nl}p2" "$root"
mkdir -p "$root/boot/firmware"

echo '== Copying Ubuntu Server root (live files)'
rsync -aHAXx --numeric-ids "$stage/server-root/" "$root/"
mnt "${nl}p1" "$root/boot/firmware"

echo '== Transplanting uConsole CM5 hardware stack from Public V1'
# Boot partition: complete, flat, already validated in Public V1 (kernel8.img under [pi5]).
rsync -rt --exclude='/current/***' --exclude='/new/***' --exclude='/user-data' --exclude='/meta-data' \
    --exclude='/network-config' --exclude='/autoboot.txt' --exclude='/config.txt.*' \
    "$stage/donor-boot/" "$root/boot/firmware/"
for rel in config.txt kernel8.img kernel_2712.img bcm2712-rpi-cm5l-cm4io.dtb \
           overlays/clockworkpi-uconsole-cm5.dtbo overlays/vc4-kms-v3d-pi5.dtbo \
           overlays/audremap.dtbo overlays/audremap-pi5.dtbo; do
    cmp "$stage/donor-boot/$rel" "$root/boot/firmware/$rel"
done
python3 - "$root/boot/firmware/cmdline.txt" "$disk_id" <<'PY'
import sys
path, disk = sys.argv[1], sys.argv[2]
args = open(path).read().split()
args = [a for a in args if not a.startswith('root=') and a not in {'quiet', 'splash'}]
args.insert(args.index('rootfstype=ext4'), f'root=PARTUUID={disk}-02')
assert 'console=tty1' in args
open(path, 'w').write(' '.join(args) + '\n')
PY
cat "$root/boot/firmware/cmdline.txt"
# Matching kernel modules and kernel metadata.
for k in "$kver" "$kver16k"; do
    rsync -aHAX --numeric-ids "$stage/donor-root/usr/lib/modules/$k" "$root/usr/lib/modules/"
    for f in config System.map vmlinuz; do
        cp -a "$stage/donor-root/boot/$f-$k" "$root/boot/"
    done
done
rsync -rlnc --delete --out-format='%i %n' "$stage/donor-root/usr/lib/modules/$kver/" "$root/usr/lib/modules/$kver/" > "$stage/module-comparison.txt"
[[ ! -s $stage/module-comparison.txt ]] || { echo 'Transplanted module tree differs' >&2; exit 1; }

echo '== Base configuration (before package changes)'
python3 "$tooling/configure-server.py" "$root" "$tooling" pre-apt

echo '== Installing server additions in ARM64 chroot'
mnt --bind /dev "$root/dev"
mnt -t devpts devpts "$root/dev/pts"
mnt -t proc proc "$root/proc"
mnt -t sysfs sysfs "$root/sys"
mnt -t tmpfs tmpfs "$root/run"
# DNS only through tmpfs /run; nothing from the host is written into the image.
mkdir -p "$root/run/systemd/resolve"
cp -L /etc/resolv.conf "$root/run/systemd/resolve/stub-resolv.conf"
[[ -L $root/etc/resolv.conf ]] || { echo 'Expected /etc/resolv.conf symlink in server image' >&2; exit 1; }
printf '#!/bin/sh\nexit 101\n' > "$root/usr/sbin/policy-rc.d"
chmod 0755 "$root/usr/sbin/policy-rc.d"
in_root() { chroot "$root" /usr/bin/env DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@" < /dev/null; }
in_root apt-mark hold "${held_packages[@]}"
in_root apt-get update
in_root apt-get install -y --no-install-recommends "${extra_packages[@]}"
in_root apt-get clean
[[ -z $(in_root dpkg --audit) ]] || { in_root dpkg --audit; exit 1; }
rm -f "$root/usr/sbin/policy-rc.d"
for m in run sys proc dev/pts dev; do umount "$root/$m"; done

echo '== Realtek firmware (uncompressed copies required by 7.1.4-v8+)'
python3 "$tooling/refresh-firmware.py" --root "$root" --strict-sizes
for rel in rtw89/rtw8851b_fw-1.bin rtw89/rtw8851b_fw.bin rtl_bt/rtl8851bu_fw.bin rtl_bt/rtl8851bu_config.bin; do
    cmp "$stage/donor-root/usr/lib/firmware/$rel" "$root/usr/lib/firmware/$rel"
done
echo 'Firmware bytes identical to Public V1 hardware stack.'

echo '== Server configuration, units and cleanup'
python3 "$tooling/configure-server.py" "$root" "$tooling" post-apt
systemctl --root="$root" enable uconsole-firstboot.service uconsole-expand-root.service \
    uconsole-speaker.service uconsole-ssh-keygen.service bluetooth.service \
    NetworkManager.service
# Keep Ubuntu's socket-activated sshd; enable it only if neither form is enabled.
if ! systemctl --root="$root" is-enabled -q ssh.socket && ! systemctl --root="$root" is-enabled -q ssh.service; then
    systemctl --root="$root" enable ssh.socket
fi
systemctl --root="$root" disable systemd-networkd.service systemd-networkd.socket \
    systemd-networkd-wait-online.service 2>/dev/null || true
for unit in rpi-eeprom-update.service ModemManager.service piboot-try-validate.service \
            systemd-networkd-wait-online.service; do
    systemctl --root="$root" mask "$unit"
done
systemctl --root="$root" set-default multi-user.target

echo '== Offline validation'
python3 "$tooling/validate-server.py" "$root" "$root/boot/firmware" "$stage"

fstrim -v "$root/boot/firmware" || true
fstrim -v "$root"
sync
umount "$root/boot/firmware"
umount "$root"
fsck.fat -n "${nl}p1" | tee "$stage/fsck-fat.log"
e2fsck -fn "${nl}p2" | tee "$stage/fsck-ext4.log"
blkid "${nl}p1" "${nl}p2" | tee "$stage/filesystem-identities.txt"
[[ $(blkid -s PARTUUID -o value "${nl}p2") == $disk_id-02 ]]
cleanup
loops=() mounts=()
trap - EXIT
rm -f "$stage/server-source.img"
python3 - "$stage/offline-validation.json" <<'PY'
import json, sys
p = sys.argv[1]; r = json.load(open(p))
r['fresh_filesystems'] = True
r['unmounted_fat_ext4_checks_passed'] = True
r['hardware_tested'] = False
json.dump(r, open(p, 'w'), indent=2); open(p, 'a').write('\n')
PY
cp "$tooling"/{README.md,HARDWARE-CHECKLIST.md} "$stage/"
chmod 0755 "$stage"
chmod -R a+rX "$stage"
echo "Image built: $image"
echo "Next: sudo bash '$tooling/package-server.sh' '$stage'"
