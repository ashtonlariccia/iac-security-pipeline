"""The website's files exactly as committed, and the addresses they are served at."""

import subprocess

# Cloudflare reads these instead of serving them.
NOT_SERVED = {"_headers", "_redirects", "_routes.json"}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def load(repo, ref, directory):
    """path -> bytes for every file in the site directory at that commit."""
    files, prefix = {}, directory.strip("/") + "/"
    for entry in git(repo, "ls-tree", "-r", "-z", ref, "--", prefix).decode().split("\0"):
        if not entry:
            continue
        mode, _, blob = entry.partition("\t")[0].split()
        path = entry.partition("\t")[2]
        if mode not in ("100644", "100755"):
            raise RuntimeError(f"{path} is a link or submodule, so ward can't tell what would be published")
        files[path.removeprefix(prefix)] = git(repo, "cat-file", "blob", blob)
    if "index.html" not in files:
        raise RuntimeError(f"there is no {prefix}index.html at {ref}")
    return files


def served(files):
    """path -> bytes for the files visitors can open."""
    return {p: data for p, data in files.items() if p not in NOT_SERVED}


def address(path):
    """Cloudflare Pages drops index.html and .html from addresses."""
    if path == "index.html" or path.endswith("/index.html"):
        return "/" + path.removesuffix("index.html")
    return "/" + path.removesuffix(".html")
