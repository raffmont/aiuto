"""Concurrent load and latency check with synthetic student accounts (NF-04 server part, NF-05).

    ./aiuto load --students 4 --seconds 60 > load.jsonl                 # API load and session admission
    ./aiuto load --students 4 --turns 10 --voice > load-gpu.jsonl       # plus local-model turn latency

Phases: concurrent reads by students with a professor dashboard reader, simultaneous session starts
(admission under the live-session limit), and optional sequential typed or spoken turns in both languages.
Run it against an isolated project: it creates and then deactivates `load-*` student accounts and enrolls
them in the synthetic course. Sample GPU memory on the host alongside it with
`nvidia-smi --query-gpu=timestamp,memory.used,utilization.gpu --format=csv -l 1`.
"""
import argparse
import os
import threading
import time
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import httpx

from .acceptance import latency_summary
from .smoke import BASE, ORIGIN, check, client, note, seed_course

ANSWERS = {
    "en": "A load copies a value from memory into a register, while a store writes a register value to memory.",
    "it": "Una load copia un valore dalla memoria in un registro, mentre una store scrive un registro in memoria.",
}


def login(username, password, base):
    session = httpx.Client(base_url=base, timeout=200, trust_env=False, headers={"Origin": ORIGIN})
    actor = check(session.post("/login", json={"username": username, "password": password}))
    session.headers["X-CSRF-Token"] = actor["csrf"]
    return session


def timed(samples, statuses, name, call):
    start = time.perf_counter()
    try:
        response = call()
        status = response.status_code
    except httpx.HTTPError as exc:
        response, status = None, type(exc).__name__
    samples[name].append((time.perf_counter() - start) * 1000)
    statuses[name][status] += 1
    return response


def reads(students, professor, base_course, seconds):
    samples, statuses = defaultdict(list), defaultdict(Counter)
    lock = threading.Lock()
    stop = time.monotonic() + seconds

    def student_loop(session):
        local, codes = defaultdict(list), defaultdict(Counter)
        paths = ["/courses", base_course + "/written", "/exams/policy", "/exams/active", "/me"]
        while time.monotonic() < stop:
            for path in paths:
                timed(local, codes, "student GET " + path.replace(base_course, "/courses/{id}"), lambda p=path: session.get(p))
        with lock:
            for key, values in local.items():
                samples[key].extend(values)
                statuses[key].update(codes[key])

    def professor_loop():
        local, codes = defaultdict(list), defaultdict(Counter)
        while time.monotonic() < stop:
            timed(local, codes, "professor GET /courses/{id}/dashboard", lambda: professor.get(base_course + "/dashboard"))
        with lock:
            for key, values in local.items():
                samples[key].extend(values)
                statuses[key].update(codes[key])

    with ThreadPoolExecutor(len(students) + 1) as pool:
        futures = [pool.submit(student_loop, session) for session in students] + [pool.submit(professor_loop)]
        for future in futures:
            future.result()
    for name in sorted(samples):
        note("load reads", endpoint=name, concurrency=len(students) + 1, seconds=seconds,
             statuses={str(k): v for k, v in statuses[name].items()},
             throughput_per_s=round(len(samples[name]) / seconds, 1), **latency_summary(samples[name]))


def admission(students, base_course):
    barrier = threading.Barrier(len(students))

    def start(session):
        barrier.wait()
        begin = time.perf_counter()
        response = session.post(base_course + "/exams", json={"mode": "training", "language": "en", "length": 1,
                                                              "input_mode": "text"})
        return session, response, (time.perf_counter() - begin) * 1000

    with ThreadPoolExecutor(len(students)) as pool:
        results = list(pool.map(start, students))
    admitted = [(session, response.json()) for session, response, _ in results if response.status_code == 200]
    note("session admission", simultaneous_starts=len(students),
         statuses={str(k): v for k, v in Counter(r.status_code for _, r, _ in results).items()},
         admitted=len(admitted), target_concurrent_sessions=[2, 4], **latency_summary([ms for _, _, ms in results]))
    for session, exam in admitted:
        check(session.post(f"/exams/{exam['id']}/control", json={"action": "stop", "revision": exam["revision"]}))
    return len(admitted)


def turns(session, base_course, count, voice):
    audio = {}
    if voice:
        from .voice import synthesize
        audio = {language: synthesize(text, language) for language, text in ANSWERS.items()}
    for language in ("en", "it"):
        samples, outcomes = [], Counter()
        for _ in range(count):
            exam = check(session.post(base_course + "/exams", json={
                "mode": "training", "language": language, "length": 1, "input_mode": "voice" if voice else "text"}))
            path = f"/exams/{exam['id']}"
            try:
                if voice:
                    exam = check(session.post(path + "/control", json={"action": "listen", "revision": exam["revision"]}))
                    call = lambda e=exam: session.post(path + f"/answer?revision={e['revision']}", content=audio[language])
                else:
                    call = lambda e=exam: session.post(path + "/text-answer", json={"revision": e["revision"],
                                                                                     "text": ANSWERS[language]})
                begin = time.perf_counter()
                response = call()
                elapsed = (time.perf_counter() - begin) * 1000
                outcomes[str(response.status_code)] += 1
                if response.status_code == 200:
                    samples.append(elapsed)
                    outcomes["state " + response.json()["state"]] += 1
            finally:
                current = check(session.get(path))
                if current["state"] not in {"finished", "stopped", "error"}:
                    check(session.post(path + "/control", json={"action": "stop", "revision": current["revision"]}))
        note("answer turn latency", language=language, input="synthetic speech" if voice else "typed",
             outcomes=dict(outcomes), measured="HTTP answer upload to evaluated response, first turn of a session",
             **latency_summary(samples))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--students", type=int, default=4, choices=range(2, 33), metavar="2–32")
    parser.add_argument("--seconds", type=int, default=30, choices=range(5, 601), metavar="5–600")
    parser.add_argument("--turns", type=int, default=0, choices=range(0, 101), metavar="0–100")
    parser.add_argument("--voice", action="store_true", help="Send synthesized speech instead of typed answers")
    parser.add_argument("--base", default=BASE, help="API base URL (default: inside the web container)")
    args = parser.parse_args()
    code = uuid.uuid4().hex[:6]
    accounts = []
    with client("admin", "ADMIN") as admin, client("student", "STUDENT") as fixture:
        base_course = seed_course(fixture)
        with client("professor", "PROFESSOR") as professor:
            sessions = []
            try:
                for index in range(args.students):
                    username, password = f"load-{code}-{index}", uuid.uuid4().hex
                    accounts.append(check(admin.post("/accounts", json={"username": username, "role": "student",
                                                                         "password": password}))["id"])
                    check(professor.post(base_course + "/enrollments", json={"username": username}))
                    sessions.append(login(username, password, args.base))
                note("load setup", students=args.students, cpu_count=os.cpu_count(), base=args.base)
                reads(sessions, professor, base_course, args.seconds)
                admission(sessions, base_course)
                if args.turns:
                    turns(sessions[0], base_course, args.turns, args.voice)
            finally:
                for session in sessions:
                    session.close()
                for uid in accounts:
                    admin.delete(f"/accounts/{uid}")
                note("load cleanup", deactivated_accounts=len(accounts))


if __name__ == "__main__":
    main()
