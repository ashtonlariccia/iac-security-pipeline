"""The few GitHub calls ward makes."""

import json
import os
import re
import time
import urllib.error
import urllib.request


class GitHub:
    def __init__(self, repo, token=None, api=None):
        self.base = f"{api or os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{repo}"
        self.token = token or os.environ["GITHUB_TOKEN"]

    def call(self, method, path, body=None):
        request = urllib.request.Request(
            self.base + path, method=method, data=json.dumps(body).encode() if body else None,
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ward"})
        try:
            with urllib.request.urlopen(request, timeout=30) as reply:
                return json.load(reply)
        except urllib.error.HTTPError as error:
            if method == "GET" and error.code == 404:
                return None
            detail = error.read().decode("utf-8", "replace")[:500]
            raise RuntimeError(f"GitHub refused {method} {path}: {error.code} {detail}") from None

    def tip(self, branch):
        ref = self.call("GET", f"/git/ref/heads/{branch}")
        return ref and ref["object"]["sha"]

    def move(self, branch, sha):
        """Point the branch at sha, creating it if it isn't there."""
        if self.tip(branch):
            self.call("PATCH", f"/git/refs/heads/{branch}", {"sha": sha, "force": True})
        else:
            self.call("POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": sha})

    def put_back(self, branch, before, sha, directory):
        """Take the branch from sha back to the website as it was at before. Returns the commit it is on."""
        try:
            self.move(branch, before)
            return before
        except RuntimeError:
            # GitHub doesn't let a workflow go back to a commit with different workflow files.
            # A new commit that restores only the website's folder does the same job.
            old = self.call("GET", f"/git/commits/{before}")["tree"]["sha"]
            for part in directory.split("/"):
                old = next(e["sha"] for e in self.call("GET", f"/git/trees/{old}")["tree"] if e["path"] == part)
            now = self.call("GET", f"/git/commits/{sha}")["tree"]["sha"]
            tree = self.call("POST", "/git/trees", {"base_tree": now, "tree": [
                {"path": directory, "mode": "040000", "type": "tree", "sha": old}]})["sha"]
            undo = self.call("POST", "/git/commits", {"message": f"Put the website back as it was in {before[:7]}",
                                                      "tree": tree, "parents": [sha]})["sha"]
            self.move(branch, undo)
            return undo

    def goes_forward(self, live, sha, main):
        """False when live already has this commit's work, as in a re-run of an old push."""
        status = (self.call("GET", f"/compare/{live}...{sha}") or {}).get("status")
        # After history on main is rewritten the two part ways, and the newest main wins.
        return status == "ahead" or (status == "diverged" and self.tip(main) == sha)

    def preview(self, sha, project, seconds=180, pause=5):
        """The address Cloudflare gave this exact commit."""
        end = time.monotonic() + seconds
        pattern = re.compile(rf"https://[0-9a-f]{{8}}\.{re.escape(project)}\.pages\.dev")
        while True:
            runs = (self.call("GET", f"/commits/{sha}/check-runs?per_page=100") or {}).get("check_runs", [])
            for run in runs:
                if run["app"]["slug"] != "cloudflare-workers-and-pages":
                    continue
                link = pattern.search(run["output"].get("summary") or "")
                if run["conclusion"] == "success" and link:
                    return link[0]
                if run["status"] == "completed" and run["conclusion"] != "success" and project in (run["details_url"] or ""):
                    raise RuntimeError(f"Cloudflare couldn't build the preview: {run['details_url']}")
            if time.monotonic() >= end:
                raise RuntimeError(f"Cloudflare didn't publish a preview of {project} within {seconds} seconds")
            time.sleep(pause)
