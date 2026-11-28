"""Reproduce frozen script, wire and checkpoint pins from the published unit-base captures."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from layout import CASES, INHERITED, S3, sha, read


def base_directory(case):
    if case in INHERITED:
        return f'uc8253-{case}-base'
    if case in S3:
        return 'base-' + case
    if case in ('x4', 'uc8279d'):
        return case + '-paced-base'
    return {'popup':'f5bu3', 'all-six':'f5bp2', 'footnotes':'fbf5-footnotes-base',
            'timed':'fbf5-timed-a-base', 'timed-repeat':'fbf5-timed-b-base',
            'automatic-idle':'f5bb', 'paced-burst':'f5bb'}[case]


def wire_sha(frames):
    return hashlib.sha256(('\n'.join(frames) + '\n').encode()).hexdigest()


def checkpoints(events, console, emu, ref):
    return [[e['name'], ref.activity_at(console, e['t']), e['pixels_sha256'], sha(emu/e['file'])]
            for e in events if e.get('step') == 'shot']


def s3_frames(emu, console, ref):
    rows = read(emu / 'frames.json')
    index = next(i for i, f in enumerate(rows) if ref.activity_at(console, f['t']) == 'SettingsList')
    return [[f['pixels_sha256'], sha(emu/f['file'])] for f in rows[index:]]


def freeze(repo, prior):
    import reference
    import run
    specs = {}
    for case in CASES:
        folder = prior/'runs'/base_directory(case)
        emu = folder/'emu'
        events = run.records(emu/'run.jsonl')
        console = run.records(emu/'console.jsonl')
        row = dict(script=sha(emu/'script.txt'), shots=checkpoints(events, console, emu, run))
        if case in S3:
            row['frames'] = s3_frames(emu, console, run)
        else:
            frames, _, n = reference.wire(folder/'wire.txt', 0x20 if case == 'x4' else 0x12)
            row.update(wire=wire_sha(frames), refreshes=n)
        if case == 'paced-burst':
            row['script'] = sha(Path(__file__).with_name('paced-burst.txt'))
        specs[case] = row
    return specs


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('repo','prior','out'):
        p.add_argument(name, type=Path)
    a = p.parse_args()
    sys.path.insert(0, str(a.repo.resolve()/'test/panel_reference'))
    with a.out.open('x') as f:
        json.dump(freeze(a.repo, a.prior), f, indent=2)
        f.write('\n')
