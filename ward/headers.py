"""Are the website's security headers at least as strict as rules.toml?"""

import re
import tomllib
from pathlib import Path

from .findings import HEADERS, Finding

RULES = tomllib.loads(Path(__file__).with_name("rules.toml").read_text())
FIX = "Restore the header, or change ward/rules.toml if the looser value is on purpose."
# These don't fall back to default-src, so leaving one out allows everything.
NO_FALLBACK = ("base-uri", "form-action", "frame-ancestors")


def _policy_problems(policy):
    allowed, seen, problems = RULES["csp"], {}, []
    for part in policy.split(";"):
        words = part.split()
        if words:  # Browsers use the first copy of a repeated directive.
            seen.setdefault(words[0].lower(), [w if "'" not in w else w.lower() for w in words[1:]])
    for name in ("default-src", *NO_FALLBACK):
        if name not in seen:
            problems.append(f"Content-Security-Policy has no {name}")
    for name, sources in seen.items():
        if name in ("upgrade-insecure-requests", "block-all-mixed-content", "sandbox", "report-uri", "report-to",
                    "require-trusted-types-for", "trusted-types"):
            continue
        most = allowed.get(name, allowed["default-src"])
        extra = [s for s in sources if s not in most and s != "'none'"]
        if extra:
            problems.append(f"Content-Security-Policy {name} allows {' '.join(extra)}")
    return problems


def problems(headers):
    """headers: lower-case name -> value, with repeated headers joined by ', '."""
    found, rules = [], RULES["headers"]
    for name, want in rules["exact"].items():
        got = headers.get(name)
        if got is None:
            found.append(f"{name} is missing")
        elif got.strip().lower() != want.lower():
            found.append(f"{name} is {got!r} instead of {want!r}")
    got = headers.get("referrer-policy")
    if got is None or got.strip().lower() not in rules["referrer-policy"]:
        found.append(f"referrer-policy is {'missing' if got is None else repr(got)}")
    hsts = headers.get("strict-transport-security")
    if hsts is None:
        found.append("strict-transport-security is missing")
    else:
        parts = [p.strip().lower() for p in hsts.split(",")[0].split(";")]
        age = next((re.fullmatch(r'max-age="?(\d+)"?', p) for p in parts if p.startswith("max-age")), None)
        if not age or int(age[1]) < rules["hsts-min-age"] or "includesubdomains" not in parts:
            found.append(f"strict-transport-security is weaker than a year for every subdomain: {hsts!r}")
    policy = {}
    for part in headers.get("permissions-policy", "").split(","):
        name, _, value = part.partition("=")
        policy[name.strip().lower()] = value.strip()
    on = [name for name in rules["permissions-off"] if policy.get(name) != "()"]
    if on:
        found.append(f"permissions-policy no longer turns off {', '.join(on)}")
    csp = headers.get("content-security-policy")
    if csp is None:
        found.append("content-security-policy is missing")
    else:  # Every policy in the header applies, so one strict policy is enough.
        found += min((_policy_problems(p) for p in csp.split(",")), key=len)
    return found


def check_file(text, name):
    """Check a Cloudflare Pages _headers file before anything is served."""
    everywhere, found, pattern, first = {}, [], None, 0
    ours = {*RULES["headers"]["exact"], "referrer-policy", "strict-transport-security",
            "permissions-policy", "content-security-policy"}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if not raw[0].isspace():
            pattern = line
            first = first or (number if line == "/*" else 0)
            continue
        header = line.lstrip("! ").partition(":")[0].strip().lower()
        if header not in ours:
            continue
        if line.startswith("!") or pattern != "/*":
            found.append(Finding(HEADERS, f"{pattern} {'removes' if line.startswith('!') else 'changes'} {header}",
                                 "Set security headers once, under /*, so every page gets the same ones.", name, number))
            continue
        value = line.partition(":")[2].strip()
        everywhere[header] = f"{everywhere[header]}, {value}" if header in everywhere else value
    return found + [Finding(HEADERS, p, FIX, name, first) for p in problems(everywhere)]
