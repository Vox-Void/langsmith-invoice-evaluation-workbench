import unittest

from receipt_smoke import CASES, baseline, candidate, decide


class ReceiptPair(unittest.TestCase):
    def test_partial(self):
        for target in baseline, candidate:
            self.assertEqual(target(CASES[0]["inputs"]), CASES[0]["expected"])

    def test_split(self):
        self.assertEqual(
            baseline(CASES[1]["inputs"]), {"route": "hold", "received": 80, "ids": ["GR-01"]}
        )
        self.assertEqual(candidate(CASES[1]["inputs"]), CASES[1]["expected"])

    def test_over_receipt(self):
        self.assertEqual(decide(100, [["GR-01", 101]])["route"], "manual_review")
