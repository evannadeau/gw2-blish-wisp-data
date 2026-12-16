#!/usr/bin/env python3
"""Regenerate data/wiki_order.json from Guild Wars 2 Wiki Special:Export files.

Usage: python3 scripts/extract_wiki_order.py EXPORT.xml [EXPORT.xml ...]

Export the "... (achievements)" category pages. The output covers exactly the pages in the files
given, so pass every export in one run. A page given twice is taken from the later file.

Output: achievement id -> [category order, category id, row], where the first two come from the
page's {{Achievement category infobox}} and row is the 0-based position of its
{{Achievement table row}} on the page.
"""
import json
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

OUTPUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "wiki_order.json"
INFOBOX = re.compile(r"\{\{\s*Achievement category infobox(.*?)\n\}\}", re.I | re.S)
ROW = re.compile(r"\{\{\s*Achievement table row\b", re.I)


def read_pages(paths):
    """Page title -> wikitext."""
    pages = {}
    for path in paths:
        for page in ET.parse(path).getroot().findall("{*}page"):
            pages[page.findtext("{*}title")] = page.findtext("{*}revision/{*}text") or ""
    return pages


def field(text, name):
    """The number in "| name = 123", or None."""
    found = re.search(r"\|\s*%s\s*=\s*(-?\d+(?:\.\d+)?)" % name, text)
    if not found:
        return None
    value = float(found.group(1))
    return int(value) if value.is_integer() else value


def extract(pages):
    result = {}
    for title in sorted(pages):
        text = pages[title]
        rows = ROW.split(text)[1:]
        if not rows:
            continue
        infobox = INFOBOX.search(text)
        order = field(infobox.group(1), "order") if infobox else None
        category = field(infobox.group(1), "id") if infobox else None
        if order is None or category is None:
            print("warning: no infobox order/id on " + title, file=sys.stderr)
        # A row without an id still takes up its position.
        for position, row in enumerate(rows):
            achievement = field(row, "id")
            if achievement is not None:
                result.setdefault(str(achievement), [order or 0, category or 0, position])
    return result


def main(paths):
    if not paths:
        sys.exit(__doc__)
    result = extract(read_pages(paths))
    if not result:
        sys.exit("no achievement rows found; " + str(OUTPUT) + " left as it was")
    OUTPUT.write_text(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print("%d achievements -> %s" % (len(result), OUTPUT))


if __name__ == "__main__":
    main(sys.argv[1:])
