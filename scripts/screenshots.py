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
    b = p.chromium.launch(executable_path=os.getenv("AIUTO_BROWSER_EXECUTABLE"))
    def session(user, key):
        ctx = b.new_context(viewport={"width": 1280, "height": 860}, device_scale_factor=1, color_scheme="light")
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
    page.get_by_text("Account and course administration").click(); page.wait_for_timeout(500)
    page.screenshot(path=f"{OUT}/02-administration.png", full_page=True); ctx.close()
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
    page.get_by_role("button", name="Stop").first.click(); page.wait_for_timeout(400); ctx.close()
    b.close()
