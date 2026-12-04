"""Streaming examiner in a real browser: WebRTC through the TURN relay, Silero end-of-turn detection, barge-in,
spoken commands, silence, stop and reconnect, with client-side timing.

The page's microphone is replaced by a Web Audio stream into which the harness plays labelled synthetic speech on
cue, so the end of each answer is known exactly. The examiner's received audio is measured in the page (RMS every
10 ms). Timings:

  response   end of speech in the injected answer (last 10 ms above -40 dBFS) -> first audible examiner audio
             afterwards (includes the VAD stop delay, transcription, evaluation and the first synthesized sentence)
  interrupt  start of speech injected while the examiner talks -> examiner audio falls silent
  repeat     end of a spoken "repeat" command -> examiner audio again

Run against an isolated, model-enabled stack (the relay port must be reachable, for example through an SSH tunnel):

    python3 tests/browser_live.py --language en --answer answer.wav --command repeat.wav \\
        [--turns 30] [--out F] < "$AIUTO_ENV_FILE"

Make synthetic inputs in the stack, for example:
    docker compose exec -T web python -c 'import sys; from backend.voice import synthesize; \\
        sys.stdout.buffer.write(synthesize("Registers hold operands close to the processor.", "en", "am_onyx"))' > answer.wav

Passwords are read from stdin and never printed. Writes JSON Lines labelled as synthetic.
"""
import argparse
import asyncio
import base64
import contextlib
import json
import os
import statistics
import sys
import time

from playwright.async_api import TimeoutError as PlaywrightTimeout, async_playwright, expect

INIT = """(() => {
  const context = new AudioContext()
  const destination = context.createMediaStreamDestination()
  const remote = []
  const events = []
  let analysed = null
  window.__live = { remote, events, context }
  // A real microphone always carries some noise; a silent Web Audio stream can stop producing frames. Keep a
  // synthetic noise floor of about -66 dBFS. Each call returns clones, so the page can stop its own tracks.
  const noise = context.createBuffer(1, context.sampleRate, context.sampleRate)
  noise.getChannelData(0).forEach((_, i, data) => { data[i] = (Math.random() * 2 - 1) * 0.0005 })
  const floor = context.createBufferSource()
  floor.buffer = noise
  floor.loop = true
  floor.connect(destination)
  floor.start()
  navigator.mediaDevices.getUserMedia = async () => {
    await context.resume()
    return new MediaStream(destination.stream.getAudioTracks().map(track => track.clone()))
  }
  let playing = null
  window.__live.hush = () => { try { playing && playing.stop() } catch (_) {} }
  window.__live.speak = async (data) => {
    await context.resume()
    const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0))
    const buffer = await context.decodeAudioData(bytes.buffer)
    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(destination)
    // The end of speech is the last 10 ms window above -40 dBFS, not the end of the clip's trailing silence.
    const samples = buffer.getChannelData(0), window = Math.round(buffer.sampleRate / 100)
    let last = 0
    for (let i = 0; i + window <= samples.length; i += window) {
      let sum = 0
      for (let j = i; j < i + window; j++) sum += samples[j] * samples[j]
      if (Math.sqrt(sum / window) > 0.01) last = i + window
    }
    const start = performance.now()
    playing = source
    source.start()
    const end = start + last / buffer.sampleRate * 1000
    events.push({ type: 'speak', start, end, clip_end: start + buffer.duration * 1000 })
    return { start, end, clip_end: start + buffer.duration * 1000 }
  }
  // Measure what the examiner sends: the audio element's live stream.
  const meter = context.createAnalyser()
  meter.fftSize = 512
  const samples = new Float32Array(meter.fftSize)
  setInterval(() => {
    const player = document.querySelector('audio')
    const stream = player && player.srcObject
    if (stream && stream !== analysed && stream.getAudioTracks().length) {
      analysed = stream
      context.createMediaStreamSource(stream).connect(meter)
    }
    if (!analysed) return
    meter.getFloatTimeDomainData(samples)
    let sum = 0
    for (const value of samples) sum += value * value
    remote.push([performance.now(), Math.sqrt(sum / samples.length)])
    if (remote.length > 60000) remote.splice(0, 10000)
  }, 10)
})()"""

AUDIBLE = 0.01


def wav64(path):
    with open(path, "rb") as stream:
        return base64.b64encode(stream.read()).decode()


async def wait_state(page, names, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        text = (await page.locator(".state").first.text_content() or "").strip()
        if text in names:
            return text
        await asyncio.sleep(0.05)
    raise TimeoutError(f"state not in {names}: {text!r}")


async def audible_after(page, since, timeout=30):
    """First time after `since` (page clock) when the examiner's audio is audible."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = await page.evaluate("([since, level]) => (window.__live.remote.find(([t, v]) => t > since && v > level) || [null])[0]",
                                    [since, AUDIBLE])
        if found is not None:
            return found
        await asyncio.sleep(0.05)
    return None


async def silent_after(page, since, quiet_ms=150, timeout=10):
    """Start of the first stretch of `quiet_ms` silence after `since`."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = await page.evaluate("""([since, level, quiet]) => {
            const rows = window.__live.remote.filter(([t]) => t > since)
            let start = null
            for (const [t, v] of rows) {
              if (v <= level) { if (start === null) start = t; if (t - start >= quiet) return start } else start = null
            }
            return null }""", [since, AUDIBLE, quiet_ms])
        if found is not None:
            return found
        await asyncio.sleep(0.05)
    return None


def summary(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return {"n": 0}
    p95 = values[min(len(values) - 1, round(0.95 * (len(values) - 1)))]
    return {"n": len(values), "median_ms": round(statistics.median(values)), "p95_ms": round(p95),
            "max_ms": round(values[-1])}


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--language", default="en", choices=["en", "it"])
    parser.add_argument("--answer", required=True, help="synthetic spoken answer (WAV)")
    parser.add_argument("--command", required=True, help='synthetic spoken "repeat" command (WAV)')
    parser.add_argument("--turns", type=int, default=3, help="measured answers after one warm-up turn")
    parser.add_argument("--mode", default="training", choices=["training", "simulation"])
    parser.add_argument("--out")
    args = parser.parse_args()
    passwords = dict(line.rstrip("\n").split("=", 1) for line in sys.stdin if "=" in line)
    url = os.getenv("AIUTO_BROWSER_URL", "http://localhost:8780")
    it = args.language == "it"
    speaking, listening = ("Sto parlando", "In ascolto") if it else ("Speaking", "Listening")
    records = []
    out = open(args.out, "a") if args.out else sys.stdout

    def record(**values):
        row = {"data": "synthetic seed course, injected synthetic speech", "language": args.language, **values}
        records.append(row)
        print(json.dumps(row), file=out, flush=True)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=os.getenv("AIUTO_BROWSER_EXECUTABLE"),
                                                   args=["--autoplay-policy=no-user-gesture-required"])
        context = await browser.new_context(viewport={"width": 1280, "height": 900})
        await context.add_init_script(INIT)
        page = await context.new_page()
        await page.goto(url)
        await page.get_by_label("Username").fill("student")
        await page.get_by_label("Password").fill(passwords["AIUTO_STUDENT_PASSWORD"])
        await page.get_by_role("button", name="Sign in").click()
        await expect(page.get_by_role("button", name="Sign out")).to_be_visible(timeout=10000)
        answer, repeat = wav64(args.answer), wav64(args.command)

        async def stop_active():
            await page.evaluate("""async () => {
                const me = await fetch('/api/me').then(r => r.json())
                const exam = await fetch('/api/exams/active').then(r => r.json())
                if (!exam || !exam.id) return
                await fetch('/api/exams/' + exam.id + '/control', { method: 'POST', headers: {
                  'Content-Type': 'application/json', 'X-CSRF-Token': me.csrf },
                  body: JSON.stringify({ action: 'stop', revision: exam.revision }) }) }""")

        async def begin():
            await stop_active()
            await page.reload()
            await page.get_by_label("Mode").select_option(args.mode)
            await page.get_by_label("Language").select_option(args.language)
            await page.get_by_label("Questions").fill("12")
            await page.get_by_label("Answer method").select_option("voice")
            await page.get_by_role("button", name="Enable microphone and start").click()
            await wait_state(page, {speaking, listening})
            transport = await page.locator(".state").first.get_attribute("data-transport")
            record(check="transport", transport=transport)
            return transport

        try:
            if await begin() != "live":
                notice = await page.locator("[role=status]").all_text_contents()
                record(check="fallback", notice=notice)
                return
            async def ready_to_answer():
                """Wait until the examiner listens, continuing after feedback and starting a new session when one
                finishes (the seed course has two questions per language)."""
                deadline = time.monotonic() + 180
                while time.monotonic() < deadline:
                    text = (await page.locator(".state").first.text_content() or "").strip()
                    if text == listening:
                        return
                    proceed = page.get_by_role("button", name="Continua" if it else "Continue")
                    again = page.get_by_role("button", name="Nuova sessione" if it else "New session")
                    if await proceed.count():
                        # The button leaves once the control is accepted; a click on one that is leaving is skipped.
                        with contextlib.suppress(PlaywrightTimeout):
                            await proceed.click(timeout=2000)
                    elif await again.count():
                        with contextlib.suppress(PlaywrightTimeout):
                            await again.click(timeout=2000)
                        if not await page.get_by_label("Mode").count():
                            continue
                        await page.get_by_label("Mode").select_option(args.mode)
                        await page.get_by_label("Language").select_option(args.language)
                        await page.get_by_label("Answer method").select_option("voice")
                        await page.get_by_role("button", name="Enable microphone and start").click()
                    await asyncio.sleep(0.2)
                raise TimeoutError("the examiner did not start listening")

            # Warm-up and measured answers. Each answer is followed by speech (feedback or the next question).
            for turn in range(args.turns + 1):
                await ready_to_answer()
                spoken = await page.evaluate("data => window.__live.speak(data)", answer)
                heard = await audible_after(page, spoken["clip_end"], timeout=60)
                error = await page.locator(".error").all_text_contents()
                server = await page.locator(".state").first.get_attribute("data-response-ms")
                record(check="response", turn=turn, warmup=turn == 0,
                       response_ms=round(heard - spoken["end"]) if heard else None,
                       server_response_ms=int(server) if server else None, error=error or None)
                await audible_after(page, heard or spoken["end"], timeout=1)
                await asyncio.sleep(0.5)
            # Spoken "repeat": the question is spoken again.
            await ready_to_answer()
            spoken = await page.evaluate("data => window.__live.speak(data)", repeat)
            heard = await audible_after(page, spoken["clip_end"], timeout=30)
            record(check="spoken_repeat", response_ms=round(heard - spoken["end"]) if heard else None)
            # Barge-in: speak 0.3 s into the examiner's speech (the Italian seed question lasts about 2 s). The
            # examiner counts as stopped after 300 ms of quiet, longer than the pauses between its sentences.
            await wait_state(page, {speaking})
            started = await audible_after(page, await page.evaluate("performance.now()"))
            await asyncio.sleep(0.3)
            spoken = await page.evaluate("data => window.__live.speak(data)", answer)
            audible_at_start = await page.evaluate(
                "since => window.__live.remote.filter(([t, v]) => t > since - 100 && t <= since).some(([, v]) => v > 0.01)",
                spoken["start"])
            quiet = await silent_after(page, spoken["start"], quiet_ms=300)
            after = await wait_state(page, {listening}, timeout=5)
            record(check="barge_in", interrupt_ms=round(quiet - spoken["start"]) if quiet else None, state=after,
                   examiner_was_audible=started is not None, examiner_audible_at_barge_in=audible_at_start)
            await page.evaluate("() => window.__live.hush()")  # The next check needs a silent microphone.
            # Silence: after the barged-in answer is evaluated, no answer for 12 s gives the notice and keeps listening.
            await page.get_by_role("button", name="Stop session" if not it else "Interrompi sessione").click()
            await page.get_by_role("button", name="New session" if not it else "Nuova sessione").click()
            await page.get_by_label("Language").select_option(args.language)
            await page.get_by_label("Answer method").select_option("voice")
            await page.get_by_role("button", name="Enable microphone and start").click()
            await wait_state(page, {speaking}, timeout=60)  # The new session speaks its question first.
            await wait_state(page, {listening}, timeout=60)
            await asyncio.sleep(12)
            notice = [text for text in await page.locator("p[role=status]:not(.state)").all_text_contents() if text]
            record(check="silence", notice=notice, state=await page.locator(".state").first.text_content())
            # Reload: the session resumes on a new call, and the old call's audio does not return.
            await page.reload()
            await page.get_by_role("button", name="Ripeti / riprendi" if it else "Repeat / resume").click()
            await wait_state(page, {speaking}, timeout=30)
            record(check="reconnect", transport=await page.locator(".state").first.get_attribute("data-transport"))
            # Stop: speech ends and nothing plays afterwards.
            await page.get_by_role("button", name="Interrompi sessione" if it else "Stop session").click()
            stopped = await page.evaluate("() => performance.now()")
            await asyncio.sleep(3)
            late = await audible_after(page, stopped + 500, timeout=1)
            record(check="stop", state=await page.locator(".state").first.text_content(), audio_after_stop=late is not None)
        finally:
            responses = [row["response_ms"] for row in records if row.get("check") == "response" and not row["warmup"]]
            record(check="summary", response=summary(responses),
                   interrupt=summary([row.get("interrupt_ms") for row in records if row.get("check") == "barge_in"]))
            await stop_active()
            await browser.close()


asyncio.run(main())
