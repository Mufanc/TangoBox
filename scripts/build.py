"""Build the Android TV emulator image from a synchronized workspace."""

import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from . import aerial, kernel, kernelsu, patches, tango
from .config import ROOT, Versions
from .process import TangoBoxError, run


def build(root: Path, pins: Versions, jobs: int, *, with_kernelsu: bool = False) -> None:
    android = pins.android
    src = root / android.directory

    if not (src / ".repo").is_dir():
        raise TangoBoxError(f"No AOSP checkout at {src}. Run ./tangobox sync first.")

    tango.install(src, pins.tango, android.directory)
    aerial.install(root, src, pins.aerial)
    assets = kernelsu.prepare(root, pins.kernelsu) if with_kernelsu else None
    patches.apply(src)
    kernel.build(root, pins, jobs)

    tmp = root / "tmp"
    tmp.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        OUT_DIR="out",
        TMPDIR=str(tmp),
        TARGET_PRODUCT=android.product,
        TARGET_RELEASE=android.release,
        TARGET_BUILD_VARIANT=android.variant,
        TANGOBOX_KSU_MANAGER_SHA256=pins.kernelsu.manager_sha256 if assets else "",
    )
    run("build/soong/soong_ui.bash", "--make-mode", f"-j{jobs}", "emu_img_zip", cwd=src, env=env)

    archive = src / "out/target/product/emu64a/sdk-repo-linux-system-images.zip"
    image = android.archive

    if assets:
        image = image.with_stem(f"{image.stem}-kernelsu")

    image.parent.mkdir(exist_ok=True)

    with TemporaryDirectory(dir=image.parent) as staging:
        temp = Path(staging) / image.name

        if assets:
            kernelsu.package(*assets, pins.kernel.branch, archive, temp)
        else:
            shutil.copyfile(archive, temp)

        with ZipFile(temp, "a") as package:
            package.write(ROOT / "scripts/run.sh", "run.sh")

        temp.replace(image)

    print(f"Built {image}")
