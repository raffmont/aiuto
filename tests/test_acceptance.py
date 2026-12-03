"""Regression tests for the acceptance harness helpers. All inputs are synthetic."""
import csv
import io
import json
import unittest
from unittest.mock import MagicMock

from backend.acceptance import item_problems, latency_summary, mic_turns, percentile, review_sheet
from backend.smoke import seed_course


def response(payload):
    reply = MagicMock(status_code=200, headers={"content-type": "application/json"})
    reply.json.return_value = payload
    return reply


class LatencyTests(unittest.TestCase):
    def test_nearest_rank_percentiles_are_observed_values(self):
        values = list(range(1, 101))
        self.assertEqual(percentile(values, 0.95), 95)
        self.assertEqual(percentile([7], 0.99), 7)
        self.assertIsNone(percentile([], 0.5))
        summary = latency_summary([30.04, 10, 20])
        self.assertEqual((summary["count"], summary["p50_ms"], summary["max_ms"]), (3, 20, 30.0))
        self.assertEqual(latency_summary([])["p95_ms"], None)

    def test_microphone_turns_pair_uploads_with_playback_and_interrupts(self):
        events = [
            {"type": "playing", "t": 5},                          # question playback before any answer
            {"type": "interrupt", "t": 8, "audible": True}, {"type": "pause", "t": 8.4},
            {"type": "answer-start", "t": 100}, {"type": "answer-end", "t": 1300, "status": 200},
            {"type": "playing", "t": 1450}, {"type": "playing", "t": 1460},
            {"type": "answer-start", "t": 3000}, {"type": "answer-end", "t": 3200, "status": 503},
            {"type": "interrupt", "t": 4000, "audible": False},
        ]
        turns, interrupts = mic_turns(events)
        self.assertEqual(turns[0], {"status": 200, "server_round_trip_ms": 1200, "response_to_audible_ms": 150,
                                    "upload_to_audible_ms": 1350})
        self.assertEqual(turns[1], {"status": 503, "server_round_trip_ms": 200})
        self.assertEqual(interrupts, [0.4])


class GenerationReviewTests(unittest.TestCase):
    def test_review_sheet_flattens_items_and_skips_other_records(self):
        item = {"kind": "single", "language": "it", "title": "Registro\nzero", "prompt": "Quale registro?",
                "answer": "x0", "options": [{"text": "x0", "fraction": 100}, {"text": "x1", "fraction": 0}],
                "evidence": [{"source_id": 1, "quote": "x0 vale sempre zero"}]}
        lines = [json.dumps({"check": "generation job"}), "",
                 json.dumps({"check": "generated item", "version_id": 9, "item": item,
                             "flags": {"grounded": True, "ambiguity": False, "exact_evidence": True, "duplicate": None}})]
        rows = list(csv.DictReader(io.StringIO(review_sheet(lines))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Registro zero")
        self.assertEqual(rows[0]["options"], "x0 (100%) | x1 (0%)")
        self.assertEqual(rows[0]["reviewer_correct"], "")

    def test_structural_checks_by_type(self):
        evidence = [{"source_id": 1, "quote": "q"}]
        good = {"kind": "multiple", "prompt": "p", "answer": "a", "evidence": evidence,
                "options": [{"text": t, "fraction": f} for t, f in [("A", 50), ("B", 50), ("C", 0), ("D", 0)]]}
        self.assertEqual(item_problems(good), [])
        bad = dict(good, evidence=[], options=good["options"][:3] + [{"text": "a ", "fraction": 0}])
        self.assertIn("no evidence excerpt", item_problems(bad))
        self.assertIn("duplicate options", item_problems(bad))
        truefalse = {"kind": "truefalse", "prompt": "p", "answer": "a", "evidence": evidence,
                     "options": [{"text": "true", "fraction": 100}, {"text": "false", "fraction": 100}]}
        self.assertEqual(item_problems(truefalse), ["true/false needs two options and one key"])


class SeedCourseTests(unittest.TestCase):
    def test_seed_course_uses_student_enrollment_and_synthetic_flag(self):
        # Regression: the soak check looked the course up through the professor, who may no longer lead it.
        student = MagicMock()
        student.get.return_value = response([
            {"id": 3, "title": "Computer Architecture", "synthetic": False},
            {"id": 7, "title": "Computer Architecture", "synthetic": True},
        ])
        self.assertEqual(seed_course(student), "/courses/7")
        student.get.return_value = response([])
        with self.assertRaises(SystemExit):
            seed_course(student)


if __name__ == "__main__":
    unittest.main()
