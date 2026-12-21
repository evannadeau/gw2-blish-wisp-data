#!/usr/bin/env python3
"""Tests for build_story_journal.py. Run: python3 -m unittest scripts/test_build_story_journal.py"""
import pathlib
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_story_journal as s  # noqa: E402


class StoryJournalIds(unittest.TestCase):
    def test_takes_only_the_story_journal_groups_categories(self):
        groups = [{"name": "Story Journal", "categories": [1, 2]}, {"name": "General", "categories": [3]}]
        categories = [{"id": 1, "achievements": [30, 10]}, {"id": 2, "achievements": [10, 20]}, {"id": 3, "achievements": [99]}]
        self.assertEqual(s.story_journal_ids(groups, categories), [10, 20, 30])

    def test_no_group_gives_nothing(self):
        self.assertEqual(s.story_journal_ids([{"name": "General", "categories": [1]}], [{"id": 1, "achievements": [5]}]), [])


if __name__ == "__main__":
    unittest.main()
