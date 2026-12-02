import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from backend import moodle
from backend.inference import evaluate
from backend.ingestion import extract, public_html
from backend.questions import Item, public_item, rubric, validate_scores


class AssessmentTests(unittest.TestCase):
    def setUp(self):
        self.item = Item(
            kind="oral", language="en", title="Registers", prompt="Explain the role of registers.",
            answer="Private reference answer", rubric=rubric("en")
        )

    def test_scoring_and_student_projection(self):
        data = self.item.model_dump()
        scores = {"Correctness": 30, "Completeness": 20, "Reasoning": 16, "Terminology": 9}
        self.assertEqual(validate_scores(data, scores)["total"], 75)
        for invalid in [dict(scores, Correctness=41), dict(scores, Reasoning=-1),
                        dict(scores, Terminology=True), dict(scores, Unwanted=1)]:
            with self.assertRaises(ValueError):
                validate_scores(data, invalid)
        self.assertEqual(set(public_item(data)), {"kind", "language", "title", "prompt", "options"})

    def test_clarification_does_not_require_graded_feedback(self):
        with patch("backend.inference.complete", return_value={"clarify": True, "followup": False,
                                                               "feedback": "", "scores": {}}):
            self.assertEqual(evaluate({}, self.item.model_dump()), {"clarify": True})

    def test_missing_coaching_uses_the_validated_rubric_score(self):
        scores = {"Correctness": 30, "Completeness": 20, "Reasoning": 16, "Terminology": 9}
        decision = {"clarify": False, "followup": False, "feedback": "", "scores": scores}
        with patch("backend.inference.complete", return_value=decision):
            result = evaluate({"language": "en"}, self.item.model_dump())
        self.assertIn("Completeness", result["feedback"])
        self.assertEqual(result["scores"]["total"], 75)

    def test_rubric_and_question_types(self):
        with self.assertRaises(ValidationError):
            Item.model_validate(dict(self.item.model_dump(), rubric=[{"name": "a", "weight": 99}]))
        with self.assertRaises(ValidationError):
            Item.model_validate(dict(self.item.model_dump(), kind="single", options=[
                {"text": "a", "fraction": 100}, {"text": "b", "fraction": 50}
            ]))
        with self.assertRaises(ValidationError):
            Item.model_validate(dict(self.item.model_dump(), kind="essay", options=[
                {"text": "a", "fraction": 100}
            ]))

    def test_moodle_semantics_and_flagged_type(self):
        items, flagged = moodle.imported(Path("fixtures/mixed.xml").read_bytes(), "en")
        self.assertEqual([item.kind for item in items], ["single", "multiple", "truefalse", "essay"])
        self.assertEqual(flagged[0]["type"], "matching")
        repeated, failures = moodle.imported(moodle.exported([i.model_dump() for i in items]), "en")
        self.assertFalse(failures)
        self.assertEqual([i.model_dump() for i in repeated], [i.model_dump() for i in items])

    def test_import_safety(self):
        from defusedxml.common import DTDForbidden
        with self.assertRaises(DTDForbidden):
            moodle.imported(b'<!DOCTYPE quiz><quiz/>', "en")
        for host in ("localhost", "127.0.0.1", "169.254.169.254", "[::1]", "[::ffff:127.0.0.1]"):
            with self.assertRaises(ValueError):
                public_html("http://" + host + "/")
        body = extract(b"<main><script>hidden</script>This is the permitted source text.</main>", "html")
        self.assertEqual(body, "This is the permitted source text.")
        pdf = extract(Path("fixtures/architecture-sample.pdf").read_bytes(), "pdf")
        self.assertIn("x0 reads as zero", pdf)
        self.assertIn("load-store", extract(Path("fixtures/architecture.md").read_bytes(), "markdown"))
        self.assertIn("UTF-8", extract("Test with UTF-8 characters: attività.".encode(), "text"))


if __name__ == "__main__":
    unittest.main()
