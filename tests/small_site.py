"""A small safe website, plus a server that treats it the way Cloudflare Pages does."""

import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HEADERS = """/*
  Strict-Transport-Security: max-age=31536000; includeSubDomains
  Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'
  X-Frame-Options: DENY
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()
  Cross-Origin-Opener-Policy: same-origin
"""
INDEX = """<!DOCTYPE html>
<html lang="en">
<head>
<title>Small site</title>
<link rel="icon" href="/icon.svg">
<link rel="stylesheet" href="/style.css">
</head>
<body>
<h1 id="top-of-page">Hello</h1>
<a href="/about">About</a> <a href="#top-of-page">Top</a> <a href="mailto:a@example.com">Mail</a>
<script src="/app.js"></script>
</body>
</html>
"""
WORKFLOW = """name: ward
on:
  push:
    branches: [main]
permissions: {}
jobs:
  hello:
    name: hello
    runs-on: ubuntu-latest
    steps:
      - run: echo hello
"""


def good():
    return {
        ".github/workflows/ward.yaml": WORKFLOW,
        "public/_headers": HEADERS,
        "public/index.html": INDEX,
        "public/about.html": '<!DOCTYPE html><title>About</title><link rel="icon" href="/icon.svg"><p><a href="/">Home</a>\n',
        "public/style.css": "body { color: black }\n",
        "public/app.js": "document.title = 'Small site';\n",
        "public/icon.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"/>\n',
    }


def commit(repo, files, message="change"):
    repo = Path(repo)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    if not (repo / ".git").exists():
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    for path, text in files.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", message], check=True)
    return subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml"}


@contextmanager
def serve(files, drop=()):
    """files: path -> bytes, as ward.site.load returns them. drop: headers the server forgets to send."""
    sent = [line.strip().partition(": ")[::2] for line in files.get("_headers", b"").decode().splitlines()
            if line.startswith(" ")]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.partition("?")[0].lstrip("/")
            for name in (path, path + ".html", path + "index.html"):
                if name in files and name != "_headers":
                    break
            else:
                return self.send_error(404)
            self.send_response(200)
            for key, value in sent:
                if key.lower() not in drop:
                    self.send_header(key, value)
            self.send_header("Content-Type", TYPES.get(Path(name).suffix, "application/octet-stream"))
            self.end_headers()
            self.wfile.write(files[name])

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
