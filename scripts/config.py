"""Pinned build inputs and checkout-relative paths."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
DIST = ROOT / "dist"


@dataclass(frozen=True)
class Android:
    tag: str
    api: int
    product: str
    release: str
    variant: str

    @property
    def directory(self) -> str:
        return self.tag.partition(".")[0]

    @property
    def archive(self) -> Path:
        major = self.directory.removeprefix("android-")
        return DIST / f"tangobox-{major}-arm64.zip"


@dataclass(frozen=True)
class Kernel:
    version: str
    branch: str
    build: int
    manifest_sha256: str
    clang: str

    @property
    def manifest(self) -> str:
        return f"manifest_{self.build}.xml"

    @property
    def series(self) -> str:
        return self.version.rsplit(".", 1)[0]


@dataclass(frozen=True)
class Tango:
    version: str
    sha256: str
    core_sha256: str
    module_commit: str


@dataclass(frozen=True)
class Aerial:
    version: str
    sha256: str


@dataclass(frozen=True)
class KernelSU:
    version: str
    sha256: str
    manager_build: int
    manager_sha256: str


@dataclass(frozen=True)
class Versions:
    android: Android
    kernel: Kernel
    tango: Tango
    aerial: Aerial
    kernelsu: KernelSU


def versions() -> Versions:
    path = ROOT / "versions.toml"
    data = tomllib.loads(path.read_text())

    try:
        return Versions(
            Android(**data["android"]),
            Kernel(**data["kernel"]),
            Tango(**data["tango"]),
            Aerial(**data["aerial"]),
            KernelSU(**data["kernelsu"]),
        )
    except (TypeError, KeyError) as exc:
        raise ValueError(f"Invalid {path.name}: {exc}") from exc
