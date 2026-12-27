"""Package the official KernelSU LKM in the emulator ramdisk."""

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import KernelSU
from .process import TangoBoxError, run


def verify(path: Path, pin: KernelSU) -> None:
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != pin.sha256:
            raise TangoBoxError(f"Unexpected SHA-256 for KernelSU {pin.version}: {path}")


def prepare(root: Path, pin: KernelSU) -> Path:
    tool = root / f"ksud-{pin.version}"

    if tool.is_file():
        verify(tool, pin)
        return tool

    release = f"https://github.com/tiann/KernelSU/releases/download/v{pin.version}"

    with TemporaryDirectory(dir=root) as tmp:
        binary = Path(tmp) / "ksud"
        run("curl", "-fsSL", f"{release}/ksud-x86_64-unknown-linux-musl", "-o", binary)
        verify(binary, pin)
        binary.chmod(0o755)
        binary.replace(tool)

    return tool


def package(ksud: Path, kmi: str, archive: Path, output: Path) -> None:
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
    run("zip", "-q", archive, "arm64-v8a/ramdisk.img", "--out", output, cwd=output.parent)
