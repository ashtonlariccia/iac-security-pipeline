"""Read the pages, styles and drawings for outside content and broken links."""

import re
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from .findings import CONTENT, HEALTH, Finding
from .site import address, served

LOADS = {"script": ("src",), "img": ("src", "srcset"), "source": ("src", "srcset"), "iframe": ("src",),
         "embed": ("src",), "object": ("data",), "video": ("src", "poster"), "audio": ("src",),
         "track": ("src",), "input": ("src",), "use": ("href", "xlink:href"), "image": ("href", "xlink:href"),
         "form": ("action",)}
LOADING_RELS = {"stylesheet", "icon", "apple-touch-icon", "mask-icon", "preload", "modulepreload",
                "prefetch", "manifest", "preconnect", "dns-prefetch"}
DATA_SCRIPTS = {"application/ld+json", "application/json", "text/plain"}
CSS_URL = re.compile(r"""url\(\s*["']?([^"')]+)["']?\s*\)|@import\s+["']([^"']+)["']""", re.I)
OWN_COPY = "Keep a copy in the website and load that instead."


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids, self.loads, self.links, self.inline = set(), [], [], []

    def handle_starttag(self, tag, attrs):
        line, given = self.getpos()[0], {k: v or "" for k, v in attrs}
        self.ids.update(v for k, v in given.items() if k in ("id", "name") and v)
        for name, value in given.items():
            if name.startswith("on") and len(name) > 2:
                self.inline.append((line, f"<{tag}> runs script from its {name} attribute",
                                    "Move the code into a .js file."))
            elif name == "style":
                self.inline.append((line, f"<{tag}> has a style attribute", "Move the style into a .css file."))
            if re.match(r"(javascript|vbscript)\s*:", re.sub(r"[\x00-\x20]", "", value), re.I):
                self.inline.append((line, f"<{tag}> runs script from its {name} link", "Move the code into a .js file."))
        if tag == "script" and "src" not in given and given.get("type", "").lower() not in DATA_SCRIPTS:
            self.inline.append((line, "Script is written inside the page", "Move the code into a .js file."))
        if tag == "style":
            self.inline.append((line, "Style is written inside the page", "Move the style into a .css file."))
        if tag == "base":
            self.inline.append((line, "<base> changes where every link points", "Remove <base>."))
        if tag == "iframe" and "srcdoc" in given:
            self.inline.append((line, "<iframe> has a page written inside it", "Remove srcdoc."))
        if tag == "meta" and given.get("http-equiv", "").lower() == "refresh":
            self.inline.append((line, "Page sends visitors to another address by itself", "Remove the refresh."))
        for name in LOADS.get(tag, ()):
            if given.get(name):
                urls = ([u.split()[0] for u in given[name].split(",") if u.split()]
                        if name == "srcset" else [given[name]])
                self.loads += [(line, u.strip()) for u in urls]
        if tag == "link" and given.get("href"):
            loading = LOADING_RELS & set(given.get("rel", "").lower().split())
            (self.loads if loading else self.links).append((line, given["href"].strip()))
        if tag in ("a", "area") and given.get("href"):
            self.links.append((line, given["href"].strip()))

    handle_startendtag = handle_starttag


def _outside(url, host):
    parts = urlsplit(url)
    return bool(parts.netloc) and parts.netloc.lower() != host


def _target(url, page):
    parts = urlsplit(urljoin("https://site" + address(page), url))
    return unquote(parts.path), unquote(parts.fragment)


def _answers(url):
    """False only when the other site clearly says the page is gone."""
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (link check)"})
    try:
        urllib.request.urlopen(request, timeout=10).close()
    except urllib.error.HTTPError as error:
        return error.code not in (404, 410)
    except (OSError, ValueError):
        return False
    return True


def check(files, host, name=lambda path: path, answers=_answers):
    found, pages = [], {}
    here = served(files)
    addresses = {address(p) for p in here} | {"/" + p for p in here}
    for path, data in here.items():
        if path.endswith((".html", ".svg")):
            page = pages[path] = _Page()
            page.feed(data.decode("utf-8", "replace"))
            page.close()
    ids = {address(p): page.ids for p, page in pages.items()} | {"/" + p: page.ids for p, page in pages.items()}

    def loaded(path, line, url):
        if urlsplit(url).scheme in ("data", "blob", "javascript") or url.startswith("#"):
            return
        if _outside(url, host):
            found.append(Finding(CONTENT, f"Loads {url} from another site", OWN_COPY, name(path), line))
        elif _target(url, path)[0] not in addresses:
            found.append(Finding(HEALTH, f"{url} isn't in the website", "Add the file or correct the link.",
                                 name(path), line))

    elsewhere = {}
    for path, page in pages.items():
        found += [Finding(CONTENT, message, fix, name(path), line) for line, message, fix in page.inline]
        for line, url in page.loads:
            loaded(path, line, url)
        for line, url in page.links:
            if urlsplit(url).scheme not in ("", "http", "https"):
                continue
            if _outside(url, host):
                elsewhere.setdefault(url, (path, line))
                continue
            target, fragment = _target(url, path)
            if target not in addresses:
                found.append(Finding(HEALTH, f"Link to {url} goes nowhere", "Add the page or correct the link.",
                                     name(path), line))
            elif fragment and target in ids and fragment not in ids[target] and fragment != "top":
                found.append(Finding(HEALTH, f"Link to {url} points at a missing part of the page",
                                     "Correct the part after #.", name(path), line))
    for path, data in here.items():
        if path.endswith(".css"):
            text = data.decode("utf-8", "replace")
            for match in CSS_URL.finditer(re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m[0]), text, flags=re.S)):
                loaded(path, text.count("\n", 0, match.start()) + 1, (match[1] or match[2]).strip())
    for url, (path, line) in elsewhere.items():
        if not answers(urljoin("https://site/", url)):
            found.append(Finding(HEALTH, f"Link to {url} didn't answer", "Check that it still works.",
                                 name(path), line, blocks=False))
    return found
