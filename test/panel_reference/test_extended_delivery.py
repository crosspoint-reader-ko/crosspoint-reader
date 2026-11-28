import gzip
import hashlib
from pathlib import Path
import shutil
import tempfile
import unittest

from check_delivery import check_capture


def fixture(directory, payload):
    directory.mkdir(parents=True)
    digest = hashlib.sha256(payload).hexdigest()
    frame = f"12 {len(payload)} {digest}"
    for name, data in {
        "delivered.txt": f"RESET 42\n{frame}\nEND\n",
        "wire.log": f"CS 0 0 0 {len(payload)} {digest}\n",
        "emu-run.jsonl": '{"type":"end","ok":true}\n',
    }.items():
        (directory / (name + ".gz")).write_bytes(gzip.compress(data.encode()))
    full = hashlib.sha256(f"RESET\n{frame}\n".encode()).hexdigest()
    return {"all": {"frames": 2, "sha256": full}, "triggers": 1, "intervals": 1, "empty": 0}


class ExtendedDeliveryTest(unittest.TestCase):
    def test_two_sided_workload_mixup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for side in ("base", "final"):
                menu = root / side / "menu"
                toolbar = root / side / "toolbar"
                expected = fixture(menu, b"\x12menu")
                substituted = fixture(toolbar, b"\x12tool")
                check_capture(menu, "menu", expected)
                shutil.copyfile(toolbar / "delivered.txt.gz", menu / "delivered.txt.gz")
                with self.assertRaisesRegex(ValueError, "clock observer differs"):
                    check_capture(menu, "menu", expected)
                # Even a manifest rebuilt from the wrong file cannot replace the clock record.
                with self.assertRaisesRegex(ValueError, "clock observer differs"):
                    check_capture(menu, "menu", substituted)
            self.assertEqual(gzip.decompress((root / "base/menu/delivered.txt.gz").read_bytes()),
                             gzip.decompress((root / "final/menu/delivered.txt.gz").read_bytes()))

    def test_manifest_binds_records_without_a_clock_event(self):
        with tempfile.TemporaryDirectory() as temp:
            menu = Path(temp) / "menu"
            expected = fixture(menu, b"\x12menu")
            wire = menu / "delivered.txt.gz"
            data = gzip.decompress(wire.read_bytes())
            wire.write_bytes(gzip.compress(data.replace(b"END\n", b"RESET 43\nEND\n")))
            with self.assertRaisesRegex(ValueError, "delivered stream differs from role manifest"):
                check_capture(menu, "menu", expected)
