"""Capture the documentation screenshots in docs/images from a seeded, synthetic stack.

Usage: python3 scripts/screenshots.py docs/images < path/to/private.env
Set AIUTO_BROWSER_URL (default http://localhost:8780) and optionally AIUTO_BROWSER_EXECUTABLE.
Passwords are read from stdin and never printed.
"""
import os
import sys
from playwright.sync_api import sync_playwright, expect
env = dict(l.rstrip("\n").split("=", 1) for l in sys.stdin if "=" in l)
URL = os.getenv("AIUTO_BROWSER_URL", "http://localhost:8780"); OUT = sys.argv[1]
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.getenv("AIUTO_BROWSER_EXECUTABLE"), args=[
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"])
    def session(user, key):
        ctx = b.new_context(viewport={"width": 1280, "height": 860}, device_scale_factor=1, color_scheme="light",
                            permissions=["microphone"])
        page = ctx.new_page(); page.goto(URL)
        if user:
            page.get_by_label("Username").fill(user); page.get_by_label("Password").fill(env[key])
            page.get_by_role("button", name="Sign in").click()
            expect(page.get_by_role("button", name="Sign out")).to_be_visible(timeout=10000)
            page.wait_for_timeout(600)
        return ctx, page
    ctx, page = session(None, None); page.wait_for_timeout(800)
    page.screenshot(path=f"{OUT}/01-sign-in.png"); ctx.close()
    ctx, page = session("admin", "AIUTO_ADMIN_PASSWORD")
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible(); page.wait_for_timeout(800)
    page.screenshot(path=f"{OUT}/02-admin-dashboard.png", full_page=True)
    def admin(section):
        page.get_by_role("navigation", name="Administration").get_by_role("link", name=section, exact=True).click()
        expect(page.get_by_role("heading", name=section, level=1)).to_be_visible(); page.wait_for_timeout(700)
    admin("Settings"); page.screenshot(path=f"{OUT}/11-admin-settings.png")
    admin("Courses")
    page.get_by_role("button", name="Manage Computer Architecture").click()
    page.get_by_role("tab", name="Avatar and voice").click(); page.wait_for_timeout(1500)
    page.screenshot(path=f"{OUT}/12-admin-course-avatar-voice.png", full_page=True)
    page.get_by_role("tab", name="Avatar studio").click(); page.wait_for_timeout(1500)
    page.screenshot(path=f"{OUT}/13-admin-avatar-studio.png", full_page=True)
    page.get_by_role("tab", name="Voice studio").click(); page.wait_for_timeout(1500)
    opened = page.get_by_role("button", name="Open ").first  # an existing custom voice, if the stack has one
    if opened.count():
        opened.click(); page.wait_for_timeout(800)
    page.screenshot(path=f"{OUT}/16-admin-voice-studio.png", full_page=True)
    admin("Computation"); page.screenshot(path=f"{OUT}/14-admin-computation.png", full_page=True)
    ctx.close()
    ctx, page = session("professor", "AIUTO_PROFESSOR_PASSWORD")
    page.screenshot(path=f"{OUT}/03-professor-curriculum.png", full_page=True)
    page.get_by_role("button", name="Sources", exact=True).click(); page.wait_for_timeout(400)
    page.screenshot(path=f"{OUT}/04-professor-sources.png", full_page=True)
    page.get_by_role("button", name="Generate", exact=True).click(); page.wait_for_timeout(400)
    page.screenshot(path=f"{OUT}/05-professor-generate.png")
    page.get_by_role("button", name="Question bank", exact=True).click(); page.wait_for_timeout(400)
    page.get_by_role("button", name="Open Constant zero").first.click(); page.wait_for_timeout(500)
    page.screenshot(path=f"{OUT}/06-professor-question-bank.png", full_page=True)
    page.get_by_role("button", name="Analytics", exact=True).click(); page.wait_for_timeout(400)
    page.screenshot(path=f"{OUT}/07-professor-analytics.png"); ctx.close()
    ctx, page = session("student", "AIUTO_STUDENT_PASSWORD")
    page.screenshot(path=f"{OUT}/08-student-practice-setup.png")
    page.get_by_role("button", name="Written preview").click(); page.wait_for_timeout(600)
    page.screenshot(path=f"{OUT}/09-student-written-preview.png", full_page=True)
    page.get_by_role("button", name="Oral practice").click()
    page.get_by_label("Answer method").select_option("text")
    page.get_by_role("button", name="Start typed practice").click(); page.wait_for_timeout(1200)
    page.screenshot(path=f"{OUT}/10-student-typed-practice.png")
    page.get_by_role("button", name="Stop").first.click(); page.wait_for_timeout(400)
    # A spoken session shows the course avatar. It needs speech synthesis, so it is skipped on a stack without models.
    page.get_by_role("button", name="New session").click()
    page.get_by_label("Answer method").select_option("voice")
    page.get_by_role("button", name="Enable microphone and start").click()
    try:
        page.wait_for_selector(".avatar.speaking", timeout=60000); page.wait_for_timeout(600)
        page.screenshot(path=f"{OUT}/15-student-spoken-avatar.png")
    except Exception:
        print("Skipped 15-student-spoken-avatar.png: the question was not spoken (speech models unavailable?)")
    page.get_by_role("button", name="Stop").first.click(); page.wait_for_timeout(400); ctx.close()
    b.close()
