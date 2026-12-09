"""The repository is public: committed Markdown must not carry local machine paths (they expose usernames and tooling)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".git", "node_modules", "dist", ".venv", "venv", "__pycache__", ".pytest_cache"}
LOCAL_PATH = re.compile(
    r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s`]+"  # Windows profile: C:\Users\<name>
    r"|/Users/[A-Za-z0-9._-]+/"              # macOS home
    r"|/home/[A-Za-z0-9._-]+/"               # Linux home
    r"|[\\/]\.gemini[\\/]"                   # agent scratch folders
)


def _markdown_files():
    for p in ROOT.rglob("*.md"):
        if not SKIP_DIRS.intersection(p.relative_to(ROOT).parts):
            yield p


def test_markdown_has_no_local_machine_paths():
    hits = []
    for p in _markdown_files():
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if LOCAL_PATH.search(line):
                hits.append(f"{p.relative_to(ROOT)}:{n}: {line.strip()[:120]}")
    assert not hits, "Local machine paths in committed Markdown:\n" + "\n".join(hits)


def test_the_pattern_catches_the_forms_it_is_meant_to():
    for bad in (r"C:\Users\someone\AppData\Local\Temp\x", "c:/Users/someone/x", "/Users/someone/project", "/home/someone/x",
                r"X:\work\.gemini\antigravity\brain"):
        assert LOCAL_PATH.search(bad), bad
    for ok in ("/api/users", "https://github.com/Subodh-17/repo", "frontend/src/pages/Users.tsx", "/home page"):
        assert not LOCAL_PATH.search(ok), ok
