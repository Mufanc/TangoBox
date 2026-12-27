"""Package the official KernelSU LKM and matching Manager APK."""

import shutil
from pathlib import Path

from .assets import fetch
from .config import KernelSU
from .process import run


def prepare(root: Path, pin: KernelSU) -> tuple[Path, Path]:
    release = f"https://github.com/tiann/KernelSU/releases/download/v{pin.version}"
    tool = root / f"ksud-{pin.version}"
    manager = root / f"KernelSU_v{pin.version}_{pin.manager_build}-release.apk"
    fetch(tool, f"{release}/ksud-x86_64-unknown-linux-musl", pin.sha256, executable=True)
    fetch(manager, f"{release}/{manager.name}", pin.manager_sha256)
    return tool, manager


def package(ksud: Path, manager: Path, kmi: str, archive: Path, output: Path) -> None:
    target = output.parent / "arm64-v8a"
    target.mkdir()
    run(
        ksud,
        "boot-patch",
        "--ramdisk",
        "--boot",
        archive.with_name("ramdisk-qemu.img"),
        "--kmi",
        kmi,
        "--arch",
        "aarch64",
        "--out",
        target,
        "--out-name",
        "ramdisk.img",
    )
    preload = target / "data/preloads/KernelSU.apk"
    preload.parent.mkdir(parents=True)
    shutil.copyfile(manager, preload)
    run(
        "zip",
        "-q",
        archive,
        "arm64-v8a/ramdisk.img",
        preload.relative_to(output.parent),
        "--out",
        output,
        cwd=output.parent,
    )
