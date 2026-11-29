"""Verify a newly captured run at generation time, then stage its retained files."""
import argparse
from pathlib import Path
import sys
from layout import CASES, S3, read, require
from stage_run import stage
from clock_window import return_address
from s3_window import symbols as s3_symbols
from verify_archive import frozen_workloads
from verify_runs import images, inspect, machine_for, verify_pair


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('case',choices=CASES)
    p.add_argument('role')
    p.add_argument('source',type=Path)
    p.add_argument('--repo',type=Path,required=True)
    p.add_argument('--candidate',required=True)
    p.add_argument('--check-only',action='store_true',help='verify an already staged capture')
    args=p.parse_args()
    require(args.role in CASES[args.case], 'role outside fixed matrix')
    repo=args.repo.resolve()
    sys.path[:0]=[str(repo/'test/panel_reference'),str(repo/'test/simple_screen_wire')]
    pins=images(args.root/'images',args.root/'pins',args.candidate,repo)
    board=machine_for(args.case) if args.case in S3 else 'c3'
    spec=frozen_workloads()[args.case]
    repo_specs=read(repo/'test/simple_screen_wire/cases.json')
    def pc(role):
        image=args.root/'images'/board/role/'firmware.elf'
        return s3_symbols(image) if args.case in S3 else return_address(image) if args.case=='clock' else None
    row,requests=inspect(args.source,args.case,args.role,pins[board,args.role],spec,repo_specs,pc(args.role))
    if args.role!='base':
        base=args.root/'runs'/args.case/'base'
        base_row,original=inspect(base,args.case,'base',pins[board,'base'],spec,repo_specs,pc('base'))
        verify_pair(args.case,args.role,args.source,base,row,base_row,requests,original)
    if not args.check_only:
        stage(args.root,args.case,args.role,args.source)
    print(f"Admitted {args.case}/{args.role}, {row['refreshes']} refreshes and {row['requests']} requests")


if __name__=='__main__':
    main()
