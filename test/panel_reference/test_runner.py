"""Capture provenance and qualification gates with a synthetic successful CLI run."""
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import run


class RunnerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.tools = self.root / "tools"
        self.tools.mkdir()
        for name in ("cli", "qemu-system-riscv32", "wire", "heap"):
            (self.tools / name).write_text(name)
        self.base = self.make_firmware("base")
        self.tip = self.make_firmware("tip")
        self.enter_patch("BASE_FIRMWARE", {p.name: run.sha(p) for p in self.base.iterdir()})
        stub = patch.object(run.subprocess, "run", side_effect=self.emulate)
        stub.start()
        self.addCleanup(stub.stop)
        nm = patch.object(run.subprocess, "check_output", side_effect=self.nm)
        nm.start()
        self.addCleanup(nm.stop)
        self.a = self.args("first", self.base)
        self.b = self.args("second", self.base)
        self.c = self.args("third", self.tip)

    def enter_patch(self, name, value):
        stub = patch.object(run, name, value)
        stub.start()
        self.addCleanup(stub.stop)

    def nm(self, cmd, **kwargs):
        name, source = cmd[-1].read_text().split()
        return f"__fbf_source_{source} A 0 \n"

    def make_firmware(self, name, source="1" * 40):
        fw = self.root / name
        fw.mkdir()
        elf = f"{name} {source}".encode()
        (fw / "firmware.elf").write_bytes(elf)
        (fw / "firmware.bin").write_bytes(bytes(0xb0) + hashlib.sha256(elf).digest())
        if name != "base":
            run.save(fw / "panel-build.json", {"source": source, "firmware": run.image_hashes(fw)})
        return fw

    def args(self, name, firmware):
        base = firmware == self.base
        return SimpleNamespace(source=run.BASE_SOURCE if base else "1" * 40, firmware=firmware, base=base,
                               scenario="keyboard", out=self.root / name, pack_with=None, permanent=1,
                               goldens=self.root / "goldens", cli=self.tools / "cli", qemu=self.tools,
                               wire_plugin=self.tools / "wire", heap_plugin=self.tools / "heap", addr2line="addr2line")

    def emulate(self, cmd, **kwargs):
        if cmd[1] == "flash":
            assert cmd[2:4] == ["--machine", "x3"]
            cmd[-1].write_bytes(b"synthetic flash" + (cmd[-2] / "firmware.bin").read_bytes())
            return SimpleNamespace(returncode=0)
        if cmd[2] == "heap":
            return SimpleNamespace(stdout=b"[]\n")
        emu = cmd[cmd.index("--out") + 1]
        (emu / "shots").mkdir(parents=True)
        script = cmd[cmd.index("--script") + 1]
        shutil.copyfile(script, emu / "script.txt")
        fw = cmd[2]
        qemu = [str(self.tools / "qemu-system-riscv32"), "-machine", "x3", "-rtc", f"base={run.RTC},clock=vm"]
        qemu.extend(arg[len("--qemu-arg="):] for arg in cmd if str(arg).startswith("--qemu-arg="))
        staged = []
        for i, arg in enumerate(cmd):
            if arg == "--put":
                host, dest = cmd[i + 1].split("=")
                staged.append({"host": host, "card_dir": dest})
        flash_sha = hashlib.sha256(b"synthetic flash" + (fw / "firmware.bin").read_bytes()).hexdigest()
        rows = [{"type": "start", "run_dir": str(emu), "flash": {"app": str(fw / "firmware.bin"), "sha256": flash_sha},
                 "elf": str(fw / "firmware.elf"), "machine": "x3", "qemu": qemu, "card": {"staged": staged}}]
        acts = {"connectivity": "Settings", "koreader-settings": "KOReaderSettings", "keyboard-text": "KeyboardEntry"}
        console = [{"line": "-> UC8253", "t": 0}, {"line": "Starting CrossPoint version " + run.BANNER, "t": 0}]
        actions = script.read_text().splitlines()
        for i, action in enumerate(actions):
            step, _, arg = action.partition(":")
            row = {"type": "step", "step": step, "text": action, "i": i, "t": i, "ok": True}
            if step == "press":
                row["key"] = arg
            if step == "shot":
                row.update(name=arg, file=f"shots/{arg}.png")
                (emu / row["file"]).write_bytes(arg.encode())
                console.append({"line": f"Entering activity: {acts[arg]}", "t": i})
            rows.append(row)
        rows.append({"type": "end", "ok": True, "interrupted": False, "failed_step": None, "error": None,
                     "steps": len(actions), "metrics": {"panel_refreshes": 1}})
        for name, values in [("run", rows), ("console", console)]:
            (emu / (name + ".jsonl")).write_text("".join(json.dumps(row) + "\n" for row in values))
        (emu.parent / "wire.txt").write_text(f"RESET {1 if fw == self.base else 2}\n12 1 " + "0" * 64 + "\nEND\n")
        for name in ("heap.bin", "heap.bin.done"):
            (emu.parent / name).write_text(name)
        return SimpleNamespace(returncode=0)

    def expected(self, a):
        return run.identity(a.firmware, a.source, a.base, a.addr2line)

    def capture(self, a):
        run.capture(a, self.expected(a))

    def qualify(self, a):
        run.finish(a, self.expected(a))

    def bootstrap(self):
        self.capture(self.a)
        self.capture(self.b)
        self.b.pack_with = self.a.out
        self.qualify(self.b)

    def test_bootstrap_and_qualify(self):
        self.bootstrap()
        self.capture(self.c)
        self.qualify(self.c)
        self.assertEqual(sorted(p.name for p in self.c.goldens.iterdir()), ["keyboard.json", "keyboard.txt.gz"])
        self.assertNotIn(str(self.root), (self.c.goldens / "keyboard.json").read_text())
        # Swapping the two independent captures reproduces both published files byte-for-byte.
        self.a.goldens = self.root / "regenerated"
        self.a.pack_with = self.b.out
        self.qualify(self.a)
        for file in self.c.goldens.iterdir():
            self.assertEqual(file.read_bytes(), (self.a.goldens / file.name).read_bytes())

    def test_base_relabelled_candidate(self):
        self.a.base = False
        self.a.source = self.c.source
        with self.assertRaisesRegex(ValueError, "independent"):
            self.expected(self.a)

    def test_base_capture_with_expected_candidate_artifacts(self):
        self.capture(self.a)
        self.c.out = self.a.out
        with self.assertRaisesRegex(ValueError, "capture identity"):
            self.qualify(self.c)

    def test_fresh_capture_rejects_stale_nonbase(self):
        self.c.firmware = self.make_firmware("stale", "2" * 40)
        with self.assertRaisesRegex(ValueError, "build record"):
            self.capture(self.c)
        self.assertFalse(self.c.out.exists())
        # Even an edited build record cannot relabel the source linked into the ELF.
        run.save(self.c.firmware / "panel-build.json", {"source": self.c.source,
                                                        "firmware": run.image_hashes(self.c.firmware)})
        with self.assertRaisesRegex(ValueError, "ELF source"):
            self.capture(self.c)
        self.assertFalse(self.c.out.exists())

    def test_candidate_requires_build_record(self):
        (self.tip / "panel-build.json").unlink()
        with self.assertRaisesRegex(ValueError, "build record"):
            self.capture(self.c)

    def test_check_only_substituted_valid_pair(self):
        self.capture(self.c)
        self.c.firmware = self.make_firmware("other", self.c.source)
        with self.assertRaisesRegex(ValueError, "capture identity"):
            self.qualify(self.c)

    def test_check_only_rejects_stale_flash_even_with_updated_manifest(self):
        self.capture(self.a)
        log = self.a.out / "emu/run.jsonl"
        rows = run.records(log)
        rows[0]["flash"]["sha256"] = "0" * 64
        log.write_text("".join(json.dumps(row) + "\n" for row in rows))
        path = self.a.out / "capture.json"
        manifest = json.loads(path.read_text())
        manifest["files"]["emu/run.jsonl"] = run.sha(log)
        run.save(path, manifest)
        with self.assertRaisesRegex(ValueError, "recorded flash digest"):
            self.qualify(self.a)

    def test_historical_shared_manifest_still_binds_raw_files(self):
        self.capture(self.a)
        path = self.a.out / "capture.json"
        manifest = json.loads(path.read_text())
        del manifest["wire_receipt_sha256"]
        run.save(path, manifest)
        (self.a.out / "wire-receipt.json").unlink()
        self.qualify(self.a)
        wire = self.a.out / "wire.txt"
        wire.write_text(wire.read_text().replace("RESET 1", "RESET 2"))
        with self.assertRaisesRegex(ValueError, "recorded content mismatch"):
            self.qualify(self.a)

    def test_swapping_only_raw_wire_between_authenticated_runs(self):
        self.capture(self.a)
        self.capture(self.c)
        for source, target in ((self.c, self.a), (self.a, self.c)):
            with self.subTest(role=target.out.name):
                wire = target.out / "wire.txt"
                original = wire.read_bytes()
                self.assertNotEqual(original, (source.out / "wire.txt").read_bytes())
                # The normalized CS streams and refresh counts already agree.
                run.compare(source.out / "wire.txt", wire)
                shutil.copyfile(source.out / "wire.txt", wire)
                flash = run.composed_sha256(target.firmware, "x3", target.cli)
                with self.assertRaisesRegex(ValueError, "capture receipt"):
                    run.verify_wire(target.out, flash)
                wire.write_bytes(original)

    def test_check_only_changed_app(self):
        self.capture(self.c)
        with (self.tip / "firmware.bin").open("ab") as f:
            f.write(b"changed")
        with self.assertRaisesRegex(ValueError, "capture identity"):
            self.qualify(self.c)

    def test_check_only_changed_elf(self):
        self.capture(self.c)
        (self.tip / "firmware.elf").write_text("changed")
        with self.assertRaisesRegex(ValueError, "descriptor"):
            self.qualify(self.c)

    def test_check_only_wrong_source(self):
        self.capture(self.c)
        self.c.source = "2" * 40
        with self.assertRaisesRegex(ValueError, "capture identity"):
            self.qualify(self.c)

    def test_copied_capture_is_not_independent(self):
        self.capture(self.a)
        shutil.copytree(self.a.out, self.b.out)
        self.b.pack_with = self.a.out
        with self.assertRaisesRegex(ValueError, "independent emulator runs"):
            self.qualify(self.b)

    def test_changed_script_copy(self):
        self.capture(self.a)
        (self.a.out / "emu/script.txt").write_text("ready\n")
        with self.assertRaisesRegex(ValueError, "capture identity"):
            self.qualify(self.a)

    def test_stale_reference_fields(self):
        self.bootstrap()
        self.capture(self.c)
        path = self.c.goldens / "keyboard.json"
        original = json.loads(path.read_text())
        for field in ("source", "firmware", "scenario", "script", "script_sha256", "media", "trace",
                      "trace_sha256", "tools", "protocol"):
            with self.subTest(field=field):
                run.save(path, {**original, field: "stale"})
                with self.assertRaisesRegex(ValueError, "reference provenance"):
                    self.qualify(self.c)

    def test_changed_packed_reference(self):
        self.bootstrap()
        self.capture(self.c)
        with (self.c.goldens / "keyboard.txt.gz").open("ab") as f:
            f.write(bytes(4))
        with self.assertRaisesRegex(ValueError, "trace digest"):
            self.qualify(self.c)

    def test_reference_requires_same_observer(self):
        self.capture(self.a)
        self.b.wire_plugin.write_bytes(b"different observer")
        self.capture(self.b)
        self.b.pack_with = self.a.out
        with self.assertRaisesRegex(ValueError, "different media, protocol or tools"):
            self.qualify(self.b)

    def test_reject_changed_observer_source(self):
        self.capture(self.a)
        changed = run.protocol()
        changed["sources"]["wire.c"] = "0" * 64
        with patch.object(run, "protocol", return_value=changed), self.assertRaisesRegex(ValueError, "capture identity"):
            self.qualify(self.a)

    def test_launch_checks_machine_rtc_and_plugins(self):
        self.capture(self.a)
        start = run.records(self.a.out / "emu/run.jsonl")[0]
        for flag in ("-machine", "-rtc", "-plugin"):
            altered = list(start["qemu"])
            altered[altered.index(flag) + 1] = "other"
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "unexpected inputs"):
                run.validate_launch({**start, "qemu": altered}, self.a)

    def test_substituted_wire_capture(self):
        self.capture(self.a)
        with (self.a.out / "wire.txt").open("a") as trace:
            trace.write("different capture")
        with self.assertRaisesRegex(ValueError, "capture identity"):
            self.qualify(self.a)

    def test_missing_reordered_or_failed_workload_records(self):
        self.capture(self.a)
        script = run.HERE / "scenarios/keyboard.txt"
        emu = self.a.out / "emu"
        rows = run.records(emu / "run.jsonl")
        first_shot = next(i for i, row in enumerate(rows) if row.get("step") == "shot")
        mutations = {
            "no shots": [row for row in rows if row.get("step") != "shot"],
            "missing action": rows[:4] + rows[5:],
            "out of order": rows[:3] + [rows[4], rows[3]] + rows[5:],
            "wrong key": rows[:3] + [{**rows[3], "key": "back"}] + rows[4:],
            "wrong shot": rows[:first_shot] + [{**rows[first_shot], "name": "wrong"}] + rows[first_shot + 1:],
            "failed action": rows[:3] + [{**rows[3], "ok": False}] + rows[4:],
            "no end": rows[:-1],
            "failed end": rows[:-1] + [{**rows[-1], "ok": False}],
            "interrupted": rows[:-1] + [{**rows[-1], "interrupted": True}],
            "wrong count": rows[:-1] + [{**rows[-1], "steps": 1}],
        }
        for name, mutation in mutations.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                run.validate_steps(mutation, script, emu)

    def test_picker_needs_independent_screenshot(self):
        script = self.root / "scenario.txt"
        script.write_text("shot:sleep-picker\n")
        (self.root / "shots").mkdir()
        (self.root / "shots/sleep-picker.png").write_bytes(b"Settings without a popup")
        rows = [{"type": "start"}, {"type": "step", "step": "shot", "text": "shot:sleep-picker", "i": 0,
                 "name": "sleep-picker", "file": "shots/sleep-picker.png", "ok": True, "t": 1},
                {"type": "end", "steps": 1, "ok": True, "interrupted": False, "failed_step": None, "error": None}]
        with self.assertRaisesRegex(ValueError, "picker screenshot"):
            run.validate_steps(rows, script, self.root)


if __name__ == "__main__":
    unittest.main()
