#!/usr/bin/env python3
"""Rebuild data/achievement_data.json from the public API and Guild Wars 2 Wiki Special:Export files.

Usage: python3 scripts/build_achievement_data.py [EXPORT.xml ...]
With no files, reads every source/wiki/*.xml (the category pages and the achievement pages exported from the wiki).

Every achievement the API lists gets an entry. An entry that was in the old snapshot (the file as of
commit SNAPSHOT) keeps what the snapshot had: links, game text and hint with their wiki markup,
objective rows, rewards, titles, prerequisites and cites. The API supplies its name, and blanks are
filled from the API and the exports. Other entries are built from the API, with links, reward tiers
and titles from the exports. Achievements the API no longer lists are kept as they were.

Writes data/achievement_data.json and, when that changes, raises Version in data/version.json.
"""
import collections
import hashlib
import html
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.parse

from extract_wiki_order import DATA, ROW, WIKI, fetch, fetch_achievements, plain, read_pages

OUTPUT = DATA / "achievement_data.json"
VERSION = DATA / "version.json"
# The last commit where the file was the old third-party snapshot, byte for byte.
SNAPSHOT = "b189fce86083ee056be5b15f809a58c0f821d051"

# The API lists these with another achievement's name and no text; the wiki still has them.
PLACEHOLDERS = {6644, 6673}
# Ids the game has since given to a different achievement, so the snapshot's entry is about another one.
REUSED = {9995}

WIKILINK = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")


def table_rows(pages):
    """Achievement id -> ({parameter: value} of its {{Achievement table row}}, page title)."""
    result = {}
    for title in sorted(pages):
        for row in ROW.split(pages[title])[1:]:
            values = {}
            for found in re.finditer(r"^\s*\|\s*([a-z ]+?)\s*=(.*?)(?=^\s*\|\s*[a-z ]+?\s*=|^\}\}|\Z)", row, re.M | re.S):
                values.setdefault(found.group(1), found.group(2).strip())
            if values.get("id", "").isdigit():
                result.setdefault(int(values["id"]), (values, title))
    return result


def clean(text):
    """A line of wikitext as it reads on the page."""
    text = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->|\{\{sic[^{}]*\}\}", "", text or "", flags=re.S)
    text = plain(re.sub(r"\{\{[^|{}]*\|([^|{}]*)[^{}]*\}\}", r"\1", text))
    text = re.sub(r"\{\{[^{}]*\}\}|'{2,}|</?[a-z][^>]*>", "", text)
    return " ".join(html.unescape(text).split())


def wiki_url(target, page_title=""):
    """"/wiki/..." for a wikilink target, "" for none."""
    target = " ".join(html.unescape(target or "").split())
    if target.startswith("#"):
        target = page_title + target
    if not target:
        return ""
    target = (target[0].upper() + target[1:]).replace(" ", "_")
    return "/wiki/" + urllib.parse.quote(target, safe=";@$!*(),/:~-_.#")


def match_key(name):
    """Module's BitAlignmentMatcher.Normalize, plus the wiki's " (skin)" disambiguator."""
    name = " ".join((name or "").split())
    name = re.sub(r"\[\d+\]\s*$", "", name).rstrip()
    name = name[:-1].rstrip() if name.endswith(".") else name
    return re.sub(r" \((?:skin|miniature|mini)\)$", "", name.lower())


def wiki_lines(row, page_title):
    """(objective or collection rows as [(name, link)], True if they are a collection)."""
    collection = not row.get("objectives") and bool(row.get("collection"))
    result = []
    for line in re.sub(r"<!--.*?-->", "", row.get("collection" if collection else "objectives", ""), flags=re.S).split("\n"):
        name = clean(line)
        if not name:
            continue
        link = WIKILINK.search(line)
        # A collection line is an item's page name, which the template links itself.
        result.append((name, wiki_url(link.group(1), page_title) if link else wiki_url(line.strip(), page_title) if collection else ""))
    return result, collection


def bit_entries(bits, names, lines):
    """One row per API bit, in bit order, linked to the wiki line of the same name."""
    links = {}
    for name, link in lines:
        links.setdefault(match_key(name), link)

    result = []
    for position, bit in enumerate(bits):
        kind = bit.get("type")
        if kind in ("Item", "Skin", "Minipet"):
            label = "Miniature" if kind == "Minipet" else kind
            name = names[kind].get(bit["id"]) or "%s %d" % (label, bit["id"])
        else:
            name = bit.get("text") or ""
        link = links.get(match_key(clean(name)), "")
        # A text bit the wiki words differently, or has no name, takes the wiki row in the same place,
        # when the counts agree (as the module does when it pairs rows with bits).
        if kind in ("Text", None) and len(lines) == len(bits):
            link = link or lines[position][1]
            name = name or lines[position][0]
        result.append({"DisplayName": name, "Link": link, "Id": bit["id"] if kind == "Item" else 0})
    return result


def description(achievement, row, page_title, names):
    """The TypeDiscriminator and EntryList for an achievement with no snapshot rows."""
    lines, collection = wiki_lines(row, page_title)
    bits = achievement.get("bits") or []
    if bits and any(bit.get("type") for bit in bits):
        entries = bit_entries(bits, names, lines)
        collection = any(bit.get("type") not in ("Text", None) for bit in bits)
    elif lines:
        entries = [{"DisplayName": name, "Link": link, "Id": 0} for name, link in lines]
    else:
        return 0, None

    if collection:
        return 2, [{"DisplayName": e["DisplayName"], "ImageUrl": "", "Link": e["Link"], "Id": e["Id"]} for e in entries]
    return 1, [{"DisplayName": e["DisplayName"], "Link": e["Link"]} for e in entries]


def missing_bits(entries, bits, names):
    """The bits the snapshot's rows lack, or None unless every row pairs with a different bit."""
    free = dict(enumerate(bits))

    def claim(found):
        for index, bit in free.items():
            if found(bit):
                del free[index]
                return True
        return False

    for entry in entries:
        name, item = match_key(entry["DisplayName"]), entry.get("Id", 0)
        if not (claim(lambda b: b.get("type") == "Text" and match_key(b.get("text")) == name)
                or item > 0 and claim(lambda b: b.get("type") == "Item" and b["id"] == item)
                or claim(lambda b: b.get("type") in ("Item", "Skin", "Minipet") and match_key(names[b["type"]].get(b["id"])) == name)):
            return None
    return list(free.values())


def label_html(text):
    """Plain API text as the module shows it (AchievementService.ToLabelHtml)."""
    text = re.sub(r"</?c(=[^>]*)?>", "", text or "", flags=re.I)
    if not text.strip():
        return ""
    lines = re.split(r"<br\s*/?>|\r?\n", text, flags=re.I)
    return "<br>".join(html.escape(line.strip()).replace("&#x27;", "&#39;") for line in lines).strip()


def game_text(achievement, row):
    requirement = achievement.get("requirement") or ""
    tiers = achievement.get("tiers")
    # The API leaves a double space where the game prints the count.
    if tiers and "  " in requirement:
        requirement = requirement.replace("  ", " %d " % tiers[-1]["count"], 1)
    return label_html(requirement) or label_html(clean(row.get("description", "")))


def item_reward(name, item_id, linked):
    return {"ImageUrl": "", "DisplayName": name, "ItemUrl": wiki_url(name) if linked else "", "Id": item_id}


def reward(achievement, row, names):
    items = [r["id"] for r in achievement.get("rewards") or [] if r["type"] == "Item"]
    ids = {names["Item"][i]: i for i in items if i in names["Item"]}

    tiers = []
    for line in row.get("tier rewards", "").split("\n"):
        parts = [part.strip() for part in line.split(";")]
        name = clean(parts[1]) if len(parts) > 1 else ""
        if name and parts[0].isdigit():
            tiers.append(dict(Tier=int(parts[0]), **item_reward(name, ids.get(name, 0), True)))
    if tiers:
        return {"TypeDiscriminator": 2, "TypeValue": {"Tiers": tiers}}

    named = clean(row.get("reward", ""))
    for name, item_id in ids.items():
        return {"TypeDiscriminator": 1, "TypeValue": item_reward(name, item_id, name == named)}
    if named:
        return {"TypeDiscriminator": 1, "TypeValue": item_reward(named, 0, True)}
    return {"TypeDiscriminator": 0, "TypeValue": {}}


def title(achievement, row, names):
    for found in achievement.get("rewards") or []:
        if found["type"] == "Title" and found["id"] in names["Title"]:
            return names["Title"][found["id"]]
    return clean(row.get("title", ""))


def prerequisite(achievement, achievements):
    found = [achievements[i]["name"].strip() for i in achievement.get("prerequisites") or [] if i in achievements]
    return ", ".join(found) or None


def build(achievement, row, page_title, achievements, names, search=True):
    """An entry for an achievement the snapshot lacks, linked to a wiki search where no page is known."""
    name = (achievement.get("name") or "").strip()
    kind, entries = description(achievement, row, page_title, names)
    value = {} if entries is None else {"EntryList": entries}
    value["GameText"] = game_text(achievement, row)
    value["GameHint"] = label_html(achievement.get("description")) or label_html(clean(row.get("flavor", "")))
    link = wiki_url(plain(row.get("page", "")))
    if not link and search:
        # No wiki page is known for it; the wiki's search goes straight to an exact title match. The same
        # link the module has made for an achievement missing from this file.
        link = "/index.php?title=Special:Search&go=Go&search=" + urllib.parse.quote(name, safe="")
    return {
        "Id": achievement["id"],
        "Name": name,
        "Link": link,
        "HasLink": bool(link),
        "Prerequisite": prerequisite(achievement, achievements),
        "Title": {"Title": title(achievement, row, names)},
        "Reward": reward(achievement, row, names),
        "Description": {"TypeDiscriminator": kind, "TypeValue": value},
        "Cite": None,
    }


def merge(old, achievement, row, page_title, achievements, names, counts):
    """The snapshot entry with the API's name and its blanks filled."""
    new = build(achievement, row, page_title, achievements, names, search=False)
    entry = dict(old)

    if achievement["id"] not in PLACEHOLDERS and new["Name"]:
        if " ".join(old["Name"].split()) != new["Name"]:
            counts["name changed"] += 1
        entry["Name"] = new["Name"]

    if not old["Link"] and new["Link"]:
        entry["Link"], entry["HasLink"] = new["Link"], True
        counts["Link filled"] += 1
    for field, empty in (("Prerequisite", None), ("Title", {"Title": ""}), ("Reward", {"TypeDiscriminator": 0, "TypeValue": {}})):
        if old[field] == empty and new[field] != empty:
            entry[field] = new[field]
            counts[field + " filled"] += 1

    value = dict(old["Description"]["TypeValue"])
    kind = old["Description"]["TypeDiscriminator"]
    for field in ("GameText", "GameHint"):
        if not value.get(field) and new["Description"]["TypeValue"][field]:
            value[field] = new["Description"]["TypeValue"][field]
            counts[field + " filled"] += 1

    entries = value.get("EntryList") or []
    fresh = new["Description"]["TypeValue"].get("EntryList")
    bits = achievement.get("bits") or []
    if not entries and fresh:
        kind, value = new["Description"]["TypeDiscriminator"], dict(EntryList=fresh, GameText=value.get("GameText"), GameHint=value.get("GameHint"))
        counts["rows filled"] += 1
    elif entries and len(bits) > len(entries):
        lacking = missing_bits(entries, bits, names)
        if lacking is None:
            counts["rows short of the API, left alone"] += 1
        else:
            added = description(dict(achievement, bits=lacking), row, page_title, names)[1] or []
            # Appended, so the rows the objective tables are keyed against stay where they were.
            if kind == 2:
                added = [dict(DisplayName=e["DisplayName"], ImageUrl="", Link=e["Link"], Id=e.get("Id", 0)) for e in added]
            else:
                added = [dict(DisplayName=e["DisplayName"], Link=e["Link"]) for e in added]
            value["EntryList"] = entries + added
            counts["rows appended"] += 1

    entry["Description"] = {"TypeDiscriminator": kind, "TypeValue": value}
    return entry


def fetch_names(kind, ids):
    ids = sorted(set(ids))
    names = {}
    for start in range(0, len(ids), 200):
        try:
            found = fetch("%s?ids=%s" % (kind, ",".join(map(str, ids[start:start + 200]))))
        except urllib.error.HTTPError as error:
            if error.code != 404:  # none of the batch exists
                raise
            continue
        names.update((x["id"], x["name"]) for x in found)
    return names


def assemble(snapshot, current, achievements, rows, names):
    """The new file's entries: the snapshot's order, then new ids, then ids retired since the snapshot."""
    counts = collections.Counter()
    result, seen = [], set()

    def row_of(achievement_id):
        return rows.get(achievement_id, ({}, ""))

    for old in snapshot:
        achievement_id = old["Id"]
        seen.add(achievement_id)
        if achievement_id not in achievements:
            result.append(old)
            counts["retired, kept"] += 1
        elif achievement_id in REUSED:
            result.append(build(achievements[achievement_id], *row_of(achievement_id), achievements, names))
            counts["reused id, rebuilt"] += 1
        else:
            result.append(merge(old, achievements[achievement_id], *row_of(achievement_id), achievements, names, counts))
            counts["carried over"] += 1

    for achievement_id in sorted(set(achievements) - seen):
        result.append(build(achievements[achievement_id], *row_of(achievement_id), achievements, names))
        counts["added"] += 1

    for old in current:
        if old["Id"] not in achievements and old["Id"] not in seen:
            result.append(old)
            counts["retired, kept"] += 1

    return result, counts


def serialise(entries):
    """Laid out and escaped as System.Text.Json wrote the snapshot, so unchanged entries don't move."""
    text = json.dumps(entries, indent=2)

    def escape(found):
        code = found.group(1)
        if code == '"':
            return "\\u0022"
        return "\\u" + code[1:].upper() if code.startswith("u") else found.group(0)

    text = re.sub(r'\\(u[0-9a-f]{4}|.)', escape, text)
    for character in "<>&'+`":
        text = text.replace(character, "\\u%04X" % ord(character))
    return text.encode("ascii")


def main(paths):
    paths = paths or sorted(str(path) for path in WIKI.glob("*.xml"))
    if not paths:
        sys.exit(__doc__)
    rows = table_rows(read_pages(paths))
    if not rows:
        sys.exit("no achievement rows found; " + str(OUTPUT) + " left as it was")

    snapshot = json.loads(subprocess.check_output(
        ["git", "-C", str(DATA), "show", SNAPSHOT + ":data/achievement_data.json"]))
    current = json.loads(OUTPUT.read_text(encoding="utf-8"))
    achievements = {a["id"]: a for a in fetch_achievements()}

    wanted = collections.defaultdict(list)
    for achievement in achievements.values():
        for part in (achievement.get("bits") or []) + (achievement.get("rewards") or []):
            if part.get("type") in ("Item", "Skin", "Minipet", "Title"):
                wanted[part["type"]].append(part["id"])
    names = {kind: fetch_names(path, wanted[kind])
             for kind, path in (("Item", "items"), ("Skin", "skins"), ("Minipet", "minis"), ("Title", "titles"))}

    result, counts = assemble(snapshot, current, achievements, rows, names)
    data = serialise(result)
    for name, count in sorted(counts.items()):
        print("%6d %s" % (count, name))

    changed = data != OUTPUT.read_bytes()
    OUTPUT.write_bytes(data)
    print("%d entries -> %s%s" % (len(result), OUTPUT, "" if changed else " (unchanged)"))

    if changed:
        version = VERSION.read_text(encoding="utf-8")
        number = json.loads(version)["Version"]
        version = re.sub(r'("Version": )\d+', r"\g<1>%d" % (number + 1), version)
        version = re.sub(r'("AchievementDataMd5": ")\w+', r"\g<1>" + hashlib.md5(data).hexdigest().upper(), version)
        VERSION.write_bytes(version.encode("ascii"))
        print("version %d -> %s" % (number + 1, VERSION))


if __name__ == "__main__":
    main(sys.argv[1:])
