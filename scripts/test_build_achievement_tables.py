#!/usr/bin/env python3
"""Tests for build_achievement_tables.py. Run: python3 -m unittest scripts/test_build_achievement_tables.py"""
import collections
import pathlib
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_achievement_tables as t  # noqa: E402

OBJECTIVES = """Intro.
{{Objectives table header|map=true|location=true|col1=Closest landmark}}
{{Objectives table row|[[Tufani]] the [[Marmox]]|Spawns {{event|Run (Zone)}} near [[Hunting Grounds|the grounds]].|map=Tufani map.jpg|location=none|col1={{waypoint|Camp Waypoint}}}}
{{Objectives table row|Ilani: the thing|Seen by the lake.}}
|}
"""


def old_cell(kind, **value):
    return {"TypeDiscriminator": kind, "TypeValue": value}


def merge(old, wikitext, page="P"):
    html, meta = t.read(wikitext, page)
    return t.merge_cell(old, html, meta, collections.Counter())


class Reading(unittest.TestCase):
    def test_objectives_columns_and_rows(self):
        built = t.build(OBJECTIVES, "P")[0]
        self.assertEqual(built.columns, ["Number", "Objective", "Map", "Location", "Closest landmark", "Notes"])
        self.assertEqual(len(built.rows), 2)
        cells = [t.parse_cell(html) for html, _ in built.rows[0]]
        self.assertEqual([c["TypeDiscriminator"] for c in cells], [t.NUMBER, t.STRING, t.MAP, t.EMPTY, t.LINK, t.STRING])
        self.assertEqual(cells[2]["TypeValue"]["ImageLink"], "/wiki/File:Tufani_map.jpg")

    def test_unnamed_pictures_take_the_templates_default_file_name(self):
        built = t.build(OBJECTIVES, "P")[0]
        maps = [t.parse_cell(row[2][0])["TypeValue"]["ImageLink"] for row in built.rows]
        self.assertEqual(maps[1], "/wiki/File:Ilani-_the_thing_map.jpg")
        self.assertEqual(t.parse_cell(built.rows[1][3][0])["TypeValue"]["ImageLink"], "/wiki/File:Ilani-_the_thing_location.jpg")

    def test_first_table_decides(self):
        self.assertEqual(t.first_table("{{Collection table}}\n{{Objectives table header}}"), "collection table")
        self.assertIsNone(t.build("{{Collection table|notes=false}}", "P")[0])

    def test_numbered_parameter_is_positional(self):
        built = t.build("{{Objectives table header}}\n{{Objectives table row|1=Look here|It is there.}}", "P")[0]
        self.assertIn("Look here", built.rows[0][1][0])

    def test_notes_names_the_column_and_false_drops_it(self):
        self.assertEqual(t.build("{{Objectives table header|notes=Walkthrough}}", "P")[0].columns, ["Number", "Objective", "Walkthrough"])
        self.assertEqual(t.build("{{Objectives table header|notes=false}}", "P")[0].columns, ["Number", "Objective"])

    def test_wikitable_header_and_rows(self):
        text = "{| class=x\n|-\n! #\n! Where\n|-\n| 1 || [[Place]]\n|-\n| 2 || style=\"a\" | Elsewhere\n|}"
        built = t.build(text, "P")[0]
        self.assertEqual(built.columns, ["#", "Where"])
        self.assertEqual([[t.parse_cell(h)["TypeDiscriminator"] for h, _ in r] for r in built.rows], [[t.NUMBER, t.LINK], [t.NUMBER, t.STRING]])
        self.assertIn("Elsewhere", built.rows[1][1][0])

    def test_cell_typing_follows_the_third_party_parser(self):
        self.assertEqual(t.parse_cell("5 <a href=\"/wiki/X\">x</a>")["TypeDiscriminator"], t.NUMBER)
        self.assertEqual(t.parse_cell("<ul><li>a</li></ul>")["TypeDiscriminator"], t.EMPTY)
        self.assertEqual(t.parse_cell("<a href=\"/wiki/X\" title=\"X\">x</a>\n")["TypeValue"], {"Link": "/wiki/X", "Text": "X"})


class Merging(unittest.TestCase):
    def test_a_lookup_cell_keeps_the_snapshots_rendering(self):
        old = old_cell(t.STRING, Text='West of <span class="inline-icon"><img src="x"></span> <a href="/wiki/C" title="C">Camp Waypoint</a> <span class="gamelink" data-id="1"></span>.')
        self.assertIs(merge(old, "West of {{waypoint|Camp Waypoint}}."), old)

    def test_a_lookup_cell_naming_other_things_is_refused(self):
        old = old_cell(t.STRING, Text='<img src="x"> Elsewhere')
        with self.assertRaises(t.Reject):
            merge(old, "West of {{waypoint|Camp Waypoint}}.")

    def test_pictures_and_links_must_survive(self):
        with self.assertRaises(t.Reject):
            merge(old_cell(t.MAP, ImageLink="/wiki/File:A.jpg"), "")
        with self.assertRaises(t.Reject):
            merge(old_cell(t.STRING, Text='See <a href="/wiki/Gone" title="Gone">Gone</a>.'), "See it.")
        with self.assertRaises(t.Reject):
            merge(old_cell(t.NUMBER, Number=3), "4")

    def test_text_may_grow_but_not_shrink(self):
        grown = merge(old_cell(t.STRING, Text="Near the lake.\n"), "Near the lake. Dive down.")
        self.assertIn("Dive down", grown["TypeValue"]["Text"])
        with self.assertRaises(t.Reject):
            merge(old_cell(t.STRING, Text="Near the lake, behind the tree.\n"), "Near the lake.")

    def test_text_the_parser_would_drop_counts_as_lost(self):
        old = old_cell(t.STRING, Text="Day 1: first.")
        with self.assertRaises(t.Reject):
            merge(old, "''Day 1: first.''\n''Second.''")

    def test_an_empty_cell_may_gain_content(self):
        self.assertEqual(merge(old_cell(t.EMPTY), "New words")["TypeDiscriminator"], t.STRING)

    def test_unknown_template_is_refused(self):
        with self.assertRaises(t.Reject):
            merge(old_cell(t.EMPTY), "{{mystery|x}}")

    def test_table_needs_same_columns_and_rows(self):
        built = t.build(OBJECTIVES, "P")[0]
        old = {"ColumnNames": ["Number", "Objective"], "Entries": [[]] * 2}
        with self.assertRaises(t.Reject):
            t.compare(built, old, collections.Counter())
        old = {"ColumnNames": built.columns, "Entries": [[]]}
        with self.assertRaises(t.Reject):
            t.compare(built, old, collections.Counter())


class Assembling(unittest.TestCase):
    def achievement(self, rows):
        entries = [{"DisplayName": str(i), "Link": ""} for i in range(rows)]
        return {"Id": 9, "Name": "New", "Link": "/wiki/New", "HasLink": True,
                "Description": {"TypeDiscriminator": 1, "TypeValue": {"EntryList": entries}}}

    def test_new_table_needs_a_row_per_objective(self):
        pages = {"New": OBJECTIVES}
        tables, report, counts = t.assemble([], {9: self.achievement(2)}, pages)
        self.assertEqual([x["Id"] for x in tables], [9])
        tables, report, counts = t.assemble([], {9: self.achievement(3)}, pages)
        self.assertEqual(tables, [])
        self.assertIn("2 rows for 3 objectives", report[0])

    def test_section_links_are_not_added(self):
        achievement = self.achievement(2)
        achievement["Link"] = "/wiki/New#Part"
        self.assertEqual(t.assemble([], {9: achievement}, {"New": OBJECTIVES})[0], [])

    def test_failed_table_stays_as_the_snapshot_had_it(self):
        old = {"Name": "N", "Id": 9, "Link": "/wiki/New", "ColumnNames": ["Number"], "Entries": [[old_cell(t.NUMBER, Number=1)]]}
        tables, report, counts = t.assemble([old], {9: self.achievement(2)}, {"New": OBJECTIVES})
        self.assertIs(tables[0], old)
        self.assertEqual(counts["rebuilt"], 0)


if __name__ == "__main__":
    unittest.main()
