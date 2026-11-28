"""Negative control for the unit-base inputs used by the default stack audit."""
import gzip
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import screen_stack


class ScreenReferenceTest(unittest.TestCase):
    def test_modified_base_allowance_is_rejected(self):
        base = screen_stack.reference_totals()
        self.assertEqual(base["elf"], screen_stack.BASE)
        base["matched"]["legacy/crash"] += 16
        with tempfile.TemporaryDirectory() as directory:
            tampered = Path(directory) / "base.json.gz"
            tampered.write_bytes(gzip.compress(screen_stack.reference_bytes(base)))
            with patch.object(screen_stack, "PIN", tampered), self.assertRaisesRegex(ValueError, "pinned audit"):
                screen_stack.reference_totals()


if __name__ == "__main__":
    unittest.main()
