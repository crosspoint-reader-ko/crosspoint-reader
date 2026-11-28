"""Check candidate source selection with PlatformIO Core and two compatible checkouts."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import build_candidate


@unittest.skipUnless(shutil.which("pio"), "requires PlatformIO Core")
class BuildRootsTest(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for variable in ("PLATFORMIO_SRC_DIR", "PLATFORMIO_INCLUDE_DIR", "PLATFORMIO_LIB_DIR", "PLATFORMIO_MONITOR_SPEED"):
            os.environ.pop(variable, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "candidate"
        self.other = self.root / "previous"
        subprocess.check_call(["git", "init", "-q", self.repo])
        (self.repo / ".gitignore").write_text("platformio.local.ini\n")
        (self.repo / "platformio.ini").write_text(
            "[platformio]\nextra_configs = platformio.local.ini\n[env:default]\nplatform = native\n")
        for directory in ("src", "include", "lib"):
            (self.repo / directory).mkdir()
            (self.repo / directory / ".keep").touch()
        source = self.repo / "src/main.cpp"
        source.write_text("int main() { return 0; }\n")
        git = ["git", "-C", self.repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid"]
        subprocess.check_call([*git, "add", "."])
        subprocess.check_call([*git, "commit", "--no-gpg-sign", "-qm", "previous"])
        subprocess.check_call(["git", "clone", "-q", self.repo, self.other])
        source.write_text("int main() { return 1; }\n")
        subprocess.check_call([*git, "commit", "--no-gpg-sign", "-qam", "candidate"])
        self.local = self.repo / "platformio.local.ini"

    def test_refuses_redirected_roots_before_build(self):
        out = self.root / "output"
        with patch.object(subprocess, "check_call") as compile_candidate:
            for directory in ("src", "include", "lib"):
                key = directory + "_dir"
                for via in ("environment", "personal configuration"):
                    with self.subTest(directory=directory, via=via), patch.dict(os.environ):
                        variable = "PLATFORMIO_" + key.upper()
                        if via == "environment":
                            self.local.write_text("[platformio]\n")
                            os.environ[variable] = str(self.other / directory)
                        else:
                            self.local.write_text(f"[platformio]\n{key} = ../previous/{directory}\n")
                        with self.assertRaisesRegex(ValueError, "candidate " + key + " resolves to"):
                            build_candidate.build(self.repo, out, "addr2line")
                        compile_candidate.assert_not_called()
                        self.assertFalse(out.exists())

    def test_keeps_personal_settings_for_accepted_roots(self):
        self.local.write_text("[platformio]\nsrc_dir = ./src\n[env:default]\nmonitor_speed = 57600\n")
        # Inspect the actual build environment at the point where compilation would start.
        with patch.object(subprocess, "check_call", side_effect=InterruptedError) as compile_candidate:
            with self.assertRaises(InterruptedError):
                build_candidate.build(self.repo, self.root / "output", "addr2line")
        kwargs = compile_candidate.call_args.kwargs
        config = subprocess.check_output(["pio", "project", "config", "--json-output"], text=True, **kwargs)
        sections = dict(json.loads(config))
        for directory in ("src", "include", "lib"):
            self.assertEqual(dict(sections["platformio"])[directory + "_dir"], str(self.repo / directory))
        self.assertEqual(dict(sections["env:default"])["monitor_speed"], 57600)
