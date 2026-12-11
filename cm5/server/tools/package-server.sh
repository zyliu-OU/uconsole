#!/bin/bash
# Compress and checksum a validated server stage. Does not write any disk.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[[ $# == 1 ]] || { echo 'Usage: package-server.sh STAGING_DIRECTORY'; exit 1; }
stage=$(realpath "$1")
[[ ${stage##*/} == .server-stage-* ]] || exit 1
cd "$stage"
image=uconsole-ubuntu-26.04.1-CM5-server.img
[[ -f $image && -f offline-validation.json && -f fsck-ext4.log && -f fsck-fat.log ]] || exit 1
[[ ! -e $image.xz ]] || { echo 'Refusing to replace existing compressed image'; exit 1; }
[[ -z $(losetup -j "$stage/$image") ]] || { echo 'Image is still attached'; exit 1; }
python3 - <<'PY'
import json
r = json.load(open('offline-validation.json'))
assert r['checks_passed']
assert r['package_integrity_review_complete'], 'Review package-integrity.json first'
assert r.get('fresh_filesystems') and r.get('unmounted_fat_ext4_checks_passed')
PY
xz -T0 -6 -k "$image"
xz -t "$image.xz"
sha256sum "$image" > "$image.sha256"
sha256sum "$image.xz" > "$image.xz.sha256"
sha256sum -c "$image.xz.sha256"
ls -l "$image" "$image.xz"
echo "Packaged: $stage/$image.xz (under 2 GiB GitHub asset limit: $( [[ $(stat -c %s "$image.xz") -lt 2147483648 ]] && echo yes || echo NO, split needed))"
