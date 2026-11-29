"""Collect independently retained build pins before packaging host workload output."""
import argparse
import json
from pathlib import Path
from layout import PROFILES, inventory, read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build_pins', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    records = {p.stem: read(p) for p in args.build_pins.glob('*.json')}
    inventory(records, {f'{r}-{b}' for r in ('base','tip') for b in PROFILES} | {'negative-tip-X3'}, 'profile build pins')
    with args.out.open('x') as f:
        json.dump(records, f, indent=2, sort_keys=True)
        f.write('\n')


if __name__ == '__main__':
    main()
