"""Exercise both heap qualification modes through the same CLI as the runner."""
import hashlib
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def event(kind, address, size, timestamp, pc=2):
    return struct.pack("<HHIIIQI", kind, 1, address, size, 0, timestamp, pc)


class HeapCompletionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.events = root / "heap.bin"
        self.receipt = root / "heap.bin.done"
        self.wire = root / "wire.txt"
        self.write_wire(10)
        self.symbolizer = root / "addr2line"
        self.symbolizer.write_text(
            '#!/bin/sh\ncase "$3" in\n'
            '0x1) echo "freeink::FreeInkDisplay::begin()";;\n'
            '*) echo other;;\nesac\necho fixture.cpp\n')
        self.symbolizer.chmod(0o755)
        self.small = event(1, 1, 8, 11)
        self.panel = event(1, 2, 52272, 12)
        self.extra = event(1, 3, 27000, 13, pc=3)
        self.free = event(2, 3, 0, 14)

    def write_wire(self, *resets):
        rows = [f"RESET {ts}" for ts in resets]
        self.wire.write_text("\n".join([*rows, f"12 1 {'a' * 64}", "END", ""]))

    def capture(self, *records):
        data = b"HTRC\x02\0\0\0" + b"".join(records)
        self.events.write_bytes(data)
        self.receipt.write_text(f"HTRC-DONE-1 {len(records)} {hashlib.sha256(data).hexdigest()} 9 50\n")
        return data

    def qualify(self, permanent, error=None):
        cmd = [sys.executable, Path(__file__).with_name("reference.py"), "heap",
               "--wire", self.wire, "--events", self.events, "--elf", "fixture.elf",
               "--addr2line", self.symbolizer, "--permanent", str(permanent)]
        if permanent:
            cmd += ["--baseline-scenario", "keyboard"]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if error:
            self.assertNotEqual(0, result.returncode)
            self.assertIn(error, result.stderr)
        else:
            self.assertEqual(0, result.returncode, result.stderr)

    def test_boundary_truncation_hides_panel_or_temporary(self):
        data = self.capture(self.small, self.panel, self.extra, self.free)
        self.qualify(1, "temporary allocation inventory differs")
        for permanent, retained in [(0, self.small), (1, self.small + self.panel)]:
            with self.subTest(permanent=permanent):
                self.events.write_bytes(data[:8] + retained)
                self.qualify(permanent, "differs from completion receipt")

    def test_complete_controls(self):
        self.capture(self.small, self.panel)
        self.qualify(1)
        self.qualify(0, "1 large allocations survived")
        self.capture(self.small)
        self.qualify(0)

    def test_same_size_other_trace_and_wrong_count(self):
        self.capture(self.small)
        self.events.write_bytes(self.events.read_bytes()[:-1] + b"\x01")
        self.qualify(0, "differs from completion receipt")
        self.capture(self.small)
        self.receipt.write_text(self.receipt.read_text().replace("DONE-1 1 ", "DONE-1 2 "))
        self.qualify(0, "differs from completion receipt")

    def test_missing_epoch(self):
        self.write_wire(10, 20, 30)
        for times, error in [([21, 31], "missing heap epoch"),
                             ([11, 31], "missing heap epoch"),
                             ([11, 21], "did not span all resets")]:
            with self.subTest(times=times):
                self.capture(*(event(1, 1, 8, t) for t in times))
                self.qualify(0, error)

    def test_unrelated_resets_or_no_shutdown(self):
        self.capture(self.small)
        self.write_wire(1)
        self.qualify(0, "wire resets outside heap capture")
        self.write_wire(10)
        self.receipt.unlink()
        self.qualify(0, "heap.bin.done")


if __name__ == "__main__":
    unittest.main()
