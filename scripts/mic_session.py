"""Guided spoken session with a physical microphone and speaker (FR-14, FR-15, client part of NF-04).

Run it on the operator's workstation against an isolated model-enabled stack, for example through an SSH
tunnel to the host's loopback port. A consenting participant answers the spoken questions aloud. The
harness opens a visible Chromium window, signs in as the fixture student, measures browser timings and
asks the operator to confirm what was heard. It records no audio, transcripts or feedback text.

    python3 scripts/mic_session.py --language en --mode training --participant P1 \
        --out docs/evidence/mic-session.jsonl < .runtime/isolated/NAME/env

Set AIUTO_BROWSER_URL (default http://localhost:8780) and optionally AIUTO_BROWSER_EXECUTABLE. Pass
--synthetic only to rehearse the harness with Chromium's fake microphone; such runs are labeled synthetic
and are not FR-14 evidence.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.acceptance import latency_summary, mic_turns  # noqa: E402

INSTRUMENT = """(() => {
  const events = window.__aiutoEvents = []
  const now = () => performance.now()
  const fetchOriginal = window.fetch
  window.fetch = async (url, options) => {
    const answer = String(url).includes('/answer?')
    if (answer) events.push({ type: 'answer-start', t: now() })
    try {
      const response = await fetchOriginal(url, options)
      if (answer) events.push({ type: 'answer-end', t: now(), status: response.status })
      return response
    } catch (error) {
      if (answer) events.push({ type: 'answer-end', t: now(), status: 0 })
      throw error
    }
  }
  document.addEventListener('playing', () => events.push({ type: 'playing', t: now() }), true)
  document.addEventListener('pause', () => events.push({ type: 'pause', t: now() }), true)
  document.addEventListener('click', event => {
    const label = event.target.closest('button')?.textContent || ''
    if (/Speak now|Parla ora/.test(label)) {
      const audio = document.querySelector('audio')
      events.push({ type: 'interrupt', t: now(), audible: !!audio && !audio.paused })
    }
  }, true)
})()"""

QUESTIONS = [
    ("question_audible", "Did the participant hear each spoken question clearly?"),
    ("answer_recognized", "Did the feedback respond to what the participant actually said?"),
    ("feedback_audible", "Was the spoken feedback audible and intelligible?"),
    ("interrupt_stopped_audio", "When 'Speak now' was used during playback, did the audio stop at once? (n/a if unused)"),
    ("voice_command_worked", "If a spoken 'repeat' or 'stop' was tried, did it work? (n/a if untried)"),
]


def ask(question, answers):
    while True:
        value = input(f"{question} [y/n/n/a] ").strip().lower()
        if value in answers:
            return value


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--language", choices=["en", "it"], required=True)
    parser.add_argument("--mode", choices=["training", "simulation"], default="training")
    parser.add_argument("--questions", type=int, default=2, choices=range(1, 13), metavar="1–12")
    parser.add_argument("--participant", required=True, help="Pseudonymous label such as P1; never a name")
    parser.add_argument("--out", type=Path, help="Append the JSONL record to this file")
    parser.add_argument("--synthetic", action="store_true", help="Rehearse with Chromium's fake microphone")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,16}", args.participant):
        parser.error("--participant must be a short pseudonymous label")
    passwords = dict(line.rstrip("\n").split("=", 1) for line in sys.stdin if "=" in line)
    url = os.getenv("AIUTO_BROWSER_URL", "http://localhost:8780")
    flags = ["--autoplay-policy=no-user-gesture-required"]
    if args.synthetic:
        flags += ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]

    from playwright.sync_api import expect, sync_playwright

    states = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=args.synthetic, executable_path=os.getenv("AIUTO_BROWSER_EXECUTABLE"),
                                             args=flags)
        context = browser.new_context(permissions=["microphone"])
        page = context.new_page()
        page.add_init_script(INSTRUMENT)

        def track(response):
            if re.search(r"/api/(courses/\d+/exams|exams/\d+(/control|/answer.*)?)$", response.url.split("?")[0]):
                try:
                    body = response.json()
                except Exception:
                    return
                if isinstance(body, dict) and body.get("state") and (not states or states[-1] != body["state"]):
                    states.append(body["state"])
        page.on("response", track)
        page.goto(url)
        assert page.evaluate("window.isSecureContext"), "Use https or a localhost tunnel for microphone access"
        page.get_by_label("Username").fill("student")
        page.get_by_label("Password").fill(passwords["AIUTO_STUDENT_PASSWORD"])
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("button", name="Sign out")).to_be_visible(timeout=15000)
        devices = page.evaluate("""async () => (await navigator.mediaDevices.enumerateDevices())
                                   .filter(d => d.kind === 'audioinput').length""")
        page.get_by_label("Mode").select_option(args.mode)
        page.get_by_label("Language").select_option(args.language)
        page.get_by_label("Questions").fill(str(args.questions))
        page.get_by_label("Answer method").select_option("voice")
        start = time.monotonic()
        page.get_by_role("button", name="Enable microphone and start").click()
        if args.synthetic:
            final = page.locator(".state").filter(has_text=re.compile(
                "Session finished|Session stopped|Sessione conclusa|Sessione interrotta")).or_(
                page.locator("p.error[role=alert]"))
            try:
                expect(final.first).to_be_visible(timeout=120000)
            except AssertionError:
                pass
            answers = {key: "synthetic" for key, _ in QUESTIONS}
        else:
            print(f"\nThe session is running in the browser window ({args.language}, {args.mode}).")
            print("Ask the participant to answer aloud. Use 'Speak now' at least once while a question is playing.")
            input("Press Enter here once the browser shows the session as finished or stopped... ")
            answers = {key: ask(text, {"y", "n", "n/a"}) for key, text in QUESTIONS}
        alert = page.locator("p.error[role=alert]")
        error = alert.first.text_content() if alert.count() else None
        # Never leave a live session behind: it would block every other student's session.
        reached_end = bool(states) and states[-1] in {"finished", "stopped"}
        stop = page.get_by_role("button", name=re.compile("^(Stop session|Interrompi sessione)$"))
        stopped_by_harness = bool(stop.count())
        if stopped_by_harness:
            stop.click()
            page.wait_for_timeout(1000)
        events = page.evaluate("window.__aiutoEvents")
        browser_name = browser.version
        browser.close()
    turns, interrupts = mic_turns(events)
    audible = [turn["upload_to_audible_ms"] for turn in turns if "upload_to_audible_ms" in turn]
    record = {
        "data": "synthetic microphone rehearsal" if args.synthetic else "physical microphone, consenting participant",
        "check": "spoken session", "participant": args.participant, "language": args.language, "mode": args.mode,
        "questions": args.questions, "browser": browser_name, "audio_inputs": devices,
        "duration_s": round(time.monotonic() - start, 1), "states": states,
        "reached_end": reached_end, "stopped_by_harness": stopped_by_harness,
        "turns": turns, "upload_to_audible": latency_summary(audible),
        "interrupt_click_to_pause_ms": interrupts, "operator": answers, "ui_error": error,
        "note": "Upload starts 1.45 s after the participant stops speaking (client end-of-speech detection).",
    }
    line = json.dumps(record, ensure_ascii=False)
    print(line)
    if args.out:
        with args.out.open("a") as stream:
            stream.write(line + "\n")


if __name__ == "__main__":
    main()
