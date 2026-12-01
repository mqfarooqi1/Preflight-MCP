import tempfile
import unittest
from pathlib import Path

from preflight_mcp.engine import Reviews


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Reviews(Path(self.tmp.name) / "reviews.sqlite3")
        self.map = dict(trigger="ticket arrives", data="support policy", actions="draft", approval="reviewer", recovery="disable rule")

    def start(self, **overrides):
        return self.db.start("Support", "customer_support", self.map | overrides)

    def test_evidence_and_human_decision_are_separate(self):
        review = self.start()
        key = review["id"]
        self.assertEqual(self.db.report(key)["recommendation"], "blocked")
        for item in review["checks"]:
            self.db.answer(key, item["id"], "Alice", "Control documented")
            with self.assertRaises(ValueError):
                self.db.result(key, item["id"], "passed", "")
            self.db.result(key, item["id"], "passed", "ticket-123")
        self.assertEqual(self.db.report(key)["recommendation"], "ready for review")
        self.assertIsNone(self.db.report(key)["decision"])
        self.db.decide(key, "Alice", "approve", "Reviewed test evidence")
        self.assertEqual(self.db.report(key)["decision"]["decision"], "approve")
        self.assertIn("ticket-123", self.db.markdown(key))

    def test_followup_and_revision(self):
        review = self.start()
        key = review["id"]
        question = self.db.next(key)
        self.db.answer(key, question["id"], "Alice", "Manager approves")
        self.assertEqual(self.db.next(key)["id"], question["id"])
        self.assertIn("test", self.db.next(key)["stage"])
        self.db.result(key, question["id"], "passed", "test-run-42")
        revised = self.db.revise(key, self.map | {"actions": "send"})
        self.assertNotEqual(key, revised["id"])
        self.assertEqual(revised["changes"], ["actions"])
        self.assertEqual(self.db.report(key)["checks"][0]["evidence"], "test-run-42")
        self.assertIsNone(revised["checks"][0]["outcome"])
