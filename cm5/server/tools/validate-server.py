#!/usr/bin/python3
"""Offline checks for the uConsole CM5 Ubuntu Server image. Not a hardware boot test."""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from package_integrity import load_diversions, checksum_path

root, boot, stage = map(Path, sys.argv[1:])
spec = importlib.util.spec_from_file_location('firmware', Path(__file__).with_name('refresh-firmware.py'))
firmware = importlib.util.module_from_spec(spec)
spec.loader.exec_module(firmware)
assert os.path.ismount(root) and os.path.ismount(boot)
checks = []
KVER = '7.1.4-v8+'


def check(ok, description):
    if not ok:
        raise ValueError('FAILED: ' + description)
    checks.append(description)
    print('PASS:', description)


def systemctl(*args):
    return subprocess.run(['systemctl', f'--root={root}', *args], capture_output=True, text=True)


# --- Boot / kernel / hardware stack (same criteria as CM5 Public V1) ---
config = (boot / 'config.txt').read_text()
sections = re.split(r'^\[([^]]+)\]\s*$', config, flags=re.M)
pi5 = sections[sections.index('pi5') + 1]
check(re.search(r'^kernel=kernel8\.img\s*$', pi5, re.M), 'pi5 selects kernel8.img')
check('include ' not in config and 'os_prefix=' not in config and 'initramfs ' not in config,
      'no included config, OS prefix or explicit initramfs')
check(not (boot / 'current').exists() and not (boot / 'autoboot.txt').exists(), 'no piboot-try/tryboot layout on boot partition')
check(b'Linux version ' + KVER.encode() in (boot / 'kernel8.img').read_bytes(), f'kernel8.img is {KVER}')
check((root / f'usr/lib/modules/{KVER}/modules.dep').is_file(), 'matching module dependency database')
driver = root / f'usr/lib/modules/{KVER}/kernel/drivers/net/wireless/realtek/rtw89/rtw89_8851bu.ko.xz'
module = subprocess.run(['xz', '-dc', str(driver)], check=True, capture_output=True).stdout
check(f'vermagic={KVER}'.encode() in module, 'USB Wi-Fi module vermagic matches kernel')
check('# CONFIG_FW_LOADER_COMPRESS is not set' in (root / f'boot/config-{KVER}').read_text(),
      'kernel requires uncompressed firmware (documented)')
dtb = stage / 'cm5-combined.dtb'
subprocess.run(['fdtoverlay', '-i', str(boot / 'bcm2712-rpi-cm5l-cm4io.dtb'), '-o', str(dtb),
                str(boot / 'overlays/vc4-kms-v3d-pi5.dtbo'),
                str(boot / 'overlays/clockworkpi-uconsole-cm5.dtbo')], check=True)
compatible = subprocess.run(['fdtget', str(dtb), '/', 'compatible'], check=True, capture_output=True, text=True).stdout
check('brcm,bcm2712' in compatible, 'display and CM5 overlays apply to BCM2712 DTB offline')
for rel, size in firmware.FILES.items():
    p = root / 'usr/lib/firmware' / rel
    source = firmware.resolve_inside(root, 'usr/lib/firmware/' + rel + '.zst')
    data = subprocess.run(['zstd', '-qdc', str(source)], check=True, capture_output=True).stdout
    check(p.read_bytes() == data and len(data) == size, f'{rel}: uncompressed bytes match package')
    st = p.stat()
    check(st.st_uid == 0 and st.st_gid == 0 and st.st_mode & 0o777 == 0o644, f'{rel}: root 0644')
check((root / 'usr/bin/pinctrl').is_file(), 'pinctrl present for speaker amplifier')
cmdline = (boot / 'cmdline.txt').read_text().split()
disk_id = re.search(r'root=PARTUUID=([0-9a-f]{8})-02', ' '.join(cmdline))
check(disk_id, 'cmdline uses root PARTUUID')
check('console=tty1' in cmdline and not {'quiet', 'splash'} & set(cmdline), 'boot messages visible on tty1')
fstab = (root / 'etc/fstab').read_text()
check('LABEL=writable / ext4' in fstab and 'LABEL=system-boot /boot/firmware vfat' in fstab, 'fstab uses filesystem labels')

# --- Server role ---
check(os.readlink(root / 'etc/systemd/system/default.target').endswith('multi-user.target'), 'default target is multi-user (no GUI)')
for service in ['uconsole-firstboot', 'uconsole-expand-root', 'uconsole-speaker', 'uconsole-ssh-keygen',
                'bluetooth', 'NetworkManager']:
    r = systemctl('is-enabled', service + '.service')
    check(r.returncode == 0 and r.stdout.strip() == 'enabled', service + ' enabled')
ssh_enabled = any(systemctl('is-enabled', u).stdout.strip() == 'enabled' for u in ['ssh.socket', 'ssh.service'])
check(ssh_enabled and not (root / 'etc/systemd/system/ssh.service').is_symlink(), 'SSH enabled and not masked')
for service in ['rpi-eeprom-update', 'ModemManager', 'piboot-try-validate', 'systemd-networkd-wait-online']:
    p = root / f'etc/systemd/system/{service}.service'
    check(p.is_symlink() and os.readlink(p) == '/dev/null', service + ' masked')
check(systemctl('is-enabled', 'systemd-networkd.service').stdout.strip() != 'enabled', 'systemd-networkd not enabled')
for binary in ['usr/bin/nmcli', 'usr/bin/nmtui', 'usr/bin/bluetoothctl', 'usr/sbin/sshd', 'usr/bin/ssh-keygen',
               'usr/bin/amixer', 'usr/bin/growpart', 'usr/sbin/resize2fs']:
    check((root / binary).is_file(), binary + ' present')
check('renderer: NetworkManager' in (root / 'etc/netplan/01-network-manager.yaml').read_text(), 'netplan hands networking to NetworkManager')
check(len(list((root / 'etc/netplan').iterdir())) == 1, 'no other netplan config')
check((root / 'etc/cloud/cloud-init.disabled').exists() and not (boot / 'user-data').exists(), 'cloud-init disabled, no seed files')

# --- Identity / privacy ---
passwd = (root / 'etc/passwd').read_text().splitlines()
check(not any(1000 <= int(l.split(':')[2]) < 65534 for l in passwd), 'no preset human account')
shadow = dict((l.split(':')[0], l.split(':')[1]) for l in (root / 'etc/shadow').read_text().splitlines())
check(shadow['root'].startswith(('!', '*')), 'root locked')
check(not any((root / 'home').iterdir()), 'home empty')
check((root / 'etc/machine-id').stat().st_size == 0, 'machine-id empty')
check(not (root / 'var/lib/systemd/random-seed').exists(), 'no random seed')
check(not list(root.glob('etc/ssh/ssh_host_*')), 'no SSH host keys (generated per device)')
check(not (root / 'var/lib/uconsole/setup-complete').exists(), 'no setup-complete marker')
check('ConditionPathExists=/var/lib/uconsole/setup-complete' in
      (root / 'etc/systemd/system/getty@tty1.service.d/firstboot.conf').read_text(), 'tty1 getty waits for setup')
check(not any((root / 'etc/NetworkManager/system-connections').iterdir()), 'no Wi-Fi profiles')
check(os.path.islink(root / 'etc/resolv.conf'), 'resolv.conf remains distro symlink')

# --- Packages ---
packages = {}
for block in (root / 'var/lib/dpkg/status').read_text().split('\n\n'):
    f = dict(l.split(': ', 1) for l in block.splitlines() if ': ' in l and not l.startswith(' '))
    if f.get('Status', '').endswith('ok installed'):
        packages[f['Package']] = f
for name in ['gdm3', 'gnome-shell', 'ubuntu-desktop', 'ubuntu-desktop-raspi', 'flash-kernel', 'initramfs-tools']:
    check(name not in packages, 'absent: ' + name)
for name in ['ubuntu-server', 'ubuntu-server-raspi', 'network-manager', 'bluez', 'openssh-server']:
    check(name in packages, 'installed: ' + name)
for name in ['linux-firmware-raspi', 'linux-image-7.0.0-1017-raspi', 'linux-image-raspi',
             'linux-main-modules-zfs-7.0.0-1017-raspi', 'linux-modules-7.0.0-1017-raspi']:
    check(packages[name]['Status'].startswith('hold '), name + ' held')
for name in ['etc/kernel/postinst.d/zz-flash-kernel', 'etc/kernel/postrm.d/zz-flash-kernel',
             'etc/initramfs/post-update.d/flash-kernel']:
    check(not (root / name).exists(), 'inactive legacy hook: ' + name)

changes, diversion_checks = [], []
diversions = load_diversions(root)
reviewed = {'etc/hostname': 'generic hostname', 'etc/hosts': 'generic host mapping',
            'etc/fstab': 'fresh filesystem labels',
            'etc/kernel/postinst.d/zz-flash-kernel': 'disabled residual flash hook',
            'etc/kernel/postrm.d/zz-flash-kernel': 'disabled residual flash hook',
            'etc/initramfs/post-update.d/flash-kernel': 'disabled residual flash hook'}
for manifest in (root / 'var/lib/dpkg/info').glob('*.md5sums'):
    package = manifest.name.removesuffix('.md5sums')
    for line in manifest.read_text().splitlines():
        if not line.strip():
            continue
        expected, rel = line.split(maxsplit=1)
        checked = checksum_path(package, rel, diversions)
        p = firmware.resolve_inside(root, checked) if (root / checked).is_symlink() else root / checked
        actual = hashlib.md5(p.read_bytes()).hexdigest() if p.is_file() else 'MISSING'
        if checked != rel:
            diversion_checks.append({'manifest': manifest.name, 'path': rel, 'checked_path': checked,
                                     'checksum_matches': actual == expected})
        if actual != expected:
            changes.append({'manifest': manifest.name, 'path': rel, 'actual': actual,
                            'reviewed_reason': reviewed.get(rel)})
(stage / 'package-integrity.json').write_text(json.dumps(changes, indent=2) + '\n')
(stage / 'package-diversion-checks.json').write_text(json.dumps(diversion_checks, indent=2) + '\n')
inventory = [{'package': n, 'version': f['Version'], 'status': f['Status']} for n, f in sorted(packages.items())]
(stage / 'package-inventory.json').write_text(json.dumps(inventory, indent=2) + '\n')
review_complete = all(x['reviewed_reason'] for x in changes)
for x in changes:
    print(('REVIEWED: ' if x['reviewed_reason'] else 'NEEDS REVIEW: ') + x['manifest'] + ' ' + x['path'])
result = {'checks_passed': True, 'checks': checks, 'hardware_tested': False,
          'package_integrity_review_complete': review_complete, 'package_changes': len(changes),
          'packages_installed': len(packages)}
(stage / 'offline-validation.json').write_text(json.dumps(result, indent=2) + '\n')
print(f'{len(checks)} checks passed; package changes: {len(changes)}; review complete: {review_complete}')
