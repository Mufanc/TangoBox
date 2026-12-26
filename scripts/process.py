"""Run build tools with explicit arguments and propagate failures."""

import subprocess
from pathlib import Path


class TangoBoxError(Exception):
    """An actionable problem with the workspace or a build input."""


def run(*args: str | Path, cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    subprocess.run(args, cwd=cwd, env=env, check=True)


def output(*args: str | Path, cwd: Path | None = None) -> str:
    return subprocess.check_output(args, cwd=cwd, text=True).strip()
