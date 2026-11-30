"""The guard that keeps the local-only data folders, the web app and .env out of commits."""
import shutil
import subprocess
from pathlib import Path

import pytest

import check_no_local as guard

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    "path",
    [
        "data/local/questions/q1.json",
        "data/local/anything.txt",
        "results/local/compare_set.md",
        ".env",
        ".env.local",
        "sub/.env",
        "database/seeds/specimen_paper_2019.py",
        "database/seeds/mock_cp1_data.py",
        "backend/app/main.py",
        "frontend/package.json",
        "ingestion/pipeline.py",
    ],
)
def test_local_paths_are_forbidden(path):
    assert guard.is_forbidden(path)


@pytest.mark.parametrize(
    "path",
    [".env.example", "data/public/questions/pub-101.json", "marker/mark.py", "README.md", "docs/environment.md"],
)
def test_public_paths_are_allowed(path):
    assert not guard.is_forbidden(path)


def test_gitignore_covers_local_data_and_env():
    lines = (REPO_ROOT / ".gitignore").read_text().splitlines()
    assert "data/local/" in lines
    assert ".env" in lines


def test_env_example_holds_no_values():
    for line in (REPO_ROOT / ".env.example").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, value = line.partition("=")
            assert value == "", f"{name} has a value in .env.example"


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_guard_blocks_a_staged_local_file_in_a_real_repo(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "data" / "local").mkdir(parents=True)
    (tmp_path / "data" / "local" / "paper.txt").write_text("secret")
    (tmp_path / ".env").write_text("KEY=1")
    (tmp_path / "ok.txt").write_text("fine")
    git("add", "-f", "data/local/paper.txt", ".env", "ok.txt")

    staged = guard.staged_paths(str(tmp_path))
    assert sorted(guard.forbidden_paths(staged)) == [".env", "data/local/paper.txt"]

    script = REPO_ROOT / "scripts" / "check_no_local.py"
    blocked = subprocess.run(["python3", str(script)], cwd=tmp_path, capture_output=True, text=True)
    assert blocked.returncode == 1 and "data/local/paper.txt" in blocked.stderr

    git("rm", "--cached", "-q", "data/local/paper.txt", ".env")
    assert subprocess.run(["python3", str(script)], cwd=tmp_path, capture_output=True).returncode == 0
