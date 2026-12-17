#!/usr/bin/env python3
"""Regenerate data/wiki_order.json and data/story_instances.json from Guild Wars 2 Wiki Special:Export files.

Usage: python3 scripts/extract_wiki_order.py [EXPORT.xml ...]
With no files, reads every source/wiki/*.xml.

Export the "... (achievements)" category pages. The output covers exactly the pages in the files
given, so pass every export in one run. A page given twice is taken from the later file.

Output: achievement id -> [category order, category id, row], where the first two come from the
page's {{Achievement category infobox}} and row is the 0-based position of its
{{Achievement table row}} on the page.

story_instances.json: achievement id -> [story quest name, finish only (1 or 0)], for the achievements
that belong to one story instance. Reads the exports and the public API (achievements, quests,
stories), and data/story_achievements.json.

story_instance_items.json: achievement id -> [[story quest name or "", item name], ...], one per API bit in
bit order, for achievements whose items name the instance each is found in, "Item (Instance)".
"""
import json
import pathlib
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
WIKI = DATA.parent / "source" / "wiki"
OUTPUT = DATA / "wiki_order.json"
INSTANCES = DATA / "story_instances.json"
ITEMS = DATA / "story_instance_items.json"
API = "https://api.guildwars2.com/v2/"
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


def table_rows(pages):
    """Achievement id -> {parameter: value} of its {{Achievement table row}}."""
    result = {}
    for title in sorted(pages):
        for row in ROW.split(pages[title])[1:]:
            values = {}
            for found in re.finditer(r"^\s*\|\s*([a-z ]+?)\s*=(.*?)(?=^\s*\|\s*[a-z ]+?\s*=|^\}\}|\Z)", row, re.M | re.S):
                values.setdefault(found.group(1), found.group(2).strip())
            if values.get("id", "").isdigit():
                result.setdefault(int(values["id"]), values)
    return result


def plain(text):
    """Wiki or API text without links, comments and markup."""
    text = re.sub(r"<!--.*?-->|\{\{sic[^}]*\}\}|</?c[^>]*>", "", text or "", flags=re.S)
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", text)
    return re.sub(r"<br\s*/?>", "\n", text).replace("\u2019", "'").strip()


def key(name):
    """A name as compared: no chapter number, quotes, end punctuation or leading "The"."""
    name = re.sub(r"^\d+\.\s*", "", plain(name)).strip().strip('"').rstrip(".!").strip().lower()
    return re.sub(r"^(?:prologue:\s*)?(?:the\s+)?", "", name)


def mentions(name, text):
    """Whether text names the quest. A short or one-word name has to be named as a mission."""
    name = re.sub(r"^\d+\.\s*", "", name).strip('"')
    if len(name) < 4:
        return False
    word = r"(?<!\w)%s(?!\w)" % re.escape(name)
    if len(name) >= 10 and " " in name:
        return re.search(word, text) is not None
    kind = r"(?:story )?(?:instance|chapter|mission)"
    return re.search(r'"%s"|%s %s|%s %s' % (word, word, kind, kind, word), text) is not None


FINISH = (
    re.compile(r"^Complete the (?:story chapter|story mission|mission) (.+?)(?: in Living World [^.]*)?\.$"),
    re.compile(r'^(?:Complete|Attend) (?:the )?"?(.+?)"? story instance\.$'),
    re.compile(r"^Complete the (.+?) vision\.$"),
)


# Done in the open world or a public instance, whatever instance the wiki page names.
PUBLIC = {
    # The Twisted Marionette
    1304, 1305, 1306, 1307, 1308, 1310, 1311, 1312, 1313, 1314, 5848, 5852, 5854, 5857, 5858, 6787,
    # The Dragonstorm encounter
    5689, 5690, 5694, 5695, 5696, 5699, 5701, 5702, 5707, 5710, 5966,
    # Meta-events in Dragon's End and Inner Nayos
    6171, 8148,
    # Kessex Hills and the Edge of the Mists
    1089, 1346, 6759, 6802,
}


# Playing the instance through always awards these, but the requirement's wording doesn't say so. Read one
# by one; anything with a condition, a count, a choice or an optional step stays off the list.
FINISH_IDS = {
    # Living World Season 1 story missions. Their Visions of the Past replays need a memento found first.
    539, 540, 541, 542, 543, 569, 663, 664, 666, 688, 815, 1100, 1131, 1345, 1508, 1510,
}


def instances(rows, achievements, quests, stories, links):
    """Achievement id -> [quest or story name, finish only]."""
    names = {}
    for story in stories:
        names[key(story["name"])] = story["name"]
    for quest in quests:
        names[key(quest["name"])] = quest["name"].strip()
    linked = {}
    for story, ids in links.items():
        for achievement in ids:
            linked.setdefault(achievement, []).extend(q["name"].strip() for q in quests if q["story"] == int(story))

    def named(text):
        # A page may point at a section: "Empty#Unruffled".
        text = plain(text).split("\n")[0].split("#")[0]
        tries = (text, text.split("\u2014")[0], re.sub(r"\s*\([^)]*\)$", "", text))
        return next((names[key(t)] for t in tries if key(t) in names), None)

    def place(achievement):
        row = rows.get(achievement["id"], {})
        requirement = plain(achievement["requirement"])
        description = plain(achievement["description"])
        # A link into a category page isn't an instance.
        link = row.get("page", "")
        page = None if "(achievements)" in link else named(link)
        # "Attend ..." is finished by being there.
        attend = 1 if requirement.startswith("Attend ") else 0

        for pattern in FINISH:
            found = pattern.match(requirement)
            if found and (named(found.group(1)) or page):
                return [named(found.group(1)) or page, 1]

        journal = re.match(r"Journal:\s*(.+?)(\s+Completed?)?\s*$", description)
        if journal and named(journal.group(1)):
            own = key(journal.group(1)) == key(achievement["name"])
            return [named(journal.group(1)), 1 if own or journal.group(2) else 0]

        for text in (description, plain(row.get("flavor", ""))):
            found = re.search(r"(?:Story|Required) Instance:\s*([^\n]+)", text)
            if found:
                name = named(found.group(1)) or page
                return [name, attend] if name else None

        completes = re.match(r"Complete (?:the )?(.+?)\.$", requirement)
        if completes and key(completes.group(1)) == key(achievement["name"]) and named(completes.group(1)):
            return [named(completes.group(1)), 1]

        # A "storyline" or "episode" is the whole release, even where an instance shares its name, and
        # a fractal is a replay outside the story.
        if re.search(r"\bstoryline\b|\bepisode\b|\bfractal\b", requirement):
            return None

        if page:
            return [page, attend]

        # Last: one instance of a linked story, named in the text.
        candidates = set(linked.get(achievement["id"], []))
        found = {name for name in candidates if mentions(name, requirement)}
        if len(found) != 1:
            return None
        # A second quest named in passing, however short, means it isn't tied to one.
        name = found.pop()
        rest = requirement.replace(name, "")
        if any(re.search(r"(?<!\w)%s(?!\w)" % re.escape(other), rest) for other in set(names.values()) - {name}):
            return None
        return [name, attend]

    result = {}
    for achievement in achievements:
        meta = "CategoryDisplay" in achievement.get("flags", []) or rows.get(achievement["id"], {}).get("type") == "meta"
        placed = None if meta or achievement["id"] in PUBLIC else place(achievement)
        if placed:
            # A completed journal entry, or one named like the achievement, is the finish, wherever its
            # name led.
            journal = re.match(r"Journal:\s*(.+?)(\s+Completed?)?[\s.]*$", plain(achievement["description"]))
            done = journal and (journal.group(2) or key(journal.group(1)) == key(achievement["name"]))
            result[str(achievement["id"])] = [placed[0], 1] if done or achievement["id"] in FINISH_IDS else placed
    return result


def parenthetical(text):
    """("Item", "Instance") from "Item (Instance)", or (text, "") where it doesn't end in brackets."""
    text = text.strip()
    if text.endswith(")"):
        depth = 0
        for start in range(len(text) - 1, -1, -1):
            depth += {")": 1, "(": -1}.get(text[start], 0)
            if not depth:
                return text[:start].strip(), text[start + 1:-1].strip()
    return text, ""


def instance_items(rows, achievements, quests, placed):
    """Achievement id -> [[quest name or "", item name] per bit], where at least one item names a quest."""
    names = {key(quest["name"]): quest["name"].strip() for quest in quests}

    def only(candidates):
        found = {names[key(c)] for c in candidates if key(c) in names}
        return found.pop() if len(found) == 1 else None

    result = {}
    for achievement in achievements:
        row = rows.get(achievement["id"], {})
        meta = "CategoryDisplay" in achievement.get("flags", []) or row.get("type") == "meta"
        # One already placed whole in an instance stays as it is.
        if meta or achievement["id"] in PUBLIC or str(achievement["id"]) in placed:
            continue

        # What the wiki row's objectives link each bracketed name to: "([[Connecting the Pieces|Aether Escape]])".
        linked = {}
        for line in row.get("objectives", "").split("\n"):
            raw = parenthetical(line)[1]
            targets = [re.sub(r"\s*\(story\)$", "", t) for t in re.findall(r"\[\[([^\]|#]+)", raw)]
            if only(targets):
                linked[key(parenthetical(plain(line))[1])] = only(targets)

        items = []
        for bit in achievement.get("bits") or []:
            item, place = parenthetical(plain(bit.get("text")))
            # "The Dead End Bar\u2014Hard Boiled" is a hub, then the instance.
            name = only([place]) or only(place.split("\u2014")) or linked.get(key(place)) if place else None
            items.append([name or "", item if name else plain(bit.get("text"))])
        if any(name for name, _ in items):
            result[str(achievement["id"])] = items
    return result


def fetch(path):
    with urllib.request.urlopen(API + path, timeout=60) as response:
        return json.load(response)


def fetch_achievements():
    ids = fetch("achievements")
    result = []
    for start in range(0, len(ids), 200):
        result += fetch("achievements?ids=" + ",".join(map(str, ids[start:start + 200])))
    return result


def main(paths):
    paths = paths or sorted(str(path) for path in WIKI.glob("*.xml"))
    if not paths:
        sys.exit(__doc__)
    pages = read_pages(paths)
    result = extract(pages)
    if not result:
        sys.exit("no achievement rows found; " + str(OUTPUT) + " left as it was")
    OUTPUT.write_text(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print("%d achievements -> %s" % (len(result), OUTPUT))

    links = json.loads((DATA / "story_achievements.json").read_text(encoding="utf-8"))
    rows, achievements, quests = table_rows(pages), fetch_achievements(), fetch("quests?ids=all")
    placed = instances(rows, achievements, quests, fetch("stories?ids=all"), links)
    INSTANCES.write_text(json.dumps(placed, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print("%d achievements (%d finish only) -> %s" % (len(placed), sum(v[1] for v in placed.values()), INSTANCES))

    items = instance_items(rows, achievements, quests, placed)
    ITEMS.write_text(json.dumps(items, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print("%d achievements -> %s" % (len(items), ITEMS))


if __name__ == "__main__":
    main(sys.argv[1:])
