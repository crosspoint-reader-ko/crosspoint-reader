"""Fixed FBF-5 measurement matrix. A result index cannot reduce coverage."""
from pathlib import Path
import hashlib
import json

BASE = '5abe77cf4588209f01376a3931a2913fc245e494'
SDK = '50733e3708231af258dad22b41b038b445dc59e3'
INHERITED = 'general controls clock bluetooth koreader status-cache home-fixture sync-fixture'.split()
ROLES = ('base', 'release', 'compare')
PROFILES = 'X3 X4 X4PRO X4CLASSIC STICKY METALIO_EINK4 PAPERMONO EEGO_A4 PICCO'.split()
S3 = ('x4pro-sections', 'x4pro-settled', 'picco-sections')
CASES = {name: ROLES for name in (*INHERITED, 'all-six', 'popup', 'automatic-idle', 'footnotes',
                                     'timed', 'paced-burst', 'uc8279d', 'x4')}
CASES.update({name: ROLES[:2] for name in ('timed-repeat', *S3)})
IMAGES = {'c3': ROLES, 'x4pro': ROLES[:2], 'picco': ROLES[:2]}
FILES = ('firmware.bin', 'firmware.elf', 'bootloader.bin', 'partitions.bin', 'boot_app0.bin')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def inventory(found, expected, name):
    require(set(found) == set(expected), f'{name}: missing {set(expected)-set(found)}, unexpected {set(found)-set(expected)}')


def directories(root):
    return {p.name for p in root.iterdir() if p.is_dir()}
