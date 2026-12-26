"""Use the emulator's GKI config and ABI metadata to build out-of-tree modules."""

import gzip
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .process import TangoBoxError, output


@dataclass(frozen=True)
class Symbol:
    crc: int
    namespace: str


def extract_config(image: bytes, release: str) -> str:
    if release.encode() not in image:
        raise TangoBoxError(f"Expected a kernel image for {release}")

    start = image.find(b"IKCFG_ST\x1f\x8b")
    end = image.find(b"IKCFG_ED", start + 8)

    if start < 0 or end < 0:
        raise TangoBoxError("Kernel image lacks an embedded IKCONFIG block")

    config = gzip.decompress(image[start + 8 : end]).decode()
    enabled = set(config.splitlines())

    for flag in ("CONFIG_COMPAT", "CONFIG_BINFMT_MISC", "CONFIG_MODULES", "CONFIG_MODVERSIONS"):
        if f"{flag}=y" not in enabled:
            raise TangoBoxError(f"Kernel requires {flag}=y")

    return config


def read_symbols(path: Path) -> dict[str, Symbol]:
    kernel = ET.parse(path).getroot().find("abi-corpus[@path='vmlinux']")

    if kernel is None or kernel.get("architecture") != "elf-arm-aarch64":
        raise TangoBoxError(f"No AArch64 vmlinux ABI in {path}")

    return {
        item.attrib["name"]: Symbol(int(item.attrib["crc"], 16), item.get("namespace", ""))
        for item in kernel.iter("elf-symbol")
    }


def verify(module: Path, symbols: dict[str, Symbol], *, reference: bool = False) -> int:
    rows = output("modprobe", "--show-modversions", module)
    checked = set()

    for row in rows.splitlines():
        crc, name = row.split()

        if name not in symbols:
            # The reference module may import symbols from other GKI modules.
            if reference:
                continue

            raise TangoBoxError(f"{module.name}: unknown vmlinux symbol {name}")

        if int(crc, 16) != symbols[name].crc:
            raise TangoBoxError(f"{module.name}: incompatible symbol version for {name}")

        checked.add(name)

    if "module_layout" not in checked:
        raise TangoBoxError(f"{module.name}: missing module_layout version")

    return len(checked)


def _write_if_changed(path: Path, contents: str) -> None:
    if not path.is_file() or path.read_text() != contents:
        path.write_text(contents)


def prepare(out: Path, config: str, symbols: dict[str, Symbol]) -> None:
    out.mkdir(exist_ok=True)
    whitelist = out / "abi_symbollist.raw"
    _write_if_changed(whitelist, "".join(f"{name}\n" for name in sorted(symbols)))

    # abi.xml omits export license flags. Use the stricter class for this GPL module.
    symvers = "".join(
        f"{symbol.crc:#010x}\t{name}\tvmlinux\tEXPORT_SYMBOL_GPL\t{symbol.namespace}\n"
        for name, symbol in symbols.items()
    )
    _write_if_changed(out / "Module.symvers", symvers)

    key = "CONFIG_UNUSED_KSYMS_WHITELIST="
    lines = [
        f'{key}"{whitelist}"' if line.startswith(key) else line for line in config.splitlines()
    ]
    _write_if_changed(out / ".config", "\n".join(lines) + "\n")
