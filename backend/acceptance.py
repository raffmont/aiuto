"""Pure helpers shared by the acceptance harnesses. Import only the standard library here."""
import csv
import io
import json
import math

REVIEW_COLUMNS = [
    "language", "kind", "version_id", "title", "prompt", "answer", "options", "evidence",
    "model_grounded", "model_ambiguity", "exact_evidence", "duplicate", "truth_verified",
    "reviewer_correct", "reviewer_grounded", "reviewer_unambiguous", "reviewer_usable", "reviewer_notes",
]


def percentile(values, fraction):
    """Nearest-rank percentile, so a reported p95 is always an observed value."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[rank - 1]


def latency_summary(values):
    """Summarize millisecond samples without inventing values for empty phases."""
    values = [round(value, 1) for value in values]
    return {
        "count": len(values),
        "p50_ms": percentile(values, 0.50), "p95_ms": percentile(values, 0.95),
        "p99_ms": percentile(values, 0.99), "max_ms": max(values) if values else None,
    }


def mic_turns(events):
    """Pair each answer upload with the next audible playback and any interruption.

    Events are browser records with `type` and a monotonic `t` in milliseconds:
    answer-start, answer-end (with `status`), playing, pause and interrupt.
    """
    events = sorted(events, key=lambda event: event["t"])
    turns, open_turn = [], None
    for event in events:
        kind = event["type"]
        if kind == "answer-start":
            if open_turn:
                turns.append(open_turn)
            open_turn = {"upload_start": event["t"]}
        elif kind == "answer-end" and open_turn and "response" not in open_turn:
            open_turn["response"] = event["t"]
            open_turn["status"] = event.get("status")
        elif kind == "playing" and open_turn and "response" in open_turn and "playing" not in open_turn:
            open_turn["playing"] = event["t"]
    if open_turn:
        turns.append(open_turn)
    rows = []
    for turn in turns:
        row = {"status": turn.get("status")}
        if "response" in turn:
            row["server_round_trip_ms"] = round(turn["response"] - turn["upload_start"], 1)
        if "playing" in turn:
            row["response_to_audible_ms"] = round(turn["playing"] - turn["response"], 1)
            row["upload_to_audible_ms"] = round(turn["playing"] - turn["upload_start"], 1)
        rows.append(row)
    interrupts = []
    for index, event in enumerate(events):
        if event["type"] != "interrupt" or not event.get("audible"):
            continue
        paused = next((later for later in events[index:] if later["type"] == "pause"), None)
        if paused:
            interrupts.append(round(paused["t"] - event["t"], 1))
    return rows, interrupts


def _text(value):
    return " ".join(str(value).split())


def review_sheet(lines):
    """Convert generation-check JSONL into a CSV sheet for an independent professor review."""
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=REVIEW_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for line in lines:
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("check") != "generated item":
            continue
        item, flags = record["item"], record["flags"]
        writer.writerow({
            "language": item["language"], "kind": item["kind"], "version_id": record["version_id"],
            "title": _text(item["title"]), "prompt": _text(item["prompt"]), "answer": _text(item["answer"]),
            "options": " | ".join(f"{_text(o['text'])} ({o['fraction']:g}%)" for o in item.get("options", [])),
            "evidence": " | ".join(_text(e["quote"]) for e in item.get("evidence", [])),
            "model_grounded": flags.get("grounded"), "model_ambiguity": flags.get("ambiguity"),
            "exact_evidence": flags.get("exact_evidence"), "duplicate": flags.get("duplicate"),
            "truth_verified": flags.get("truth_verified", ""),
        })
    return output.getvalue()


def item_problems(item):
    """Structural checks that a generated draft matches its requested type."""
    kind, options = item["kind"], item.get("options", [])
    correct = [option for option in options if option["fraction"] > 0]
    problems = []
    if not item.get("evidence"):
        problems.append("no evidence excerpt")
    if not item.get("prompt", "").strip() or not item.get("answer", "").strip():
        problems.append("empty prompt or answer")
    if kind in {"oral", "essay"} and options:
        problems.append("unexpected options")
    if kind == "truefalse" and (len(options) != 2 or len(correct) != 1):
        problems.append("true/false needs two options and one key")
    if kind == "single" and (len(options) < 3 or len(correct) != 1):
        problems.append("single choice needs one key and at least two distractors")
    if kind == "multiple" and (len(options) < 4 or len(correct) != 2):
        problems.append("multiple choice needs two keys and at least two distractors")
    texts = [option["text"].casefold().strip() for option in options]
    if len(set(texts)) != len(texts):
        problems.append("duplicate options")
    return problems
