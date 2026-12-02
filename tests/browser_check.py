"""Browser walkthrough with Chromium's synthetic microphone device."""
import json
import os
import sys

from playwright.sync_api import expect, sync_playwright


def main():
    passwords = dict(line.rstrip("\n").split("=", 1) for line in sys.stdin if "=" in line)
    url = os.getenv("AIUTO_BROWSER_URL", "http://localhost:8780")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("AIUTO_BROWSER_EXECUTABLE"), args=[
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"
        ])
        context = browser.new_context(permissions=["microphone"])
        page = context.new_page()
        page.goto(url)
        assert page.evaluate("window.isSecureContext")
        page.keyboard.press("Tab")
        expect(page.get_by_role("link", name="Skip to content")).to_be_focused()

        def login(role):
            page.get_by_label("Username").fill(role.lower())
            page.get_by_label("Password").fill(passwords[f"AIUTO_{role}_PASSWORD"])
            page.get_by_role("button", name="Sign in").click()
            expect(page.get_by_role("heading", name="Computer Architecture")).to_be_visible(timeout=10000)

        login("PROFESSOR")
        expect(page.get_by_role("heading", name="Objective coverage")).to_be_visible()
        page.get_by_role("button", name="Sources", exact=True).click()
        expect(page.get_by_role("heading", name="Source versions")).to_be_visible()
        page.get_by_role("button", name="Question bank").click()
        expect(page.get_by_role("link", name="Export published Moodle XML")).to_be_visible()
        page.get_by_role("button", name="Sign out").click()
        login("STUDENT")
        page.get_by_role("button", name="Written preview").click()
        expect(page.get_by_role("heading", name="Published written questions")).to_be_visible()
        expect(page.get_by_role("heading", name="Constant zero")).to_be_visible()
        page.get_by_role("button", name="Oral practice").click()
        interruption_delay = None
        for mode, language in [("training", "en"), ("simulation", "it")]:
            page.get_by_label("Mode").select_option(mode)
            page.get_by_label("Language").select_option(language)
            page.get_by_label("Questions").fill("1")
            if language == "it":
                page.get_by_label("Voice only").check()
            else:
                page.get_by_label("Voice only").uncheck()
            page.get_by_role("button", name="Enable microphone and start").click()
            expect(page.locator(".state")).to_have_text("Listening" if language == "en" else "In ascolto", timeout=60000)
            expect(page.locator(".avatar")).to_have_count(1 if language == "en" else 0)
            if language == "en":
                page.reload()
                expect(page.get_by_role("button", name="Repeat / resume")).to_be_visible(timeout=10000)
                page.get_by_role("button", name="Repeat / resume").click()
                expect(page.locator("audio")).to_have_js_property("paused", False, timeout=35000)
                interruption = page.get_by_role("button", name="Speak now").evaluate("""button => {
                    const audio = document.querySelector('audio')
                    if (audio.paused) return null
                    const start = performance.now()
                    button.click()
                    return { paused: audio.paused, elapsed: performance.now() - start }
                }""")
                assert interruption and interruption["paused"]
                interruption_delay = round(interruption["elapsed"], 2)
                expect(page.locator(".state")).to_have_text("Listening", timeout=10000)
            page.get_by_role("button", name="Stop session" if language == "en" else "Interrompi sessione").click()
            expect(page.locator(".state")).to_have_text("Session stopped" if language == "en" else "Sessione interrotta")
            page.get_by_role("button", name="New session" if language == "en" else "Nuova sessione").click()
        print(json.dumps({"data": "synthetic microphone", "check": "browser navigation, secure context, professor and student UI, both oral launches, avatar and voice-only, reconnect, interrupt, stop",
                          "interrupt_click_to_pause_ms": interruption_delay}))


if __name__ == "__main__":
    main()
