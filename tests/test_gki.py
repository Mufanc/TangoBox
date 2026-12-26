import gzip
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import gki, kernel
from scripts.config import versions
from scripts.process import TangoBoxError

RELEASE = "6.1.25-android14-11-g34fde9ec08a3-ab10675345"
CONFIG = "CONFIG_COMPAT=y\nCONFIG_BINFMT_MISC=y\nCONFIG_MODULES=y\nCONFIG_MODVERSIONS=y\n"
ABI = (
    '<abi-corpus-group><abi-corpus path="vmlinux" architecture="elf-arm-aarch64">'
    '<elf-symbol name="module_layout" crc="0x10" namespace="TEST"/>'
    "</abi-corpus></abi-corpus-group>"
)


def image(config):
    return RELEASE.encode() + b"IKCFG_ST" + gzip.compress(config.encode()) + b"IKCFG_ED"


class GkiTests(unittest.TestCase):
    def test_emulator_release(self):
        self.assertEqual(versions().kernel.release, RELEASE)

    def test_kernel_requirements(self):
        self.assertEqual(gki.extract_config(image(CONFIG), RELEASE), CONFIG)
        with self.assertRaisesRegex(TangoBoxError, "CONFIG_COMPAT"):
            gki.extract_config(image(CONFIG.replace("CONFIG_COMPAT=y", "# off")), RELEASE)
        with self.assertRaisesRegex(TangoBoxError, "IKCONFIG"):
            gki.extract_config(RELEASE.encode(), RELEASE)

    def test_abi_metadata_to_modpost(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            abi = out / "abi.xml"
            abi.write_text(ABI)
            symbols = gki.read_symbols(abi)
            gki.prepare(out, 'CONFIG_UNUSED_KSYMS_WHITELIST="unavailable"\n', symbols)
            self.assertIn(str(out / "abi_symbollist.raw"), (out / ".config").read_text())
            self.assertEqual(
                (out / "Module.symvers").read_text(),
                "0x00000010\tmodule_layout\tvmlinux\tEXPORT_SYMBOL_GPL\tTEST\n",
            )

    def test_module_requires_all_imports_and_module_layout(self):
        symbols = {"module_layout": gki.Symbol(16, "")}
        module = Path("tango32.ko")
        with patch.object(gki, "output", return_value="0x10 module_layout"):
            self.assertEqual(gki.verify(module, symbols), 1)
        for invalid in ("0x11 module_layout", "", "0x10 module_layout\n0xff unknown_fn"):
            with (
                self.subTest(invalid=invalid),
                patch.object(gki, "output", return_value=invalid),
                self.assertRaises(TangoBoxError),
            ):
                gki.verify(module, symbols)

    def test_incremental_build_keeps_unchanged_files(self):
        pins = versions()

        def run(tool, *args, env=None):
            if tool == "make":
                self.assertIn("-j6", args)
            else:
                self.assertEqual(tool.name, "llvm-strip")
                args[-2].write_bytes(b"stripped module")

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(kernel, "check_revision"),
            patch.object(kernel, "run", side_effect=run) as commands,
            patch.object(kernel, "output", return_value=pins.kernel.clang),
            patch.object(gki, "output", return_value="0x10 module_layout"),
        ):
            root = Path(tmp)
            src = root / pins.android.directory
            stock = src / kernel.PREBUILTS / pins.kernel.series / "arm64"
            stock.mkdir(parents=True)
            (stock / pins.kernel.directory).write_bytes(image(CONFIG))
            (stock / "abi.xml").write_text(ABI)
            out = root / "kernel-out"
            release = out / "include/config/kernel.release"
            release.parent.mkdir(parents=True)
            release.write_text(RELEASE)
            target = src / kernel.MODULE
            target.parent.mkdir(parents=True)

            kernel.build(root, pins, 6)
            self.assertEqual(target.read_bytes(), b"stripped module")
            inputs = (out / ".config", out / "Module.symvers", out / "abi_symbollist.raw")
            for path in (*inputs, target):
                os.utime(path, (1, 1))

            commands.reset_mock()
            kernel.build(root, pins, 6)
            self.assertIn("modules", [call.args[-1] for call in commands.call_args_list])
            for path in (*inputs, target):
                self.assertEqual(path.stat().st_mtime, 1, path)
