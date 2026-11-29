"""Build and stamp a clean S3 board image before exporting it for a Settings capture."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

from layout import SDK
from pin_image import identity


def git(repo, *args):
    return subprocess.check_output(['git', '-C', repo, *args], text=True).strip()


def clean_source(repo):
    if git(repo, 'status', '--porcelain') or git(repo/'freeink-sdk', 'status', '--porcelain'):
        raise ValueError('firmware and SDK checkouts must be clean')
    if git(repo, 'rev-parse', 'HEAD:freeink-sdk') != SDK or git(repo/'freeink-sdk', 'rev-parse', 'HEAD') != SDK:
        raise ValueError('wrong SDK checkout')
    return git(repo, 'rev-parse', 'HEAD'), git(repo, 'rev-parse', 'HEAD^{tree}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repo', type=Path)
    parser.add_argument('board', choices=('x4pro', 'picco'))
    parser.add_argument('out', type=Path)
    parser.add_argument('--jobs', type=int, default=8)
    args = parser.parse_args()
    repo, out = args.repo.resolve(), args.out.resolve()
    source, tree = clean_source(repo)
    out.mkdir(parents=True, exist_ok=False)
    flags = f'-Wl,--defsym=__fbf_tree_{tree}=0 -Wl,--defsym=__fbf_board_{args.board}=0'
    env = {**os.environ, 'PLATFORMIO_BUILD_DIR': str(out/'build'), 'PLATFORMIO_BUILD_FLAGS': flags}
    subprocess.run(['pio', 'run', '-e', args.board, '-j', str(args.jobs)], cwd=repo, env=env, check=True)
    if clean_source(repo) != (source, tree):
        raise ValueError('source changed during build')
    image = out/'build'/args.board
    packages = Path(env.get('PLATFORMIO_PACKAGES_DIR', Path.home()/'.platformio/packages'))
    shutil.copy2(packages/'framework-arduinoespressif32/tools/partitions/boot_app0.bin', image/'boot_app0.bin')
    files = identity(image)
    receipt = dict(board=args.board, source=source, tree=tree, sdk=SDK, firmware=files)
    (image/'panel-build.json').write_text(json.dumps(receipt, indent=2)+'\n')


if __name__ == '__main__':
    main()
