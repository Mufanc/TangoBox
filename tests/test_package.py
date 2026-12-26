import hashlib
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from scripts import tango
from scripts.config import versions
from scripts.process import TangoBoxError


class PackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_changed_core_is_rejected_without_overwriting_local_files(self):
        directory = self.root / "vendor/amanieu"
        tool = directory / "tango/prebuilts/tango_translator"
        tool.parent.mkdir(parents=True)
        tool.touch(mode=0o755)
        makefile = directory / "tango/tango.mk"
        makefile.write_text("original")
        pins = replace(versions().tango, core_sha256=tango.core_digest(directory))
        tango.check(directory, pins)

        makefile.write_text("modified")
        with self.assertRaisesRegex(TangoBoxError, "do not match Tango"):
            tango.install(self.root, pins, "android-14")
        self.assertEqual(makefile.read_text(), "modified")

    def test_invalid_package_does_not_touch_aosp(self):
        pins = versions().tango
        vendor = self.root / "vendor"
        vendor.mkdir()
        archive = vendor / f"tango-v{pins.version}-integration-package.zip"
        archive.write_bytes(b"untrusted")
        with patch.object(tango, "ROOT", self.root), self.assertRaisesRegex(TangoBoxError, "SHA"):
            tango.install(self.root / "aosp", pins, versions().android.directory)
        self.assertFalse((self.root / "aosp").exists())

    def test_package_installs_only_core_and_preserves_executable(self):
        pins = versions().tango
        name = f"tango-v{pins.version}-integration-package"
        vendor = self.root / "vendor"
        vendor.mkdir()
        archive = vendor / f"{name}.zip"
        core = self.root / "fixture"
        tool = core / "tango/prebuilts/tango_translator"
        tool.parent.mkdir(parents=True)
        tool.touch(mode=0o755)
        (core / "tango/tango.mk").touch()
        with ZipFile(archive, "w") as package_zip:
            target = f"{name}/android-14/tango-core/vendor/amanieu/tango"
            package_zip.write(tool, f"{target}/prebuilts/tango_translator")
            package_zip.writestr(f"{target}/tango.mk", "")
            package_zip.writestr(f"{name}/other", "unused")
        pins = replace(
            pins,
            sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
            core_sha256=tango.core_digest(core),
        )
        src = self.root / "aosp"
        src.mkdir()
        with patch.object(tango, "ROOT", self.root):
            tango.install(src, pins, versions().android.directory)
        self.assertEqual(list((src / "vendor").iterdir()), [src / "vendor/amanieu"])
        tango.check(src / "vendor/amanieu", pins)
