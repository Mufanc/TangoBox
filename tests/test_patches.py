import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import patches
from scripts.process import TangoBoxError


class PatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "android"
        self.patches = Path(tmp.name) / "patches"
        self.enterContext(patch.object(patches, "PATCHES", self.patches))

    def project(self, name):
        project = self.src / name
        project.mkdir(parents=True)
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        (project / "file").write_text("old\n")
        return project / "file"

    def write_patch(self, name, old, new):
        path = self.patches / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"--- a/file\n+++ b/file\n@@ -1 +1 @@\n-{old}\n+{new}\n")

    def test_series_in_mirrored_project_is_ordered_and_idempotent(self):
        target = self.project("device/demo")
        self.write_patch("device/demo/02.patch", "two", "three")
        self.write_patch("device/demo/01.patch", "old", "two")
        patches.apply(self.src)
        patches.apply(self.src)
        self.assertEqual(target.read_text(), "three\n")

    def test_appending_to_an_applied_series(self):
        target = self.project("device/demo")
        self.write_patch("device/demo/01.patch", "old", "two")
        patches.apply(self.src)
        self.write_patch("device/demo/02.patch", "two", "three")
        patches.apply(self.src)
        self.assertEqual(target.read_text(), "three\n")

    def test_conflict_does_not_apply_first_patch(self):
        first = self.project("first")
        second = self.project("second")
        self.write_patch("first/one.patch", "old", "new")
        self.write_patch("second/two.patch", "old", "new")
        second.write_text("local edits\n")
        with self.assertRaisesRegex(TangoBoxError, "second"):
            patches.apply(self.src)
        self.assertEqual(first.read_text(), "old\n")
        self.assertEqual(second.read_text(), "local edits\n")

    def test_only_git_project_roots_are_valid(self):
        self.project("device/demo")
        self.write_patch("device/demo/subdir/one.patch", "old", "new")
        with self.assertRaisesRegex(TangoBoxError, "subdir"):
            patches.apply(self.src)
