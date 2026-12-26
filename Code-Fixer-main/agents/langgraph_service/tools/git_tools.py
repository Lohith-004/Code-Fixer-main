"""
Git utilities: clone a repo into a temp directory and walk its code files.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path


IGNORED_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "env",
    "dist", "build", ".next", ".nuxt", "coverage", ".pytest_cache",
    ".mypy_cache", ".tox", "bower_components", "vendor", "target",
    "out", ".idea", ".vscode", "eggs", ".eggs",
}

BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp", ".bmp",
    ".pdf", ".zip", ".tar", ".gz", ".rar", ".7z",
    ".mp4", ".mp3", ".wav", ".avi", ".mov",
    ".ttf", ".woff", ".woff2", ".eot",
    ".pyc", ".pyo", ".class", ".jar",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".dat",
    ".map",
}

LANGUAGE_MAP = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript",
    ".java": "java", ".c": "c", ".cpp": "cpp", ".h": "c",
    ".cs": "csharp", ".go": "go", ".rb": "ruby", ".php": "php",
    ".swift": "swift", ".kt": "kotlin", ".rs": "rust",
    ".scala": "scala", ".html": "html", ".css": "css",
    ".scss": "scss", ".sass": "sass", ".less": "less",
    ".json": "json", ".yaml": "yaml", ".yml": "yaml",
    ".toml": "toml", ".sh": "bash", ".sql": "sql",
    ".graphql": "graphql", ".vue": "vue", ".svelte": "svelte",
    ".r": "r", ".lua": "lua", ".xml": "xml",
}

MAX_FILE_BYTES = 150_000   # 150 KB per file
MAX_FILES = 500


def clone_repo(repo_url: str, timeout: int = 120) -> str:
    """Clone a repo (shallow) into a temp dir. Returns the temp dir path."""
    tmp_dir = tempfile.mkdtemp(prefix="autobugfix_lg_")
    result = subprocess.run(
        ["git", "clone", "--depth=1", "--quiet", repo_url, tmp_dir],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if result.returncode != 0:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise RuntimeError(f"git clone failed: {result.stderr.strip()}")
    return tmp_dir


def walk_files(repo_dir: str) -> list[dict]:
    """Walk a cloned repo and return code file dicts."""
    files: list[dict] = []
    root_path = Path(repo_dir)

    for dirpath, dirnames, filenames in os.walk(repo_dir):
        dirnames[:] = [
            d for d in dirnames
            if d not in IGNORED_DIRS and not d.startswith(".")
        ]

        for filename in filenames:
            full_path = Path(dirpath) / filename
            ext = full_path.suffix.lower()
            name_lower = filename.lower()

            if ext in BINARY_EXTENSIONS:
                continue
            if name_lower.endswith(".min.js") or name_lower.endswith(".min.css"):
                continue

            try:
                size = full_path.stat().st_size
                if size > MAX_FILE_BYTES or size == 0:
                    continue

                content = full_path.read_text(encoding="utf-8", errors="replace")
                line_count = content.count("\n") + 1
                rel_path = str(full_path.relative_to(root_path))
                language = LANGUAGE_MAP.get(ext, "text")

                files.append({
                    "filePath": rel_path,
                    "content": content,
                    "language": language,
                    "sizeBytes": size,
                    "lineCount": line_count,
                })

                if len(files) >= MAX_FILES:
                    return files

            except (OSError, PermissionError):
                continue

    return files


def cleanup_repo(repo_dir: str) -> None:
    """Remove cloned repo directory."""
    shutil.rmtree(repo_dir, ignore_errors=True)
