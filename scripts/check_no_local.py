#!/usr/bin/env python3
"""Fail if anything that must stay out of the repository is staged for commit.

Run by the pre-commit hook in .githooks/ and by tests/test_local_guard.py.
Uses only the standard library so the hook works without the virtualenv.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import PurePosixPath

# Paths that must never be committed. Directory entries end with "/".
FORBIDDEN_DIRS = (
    "data/local/",
    "results/local/",
    # The web app, which is not part of this repository.
    "backend/",
    "frontend/",
    "database/",
    "ingestion/",
)
ALLOWED_ENV_FILES = {".env.example"}


def is_forbidden(path: str) -> bool:
    """Return True if a repo-relative path must not be committed."""
    posix = path.replace("\\", "/").removeprefix("./")
    if any(posix == d.rstrip("/") or posix.startswith(d) for d in FORBIDDEN_DIRS):
        return True
    name = PurePosixPath(posix).name
    if name in ALLOWED_ENV_FILES:
        return False
    return name == ".env" or name.startswith(".env.")


def forbidden_paths(paths: list[str]) -> list[str]:
    return [p for p in paths if p and is_forbidden(p)]


def staged_paths(repo_dir: str | None = None) -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [p for p in out.split("\0") if p]


def main() -> int:
    bad = forbidden_paths(staged_paths())
    if not bad:
        return 0
    print("Commit blocked: these staged files must stay out of the repository:", file=sys.stderr)
    for p in bad:
        print(f"  {p}", file=sys.stderr)
    print("Unstage them with: git restore --staged <path>", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
