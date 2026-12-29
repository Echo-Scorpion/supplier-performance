"""Check distribution choices without invoking a build or accessing the network."""

import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tools.demo import PAGES, bundle
from tools.release import module_files, source_files

ROOT = Path(__file__).resolve().parents[1]


class DistributionTest(unittest.TestCase):
    def test_metadata_and_notices(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        self.assertEqual(project["license"], "Apache-2.0")
        self.assertEqual(set(project["license-files"]), {"LICENSE", "NOTICE", "THIRD_PARTY.md"})
        self.assertTrue(set(project["license-files"]) <= source_files())
        self.assertEqual(project["scripts"], {"supplier-performance": "supplier_performance.cli:main"})
        self.assertEqual(project["dependencies"], [])

    def test_distribution_contains_only_reviewed_paths(self):
        manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8").splitlines()
        rules = [line for line in manifest if line and not line.startswith("#")]
        self.assertEqual(rules[0], "global-exclude *")
        self.assertCountEqual(rules[1:], ["include " + name for name in source_files()])
        for name in source_files():
            path = ROOT / name
            self.assertTrue(path.is_file() and path.resolve() == path, name)
        self.assertNotIn("supplier_performance/local_notes.py", module_files())
        self.assertNotIn("examples/01-moved-promise/export.csv", source_files())

    def test_only_report_assets_are_installed(self):
        resources = {Path(p).name for p in module_files() if "/resources/" in p}
        self.assertEqual(resources, {"common.js", "review.js", "evaluation.js", "theme.css"})

    def test_walkthrough_includes_notices_and_ignores_other_exports(self):
        pages = {"index.html", "planner.handoff.json", *(name + ".html" for name, *_ in PAGES)}
        notices = {"LICENSE", "NOTICE", "THIRD_PARTY.md"}
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "demo"
            folder.mkdir()
            for name in pages | {"other.json", "other.html"}:
                (folder / name).write_bytes(b"fixture")
            target = Path(tmp) / "demo.zip"
            bundle(folder, target)
            with ZipFile(target) as archive:
                self.assertCountEqual(archive.namelist(), pages | notices)
                for name in notices:
                    self.assertEqual(archive.read(name), (ROOT / name).read_bytes())
