import contextlib
import hashlib
import io
import struct
import tempfile
import unittest
from pathlib import Path

from reference import allocations, compare


def frame(dc, data):
    tagged = b"".join(bytes([dc, value]) for value in data)
    return f"{'-' if dc else data.hex()} {len(data)} {hashlib.sha256(tagged).hexdigest()}"


class ReferenceTest(unittest.TestCase):
    def test_wire_mutations(self):
        command = frame(0, b"\x12")
        plane = frame(1, b"\x01\x02")
        original = [frame(0, b"\x10"), plane, command]
        with tempfile.TemporaryDirectory() as tmp:
            def write(name, records):
                path = Path(tmp) / name
                path.write_text("\n".join(["RESET 1", *records, "END", ""]))
                return path
            baseline = write("base", original)
            with contextlib.redirect_stdout(io.StringIO()):
                compare(baseline, write("repeat", original))
            with self.assertRaisesRegex(ValueError, "independent files"):
                compare(baseline, baseline)
            for mutation in ([*original, command], original[1:], [plane, original[0], command],
                             [original[0], frame(1, b"\x02\x01"), command],
                             [original[0], frame(0, b"\x01\x02"), command],
                             [original[0], frame(1, b"\x01"), frame(1, b"\x02"), command]):
                with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                    compare(baseline, write("candidate", mutation))

    def test_heap_lifetimes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "heap.bin"
            records = [(1, 1, 26135, 0, 1), (1, 2, 26136, 0, 2), (3, 2, 27000, 2, 3),
                       (2, 2, 0, 0, 4), (1, 2, 40000, 0, 5), (1, 2, 52272, 0, 9)]
            path.write_bytes(b"HTRC\x02\0\0\0" + b"".join(
                struct.pack("<HHIIIQI", kind, 1, ptr, size, old, ts, 10)
                for kind, ptr, size, old, ts in records))
            events = allocations(path, [1, 8], lambda _: ["test"])
            self.assertEqual(["realloc", "free", "reset", "live-at-end"], [e["end"] for e in events])


if __name__ == "__main__":
    unittest.main()
