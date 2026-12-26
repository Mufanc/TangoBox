"""Synchronize the pinned source trees only on explicit request."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .config import Versions
from .process import TangoBoxError, output, run


def check_revision(path: Path, commit: str) -> None:
    if output("git", "rev-parse", "HEAD", cwd=path) != commit:
        raise TangoBoxError(f"Unexpected revision in {path}. Expected {commit}.")


def fetch(path: Path, url: str, commit: str) -> None:
    if not path.exists():
        with TemporaryDirectory(dir=path.parent) as tmp:
            checkout = Path(tmp) / "checkout"
            run("git", "init", checkout)
            run("git", "fetch", "--depth=1", url, commit, cwd=checkout)
            run("git", "checkout", "--detach", "FETCH_HEAD", cwd=checkout)
            check_revision(checkout, commit)
            checkout.rename(path)
    else:
        check_revision(path, commit)


def sync(root: Path, pins: Versions) -> None:
    src = root / pins.android.directory
    src.mkdir(parents=True, exist_ok=True)
    run(
        "repo",
        "init",
        "-u",
        "https://android.googlesource.com/platform/manifest",
        "-b",
        pins.android.tag,
        "--depth=1",
        "--no-clone-bundle",
        "--platform=linux",
        "--no-use-superproject",
        cwd=src,
    )
    run("repo", "sync", "-c", "-j6", "--no-clone-bundle", cwd=src)
    fetch(
        root / pins.kernel.directory,
        "https://github.com/aosp-mirror/kernel_common.git",
        pins.kernel.commit,
    )
    fetch(
        root / "tango32-module",
        "https://github.com/AmanieuSystems/tango32-module.git",
        pins.tango.module_commit,
    )
