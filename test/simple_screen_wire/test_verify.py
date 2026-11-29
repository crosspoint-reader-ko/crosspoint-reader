from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

from instructions import instruction_budget
from keyboard import diagnostic_burst
from verify import INTEGRATION_SOURCE, verify_role, HERE, check_emulator_image, panel_reference, check_identity, distinct, inventory, read, verify_bands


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

    def test_copied_release_cannot_serve_as_integration_parent(self):
        class Parent:
            @staticmethod
            def identity(*args):
                return {"firmware": expected}

        expected = {"firmware.bin": "1" * 64, "firmware.elf": "2" * 64}
        release = {"firmware.bin": "3" * 64, "firmware.elf": "4" * 64}
        cases = read(HERE / "cases.json")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "release"
            source.mkdir()
            (source / "firmware-id.json").write_text(json.dumps(release))
            for case in cases:
                (source / case).mkdir()
            copied = Path(shutil.copytree(source, root / "unit-parent"))
            pin = dict(source=INTEGRATION_SOURCE, image=tmp, firmware=expected)
            with self.assertRaisesRegex(ValueError, "capture used a different build"):
                verify_role(Parent, copied, "integration", pin, cases, "addr2line")
            with self.assertRaisesRegex(ValueError, "wrong integration parent revision"):
                verify_role(Parent, copied, "integration", dict(pin, source="a" * 40), cases, "addr2line")

    def test_every_integration_interval_enforces_one_part_per_thousand(self):
        for index in range(15):
            rows = [dict(base=10000, release=10010) for _ in range(15)]
            instruction_budget(rows, "integration", "x4", None)
            rows[index]["release"] += 1
            with self.subTest(update=index + 1), self.assertRaisesRegex(ValueError, "0.1% instruction budget"):
                instruction_budget(rows, "integration", "x4", None)

    def test_diagnostic_burst_only_accepts_the_reviewed_interval(self):
        frames = [str(i) for i in range(237)]
        self.assertEqual(diagnostic_burst(frames, frames, 16), [])
        allowed = frames[:148] + frames[160:]
        self.assertEqual(diagnostic_burst(frames, allowed, 15), [("delete", 148, 160, 148, 148)])
        for candidate, count in ((allowed, 16), (frames[:147] + frames[159:], 15)):
            with self.assertRaisesRegex(ValueError, "unreviewed"):
                diagnostic_burst(frames, candidate, count)

    def test_paced_start_digest_at_the_same_paths(self):
        image = Path("/firmware")
        start = {"flash": {"app": str(image / "firmware.bin"), "sha256": "1" * 64},
                 "elf": str(image / "firmware.elf")}
        check_emulator_image(start, image, "1" * 64)
        start["flash"]["sha256"] = "2" * 64
        with self.assertRaisesRegex(ValueError, "recorded flash digest"):
            check_emulator_image(start, image, "1" * 64)

    def test_x4_parser_checks_common_record_syntax_with_its_refresh_command(self):
        ref = panel_reference(HERE.parent / "panel_reference")
        with tempfile.TemporaryDirectory() as tmp:
            first, second = (Path(tmp) / name for name in ("base", "candidate"))
            first.write_text("RESET 1\n20 1 " + "0" * 64 + "\nEND\n")
            second.write_bytes(first.read_bytes())
            self.assertEqual(ref.compare(first, second, 0x20), (1, 1))
            for file in (first, second):
                file.write_text(file.read_text().replace("20 1", "20 0"))
            with self.assertRaisesRegex(ValueError, "command length"):
                ref.compare(first, second, 0x20)

    def test_buffered_entry_rejects_two_directories_sharing_one_wire_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base, candidate = root / "base", root / "release"
            base.mkdir()
            candidate.mkdir()
            (base / "wire.txt").write_text("RESET 1\n20 1 " + "0" * 64 + "\nEND\n")
            (candidate / "wire.txt").hardlink_to(base / "wire.txt")
            pins = {r: {"firmware": {"firmware.bin": str(i) * 64, "firmware.elf": str(i + 2) * 64}}
                    for i, r in enumerate(("base", "release"))}
            (root / "pins.json").write_text(json.dumps(pins))
            result = subprocess.run([sys.executable, HERE / "buffered.py", base, candidate, base / "firmware.elf",
                                     candidate / "firmware.elf", "nm", root / "report.json", "--panel", "x4",
                                     "--pins", root / "pins.json"], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("wire comparison requires two independent files", result.stderr)
            self.assertFalse((root / "report.json").exists())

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
