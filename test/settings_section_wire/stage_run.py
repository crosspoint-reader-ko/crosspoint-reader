"""Copy a completed raw capture to the canonical matrix layout, excluding disposable card images."""
import argparse
import gzip
from pathlib import Path
from shutil import copy2, copytree, copyfileobj
import tempfile
from layout import CASES, S3, require


def stage(root, case, role, source):
    require(role in CASES[case], f'{case}: invalid role {role}')
    parent = root/'runs'/case
    parent.mkdir(parents=True,exist_ok=True)
    target = parent/role
    require(not target.exists(), f'{target}: capture already staged')
    required = ['heap.bin','heap.bin.done','emu/console.jsonl','emu/run.jsonl','emu/script.txt']
    if case == 'clock' or case in S3:
        required.append('heap.bin.frames')
    if case == 'all-six' and role == 'compare':
        required.append('prepared-spans.txt')
    if case == 'x4pro-settled':
        required.append('panel-frames.bin')
    if case in S3:
        required.append('emu/frames.json')
    else:
        required.extend(('wire.txt','wire-receipt.json'))
    if case in ('timed','timed-repeat'):
        required.append('burst.json')
    if case in ('x4','uc8279d') and role != 'compare':
        required.append('spans.txt')
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        dest = Path(tmp)/'capture'
        (dest/'emu').mkdir(parents=True)
        for name in required:
            copy2(source/name,dest/name)
        for name in ('cmd.json','steps.txt','spans.txt.pcs','run.log','fixture.gdb','gdb.log',
                     'settings.json','state.json','emu/metrics.json'):
            if (source/name).is_file():
                copy2(source/name,dest/name)
        copytree(source/'emu/shots',dest/'emu/shots')
        if case in S3:
            copytree(source/'emu/frames',dest/'emu/frames')
        if (source/'requests.json.gz').is_file():
            copy2(source/'requests.json.gz',dest/'requests.json.gz')
        elif (source/'requests.json').is_file():
            with (source/'requests.json').open('rb') as src, gzip.open(dest/'requests.json.gz','wb') as out:
                copyfileobj(src,out)
        if case=='clock' and role=='base':
            require((dest/'requests.json.gz').is_file(),'clock base needs symbolized requests')
        dest.rename(target)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('case',choices=CASES)
    p.add_argument('role')
    p.add_argument('source',type=Path)
    a=p.parse_args()
    stage(a.root,a.case,a.role,a.source)
