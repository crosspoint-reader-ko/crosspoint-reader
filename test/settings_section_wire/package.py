"""Publish the verified measurement bundle into a new directory after checking its copied bytes."""
import os
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from layout import require, read
from verify_archive import HERE, arguments, verify_all, output

if __name__=='__main__':
    p=arguments()
    p.add_argument('--dest',type=Path,required=True)
    a=p.parse_args()
    require(not a.out,'package writes DEST/verified.json')
    a.cli = a.cli or os.environ.get('EINK_CLI','eink-qemu')
    src=a.root.resolve()
    dest=a.dest.resolve()
    require(not dest.exists() and not dest.is_relative_to(src), 'destination must be new and outside staging root')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        built=Path(tmp)/'package'
        for name in ('runs','images','profiles','pins','clock-stock'):
            copytree(src/name,built/name)
        tools={'admit_run.py','stage_run.py','verify_archive.py','verify_committed.py','verify_runs.py','verify_profiles.py',
               'freeze_workloads.py','frozen-workloads.json','layout.py','pin_image.py','package.py','paced-burst.txt',
               'test_archive.py','README.md','frozen-profiles.json','clock_window.py','s3_window.py','settled_panel.py','section_bands.py','build_s3.py','collect_profile_pins.py','reuse_base.py'}
        copytree(HERE,built/'tools',ignore=lambda d,n: set(n)-tools)
        require({p.name for p in (built/'tools').iterdir()} == tools,'missing portable verifier component')
        a.root=built
        a.pins=a.pins or src/'pins'
        a.frozen_profiles=a.frozen_profiles or HERE/'frozen-profiles.json'
        data=verify_all(a)
        for label,pin in data['images'].items():
            require(read(built/'pins'/(label+'.json'))==pin,'copied pins differ from independent pins')
        output(data,built/'verified.json')
        built.rename(dest)
