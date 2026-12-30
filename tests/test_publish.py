"""Moving the live branch, and putting the last good version back."""

import argparse
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.small_site import commit, good
from ward.__main__ import publish
from ward.findings import HEALTH, Finding
from ward.github import GitHub


class FakeGitHub(GitHub):
    def __init__(self, live, status="ahead", main=None):
        super().__init__("a/b", token="t", api="http://127.0.0.1:1")
        self.tips, self.status, self.moves = {"live": live, "main": main}, status, []
        self.refuse = set()

    def call(self, method, path, body=None):
        assert method == "GET" and path.startswith("/compare/")
        return {"status": self.status}

    def tip(self, branch):
        return self.tips[branch]

    def move(self, branch, sha):
        if sha in self.refuse:
            raise RuntimeError("GitHub refused")
        self.tips[branch] = sha
        self.moves.append(sha)


def fine(report, *_):
    return []


def broken(report, *_):
    report.add(Finding(HEALTH, "The page didn't open"))
    return []


class Publish(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.old = commit(folder.name, good())
        self.new = commit(folder.name, {"public/app.js": "// new\n"})
        self.args = argparse.Namespace(repo=Path(folder.name), github="a/b", sha=self.new, directory="public",
                                       project="small", live="live", main="main")
        out = Path(folder.name) / "summary"
        patch = mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(out)})
        patch.start()
        self.addCleanup(patch.stop)
        self.out = out

    def run_publish(self, github, served, wait=lambda *_: {}):
        return publish(self.args, github, served, wait)

    def test_goes_live(self):
        github = FakeGitHub(self.old)
        self.assertFalse(self.run_publish(github, fine))
        self.assertEqual(github.moves, [self.new])
        self.assertIn("Live", self.out.read_text())

    def test_first_publish(self):
        github = FakeGitHub(None)
        self.assertFalse(self.run_publish(github, fine))
        self.assertEqual(github.moves, [self.new])

    def test_bad_version_is_taken_back(self):
        github = FakeGitHub(self.old)
        self.assertTrue(self.run_publish(github, broken))
        self.assertEqual(github.moves, [self.new, self.old])
        self.assertIn(f"back on the version from commit `{self.old[:7]}`", self.out.read_text())

    def test_says_so_when_the_old_version_does_not_come_back(self):
        self.assertTrue(self.run_publish(FakeGitHub(self.old), broken, lambda *_: "still wrong"))
        self.assertIn("needs fixing now", self.out.read_text())

    def test_says_so_when_github_refuses_to_go_back(self):
        github = FakeGitHub(self.old)
        github.put_back = mock.Mock(side_effect=RuntimeError("refused"))
        self.assertTrue(self.run_publish(github, broken))
        self.assertIn("needs fixing now", self.out.read_text())

    def test_goes_back_with_a_new_commit_when_workflow_files_changed(self):
        github, sent = FakeGitHub(self.new), []
        github.refuse = {self.old}
        answers = {f"/git/commits/{self.old}": {"tree": {"sha": "old-tree"}},
                   f"/git/commits/{self.new}": {"tree": {"sha": "new-tree"}},
                   "/git/trees/old-tree": {"tree": [{"path": "public", "sha": "old-public"}]},
                   "/git/trees": {"sha": "mixed-tree"}, "/git/commits": {"sha": "undo"}}

        def call(method, path, body=None):
            sent.append(body)
            return answers[path]

        github.call = call
        self.assertEqual(github.put_back("live", self.old, self.new, "public"), "undo")
        self.assertEqual(github.tips["live"], "undo")
        self.assertIn({"base_tree": "new-tree", "tree": [
            {"path": "public", "mode": "040000", "type": "tree", "sha": "old-public"}]}, sent)

    def test_first_publish_that_fails_has_nothing_to_put_back(self):
        github = FakeGitHub(None)
        self.assertTrue(self.run_publish(github, broken))
        self.assertEqual(github.moves, [self.new])

    def test_rerun_of_an_old_push_never_goes_back(self):
        github = FakeGitHub(self.old, status="behind")
        self.assertFalse(self.run_publish(github, fine))
        self.assertEqual(github.moves, [])

    def test_rewritten_main_publishes_only_its_newest_commit(self):
        github = FakeGitHub(self.old, status="diverged", main="someone-else")
        self.run_publish(github, fine)
        self.assertEqual(github.moves, [])
        github = FakeGitHub(self.old, status="diverged", main=self.new)
        self.run_publish(github, fine)
        self.assertEqual(github.moves, [self.new])


class Preview(unittest.TestCase):
    def find(self, *runs):
        github = GitHub("a/b", token="t", api="http://127.0.0.1:1")
        with mock.patch.object(github, "call", return_value={"check_runs": list(runs)}):
            return github.preview("abc", "small", seconds=0)

    def run_of(self, slug, link, conclusion="success"):
        return {"app": {"slug": slug}, "status": "completed", "conclusion": conclusion,
                "details_url": "https://dash.cloudflare.com/x/pages/view/small/1", "output": {"summary": f"<a href='{link}'>"}}

    def test_finds_cloudflares_address(self):
        run = self.run_of("cloudflare-workers-and-pages", "https://6d3bf20a.small.pages.dev")
        self.assertEqual(self.find(run), "https://6d3bf20a.small.pages.dev")

    def test_ignores_other_apps_and_projects(self):
        with self.assertRaisesRegex(RuntimeError, "didn't publish a preview"):
            self.find(self.run_of("github-actions", "https://6d3bf20a.small.pages.dev"),
                      self.run_of("cloudflare-workers-and-pages", "https://6d3bf20a.other.pages.dev"))

    def test_failed_build(self):
        with self.assertRaisesRegex(RuntimeError, "couldn't build"):
            self.find(self.run_of("cloudflare-workers-and-pages", "", "failure"))


if __name__ == "__main__":
    unittest.main()
