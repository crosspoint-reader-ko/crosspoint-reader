"""Discover Cargo test executables at build time and run them under CTest."""
import json
import os
from pathlib import Path
import subprocess
import sys


def prepare(receipt, args):
    command = args[args.index('--') + 1:]
    result = subprocess.run([*command, '--no-run', '--message-format=json-render-diagnostics'],
                            check=True, stdout=subprocess.PIPE, text=True)
    executables = []
    for line in result.stdout.splitlines():
        event = json.loads(line)
        if event['reason'] == 'compiler-artifact' and event['profile']['test'] and event['executable']:
            executables.append([event['executable'], str(Path(event['manifest_path']).parent)])
    if not executables:
        raise RuntimeError('Cargo produced no test executable')
    docs = None
    if '--docs' in args[:args.index('--')]:
        # The unrestricted Cargo command also selects doctests. New examples must
        # run even in crates whose current documentation contains none.
        docs = [*command, '--doc']
        listing = subprocess.check_output([*docs, '--', '--list'], text=True)
        if listing.strip().splitlines()[-1:] == ['0 tests, 0 benchmarks']:
            docs = None
    tmp = receipt.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(executables=executables, docs=docs, cwd=os.getcwd())))
    tmp.replace(receipt)


def run(receipt, filters):
    data = json.loads(receipt.read_text())
    for executable, package in data['executables']:
        subprocess.run([executable, *filters], cwd=package, check=True)
    if data['docs']:
        subprocess.run(data['docs'], cwd=data['cwd'], check=True)


if __name__ == '__main__':
    mode, receipt, *args = sys.argv[1:]
    if mode == 'prepare':
        prepare(Path(receipt), args)
    elif mode == 'run':
        run(Path(receipt), args)
    else:
        raise ValueError(mode)
