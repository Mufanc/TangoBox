"""Synchronize the pinned source trees only on explicit request."""

from pathlib import Path
from tempfile import TemporaryDirectory

from . import assets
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


def sync_repo(src: Path, url: str, *options: str) -> None:
    src.mkdir(parents=True, exist_ok=True)
    run(
        "repo",
        "init",
        "-u",
        url,
        *options,
        "--depth=1",
        "--no-clone-bundle",
        "--platform=linux",
        "--no-use-superproject",
        cwd=src,
    )
    run("repo", "sync", "-c", "-j6", "--no-clone-bundle", cwd=src)


def sync(root: Path, pins: Versions) -> None:
    kernel = root / "kernel"

    # Standalone initialization replaces repo's manifest checkout.
    if (kernel / ".git").exists() or (kernel / ".repo/manifests/.git").exists():
        raise TangoBoxError(f"Refusing to replace the existing checkout in {kernel}")

    sync_repo(
        root / pins.android.directory,
        "https://android.googlesource.com/platform/manifest",
        "-b",
        pins.android.tag,
    )

    build = pins.kernel.build
    manifest = root / pins.kernel.manifest
    url = f"https://ci.android.com/builds/submitted/{build}/kernel_aarch64/latest/raw"
    assets.fetch(manifest, f"{url}/{manifest.name}", pins.kernel.manifest_sha256)
    sync_repo(kernel, manifest.as_uri(), "--standalone-manifest")
    fetch(
        kernel / "tango32-module",
        "https://github.com/AmanieuSystems/tango32-module.git",
        pins.tango.module_commit,
    )
