"""Stage the signed Aerial TV APK and its ARM64 library for the product image."""

from pathlib import Path
from zipfile import BadZipFile, ZipFile

from .assets import fetch
from .config import Aerial
from .process import TangoBoxError


def install(root: Path, src: Path, pin: Aerial) -> None:
    release = f"https://github.com/pengchujin/aerial-tv/releases/download/v{pin.version}"
    apk = root / f"aerial-standard-{pin.version}.apk"
    fetch(apk, f"{release}/aerial-standard.apk", pin.sha256)

    # Bundled apps load compressed JNI libraries from a separate lib/<isa> directory.
    library = "libandroidx.graphics.path.so"

    try:
        with ZipFile(apk) as package:
            arm64 = package.read(f"lib/arm64-v8a/{library}")
    except (BadZipFile, KeyError) as exc:
        raise TangoBoxError(f"Cannot read ARM64 {library} from {apk.name}") from exc

    target = src / "device/google/atv/AerialTV"
    target.mkdir(parents=True, exist_ok=True)

    for name, data in (("AerialTV.apk", apk.read_bytes()), (library, arm64)):
        path = target / name

        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)
