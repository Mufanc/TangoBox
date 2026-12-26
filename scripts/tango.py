"""Import and verify the Tango core from a user-supplied evaluation package."""

import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import ROOT, Tango
from .process import TangoBoxError, run


def core_digest(directory: Path) -> str:
    digest = hashlib.sha256()

    for path in sorted((directory / "tango").rglob("*"), key=Path.as_posix):
        if path.is_file():
            digest.update(path.relative_to(directory).as_posix().encode() + b"\0")

            with path.open("rb") as stream:
                digest.update(hashlib.file_digest(stream, "sha256").digest())

    return digest.hexdigest()


def check(directory: Path, tango: Tango) -> None:
    translator = directory / "tango/prebuilts/tango_translator"

    if not (directory / "tango/tango.mk").is_file() or not os.access(translator, os.X_OK):
        raise TangoBoxError(f"Tango files missing or incomplete in {directory}")

    if core_digest(directory) != tango.core_sha256:
        raise TangoBoxError(f"Core files in {directory} do not match Tango {tango.version}.")


def install(src: Path, tango: Tango, android_dir: str) -> None:
    target = src / "vendor/amanieu"

    if target.exists():
        check(target, tango)
        return

    name = f"tango-v{tango.version}-integration-package"
    archive = ROOT / "vendor" / f"{name}.zip"

    if not archive.is_file():
        raise TangoBoxError(f"Place your licensed integration package at {archive}")

    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != tango.sha256:
            raise TangoBoxError(f"Unexpected SHA-256 for {archive.name}")

    target.parent.mkdir(exist_ok=True)
    core = f"{name}/{android_dir}/tango-core/vendor/amanieu"

    with TemporaryDirectory(dir=target.parent) as tmp:
        # unzip preserves the executable bits of the supplied binaries.
        run("unzip", "-q", archive, f"{core}/*", "-d", tmp)
        directory = Path(tmp) / core
        check(directory, tango)
        directory.rename(target)
