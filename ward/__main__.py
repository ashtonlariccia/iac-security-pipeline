"""python -m ward check | publish"""

import argparse
import sys
from pathlib import Path

from . import browser, headers, pages, scanners, site
from .findings import (CONTENT, HEADERS, HEALTH, SECRETS, WORKFLOWS, Finding, Report, _command, annotate, summary,
                       write_summary)
from .github import GitHub


def _guard(report, check, run):
    """A check that breaks counts as a failure, never as a pass."""
    try:
        report.add(*run())
    except Exception as error:
        report.add(Finding(check, f"This check couldn't finish: {error}", "Run it again. If it keeps failing, fix ward."))


def check_files(report, repo, sha, directory, host, answers=pages._answers):
    name = lambda path: f"{directory}/{path}"
    _guard(report, SECRETS, lambda: scanners.secrets(repo, sha))

    def workflows():
        found = scanners.workflows(repo)
        if found is None:
            report.not_applicable.add(WORKFLOWS)
        return found or []

    _guard(report, WORKFLOWS, workflows)
    files = {}

    def load():
        files.update(site.load(repo, sha, directory))
        return []

    _guard(report, HEALTH, load)
    if files:
        _guard(report, HEADERS, lambda: headers.check_file(files.get("_headers", b"").decode(), name("_headers")))
        _guard(report, CONTENT, lambda: pages.check(files, host, name, answers))
    else:
        for check in (HEADERS, CONTENT):
            report.add(Finding(check, "This check couldn't run without the website's files"))
    return files


def check_served(report, base, files, directory, seconds=120):
    if seconds == 180:
        report.add(Finding(HEALTH, "TEMP forced failure"))
    name = lambda path: f"{directory}/{path}"

    def run():
        sent = browser.wait_for(base, files, seconds)
        if isinstance(sent, str):
            return [Finding(HEALTH, sent, "Look at the deployment in Cloudflare.")]
        report.add(*browser.check_headers(sent, name))
        return browser.visit(base, files, name)

    _guard(report, HEALTH, run)


def check(args):
    report = Report()
    files = check_files(report, args.repo, args.sha, args.directory, f"{args.project}.pages.dev")
    if not report.blocked:
        def preview():
            base = GitHub(args.github).preview(args.sha, args.project)
            print(f"Preview: {base}")
            report.preview_ran = True
            check_served(report, base, files, args.directory)
            return []
        _guard(report, HEALTH, preview)
    annotate(report.findings)
    write_summary(summary(report))
    return report.blocked


def publish(args, github=None, served=check_served, wait=browser.wait_for):
    github = github or GitHub(args.github)
    base = f"https://{args.project}.pages.dev"
    before = github.tip(args.live)
    if before and before != args.sha and not github.goes_forward(before, args.sha, args.main):
        write_summary("## ➖ Not published\n\nThe live site already has this version or a newer one.\n")
        return False
    github.move(args.live, args.sha)
    report = Report()
    _guard(report, HEALTH, lambda: served(report, base, site.load(args.repo, args.sha, args.directory),
                                          args.directory, 180) or [])
    if not report.blocked:
        write_summary(f"## 🚀 Live\n\n[{args.project}.pages.dev]({base}) is serving commit `{args.sha[:7]}`, "
                      "with every security header in place.\n")
        return False
    annotate(report.findings)
    text = "## ⏪ Published, then taken back\n\nThe live site failed its check"
    if not before or before == args.sha:
        text += ", and there is no earlier version to put back. **It needs fixing now.**\n"
    else:
        was = f"the version from commit `{before[:7]}`"
        try:
            github.put_back(args.live, before, args.sha, args.directory)
            problem = wait(base, site.load(args.repo, before, args.directory), 180)
        except Exception as error:
            problem = f"it couldn't be moved ({error})"
        if isinstance(problem, str):
            print(f"::error::The last good version isn't back: {_command(problem)}")
            text += f". ward tried to put back {was}, but that didn't work. **The live site needs fixing now.**\n"
        else:
            text += f". It is back on {was}.\n"
    write_summary(text + "\n" + summary(report).split("\n", 1)[1])
    return True


def main():
    parser = argparse.ArgumentParser(prog="ward")
    parser.add_argument("command", choices=("check", "publish"))
    parser.add_argument("--repo", type=Path, required=True, help="folder with the website's checkout")
    parser.add_argument("--github", required=True, help="owner/name of the website's repo")
    parser.add_argument("--sha", required=True)
    parser.add_argument("--directory", default="public")
    parser.add_argument("--project", required=True, help="Cloudflare Pages project")
    parser.add_argument("--live", default="live", help="branch Cloudflare publishes")
    parser.add_argument("--main", default="main", help="branch you push to")
    args = parser.parse_args()
    args.directory = args.directory.strip("/")
    sys.exit(1 if {"check": check, "publish": publish}[args.command](args) else 0)


if __name__ == "__main__":
    main()
