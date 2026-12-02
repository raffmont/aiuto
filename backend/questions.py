from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

KINDS = ("oral", "single", "multiple", "truefalse", "essay")
Blankless = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Criterion(Input):
    name: Blankless
    weight: Annotated[int, Field(strict=True, gt=0, le=100)]


class Option(Input):
    text: Blankless
    fraction: Annotated[float, Field(ge=-100, le=100, allow_inf_nan=False)]
    feedback: str = Field("", max_length=2000)


class Evidence(Input):
    source_id: Annotated[int, Field(strict=True, gt=0)]
    quote: Blankless


class Item(Input):
    kind: Literal["oral", "single", "multiple", "truefalse", "essay"]
    language: Literal["en", "it"]
    title: Blankless
    prompt: Blankless
    answer: Blankless
    rubric: list[Criterion] = Field(min_length=1, max_length=10)
    evidence: list[Evidence] = Field(default_factory=list, max_length=12)
    options: list[Option] = Field(default_factory=list, max_length=16)
    alternatives: list[Blankless] = Field(default_factory=list, max_length=10)
    misconceptions: list[Blankless] = Field(default_factory=list, max_length=10)
    followups: list[Blankless] = Field(default_factory=list, max_length=5)
    feedback: str = Field("", max_length=4000)
    difficulty: Literal["introductory", "intermediate", "advanced"] = "intermediate"
    category: str = Field("", max_length=300)

    @model_validator(mode="after")
    def consistent(self):
        names = [entry.name.casefold() for entry in self.rubric]
        if len(set(names)) != len(names) or sum(entry.weight for entry in self.rubric) != 100:
            raise ValueError("Rubric criteria must be unique and weights must sum to 100")
        positives = [option.fraction for option in self.options if option.fraction > 0]
        if len({option.text.casefold() for option in self.options}) != len(self.options):
            raise ValueError("Option text must be unique")
        if self.kind in {"oral", "essay"}:
            if self.options:
                raise ValueError("Open questions cannot have grading options")
        elif len(self.options) < 2:
            raise ValueError("Multiple choice questions need at least two options")
        elif self.kind in {"single", "truefalse"} and positives != [100]:
            raise ValueError("Exactly one choice must have a fraction of 100")
        elif self.kind == "multiple" and (len(positives) < 2 or abs(sum(positives) - 100) > 0.0002):
            raise ValueError("At least two positive fractions must add up to 100")
        if self.kind == "truefalse" and {o.text.casefold() for o in self.options} != {"true", "false"}:
            raise ValueError("True/false options must have canonical true and false text")
        return self


def rubric(language):
    names = ("Correttezza", "Completezza", "Ragionamento", "Terminologia") if language == "it" else (
        "Correctness", "Completeness", "Reasoning", "Terminology"
    )
    return [{"name": name, "weight": weight} for name, weight in zip(names, (40, 30, 20, 10))]


def validate_scores(item, scores):
    limits = {criterion["name"]: criterion["weight"] for criterion in item["rubric"]}
    if not isinstance(scores, dict) or scores.keys() != limits.keys():
        raise ValueError("Scores must match the rubric criteria")
    if any(type(value) is not int or not 0 <= value <= limits[name] for name, value in scores.items()):
        raise ValueError("Scores must be whole numbers within rubric bounds")
    return {"criteria": scores, "total": sum(scores.values())}


def evidence_ok(conn, course_id, item):
    if not item.evidence:
        return False
    for evidence in item.evidence:
        row = conn.execute(
            "SELECT body,scope_only FROM sources WHERE course_id=%s AND id=%s", (course_id, evidence.source_id)
        ).fetchone()
        if not row or row["scope_only"] or evidence.quote not in row["body"]:
            return False
    return True


def public_item(item):
    result = {key: item[key] for key in ("kind", "language", "title", "prompt")}
    result["options"] = [{"text": option["text"]} for option in item["options"]]
    return result
