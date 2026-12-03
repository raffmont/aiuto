"""Run grounded generation on the seeded synthetic course and export the drafts for professor review.

    ./aiuto generation run --languages en it > generation.jsonl          # FR-06, FR-07, FR-08
    ./aiuto generation run --cancel-running >> generation.jsonl          # FR-20 cancellation during inference
    ./aiuto generation sheet < generation.jsonl > review.csv             # independent quality review sheet

Run it against an isolated model-enabled project: it creates draft versions in the synthetic course.
Generated items are synthetic course content and are printed in full for review. No personal data is printed.
"""
import argparse
import sys
import time

from .acceptance import item_problems, review_sheet
from .smoke import check, client, note, seed_course

KINDS = ["oral", "single", "multiple", "truefalse", "essay"]


def mapped_objective(professor, base):
    data = check(professor.get(base + "/dashboard"))
    objective = next((o for o in data["objectives"] if o.get("source_ids")), None)
    if not objective:
        raise SystemExit("The synthetic course has no objective with mapped sources")
    return objective["id"]


def job_row(professor, base, job):
    data = check(professor.get(base + "/dashboard"))
    return data, next(item for item in data["jobs"] if item["id"] == job)


def wait(professor, base, job, states, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data, row = job_row(professor, base, job)
        if row["state"] in states:
            return data, row
        time.sleep(1)
    # Leave no queued work behind on a stack without a running worker or model.
    professor.post(base + f"/jobs/{job}/cancel")
    raise RuntimeError(f"Job {job} did not reach {sorted(states)} within {timeout} s and was canceled")


def generate(professor, base, objective, language, kinds, difficulty, timeout):
    started = time.monotonic()
    job = check(professor.post(base + "/generation", json={
        "objective_id": objective, "language": language, "kinds": kinds, "difficulty": difficulty}))["id"]
    data, row = wait(professor, base, job, {"done", "failed", "canceled"}, timeout)
    elapsed = round(time.monotonic() - started, 1)
    versions = {v["id"]: v for v in data["versions"]}
    items = [versions[vid] for vid in row["result"] if vid in versions]
    summary = {"grounded": 0, "ambiguity": 0, "duplicate": 0, "exact_evidence": 0, "structural_problems": 0}
    for version in items:
        flags, problems = version["flags"], item_problems(version["item"])
        summary["grounded"] += flags.get("grounded") is True
        summary["ambiguity"] += flags.get("ambiguity") is True
        summary["duplicate"] += bool(flags.get("duplicate"))
        summary["exact_evidence"] += flags.get("exact_evidence") is True
        summary["structural_problems"] += bool(problems)
        note("generated item", job=job, version_id=version["id"], status=version["status"], item=version["item"],
             flags=flags, problems=problems)
    note("generation job", job=job, language=language, difficulty=difficulty, state=row["state"],
         error=row.get("error"), requested=len(kinds), drafts=len(items), elapsed_s=elapsed,
         seconds_per_item=round(elapsed / len(items), 1) if items else None, **summary)
    return row["state"] == "done" and len(items) == len(kinds)


def cancel_running(professor, base, objective, timeout):
    """Cancel a job while the model is drafting and show that its result is discarded (FR-20)."""
    before = {v["id"] for v in check(professor.get(base + "/dashboard"))["versions"]}
    args = {"objective_id": objective, "language": "en", "kinds": ["essay", "essay"], "difficulty": "intermediate"}
    job = check(professor.post(base + "/generation", json=args))["id"]
    _, at_cancel = wait(professor, base, job, {"running"}, timeout)
    canceled_at = time.monotonic()
    check(professor.post(base + f"/jobs/{job}/cancel"))
    # One worker drafts one step at a time, so the probe finishing proves the canceled step has ended.
    probe = check(professor.post(base + "/generation", json=dict(args, kinds=["oral"])))["id"]
    data, probe_row = wait(professor, base, probe, {"done", "failed"}, timeout)
    _, row = job_row(professor, base, job)
    created = [v["id"] for v in data["versions"] if v["id"] not in before]
    leaked = [vid for vid in created if vid not in probe_row["result"] and vid not in at_cancel["result"]]
    note("cancellation during inference", job=job, state=row["state"], drafts_before_cancel=len(at_cancel["result"]),
         drafts_after_cancel=len(row["result"]), probe=probe,
         probe_state=probe_row["state"], versions_from_canceled_job=leaked,
         seconds_until_probe_finished=round(time.monotonic() - canceled_at, 1))
    return (row["state"] == "canceled" and row["result"] == at_cancel["result"] and not leaked
            and probe_row["state"] == "done")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Generate drafts on the synthetic course")
    run.add_argument("--languages", nargs="+", choices=["en", "it"], default=["en", "it"])
    run.add_argument("--kinds", nargs="+", choices=KINDS, default=KINDS)
    run.add_argument("--difficulty", choices=["introductory", "intermediate", "advanced"], default="intermediate")
    run.add_argument("--repeat", type=int, default=1, choices=range(1, 11), metavar="1–10")
    run.add_argument("--timeout", type=int, default=900, help="Seconds to wait for each job")
    run.add_argument("--cancel-running", action="store_true", help="Only run the cancellation check")
    commands.add_parser("sheet", help="Convert run output on stdin to a review CSV on stdout")
    args = parser.parse_args()
    if args.command == "sheet":
        sys.stdout.write(review_sheet(sys.stdin))
        return
    with client("student", "STUDENT") as student:
        base = seed_course(student)
    with client("professor", "PROFESSOR") as professor:
        objective = mapped_objective(professor, base)
        if args.cancel_running:
            ok = cancel_running(professor, base, objective, args.timeout)
        else:
            ok = all([generate(professor, base, objective, language, args.kinds, args.difficulty, args.timeout)
                      for _ in range(args.repeat) for language in args.languages])
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
