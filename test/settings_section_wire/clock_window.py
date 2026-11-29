"""Bind the Clock heap window to the linked return from its final blocking panel update."""
from hashlib import sha256
import json
import struct

from layout import require

DISPLAY = b'_ZN7freeink14FreeInkDisplay13displayBufferENS0_11RefreshModeEb'
EVENT = struct.Struct('<HHIIIQ')


def functions(path, machine):
    """Locate named functions in a little-endian ELF32 image from the build pins."""
    elf = path.read_bytes()
    require(elf[:6] == b'\x7fELF\x01\x01' and struct.unpack_from('<H', elf, 18)[0] == machine,
            'wrong machine in the heap checkpoint ELF')
    offset, = struct.unpack_from('<I', elf, 32)
    width, count = struct.unpack_from('<HH', elf, 46)
    sections = [struct.unpack_from('<10I', elf, offset+i*width) for i in range(count)]
    for _, kind, _, _, start, size, link, _, _, stride in sections:
        if kind != 2:
            continue
        strings = sections[link][4]
        for pos in range(start, start+size, stride):
            name, address, length, info, _, index = struct.unpack_from('<IIIBBH', elf, pos)
            if info & 15 != 2 or not 0 < index < count or not length:
                continue
            name = elf[strings+name:elf.index(b'\0', strings+name)]
            section = sections[index]
            base = section[4]+address-section[3]
            yield name, address, memoryview(elf)[base:base+length]


def return_address(path):
    matches = []
    for name, address, code in functions(path, 243):
        if name != DISPLAY:
            continue
        i = 0
        while i < len(code):
            half, = struct.unpack_from('<H', code, i)
            word = half & 3 == 3
            if half == 0x8082 or (word and struct.unpack_from('<I', code, i)[0] == 0x8067):
                matches.append(address+i)
            i += 4 if word else 2
    require(len(matches) == 1, 'expected one linked return from FreeInkDisplay::displayBuffer')
    return matches[0]


def split(events, lines, address, display_count):
    require(len(lines) == display_count + 1 and display_count == 20 and
            lines[0] == f'HTRC-DISPLAY-RETURN-1 {address:x}', 'missing or wrong Clock display-return markers')
    digest = sha256(b'HTRC\x02\0\0\0')
    operations = []
    for i, line in enumerate(lines[1:], 1):
        frame, cut, fingerprint = line.split()
        require(int(frame) == i and len(operations) <= int(cut) <= len(events), 'invalid Clock frame boundary')
        for _, kind, ptr, size, old, stamp, stack in events[len(operations):int(cut)]:
            digest.update(EVENT.pack(kind, len(stack), ptr, size, old, stamp))
            digest.update(struct.pack('<'+'I'*len(stack), *stack))
            operations.append((kind, size))
        require(digest.hexdigest() == fingerprint, 'Clock event prefix differs from observer receipt')
    return operations


def measure(folder, events, console, start, address):
    import run
    displays = [e for e in console if 'from clearScreen to displayBuffer' in e['line']]
    require(displays and run.activity_at(console, displays[-1]['t']) == 'WifiSelection',
            'Clock final display was not the Wi-Fi selection checkpoint')
    pcs = [v.split('=',1)[1] for arg in start['qemu'] for v in arg.split(',') if v.startswith('frame-return=')]
    require(pcs == [f'{address:x}'], 'Clock observer uses a different guest return')
    ops = split(events, (folder/'heap.bin.frames').read_text().splitlines(), address, len(displays))
    tail = events[len(ops):]
    requests = [op for op in ops if op[0] in (1,3)]
    return dict(event='FreeInkDisplay::displayBuffer return', pc=f'{address:x}', displays=len(displays),
                events=len(ops), event_sha256=sha256(json.dumps(ops).encode()).hexdigest(),
                requests=len(requests), request_sha256=sha256(json.dumps(requests).encode()).hexdigest(),
                tail_events=len(tail), tail_requests=sum(r[1] in (1,3) for r in tail)), ops
