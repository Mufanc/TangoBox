# TangoBox

TangoBox builds an ARM64 emulator image for Android TV 14 with the AOSP Leanback sample launcher. It supports ARM64 apps and runs ARM32 apps through Tango 2.1.0.

## Build

Use Linux x86_64 with Python 3.11+, the [AOSP build prerequisites](https://source.android.com/docs/setup/start/requirements), and a case-sensitive filesystem. We recommend 512 GiB of free space.

Save the original [Tango evaluation ZIP](https://www.amanieusystems.com/download) as `vendor/tango-v2.1.0-integration-package.zip`. The ZIP and images containing Tango are for authorized local evaluation only.

For external storage, [link the workspace](#reuse-a-workspace) before `sync`. On Apple Silicon, check the [Rosetta workaround](#rosetta-on-apple-silicon) before `build`.

Run the [CLI](tangobox) from the repository root.

```sh
./tangobox sync
./tangobox build -j 8
```

[`sync`](scripts/source.py) fetches the revisions pinned in [versions.toml](versions.toml), including AOSP `android-14.0.0_r29`. [`build`](scripts/build.py) uses local sources and writes `dist/tangobox-14-arm64.zip` (8 jobs by default).

## KernelSU (optional)

`./tangobox build --kernelsu` produces `dist/tangobox-14-arm64-kernelsu.zip` with the KernelSU module in the ramdisk. It leaves the standard ZIP untouched.

This variant requires `curl` and `zip`. The build caches the [official Linux `ksud` and Manager APK](https://github.com/tiann/KernelSU/releases) in `work/` and checks both against the SHA-256 hashes in [versions.toml](versions.toml) on each use.

On first boot with fresh user data, Android installs Manager as a regular app and removes the APK from `/data/preloads/` on success. Reusing user data preserves your installed version or your choice to uninstall.

## Reuse a workspace

To store sources and build caches on another drive, link `work/` to its writable mount point.

```sh
ln -s /mnt/aosp work
```

If the workspace already contains the pinned revisions, run `./tangobox build` directly.

## Rosetta on Apple Silicon

Run the build inside Linux, for example in Ubuntu 24.04 amd64 on OrbStack. If Rosetta ignores [MAP_32BIT](https://man7.org/linux/man-pages/man2/mmap.2.html), apply the [ART patch](optional/rosetta.patch) once per workspace after `sync` and before the first `build`.

```sh
git -C work/android-14/art apply "$PWD/optional/rosetta.patch"
```

## Implementation notes

- The [Android TV patch](patches/device/google/atv) enables Tango translation. The [Tango import](scripts/tango.py) verifies the licensed binaries on every build.
- The [Goldfish patch](patches/device/generic/goldfish) enables ARM32 and adds `tango32.ko` to the vendor ramdisk. The [driver build](scripts/kernel.py) checks compatibility with the emulator’s GKI.
- Directories under `patches/` mirror AOSP Git project roots. The [patch script](scripts/patches.py) applies patches in filename order per project.

## Validation

Run the script checks with Git, zip, unzip, and the [pinned Ruff version](pyproject.toml).

```sh
python3 -m unittest discover -s tests
ruff check scripts tests tangobox
ruff format --check scripts tests tangobox
```

Build the [ABI probe](tests/probe.py) on Linux. Run it on the emulator host using the APKs in `dist/tests/` and your emulator’s serial.

```sh
# Linux build host
python3 -m tests.probe build

# Emulator host with adb and apkanalyzer
python3 -m tests.probe run --serial emulator-5554
```

Expect `jni=32 process=32` and `jni=64 process=64`.
