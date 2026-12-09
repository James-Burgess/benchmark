"""Unit tests for vision_judge."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

AUDIT_DIR = Path(__file__).resolve().parent
if str(AUDIT_DIR) not in sys.path:
    sys.path.insert(0, str(AUDIT_DIR))

import vision_judge  # noqa: E402


class VisionJudgeTests(unittest.TestCase):
    def test_parse_judge_response_clamps_score(self) -> None:
        score, critique = vision_judge.parse_judge_response(
            '```json\n{"score": 11.4, "critique": "Clean layout."}\n```'
        )
        self.assertEqual(score, 10.0)
        self.assertEqual(critique, "Clean layout.")

    def test_parse_judge_response_rejects_non_json(self) -> None:
        with self.assertRaises(ValueError):
            vision_judge.parse_judge_response("looks great 8/10")


if __name__ == "__main__":
    unittest.main()
