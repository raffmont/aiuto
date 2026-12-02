"""Exercise canceled browser turns using real controls and synthetic voice responses."""
import asyncio
import io
import json
import os
import sys
import wave

from playwright.async_api import async_playwright, expect


def silent_wav():
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(16000))
    return output.getvalue()


async def main():
    passwords = dict(line.rstrip("\n").split("=", 1) for line in sys.stdin if "=" in line)
    url = os.getenv("AIUTO_BROWSER_URL", "http://localhost:8780")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=os.getenv("AIUTO_BROWSER_EXECUTABLE"), args=[
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"
        ])
        context = await browser.new_context(permissions=["microphone"])
        page = await context.new_page()
        # Deliver late responses even if the application has already aborted its fetch.
        await page.add_init_script("""(() => {
            const fetchOriginal = window.fetch
            window.fetch = (url, options) => fetchOriginal(url, ['/speech/', '/answer?'].some(path => String(url).includes(path))
                ? { ...options, signal: undefined } : options)
            const play = HTMLMediaElement.prototype.play
            window.played = 0
            HTMLMediaElement.prototype.play = function () { window.played++; return play.call(this) }
        })()""")
        await page.goto(url)
        assert await page.evaluate("window.played") == 0
        await page.get_by_label("Username").fill("student")
        await page.get_by_label("Password").fill(passwords["AIUTO_STUDENT_PASSWORD"])
        await page.get_by_role("button", name="Sign in").click()
        await expect(page.get_by_role("heading", name="Computer Architecture")).to_be_visible(timeout=10000)
        exam_state = page.locator(".state")
        wav = silent_wav()

        for language, mode, action in [
            ("en", "training", "Repeat / resume"),
            ("en", "simulation", "Speak now"),
            ("it", "training", "Interrompi sessione"),
            ("it", "simulation", "reload"),
        ]:
            first_request = asyncio.Event()
            release = asyncio.Event()
            speech_paths = []
            delayed_responses = []

            async def speech(route):
                speech_paths.append(route.request.url)
                if len(speech_paths) == 1:
                    first_request.set()
                    await release.wait()
                try:
                    await route.fulfill(body=wav, content_type="audio/wav")
                    delayed_responses.append(route.request.url)
                except Exception:
                    if action != "reload":
                        raise

            await page.route("**/speech/*", speech)
            await page.get_by_label("Mode").select_option(mode)
            await page.get_by_label("Language").select_option(language)
            await page.get_by_role("button", name="Enable microphone and start").click()
            await asyncio.wait_for(first_request.wait(), timeout=10)
            italian = language == "it"
            stop = page.get_by_role("button", name="Interrompi sessione" if italian else "Stop session")
            stopped = "Sessione interrotta" if italian else "Session stopped"
            listening = "In ascolto" if italian else "Listening"

            if action == "reload":
                await page.reload()
                await page.get_by_role("button", name="Ripeti / riprendi").click()
            else:
                await page.get_by_role("button", name=action).click()
            await expect(exam_state).to_have_text(stopped if action == "Interrompi sessione" else listening)
            # The real server rejects speech for the superseded revision before invoking synthesis.
            response = await context.request.get(speech_paths[0])
            assert response.status == 409, response.status
            release.set()
            if action != "reload":
                for _ in range(50):
                    if speech_paths[0] in delayed_responses:
                        break
                    await asyncio.sleep(0.02)
                assert speech_paths[0] in delayed_responses
            if action == "Speak now":
                # Inject one silence result, then complete a synthetic evaluation after Stop.
                late_answer = asyncio.Event()
                deliver_answer = asyncio.Event()
                answer_delivered = asyncio.Event()
                answer_revisions = []

                async def answer(route):
                    address, revision = route.request.url.split("/answer?revision=")
                    answer_revisions.append(int(revision))
                    current = await (await context.request.get(address)).json()
                    if len(answer_revisions) == 1:
                        await route.fulfill(json=dict(current, notice="Synthetic silence."))
                    else:
                        late_answer.set()
                        await deliver_answer.wait()
                        await route.fulfill(json=dict(current, state="follow-up", question="Stale synthetic prompt"))
                        answer_delivered.set()

                await page.route("**/answer?revision=*", answer)
                submit = page.get_by_role("button", name="Submit answer")
                await submit.click()
                await expect(page.get_by_text("Synthetic silence.")).to_be_visible()
                await expect(exam_state).to_have_text(listening)
                await submit.click()
                await asyncio.wait_for(late_answer.wait(), timeout=10)
                assert answer_revisions[1] > answer_revisions[0]
                await stop.click()
                await expect(exam_state).to_have_text(stopped)
                deliver_answer.set()
                await asyncio.wait_for(answer_delivered.wait(), timeout=10)
                await page.unroute("**/answer?revision=*", answer)
                await expect(page.get_by_text("Stale synthetic prompt")).to_have_count(0)
            elif action != "Interrompi sessione":
                await stop.click()
                await expect(exam_state).to_have_text(stopped)
            await page.unroute("**/speech/*", speech)
            played = await page.evaluate("""() => new Promise(resolve => {
                requestAnimationFrame(() => requestAnimationFrame(() => resolve(window.played)))
            })""")
            assert played == int(action in {"Repeat / resume", "reload"}), (language, mode, action, played)
            assert await page.locator("audio").evaluate("audio => audio.paused && !audio.hasAttribute('src')")
            print(json.dumps({"data": "synthetic audio and stub answer responses", "language": language,
                              "mode": mode, "action": action, "stale_audio": "discarded",
                              "silence_and_late_answer": action == "Speak now"}))
            await page.get_by_role("button", name="Nuova sessione" if italian else "New session").click()
            await page.reload()
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
