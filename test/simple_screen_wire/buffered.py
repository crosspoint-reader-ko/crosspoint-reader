"""Compare physical CS records, update spans, requested heap sizes, and keyboard PC counts."""
import argparse
import bisect
from collections import Counter
import json
from pathlib import Path
import re
import struct
import subprocess

from keyboard import workload, heap_records
from reference import require_distinct_wire
from instructions import instruction_budget, scanning_ops
from verify import verify_wire, composed_sha256, HERE, check_emulator_image, check_identity, distinct, panel_reference, read, require

p = argparse.ArgumentParser()
for key in ('base_run', 'final_run', 'base_elf', 'final_elf', 'nm', 'dest'):
    p.add_argument(key, type=Path)
p.add_argument("--panel", required=True, choices=("x4", "uc8279d"))
p.add_argument("--reference-role", choices=("base", "integration"), default="base")
p.add_argument("--objdump", help="defaults to the objdump next to the supplied nm")
p.add_argument("--pins", required=True, type=Path)
p.add_argument("--reference-root", type=Path, default=HERE.parent / "panel_reference")
p.add_argument("--addr2line", default="riscv32-esp-elf-addr2line")
p.add_argument("--cli", help="offline flash composer (default: EINK_CLI or eink-qemu on PATH)")
a = p.parse_args()
pins = read(a.pins)
roles = (a.reference_role, "release")
distinct({role: pins[role]["firmware"] for role in roles}, roles)
ref = panel_reference(a.reference_root)
require(a.base_run.resolve() != a.final_run.resolve(), "cannot compare a capture with itself")
require_distinct_wire(a.base_run / "wire.txt", a.final_run / "wire.txt")
for role, capture, elf in zip(roles, (a.base_run, a.final_run), (a.base_elf, a.final_elf)):
    image = check_identity(ref, role, pins[role], read(capture / "firmware-id.json"), a.addr2line)
    require(elf.resolve() == image / "firmware.elf", "wrong ELF for span attribution")
    events = ref.records(capture / "emu/run.jsonl")
    machine = "x4" if a.panel == "x4" else "x3"
    flash_sha = composed_sha256(image, machine, a.cli)
    check_emulator_image(events[0], image, flash_sha)
    verify_wire(capture, flash_sha)
    workload(ref, capture, a.panel, read(a.reference_root / "goldens/keyboard.json"), events)
    _, resets, _ = ref.wire(capture / "wire.txt", 0x20 if a.panel == "x4" else 0x12)
    require(len(resets) == 1, "buffered route reset after boot")
    for _ in heap_records(capture / "heap.bin", resets, True):
        pass
    require(events[-1]["metrics"]["panel_refreshes"] == 15, "incomplete buffered-panel route")


count, refreshes = ref.compare(a.base_run / "wire.txt", a.final_run / "wire.txt", 0x20 if a.panel == "x4" else 0x12)


def pre_display(folder):
    records = []
    start = None
    for line in (folder/'spans.txt').read_text().splitlines():
        ts, mark, _, _, instructions = line.split()
        if mark in ('boot', 'dialog', 'update'):
            start = int(ts)
        if mark == 'display':
            require(start is not None, 'display without render entry')
            records.append((start, int(ts), int(instructions)))
            start = None
    return records

def allocation_sizes(folder, spans):
    raw = (folder/'heap.bin').read_bytes()
    require(raw[:8] == b'HTRC\x02\0\0\0', 'invalid heap capture')
    events = [[] for _ in spans]
    i = 8
    while i < len(raw):
        kind, depth, _, size, _, stamp = struct.unpack_from('<HHIIIQ', raw, i)
        i += 24 + 4 * depth
        require(i <= len(raw), 'truncated heap record')
        if kind in (1, 3):
            for j, (lo, hi, _) in enumerate(spans):
                if lo <= stamp <= hi:
                    events[j].append(size)
                    break
    return events

def symbols(folder, elf):
    syms = []
    for row in subprocess.check_output([a.nm,'-nSC',elf],text=True).splitlines():
        m = re.match(r'^(\w+) (\w+) [TtWw] (.*)$',row)
        if m:
            syms.append((int(m[1],16), int(m[2],16), m[3]))
    syms.sort()
    starts = [s[0] for s in syms]
    counts = Counter()
    for line in (folder/'spans.txt.pcs').read_text().splitlines():
        pc, count = line.split()
        pc = int(pc,16)
        start, length, name = syms[bisect.bisect_right(starts,pc)-1]
        counts[name if pc < start+length else 'unresolved'] += int(count)
    return counts

spans = [pre_display(v) for v in [a.base_run, a.final_run]]
require(len(spans[0]) == len(spans[1]) == 15, 'missing display span')
sizes = [allocation_sizes(v,s) for v,s in zip([a.base_run,a.final_run], spans)]
pc = [symbols(d,e) for d,e in [(a.base_run,a.base_elf),(a.final_run,a.final_elf)]]
delta = pc[1].copy()
delta.subtract(pc[0])
rows = []
for i,(before,after) in enumerate(zip(*spans)):
    rows.append(dict(update=i+1,base=before[2],release=after[2],delta=after[2]-before[2],
                     allocations_base=sizes[0][i],allocations_release=sizes[1][i]))
objdump = a.objdump or a.nm.with_name(a.nm.name.removesuffix("nm") + "objdump")
instruction_budget(rows, a.reference_role, a.panel, lambda: [
    scanning_ops(objdump, elf, folder)
    for elf, folder in ((a.base_elf, a.base_run), (a.final_elf, a.final_run))])
require(refreshes == 15, 'wrong refresh count')
for folder in (a.base_run, a.final_run):
    require(read(folder/'emu/metrics.json')['panel_refreshes'] == refreshes, 'inconsistent panel metrics')
require(sizes[0] == sizes[1], 'different requested allocation sizes during a paint')
expected = {
    2: [768, 8, 32] if a.panel == "x4" else [768],
    14: [34, 35, 31, 31, 24, 48],
    15: [1, 768, 96, 512, 1],
}
require(sizes[0] == [expected.get(i, []) for i in range(1, 16)],
        "frozen base allocation sequence missing or changed")
report = dict(cs=count,refreshes=refreshes,
              updates=rows,keyboard_symbol_delta={k:v for k,v in sorted(delta.items(),key=lambda kv:-abs(kv[1])) if v})
a.dest.write_text(json.dumps(report,indent=2)+'\n')
print('CS', report['cs'], 'refreshes',report['refreshes'])
for row in rows:
    print(row['update'], row['delta'], format(100*row['delta']/row['base'],'.3f'), row['allocations_base']==row['allocations_release'])
print('keyboard scanning:',pc[0]['xp_font_scanning'],pc[1]['xp_font_scanning'])
