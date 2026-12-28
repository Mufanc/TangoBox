import gzip
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import gki, kernel
from scripts.config import versions
from scripts.process import TangoBoxError

RELEASE = "6.1.25-android14-11-maybe-dirty"
CONFIG = "CONFIG_COMPAT=y\nCONFIG_BINFMT_MISC=y\nCONFIG_MODULES=y\nCONFIG_MODVERSIONS=y\n"


def image(config):
    block = b"IKCFG_ST" + gzip.compress(config.encode(), mtime=0) + b"IKCFG_ED"
    return gzip.compress(f"Linux version {RELEASE} ".encode() + block, mtime=0)


class GkiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fragment = kernel.INPUTS / "tangobox.fragment"

    def test_kernel_requires_tango_and_fragment_settings(self):
        path = self.root / "Image.gz"
        config = CONFIG + self.fragment.read_text()
        path.write_bytes(image(config))
        gki.verify_config(path, RELEASE, self.fragment)
        with self.assertRaisesRegex(TangoBoxError, "Expected a kernel"):
            gki.verify_config(path, "another-version", self.fragment)
        for flag in ("CONFIG_COMPAT", "CONFIG_BPF_LSM"):
            path.write_bytes(image(config.replace(f"{flag}=y", f"# {flag} is not set")))
            with self.assertRaisesRegex(TangoBoxError, flag):
                gki.verify_config(path, RELEASE, self.fragment)

    def test_module_versions(self):
        symbols = {"module_layout": 16}
        module = Path("tango32.ko")
        for invalid in ("0x11 module_layout", "", "0x10 module_layout\n0xff unknown_fn"):
            with (
                self.subTest(invalid=invalid),
                patch.object(gki, "output", return_value=invalid),
                self.assertRaises(TangoBoxError),
            ):
                gki.verify(module, symbols)

    def test_install_replaces_symlink_without_modifying_its_target(self):
        original = self.root / "original"
        original.write_bytes(b"stock")
        link = self.root / "module.ko"
        link.symlink_to(original)
        kernel.install(self.fragment, link)
        self.assertEqual(original.read_bytes(), b"stock")
        self.assertEqual(link.read_bytes(), self.fragment.read_bytes())

    def test_kleaf_stages_only_product_modules_and_keeps_unchanged_files(self):
        pins = versions()
        src = self.root / pins.android.directory
        board = src / kernel.BOARD
        tree = self.root / "kernel"
        (tree / "tools").mkdir(parents=True)
        (tree / "tools/bazel").touch()
        (self.root / pins.kernel.manifest).write_text(
            '<manifest><project path="common" revision="pinned"/></manifest>'
        )
        stock = {
            "6.1/arm64": "rfcomm.ko",
            "common-modules/virtual-device/6.1/arm64": "virtio_blk.ko",
        }

        def output(tool, *args, cwd=None):
            if tool == "modinfo":
                return RELEASE
            self.assertEqual((tool, *args), ("git", "ls-tree", "--name-only", "HEAD"))
            return stock[str(cwd.relative_to(src / "kernel/prebuilts"))]

        def run(*args, cwd):
            self.assertEqual(cwd, tree)
            self.assertIn("--make_jobs=6", args)
            self.assertIn("--defconfig_fragment=//common:tangobox.fragment", args)
            dest = Path(args[-1].removeprefix("--dist_dir="))
            dest.mkdir()
            if args[-3] == "//tango32-module:tangobox_dist":
                (dest / "rfcomm.ko").write_bytes(b"gki")
                (dest / "tango32.ko").write_bytes(b"driver")
                return

            self.assertEqual(
                args[-3], "//common-modules/virtual-device:virtual_device_aarch64_dist"
            )
            (dest / "Image.gz").write_bytes(image(CONFIG + self.fragment.read_text()))
            (dest / "kernel_aarch64_Module.symvers").write_text(
                "0x10\tmodule_layout\tvmlinux\tEXPORT_SYMBOL\n"
            )
            (dest / "virtio_blk.ko").write_bytes(b"vendor")
            (dest / "unused.ko").touch()

        with (
            patch.object(kernel.assets, "verify") as verify,
            patch.object(kernel, "check_revision") as check,
            patch.object(kernel.patches, "apply"),
            patch.object(kernel, "run", side_effect=run),
            patch.object(kernel, "output", side_effect=output),
            patch.object(gki, "output", return_value="0x10 module_layout"),
        ):
            kernel.build(self.root, pins, 6)
            verify.assert_called_once_with(
                self.root / pins.kernel.manifest, pins.kernel.manifest_sha256
            )
            check.assert_any_call(tree / "common", "pinned")
            self.assertEqual((board / "tango32.ko").read_bytes(), b"driver")
            self.assertEqual((board / "kernel/gki/rfcomm.ko").read_bytes(), b"gki")
            self.assertEqual(
                (board / "kernel/virtual-device/virtio_blk.ko").read_bytes(), b"vendor"
            )
            self.assertTrue((board / "kernel/gki/kernel-6.1-gz").is_file())
            self.assertEqual(len(list(board.rglob("*.ko"))), 3)

            for path in board.rglob("*"):
                os.utime(path, (1, 1))
            kernel.build(self.root, pins, 6)
            self.assertTrue(all(path.stat().st_mtime == 1 for path in board.rglob("*")))

            stock["6.1/arm64"] += "\nmissing.ko"
            with self.assertRaisesRegex(TangoBoxError, "missing.ko"):
                kernel.build(self.root, pins, 6)
