"""Open a published copy of the website and test what the server really sends."""

import os
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit

from .findings import CONTENT, HEADERS, HEALTH, Finding
from .headers import FIX, problems
from .site import address, served

WATCH = """
window.__ward = [];
document.addEventListener('securitypolicyviolation', e =>
  window.__ward.push(`${e.effectiveDirective} blocked ${e.blockedURI}`));
"""


def _fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "ward", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=20) as reply:
        if urlsplit(reply.url).netloc != urlsplit(url).netloc:
            raise OSError(f"sent on to {reply.url}")
        joined = {}
        for name, value in reply.headers.items():
            name = name.lower()
            joined[name] = f"{joined[name]}, {value}" if name in joined else value
        return reply.read(), joined


def wait_for(base, files, seconds, fetch=_fetch, pause=3):
    """Wait until base serves exactly these files. Returns path -> headers, or the first difference as text."""
    end = time.monotonic() + seconds
    while True:
        headers, wrong = {}, ""
        for path, data in served(files).items():
            try:
                body, headers[path] = fetch(base + quote(address(path)))
            except OSError as error:
                wrong = f"{address(path)} didn't load ({error})"
                break
            if body != data:
                wrong = f"{address(path)} isn't the version that was pushed"
                break
        if not wrong:
            return headers
        if time.monotonic() >= end:
            return wrong
        time.sleep(pause)


def check_headers(headers, name=lambda path: path):
    """One finding per problem, naming the first file that has it."""
    first = {}
    for path, sent in headers.items():
        for problem in problems(sent):
            first.setdefault(problem, path)
    return [Finding(HEADERS, f"{address(path)} is served without the agreed headers: {problem}", FIX, name(path))
            for problem, path in first.items()]


def visit(base, files, name=lambda path: path):
    from playwright.sync_api import Error, sync_playwright

    found, origin = [], urlsplit(base)
    # Pages run untrusted code, so the browser never sees the GitHub token.
    env = {k: v for k, v in os.environ.items() if "TOKEN" not in k}
    where = os.environ.get("WARD_BROWSER")
    with sync_playwright() as play:
        browser = play.chromium.launch(env=env, **({"executable_path": where} if where else {"channel": "chrome"}))
        for path in (p for p in served(files) if p.endswith(".html")):
            context = browser.new_context()
            page = context.new_page()
            seen = []

            def add(check, message, fix):
                seen.append(Finding(check, message, fix, name(path)))

            def request(r):
                parts = urlsplit(r.url)
                if parts.scheme in ("http", "https", "ws", "wss") and parts.netloc != origin.netloc:
                    add(CONTENT, f"Asked another site for {r.url}", "Keep a copy in the website and load that instead.")

            def response(r):
                if r.status >= 400 and urlsplit(r.url).netloc == origin.netloc:
                    add(HEALTH, f"{urlsplit(r.url).path} answered with error {r.status}", "Add the file or correct the link.")

            def console(m):
                # The browser also logs blocked and missing files, which are reported above and below.
                if m.type == "error" and "Content Security Policy" not in m.text and "Failed to load resource" not in m.text:
                    add(HEALTH, f"The page logged an error: {m.text}", "Fix the script.")

            page.on("request", request)
            page.on("response", response)
            page.on("console", console)
            page.on("pageerror", lambda e: add(HEALTH, f"A script on the page failed: {e}", "Fix the script."))
            page.add_init_script(WATCH)
            try:
                page.goto(base + quote(address(path)), wait_until="networkidle", timeout=30_000)
                for blocked in page.evaluate("window.__ward"):
                    add(CONTENT, f"The browser refused something on the page: {blocked}",
                        "Load it from the website's own files.")
            except Error as error:
                add(HEALTH, f"The page didn't open: {error.message}", "Open the page locally and fix what stops it.")
            context.close()
            found += seen
        browser.close()
    return found
