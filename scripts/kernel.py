"""Build the ARM64 virtual device kernel and Tango driver with Kleaf."""

import filecmp
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

from . import assets, gki, patches
from .config import ROOT, Kernel, Versions
from .process import TangoBoxError, output, run
from .source import check_revision

INPUTS = ROOT / "kernel"
BOARD = Path("device/generic/goldfish/board/emu64a")


def install(source: Path, target: Path) -> None:
    if not target.is_symlink() and target.is_file() and filecmp.cmp(source, target, shallow=False):
        return

    target.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / target.name
        shutil.copyfile(source, staged)
        staged.replace(target)


def stage(src: Path, kernel: Kernel, device: Path, modules: Path) -> None:
    board = src / BOARD
    stock = src / "kernel/prebuilts"
    series = Path(kernel.series) / "arm64"
    driver = modules / "tango32.ko"
    image = device / "Image.gz"
    vermagic = output("modinfo", "-F", "vermagic", modules / "rfcomm.ko")

    if output("modinfo", "-F", "vermagic", driver) != vermagic:
        raise TangoBoxError("tango32.ko: vermagic differs from the emulator's GKI")

    release = vermagic.split()[0]
    gki.verify_config(image, release, INPUTS / "tangobox.fragment")
    symbols = gki.read_symbols(device / "kernel_aarch64_Module.symvers")
    targets = {driver: board / driver.name}

    # Keep the product's module selection, including the early boot drivers.
    for name, reference, built in (
        ("gki", stock / series, modules),
        ("virtual-device", stock / "common-modules/virtual-device" / series, device),
    ):
        dest = board / "kernel" / name
        entries = output("git", "ls-tree", "--name-only", "HEAD", cwd=reference)
        names = {entry for entry in entries.splitlines() if entry.endswith(".ko")}

        if not names:
            raise TangoBoxError(f"No reference modules in {reference}")
        if stale := {path.name for path in dest.glob("*.ko")} - names:
            raise TangoBoxError(f"Unexpected modules in {dest}: {', '.join(sorted(stale))}")

        for filename in sorted(names):
            targets[built / filename] = dest / filename

    for module in targets:
        if not module.is_file():
            raise TangoBoxError(f"Kleaf did not produce {module.name}")
        gki.verify(module, symbols)

    for module, target in targets.items():
        install(module, target)

    install(image, board / "kernel/gki" / f"kernel-{kernel.series}-gz")
    print(f"Verified {release} and {len(targets)} modules", flush=True)


def build(root: Path, pins: Versions, jobs: int) -> None:
    tree = root / "kernel"

    if not (tree / "tools/bazel").is_file():
        raise TangoBoxError(f"No Kleaf checkout at {tree}. Run ./tangobox sync first.")

    manifest = root / pins.kernel.manifest
    assets.verify(manifest, pins.kernel.manifest_sha256)

    for project in ET.parse(manifest).findall("project"):
        check_revision(tree / project.attrib["path"], project.attrib["revision"])

    check_revision(tree / "tango32-module", pins.tango.module_commit)
    patches.apply(tree, "kernel/patches")
    install(INPUTS / "tangobox.fragment", tree / "common/tangobox.fragment")
    install(INPUTS / "BUILD.bazel", tree / "tango32-module/BUILD.bazel")

    bazel = [
        "tools/bazel",
        "run",
        "--config=local",
        "--lto=none",
        f"--make_jobs={jobs}",
        f"--jobs={jobs}",
        "--defconfig_fragment=//common:tangobox.fragment",
    ]

    with TemporaryDirectory(dir=tree) as tmp:
        device = Path(tmp) / "device"
        modules = Path(tmp) / "modules"
        target = "//common-modules/virtual-device:virtual_device_aarch64_dist"
        run(*bazel, target, "--", f"--dist_dir={device}", cwd=tree)
        run(*bazel, "//tango32-module:tangobox_dist", "--", f"--dist_dir={modules}", cwd=tree)
        stage(root / pins.android.directory, pins.kernel, device, modules)
