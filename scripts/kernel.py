"""Build and validate tango32.ko for the Goldfish vendor ramdisk."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

from . import gki
from .config import Versions
from .process import TangoBoxError, output, run
from .source import check_revision

PREBUILTS = Path("kernel/prebuilts")
MODULE = Path("device/generic/goldfish/board/emu64a/tango32.ko")


def verify_module(module: Path, stock: Path, symbols: dict[str, gki.Symbol]) -> int:
    expected = output("modinfo", "-F", "vermagic", stock / "rfcomm.ko")

    if output("modinfo", "-F", "vermagic", module) != expected:
        raise TangoBoxError(f"{module.name}: vermagic differs from the emulator's GKI")

    return gki.verify(module, symbols)


def build(root: Path, pins: Versions, jobs: int) -> None:
    kernel = pins.kernel
    src = root / pins.android.directory
    stock = src / PREBUILTS / kernel.series / "arm64"
    out = root / "kernel-out"
    driver = root / "tango32-module"
    check_revision(root / kernel.directory, kernel.commit)
    check_revision(driver, pins.tango.module_commit)

    toolchain = src / f"prebuilts/clang/host/linux-x86/clang-{kernel.clang}/bin"

    if kernel.clang not in output(toolchain / "clang", "--version"):
        raise TangoBoxError(f"Expected Clang {kernel.clang}")

    config = gki.extract_config((stock / kernel.directory).read_bytes(), kernel.release)
    symbols = gki.read_symbols(stock / "abi.xml")
    gki.verify(stock / "rfcomm.ko", symbols, reference=True)
    gki.prepare(out, config, symbols)

    env = dict(
        os.environ,
        PATH=f"{toolchain}:{os.environ['PATH']}",
        ARCH="arm64",
        LLVM="1",
        BRANCH=kernel.branch,
        KMI_GENERATION=str(kernel.generation),
        BUILD_NUMBER=str(kernel.build),
    )
    make = ["make", "-C", root / kernel.directory, f"O={out}", f"-j{jobs}"]
    run(*make, "olddefconfig", env=env)
    run(*make, "modules_prepare", env=env)
    release = (out / "include/config/kernel.release").read_text().strip()

    if release != kernel.release:
        raise TangoBoxError(f"Expected kernel {kernel.release}, got {release}")

    run(*make, f"M={driver}", "CONFIG_TANGO32=m", "modules", env=env)

    # Replace the previously working module only after validating the stripped output.
    target = src / MODULE

    with TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / target.name
        run(toolchain / "llvm-strip", "--strip-debug", "-o", staged, driver / target.name)
        count = verify_module(staged, stock, symbols)

        if not target.is_file() or staged.read_bytes() != target.read_bytes():
            staged.replace(target)

    print(f"Verified {target} ({count} symbols)", flush=True)
