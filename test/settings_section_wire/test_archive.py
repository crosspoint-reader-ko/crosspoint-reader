"""Regression cases exercise the same gate functions used by both full-package entry points."""
from pathlib import Path
import gzip
import hashlib
import sys
import tempfile
import unittest

from layout import CASES, FILES, PROFILES, sha
from pin_image import identity
from verify_profiles import packed, verify_profiles
from verify_runs import boot, script, timed_report, verify_runs, wire_pair

def cs(command, data):
    return f'{command} 1 {hashlib.sha256(data.encode()).hexdigest()}'


def frame(value):
    return [cs('13','cmd'),cs('-',value),cs('12','trigger'),cs('10','old'),cs('-',value),cs('11','end')]


class Gates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_missing_workload_and_role(self):
        for case,roles in CASES.items():
            if case!='footnotes':
                for role in roles:
                    (self.root/case/role).mkdir(parents=True)
        with self.assertRaisesRegex(ValueError,'missing.*footnotes'):
            verify_runs(self.root,{}, {},{})
        (self.root/'footnotes').mkdir()
        # Fail before any capture read when the first workload loses a role.
        (self.root/'general/compare').rmdir()
        with self.assertRaisesRegex(ValueError,'missing.*compare'):
            verify_runs(self.root,{},dict.fromkeys(CASES),{})

    def test_missing_profile(self):
        for board in PROFILES:
            if board!='PICCO':
                (self.root/(board+'-result.json')).touch()
        with self.assertRaisesRegex(ValueError,'missing.*PICCO'):
            verify_profiles(self.root,'tip',self.root/'frozen.json')

    def test_changed_script_on_both_copies(self):
        (self.root/'emu').mkdir()
        initial=self.root/'steps.txt'
        initial.write_text('press:down\n')
        spec={'script':sha(initial)}
        for path in (initial,self.root/'emu/script.txt'):
            path.write_text('press:up\n')
        with self.assertRaisesRegex(ValueError,'wrong workload'):
            script(self.root,spec)

    def test_base_boot_substitution(self):
        pin={'flash':{'x3':'1'*64},'recorded_image':'/images/base'}
        start={'machine':'x3','flash':{'sha256':'2'*64}}
        with self.assertRaisesRegex(ValueError,'flash digest'):
            boot(start,pin,'general')

    def test_substituted_emulator_elf(self):
        pin={'flash':{'x3':'1'*64},'recorded_image':'/images/base'}
        start={'machine':'x3','flash':{'sha256':'1'*64,'app':'/images/base/firmware.bin'},
               'elf':'/images/release/firmware.elf','firmware':'/images/base'}
        with self.assertRaisesRegex(ValueError,'image/ELF'):
            boot(start,pin,'general')
        start.update(elf='/images/base/firmware.elf',qemu=['observer,elf=/images/release/firmware.elf'])
        with self.assertRaisesRegex(ValueError,'observer ELF'):
            boot(start,pin,'general')

    def test_substituted_exported_elf(self):
        for name in FILES:
            (self.root/name).write_bytes(name.encode())
        (self.root/'firmware.bin').write_bytes(b'\0'*32+bytes.fromhex('3254cdab')+b'\0'*140+
            bytes.fromhex(sha(self.root/'firmware.elf')))
        identity(self.root)
        (self.root/'firmware.elf').write_bytes(b'different ELF')
        with self.assertRaisesRegex(ValueError,'different ELF'):
            identity(self.root)

    def test_repacked_altered_pixels(self):
        from verify_profiles import frozen_pixels
        raw = b'\xff'*128
        path = self.root/'tip-X3.pixels.gz'
        expected=hashlib.sha256(raw).hexdigest()
        path.write_bytes(gzip.compress(raw))
        frozen_pixels(packed(path,128),expected,'X3')
        base=self.root/'base-X3.pixels.gz'
        raw288=raw*288
        base.write_bytes(gzip.compress(raw288))
        path.write_bytes(gzip.compress(raw288[:-1]+b'\x00'))
        with self.assertRaisesRegex(ValueError,'frame 287, packed byte 127'):
            packed(path,len(raw288),base)
        path.write_bytes(gzip.compress(b'\xfe'+raw[1:]))
        with self.assertRaisesRegex(ValueError,'frozen base pixels'):
            frozen_pixels(packed(path,128),expected,'X3')

    def test_release_timed_mismatch_fails_even_if_diagnostic_matches(self):
        for name,value in [('base','A'),('release','B'),('compare','B')]:
            d=self.root/name
            d.mkdir()
            (d/'wire.txt').write_text('\n'.join(['RESET 123',*frame(value),'END','']))
        for case in ('timed','timed-repeat','automatic-idle','paced-burst'):
            with self.subTest(case=case), self.assertRaisesRegex(ValueError,'first difference'):
                wire_pair(case,'release',self.root/'release',self.root/'base',{})
        with self.assertRaisesRegex(ValueError,'first difference'):
            wire_pair('paced-burst','compare',self.root/'compare',self.root/'base',{})

    def test_timed_interval_witness(self):
        a,b,c,d=map(frame,'ABCD')
        row=timed_report(a+b+c+d,a+c+d)
        self.assertEqual(row['exact_omitted_intervals'][0]['refreshes_inclusive'],[2,2])
        self.assertEqual(row['exact_omitted_intervals'][0]['cs_inclusive'],[7,12])
        row=timed_report(a+b+c+d,a+frame('X')+d)
        self.assertFalse(row['exact_omitted_intervals'])
        self.assertEqual(row['interval_differences'][0]['base']['refreshes_inclusive'],[2,3])


if __name__=='__main__':
    if len(sys.argv)>1:
        repo=Path(sys.argv.pop(1)).resolve()
    else:
        repo=Path.cwd()
    sys.path.insert(0,str(repo/'test/panel_reference'))
    unittest.main()
