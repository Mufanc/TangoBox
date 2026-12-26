"""Build the Android TV emulator image from a synchronized workspace."""

import os
import shutil
from pathlib import Path

from . import kernel, patches, tango
from .config import Versions
from .process import TangoBoxError, run


def build(root: Path, pins: Versions, jobs: int) -> None:
    android = pins.android
    src = root / android.directory

    if not (src / ".repo").is_dir():
        raise TangoBoxError(f"No AOSP checkout at {src}. Run ./tangobox sync first.")

    tango.install(src, pins.tango, android.directory)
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
    )
    run("build/soong/soong_ui.bash", "--make-mode", f"-j{jobs}", "emu_img_zip", cwd=src, env=env)

    archive = src / "out/target/product/emu64a/sdk-repo-linux-system-images.zip"
    image = android.archive
    image.parent.mkdir(exist_ok=True)
    temp = image.with_suffix(".zip.tmp")
    shutil.copyfile(archive, temp)
    temp.replace(image)
    print(f"Built {image}")
