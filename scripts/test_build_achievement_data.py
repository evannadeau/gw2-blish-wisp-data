#!/usr/bin/env python3
"""Tests for build_achievement_data.py. Run: python3 -m unittest scripts/test_build_achievement_data.py"""
import pathlib
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_achievement_data as b  # noqa: E402

NAMES = {"Item": {10: "Red Gem", 11: "Blue Gem"}, "Skin": {}, "Minipet": {}, "Title": {7: "The Hunter"}}
EMPTY_REWARD = {"TypeDiscriminator": 0, "TypeValue": {}}


def entry(**changes):
    result = {"Id": 1, "Name": " Old Name\n", "Link": "/wiki/Old", "HasLink": True, "Prerequisite": None,
              "Title": {"Title": ""}, "Reward": EMPTY_REWARD, "Cite": "^ note",
              "Description": {"TypeDiscriminator": 0, "TypeValue": {"GameText": "<a href=\"/wiki/X\">Old</a> text", "GameHint": ""}}}
    result.update(changes)
    return result


def api(**changes):
    result = {"id": 1, "name": "New Name", "description": "A hint.", "requirement": "Do  things.", "tiers": [{"count": 5, "points": 1}]}
    result.update(changes)
    return result


class Links(unittest.TestCase):
    def test_wiki_url(self):
        self.assertEqual(b.wiki_url("Lion's Arch (zone)#Some Part"), "/wiki/Lion%27s_Arch_(zone)#Some_Part")
        self.assertEqual(b.wiki_url("#achievement1", "A Page (achievements)"), "/wiki/A_Page_(achievements)#achievement1")
        self.assertEqual(b.wiki_url("bounty"), "/wiki/Bounty")
        self.assertEqual(b.wiki_url(""), "")

    def test_clean(self):
        self.assertEqual(b.clean("Metrica: {{waypoint|Camp Waypoint}} <!-- x -->"), "Metrica: Camp Waypoint")
        self.assertEqual(b.clean("Beach{{sic|Beech}}: [[Hut|a hut]]"), "Beach: a hut")


class Serialising(unittest.TestCase):
    def test_escapes_like_system_text_json(self):
        text = b.serialise([{"a": "<b href=\"x\">it's & \u2014</b> \\"}]).decode("ascii")
        self.assertIn('"\\u003Cb href=\\u0022x\\u0022\\u003Eit\\u0027s \\u0026 \\u2014\\u003C/b\\u003E \\\\"', text)


class Building(unittest.TestCase):
    def test_new_entry_from_api_with_wiki_links(self):
        achievement = api(bits=[{"type": "Text", "text": "Tufani"}, {"type": "Text", "text": "Ilani"}], rewards=[{"type": "Title", "id": 7}, {"type": "Item", "id": 10, "count": 1}])
        row = {"page": "Honorary Olmakhan", "objectives": "[[Tufani]]\n[[Ilani (NPC)|Ilani]]"}
        built = b.build(achievement, row, "Cat (achievements)", {1: achievement}, NAMES)
        self.assertEqual(built["Link"], "/wiki/Honorary_Olmakhan")
        self.assertEqual(built["Title"], {"Title": "The Hunter"})
        self.assertEqual(built["Reward"]["TypeValue"]["Id"], 10)
        self.assertEqual(built["Description"]["TypeDiscriminator"], 1)
        self.assertEqual(built["Description"]["TypeValue"]["EntryList"],
                         [{"DisplayName": "Tufani", "Link": "/wiki/Tufani"}, {"DisplayName": "Ilani", "Link": "/wiki/Ilani_(NPC)"}])
        self.assertEqual(built["Description"]["TypeValue"]["GameText"], "Do 5 things.")

    def test_collection_rows_follow_bit_order_and_carry_item_ids(self):
        achievement = api(bits=[{"type": "Item", "id": 11}, {"type": "Item", "id": 10}])
        built = b.build(achievement, {"collection": "Red Gem\nBlue Gem"}, "", {1: achievement}, NAMES)
        rows = built["Description"]["TypeValue"]["EntryList"]
        self.assertEqual([(r["DisplayName"], r["Id"], r["Link"]) for r in rows], [("Blue Gem", 11, "/wiki/Blue_Gem"), ("Red Gem", 10, "/wiki/Red_Gem")])

    def test_no_page_links_to_a_search(self):
        built = b.build(api(name="A & B"), {}, "", {}, NAMES)
        self.assertEqual(built["Link"], "/index.php?title=Special:Search&go=Go&search=A%20%26%20B")
        self.assertEqual(built["Description"]["TypeDiscriminator"], 0)

    def test_bits_with_no_name_fall_back_to_the_wiki_row(self):
        achievement = api(bits=[{}, {}])
        built = b.build(achievement, {"objectives": "[[One]]\n[[Two]]"}, "", {1: achievement}, NAMES)
        self.assertEqual([r["DisplayName"] for r in built["Description"]["TypeValue"]["EntryList"]], ["One", "Two"])


class Merging(unittest.TestCase):
    def merged(self, old, achievement, row=None):
        counts = __import__("collections").Counter()
        return b.merge(old, achievement, row or {}, "", {achievement["id"]: achievement}, NAMES, counts), counts

    def test_keeps_wiki_content_and_takes_the_api_name(self):
        merged, _ = self.merged(entry(), api())
        self.assertEqual(merged["Name"], "New Name")
        self.assertEqual(merged["Link"], "/wiki/Old")
        self.assertEqual(merged["Cite"], "^ note")
        self.assertEqual(merged["Description"]["TypeValue"]["GameText"], "<a href=\"/wiki/X\">Old</a> text")

    def test_fills_blanks_only(self):
        achievement = api(rewards=[{"type": "Title", "id": 7}, {"type": "Item", "id": 10, "count": 1}])
        merged, counts = self.merged(entry(Link="", HasLink=False), achievement, {"page": "New Page"})
        self.assertEqual((merged["Link"], merged["HasLink"]), ("/wiki/New_Page", True))
        self.assertEqual(merged["Title"], {"Title": "The Hunter"})
        self.assertEqual(merged["Description"]["TypeValue"]["GameHint"], "A hint.")
        kept, _ = self.merged(entry(Title={"Title": "Mine"}), achievement)
        self.assertEqual(kept["Title"], {"Title": "Mine"})

    def test_placeholder_api_name_is_not_taken(self):
        merged, _ = self.merged(entry(Id=6644), api(id=6644, name="Using Food Consumables"))
        self.assertEqual(merged["Name"], " Old Name\n")

    def test_missing_rows_are_appended_after_the_old_ones(self):
        old = entry(Description={"TypeDiscriminator": 1, "TypeValue": {"EntryList": [{"DisplayName": "A", "Link": "/wiki/A"}], "GameText": "t", "GameHint": ""}})
        achievement = api(bits=[{"type": "Text", "text": "A"}, {"type": "Text", "text": "B"}])
        merged, counts = self.merged(old, achievement)
        self.assertEqual([r["DisplayName"] for r in merged["Description"]["TypeValue"]["EntryList"]], ["A", "B"])
        self.assertEqual(merged["Description"]["TypeValue"]["EntryList"][0]["Link"], "/wiki/A")
        self.assertEqual(counts["rows appended"], 1)

    def test_rows_that_do_not_pair_with_bits_are_left_alone(self):
        old = entry(Description={"TypeDiscriminator": 1, "TypeValue": {"EntryList": [{"DisplayName": "Z", "Link": ""}], "GameText": "t", "GameHint": ""}})
        merged, counts = self.merged(old, api(bits=[{"type": "Text", "text": "A"}, {"type": "Text", "text": "B"}]))
        self.assertEqual(len(merged["Description"]["TypeValue"]["EntryList"]), 1)
        self.assertEqual(counts["rows short of the API, left alone"], 1)

    def test_no_rows_take_the_api_bits(self):
        merged, _ = self.merged(entry(), api(bits=[{"type": "Text", "text": "A"}]))
        self.assertEqual(merged["Description"]["TypeDiscriminator"], 1)
        self.assertEqual(merged["Description"]["TypeValue"]["GameText"], "<a href=\"/wiki/X\">Old</a> text")


class Assembling(unittest.TestCase):
    def test_order_retired_reused_and_a_second_run(self):
        snapshot = [entry(Id=1), entry(Id=2, Name="Retired"), entry(Id=9995, Name="Other thing")]
        achievements = {1: api(), 9995: api(id=9995, name="Now this"), 3: api(id=3, name="Fresh"), 2000: api(id=2000, name="Fresh 2")}
        first, counts = b.assemble(snapshot, snapshot, achievements, {}, NAMES)
        self.assertEqual([e["Id"] for e in first], [1, 2, 9995, 3, 2000])
        self.assertEqual(first[1], snapshot[1])
        self.assertEqual(first[2]["Name"], "Now this")
        self.assertEqual((counts["carried over"], counts["retired, kept"], counts["added"], counts["reused id, rebuilt"]), (1, 1, 2, 1))
        second, _ = b.assemble(snapshot, first, achievements, {}, NAMES)
        self.assertEqual(second, first)

    def test_an_id_retired_since_the_snapshot_is_kept(self):
        snapshot = [entry(Id=1)]
        first, _ = b.assemble(snapshot, snapshot, {1: api(), 5: api(id=5)}, {}, NAMES)
        later, _ = b.assemble(snapshot, first, {1: api()}, {}, NAMES)
        self.assertEqual([e["Id"] for e in later], [1, 5])


if __name__ == "__main__":
    unittest.main()
