#!/usr/bin/python3
"""Refresh only four uncompressed Realtek blobs, resolving inside image root."""
import argparse
import os
import subprocess
import tempfile
from pathlib import Path, PurePosixPath

FILES = {
    'rtw89/rtw8851b_fw-1.bin': 1408706,
    'rtw89/rtw8851b_fw.bin': 1164440,
    'rtl_bt/rtl8851bu_fw.bin': 49760,
    'rtl_bt/rtl8851bu_config.bin': 6,
}

def resolve_inside(root, name):
    """Do not use host Path.resolve() on an absolute image symlink."""
    todo = list(PurePosixPath('/'+name.lstrip('/')).parts[1:])
    done = []
    links = 0
    while todo:
        part = todo.pop(0)
        if part in ('', '.'):
            continue
        if part == '..':
            if not done:
                raise ValueError('symlink escapes image root')
            done.pop()
            continue
        path = root.joinpath(*done, part)
        if path.is_symlink():
            links += 1
            if links > 40:
                raise ValueError('symlink loop')
            target = os.readlink(path)
            if target.startswith('/'):
                done = []
            todo = list(PurePosixPath(target).parts)[int(target.startswith('/')):] + todo
        else:
            done.append(part)
    path = root.joinpath(*done)
    if not path.is_file():
        raise ValueError(f'missing firmware source: {name}')
    return path

def refresh(root, strict_sizes=False):
    for rel, expected in FILES.items():
        source = resolve_inside(root, 'usr/lib/firmware/'+rel+'.zst')
        data = subprocess.run(['/usr/bin/zstd', '-qdc', str(source)],
                              check=True, capture_output=True).stdout
        if not data or (strict_sizes and len(data) != expected):
            raise ValueError(f'unexpected firmware size: {rel}: {len(data)}')
        dest = resolve_inside(root, 'usr/lib/firmware/'+rel) if (root/'usr/lib/firmware'/rel).is_symlink() else root/'usr/lib/firmware'/rel
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
            temporary = Path(f.name)
            try:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
                os.fchmod(f.fileno(), 0o644)
                os.fchown(f.fileno(), 0, 0)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        os.replace(temporary, dest)
        assert dest.read_bytes() == data
        print(f'{rel}: {len(data)} bytes; packaged source verified')

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path('/'))
    p.add_argument('--strict-sizes', action='store_true')
    a = p.parse_args()
    if os.geteuid() != 0:
        p.error('requires root')
    refresh(a.root.resolve(), a.strict_sizes)
