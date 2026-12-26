import os
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import build, config, source
from scripts.config import ROOT, versions
from scripts.process import TangoBoxError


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
            patch.object(source, "fetch") as fetch,
        ):
            self.assertEqual(self.main(), 0)
        init, sync = run.call_args_list
        src = self.work / pins.android.directory
        self.assertTrue(src.is_dir())
        self.assertEqual(init.kwargs["cwd"], src)
        self.assertEqual(init.args[:2], ("repo", "init"))
        self.assertEqual(init.args[init.args.index("-b") + 1], pins.android.tag)
        self.assertIn("https://android.googlesource.com/platform/manifest", init.args)
        self.assertEqual(sync.args[:2], ("repo", "sync"))
        self.assertEqual(sync.kwargs["cwd"], src)
        self.assertEqual(
            [call.args[2] for call in fetch.call_args_list],
            [pins.kernel.commit, pins.tango.module_commit],
        )

    def test_build_reuses_linked_workspace_without_sync(self):
        pins = versions()
        root = (self.root / "disk").resolve()
        self.work.symlink_to(root, target_is_directory=True)
        src = root / pins.android.directory
        (src / ".repo").mkdir(parents=True)
        original = src / "out/target/product/emu64a/sdk-repo-linux-system-images.zip"
        original.parent.mkdir(parents=True)
        original.write_bytes(b"built image")
        with (
            patch.object(sys, "argv", ["tangobox", "build", "-j", "6"]),
            patch.dict(os.environ, OUT_DIR="different"),
            patch.object(source, "sync") as sync,
            patch.object(build.tango, "install") as install,
            patch.object(build.patches, "apply") as apply,
            patch.object(build.kernel, "build") as kernel,
            patch.object(build, "run") as run,
        ):
            self.assertEqual(self.main(), 0)
            self.assertEqual(os.environ["OUT_DIR"], "different")
        sync.assert_not_called()
        install.assert_called_once_with(src, pins.tango, pins.android.directory)
        apply.assert_called_once_with(src)
        kernel.assert_called_once_with(root, pins, 6)
        self.assertEqual(run.call_args.args[-2:], ("-j6", "emu_img_zip"))
        self.assertEqual(run.call_args.kwargs["cwd"], src)
        self.assertEqual(run.call_args.kwargs["env"]["OUT_DIR"], "out")
        self.assertEqual(run.call_args.kwargs["env"]["TMPDIR"], str(root / "tmp"))
        self.assertEqual(pins.android.archive.read_bytes(), original.read_bytes())

    def test_missing_checkout_never_fetches(self):
        with self.assertRaisesRegex(TangoBoxError, "sync"):
            build.build(self.work, versions(), 8)
        self.assertFalse(self.work.exists())
