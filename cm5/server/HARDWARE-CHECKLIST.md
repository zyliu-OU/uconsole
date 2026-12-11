# CM5 Server — hardware acceptance checklist

Record: image SHA256, CM5 variant, card size, EEPROM date/BOOT_ORDER.

- [ ] Boot messages appear on the internal display; root expands (`df -h /` ≈ card size).
- [ ] tty1 account prompt; interrupt before password → next boot resumes same user.
- [ ] Console login works; `sudo -v` works; root locked (`sudo passwd -S root` → L).
- [ ] `uname -r` = `7.1.4-v8+`; `systemctl get-default` = multi-user.target.
- [ ] `systemctl --failed` empty; boot not delayed by wait-online (`systemd-analyze blame`).
- [ ] Wi-Fi via `nmtui` connects and reconnects after reboot; `dmesg | grep -i firmware` clean.
- [ ] `bluetoothctl power on; scan on` finds devices.
- [ ] SSH from another machine; fingerprints match those shown at first boot.
- [ ] Keyboard, trackball, backlight (`/sys/class/backlight/*`), power button.
- [ ] Battery: `cat /sys/class/power_supply/axp20x-battery/capacity`; charging status.
- [ ] Audio: `speaker-test -c2 -t wav` on speaker and headphones; `pinctrl get 11` = op dh.
- [ ] `apt update && apt -s full-upgrade` proposes no kernel/boot-stack packages.
- [ ] Clean reboot and power-off, no EEPROM diagnostic screen.
