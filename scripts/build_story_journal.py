#!/usr/bin/env python3
"""Rebuild data/story_journal_achievements.json from the public API.

Usage: python3 scripts/build_story_journal.py

Reads /v2/achievements/groups, takes the "Story Journal" group, and lists every achievement id in its
categories (/v2/achievements/categories). Output: a sorted JSON array of ids. Wisp's Hide story items
button turns off the Pathing categories tagged with one of these ids. Living World map achievements are
in it because the API files them under the episode; so are mastery insights, which Wisp skips by name.
"""
import json
import sys

from extract_wiki_order import DATA, fetch

OUTPUT = DATA / "story_journal_achievements.json"
GROUP = "Story Journal"


def story_journal_ids(groups, categories):
    """Achievement ids in the categories of the group named GROUP, sorted. Empty if there is no such group."""
    wanted = set()
    for group in groups:
        if group.get("name") == GROUP:
            wanted.update(group.get("categories", []))
    ids = set()
    for category in categories:
        if category.get("id") in wanted:
            ids.update(category.get("achievements", []))
    return sorted(ids)


def main():
    groups = fetch("achievements/groups?ids=all")
    category_ids = sorted({c for g in groups if g.get("name") == GROUP for c in g.get("categories", [])})
    if not category_ids:
        sys.exit("no %r group in the API; %s left as it was" % (GROUP, OUTPUT))
    categories = fetch("achievements/categories?ids=" + ",".join(map(str, category_ids)))
    ids = story_journal_ids(groups, categories)
    if not ids:
        sys.exit("no achievements found; %s left as it was" % OUTPUT)
    OUTPUT.write_text(json.dumps(ids, separators=(",", ":")) + "\n", encoding="utf-8")
    print("%d achievements in %d categories -> %s" % (len(ids), len(categories), OUTPUT))


if __name__ == "__main__":
    main()
