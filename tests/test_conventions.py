"""docs/CONVENTIONS.md and README.md keep up with the files they describe. Run: python -m unittest discover -s tests"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "CONVENTIONS.md"
README = ROOT / "README.md"


def anchors(page: str) -> set[str]:
    """What GitHub calls the headings of a Markdown page in its addresses (``#...``)."""
    return {
        re.sub(r"[^\w\- ]", "", line.lstrip("#").strip().lower()).replace(" ", "-")
        for line in page.splitlines()
        if line.startswith("#")
    }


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

    def test_package_json_pins_its_tools_and_the_guide_leaves_their_numbers_to_it(self):
        """Dependabot raises them and automerge.yml merges that by itself: a number in the guide would stop it."""
        tools = json.loads((ROOT / "package.json").read_text("utf-8"))["devDependencies"]
        for name, version in tools.items():
            with self.subTest(name):
                self.assertRegex(version, r"^\d+\.\d+\.\d+$", "pin the exact version")
                self.assertNotIn(version, self.guide)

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
        for anchor in re.findall(r"\]\(#([^)]+)\)", self.guide):
            with self.subTest(anchor):
                self.assertIn(anchor, anchors(self.guide))

    def test_the_rules_for_python_and_the_runners_are_the_ones_in_the_files(self):
        version = re.search(r"^target-version = .+$", (ROOT / "ruff.toml").read_text("utf-8"), re.M)[0]
        self.assertEqual(set(re.findall(r"target-version = \"\w+\"", self.guide)), {version})
        used = {
            runner
            for workflow in (ROOT / ".github" / "workflows").glob("*.yml")
            for runner in re.findall(r"(?:ubuntu|windows)-[\d.]+(?:-arm)?", workflow.read_text("utf-8"))
        }
        self.assertLessEqual(set(re.findall(r"(?:ubuntu|windows)-(?:[\d.]+(?:-arm)?|latest)", self.guide)), used)


class ReadmeTest(unittest.TestCase):
    def setUp(self):
        self.readme = README.read_text(encoding="utf-8")
        table = self.readme.split("\n## 構成\n")[1].split("\n## ")[0]
        self.rows = [re.findall(r"`([^`]+)`", line.split("|")[1]) for line in table.splitlines() if "| `" in line]

    def test_links_lead_somewhere(self):
        for link in re.findall(r"\]\((?!https?:)([^)]+)\)", self.readme):
            file, _, anchor = link.partition("#")
            with self.subTest(link):
                self.assertTrue((ROOT / file).exists())
                if anchor and not file:
                    self.assertIn(anchor, anchors(self.readme))

    def test_the_table_of_files_names_what_is_there(self):
        """A row's later names are in the folder of its first (``homepage/split.py``, ``handover.py``)."""
        self.assertGreater(len(self.rows), 10)
        for first, *others in self.rows:
            for name in (first, *(str(Path(first).parent / other) for other in others)):
                with self.subTest(name):
                    self.assertTrue((ROOT / name).exists() or (ROOT / Path(name).name).exists() or name == "instance/")

    def test_every_module_has_its_place_in_the_table(self):
        named = {Path(name).name for row in self.rows for name in row}
        modules = {file.name for file in (ROOT / "homepage").glob("*.py")} - {"__main__.py"}  # python -m homepage
        self.assertEqual(modules - named, set())


if __name__ == "__main__":
    unittest.main()
