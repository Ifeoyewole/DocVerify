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
                page.goto(origin)
                page.get_by_role("heading", name="Verify a digital document").wait_for()
                page.locator("#session-button").click()
                page.locator("#username").fill("college-admin")
                page.locator("#secret").fill(PASSWORD)
                page.locator("#main").get_by_role("button",name="Sign in",exact=True).click()
                page.get_by_role("heading",name="Document overview").wait_for()
                page.get_by_text("No records yet",exact=True).wait_for()
                page.get_by_role("button",name="Issue documents").click()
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
                page.get_by_role("button",name="Verify document",exact=True).click()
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
