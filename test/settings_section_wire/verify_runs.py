"""Check raw captures against pre-capture image pins and the frozen unit base."""
import hashlib
import clock_window
import s3_window
import settled_panel
import section_bands
import json
from pathlib import PurePosixPath
import re
from difflib import SequenceMatcher

from layout import BASE, CASES, IMAGES, INHERITED, S3, directories, inventory, read, require, sha
from pin_image import build_metadata, identity, machines
from freeze_workloads import checkpoints, s3_frames, wire_sha

BASE_ELF = {
    'c3': '1df16e94af4848c185d5c90b2d383d98d96713d3cab03840f5991629c531322b',
    'x4pro': '0d4e8695ab05c62bc7a7470c94928fcdb1ed9dce0b779d2147785c5d5d478e77',
    'picco': 'f1bd59442cd49758e1442abaa06ee270c02c586f63edf4d7e47f2d448ba3892f',
}


def images(root, pins, tip, repo, cli=None):
    from flash_image import composed_sha256
    inventory(directories(root), IMAGES, root)
    inventory(directories(pins), IMAGES, pins)
    result = {}
    for board, roles in IMAGES.items():
        inventory(directories(root/board), roles, board)
        inventory([p.stem for p in (pins/board).glob('*.json')], roles, pins/board)
        for role in roles:
            d = root/board/role
            row = read(pins/board/(role + '.json'))
            require((row['board'], row['role'], row['source']) == (board, role, BASE if role == 'base' else tip),
                    f'{d}: incorrect board, role or source')
            require(identity(d) == row['files'], f'{d}: image differs from build pins')
            require(build_metadata(repo, board, row['source'], d, row['files']) == row['metadata_sha256'],
                    f'{d}: independent build receipt differs')
            if role == 'base':
                require(row['files']['firmware.elf'] == BASE_ELF[board], f'{d}: wrong frozen base ELF')
            inventory(row['flash'], machines(board), d)
            for machine, flash in row['flash'].items():
                require(re.fullmatch('[0-9a-f]{64}', flash), f'{d}: invalid flash SHA')
                if cli:
                    require(composed_sha256(d, machine, cli) == flash, f'{d}: composer disagrees with build pin')
            result[board,role] = row
        for field in ('firmware.elf','firmware.bin'):
            require(len({result[board,r]['files'][field] for r in roles}) == len(roles), f'{board}: reused {field}')
        for machine in machines(board):
            require(len({result[board,r]['flash'][machine] for r in roles}) == len(roles), f'{board}: reused boot flash')
    return result


def machine_for(case):
    return case.split('-')[0] if case in S3 else 'x4' if case == 'x4' else 'x3'


def boot(start, pin, case):
    from flash_image import check_flash
    machine = machine_for(case)
    require(start['machine'] == machine, f'{case}: wrong machine')
    check_flash(start, pin['flash'][machine])
    d = PurePosixPath(pin['recorded_image'])
    elf = str(d/'firmware.elf')
    require(d.is_absolute() and start['elf'] == elf and start['flash']['app'] == str(d/'firmware.bin')
            and start['firmware'] == str(d), f'{case}: emulator image/ELF path differs from independent pin')
    args = start['qemu']
    heap_elf = [piece[4:] for arg in args for piece in arg.split(',') if piece.startswith('elf=')]
    require(heap_elf == [elf], f'{case}: wrong observer ELF')
    require(('uc8279.uc8253=off' in args) == (case == 'uc8279d'), f'{case}: wrong controller')
    require(start['pacing']['input_quiet_ms'] == (0 if case in ('timed','timed-repeat') else 200),
            f'{case}: input pacing differs')
    require(start['guest_clock'] and '-rtc' in args and args[args.index('-rtc')+1] == 'base=2026-01-01T09:00:00,clock=vm',
            f'{case}: wrong guest clock')


def script(folder, spec, case=None):
    emu = folder/'emu/script.txt'
    data = emu.read_bytes()
    frozen = s3_window.original_script(data) if case in s3_window.PACED_INPUT else data
    require(hashlib.sha256(frozen).hexdigest() == spec['script'], f'{folder}: wrong workload script')
    if (folder/'steps.txt').exists():
        require((folder/'steps.txt').read_bytes() == data, f'{folder}: source script differs')
    return emu


def intervals(frames):
    # The UC8253 DRF is followed by the old-plane upload and data stop.
    segments = []
    start = 0
    for i, row in enumerate(frames):
        if row.startswith('12 '):
            require([v.split()[0] for v in frames[i+1:i+4]] == ['10','-','11'], 'incomplete post-DRF sequence')
            segments.append(frames[start:i+4])
            start = i+4
    require(start == len(frames), 'unassigned trailing controller records')
    return segments


def timed_report(base, diagnostic):
    a, b = intervals(base), intervals(diagnostic)
    def describe(parts, start, end):
        if start == end:
            return None
        return {'refreshes_inclusive':[start+1,end],
                'cs_inclusive':[1+sum(map(len,parts[:start])),sum(map(len,parts[:end]))],
                'interval_sha256':[wire_sha(seg) for seg in parts[start:end]]}
    rows = []
    for op,i,j,k,l in SequenceMatcher(None, list(map(tuple,a)), list(map(tuple,b)), autojunk=False).get_opcodes():
        if op != 'equal':
            rows.append({'operation':op, 'base':describe(a,i,j), 'diagnostic':describe(b,k,l)})
    delta = len(a)-len(b)
    cuts = [describe(a,i,i+delta) for i in range(len(a)-delta+1)
            if delta > 0 and a[:i]+a[i+delta:] == b]
    cs_delta = len(base)-len(diagnostic)
    exact_cs = [[i+1,i+cs_delta] for i in range(len(diagnostic)+1)
                if cs_delta>0 and base[:i]+base[i+cs_delta:]==diagnostic]
    return {'base_cs':len(base),'diagnostic_cs':len(diagnostic),'base_refreshes':len(a),'diagnostic_refreshes':len(b),
            'byte_equal':base == diagnostic,'exact_omitted_intervals':cuts,'exact_contiguous_cs_deletions_inclusive':exact_cs,'interval_differences':rows}


def burst_receipt(folder):
    row = read(folder/'burst.json')
    require(row['keys'] == 'down down down up up down up'.split() and row['hold_ms'] == row['gap_ms'] == 150
            and row['clock'] == 'ns' and 0 <= row['queue_after_ns'] - row['queue_before_ns'] < 150_000_000,
            f'{folder}: incomplete or altered guest-timed input')


def comparison_indices(case, n, specs):
    if case in INHERITED:
        return specs[case]['converted_refreshes']
    if case == 'popup':
        return [1,6,7,8]
    if case == 'footnotes':
        return [1,*range(6,16),18,19]
    return [1,*range(6,n+1)]


def inspect(folder, case, role, pin, spec, repo_specs, checkpoints_pc=None):
    import reference, run, verify
    from wire_receipt import verify_wire
    emu = folder/'emu'
    events = run.records(emu/'run.jsonl')
    run.validate_steps(events, script(folder,spec,case), emu)
    boot(events[0], pin, case)
    console = run.records(emu/'console.jsonl')
    shots = checkpoints(events,console,emu,run)
    require(shots == spec['shots'], f'{folder}: changed checkpoint')
    n = events[-1]['metrics']['panel_refreshes']
    timed = case in ('timed','timed-repeat')
    if timed:
        burst_receipt(folder)
    row = {'refreshes':n,'checkpoints':len(shots),'pngs':[s[-1] for s in shots]}
    if case in S3:
        frames = s3_frames(emu,console,run)
        displays = [run.activity_at(console,e['t']) for e in console if 'from clearScreen to displayBuffer' in e['line']]
        require(len(displays) == n and len(frames) == 19 and frames == spec['frames'], f'{folder}: S3 frames or refreshes')
        row.update(settings_frames=frames, activities=displays[displays.index('SettingsList'):],
                   before_settings=displays[:displays.index('SettingsList')])
        if case == 'x4pro-settled':
            row['panel_frames'] = settled_panel.frames(folder, n, events[0], checkpoints_pc['display'])
        resets = [int((folder/'heap.bin.done').read_text().split()[3])]
    else:
        verify_wire(folder, pin['flash'][machine_for(case)])
        frames,resets,count = reference.wire(folder/'wire.txt', 0x20 if case == 'x4' else 0x12)
        require(len(resets)==1 and n == count, f'{folder}: incomplete reset/refresh stream')
        if role == 'base':
            require(wire_sha(frames) == spec['wire'] and n == spec['refreshes'], f'{folder}: changed unit-base wire')
        row.update(cs=len(frames)-1, wire_sha256=wire_sha(frames))
        if case in ('x4','uc8279d'):
            require(all('[FBF]' not in e['line'] for e in console), f'{folder}: unsupported comparison')
        else:
            expected = comparison_indices(case,n,repo_specs) if role == 'compare' else []
            verify.verify_bands(console,expected,n)
            row['compared_refreshes'] = expected
    if case in ('x4','uc8279d') and role != 'compare':
        row['instructions'] = [int(s.split()[4]) for s in (folder/'spans.txt').read_text().splitlines()
                               if s.split()[1]=='display']
        require(len(row['instructions'])==n, f'{folder}: missing instruction spans')
    records = reference.heap_records(folder/'heap.bin',resets,True)
    if case == 'all-six' and role == 'compare':
        records = list(records)
        row['prepared_sections'] = section_bands.measure(folder, console, records)
    operations = None
    if case == 'clock' or case in S3:
        records = list(records)
        if case == 'clock':
            row['clock_window'], operations = clock_window.measure(folder, records, console, events[0], checkpoints_pc)
        else:
            s3_window.check_realloc(records, checkpoints_pc['realloc'])
            window, scoped = s3_window.measure(folder, records, checkpoints_pc, console, events, row)
            row['settings_window'] = window
            operations = scoped if case in s3_window.PACED else [(r[1], r[3]) for r in records]
    requests = [(k,size) for _,k,_,size,*_ in records if k in (1,3)]
    require(requests, f'{folder}: empty request trace')
    row.update(requests=len(requests), request_sha256=hashlib.sha256(json.dumps(requests).encode()).hexdigest())
    return row,operations if operations is not None else requests


def wire_pair(case, role, folder, base, row):
    import reference
    trigger = 0x20 if case == 'x4' else 0x12
    first, second = base/'wire.txt', folder/'wire.txt'
    require(not first.samefile(second), f'{folder}: reused base capture')
    if case == 'timed' and role == 'compare':
        a,b = [reference.wire(p,trigger)[0][1:] for p in (first,second)]
        row['guest_timed_comparison'] = timed_report(a,b)
        print('Guest-timed diagnostic against unit base:',json.dumps(row['guest_timed_comparison']))
    else:
        reference.compare(first,second,trigger)


def verify_pair(case,role,folder,base,row,base_row,requests,original):
    if case in S3:
        require(row['activities'] == base_row['activities'] and len(row['activities'])==19,
                f'{case}: changed Settings refresh order')
        if case in s3_window.PACED:
            require(row['settings_window']['refreshes'] == base_row['settings_window']['refreshes'] == 19,
                    f'{case}: Settings refresh count changed')
        else:
            require(row['refreshes']==base_row['refreshes'], f'{case}: refresh count changed')
            settled_panel.compare(base_row, row)
    else:
        wire_pair(case,role,folder,base,row)
    if role == 'release':
        require(original == requests, f'{case}: release allocation sequence differs')
        if case in ('x4','uc8279d'):
            delta=[100*(b/a-1) for a,b in zip(base_row['instructions'],row['instructions'],strict=True)]
            require(max(map(abs,delta))<0.1, f'{case}: instruction drift')
            row['instruction_delta_percent'] = delta


def read_start(folder):
    # The observer writes this start stamp independently for every emulator invocation.
    return int((folder/'heap.bin.done').read_text().split()[3])


def verify_runs(root, pins, specs, repo_specs, address_book=None):
    import reference
    inventory(directories(root),CASES,root)
    inventory(specs, CASES, 'frozen workload inventory')
    result = {}
    for case, roles in CASES.items():
        d = root/case
        inventory(directories(d),roles,d)
        board = machine_for(case) if case in S3 else 'c3'
        print(case,flush=True)
        rows = {}
        for role in roles:
            row, requests = inspect(d/role,case,role,pins[board,role],specs[case],repo_specs,
                                    address_book[board,role] if case == 'clock' or case in S3 else None)
            if case == 'clock' and role == 'base':
                controls = root.parent/'clock-stock'
                inventory(directories(controls), {'1','2','3'}, controls)
                observed = []
                paths = [d/role]
                for trial in ('1','2','3'):
                    folder = controls/trial
                    require(all(not (folder/'heap.bin').samefile(other/'heap.bin') for other in paths),
                            'Clock stock control reused a heap trace')
                    control, ops = inspect(folder,case,role,pins[board,role],specs[case],repo_specs,address_book[board,role])
                    start = read_start(folder)
                    require(start not in [read_start(other) for other in paths], 'Clock stock control reused a boot')
                    require(ops == requests, f'Clock stock {trial}: guest-event sequence differs')
                    observed.append(control['clock_window'])
                    paths.append(folder)
                row['stock_controls'] = observed
            rows[role] = row
            if role == 'base':
                original = requests
                continue
            verify_pair(case,role,d/role,d/'base',row,rows['base'],requests,original)
        result[case] = rows
    # Both runs are independent timed captures and use the same frozen workload.
    reference.compare(root/'timed/base/wire.txt', root/'timed-repeat/base/wire.txt')
    reference.compare(root/'timed/base/wire.txt', root/'timed-repeat/release/wire.txt')
    return result
