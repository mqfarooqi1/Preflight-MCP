import re
import unittest
from pathlib import Path


class SkillPackTests(unittest.TestCase):
    def test_skill_metadata_and_relative_handoffs(self):
        root = Path(__file__).resolve().parents[1] / "skills"
        expected = {"preflight", "preflight-scope", "preflight-challenge",
                    "preflight-verify", "preflight-handoff", "preflight-compare"}
        skills = {path.parent.name: path for path in root.glob("*/SKILL.md")}
        skill_paths = {path.resolve() for path in skills.values()}
        self.assertEqual(set(skills), expected)
        for name, path in skills.items():
            with self.subTest(skill=name):
                body = path.read_text(encoding="utf-8")
                metadata = re.match(r"^---\nname: ([\w-]+)\ndescription: (.+)\n---\n", body)
                self.assertIsNotNone(metadata)
                self.assertEqual(metadata[1], name)
                self.assertLessEqual(len(metadata[2]), 1024)
                links = re.findall(r"\]\((\.\./[^)]+)\)", body)
                self.assertTrue(links)
                for link in links:
                    self.assertIn((path.parent / link).resolve(), skill_paths)
