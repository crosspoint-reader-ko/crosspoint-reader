"""Bound each buffered update against its reference, including the reviewed FBF-1 keyboard delta."""
import re
import subprocess

from verify import require


def scanning_ops(objdump, elf, capture):
    assembly = subprocess.check_output(
        [objdump, "-d", "--disassemble=xp_font_scanning", elf], text=True)
    counts = {int(pc, 16): int(n) for pc, n in
              map(str.split, (capture / "spans.txt.pcs").read_text().splitlines())}
    return [(op.strip(), counts.get(int(pc, 16), 0)) for pc, op in
            re.findall(r"^\s*([0-9a-f]+):\s+[0-9a-f]+\s+(.+)$", assembly, re.M)]


def instruction_budget(rows, reference, panel, scanning):
    require(len(rows) == 15, "expected fifteen instruction intervals")
    for update, row in enumerate(rows, 1):
        before, after = row["base"], row["release"]
        require(min(before, after) > 0, f"update {update}: missing instruction count")
        if abs(after - before) * 1000 <= before:
            continue
        require(reference == "base" and update == 15,
                f"update {update}: exceeded 0.1% instruction budget against {reference}")
        # The FBF-1 keyboard baseline predates the two extra instructions in xp_font_scanning.
        calls = 1948 if panel == "x4" else 1949
        original = ["addi\ta0,a0,2047", "lbu\ta0,2005(a0)", "ret"]
        current = original[:2] + ["addi\ta0,a0,-1", "seqz\ta0,a0", "ret"]
        expected = [[(op, calls) for op in ops] for ops in (original, current)]
        require(scanning() == expected and after - before == 2 * calls + 19,
                "keyboard delta differs from reviewed FBF-1 instruction attribution")
