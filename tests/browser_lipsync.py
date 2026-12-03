"""Check the course avatar's lip sync in a real browser during a spoken question.

Signs in as the fixture student, starts a spoken training session with a fake microphone, and samples the avatar
canvas on every animation frame while the question is spoken and after it ends. It reports how often the mouth
region changes in each phase, the AI label shown to the student (generated or animated portrait, custom voice), and
the status of the speech request. The session is stopped at the end. Run against an isolated, model-enabled stack:

    AIUTO_BROWSER_URL=http://localhost:PORT python3 tests/browser_lipsync.py [en|it] < "$AIUTO_ENV_FILE"

Passwords are read from stdin and never printed. Prints one JSON line labelled as synthetic.
"""
import asyncio
import json
import os
import sys

from playwright.async_api import async_playwright, expect

SAMPLER = """async ([mouth, seconds]) => {
  const stage = document.querySelector('.avatar')
  const canvas = stage.querySelector('canvas.avatar-canvas.visible')
  const copy = document.createElement('canvas')
  copy.width = canvas.width; copy.height = canvas.height
  const context = copy.getContext('2d', { willReadFrequently: true })
  // Mouth box from the portrait calibration, or the lower middle of a procedural character.
  const [cx, cy, half] = mouth ? [mouth.x, mouth.y, mouth.width] : [0.5, 0.62, 0.18]
  const box = [Math.round((cx - half) * copy.width), Math.round((cy - half / 2) * copy.height),
               Math.round(2 * half * copy.width), Math.round(half * copy.height)]
  let previous = null
  const frames = []
  const started = performance.now()
  await new Promise(done => {
    function tick() {
      context.clearRect(0, 0, copy.width, copy.height)
      context.drawImage(canvas, 0, 0)
      const pixels = context.getImageData(...box).data
      let change = 0, light = 0
      for (let i = 0; i < pixels.length; i += 4) {
        light += pixels[i]
        if (previous) change += Math.abs(pixels[i] - previous[i])
      }
      previous = pixels
      frames.push([performance.now() - started, stage.classList.contains('speaking'), change / (pixels.length / 4),
                   light / (pixels.length / 4)])
      if (performance.now() - started < seconds * 1000) requestAnimationFrame(tick); else done()
    }
    requestAnimationFrame(tick)
  })
  return frames
}"""


def summarize(frames):
    result = {"mean_red_level": round(sum(frame[3] for frame in frames) / max(1, len(frames)), 1)}
    for phase, speaking in (("speaking", True), ("silent", False)):
        values = [change for _, flag, change, _ in frames[1:] if flag == speaking]
        result[phase] = {"frames": len(values),
                         "moving_share": round(sum(value > 0.5 for value in values) / len(values), 3) if values else None,
                         "mean_change": round(sum(values) / len(values), 3) if values else None}
    duration = (frames[-1][0] - frames[0][0]) / 1000 if len(frames) > 1 else 0
    result["frames_per_second"] = round(len(frames) / duration, 1) if duration else None
    return result


async def stop_active(page):
    """Stop the student's live session, if any, through the API, so a failed run leaves no session holding the GPU."""
    await page.evaluate("""async () => {
        const me = await fetch('/api/me').then(r => r.json())
        const exam = await fetch('/api/exams/active').then(r => r.json())
        if (!exam || !exam.id) return
        await fetch('/api/exams/' + exam.id + '/control', { method: 'POST', headers: { 'Content-Type': 'application/json',
            'X-CSRF-Token': me.csrf }, body: JSON.stringify({ action: 'stop', revision: exam.revision }) })
    }""")
    await page.reload()
    await expect(page.get_by_label("Answer method")).to_be_visible(timeout=10000)


async def main():
    language = sys.argv[1] if len(sys.argv) > 1 else "en"
    passwords = dict(line.rstrip("\n").split("=", 1) for line in sys.stdin if "=" in line)
    url = os.getenv("AIUTO_BROWSER_URL", "http://localhost:8780")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=os.getenv("AIUTO_BROWSER_EXECUTABLE"), args=[
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            "--autoplay-policy=no-user-gesture-required", "--enable-unsafe-swiftshader"])
        context = await browser.new_context(permissions=["microphone"], viewport={"width": 1280, "height": 900})
        page = await context.new_page()
        # Keep the WebGL frame readable after compositing so the sampler can copy it (test harness only).
        await page.add_init_script("""(() => {
            const original = HTMLCanvasElement.prototype.getContext
            HTMLCanvasElement.prototype.getContext = function (kind, options) {
                return original.call(this, kind, kind.startsWith('webgl') ? { ...options, preserveDrawingBuffer: true } : options)
            }
        })()""")
        speech = []
        page.on("response", lambda response: speech.append(response.status) if "/speech/" in response.url else None)
        await page.goto(url)
        await page.get_by_label("Username").fill("student")
        await page.get_by_label("Password").fill(passwords["AIUTO_STUDENT_PASSWORD"])
        await page.get_by_role("button", name="Sign in").click()
        await expect(page.get_by_role("button", name="Sign out")).to_be_visible(timeout=10000)
        course = await page.evaluate("fetch('/api/courses').then(r => r.json()).then(rows => rows[0].id)")
        presentation = await page.evaluate(f"fetch('/api/courses/{course}/presentation').then(r => r.json())")
        avatar = presentation.get("avatar") or {}
        await stop_active(page)
        await page.get_by_label("Language").select_option(language)
        await page.get_by_label("Answer method").select_option("voice")
        await page.get_by_role("button", name="Enable microphone and start").click()
        try:
            await page.wait_for_selector(".avatar.speaking", timeout=60000)
            # The 3D character draws its canvas once three.js has loaded; sample only after that.
            await page.wait_for_selector(".avatar canvas.avatar-canvas.visible", timeout=10000)
            frames = await page.evaluate(SAMPLER, [avatar.get("mouth"), 12])
            label = await page.locator(".ai-label").all_text_contents()
            if os.getenv("AIUTO_LIPSYNC_SHOT"):
                await page.screenshot(path=os.environ["AIUTO_LIPSYNC_SHOT"])
        finally:
            await stop_active(page)
            await browser.close()
    print(json.dumps({"data": "synthetic seed course, fake microphone", "language": language,
                      "avatar": {"name": avatar.get("name"), "style": avatar.get("style"), "origin": avatar.get("origin"),
                                 "label": avatar.get("label")},
                      "voices": {"en": presentation.get("voice_en"), "it": presentation.get("voice_it")},
                      "speech_status": speech, "ai_label": label, **summarize(frames)}))


asyncio.run(main())
