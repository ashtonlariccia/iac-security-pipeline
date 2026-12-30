"""One deliberately broken copy of the small site per case. ward must block every one, for the right reason."""

import random
import string
import tempfile
import unittest
from pathlib import Path

from tests.small_site import HEADERS as SAFE
from tests.small_site import INDEX, commit, good, serve
from ward import site
from ward.__main__ import check_files, check_served
from ward.findings import CONTENT, HEADERS, HEALTH, SECRETS, WORKFLOWS, Report, summary


def fake_key():
    """Made up on every run, so no key-shaped text is stored in this repo."""
    pick = random.Random(7)
    return "ghp_" + "".join(pick.choice(string.ascii_letters + string.digits) for _ in range(36))


def page(html):
    return {"public/index.html": INDEX.replace("</h1>", "</h1>\n" + html)}


def headers(old, new):
    assert old in SAFE
    return {"public/_headers": SAFE.replace(old, new)}


def workflow(text):
    return {".github/workflows/other.yaml": text}


# name -> (changed files, the check that must block it)
FILES = {
    "secret in a file": ({"public/app.js": f'const token = "{fake_key()}";\n'}, SECRETS),
    "secret marked as allowed": ({"public/app.js": f'const token = "{fake_key()}"; // betterleaks:allow gitleaks:allow\n'}, SECRETS),
    "secret outside the site folder": ({"notes.txt": f"token = {fake_key()}\n"}, SECRETS),
    "hijackable workflow": (workflow(
        "on: pull_request_target\npermissions: {}\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - run: echo ${{ github.event.pull_request.title }}\n"), WORKFLOWS),
    "workflow finding ignored inline": (workflow(
        "on: push\npermissions: write-all # zizmor: ignore[excessive-permissions]\njobs:\n  a:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: echo hi\n"), WORKFLOWS),
    "unreadable workflow": (workflow("on: [push\njobs: {"), WORKFLOWS),
    "no header file": ({"public/_headers": ""}, HEADERS),
    "missing frame protection": (headers("  X-Frame-Options: DENY\n", ""), HEADERS),
    "short https promise": (headers("max-age=31536000", "max-age=60"), HEADERS),
    "scripts from anywhere": (headers("script-src 'self'", "script-src 'self' https:"), HEADERS),
    "inline scripts allowed": (headers("script-src 'self'", "script-src 'self' 'unsafe-inline'"), HEADERS),
    "outside connections allowed": (headers("default-src 'none'", "default-src 'none'; connect-src *"), HEADERS),
    "framing allowed": (headers("; frame-ancestors 'none'", ""), HEADERS),
    "camera allowed": (headers("camera=()", "camera=*"), HEADERS),
    "one page loosens the headers": ({"public/_headers": SAFE + "/about\n  ! Content-Security-Policy\n"}, HEADERS),
    "outside script": (page('<script src="https://cdn.example.com/x.js"></script>'), CONTENT),
    "outside script without https": (page('<script src="//cdn.example.com/x.js"></script>'), CONTENT),
    "outside image": (page('<img srcset="/icon.svg 1x, https://example.com/a.png 2x" alt="">'), CONTENT),
    "outside font in a style": ({"public/style.css": "@font-face { src: url(https://example.com/f.woff2) }\n"}, CONTENT),
    "outside style import": ({"public/style.css": '@import "https://example.com/a.css";\n'}, CONTENT),
    "inline script": (page("<script>alert(1)</script>"), CONTENT),
    "inline event": (page('<button onclick="go()">Go</button>'), CONTENT),
    "script link": (page('<a href=" java&#10;script:alert(1)">Go</a>'), CONTENT),
    "missing image": (page('<img src="/gone.png" alt="">'), HEALTH),
    "broken page link": (page('<a href="/nowhere">Go</a>'), HEALTH),
    "broken link to a section": (page('<a href="/about#nothing">Go</a>'), HEALTH),
}
# These look fine in the files. Only a browser on the published copy shows the problem.
SERVED = {
    "script that crashes": ({"public/app.js": "missingFunction();\n"}, HEALTH),
    "script that logs an error": ({"public/app.js": "console.error('broken');\n"}, HEALTH),
    "script that calls another site": ({"public/app.js": "new Image().src = 'https://example.com/track.gif';\n"}, CONTENT),
    "script that asks for a missing file": ({"public/app.js": "new Image().src = '/gone.png';\n"}, HEALTH),
}


class Blocks(unittest.TestCase):
    def files(self, changes, repo):
        sha = commit(repo, good() | changes)
        report = Report()
        files = check_files(report, Path(repo), sha, "public", "small.pages.dev", answers=lambda url: True)
        return report, files

    def test_safe_site_passes(self):
        with tempfile.TemporaryDirectory() as repo:
            report, files = self.files({}, repo)
            self.assertEqual(report.findings, [])
            with serve(files) as base:
                check_served(report, base, files, "public", seconds=0)
            self.assertEqual(report.findings, [])
            self.assertIn("cleared", summary(report))

    def test_broken_files(self):
        for name, (changes, check) in FILES.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as repo:
                report, _ = self.files(changes, repo)
                self.assertEqual({f.check for f in report.findings if f.blocks}, {check}, report.findings)

    def test_broken_once_served(self):
        for name, (changes, check) in SERVED.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as repo:
                report, files = self.files(changes, repo)
                self.assertEqual(report.findings, [])
                with serve(files) as base:
                    check_served(report, base, files, "public", seconds=0)
                self.assertIn(check, {f.check for f in report.findings if f.blocks}, report.findings)

    def test_removed_secret_is_still_found_but_never_printed(self):
        with tempfile.TemporaryDirectory() as repo:
            commit(repo, good() | {"notes.txt": f"token = {fake_key()}\n"})
            report, _ = self.files({"notes.txt": "nothing\n"}, repo)
            self.assertEqual([f.check for f in report.findings], [SECRETS])
            self.assertNotIn(fake_key(), summary(report))

    def test_server_drops_a_header(self):
        with tempfile.TemporaryDirectory() as repo:
            report, files = self.files({}, repo)
            with serve(files, drop={"x-frame-options"}) as base:
                check_served(report, base, files, "public", seconds=0)
            self.assertEqual({f.check for f in report.findings}, {HEADERS})

    def test_server_has_another_version(self):
        with tempfile.TemporaryDirectory() as repo:
            report, files = self.files({}, repo)
            with serve(files | {"app.js": b"old"}) as base:
                check_served(report, base, files, "public", seconds=0)
            self.assertIn("isn't the version that was pushed", report.findings[0].message)

    def test_dead_outside_link_only_warns(self):
        with tempfile.TemporaryDirectory() as repo:
            sha = commit(repo, good() | page('<a href="https://example.com/">Out</a>'))
            report = Report()
            check_files(report, Path(repo), sha, "public", "small.pages.dev", answers=lambda url: False)
            self.assertEqual([f.check for f in report.findings], [HEALTH])
            self.assertFalse(report.blocked)

    def test_scanner_that_breaks_blocks(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as repo, mock.patch("ward.scanners.secrets", side_effect=OSError("gone")):
            report, _ = self.files({}, repo)
            self.assertTrue(report.blocked)
            self.assertEqual(report.findings[0].check, SECRETS)

    def test_link_to_a_file_outside_the_site_blocks(self):
        with tempfile.TemporaryDirectory() as repo:
            (Path(repo) / "public").mkdir()
            (Path(repo) / "public/passwd").symlink_to("/etc/passwd")
            report, files = self.files({}, repo)
            self.assertTrue(report.blocked)
            self.assertEqual(files, {})

    def test_page_text_cannot_change_the_report(self):
        with tempfile.TemporaryDirectory() as repo:
            report, _ = self.files(page('<img src="/a|b</td>`@team`.png" alt="">'), repo)
            text = summary(report)
            self.assertNotIn("</td>", text)
            self.assertNotIn("@team", text)


if __name__ == "__main__":
    unittest.main()
