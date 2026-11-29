"""Regression cases exercise the same gate functions used by both full-package entry points."""
from pathlib import Path
import gzip
import hashlib
import json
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


REPO = Path.cwd()


class Gates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_reuse_rejects_different_stock_image(self):
        from layout import BASE
        from reuse_base import stage
        previous = self.root / 'previous'
        gates = self.root / 'gates'
        original = {'recorded_image': '/original', 'files': {'firmware.elf': 'stock'}}
        for root, pin in ((previous, original), (gates, {**original, 'files': {'firmware.elf': 'different'}})):
            destination = root / 'pins/c3/base.json'
            destination.parent.mkdir(parents=True)
            destination.write_text(json.dumps(pin))
        (previous / 'verified.json').write_text(json.dumps({'base': BASE, 'images': {'c3/base': original}}))
        with self.assertRaisesRegex(ValueError, 'different stock build'):
            stage(previous, gates, self.root / 'pins')

    def test_section_bands_reject_an_in_band_request(self):
        from section_bands import measure
        from unittest.mock import patch
        marks = []
        for frame in range(12):
            for band in range(32):
                start = frame * 200 + band * 4
                for offset, kind in enumerate(('band_call', 'band_begin', 'cmp_call', 'cmp_result')):
                    marks.append(f'{start + offset} {kind} 0 0 0 0')
            marks.append(f'{frame * 200 + 129} display 0 0 0')
        (self.root / 'prepared-spans.txt').write_text('\n'.join([*marks, 'END']))
        console = [dict(t=i, line='from clearScreen to displayBuffer') for i in range(12)]
        with patch('run.activity_at', return_value='Settings'):
            self.assertEqual(measure(self.root, console, [])['bands'], 384)
            with self.assertRaisesRegex(ValueError, 'allocation during band replay'):
                measure(self.root, console, [(1, 1, 4096, 32, 0, 5, ())])
            (self.root / 'prepared-spans.txt').write_text('\n'.join(marks))
            with self.assertRaisesRegex(ValueError, 'completion'):
                measure(self.root, console, [])

    def test_settled_duplicate_refresh_pixels(self):
        import settled_panel
        path = self.root / 'panel-frames.bin'
        start = {'qemu': ['/tests/panels.so,call=1000,out=' + str(path)]}
        data = bytearray(2 * settled_panel.RECORD_BYTES)
        path.write_bytes(data)
        def read():
            return dict(before_settings=['Home', 'Home'],
                        panel_frames=settled_panel.frames(self.root, 2, start, 0x1003))
        original = read()
        settled_panel.compare(original, read())
        data[-1] ^= 1
        path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, 'refresh 2 changed'):
            settled_panel.compare(original, read())
        path.write_bytes(data[:-1])
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            read()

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
            verify_profiles(self.root,'tip',self.root/'frozen.json',{})

    def test_swapped_board_executable_and_result_hash(self):
        from verify_profiles import check_executable
        from layout import SDK
        paths = [self.root / board for board in ('X4','X4CLASSIC')]
        def contents(board):
            return ('\0'.join((board,'rev',SDK,'inputs'))+'\0').encode()
        for p in paths:
            p.write_bytes(contents(p.name))
        pins = [dict(board=p.name, git='rev', sdk=SDK, input_sha256='inputs', binary_sha256=sha(p)) for p in paths]
        for p, pin in zip(paths, pins):
            check_executable(p, p.name, pin, 'rev', 'inputs', pin)
        for p, other in zip(paths, reversed(pins)):
            p.write_bytes(contents(other['board']))
            index = paths.index(p)
            with self.assertRaisesRegex(ValueError,'independent board build pin'):
                check_executable(p, p.name, other, 'rev', 'inputs', pins[index])

    def test_c3_requires_linked_commit(self):
        from pin_image import build_metadata
        files = {'firmware.bin':'app','firmware.elf':'elf'}
        (self.root/'panel-build.json').write_text(json.dumps({'source':'a'*40, 'firmware':files}))
        (self.root/'firmware.elf').write_bytes(b'b'*40)
        with self.assertRaisesRegex(ValueError,'linked Git revision'):
            build_metadata(REPO,'c3','a'*40,self.root,files)

    def test_strict_whole_run_counts(self):
        from verify_runs import verify_pair
        base = {'refreshes':23, 'activities':['Settings']*19}
        with self.assertRaisesRegex(ValueError,'refresh count changed'):
            verify_pair('x4pro-settled','release',None,None,{**base,'refreshes':24},base,[],[])
        from unittest.mock import patch
        with patch('verify_runs.wire_pair'), self.assertRaisesRegex(ValueError,'allocation sequence differs'):
            verify_pair('clock','release',None,None,{}, {},[(1,16)],[(1,16)]*14)

    def test_missing_s3_build_receipt(self):
        from pin_image import build_metadata
        with self.assertRaisesRegex(ValueError,'missing build-time provenance'):
            build_metadata(self.root, 'picco', 'rev', self.root, {})

    def test_s3_manifest_cannot_relabel_a_linked_board_or_tree(self):
        import subprocess
        from layout import SDK
        from pin_image import build_metadata
        repo = REPO
        rev = subprocess.check_output(['git','rev-parse','HEAD'], cwd=repo, text=True).strip()
        tree = subprocess.check_output(['git','rev-parse','HEAD^{tree}'], cwd=repo, text=True).strip()
        record = dict(board='picco', source=rev, tree=tree, sdk=SDK, firmware={'firmware.bin':'app','firmware.elf':'elf'})
        (self.root/'panel-build.json').write_text(json.dumps(record))
        for board,linked_tree in [('x4pro',tree),('picco','0'*40)]:
            (self.root/'firmware.elf').write_bytes(f'\0__fbf_board_{board}\0__fbf_tree_{linked_tree}\0'.encode())
            with self.assertRaisesRegex(ValueError,'missing linked build identity'):
                build_metadata(repo,'picco',rev,self.root,record['firmware'])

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

    def test_scoped_s3_window_requires_guest_pacing_and_all_settings_frames(self):
        from s3_window import original_script
        from verify_runs import verify_pair
        with self.assertRaisesRegex(ValueError, 'guest Home redraw'):
            original_script(b'timeout:90\nready\nshot:home\n')
        row = {'activities': ['SettingsList']*19, 'settings_window': {'refreshes': 19}}
        short = {**row,'settings_window': {'refreshes': 18}}
        with self.assertRaisesRegex(ValueError, 'Settings refresh count'):
            verify_pair('picco-sections','release',None,None,short,row,[],[])
        with self.assertRaisesRegex(ValueError, 'allocation sequence'):
            verify_pair('x4pro-sections','release',None,None,row,row,[(1,4)],[(1,8)])

    def test_s3_realloc_completion_cannot_be_labeled_malloc(self):
        from s3_window import check_realloc
        # The same invocation migrated between entry and the allocator completion callback.
        bad = (498,1,0x3fced008,688,0,123,(0x40389e04,))
        bounds=(0x40389da4,0x40389e0e)
        with self.assertRaisesRegex(ValueError, 'realloc completion mislabeled'):
            check_realloc([bad],bounds)
        check_realloc([(498,3,0x3fced008,688,0x3fced008,123,bad[-1])],bounds)

    def test_clock_event_boundary(self):
        from clock_window import EVENT, split
        rows = [(1,1,32,16,0,10,()), (2,2,32,0,0,11,()), (3,1,68,24,0,12,())]
        digest=hashlib.sha256(b'HTRC\x02\0\0\0')
        for _,kind,ptr,size,old,stamp,stack in rows[:2]:
            digest.update(EVENT.pack(kind,len(stack),ptr,size,old,stamp))
        lines=['HTRC-DISPLAY-RETURN-1 1000',*[f'{i} 2 {digest.hexdigest()}' for i in range(1,21)]]
        self.assertEqual(split(rows,lines,0x1000,20),[(1,16),(2,0)])
        self.assertEqual(split(rows[:-1],lines,0x1000,20),[(1,16),(2,0)])
        with self.assertRaisesRegex(ValueError,'prefix differs'):
            split([(1,1,32,17,0,10,()),*rows[1:]],lines,0x1000,20)
        with self.assertRaisesRegex(ValueError,'markers'):
            split(rows,lines[:-1],0x1000,20)
        with self.assertRaisesRegex(ValueError,'markers'):
            split(rows,lines,0x1004,20)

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
        REPO=Path(sys.argv.pop(1)).resolve()
    sys.path[:0] = [str(REPO/'test/panel_reference'), str(REPO/'test/simple_screen_wire')]
    unittest.main()
