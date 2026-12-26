import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch
from zipfile import ZipFile

from scripts.process import TangoBoxError
from tests import probe

MANIFEST = (probe.SOURCES / "AndroidManifest.xml").read_text()


class ProbeTests(unittest.TestCase):
    def test_invalid_serial_is_rejected(self):
        with (
            patch("sys.argv", ["probe", "run", "--serial", "bad"]),
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as error,
        ):
            probe.main()
        self.assertEqual(error.exception.code, 2)

    def test_relative_and_qualified_instrumentation(self):
        for name in (".Probe", f"{probe.PACKAGE}.Probe"):
            manifest = MANIFEST.replace(".Probe", name)
            with patch.object(probe, "output", return_value=manifest) as output:
                probe.validate_manifest(Path("test.apk"))
            output.assert_called_once_with("apkanalyzer", "manifest", "print", Path("test.apk"))

    def test_wrong_second_apk_stops_before_adb(self):
        target = f'android:targetPackage="{probe.PACKAGE}"'
        for invalid in (
            MANIFEST.replace('package="xyz.mufanc.atv.abiprobe"', 'package="other.app"'),
            MANIFEST.replace(".Probe", ".Other"),
            MANIFEST.replace(target, ""),
            MANIFEST.replace(target, 'android:targetPackage="other.app"'),
        ):
            with (
                self.subTest(manifest=invalid),
                patch.object(probe, "validate_apk"),
                patch.object(probe, "output", side_effect=[MANIFEST, invalid]),
                patch.object(probe, "run") as run,
                self.assertRaisesRegex(TangoBoxError, "targeting"),
            ):
                probe.check("emulator-5554")
            run.assert_not_called()


class ProbeDeviceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(probe, "validate_manifest"))
        self.run_adb = self.enterContext(patch.object(probe, "run"))
        self.output = self.enterContext(patch.object(probe, "output"))
        self.serial = "emulator-5556"
        self.adb = ("adb", "-s", self.serial)

        for abi in probe.TARGETS:
            with ZipFile(self.root / f"{abi}.apk", "w") as apk:
                apk.writestr(f"lib/{abi}/libabiprobe.so", b"fixture")

    def test_preinstalled_probe_is_left_untouched(self):
        self.output.side_effect = ["1", "running", f"package:{probe.PACKAGE}"]
        with self.assertRaisesRegex(TangoBoxError, "already installed"):
            probe.check(self.serial, self.root)
        self.output.assert_called_with(
            *self.adb, "shell", "pm", "list", "packages", "-u", probe.PACKAGE
        )
        self.run_adb.assert_not_called()

    def test_failed_probe_is_uninstalled_from_selected_emulator(self):
        self.output.side_effect = ["1", "running", "", "wrong ABI"]
        with self.assertRaisesRegex(TangoBoxError, "JNI probe failed"):
            probe.check(self.serial, self.root)
        self.run_adb.assert_called_with(*self.adb, "uninstall", probe.PACKAGE)

    def test_both_abis_are_checked_and_removed(self):
        self.output.side_effect = [
            "1",
            "running",
            "",
            "jni=32 process=32 pid=123\nINSTRUMENTATION_CODE: -1",
            "jni=64 process=64 pid=456\nINSTRUMENTATION_CODE: -1",
        ]
        probe.check(self.serial, self.root)
        self.assertEqual(
            self.run_adb.call_args_list,
            [
                call(*self.adb, "install", "--no-streaming", "-R", self.root / "armeabi-v7a.apk"),
                call(*self.adb, "uninstall", probe.PACKAGE),
                call(*self.adb, "install", "--no-streaming", "-R", self.root / "arm64-v8a.apk"),
                call(*self.adb, "uninstall", probe.PACKAGE),
            ],
        )
