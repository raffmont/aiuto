import json
from pathlib import Path
from typing import Literal

import httpx
from pydantic import StrictBool

from .questions import Evidence, Input, Item, rubric, validate_scores

LLM = "http://llm:8080/v1/chat/completions"


def complete(prompt, payload, schema, tokens):
    response = httpx.post(
        LLM, trust_env=False, timeout=httpx.Timeout(160.0, connect=5.0),
        json={
            "model": "aiuto", "temperature": 0.1, "max_tokens": tokens,
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_schema", "json_schema": {"name": prompt, "schema": schema}},
            "messages": [
                {"role": "system", "content": Path(f"prompts/{prompt}.txt").read_text()},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
        },
    )
    response.raise_for_status()
    choice = response.json()["choices"][0]
    if choice["finish_reason"] == "length":
        raise ValueError(f"{prompt} exceeded the response budget")
    return json.loads(choice["message"]["content"])


class Review(Input):
    grounded: StrictBool
    ambiguity: StrictBool
    notes: str


class Ambiguity(Input):
    ambiguity: StrictBool
    notes: str


class TruthReview(Input):
    verdict: Literal["true", "false", "insufficient", "contradictory"]
    citation: Evidence | None
    notes: str


def verify_item(item, sources):
    cited_ids = {entry["source_id"] for entry in item["evidence"]}
    cited_sources = [source for source in sources if source["id"] in cited_ids]
    review = Review.model_validate(complete("verify", {"item": item, "sources": cited_sources},
                                            Review.model_json_schema(), 280))
    student_view = {
        "kind": item["kind"], "language": item["language"], "prompt": item["prompt"],
        "choices": [option["text"] for option in item["options"]],
    }
    ambiguity = Ambiguity.model_validate(complete("ambiguity", student_view, Ambiguity.model_json_schema(), 180))
    flags = dict(review.model_dump(), ambiguity=review.ambiguity or ambiguity.ambiguity,
                 ambiguity_notes=ambiguity.notes)
    if item["kind"] == "truefalse":
        truth = TruthReview.model_validate(complete("verify_truth", {
            "statement": item["prompt"], "language": item["language"], "sources": sources,
        }, TruthReview.model_json_schema(), 420))
        key = next(option["text"].casefold() for option in item["options"] if option["fraction"] == 100)
        citation = truth.citation.model_dump() if truth.citation else None
        attached = citation is not None and any(
            entry["source_id"] == citation["source_id"] and citation["quote"] in entry["quote"]
            for entry in item["evidence"]
        )
        exact = attached and any(
            source["id"] == citation["source_id"] and citation["quote"] in source["text"]
            for source in cited_sources
        )
        verified = truth.verdict == key and exact
        flags.update(grounded=review.grounded and verified, truth_verified=verified,
                     truth_verdict=truth.verdict, truth_notes=truth.notes, truth_citation=citation)
    return flags


def generation_schema(kind):
    schema = Item.model_json_schema()
    properties = schema["properties"]
    required = schema["required"]
    for key in ("language", "kind", "difficulty", "rubric", "options"):
        properties.pop(key)
        if key in required:
            required.remove(key)
    required.extend(("evidence", "alternatives", "misconceptions", "followups"))
    properties["evidence"]["minItems"] = 1
    if kind == "truefalse":
        properties["truth"] = {"type": "boolean", "description": "Whether the statement in prompt is true"}
        required.append("truth")
    elif kind in {"single", "multiple"}:
        correct = 1 if kind == "single" else 2
        properties["correct_options"] = {
            "type": "array", "minItems": correct, "maxItems": correct,
            "items": {"type": "string"}, "description": "Distinct correct option texts",
        }
        properties["distractors"] = {
            "type": "array", "minItems": 2, "maxItems": 3,
            "items": {"type": "string"}, "description": "Distinct, plausible incorrect option texts",
        }
        required.extend(("correct_options", "distractors"))
    return schema


def draft(payload):
    language, kind, difficulty = (payload[key] for key in ("language", "kind", "difficulty"))
    data = complete("generate", payload, generation_schema(kind), 1500)
    options = []
    if kind == "truefalse":
        truth = data.pop("truth")
        if type(truth) is not bool:
            raise ValueError("Invalid true/false decision")
        options = [{"text": "true", "fraction": 100 if truth else 0},
                   {"text": "false", "fraction": 0 if truth else 100}]
    elif kind in {"single", "multiple"}:
        correct = data.pop("correct_options")
        wrong = data.pop("distractors")
        options = [{"text": text, "fraction": 100 / len(correct)} for text in correct]
        options.extend({"text": text, "fraction": 0} for text in wrong)
        # Choice order carries no signal about the answer in either the bank or the preview.
        options.sort(key=lambda option: option["text"].casefold())
    item = Item.model_validate(dict(data, kind=kind, language=language, difficulty=difficulty,
                                    rubric=rubric(language), options=options))
    return item, verify_item(item.model_dump(), payload["sources"])


def evaluate(payload, item):
    limits = {criterion["name"]: criterion["weight"] for criterion in item["rubric"]}
    structure = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "clarify": {"type": "boolean"}, "followup": {"type": "boolean"}, "feedback": {"type": "string", "minLength": 1, "maxLength": 260},
            "scores": {"type": "object", "additionalProperties": False, "required": list(limits),
                       "properties": {name: {"type": "integer", "minimum": 0, "maximum": value}
                                      for name, value in limits.items()}},
        },
        "required": ["clarify", "followup", "feedback", "scores"],
    }
    for attempt in range(2):
        try:
            # Malformed or truncated model output is retried once, like an invalid decision.
            data = complete("evaluate", dict(payload, assessment=item), structure, 200)
            if type(data["clarify"]) is not bool:
                raise ValueError("Invalid examiner decision")
            if data["clarify"]:
                return {"clarify": True}
            if type(data["followup"]) is not bool:
                raise ValueError("Invalid examiner follow-up decision")
            scores = validate_scores(item, data["scores"])
            feedback = data["feedback"]
            if not isinstance(feedback, str) or len(feedback.strip()) > 260:
                raise ValueError("Invalid examiner feedback")
            if not feedback.strip():
                criterion = min(limits, key=lambda name: scores["criteria"][name] / limits[name])
                if payload["language"] == "it":
                    feedback = f"Rivedi il criterio {criterion}: {scores['criteria'][criterion]}/{limits[criterion]}."
                else:
                    feedback = f"Review the {criterion} criterion: {scores['criteria'][criterion]}/{limits[criterion]}."
            return dict(data, feedback=feedback, scores=scores)
        except (ValueError, KeyError):
            if attempt == 1:
                raise
