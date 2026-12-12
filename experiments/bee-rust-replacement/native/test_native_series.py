"""Small deterministic tests, never a substitute for the locked comparison."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from compare_native import ARMS, DEADLINE_NS, EDITS, HERE, PAIRS, case, command, lock, run, verdict, verify_answer


class NativeSeriesTest(unittest.TestCase):
    def test_locked_edits_change_answers_not_inputs(self):
        lock()
        for name in EDITS:
            data, answer = case(name)
            edited_data, edited_answer = case(name, True)
            self.assertEqual(data, edited_data)
            self.assertNotEqual(answer, edited_answer)

    def test_one_loss_or_exact_deadline_fails(self):
        labels = ("clean", "edited")
        samples = [{arm: {k: {"kernel_ns": 10, "first_answer_ns": 20} for k in labels}
                    for arm in ARMS} for _ in range(PAIRS)]
        self.assertEqual(verdict(samples), {k: {"late_pairs": [], "slower_pairs": []} for k in labels})
        samples[0]["bee"]["clean"]["kernel_ns"] = 11
        samples[-1]["bee"]["clean"]["first_answer_ns"] = DEADLINE_NS
        samples[1]["bee"]["edited"]["kernel_ns"] = 12
        samples[0]["bee"]["edited"]["first_answer_ns"] = DEADLINE_NS + 1
        self.assertEqual(verdict(samples), {
            "clean": {"late_pairs": [PAIRS], "slower_pairs": [1]},
            "edited": {"late_pairs": [1], "slower_pairs": [2]}})
        with self.assertRaises(ValueError):
            verdict(samples[1:])

    def test_rejects_wrong_pid_result_or_clock(self):
        for message in (b"[1]\n2\n99", b"[1.0]\n2\n7", b"[2]\n2\n7", b"[1]\n0\n7"):
            with self.assertRaises(ValueError):
                verify_answer(message, 7, [1])

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("cc"), "Linux and cc required")
    def test_meter_observes_provider_in_launched_process(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            command("cc", "-Wall", "-Wextra", "-Werror", HERE.parent / "meter.c", "-o", root / "meter")
            src = root / "test.c"
            src.write_text('#include <stdio.h>\n#include <unistd.h>\n'
                           'int main(void){printf("[12]\\n1\\n%ld\\n",(long)getpid()); return 0;}')
            command("cc", src, "-o", root / "test")
            self.assertEqual(run(root, root / "test", b"", [12], [])["kernel_ns"], 1)
