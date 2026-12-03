"""Run deployed, synthetic workflow checks. Never print credentials or transcripts."""
import argparse
import io
import json
import os
import time
import uuid
import wave
from contextlib import contextmanager
from pathlib import Path

import httpx

from .db import db
from .voice import synthesize

BASE = "http://127.0.0.1:8000/api"
ORIGIN = os.environ.get("AIUTO_ORIGIN", "http://localhost:8780").split(",")[0].strip().rstrip("/")


@contextmanager
def client(username, role):
    with httpx.Client(base_url=BASE, timeout=165, trust_env=False, headers={"Origin": ORIGIN}) as session:
        actor = check(session.post("/login", json={"username": username, "password": os.environ[f"AIUTO_{role}_PASSWORD"]}))
        session.headers["X-CSRF-Token"] = actor["csrf"]
        yield session


def check(response, status=200):
    if response.status_code != status:
        raise AssertionError(f"{response.request.method} {response.request.url.path}: {response.status_code} {response.text[:400]}")
    if response.headers.get("content-type", "").startswith("application/json"):
        return response.json()
    return response.content


def seed_course(student):
    """Return the synthetic seed course path, found through the fixture student's enrollment.

    The seed course may have a new lead professor, so the professor's course list is not reliable.
    """
    course = next((c for c in check(student.get("/courses"))
                   if c["title"] == "Computer Architecture" and c["synthetic"]), None)
    if course is None:
        raise SystemExit("The fixture student is not enrolled in the synthetic Computer Architecture course")
    return f"/courses/{course['id']}"


def note(check_name, **details):
    print(json.dumps({"data": "synthetic", "check": check_name, **details}), flush=True)


def bank(professor, student, admin, auditor, demo_base):
    code = uuid.uuid4().hex[:8]
    own = check(professor.post("/courses", json={"title": "Synthetic acceptance " + code, "synthetic": True}))["id"]
    base = f"/courses/{own}"
    outside = check(admin.post("/accounts", json={"username": "check-" + code, "role": "professor",
                                                  "password": uuid.uuid4().hex}))["id"]
    other = check(admin.post("/courses", json={"owner": outside, "title": "Synthetic cross-course " + code,
                                               "synthetic": True}))["id"]
    check(professor.get(f"/courses/{other}/dashboard"), 404)
    check(student.get(demo_base + "/dashboard"), 403)
    check(student.get(base + "/written"), 404)
    check(auditor.get(base + "/dashboard"))
    check(auditor.post(base + "/structure/years", json={"text": "No"}), 403)
    check(professor.post(base + "/structure/years", json={"text": "No"}, headers={"X-CSRF-Token": "invalid"}), 403)
    note("course and role isolation, CSRF denial")
    year = check(professor.post(base + "/structure/years", json={"text": "2026/27"}))["id"]
    topic = check(professor.post(base + "/structure/topics", json={"text": "Test topic", "parent": year}))["id"]
    objective = check(professor.post(base + "/structure/objectives", json={"text": "Explain cache behavior", "parent": topic}))["id"]
    check(professor.put(base, json={"title": "Synthetic renamed " + code}))
    check(professor.put(base + f"/structure/years/{year}", json={"text": "Demo year"}))
    check(professor.put(base + f"/structure/topics/{topic}", json={"text": "Renamed topic"}))
    check(professor.put(base + f"/structure/objectives/{objective}", json={"text": "Explain cache hits and misses"}))
    pdf = check(professor.post(base + "/sources", files={"file": ("sample.pdf", Path("fixtures/architecture-sample.pdf").read_bytes())}))["id"]
    assert "x0 reads as zero" in check(professor.get(base + f"/sources/{pdf}"))["body"]
    source = check(professor.post(base + "/sources", files={"file": ("sample.md", Path("fixtures/architecture.md").read_bytes())}))["id"]
    html = check(professor.post(base + "/sources", files={"file": ("sample.html", b"<main>A cache stores recently accessed data.</main>")}))["id"]
    check(professor.put(base + f"/objectives/{objective}/sources", json={"source_ids": [source]}))
    check(professor.put(base + f"/objectives/{objective}/sources", json={"source_ids": [source, html]}))
    check(professor.post(base + "/sources/url", json={"title": "Private", "url": "http://127.0.0.1/"}), 422)
    public = professor.post(base + "/sources/url", json={"title": "Example Domain", "url": "https://example.com/"})
    note("source intake", public_url_status=public.status_code)
    imported = check(professor.post(base + "/sources", files={"file": ("mixed.xml", Path("fixtures/mixed.xml").read_bytes())}))
    assert imported["imported"] == 4 and [f["type"] for f in imported["flagged"]] == ["matching"]
    data = check(professor.get(base + "/dashboard"))
    assert set(data["objectives"][0]["source_ids"]) == {source, html}
    assert data["objectives"][0]["description"] == "Explain cache hits and misses"
    assert data["topics"][0]["label"] == "Renamed topic" and data["years"][0]["label"] == "Demo year"
    version = next(v for v in data["versions"] if v["item"]["kind"] == "single")
    path = base + f"/versions/{version['id']}/action"
    check(professor.post(path, json={"action": "publish"}), 409)
    check(professor.post(path, json={"action": "approve"}), 422)
    check(professor.post(path, json={"action": "approve", "rationale": "Synthetic professor validation."}))
    check(professor.post(path, json={"action": "publish"}))
    edit = check(professor.post(base + "/versions", json={"item": dict(version["item"], title="Revised draft"),
                                                         "parent_id": version["id"]}))["id"]
    rejected = base + f"/versions/{edit}/action"
    check(professor.post(rejected, json={"action": "reject"}))
    check(professor.post(rejected, json={"action": "publish"}), 409)
    xml = check(professor.get(base + "/moodle.xml"))
    assert b"Synthetic fixed register" in xml and b"Revised draft" not in xml
    check(professor.post(base + "/enrollments", json={"username": "student"}))
    assert len(check(student.get(base + "/written"))) == 1
    check(professor.post(path, json={"action": "retire"}))
    assert check(student.get(base + "/written")) == []
    written = check(student.get(demo_base + "/written"))
    assert len(written) == 8
    for item in written:
        assert set(item) == {"kind", "language", "title", "prompt", "options"}
        assert all(set(option) == {"text"} for option in item["options"])
    note("curriculum reload, mapped coverage, Moodle XML workflow, publication lifecycle and student projection",
         demo_written=len(written), moodle_imported=imported["imported"])


def generation(professor, base):
    data = check(professor.get(base + "/dashboard"))
    objective = data["objectives"][0]["id"]
    args = {"objective_id": objective, "language": "en", "kinds": ["oral", "single", "multiple", "truefalse", "essay"]}
    canceled = check(professor.post(base + "/generation", json=args))["id"]
    check(professor.post(base + f"/jobs/{canceled}/cancel"))
    job = check(professor.post(base + "/generation", json=args))["id"]
    note("generation queued", job=job, canceled=canceled)
    for _ in range(160):
        data = check(professor.get(base + "/dashboard"))
        row = next(item for item in data["jobs"] if item["id"] == job)
        if row["state"] == "done":
            versions = [v for v in data["versions"] if v["id"] in row["result"]]
            assert len(versions) == 5 and all(v["status"] == "draft" for v in versions)
            note("local generation", items=[{"id": v["id"], "type": v["item"]["kind"], "flags": v["flags"]} for v in versions])
            return
        if row["state"] == "failed":
            raise RuntimeError(f"Generation failed after {len(row['result'])} items: {row['error']}")
        time.sleep(2)
    raise RuntimeError("Generation timed out")


def verification():
    from .inference import verify_item
    from .questions import rubric
    quote = "The RISC-V register x0 always reads as zero. Attempts to write it are ignored."
    base = dict(kind="oral", language="en", title="Synthetic defect fixture", rubric=rubric("en"),
                evidence=[{"source_id": 1, "quote": quote}], options=[])
    cases = {
        "unsupported_answer": dict(base, prompt="Which register always reads as zero?",
                                   answer="The RISC-V register x31 always reads as zero."),
        "ambiguous_referent": dict(base, prompt="What happens when you write to it?",
                                  answer="The write to x0 is ignored."),
    }
    result = {}
    for name, item in cases.items():
        result[name] = verify_item(item, [{"id": 1, "text": quote}])
    note("synthetic defective items", results=result)
    assert result["unsupported_answer"]["grounded"] is False
    assert result["ambiguous_referent"]["ambiguity"] is True


def voice(student, base, mode, language, retain):
    session = check(student.post(base + "/exams", json={"mode": mode, "language": language, "length": 1, "consent": True}))
    exam = f"/exams/{session['id']}"
    deleted = False

    def action(name, state):
        return check(student.post(exam + "/control", json={"action": name, "revision": state["revision"]}))

    try:
        speech = check(student.get(exam + f"/speech/{session['revision']}"))
        assert speech.startswith(b"RIFF")
        repeated = action("repeat", session)
        check(student.get(exam + f"/speech/{session['revision']}"), 409)
        current = action("listen", repeated)
        silent = io.BytesIO()
        with wave.open(silent, "wb") as stream:
            stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            stream.writeframes(b"\0" * 32000)
        current = check(student.post(exam + f"/answer?revision={current['revision']}", content=silent.getvalue()))
        assert current["state"] == "listening" and current["notice"]
        clarification = "Puoi chiarire la domanda?" if language == "it" else "Could you clarify the question, please?"
        current = check(student.post(exam + f"/answer?revision={current['revision']}", content=synthesize(clarification, language)))
        assert current["state"] == "asking" and not current["feedback"]
        current = action("listen", current)
        words = {
            "en": "A load reads memory into a register, while a store writes a register into memory. A cache miss needs a lower level of memory, while a hit is served from the cache.",
            "it": "Una load legge la memoria in un registro, mentre una store scrive un registro in memoria. Un miss richiede un livello inferiore della memoria, mentre un hit è servito dalla cache.",
        }
        audio = synthesize(words[language], language)
        sequence = [session["state"], repeated["state"], current["state"]]
        for _ in range(2):
            current = check(student.post(exam + f"/answer?revision={current['revision']}", content=audio))
            sequence.append(current["state"])
            if current["state"] != "follow-up":
                break
            if mode == "simulation":
                assert current["feedback"] == []
            current = action("listen", current)
        if mode == "training":
            assert current["state"] == "next" and current["feedback"]
            assert check(student.get(exam + f"/speech/{current['revision']}")).startswith(b"RIFF")
            current = action("next", current)
            sequence.append(current["state"])
        assert current["state"] == "finished" and current["feedback"]
        with db() as conn:
            turns = conn.execute("SELECT transcript,transcript_expires FROM turns WHERE exam_id=%s",
                                 (session["id"],)).fetchall()
            retained = sum(bool(row["transcript"]) and row["transcript_expires"] is not None for row in turns)
            assert turns and retained == (len(turns) if retain else 0)
        check(student.delete(exam + "/transcripts"))
        deleted = True
        with db() as conn:
            assert not conn.execute("""SELECT 1 FROM turns WHERE exam_id=%s AND
                                    (transcript IS NOT NULL OR transcript_expires IS NOT NULL)""",
                                    (session["id"],)).fetchone()
        note("local oral state sequence", mode=mode, language=language, states=sequence,
             turns=len(current["feedback"]), transcripts_retained_before_deletion=retained)
    finally:
        current = check(student.get(exam))
        if current["state"] not in {"finished", "stopped", "error"}:
            action("stop", current)
        if retain and not deleted:
            check(student.delete(exam + "/transcripts"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=["bank", "generation", "verification", "voice"])
    parser.add_argument("--retain", action="store_true", help="Expect consented transcript retention during voice tests")
    args = parser.parse_args()
    if args.check == "verification":
        verification()
        return
    with client("student", "STUDENT") as student:
        base = seed_course(student)
        if args.check == "voice":
            policy = check(student.get("/exams/policy"))
            assert (policy["transcript_days"] > 0) == args.retain
            voice(student, base, "training", "en", args.retain)
            voice(student, base, "simulation", "it", args.retain)
            return
        with client("professor", "PROFESSOR") as professor:
            if args.check == "generation":
                generation(professor, base)
            else:
                with client("admin", "ADMIN") as admin, client("auditor", "AUDITOR") as auditor:
                    bank(professor, student, admin, auditor, base)


if __name__ == "__main__":
    main()
