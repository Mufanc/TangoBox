import hashlib
import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from scripts import aerial, assets, build, config, kernelsu, source
from scripts.config import ROOT, versions
from scripts.process import TangoBoxError, run


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="TangoBox test ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / "work"
        self.enterContext(patch.object(config, "WORK", self.work))
        self.enterContext(patch.object(config, "DIST", self.root / "dist"))
        self.enterContext(patch.object(sys, "platform", "linux"))
        self.main = runpy.run_path(str(ROOT / "tangobox"))["main"]

    def test_sync_from_fresh_checkout(self):
        pins = versions()
        with (
            patch.object(sys, "argv", ["tangobox", "sync"]),
            patch.object(source, "run") as run,
            patch.object(assets, "fetch") as download,
            patch.object(source, "fetch") as fetch,
        ):
            self.assertEqual(self.main(), 0)
        init, sync, kernel_init, kernel_sync = run.call_args_list
        src = self.work / pins.android.directory
        self.assertTrue(src.is_dir())
        self.assertEqual(init.kwargs["cwd"], src)
        self.assertEqual(init.args[:2], ("repo", "init"))
        self.assertEqual(init.args[init.args.index("-b") + 1], pins.android.tag)
        self.assertIn("https://android.googlesource.com/platform/manifest", init.args)
        self.assertEqual(sync.args[:2], ("repo", "sync"))
        self.assertEqual(sync.kwargs["cwd"], src)

        kernel = self.work / "kernel"
        build_id = pins.kernel.build
        manifest = self.work / f"manifest_{build_id}.xml"
        download.assert_called_once_with(
            manifest,
            f"https://ci.android.com/builds/submitted/{build_id}/kernel_aarch64/latest/raw/"
            f"manifest_{build_id}.xml",
            pins.kernel.manifest_sha256,
        )
        self.assertEqual(kernel_init.kwargs["cwd"], kernel)
        self.assertIn("--standalone-manifest", kernel_init.args)
        self.assertEqual(kernel_init.args[kernel_init.args.index("-u") + 1], manifest.as_uri())
        self.assertEqual(kernel_sync.kwargs["cwd"], kernel)
        self.assertEqual(kernel_sync.args, sync.args)
        fetch.assert_called_once_with(
            kernel / "tango32-module",
            "https://github.com/AmanieuSystems/tango32-module.git",
            pins.tango.module_commit,
        )

    def test_sync_preserves_existing_kernel_checkouts(self):
        pins = versions()
        for marker in (".git", ".repo/manifests/.git"):
            with self.subTest(marker=marker), patch.object(source, "run") as run:
                path = self.work / "kernel" / marker
                path.mkdir(parents=True)
                with self.assertRaisesRegex(TangoBoxError, "existing checkout"):
                    source.sync(self.work, pins)
                run.assert_not_called()
                path.rmdir()

    def test_build_reuses_linked_workspace_without_sync(self):
        pins = versions()
        root = (self.root / "disk").resolve()
        self.work.symlink_to(root, target_is_directory=True)
        src = root / pins.android.directory
        (src / ".repo").mkdir(parents=True)
        original = src / "out/target/product/emu64a/sdk-repo-linux-system-images.zip"
        original.parent.mkdir(parents=True)

        with ZipFile(original, "w") as package:
            package.writestr("arm64-v8a/system.img", b"built image")

        with (
            patch.object(sys, "argv", ["tangobox", "build", "-j", "6"]),
            patch.dict(os.environ, OUT_DIR="different"),
            patch.object(source, "sync") as sync,
            patch.object(build.tango, "install") as install,
            patch.object(aerial, "install") as launcher,
            patch.object(build.kernelsu, "prepare") as prepare,
            patch.object(build.patches, "apply") as apply,
            patch.object(build.kernel, "build") as kernel,
            patch.object(build, "run") as run,
        ):
            self.assertEqual(self.main(), 0)
            self.assertEqual(os.environ["OUT_DIR"], "different")
        sync.assert_not_called()
        prepare.assert_not_called()
        install.assert_called_once_with(src, pins.tango, pins.android.directory)
        launcher.assert_called_once_with(root, src, pins.aerial)
        apply.assert_called_once_with(src)
        kernel.assert_called_once_with(root, pins, 6)
        self.assertEqual(run.call_args.args[-2:], ("-j6", "emu_img_zip"))
        self.assertEqual(run.call_args.kwargs["cwd"], src)
        self.assertEqual(run.call_args.kwargs["env"]["OUT_DIR"], "out")
        self.assertEqual(run.call_args.kwargs["env"]["TMPDIR"], str(root / "tmp"))
        self.assertEqual(run.call_args.kwargs["env"]["TANGOBOX_KSU_MANAGER_SHA256"], "")

        with ZipFile(pins.android.archive) as package:
            self.assertEqual(package.read("arm64-v8a/system.img"), b"built image")
            self.assertEqual(package.read("run.sh"), (ROOT / "scripts/run.sh").read_bytes())
            self.assertTrue(package.getinfo("run.sh").external_attr >> 16 & 0o100)

    def test_kernelsu_build_patches_ramdisk_and_preloads_manager_in_a_separate_zip(self):
        pins = versions()
        src = self.work / pins.android.directory
        (src / ".repo").mkdir(parents=True)
        out = src / "out/target/product/emu64a"
        out.mkdir(parents=True)
        ramdisk = out / "ramdisk-qemu.img"
        ramdisk.write_bytes(b"original")
        archive = out / "sdk-repo-linux-system-images.zip"
        member = "arm64-v8a/ramdisk.img"
        preload = "arm64-v8a/data/preloads/KernelSU.apk"

        with ZipFile(archive, "w") as package:
            package.write(ramdisk, member)
            package.writestr("arm64-v8a/system.img", b"system")

        image = pins.android.archive
        image.parent.mkdir()
        image.write_bytes(b"standard")
        tool = self.work / "ksud"
        manager = self.work / "manager.apk"
        manager.write_bytes(b"manager")

        def patch_ramdisk(command, *args, cwd=None):
            if command != tool:
                return run(command, *args, cwd=cwd)

            self.assertEqual(args[:2], ("boot-patch", "--ramdisk"))
            self.assertEqual(args[args.index("--boot") + 1], ramdisk)
            self.assertEqual(args[args.index("--kmi") + 1], pins.kernel.branch)
            target = args[args.index("--out") + 1] / args[args.index("--out-name") + 1]
            target.write_bytes(b"patched")

        with (
            patch.object(sys, "argv", ["tangobox", "build", "--kernelsu"]),
            patch.object(build.tango, "install"),
            patch.object(aerial, "install") as launcher,
            patch.object(build.patches, "apply"),
            patch.object(build.kernel, "build"),
            patch.object(build, "run") as soong,
            patch.object(kernelsu, "prepare", return_value=(tool, manager)),
            patch.object(kernelsu, "run", side_effect=patch_ramdisk),
        ):
            self.assertEqual(self.main(), 0)

        launcher.assert_called_once_with(self.work, src, pins.aerial)
        env = soong.call_args.kwargs["env"]
        self.assertEqual(env["TANGOBOX_KSU_MANAGER_SHA256"], pins.kernelsu.manager_sha256)

        with ZipFile(image.with_stem(f"{image.stem}-kernelsu")) as package:
            self.assertCountEqual(
                package.namelist(), [member, "arm64-v8a/system.img", preload, "run.sh"]
            )
            self.assertEqual(package.read("run.sh"), (ROOT / "scripts/run.sh").read_bytes())
            self.assertEqual(package.read(preload), b"manager")
            self.assertEqual(package.read(member), b"patched")
            self.assertEqual(package.read("arm64-v8a/system.img"), b"system")

        with ZipFile(archive) as package:
            self.assertNotIn(preload, package.namelist())
            self.assertEqual(package.read(member), b"original")

        self.assertEqual(image.read_bytes(), b"standard")

    def test_kernelsu_verifies_both_release_assets_and_cache(self):
        pin = config.KernelSU(
            "1.2.3", hashlib.sha256(b"tool").hexdigest(), 42, hashlib.sha256(b"apk").hexdigest()
        )

        def download(*args):
            args[-1].write_bytes(b"apk" if args[-1].suffix == ".apk" else b"tool")

        with patch.object(assets, "run", side_effect=download) as fetch:
            tool, apk = kernelsu.prepare(self.root, pin)
            self.assertTrue(os.access(tool, os.X_OK))
            self.assertTrue(
                fetch.call_args.args[2].endswith("/v1.2.3/KernelSU_v1.2.3_42-release.apk")
            )
            self.assertEqual(kernelsu.prepare(self.root, pin), (tool, apk))

            for asset in (tool, apk):
                original = asset.read_bytes()
                asset.write_bytes(b"corrupt")

                with self.assertRaisesRegex(TangoBoxError, "SHA-256"):
                    kernelsu.prepare(self.root, pin)

                asset.write_bytes(original)

            self.assertEqual(fetch.call_count, 2)

    def test_rejected_ksud_download_is_not_cached(self):
        with (
            patch.object(assets, "run", side_effect=lambda *args: args[-1].write_bytes(b"bad")),
            self.assertRaisesRegex(TangoBoxError, "SHA-256"),
        ):
            kernelsu.prepare(self.root, versions().kernelsu)

        self.assertEqual(list(self.root.iterdir()), [])

    def test_missing_checkout_never_fetches(self):
        with self.assertRaisesRegex(TangoBoxError, "sync"):
            build.build(self.work, versions(), 8)
        self.assertFalse(self.work.exists())
