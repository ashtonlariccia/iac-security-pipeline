"""Outside scanners. Each one ignores settings from the website's repo, so a push can't switch it off."""

import json
import subprocess
from pathlib import Path

from .findings import SECRETS, WORKFLOWS, Finding

# Replaced secrets that are still in the git history, one fingerprint a line.
KNOWN = Path(__file__).with_name("known-secrets.txt")


def _run(command, cwd, good):
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=600)
    if done.returncode not in good:
        raise RuntimeError(f"{command[0]} failed ({done.returncode}): {done.stderr.strip()[-500:]}")
    return done.stdout


def secrets(repo, sha):
    scan = json.loads(_run(
        ["betterleaks", "git", ".", "--revision", sha, "--include", "merges", "--redact", "--silent",
         "--no-allow-signatures", "--ignore-file", str(KNOWN), "--exit-code", "0", "--platform", "none", "-o", "-"],
        repo, {0}))
    if scan["scan"]["state"] != "complete":
        raise RuntimeError(f"the secret scan stopped early: {scan['scan']['state']}")
    found = []
    for leak in scan["findings"] or []:
        place, commit = leak.get("location", {}), leak["attributes"].get("git.sha", "")[:7]
        found.append(Finding(
            SECRETS, f"{leak['description']} (added in commit {commit}, fingerprint {leak['match']['fingerprint']})",
            "Replace the secret where it was issued, because it is already on GitHub. Then remove it, and add its "
            "fingerprint to ward/known-secrets.txt.", place.get("path", ""), place.get("start_line", 0)))
    return found


def workflows(repo):
    """None when the repo has no workflows."""
    files = sorted(p for p in (repo / ".github").rglob("*") if p.suffix in (".yml", ".yaml") and p.is_file())
    if not any(p.parent.name == "workflows" for p in files):
        return None
    out = _run(["zizmor", "--offline", "--no-config", "--no-ignores", "--strict-collection", "--collect", "all", "--pedantic",
                "--no-exit-codes", "--quiet", "--format", "json-v1", "."], repo, {0})
    found = []
    for item in json.loads(out):
        level = item["determinations"]["severity"]
        # The pedantic checks also catch write-all permissions, but their minor findings are only about style.
        if level not in ("High", "Medium") and item["determinations"]["persona"] != "Regular":
            continue
        spot = next((l for l in item["locations"] if l["symbolic"].get("kind") == "Primary"), item["locations"][0])
        found.append(Finding(WORKFLOWS, f"{item['desc']} ({item['ident']}, {level.lower()} severity)",
                             f"See {item['url']}", spot["symbolic"]["key"]["Local"]["verbatim_path"].removeprefix("./"),
                             spot["concrete"]["location"]["start_point"]["row"] + 1, level in ("High", "Medium")))
    return found
