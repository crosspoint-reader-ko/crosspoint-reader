"""Admit the S3 observer, and the guest-paced Settings section captures."""
from hashlib import sha256
import json
import re
import struct
from clock_window import DISPLAY, EVENT, functions
from layout import require

PACED = ('x4pro-sections', 'picco-sections')
PACED_INPUT = (*PACED, 'x4pro-settled')
HOME = 'FBF_HOME_REDRAW_COMPLETE'


def symbols(path):
    found = {}
    for name, addr, code in functions(path, 94):
        if name == b'multi_heap_realloc':
            found['realloc'] = (addr,addr+len(code))
        elif re.fullmatch(rb'_RNvNtNtCs\w+_6xp_ffi3app8settings5enter',name):
            found['enter'] = addr
        elif name == DISPLAY:
            code = bytes(code)
            # The next instruction runs after the blocking panel driver's display call.
            call_and_load = bytes.fromhex('e00600820245')
            require(code.count(call_and_load) == 1, 'ambiguous S3 panel completion')
            found['display'] = addr + code.index(call_and_load) + 3
    require(set(found)=={'enter','display','realloc'}, 'missing S3 guest checkpoint symbol')
    return found


def check_realloc(records, bounds):
    for seq,kind,_,_,old,_,stack in records:
        if stack and bounds[0] <= stack[0] < bounds[1] and kind != 2:
            require(kind==3 and old!=0, f'S3 event {seq}: direct realloc completion mislabeled')


def original_script(data):
    prefix=b'timeout:90\nwait-log:'+HOME.encode()+b'\nshot:home\n'
    require(data.startswith(prefix), 'S3 first touch is missing the guest Home redraw checkpoint')
    return b'timeout:90\nready\nshot:home\n' + data[len(prefix):]


def measure(folder, records, syms, console, steps, row):
    import run
    marker, = [e for e in console if e['line']==HOME]
    touch = next(e for e in steps if e.get('step')=='touch')
    completed = [run.activity_at(console,e['t']) for e in console
                 if e['t'] <= marker['t'] and 'from clearScreen to displayBuffer' in e['line']]
    require(completed == ['Boot','Home','Home'] and marker['t'] <= touch['t'],
            'S3 first touch preceded the Home redraw')
    start = steps[0]
    for option, name in (('frame-return','display'),('settings-enter','enter')):
        values = [v.split('=',1)[1] for arg in start['qemu'] for v in arg.split(',') if v.startswith(option+'=')]
        require(values==[f'{syms[name]:x}'], 'S3 observer uses a different guest checkpoint')
    lines = (folder/'heap.bin.frames').read_text().splitlines()
    require(lines[0]==f"HTRC-DISPLAY-RETURN-1 {syms['display']:x}", 'S3 display marker header')
    h = sha256(b'HTRC\x02\0\0\0')
    previous = ordinal = 0
    cut = None
    for line in lines[1:]:
        frame, *tail = line.split()
        if frame == 'SETTINGS':
            address, raw, fingerprint = tail
            require(address==f"{syms['enter']:x}" and cut is None and ordinal==len(row['before_settings']),
                    'S3 Settings entry does not agree with the recorded startup displays')
            cut = int(raw)
        else:
            ordinal += 1
            raw,fingerprint = tail
            require(int(frame)==ordinal, 'missing S3 display return')
        end = int(raw)
        require(previous<=end<=len(records), 'invalid S3 event boundary')
        for _,kind,ptr,size,old,clock,stack in records[previous:end]:
            h.update(EVENT.pack(kind,len(stack),ptr,size,old,clock))
            h.update(struct.pack('<'+'I'*len(stack),*stack))
        require(h.hexdigest()==fingerprint,'S3 event prefix differs from observer receipt')
        previous = end
    require(cut is not None and ordinal == row['refreshes'], 'incomplete S3 display or entry capture')
    operations = [(r[1],r[3]) for r in records[cut:]]
    return dict(event='xp_ffi::app::settings::enter', startup_refreshes=len(row['before_settings']),
                startup_events=cut, startup_requests=sum(r[1] in (1,3) for r in records[:cut]),
                refreshes=len(row['activities']), events=len(operations),
                requests=sum(k in (1,3) for k,_ in operations),
                event_sha256=sha256(json.dumps(operations).encode()).hexdigest()), operations
