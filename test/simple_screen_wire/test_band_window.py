import unittest

from band_window import replay_interval, entry_sites


class ReplayWindow(unittest.TestCase):
    def test_first_strip_allocation(self):
        marks = [(100 + 10 * i, kind) for i, kind in enumerate(
            ["band_call", "band_begin", "cmp_call", "cmp_result"] * 32)]
        self.assertEqual(replay_interval(marks, [{"start": 99}]), (100, 1370))
        with self.assertRaisesRegex(ValueError, "guest allocation"):
            replay_interval(marks, [{"start": 115}])
        with self.assertRaisesRegex(ValueError, "transitions"):
            replay_interval(marks[1:], [])

    def test_successful_branch_only(self):
        call = "100: 00 jal 200 <PreparedScreenText::beginBand()>\n"
        branch = "106: 00 beqz a0,200\n108: 00 lw a0,4(sp)"
        for save in ("", "104: 00 mv s1,a0\n"):
            self.assertEqual(entry_sites(call + save + branch), ("100", "108"))
        with self.assertRaisesRegex(ValueError, "result branch"):
            entry_sites(call + branch.replace("beqz", "bnez"))
