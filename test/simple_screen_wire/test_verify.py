from pathlib import Path
import tempfile
import unittest

from verify import check_identity, distinct, inventory, read, verify_bands


class SimpleScreenWire(unittest.TestCase):
    def test_inventory_is_independent_of_capture(self):
        cases = read(Path(__file__).with_name("cases.json"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "missing"):
                inventory(root, cases)
            for case in cases:
                (root / case).mkdir()
            inventory(root, cases)
            (root / "crash").rmdir()
            with self.assertRaisesRegex(ValueError, "crash"):
                inventory(root, cases)

    def test_self_comparison_and_wrong_image(self):
        hashes = {r: {"firmware.bin": str(i) * 64, "firmware.elf": str(i + 3) * 64}
                  for i, r in enumerate(("base", "release", "comparison"))}
        distinct(hashes)
        with self.assertRaisesRegex(ValueError, "distinct"):
            distinct(dict(hashes, comparison=hashes["release"]))

        class Reference:
            @staticmethod
            def identity(image, source, base, addr2line):
                return {"firmware": hashes["base"]}

        base = dict(image=".", source="a" * 40, firmware=hashes["base"])
        with self.assertRaisesRegex(ValueError, "capture used a different build"):
            check_identity(Reference, "base", base, hashes["release"], "addr2line")
        with self.assertRaisesRegex(ValueError, "independent image pins"):
            check_identity(Reference, "base", dict(base, firmware=hashes["release"]), hashes["release"], "addr2line")

    def test_each_required_refresh_compares_the_last_row(self):
        done = {"line": "Wait complete:  X3_DRF"}
        success = {"line": "[12] [INF] [FBF] Compared bands=32 rows=528 last=1"}
        verify_bands([done, success, done], [2], 2)
        for events in ([done, done], [success, done, done], [done, success, success, done],
                       [done, {"line": "[13] [ERR] [FBF] failed at row 527"}, done],
                       [done, {"line": success["line"].replace("last=1", "last=17")}, done],
                       [done, {"line": success["line"].replace("bands=32", "bands=31")}, done]):
            with self.subTest(events=events), self.assertRaises(ValueError):
                verify_bands(events, [2], 2)
        verify_bands([done], [], 1)
        with self.assertRaisesRegex(ValueError, "observed"):
            verify_bands([success, done], [], 1)


if __name__ == "__main__":
    unittest.main()
