"""docs/CONVENTIONS.md keeps up with the files it describes. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "CONVENTIONS.md"


class ConventionsTest(unittest.TestCase):
    def setUp(self):
        self.guide = GUIDE.read_text(encoding="utf-8")

    def test_the_uvx_tool_versions_are_the_ones_ci_runs(self):
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8")
        readme = (ROOT / "README.md").read_text("utf-8")
        tools = dict(re.findall(r"uvx (\w+)@([\d.]+)", ci))
        self.assertEqual(set(tools), {"ruff", "taplo"})
        for name, version in tools.items():
            with self.subTest(name):
                self.assertEqual(set(re.findall(rf"uvx {name}@([\d.]+)", ci)), {version}, "one version in ci.yml")
                self.assertRegex(self.guide, rf"\| {name.capitalize()} +\| {re.escape(version)} +\|")
                self.assertIn(f"uvx {name}@{version} ", self.guide)
                self.assertIn(f"uvx {name}@{version} ", readme)

    def test_the_tool_versions_are_the_ones_in_package_json(self):
        tools = json.loads((ROOT / "package.json").read_text("utf-8"))["devDependencies"]
        for name, version in tools.items():
            with self.subTest(name):
                self.assertRegex(version, r"^\d+\.\d+\.\d+$", "pin the exact version")
                self.assertIn(version, self.guide)

    def test_one_python_everywhere(self):
        """CI, the VM (deploy/setup.sh PYTHON) and the guide name the same Python."""
        vm = re.search(r"^PYTHON=(\d+\.\d+)\.\d+$", (ROOT / "deploy" / "setup.sh").read_text("utf-8"), re.M)
        self.assertIsNotNone(vm)
        for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
            for found in re.findall(r'python-version: "([\d.]+)"', workflow.read_text("utf-8")):
                self.assertEqual(found, vm[1], workflow.name)
        self.assertRegex(self.guide, rf"\| Python +\| {re.escape(vm[1])}（{re.escape(vm[0][7:])}）")

    def test_links_to_files_of_this_repository_lead_somewhere(self):
        links = re.findall(r"\]\((\.\./[^)#]+)\)", self.guide)
        self.assertTrue(links)
        for link in links:
            with self.subTest(link):
                self.assertTrue((GUIDE.parent / link).resolve().exists())

    def test_links_inside_the_page_name_a_heading(self):
        slugs = {
            re.sub(r"[^\w\- ]", "", line.lstrip("#").strip().lower()).replace(" ", "-")
            for line in self.guide.splitlines()
            if line.startswith("#")
        }
        for anchor in re.findall(r"\]\(#([^)]+)\)", self.guide):
            with self.subTest(anchor):
                self.assertIn(anchor, slugs)


if __name__ == "__main__":
    unittest.main()
