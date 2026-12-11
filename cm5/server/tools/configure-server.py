#!/usr/bin/python3
"""Configure a freshly copied Ubuntu Server root for uConsole CM5.

Usage: configure-server.py ROOT TOOLING pre-apt|post-apt
Runs only against a mounted staging root named new-root.
"""
import os
import shutil
import sys
from pathlib import Path

root, tooling, phase = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
assert root.name == 'new-root' and os.path.ismount(root)
assert phase in {'pre-apt', 'post-apt'}
HOSTNAME = 'uconsole-cm5'


def write(name, text, mode=0o644):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.is_symlink():
        p.unlink()
    p.write_text(text)
    p.chmod(mode)
    os.chown(p, 0, 0)


def remove(name):
    p = root / name
    if p.is_symlink() or p.is_file():
        p.unlink()
    elif p.exists():
        assert not os.path.ismount(p)
        shutil.rmtree(p)


def mkdir(name, mode=0o755, uid=0, gid=0):
    p = root / name
    p.mkdir(parents=True, exist_ok=True)
    p.chmod(mode)
    os.chown(p, uid, gid)


def empty_dir(name):
    p = root / name
    if p.exists():
        for child in p.iterdir():
            remove(str(child.relative_to(root)))


if phase == 'pre-apt':
    # Block every stock kernel/boot-stack replacement before apt runs at all.
    write('etc/apt/preferences.d/uconsole-hardware-stack', '''# uConsole CM5: Rex 7.1.4-v8+ boot files/modules are maintained together.
Package: linux-image-* linux-modules-* linux-main-modules-* linux-raspi* linux-generic* linux-firmware-raspi flash-kernel
Pin: version *
Pin-Priority: -1
''')
    # flash-kernel is not installed; its residual hooks must never touch /boot/firmware.
    for name in ['etc/kernel/postinst.d/zz-flash-kernel', 'etc/kernel/postrm.d/zz-flash-kernel',
                 'etc/initramfs/post-update.d/flash-kernel']:
        p = root / name
        if p.exists():
            write('usr/share/uconsole/disabled-hooks/' + name.replace('/', '__'), p.read_text(), 0o644)
            remove(name)
    write('etc/hostname', HOSTNAME + '\n')
    write('etc/hosts', f'127.0.0.1 localhost\n127.0.1.1 {HOSTNAME}\n'
                       '::1 localhost ip6-localhost ip6-loopback\n'
                       'ff02::1 ip6-allnodes\nff02::2 ip6-allrouters\n')
    print('pre-apt configuration applied')
    sys.exit(0)

# ---------------------------------------------------------------- post-apt
write('etc/fstab', 'LABEL=writable / ext4 defaults,noatime 0 1\n'
                   'LABEL=system-boot /boot/firmware vfat defaults,umask=0077 0 2\n')
write('etc/machine-id', '')
remove('var/lib/dbus/machine-id')
(root / 'var/lib/dbus').mkdir(parents=True, exist_ok=True)
(root / 'var/lib/dbus/machine-id').symlink_to('/etc/machine-id')
write('etc/machine-info', 'PRETTY_HOSTNAME=uConsole CM5 Server\n')

# Provisioning: local tty account setup, not cloud-init.
write('etc/cloud/cloud-init.disabled', '')
for name in ['user-data', 'meta-data', 'network-config']:
    remove('boot/firmware/' + name)

# Networking: NetworkManager (nmcli/nmtui) for Wi-Fi; systemd-networkd unused.
mkdir('etc/netplan')
empty_dir('etc/netplan')
write('etc/netplan/01-network-manager.yaml',
      'network:\n  version: 2\n  renderer: NetworkManager\n', 0o600)
# Let NetworkManager manage every device (Ubuntu Server would leave them unmanaged).
write('etc/NetworkManager/conf.d/10-globally-managed-devices.conf', '')
mkdir('etc/NetworkManager/system-connections', 0o700)

# First-boot units and helpers.
mkdir('usr/local/sbin')
for name in ['uconsole-firstboot', 'uconsole-expand-root']:
    write('usr/local/sbin/' + name, (tooling / name).read_text(), 0o755)
    write('etc/systemd/system/' + name + '.service', (tooling / (name + '.service')).read_text())
for unit in ['uconsole-speaker.service', 'uconsole-ssh-keygen.service']:
    write('etc/systemd/system/' + unit, (tooling / unit).read_text())
write('usr/local/sbin/uconsole-refresh-realtek-firmware', (tooling / 'refresh-firmware.py').read_text(), 0o755)
# No login prompt on tty1 until the administrator account exists.
write('etc/systemd/system/getty@tty1.service.d/firstboot.conf',
      '[Unit]\nConditionPathExists=/var/lib/uconsole/setup-complete\nAfter=uconsole-firstboot.service\n')

# Package holds in dpkg status (apt-mark already applied in chroot; verify).
status = (root / 'var/lib/dpkg/status').read_text()
holds = {'linux-firmware-raspi', 'linux-image-7.0.0-1017-raspi', 'linux-image-raspi',
         'linux-main-modules-zfs-7.0.0-1017-raspi', 'linux-modules-7.0.0-1017-raspi'}
for block in status.split('\n\n'):
    fields = dict(l.split(': ', 1) for l in block.splitlines() if ': ' in l and not l.startswith(' '))
    if fields.get('Package') in holds:
        assert fields['Status'] == 'hold ok installed', fields['Package']

# Clean state produced by building; image must boot as a never-booted system.
for name in ['var/lib/systemd/random-seed', 'var/lib/systemd/timesync',
             'var/lib/apt/lists', 'var/cache/apt/archives', 'var/lib/uconsole',
             'etc/apt/auth.conf', 'etc/apt/auth.conf.d', 'etc/NetworkManager/secret_key']:
    remove(name)
for p in root.glob('etc/ssh/ssh_host_*'):
    remove(str(p.relative_to(root)))
mkdir('var/lib/apt/lists/partial', 0o700)
mkdir('var/cache/apt/archives/partial', 0o700)
mkdir('var/lib/uconsole', 0o700)
empty_dir('var/log/journal')
for p in (root / 'var/log').rglob('*'):
    if p.is_file() and not p.is_symlink():
        p.write_bytes(b'')
for name in ['tmp', 'var/tmp']:
    empty_dir(name)
    mkdir(name, 0o1777)
empty_dir('root')
mkdir('root', 0o700)
for rel in ['.bashrc', '.profile']:
    if (root / 'etc/skel' / rel).exists():
        write('root/' + rel, (root / 'etc/skel' / rel).read_text())
assert not any((root / 'home').iterdir()), 'home must be empty'

# Accounts: no human user, root locked.
for line in (root / 'etc/passwd').read_text().splitlines():
    assert not (1000 <= int(line.split(':')[2]) < 65534), 'Unexpected human account'
lines = (root / 'etc/shadow').read_text().splitlines()
for i, line in enumerate(lines):
    fields = line.split(':')
    if fields[0] == 'root' and not fields[1].startswith(('!', '*')):
        fields[1] = '!'
        lines[i] = ':'.join(fields)
groups = {x.split(':')[0]: int(x.split(':')[2]) for x in (root / 'etc/group').read_text().splitlines()}
write('etc/shadow', '\n'.join(lines) + '\n', 0o640)
os.chown(root / 'etc/shadow', 0, groups['shadow'])

for name in ['README.md', 'HARDWARE-CHECKLIST.md']:
    write('usr/share/doc/uconsole-cm5-server/' + name, (tooling / name).read_text())
print('post-apt configuration applied')
