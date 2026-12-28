"""Check the built ARM64 kernel and its modules before packaging."""

import gzip
from pathlib import Path

from .process import TangoBoxError, output


def verify_config(image: Path, release: str, fragment: Path) -> None:
    data = gzip.decompress(image.read_bytes())

    if f"Linux version {release} ".encode() not in data:
        raise TangoBoxError(f"Expected a kernel image for {release}")

    start = data.find(b"IKCFG_ST\x1f\x8b")
    end = data.find(b"IKCFG_ED", start + 8)

    if start < 0 or end < 0:
        raise TangoBoxError("Kernel image lacks an embedded IKCONFIG block")

    enabled = set(gzip.decompress(data[start + 8 : end]).decode().splitlines())
    required = {
        "CONFIG_COMPAT=y",
        "CONFIG_BINFMT_MISC=y",
        "CONFIG_MODULES=y",
        "CONFIG_MODVERSIONS=y",
    }
    required.update(fragment.read_text().splitlines())

    if missing := required - enabled:
        raise TangoBoxError(f"Missing kernel settings: {', '.join(sorted(missing))}")


def read_symbols(path: Path) -> dict[str, int]:
    rows = (line.split() for line in path.read_text().splitlines())
    return {name: int(crc, 16) for crc, name, owner, *_ in rows if owner == "vmlinux"}


def verify(module: Path, symbols: dict[str, int]) -> None:
    checked = set()

    for row in output("modprobe", "--show-modversions", module).splitlines():
        crc, name = row.split()

        # Device and GKI modules may also import symbols from each other.
        if name not in symbols and module.name != "tango32.ko":
            continue

        if int(crc, 16) != symbols.get(name):
            raise TangoBoxError(f"{module.name}: incompatible symbol version for {name}")

        checked.add(name)

    if "module_layout" not in checked:
        raise TangoBoxError(f"{module.name}: missing module_layout version")
