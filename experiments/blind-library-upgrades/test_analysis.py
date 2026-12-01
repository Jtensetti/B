"""Public integrity checks for the analysis. No private study fixtures are used."""

import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

import evaluate


class AnalysisTests(unittest.TestCase):
    def test_exact_bound(self):
        self.assertAlmostEqual(evaluate.bound(1, 2), 1 - .95 ** .5)
        self.assertAlmostEqual(evaluate.bound(300, 300), .05 ** (1 / 300))
        self.assertLess(evaluate.bound(299, 300), .99)
        self.assertGreaterEqual(evaluate.bound(300, 300), .99)
        self.assertEqual(evaluate.bound(0, 3), 0)

    def test_diagnostic_needs_attributed_symbol_and_cause(self):
        rule = [{"code": "E_API_OBSERVATION", "symbol": "py:fees.rate", "detail": "unknown currency"}]
        correct = "B check: E_API_OBSERVATION: py:fees.rate on [33]: unknown currency"
        self.assertEqual(evaluate.attribute(correct, rule), "isolated")
        self.assertIsNone(evaluate.attribute(correct.replace("rate on", "rate2 on"), rule))
        self.assertIsNone(evaluate.attribute(correct.replace("unknown currency", "missing runtime"), rule))
        self.assertIsNone(evaluate.attribute(correct.replace("B check:", "unrelated output:"), rule))
        self.assertIsNone(evaluate.attribute(correct.replace("py:fees.rate", "py:other.call") + "\npy:fees.rate", rule))

    def test_unresolved_baseline_and_false_rejection_remain_in_denominators(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def put(name, data):
                path = root / name
                path.write_text(json.dumps(data))
                return path
            ids = ["a", "b", "c"]
            oracle = put("key", {"cases": [
                {"id": sid, "group": sid, "family": "test", "kind": "control" if sid == "c" else "fault",
                 "diagnostics": [{"code": "E_API_BEHAVIOR", "symbol": "py:fees.rate"}]} for sid in ids]})
            reg = put("reg", {"schema": "b-blind-registration-v1", "method_sha256": evaluate.method_hash(),
                              "oracle_sha256": evaluate.file_hash(oracle), "cohort": "pilot",
                              "cases": dict.fromkeys(ids, "test")})
            positive = {"rc": 1, "stderr": "B check: E_API_BEHAVIOR: py:fees.rate on [3]: expected 6, observed 9"}
            recorded = {"calibration": {"rc": 0}, "baseline": {"rc": 0}, "candidate": positive}
            observations = put("obs", {"schema": "b-blind-observations-v1", "registration_sha256": evaluate.file_hash(reg),
                                       "cases": {"a": recorded, "b": {"calibration": {"rc": None}}, "c": recorded}})
            args = SimpleNamespace(oracle=oracle, registration=reg, observations=observations,
                                   observations_sha256=evaluate.file_hash(observations), out=root / "score")
            evaluate.score(args)
            result = evaluate.read(args.out)
            self.assertEqual(result["observed_sensitivity"], .5)
            self.assertEqual(result["controls_accepted"], 0)
            self.assertIsNone(result["conditional_lower_95"])
            self.assertFalse(result["meets_numeric_gate"])
            # An edited oracle or a changed observation file cannot silently be rescored.
            observations.write_bytes(observations.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "observations hash"):
                evaluate.score(args)
            args.observations_sha256 = evaluate.file_hash(observations)
            oracle.write_bytes(oracle.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "Oracle hash"):
                evaluate.score(args)


if __name__ == "__main__":
    unittest.main()
