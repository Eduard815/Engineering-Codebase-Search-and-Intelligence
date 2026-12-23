"""A throwaway git repository for tests that need real history."""

import subprocess
from pathlib import Path
from textwrap import dedent


class GitRepo:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._git("init", "--quiet", "--initial-branch=main")

    def _git(self, *args: str) -> str:
        result = subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test Author",
                "-c",
                "user.email=test@example.com",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.autocrlf=false",
                *args,
            ],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(dedent(text).lstrip("\n"), encoding="utf-8", newline="\n")

    def delete(self, path: str) -> None:
        (self.root / path).unlink()

    def move(self, source: str, destination: str) -> None:
        self._git("mv", source, destination)

    def commit(self, message: str) -> str:
        """Commit everything; returns the new commit's sha."""
        self._git("add", "-A")
        self._git("commit", "--quiet", "--allow-empty", "-m", message)
        return self._git("rev-parse", "HEAD")
