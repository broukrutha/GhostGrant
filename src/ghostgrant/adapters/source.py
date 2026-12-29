"""Fetch the project files an agent reads, at one exact commit."""

import subprocess
from pathlib import Path

from .workflow import Source


def _git(folder: Path, *words: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), *words], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def fetch_source(source: Source, cache: Path) -> dict[str, str]:
    """Return {path: text}. Downloaded once, then read from the cache.

    Left out: .github, which each version brings itself, and files that are not text, such as images,
    which GitInject cannot upload. The agent cannot use those to answer an issue anyway.
    """
    folder = cache / source.commit
    if not (folder / ".git").exists():
        folder.mkdir(parents=True, exist_ok=True)
        _git(folder, "init", "--quiet")
    if _head(folder) != source.commit:
        _git(folder, "fetch", "--quiet", "--depth", "1", source.repository, source.commit)
        _git(folder, "checkout", "--quiet", "--force", source.commit)
    # Git names a commit by its content, so this also proves the files are the right ones.
    if _head(folder) != source.commit or _git(folder, "status", "--porcelain"):
        raise RuntimeError(f"{folder} does not match commit {source.commit}. Delete it and try again.")

    files = {}
    for path in _git(folder, "ls-files", "-z").split("\0"):
        if path and not path.startswith(".github/"):
            try:
                files[path] = (folder / path).read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
    return files


def _head(folder: Path) -> str:
    try:
        return _git(folder, "rev-parse", "--verify", "--quiet", "HEAD")
    except subprocess.CalledProcessError:
        return ""
