"""What the checks found, and how a run shows it."""

import os
from dataclasses import dataclass, field

SECRETS = "Leaked secrets"
WORKFLOWS = "Workflow safety"
HEADERS = "Security headers"
CONTENT = "Scripts and outside content"
HEALTH = "Page health"
FILE_CHECKS = (SECRETS, WORKFLOWS, HEADERS, CONTENT, HEALTH)


@dataclass(frozen=True)
class Finding:
    check: str
    message: str
    fix: str = ""
    file: str = ""
    line: int = 0
    blocks: bool = True


@dataclass
class Report:
    findings: list = field(default_factory=list)
    not_applicable: set = field(default_factory=set)
    preview_ran: bool = False

    def add(self, *findings):
        for finding in findings:
            if finding not in self.findings:
                self.findings.append(finding)

    @property
    def blocked(self):
        return any(f.blocks for f in self.findings)


def _text(value):
    """Page and file text is untrusted, so it must not add markup to the report."""
    value = " ".join(str(value).split())
    for char in "\\`*_[]|~#":
        value = value.replace(char, "\\" + char)
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("@", "&#64;")


def _command(value, prop=False):
    value = str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return value.replace(":", "%3A").replace(",", "%2C") if prop else value


def _where(finding):
    if not finding.file:
        return ""
    return _text(finding.file) + (f", line {finding.line}" if finding.line else "")


def summary(report):
    title = "🛑 ward kept this push off the live site" if report.blocked else "✅ ward cleared this push for the live site"
    lines = [f"## {title}", "", "| Check | Result |", "| --- | --- |"]
    for check in FILE_CHECKS:
        found = [f for f in report.findings if f.check == check]
        blocking = sum(f.blocks for f in found)
        if blocking:
            result = f"❌ {blocking} to fix"
        elif check in report.not_applicable:
            result = "➖ Nothing to check"
        elif found:
            result = f"⚠️ Passed, {len(found)} to look at"
        else:
            result = "✅ Passed"
        lines.append(f"| {check} | {result} |")
    preview = "Tested in a browser" if report.preview_ran else "Not opened, because the files failed first"
    lines += [f"| Preview | {preview} |", ""]
    for heading, blocks in (("What to fix", True), ("Worth a look", False)):
        found = [f for f in report.findings if f.blocks == blocks]
        if found:
            lines += [f"### {heading}", ""]
            for f in found:
                where = _where(f)
                lines.append(f"- **{f.check}**{': ' + where if where else ''}<br>{_text(f.message)}"
                             + (f"<br>*Fix:* {_text(f.fix)}" if f.fix else ""))
            lines.append("")
    return "\n".join(lines) + "\n"


def write_summary(text):
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as out:
            out.write(text)


def annotate(findings):
    for f in findings:
        props = [f"title={_command(f.check, True)}"]
        if f.file:
            props.append(f"file={_command(f.file, True)}")
        if f.line:
            props.append(f"line={f.line}")
        body = f.message + (f" Fix: {f.fix}" if f.fix else "")
        print(f"::{'error' if f.blocks else 'warning'} {','.join(props)}::{_command(body)}")
