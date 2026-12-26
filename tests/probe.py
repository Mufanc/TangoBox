"""Build two single-ABI APKs on Linux and check JNI bitness on a selected emulator."""

import argparse
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from subprocess import CalledProcessError
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from scripts.config import DIST, ROOT, WORK, versions
from scripts.process import TangoBoxError, output, run

SOURCES = ROOT / "tests/abi-probe"
APK_DIR = DIST / "tests"
PACKAGE = "xyz.mufanc.atv.abiprobe"
TARGETS = {
    "armeabi-v7a": ("armv7a-linux-androideabi28", 32),
    "arm64-v8a": ("aarch64-linux-android28", 64),
}


def compile_java(src: Path, work: Path, api: int) -> None:
    java = src / "prebuilts/jdk/jdk17/linux-x86/bin"
    sdk = src / f"prebuilts/sdk/{api}/public/android.jar"
    run(
        java / "javac",
        "-source",
        "8",
        "-target",
        "8",
        "-bootclasspath",
        sdk,
        "-d",
        work,
        SOURCES / "Probe.java",
    )
    run(
        java / "java",
        "-cp",
        src / "prebuilts/r8/r8.jar",
        "com.android.tools.r8.D8",
        "--min-api",
        "28",
        "--lib",
        sdk,
        *sorted(work.rglob("*.class")),
        cwd=work,
    )
    run(
        src / "prebuilts/sdk/tools/linux/bin/aapt2",
        "link",
        "-I",
        sdk,
        "--target-sdk-version",
        str(api),
        "--manifest",
        SOURCES / "AndroidManifest.xml",
        "-o",
        work / "base.apk",
    )


def build() -> None:
    pins = versions()
    src = WORK / pins.android.directory
    clang = src / f"prebuilts/clang/host/linux-x86/clang-{pins.kernel.clang}/bin/clang"
    tools = src / "prebuilts/sdk/tools/linux"
    signer = [src / "prebuilts/jdk/jdk17/linux-x86/bin/java", "-jar", tools / "lib/apksigner.jar"]
    keys = src / "build/make/target/product/security"
    APK_DIR.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        compile_java(src, work, pins.android.api)

        for abi, (target, _) in TARGETS.items():
            library = work / "libabiprobe.so"
            run(
                clang,
                f"--target={target}",
                "-ffreestanding",
                "-fPIC",
                "-nostdlib",
                "-fuse-ld=lld",
                "-shared",
                "-Wl,-soname,libabiprobe.so",
                "-I",
                src / "libnativehelper/include_jni",
                SOURCES / "abi.c",
                "-o",
                library,
            )
            unsigned = work / "unsigned.apk"
            shutil.copyfile(work / "base.apk", unsigned)

            with ZipFile(unsigned, "a") as apk:
                apk.write(work / "classes.dex", "classes.dex")
                apk.write(library, f"lib/{abi}/libabiprobe.so")

            aligned = work / "aligned.apk"
            run(tools / "bin/zipalign", "-f", "4", unsigned, aligned)
            signed = work / f"{abi}.apk"
            run(
                *signer,
                "sign",
                "--key",
                keys / "testkey.pk8",
                "--cert",
                keys / "testkey.x509.pem",
                "--out",
                signed,
                aligned,
            )
            run(*signer, "verify", signed)
            validate_apk(signed, abi)
            badging = output(tools / "bin/aapt", "dump", "badging", signed)

            if f"native-code: '{abi}'" not in badging:
                raise TangoBoxError(f"Unexpected native ABI in {signed.name}")

            shutil.copyfile(signed, APK_DIR / signed.name)
            print(f"Built {signed.name}")


def validate_apk(path: Path, abi: str) -> None:
    with ZipFile(path) as apk:
        libs = [name for name in apk.namelist() if name.startswith("lib/")]

    if libs != [f"lib/{abi}/libabiprobe.so"]:
        raise TangoBoxError(f"{path.name} must contain exactly one {abi} library")


def validate_manifest(path: Path) -> None:
    manifest = ET.fromstring(output("apkanalyzer", "manifest", "print", path))
    runner = manifest.find("instrumentation")
    android = "{http://schemas.android.com/apk/res/android}"

    if (
        manifest.get("package") != PACKAGE
        or runner is None
        or runner.get(android + "name") not in (".Probe", f"{PACKAGE}.Probe")
        or runner.get(android + "targetPackage") != PACKAGE
    ):
        raise TangoBoxError(f"{path.name} must declare {PACKAGE}/.Probe targeting {PACKAGE}")


def emulator_serial(value: str) -> str:
    if not re.fullmatch(r"emulator-[0-9]+", value):
        raise argparse.ArgumentTypeError("Select an emulator from adb devices, e.g. emulator-5554")

    return value


def check(serial: str, directory: Path = APK_DIR) -> None:
    for abi in TARGETS:
        apk = directory / f"{abi}.apk"
        validate_apk(apk, abi)
        validate_manifest(apk)

    adb = ["adb", "-s", serial]

    if output(*adb, "shell", "getprop", "tango.enabled") != "1":
        raise TangoBoxError(f"Tango is not enabled on {serial}")

    if output(*adb, "shell", "getprop", "init.svc.zygote_secondary") != "running":
        raise TangoBoxError("The secondary Zygote is not running")

    if output(*adb, "shell", "pm", "list", "packages", "-u", PACKAGE):
        raise TangoBoxError(f"{PACKAGE} is already installed or has retained data on {serial}")

    for abi, (_, bits) in TARGETS.items():
        apk = directory / f"{abi}.apk"
        run(*adb, "install", "--no-streaming", "-R", apk)

        try:
            result = output(
                *adb,
                "shell",
                "am",
                "instrument",
                "-w",
                "-e",
                "bits",
                str(bits),
                f"{PACKAGE}/.Probe",
            )
            print(result, flush=True)

            if (
                f"jni={bits} process={bits}" not in result
                or "INSTRUMENTATION_CODE: -1" not in result.splitlines()
            ):
                raise TangoBoxError(f"{abi} JNI probe failed on {serial}")
        finally:
            run(*adb, "uninstall", PACKAGE)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="Build ARM32 and ARM64 test APKs from the AOSP checkout")
    test = commands.add_parser("run", help="Check both APKs using adb and apkanalyzer")
    test.add_argument("--serial", required=True, type=emulator_serial)
    test.add_argument("--apk-dir", type=Path, default=APK_DIR)
    args = cli.parse_args()

    try:
        if args.command == "build":
            build()
        else:
            check(args.serial, args.apk_dir)
    except (TangoBoxError, OSError, CalledProcessError, BadZipFile, ET.ParseError) as exc:
        cli.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
