#!/usr/bin/python3
"""Resolve package checksum paths using dpkg's recorded diversion ownership."""
from pathlib import PurePosixPath

def safe_relative(name):
    path = PurePosixPath(name)
    parts = path.parts[1:] if path.is_absolute() else path.parts
    if not parts or '..' in parts:
        raise ValueError('invalid package checksum/diversion path')
    return '/'.join(parts)

def load_diversions(root):
    p = root/'var/lib/dpkg/diversions'
    if not p.exists():
        return {}
    lines = p.read_text().splitlines()
    if len(lines) % 3:
        raise ValueError('malformed dpkg diversion database')
    result = {}
    for source, saved, owner in zip(lines[::3], lines[1::3], lines[2::3]):
        source = safe_relative(source)
        if source in result:
            raise ValueError('duplicate dpkg diversion source')
        result[source] = {'saved': safe_relative(saved), 'owner': owner}
    return result

def checksum_path(package, rel, diversions):
    rel = safe_relative(rel)
    diversion = diversions.get(rel)
    # The diverting package owns the replacement at the original pathname.
    # Other packages' files live at the recorded diverted pathname (.distrib).
    if diversion and diversion['owner'].split(':')[0] != package.split(':')[0]:
        return diversion['saved']
    return rel
