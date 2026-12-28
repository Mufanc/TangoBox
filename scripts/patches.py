"""Apply the patch series in each mirrored Git project directory."""

import subprocess
from pathlib import Path

from .config import ROOT
from .process import TangoBoxError


def apply(src: Path, directory: str = "patches") -> None:
    base = ROOT / directory
    projects: dict[Path, list[Path]] = {}

    for patch in sorted(base.rglob("*.patch")):
        project = src / patch.parent.relative_to(base)
        projects.setdefault(project, []).append(patch)

    if not projects:
        raise TangoBoxError(f"No patches found in {base}")

    pending = {}

    for project, files in projects.items():
        if not (project / ".git").exists():
            raise TangoBoxError(f"Missing Git project: {project}")

        # Git checks one combined diff in order, including patches to the same lines.
        series = [file.read_bytes() for file in files]

        for count in range(len(series), 0, -1):
            result = subprocess.run(
                ["git", "apply", "--reverse", "--check"],
                cwd=project,
                input=b"\n".join(series[:count]),
                capture_output=True,
            )

            if result.returncode == 0:
                break
        else:
            count = 0

        if count < len(series):
            diff = b"\n".join(series[count:])
            result = subprocess.run(
                ["git", "apply", "--check"], cwd=project, input=diff, capture_output=True
            )

            if result.returncode:
                raise TangoBoxError(f"{project}: {result.stderr.decode().strip()}")

            pending[project] = diff

    for project, diff in pending.items():
        subprocess.run(["git", "apply"], cwd=project, input=diff, check=True)
