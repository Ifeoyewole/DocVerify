"""Real Chromium smoke against the single Python launcher, with synthetic PDFs."""
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import fitz
import httpx
from playwright.sync_api import sync_playwright

from docverify.identity import LEGACY, bootstrap
from docverify.storage import initialize

PASSWORD = "synthetic browser passphrase"
VIEWPORTS = (
    {"width": 320, "height": 700},
    {"width": 375, "height": 812},
    {"width": 768, "height": 1024},
    {"width": 1360, "height": 900},
)
VIEWPORT_NAMES = ("small-phone", "phone", "tablet", "desktop")


def check_viewports(page, *, check_touch_targets=False):
    """Check page-level fit and mobile navigation targets at phone/tablet/desktop sizes."""
    for viewport in VIEWPORTS:
        page.set_viewport_size(viewport)
        page.wait_for_timeout(50)
        measurements = page.evaluate("""() => ({
            viewport: document.documentElement.clientWidth,
            document: document.documentElement.scrollWidth,
            body: document.body.scrollWidth,
            main: Math.round(document.querySelector('main').getBoundingClientRect().width),
            navButtons: [...document.querySelectorAll('.nav-item')].map(button =>
                Math.round(button.getBoundingClientRect().height)),
            navIcons: [...document.querySelectorAll('.nav-item span')].map(icon =>
                getComputedStyle(icon).display),
            tableScrollers: [...document.querySelectorAll('.table-wrap')].map(el =>
                ({client: el.clientWidth, scroll: el.scrollWidth}))
        })""")
        assert measurements["document"] <= measurements["viewport"], (viewport, measurements)
        assert measurements["body"] <= measurements["viewport"], (viewport, measurements)
        assert measurements["main"] <= measurements["viewport"], (viewport, measurements)
        if check_touch_targets and viewport["width"] <= 600:
            assert measurements["navButtons"], "Signed-in navigation should be present on phone"
            assert len(measurements["navButtons"]) >= 8, measurements
            assert min(measurements["navButtons"]) >= 44, measurements
            assert measurements["navIcons"] and all(x != "none" for x in measurements["navIcons"]), measurements
            assert all(x["scroll"] > x["client"] for x in measurements["tableScrollers"]), measurements


def check_sidebar_toggle(page, width):
    """Exercise the compact overlay on touch/tablet widths and rail on desktop."""
    toggle = page.locator("#nav-toggle")
    sidebar = page.locator(".sidebar")
    page.set_viewport_size({"width": width, "height": 900})
    page.wait_for_timeout(50)
    compact = width <= 900
    assert toggle.get_attribute("aria-expanded") == ("false" if compact else "true")
    if compact:
        assert sidebar.evaluate("el => getComputedStyle(el).position") == "fixed"
        toggle.click()
        page.wait_for_timeout(220)
        assert toggle.get_attribute("aria-expanded") == "true"
        assert page.locator(".app").evaluate("el => el.classList.contains('sidebar-expanded')")
        assert sidebar.bounding_box()["width"] >= min(240, width * .8)
        page.screenshot(path=f"web-preview-navigation-expanded-{width}.png", full_page=True)
        page.locator(".app").click(position={"x": width - 10, "y": 100})
        assert toggle.get_attribute("aria-expanded") == "false"
        toggle.click()
        page.wait_for_timeout(220)
        page.locator("#nav .nav-item").first.click()
        assert toggle.get_attribute("aria-expanded") == "false"
    else:
        before = sidebar.bounding_box()["width"]
        toggle.click()
        page.wait_for_timeout(220)
        after = sidebar.bounding_box()["width"]
        assert toggle.get_attribute("aria-expanded") == "false"
        assert page.locator(".app").evaluate("el => el.classList.contains('sidebar-collapsed')")
        assert after < before, (before, after)
        page.screenshot(path="web-preview-navigation-collapsed-desktop.png", full_page=True)
        toggle.click()
        page.wait_for_timeout(220)
        assert not page.locator(".app").evaluate("el => el.classList.contains('sidebar-collapsed')")


def capture_viewports(page, screen):
    """Save screenshots for manual visual review at each target size."""
    for name, viewport in zip(VIEWPORT_NAMES, VIEWPORTS):
        page.set_viewport_size(viewport)
        page.screenshot(path=f"web-preview-{screen}-{name}.png", full_page=True)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        home = work / "instance"
        initialize(home)
        bootstrap(home, "Demo College", "root-user", PASSWORD)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        server = subprocess.Popen(
            [sys.executable, "run.py", "--home", str(home), "--port", str(port), "--no-browser"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            with httpx.Client(base_url=origin, trust_env=False) as api:
                for _ in range(100):
                    try:
                        if api.get("/health", timeout=.4).status_code == 200:
                            break
                    except httpx.HTTPError:
                        time.sleep(.1)
                else:
                    raise RuntimeError("Single launcher did not start")
                root = api.post("/api/auth/login", json={"username":"root-user","password":PASSWORD})
                root.raise_for_status()
                h = {"Authorization":"Bearer "+root.json()["token"]}
                created = api.post(f"/api/institutions/{LEGACY}/accounts", headers=h,
                                   json={"username":"college-admin","password":PASSWORD,"role":"institution_admin"})
                created.raise_for_status()

            source = work / "certificate.pdf"
            with fitz.open() as pdf:
                pdf.new_page().insert_text((40,40),"Fictional academic certificate")
                pdf.save(source)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width":1360,"height":900}, accept_downloads=True)
                errors = []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.goto(origin, wait_until="domcontentloaded")
                page.get_by_role("heading", name="Verify a digital document").wait_for()
                check_viewports(page)
                capture_viewports(page, "public-verify")
                page.get_by_role("button", name="QR & reference lookup").click()
                check_viewports(page)
                capture_viewports(page, "lookup")
                page.locator("#session-button").click()
                check_viewports(page)
                capture_viewports(page, "login")
                page.set_viewport_size({"width": 1360, "height": 900})
                page.locator("#username").fill("college-admin")
                page.locator("#secret").fill(PASSWORD)
                page.locator("#main").get_by_role("button",name="Sign in",exact=True).click()
                page.get_by_role("heading",name="Document overview").wait_for()
                page.get_by_text("No records yet",exact=True).wait_for()
                check_viewports(page, check_touch_targets=True)
                capture_viewports(page, "dashboard")
                check_sidebar_toggle(page, 375)
                check_sidebar_toggle(page, 768)
                check_sidebar_toggle(page, 1360)
                page.set_viewport_size({"width": 1360, "height": 900})
                page.get_by_role("button", name="Institutions & accounts").click()
                page.get_by_role("heading", name="Institutions & accounts").wait_for()
                check_viewports(page, check_touch_targets=True)
                capture_viewports(page, "institutions")
                page.set_viewport_size({"width": 1360, "height": 900})
                page.get_by_role("button", name="Reports", exact=True).click()
                page.get_by_role("heading", name="Registry & audit reports").wait_for()
                check_viewports(page, check_touch_targets=True)
                capture_viewports(page, "reports")
                page.set_viewport_size({"width": 1360, "height": 900})
                page.locator("#nav").get_by_role("button", name="Change password", exact=True).click()
                page.get_by_role("heading", name="Change password").wait_for()
                check_viewports(page, check_touch_targets=True)
                capture_viewports(page, "password")
                page.set_viewport_size({"width": 1360, "height": 900})
                page.get_by_role("button",name="Issue documents").click()
                check_viewports(page, check_touch_targets=True)
                capture_viewports(page, "issue")
                page.set_viewport_size({"width": 1360, "height": 900})
                page.locator("#issue-files").set_input_files(source)
                page.get_by_role("button",name="Preview first PDF").click()
                page.get_by_text("Page 1 of 1",exact=False).wait_for()
                page.get_by_role("button",name="Close preview").click()
                page.locator("#placement").select_option("bottom-right")
                page.screenshot(path="web-preview.png",full_page=True)
                page.get_by_role("button",name="Issue selected documents").click()
                page.get_by_text("ISSUED · certificate.pdf",exact=True).wait_for()
                with page.expect_download() as event:
                    page.get_by_role("link",name="Download certificate-verified.pdf").click()
                issued = work / "issued.pdf"
                event.value.save_as(issued)
                page.locator("#nav").get_by_role("button", name="QR & reference lookup").click()
                page.get_by_role("button",name="Verify document",exact=True).click()
                check_viewports(page, check_touch_targets=True)
                capture_viewports(page, "verify")
                page.set_viewport_size({"width": 1360, "height": 900})
                page.locator("#verify-file").set_input_files(issued)
                page.get_by_role("button",name="Verify file integrity").click()
                page.get_by_text("AUTHENTIC",exact=True).wait_for()
                tampered = work / "changed.pdf"
                with fitz.open(issued) as pdf:
                    pdf[0].insert_text((40,100),"Modified");pdf.save(tampered)
                page.locator("#verify-file").set_input_files(tampered)
                page.get_by_role("button",name="Verify file integrity").click()
                page.get_by_text("HASH MISMATCH",exact=True).wait_for()
                page.get_by_role("button",name="Registry",exact=True).click()
                page.get_by_role("button",name="Revoke",exact=True).wait_for()
                check_viewports(page, check_touch_targets=True)
                capture_viewports(page, "registry")
                page.set_viewport_size({"width": 1360, "height": 900})
                page.on("dialog", lambda dialog: dialog.accept())
                page.get_by_role("button",name="Revoke",exact=True).click()
                page.get_by_text("revoked",exact=True).wait_for()
                page.locator("#session-button").click()
                page.get_by_role("heading",name="Verify a digital document").wait_for()
                page.locator("#verify-file").set_input_files(issued)
                page.get_by_role("button",name="Verify file integrity").click()
                page.get_by_text("REVOKED",exact=True).wait_for()
                assert not errors, errors
                browser.close()
            assert not list(home.rglob("*.pdf"))
            print("Live Chromium smoke passed: launcher, sign-in, dashboard, preview, issue, verify, tamper, revoke, public verification.")
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
