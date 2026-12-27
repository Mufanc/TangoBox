"""Download and verify pinned build inputs."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from .process import TangoBoxError, run


def verify(path: Path, sha256: str) -> None:
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
            raise TangoBoxError(f"Unexpected SHA-256 for {path.name}")


def fetch(target: Path, url: str, sha256: str, *, executable: bool = False) -> None:
    if target.is_file():
        verify(target, sha256)
        return

    with TemporaryDirectory(dir=target.parent) as tmp:
        asset = Path(tmp) / target.name
        run("curl", "-fsSL", url, "-o", asset)
        verify(asset, sha256)

        if executable:
            asset.chmod(0o755)

        asset.replace(target)
