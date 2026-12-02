import io
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError
from pypdf import PdfReader, PdfWriter

from backend import moodle
from backend.inference import evaluate, verify_item
from backend.ingestion import PDF_PAGE_LIMIT, extract, public_html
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

    def test_malformed_model_output_is_retried_once(self):
        scores = {"Correctness": 30, "Completeness": 20, "Reasoning": 16, "Terminology": 9}
        decision = {"clarify": False, "followup": False, "feedback": "Synthetic feedback.", "scores": scores}
        with patch("backend.inference.complete", side_effect=[ValueError("truncated"), decision]) as complete:
            result = evaluate({"language": "en"}, self.item.model_dump())
        self.assertEqual(complete.call_count, 2)
        self.assertEqual(result["scores"]["total"], 75)
        with patch("backend.inference.complete", side_effect=ValueError("truncated")):
            with self.assertRaises(ValueError):
                evaluate({"language": "en"}, self.item.model_dump())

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

    def test_truefalse_verification_checks_the_key_against_an_independent_cited_verdict(self):
        source = {"id": 12, "text": "The x0 register reads as zero. Writes to x0 are ignored."}
        item = Item(
            kind="truefalse", language="en", title="Registers", prompt="The x0 register reads as zero.",
            answer="True", rubric=rubric("en"),
            evidence=[{"source_id": 12, "quote": source["text"]}],
            options=[{"text": "true", "fraction": 100}, {"text": "false", "fraction": 0}],
        ).model_dump()
        citation = {"source_id": 12, "quote": "The x0 register reads as zero."}
        for verdict, quote, expected in [
            ("true", citation, True),
            ("true", None, False),
            ("true", dict(citation, quote="Invented evidence."), False),
            ("false", citation, False),
            ("insufficient", None, False),
            ("contradictory", None, False),
        ]:
            with self.subTest(verdict=verdict, citation=quote):
                responses = [
                    {"grounded": True, "ambiguity": False, "notes": "Generic review approved the evidence."},
                    {"ambiguity": False, "notes": "Clear wording."},
                    {"verdict": verdict, "citation": quote, "notes": "Synthetic verdict."},
                ]
                with patch("backend.inference.complete", side_effect=responses) as complete:
                    flags = verify_item(item, [source])
                self.assertEqual(flags["grounded"], expected)
                self.assertEqual(flags["truth_verified"], expected)
                self.assertEqual(complete.call_args.args[1], {
                    "statement": item["prompt"], "language": "en", "sources": [source],
                })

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


class VoiceDecodingTests(unittest.TestCase):
    def test_resampled_answer_keeps_its_final_samples(self):
        import numpy as np
        import soundfile as sf
        from backend import voice

        rate = 44100
        tone = (0.2 * np.sin(2 * np.pi * 220 * np.arange(rate) / rate)).astype("float32")  # Synthetic 1 s tone.
        buffer = io.BytesIO()
        sf.write(buffer, tone, rate, format="WAV")
        captured = {}

        class Model:
            def transcribe(self, samples, **_options):
                captured["samples"] = len(samples)
                return [], None

        with patch("backend.voice.whisper", return_value=Model()):
            self.assertEqual(voice.transcribe(buffer.getvalue(), "en"), "")
        self.assertEqual(captured["samples"], 16000)


class PdfImportTests(unittest.TestCase):
    @staticmethod
    def synthetic_pdf(pages, encrypted=False):
        writer = PdfWriter()
        sample = PdfReader("fixtures/architecture-sample.pdf").pages[0]
        for _ in range(pages):
            writer.add_page(sample)
        if encrypted:
            writer.encrypt("synthetic-test-password")
        with io.BytesIO() as output:
            writer.write(output)
            return output.getvalue()

    def test_imports_a_pdf_over_the_previous_page_limit(self):
        pdf = self.synthetic_pdf(201)
        self.assertEqual(extract(pdf, "pdf").count("x0 reads as zero"), 201)

    def test_distinguishes_pdf_page_limit_from_encryption(self):
        with self.assertRaisesRegex(ValueError, "exceeds 600 pages"):
            extract(self.synthetic_pdf(PDF_PAGE_LIMIT + 1), "pdf")
        with self.assertRaisesRegex(ValueError, "PDF is encrypted"):
            extract(self.synthetic_pdf(1, encrypted=True), "pdf")

    def test_pdf_text_limit_counts_across_pages(self):
        single_page = self.synthetic_pdf(1)
        pdf = self.synthetic_pdf(2)
        with patch("backend.ingestion.PDF_TEXT_LIMIT", len(extract(single_page, "pdf")) + 20):
            self.assertIn("x0 reads as zero", extract(single_page, "pdf"))
            with self.assertRaisesRegex(ValueError, "PDF text exceeds"):
                extract(pdf, "pdf")


if __name__ == "__main__":
    unittest.main()
