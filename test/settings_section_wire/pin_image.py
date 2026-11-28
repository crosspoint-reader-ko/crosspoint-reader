"""Pin an exported image from its clean build before running the emulator."""
import argparse
import json
import re
import sys
from pathlib import Path

from layout import BASE, FILES, IMAGES, read, require, sha


def identity(directory):
    files = {name: sha(directory / name) for name in FILES}
    with (directory / 'firmware.bin').open('rb') as app:
        app.seek(32)
        require(app.read(4) == bytes.fromhex('3254cdab'), 'ESP app descriptor missing')
        app.seek(176)
        require(app.read(32).hex() == files['firmware.elf'], 'ESP app descriptor belongs to a different ELF')
    return files


def machines(board):
    return ('x3', 'x4') if board == 'c3' else (board,)


def pin(repo, board, role, source, directory, recorded, cli):
    from flash_image import composed_sha256
    require(role in IMAGES[board] and re.fullmatch('[0-9a-f]{40}', source), 'invalid role or Git source')
    require((source == BASE) == (role == 'base'), 'unexpected source for role')
    files = identity(directory)
    metadata = directory / 'panel-build.json'
    if metadata.exists():
        data = read(metadata)
        require(data['source'] == source and all(files[k] == data['firmware'][k] for k in ('firmware.bin','firmware.elf')),
                'build manifest disagrees with input')
    require(recorded.is_absolute(), 'supply the absolute image path used by the emulator')
    return dict(board=board, role=role, source=source, files=files, recorded_image=str(recorded),
                flash={m: composed_sha256(directory, m, cli) for m in machines(board)})


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('repo', type=Path)
    p.add_argument('board', choices=IMAGES)
    p.add_argument('role')
    p.add_argument('source')
    p.add_argument('image', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--recorded-image', type=Path, help='absolute emulator build path before relocation')
    p.add_argument('--cli')
    a = p.parse_args()
    sys.path.insert(0, str(a.repo.resolve() / 'test/panel_reference'))
    data = pin(a.repo, a.board, a.role, a.source, a.image, a.recorded_image or a.image.absolute(), a.cli)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open('x') as stream:
        stream.write(json.dumps(data, indent=2) + '\n')
