"""Browser walkthrough of both workspaces on a seeded, isolated stack (FR-09, FR-10, NF-09, NF-11, FR-20 UI).

It creates and reviews synthetic questions, so point it at an isolated Compose project, never the live one:

    eval "$(scripts/isolated walk 18791)"   # GPU host; add --cpu on a workstation
    python3 scripts/walkthrough.py --out docs/evidence/walkthrough.jsonl --shots /private/shots < "$AIUTO_ENV_FILE"

Set AIUTO_BROWSER_URL (printed by scripts/isolated) and optionally AIUTO_BROWSER_EXECUTABLE. With
--generation the walkthrough waits for a real generation job (needs llm and worker); otherwise it queues
one and cancels it. Typed practice records whether the local model answered or the 503 message appeared.
Passwords are read from stdin and never printed.
"""
import argparse
import json
import os
import re
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
FOCUS = """() => { const e = document.activeElement; return e ? {
    tag: e.tagName, text: (e.innerText || e.getAttribute('aria-label') || e.name || '').trim().slice(0, 60),
    visible: e.matches(':focus-visible') } : null }"""


def live_origin():
    port = "8780"
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("AIUTO_PORT="):
                port = line.split("=", 1)[1].strip() or port
    return port


class Walk:
    def __init__(self, out, shots):
        self.out, self.shots, self.records, self.page = out, shots, [], None

    def emit(self, record):
        record = {"data": "synthetic", **record}
        self.records.append(record)
        line = json.dumps(record, ensure_ascii=False)
        print(line, flush=True)
        if self.out:
            with self.out.open("a") as stream:
                stream.write(line + "\n")

    @contextmanager
    def step(self, name, **details):
        start = time.perf_counter()
        try:
            yield details
        except Exception as exc:
            if self.shots and self.page:
                self.page.screenshot(path=str(self.shots / f"FAILED-{len(self.records):02d}.png"), full_page=True)
            self.emit({"step": name, "ok": False, "error": str(exc).splitlines()[0][:300], **details})
            raise
        if self.shots and self.page:
            self.page.screenshot(path=str(self.shots / f"{len(self.records):02d}-{re.sub(r'[^a-z0-9]+', '-', name.lower())[:40]}.png"))
        self.emit({"step": name, "ok": True, "ms": round((time.perf_counter() - start) * 1000), **details})


def tab_to(page, matcher, limit=120):
    """Press Tab until the focused element matches; return the number of presses."""
    for presses in range(1, limit + 1):
        page.keyboard.press("Tab")
        focus = page.evaluate(FOCUS)
        if focus and matcher(focus):
            return presses, focus["visible"]
    raise AssertionError("Keyboard focus never reached the target")


def no_page_scroll(page):
    return page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--shots", type=Path)
    parser.add_argument("--generation", action="store_true", help="Wait for a real generation job to finish")
    parser.add_argument("--allow-live", action="store_true", help="Permit the live port (creates records there)")
    args = parser.parse_args()
    passwords = dict(line.rstrip("\n").split("=", 1) for line in sys.stdin if "=" in line)
    url = os.getenv("AIUTO_BROWSER_URL", "http://localhost:8780")
    if str(urlsplit(url).port or 80) == live_origin() and not args.allow_live:
        parser.error("This walkthrough creates records. Point AIUTO_BROWSER_URL at an isolated project.")
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    walk = Walk(args.out, args.shots)
    code = uuid.uuid4().hex[:6]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("AIUTO_BROWSER_EXECUTABLE"))
        walk.emit({"step": "environment", "ok": True, "browser": browser.version, "origin": url})

        def session(width=1280):
            context = browser.new_context(viewport={"width": width, "height": 900}, accept_downloads=True)
            page = context.new_page()
            walk.page = page
            page.goto(url)
            expect(page.get_by_role("heading", name="Sign in")).to_be_visible(timeout=15000)
            return context, page

        def keyboard_login(page, user):
            presses, visible = tab_to(page, lambda f: f["tag"] == "INPUT" and f["text"] == "username")
            page.keyboard.type(user)
            page.keyboard.press("Tab")
            page.keyboard.type(passwords[f"AIUTO_{user.upper()}_PASSWORD"])
            page.keyboard.press("Enter")
            expect(page.get_by_role("button", name="Sign out")).to_be_visible(timeout=15000)
            select = page.get_by_label("Course", exact=True)
            if select.count():
                select.select_option(label="Computer Architecture")
            expect(page.get_by_role("heading", name="Computer Architecture")).to_be_visible(timeout=10000)
            return presses, visible

        def press_tab_button(page, name):
            presses, visible = tab_to(page, lambda f: f["tag"] == "BUTTON" and f["text"] == name)
            page.keyboard.press("Enter")
            return {"tab_presses": presses, "focus_visible": visible}

        # Sign-in page: skip link, error path, formative labelling and reflow.
        context, page = session()
        with walk.step("sign-in keyboard skip link and failed sign-in message") as info:
            page.keyboard.press("Tab")
            expect(page.get_by_role("link", name="Skip to content")).to_be_focused()
            info["skip_link_focus_visible"] = page.evaluate(FOCUS)["visible"]
            page.get_by_label("Username").fill("student")
            page.get_by_label("Password").fill("not-the-password-" + code)
            page.get_by_role("button", name="Sign in").click()
            expect(page.get_by_role("alert")).to_be_visible(timeout=10000)
            info["error_text"] = page.get_by_role("alert").first.text_content()[:120]
            expect(page.get_by_text("For formative use only")).to_be_visible()
        with walk.step("sign-in reflow at 320 CSS px") as info:
            page.set_viewport_size({"width": 320, "height": 800})
            info["no_horizontal_scroll"] = no_page_scroll(page)
            assert info["no_horizontal_scroll"]
        context.close()

        # Professor: keyboard navigation, review lifecycle, generation queue, analytics, audit.
        context, page = session()
        with walk.step("professor keyboard sign-in") as info:
            info["tab_presses"], info["focus_visible"] = keyboard_login(page, "professor")
            expect(page.get_by_text("Formative practice", exact=True)).to_be_visible()
        for name, heading in [("Sources", "Source versions"), ("Generate", "Generate grounded questions"),
                              ("Question bank", "Question bank"), ("Analytics", "Formative activity"),
                              ("Audit", "Course audit trail")]:
            with walk.step(f"professor keyboard tab {name}") as info:
                info.update(press_tab_button(page, name))
                expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible()
        title = f"Synthetic walkthrough {code}"
        with walk.step("professor creates a draft") as info:
            page.get_by_role("button", name="Question bank", exact=True).click()
            page.get_by_role("button", name="New question").click()
            form = page.locator("form.subpanel")
            form.get_by_label("Title").fill(title)
            form.get_by_label("Question").fill("Explain why register x0 is useful in RISC-V.")
            form.get_by_label("Reference answer").fill("It always reads as zero, which simplifies constants and discards results.")
            form.get_by_role("button", name="Save draft version").click()
            expect(page.get_by_role("heading", name=title, level=3)).to_be_visible(timeout=10000)
            expect(page.get_by_role("button", name="Open " + title)).to_have_count(1)
        with walk.step("approval without rationale is refused with a message") as info:
            page.get_by_role("button", name="Approve").click()
            expect(page.get_by_role("alert")).to_be_visible(timeout=10000)
            info["error_text"] = page.get_by_role("alert").first.text_content()[:160]
        with walk.step("approve with rationale and publish"):
            page.get_by_label("Review rationale").fill("Synthetic walkthrough: checked against the course notes.")
            page.get_by_role("button", name="Approve").click()
            expect(page.get_by_role("button", name="Publish")).to_be_visible(timeout=10000)
            page.get_by_role("button", name="Publish").click()
            expect(page.get_by_role("button", name="Retire")).to_be_visible(timeout=10000)
        with walk.step("revised draft created as a new version and rejected"):
            page.get_by_role("button", name="Edit as new version").click()
            page.locator("form.subpanel").get_by_label("Title").fill(title + " revised")
            page.get_by_role("button", name="Save draft version").click()
            expect(page.get_by_role("heading", name=title + " revised", level=3)).to_be_visible(timeout=10000)
            page.get_by_role("button", name="Reject").click()
            row = page.locator("li", has=page.get_by_role("button", name="Open " + title + " revised"))
            expect(row).to_contain_text("rejected", timeout=10000)
            expect(page.locator("li", has=page.get_by_role("button", name="Open " + title, exact=True))).to_contain_text("published")
        with walk.step("published version retired"):
            page.get_by_role("button", name="Open " + title, exact=True).click()
            page.get_by_role("button", name="Retire").click()
            expect(page.locator("li", has=page.get_by_role("button", name="Open " + title, exact=True))).to_contain_text("retired", timeout=10000)
        with walk.step("question bank reflow at 320 CSS px") as info:
            page.set_viewport_size({"width": 320, "height": 800})
            info["no_horizontal_scroll"] = no_page_scroll(page)
            page.set_viewport_size({"width": 1280, "height": 900})
            assert info["no_horizontal_scroll"]
        with walk.step("generation job queued from the UI", generation=args.generation) as info:
            page.get_by_role("button", name="Generate", exact=True).click()
            objective = page.get_by_label("Objective")
            values = objective.locator("option").evaluate_all("o => o.map(x => x.value).filter(Boolean)")
            assert values, "No objective has mapped sources"
            objective.select_option(values[0])
            for label in ["Oral", "Single choice", "Multiple choice", "True / false"]:
                page.get_by_label(label, exact=True).uncheck()
            page.get_by_role("button", name="Queue generation").click()
            job = page.locator(".rows li").first
            expect(job).to_contain_text(re.compile("queued|running"), timeout=10000)
            info["job"] = job.locator("strong").text_content()
            if args.generation:
                expect(job).to_contain_text(re.compile("done|failed"), timeout=600000)
                info["result"] = job.text_content()
                assert "done" in info["result"]
            else:
                job.get_by_role("button", name="Cancel").click()
                expect(job).to_contain_text("canceled", timeout=10000)
                info["result"] = "canceled"
        with walk.step("analytics and audit trail") as info:
            page.get_by_role("button", name="Audit", exact=True).click()
            entries = page.locator(".rows li strong").all_text_contents()
            info["audit_actions"] = sorted(set(entries))[:20]
            assert any("approve" in entry or "publish" in entry for entry in entries)
        context.close()

        # Auditor: read-only workspace.
        context, page = session()
        with walk.step("auditor workspace is read-only") as info:
            keyboard_login(page, "auditor")
            info["generate_tab"] = page.get_by_role("button", name="Generate", exact=True).count()
            page.get_by_role("button", name="Question bank", exact=True).click()
            info["new_question_button"] = page.get_by_role("button", name="New question").count()
            assert info["generate_tab"] == 0 and info["new_question_button"] == 0
        context.close()

        # Student: formative labels, written preview, typed practice, privacy export, reflow.
        context, page = session()
        with walk.step("student keyboard sign-in and formative labels") as info:
            info["tab_presses"], info["focus_visible"] = keyboard_login(page, "student")
            expect(page.get_by_text("Formative practice", exact=True)).to_be_visible()
            expect(page.get_by_text("For formative use only")).to_be_visible()
            info["synthetic_label"] = page.get_by_text("Synthetic demonstration course").count() == 1
        with walk.step("student written preview by keyboard") as info:
            info.update(press_tab_button(page, "Written preview"))
            expect(page.get_by_role("heading", name="Published written questions")).to_be_visible()
            expect(page.locator("ol.preview > li").first).to_be_visible(timeout=10000)
            info["questions"] = page.locator("ol.preview > li").count()
            assert page.get_by_text(title).count() == 0, "A retired question is visible to students"
        with walk.step("student typed practice") as info:
            page.get_by_role("button", name="Oral practice").click()
            page.get_by_label("Answer method").select_option("text")
            page.get_by_label("Questions").fill("1")
            page.get_by_role("button", name="Start typed practice").click()
            page.get_by_label("Your answer").fill("A load copies memory into a register; a store writes a register to memory.")
            started = time.perf_counter()
            page.get_by_role("button", name="Submit answer").click()
            outcome = page.locator(".feedback h3, p.error[role=alert]").first
            expect(outcome).to_be_visible(timeout=200000)
            info["answer_ms"] = round((time.perf_counter() - started) * 1000)
            text = outcome.text_content()
            info["outcome"] = "model feedback" if "feedback" in text.lower() else "unavailable message"
            info["message"] = text[:160]
            if page.get_by_role("button", name="Stop session").count():
                page.get_by_role("button", name="Stop session").click()
                expect(page.locator(".state")).to_have_text("Session stopped", timeout=10000)
            page.get_by_role("button", name="New session").click()
        with walk.step("student practice reflow at 320 CSS px") as info:
            page.set_viewport_size({"width": 320, "height": 800})
            info["no_horizontal_scroll"] = no_page_scroll(page)
            page.set_viewport_size({"width": 1280, "height": 900})
            assert info["no_horizontal_scroll"]
        with walk.step("privacy notice and personal data export") as info:
            page.get_by_text("Privacy and your data", exact=True).first.click()
            with page.expect_download() as download:
                page.get_by_role("link", name="Download my data (JSON)").click()
            exported = json.loads(Path(download.value.path()).read_text())
            info["export_keys"] = sorted(exported)[:12]
        context.close()
        browser.close()
    failures = [record for record in walk.records if not record.get("ok")]
    walk.emit({"step": "summary", "ok": not failures, "steps": len(walk.records) - 1})


if __name__ == "__main__":
    main()
