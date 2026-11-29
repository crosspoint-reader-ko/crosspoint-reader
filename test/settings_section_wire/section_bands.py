"""Check prepared band replay on the twelve native-section refreshes of all-six."""
from pathlib import Path
import re
import subprocess
from layout import require

LOOPS = ('GfxRenderer::compareUiBands(XpUiScene const&, XpUiPaint const*, PreparedScreenText&) const',
         'SimpleScreenPresentation::nextComparisonBand()')


def observer_args(elf, objdump):
    from band_window import entry_sites
    comparison, begins, calls = [], [], []
    for method in LOOPS:
        lines = subprocess.check_output([objdump, '-dC', '--disassemble=' + method, elf], text=True)
        begin_call, begin_success = entry_sites(lines)
        calls.append(begin_call)
        begins.append(begin_success)
        instructions = lines.splitlines()
        sites = [i for i, line in enumerate(instructions) if re.search(r'\b(?:jal|jalr)\b.*<memcmp>$', line)]
        require(len(sites) == 1, f'ambiguous linked memcmp in {method}')
        for line in instructions[sites[0]:sites[0] + 2]:
            comparison.append(re.match(r'^\s*([0-9a-f]+):', line)[1])
    return ','.join(f'pc{i}={pc}' for i, pc in enumerate(comparison + begins + calls, 7))


def measure(folder, console, heap):
    from band_window import replay_interval
    import run
    activities = [run.activity_at(console, e['t']) for e in console if 'from clearScreen to displayBuffer' in e['line']]
    allocations = [dict(start=stamp) for _, kind, _, _, _, stamp, _ in heap if kind in (1, 3)]
    marks = []
    examined = []
    display = 0
    lines = (folder / 'prepared-spans.txt').read_text().splitlines()
    require(lines and lines[-1] == 'END' and lines.count('END') == 1, 'missing band-observer completion')
    for line in lines[:-1]:
        stamp, kind, *fields = line.split()
        if kind in ('band_call', 'band_begin', 'cmp_call', 'cmp_result'):
            if kind == 'cmp_result':
                require(int(fields[-1]) == 0, 'prepared band pixels differ')
            marks.append((int(stamp), kind))
        elif kind == 'display':
            require(display < len(activities), 'extra instrumented display')
            if activities[display] == 'Settings':
                replay_interval(marks, allocations)
                examined.append(display + 1)
            marks = []
            display += 1
    require(display == len(activities) and not marks and len(examined) == 12,
            'incomplete two-refresh coverage of the six native sections')
    return dict(refreshes=examined, bands=len(examined) * 32, allocation_requests=0)
