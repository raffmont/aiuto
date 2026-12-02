"""Keep one synthetic training session active for the specified minimum duration."""
import argparse
import time

from .smoke import check, client, note
from .voice import synthesize


def soak(minutes):
    with client("professor", "PROFESSOR") as professor:
        demo = next(record for record in check(professor.get("/courses")) if record["title"] == "Computer Architecture")
    with client("student", "STUDENT") as student:
        current = check(student.post(f"/courses/{demo['id']}/exams", json={"mode": "training", "language": "en", "length": 2}))
        path = f"/exams/{current['id']}"
        start = time.monotonic()
        duration = minutes * 60
        audio = synthesize("A load reads memory into a register, and a store writes a register to memory. "
                           "A cache miss requires access to a lower memory level.", "en")

        def control(action):
            return check(student.post(path + "/control", json={"action": action, "revision": current["revision"]}))

        def speak():
            wav = check(student.get(path + f"/speech/{current['revision']}"))
            assert wav.startswith(b"RIFF")

        def at(fraction):
            while time.monotonic() - start < duration * fraction:
                time.sleep(max(0, min(30, start + duration * fraction - time.monotonic())))
                reconnected = check(student.get("/exams/active"))
                assert reconnected and reconnected["id"] == current["id"]

        try:
            speak()
            note("soak started", exam=current["id"], target_minutes=minutes)
            for position in range(2):
                at(0.25 + 0.5 * position)
                current = control("listen")
                for attempt in range(2):
                    current = check(student.post(path + f"/answer?revision={current['revision']}", content=audio))
                    if current["state"] != "follow-up":
                        break
                    speak()
                    current = control("listen")
                assert current["state"] == "next" and current["feedback"]
                speak()
                note("soak turn", position=position, elapsed_seconds=round(time.monotonic() - start, 2))
                at(0.5 + 0.5 * position)
                current = control("next")
                if current["state"] == "asking":
                    speak()
            assert current["state"] == "finished"
            note("soak finished", elapsed_seconds=round(time.monotonic() - start, 2), turns=len(current["feedback"]))
        finally:
            current = check(student.get(path))
            if current["state"] not in {"finished", "stopped", "error"}:
                control("stop")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=20, choices=range(1, 61), metavar="1–60")
    soak(parser.parse_args().minutes)
