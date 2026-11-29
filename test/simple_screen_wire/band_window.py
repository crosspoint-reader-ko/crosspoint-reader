"""Locate the first instruction on successful band entry and check the replay interval."""
import re


def entry_sites(disassembly):
    lines = disassembly.splitlines()
    calls = [i for i, line in enumerate(lines)
             if re.search(r'\bjal\s+[0-9a-f]+ <PreparedScreenText::beginBand\(\)>$', line)]
    if len(calls) != 1:
        raise ValueError("expected one linked beginBand call")
    branch = calls[0] + 1
    # Some callers preserve the returned boolean before testing a0.
    if re.search(r'\bmv\s+s\d+,a0$', lines[branch]):
        branch += 1
    if not re.search(r'\bbeqz\s+a0,', lines[branch]):
        raise ValueError("unrecognized beginBand result branch")
    return tuple(re.match(r'^\s*([0-9a-f]+):', lines[i])[1] for i in (calls[0], branch + 1))


def replay_interval(marks, allocations):
    if [kind for _, kind in marks] != ["band_call", "band_begin", "cmp_call", "cmp_result"] * 32:
        raise ValueError("incomplete or unordered successful band transitions")
    times = [t for t, _ in marks]
    if times != sorted(times):
        raise ValueError("inconsistent band clock")
    first, last = times[0], times[-1]
    if any(first <= event["start"] <= last for event in allocations):
        raise ValueError("guest allocation during band replay")
    return first, last
