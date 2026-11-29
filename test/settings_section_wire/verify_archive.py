"""Verify FBF-5 package ingredients against explicit workloads and independent pins."""
import argparse
import json
from pathlib import Path
import re
import sys
from layout import BASE, read, require, sha
from clock_window import return_address
from s3_window import symbols as s3_symbols
from verify_runs import images, verify_runs
from verify_profiles import verify_profiles

HERE = Path(__file__).resolve().parent


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path, help='round-one measurement root, containing runs/, profiles/, pins/ and images/')
    p.add_argument('--repo',type=Path,required=True,help='firmware checkout with the shared reference verifiers')
    p.add_argument('--candidate',required=True,help='independent full candidate Git SHA')
    p.add_argument('--pins',type=Path,required=True,help='independent build-time pins directory')
    p.add_argument('--frozen-profiles',type=Path,help='independent raw-pixel digests (default immutable freeze shipped with verifier)')
    p.add_argument('--cli',help='also recompose each pinned boot image using this emulator CLI')
    p.add_argument('--out',type=Path,help='write the verified measurement receipt after every gate succeeds')
    return p


def frozen_workloads():
    specs = HERE/'frozen-workloads.json'
    require(sha(specs)=='8c0d4dc25901ba7bce7c0b46d77fd2dc09d2d503e7ff0c13f558e2a79b90aaa5', 'frozen workload pins changed')
    return read(specs)


def verify_all(a):
    require(re.fullmatch('[0-9a-f]{40}',a.candidate) and a.candidate != BASE, 'expected independent full candidate SHA')
    repo = a.repo.resolve()
    sys.path[:0]=[str(repo/'test/panel_reference'),str(repo/'test/simple_screen_wire')]
    specs = frozen_workloads()
    root = a.root
    require(a.pins.resolve() != (root/'pins').resolve(), 'use independently retained build pins')
    pins = images(root/'images',a.pins,a.candidate,repo,a.cli)
    profile_pins = read(a.pins/'profile-builds.json')
    require(read(root/'pins/profile-builds.json') == profile_pins, 'delivered profile build pins differ')
    address_book = {(b,r): (return_address if b == 'c3' else s3_symbols)(root/'images'/b/r/'firmware.elf')
                    for b,r in pins}
    runs = verify_runs(root/'runs',pins,specs,read(repo/'test/simple_screen_wire/cases.json'),address_book)
    profiles = verify_profiles(root/'profiles',a.candidate,a.frozen_profiles or HERE/'frozen-profiles.json', profile_pins)
    for (board,role),pin in pins.items():
        require(read(root/'pins'/board/(role+'.json')) == pin, 'delivered build pin differs from independent pin')
    return {'profile_manifest_sha256':sha(root/'profiles/manifest.json'),
            'profile_freeze_sha256':sha(root/'profiles/tools/frozen-base.json'),
            'negative_profile_sha256':sha(root/'profiles/negative.json'),
            'base':BASE,'candidate':a.candidate,'images':{f'{b}/{r}':v for (b,r),v in pins.items()},
            'frozen_workloads_sha256':sha(HERE/'frozen-workloads.json'),'runs':runs,'profiles':profiles}


def output(data,path):
    if path:
        with path.open('x') as f:
            json.dump(data,f,indent=2,sort_keys=True)
            f.write('\n')
    print(f"Verified {sum(map(len,data['runs'].values()))} role captures across {len(data['runs'])} workloads and {len(data['profiles'])} paired profiles.")


if __name__=='__main__':
    args=arguments().parse_args()
    output(verify_all(args),args.out)
