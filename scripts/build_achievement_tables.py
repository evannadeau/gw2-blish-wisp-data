#!/usr/bin/env python3
"""Rebuild data/achievement_tables.json from Guild Wars 2 Wiki Special:Export files (wikitext only).

Usage: python3 scripts/build_achievement_tables.py [EXPORT.xml ...]
With no files, reads every source/wiki/*.xml. Nothing is fetched.

The file holds one table per achievement: the first table on the achievement's wiki page, as the Wisp
module's Inspector reads it (the Map and Notes columns, one row per objective). It began as a byte copy
of a third-party snapshot made from the wiki's rendered HTML. The wikitext holds the same tables as
templates ({{Objectives table row}}) and plain wikitables, and this script converts those.

What the wikitext can't say, because a template looks it up on the wiki (a waypoint's zone and chat link,
an icon), is carried from the snapshot (the file as of commit SNAPSHOT), cell by cell, where the wikitext
names the same thing. Tables whose rows the wiki fills in from its own item data ({{Collection table}},
the Type, Subtype and hint columns) can't be read from wikitext at all and stay as the snapshot had them.

No regression: a table is rebuilt only where it is at least as good as the snapshot's. It needs the same
columns and the same number of rows, and every number, map image, link and picture the snapshot had must
survive. Any other table stays as the snapshot had it. A page the snapshot lacked is added where its table
has as many rows as the achievement has objectives. Everything is listed with its reason in
source/achievement_tables_report.txt.

Writes data/achievement_tables.json and, when that changes, raises Version in data/version.json.
"""
import collections
import hashlib
import html
import json
import pathlib
import re
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ET

from build_achievement_data import serialise

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUTPUT = DATA / "achievement_tables.json"
VERSION = DATA / "version.json"
REPORT = ROOT / "source" / "achievement_tables_report.txt"
WIKI = ROOT / "source" / "wiki"
# The last commit where the file was the old third-party snapshot, byte for byte.
SNAPSHOT = "3078eea54ec53abb2a4c7ed0cdd0730a0499322b"

NUMBER, COIN, ITEM, LINK, MAP, STRING, EMPTY = range(7)
EMPTY_CELL = {"TypeDiscriminator": EMPTY, "TypeValue": {}}
OMITTED = '<span class="inline-icon" data-omitted="1"></span>'


# --------------------------------------------------------------------------------------------------
# Wikitext

def read_pages(paths):
    """Page title -> wikitext. A page given twice is taken from the later file."""
    pages = {}
    for path in paths:
        for page in ET.parse(path).getroot().findall("{*}page"):
            pages[page.findtext("{*}title")] = page.findtext("{*}revision/{*}text") or ""
    return pages


def wiki_url(target, page_title=""):
    """"/wiki/..." for a wikilink target, "" for none."""
    target = " ".join(html.unescape(target or "").split())
    if target.startswith("#"):
        target = page_title + target
    if not target:
        return ""
    target = (target[0].upper() + target[1:]).replace(" ", "_")
    return "/wiki/" + urllib.parse.quote(target, safe=";@$!*(),/:~-_.#")


def match_braces(text, start):
    """Index after the "}}" closing the "{{" at start, or -1."""
    depth, i = 0, start
    while i < len(text):
        if text.startswith("{{", i):
            depth, i = depth + 1, i + 2
        elif text.startswith("}}", i):
            depth, i = depth - 1, i + 2
            if not depth:
                return i
        else:
            i += 1
    return -1


def split_args(body):
    """Split on the "|" outside {{ }} and [[ ]]."""
    out, cur, braces, links, i = [], [], 0, 0, 0
    while i < len(body):
        two = body[i:i + 2]
        if two in ("{{", "}}", "[[", "]]"):
            braces += {"{{": 1, "}}": -1}.get(two, 0)
            links += {"[[": 1, "]]": -1}.get(two, 0)
            cur.append(two)
            i += 2
        elif body[i] == "|" and not braces and not links:
            out.append("".join(cur))
            cur = []
            i += 1
        else:
            cur.append(body[i])
            i += 1
    out.append("".join(cur))
    return out


def templates(text):
    """(name, start, end, positional args, named args) of each top-level template, in order."""
    result, i = [], 0
    while True:
        start = text.find("{{", i)
        if start < 0:
            return result
        end = match_braces(text, start)
        if end < 0:
            return result
        parts = split_args(text[start + 2:end - 2])
        positional, named, numbered = [], {}, {}
        for part in parts[1:]:
            found = re.match(r"\s*([A-Za-z][\w ]*?)\s*=(.*)$", part, re.S)
            number = re.match(r"\s*(\d+)\s*=(.*)$", part, re.S)
            if found:
                named.setdefault(found.group(1).lower(), found.group(2).strip())
            elif number:
                numbered[int(number.group(1))] = number.group(2).strip()   # "1=text" is the first positional
            else:
                positional.append(part.strip())
        for index in sorted(numbered):
            positional.insert(min(index - 1, len(positional)), numbered[index])
        result.append((" ".join(parts[0].lower().replace("_", " ").split()), start, end, positional, named))
        i = end


# --------------------------------------------------------------------------------------------------
# Wikitext to HTML, as far as a table cell needs

# Templates that look something up on the wiki: what they show isn't in the wikitext.
LOOKUP_PLACE = {"waypoint", "point of interest", "poi", "vista", "heart", "mastery point", "hero point"}
LOOKUP_ICON = {"item icon", "skill icon", "effect", "achievement icon", "vendor"}
LOOKUP_OTHER = {"map link", "map icon", "event icon", "icon", "dialogue icon", "swiftness", "burning"}
LOOKUP_MONEY = {"currency", "coin", "gold", "karma", "astral acclaim", "gem"}
LINKED = {"event", "achievement", "collection achievement"}
TEXT = {"sic", "bug", "anomaly"}


class Cell:
    """What the wikitext of one cell uses that it can't spell out."""

    def __init__(self):
        self.lookups = []   # templates the wiki fills in
        self.unknown = []   # templates this script doesn't know


def anchor(target, text, page=""):
    target = html.unescape(target).strip()
    if "#" in target:
        base, _, fragment = target.partition("#")
        target = base.strip() + "#" + fragment.strip()
    return '<a href="%s" title="%s">%s</a>' % (html.escape(wiki_url(target, page), quote=True),
                                                html.escape(target.split("#")[0] or page, quote=True), text)


def strip_tags(text):
    return re.sub(r"<[^>]*>", "", text)


def render_template(name, positional, named, cell, page):
    args = [render(a, cell, page, block=False) for a in positional]
    plain = [html.unescape(strip_tags(a)).strip() for a in args]
    if name == "!":
        return "|"
    if name == "=":
        return "="
    if name == "anchor":
        return ""
    if name in TEXT:
        return args[0] if args else ""
    if name in LINKED and plain:
        cell.lookups.append(name)
        # An event shows its name without the bracketed place that tells two of the same name apart.
        shown = args[1] if len(args) > 1 and args[1] else re.sub(r"\s*\([^()]*\)$", "", args[0]) if name == "event" else args[0]
        return OMITTED + anchor(plain[0], shown, page)
    if name in LOOKUP_PLACE | LOOKUP_ICON:
        cell.lookups.append(name)
        if not plain:
            return OMITTED + anchor(name.title(), name.title(), page)
        if plain[0].isdigit():
            return OMITTED   # looked up by id
        shown = args[1] if name in LOOKUP_ICON and len(args) > 1 and args[1] else args[0]
        return OMITTED + anchor(plain[0], shown, page)
    if name in LOOKUP_MONEY:
        cell.lookups.append(name)
        return OMITTED
    if name in LOOKUP_OTHER:
        cell.lookups.append(name)
        return OMITTED
    cell.unknown.append(name)
    return ""


def render(text, cell, page, block=True):
    """Wikitext as the HTML the wiki shows for it in a table cell."""
    text = re.sub(r"<!--.*?-->|<ref[^>/]*/>|<ref[^>]*>.*?</ref>|</?(?:noinclude|includeonly|onlyinclude|nowiki)\s*>",
                  "", text, flags=re.S)
    held = []
    while True:
        found = templates(text)
        if not found:
            break
        name, start, end, positional, named = found[0]
        held.append(render_template(name, positional, named, cell, page))
        text = text[:start] + "\x00%d\x00" % (len(held) - 1) + text[end:]
    text = re.sub(r"\[\[Category:[^\]]*\]\]", "", text, flags=re.I)
    text = re.sub(r"\[\[(?:File|Image):([^|\]]+)[^\]]*\]\]", lambda m: file_html(m.group(1)), text, flags=re.I)

    def link(found):
        target, _, label = found.group(1).partition("|")
        target = target.strip().lstrip(":")
        return anchor(target, (label or target) + found.group(2), page)

    text = re.sub(r"\[\[([^\]\[]+)\]\]([a-z]*)", link, text)
    text = re.sub(r"\[(https?://[^\s\]]+)\s+([^\]]*)\]", r'<a rel="nofollow" class="external text" href="\1">\2</a>', text)
    text = re.sub(r"'''''(.+?)'''''", r"<i><b>\1</b></i>", text)
    text = re.sub(r"'''(.+?)'''", r"<b>\1</b>", text)
    text = re.sub(r"''(.+?)''", r"<i>\1</i>", text)
    text = re.sub(r"<br\s*/?>", "<br>", text, flags=re.I)
    if block:
        text = blocks(text)
    while "\x00" in text:
        text = re.sub(r"\x00(\d+)\x00", lambda m: held[int(m.group(1))], text)
    return text


LISTS = {"*": ("ul", "li"), "#": ("ol", "li"), ":": ("dl", "dd"), ";": ("dl", "dt")}


def blocks(text):
    """Lists and paragraphs, laid out as the wiki does inside a cell."""
    out, stack, groups = [], [], []
    plain = []

    def close(depth=0):
        while len(stack) > depth:
            list_tag, item_tag = stack.pop()
            out.append("</%s></%s>" % (item_tag, list_tag))

    def flush():
        if plain:
            groups.append(("p", plain[:]))
            plain.clear()

    pieces = []   # ("text", [lines]) or ("list", html)
    for line in text.strip("\n").split("\n"):
        marker = re.match(r"^([*#:;]+)\s*(.*)$", line)
        if marker:
            flush()
            kinds = [LISTS[c] for c in marker.group(1)]
            keep = 0
            while keep < min(len(stack), len(kinds)) and stack[keep][0] == kinds[keep][0]:
                keep += 1
            if keep == len(kinds):
                close(keep)
                out.append("</%s><%s>" % (kinds[-1][1], kinds[-1][1]))
                stack.append(kinds[-1])
            else:
                close(keep)
                for kind in kinds[len(stack):]:
                    out.append("<%s><%s>" % kind)
                    stack.append(kind)
            out.append(marker.group(2))
        else:
            if stack:
                close()
                groups.append(("html", "".join(out)))
                out.clear()
            if line.strip():
                plain.append(line)
            else:
                flush()
    close()
    flush()
    if out:
        groups.append(("html", "".join(out)))
    result = []
    for number, (kind, value) in enumerate(groups):
        if kind == "html":
            result.append(value)
        elif number == 0:
            result.append("\n".join(value) + "\n")
        else:
            result.append("<p>" + "\n".join(value) + "\n</p>")
    return "".join(result)


# --------------------------------------------------------------------------------------------------
# Cells, read as the third-party parser read them

VOID = {"br", "img", "hr"}
TOKEN = re.compile(r"<!--.*?-->|<(/?)([A-Za-z][\w-]*)([^>]*?)(/?)>|[^<]+|<", re.S)


class Node:
    def __init__(self, kind, name, attrs, start, end):
        self.kind, self.name, self.attrs, self.start, self.end = kind, name, attrs, start, end
        self.children = []


def parse(source):
    """Top-level nodes of an HTML fragment."""
    root = Node("root", "", {}, 0, len(source))
    stack = [root]
    for token in TOKEN.finditer(source):
        if token.group(2) is None:
            if not token.group(0).startswith("<!--"):
                stack[-1].children.append(Node("text", "", {}, token.start(), token.end()))
            continue
        name = token.group(2).lower()
        if token.group(1):
            for depth in range(len(stack) - 1, 0, -1):
                if stack[depth].name == name:
                    stack[depth].end = token.end()
                    del stack[depth:]
                    break
            continue
        attrs = {k.lower(): html.unescape(v) for k, v in re.findall(r'([\w-]+)="([^"]*)"', token.group(3))}
        node = Node("element", name, attrs, token.start(), token.end())
        stack[-1].children.append(node)
        if name not in VOID and not token.group(4):
            stack.append(node)
    return root


def sanitize(text):
    """The parser's SanitizesDisplayName: decoded, trimmed, single spaces."""
    return " ".join(part for part in html.unescape(text).strip().split(" ") if part)


def parse_cell(source):
    """The cell for a td's HTML, as the third-party parser typed it."""
    current = None
    for item in parse(source).children:
        if item.kind == "text":
            raw = source[item.start:item.end]
            if raw.replace("\n", "").strip() and raw not in ("&#8201;", "&#160;"):
                number = sanitize(raw)
                if re.fullmatch(r"[+-]?\d+", number):
                    return {"TypeDiscriminator": NUMBER, "TypeValue": {"Number": int(number)}}
                return {"TypeDiscriminator": STRING, "TypeValue": {"Text": source}}
        elif item.name == "a":
            if re.search(r"<img\b", source[item.start:item.end]):
                current = {"TypeDiscriminator": MAP, "TypeValue": {"ImageLink": item.attrs.get("href", "")}}
            else:
                current = {"TypeDiscriminator": LINK, "TypeValue": {
                    "Link": item.attrs.get("href", ""), "Text": sanitize(item.attrs.get("title", ""))}}
        elif item.name == "i":
            current = {"TypeDiscriminator": STRING, "TypeValue": {"Text": strip_tags(source[item.start:item.end])}}
    return current or dict(EMPTY_CELL)


def words(source):
    """The words a reader sees in HTML."""
    text = re.sub(r"<script.*?</script>", "", source, flags=re.S)
    text = re.sub(r"</?(?:br|p|li|ul|ol|dl|dd|dt|div|span)\b[^>]*>", " ", text)
    text = html.unescape(strip_tags(text)).replace("\u00a0", " ").replace("\u2019", "'")
    return re.findall(r"[\w']+", text.lower())


def hrefs(source):
    return {urllib.parse.unquote(h) for h in re.findall(r'<a [^>]*href="([^"]*)"', source)}


def has_extras(source):
    """Pictures and chat links, which words and links don't carry."""
    return bool(re.search(r"<img\b|gamelink|<script", source))


def text_of(cell):
    return cell["TypeValue"].get("Text", "") if cell["TypeDiscriminator"] == STRING else ""


def cell_words(cell):
    kind, value = cell["TypeDiscriminator"], cell["TypeValue"]
    if kind == STRING:
        return words(value["Text"])
    if kind == LINK:
        return words(value["Text"])
    return []


# --------------------------------------------------------------------------------------------------
# Tables on a page

def is_flag(value, flags):
    return (value or "").strip().lower() in flags


def file_html(name):
    """The HTML the wiki gives for a picture."""
    name = re.sub(r"^(?:File|Image):", "", name.strip(), flags=re.I).strip()
    name = name[:1].upper() + name[1:]   # file names, like titles, start with a capital
    return '<a href="%s" class="image"><img alt="%s" src="/images/%s"></a>' % (
        html.escape(wiki_url("File:" + name), quote=True), html.escape(name, quote=True),
        urllib.parse.quote(name.replace(" ", "_")))


def image_html(value):
    """The picture a map or location parameter names, "" for none."""
    value = re.sub(r"<!--.*?-->", "", value or "", flags=re.S)
    found = re.search(r"\[\[(?:File|Image):([^|\]]+)", value, re.I)
    name = (found.group(1) if found else value).strip()
    return "" if not name or name.lower() == "none" or "{{" in name else file_html(name)


class Built:
    """A table read from wikitext: its columns, and per row the cells as (html, Cell)."""

    def __init__(self, kind, columns, rows):
        self.kind, self.columns, self.rows = kind, columns, rows


def objectives_table(text, page):
    calls = templates(text)
    header = next((c for c in calls if c[0] == "objectives table header"), None)
    named = header[4]
    columns = ["Number", "Objective"]
    has_map = is_flag(named.get("map"), ("true", "yes", "1"))
    has_location = is_flag(named.get("location"), ("true", "yes", "1"))
    if has_map:
        columns.append("Map")
    if has_location:
        columns.append("Location")
    extra = [named[k] for k in ("col1", "col2", "col3") if named.get(k)]
    columns += extra
    notes = not any(is_flag(named.get(k), ("false", "no", "0")) for k in ("notes",))
    if notes:
        # "notes=" can name the column.
        columns.append(named["notes"] if named.get("notes") and not is_flag(named["notes"], ("true", "yes", "1")) else "Notes")
    columns = [label(c, page) for c in columns]

    rows = []
    for name, start, end, positional, row in calls:
        if start < header[2]:
            continue
        if name in ("objectives table header", "collection table header", "collection table"):
            break
        if name != "objectives table row":
            continue
        positional = list(positional)
        cells = [("%s\n" % (row.get("number") or len(rows) + 1), Cell())]
        cells.append(read(positional.pop(0) if positional else "", page))
        # A picture left unnamed is "<objective> map.jpg": the template's own default.
        title = html.unescape(strip_tags(cells[1][0])).strip().replace(":", "-").replace("#", "")
        if has_map:
            cells.append((image_html(row["map"] if "map" in row else title + " map.jpg"), Cell()))
        if has_location:
            where = row["location"] if "location" in row else title + " location.jpg"
            cells.append((image_html(where), Cell()) if DATA_IMAGE.search(where) or "[[File:" in where
                         or where.lower() == "none" else read(where, page))
        for key in ("col1", "col2", "col3")[:len(extra)]:
            cells.append(read(row.get(key, ""), page))
        if notes:
            cells.append(read(row.get("notes") or (positional.pop(0) if positional else ""), page))
        rows.append(cells)
    return Built("objectives", columns, rows)


DATA_IMAGE = re.compile(r"\.(?:jpe?g|png|gif|webp|svg)\s*$", re.I)


def read(wikitext, page):
    cell = Cell()
    return render(attributes_off(wikitext), cell, page), cell


def attributes_off(cell):
    """A wikitable cell without its leading attributes: 'style="x" | text'."""
    found = re.match(r"^\s*(?:[\w-]+\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s|]+)\s*)+(?:\||\{\{!\}\})(?!\|)(.*)$", cell, re.S)
    return (found.group(1) if found else cell).strip()


def wikitable(text, page):
    """The first {| table: its header cells and rows of cell wikitext, or None if it isn't a plain one."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    start = re.search(r"^\{\|", text, re.M)
    end = text.find("\n|}", start.start())
    header, rows, current, data, closed = [], [], None, False, False
    for line in text[start.start():end if end >= 0 else len(text)].split("\n")[1:]:
        line = line.rstrip()
        if line.startswith("|-"):
            closed = closed or bool(header)
            current = []
            rows.append(current)
        elif line.startswith("!"):
            cells = [attributes_off(p) for p in re.split(r"\s*(?:!!|\|\|)\s*", line[1:])]
            if not data and not closed:
                header += cells
            else:
                current += [("th", c) for c in cells]
        elif line.startswith("|") and not line.startswith("|+"):
            if current is None:
                current = []
                rows.append(current)
            current += [("td", attributes_off(p)) for p in re.split(r"\s*\|\|\s*", line[1:])]
            data = True
        elif current:
            kind, last = current[-1]
            current[-1] = (kind, last + "\n" + line)
    rows = [r for r in rows if any(kind == "td" for kind, _ in r)]
    return header, [[value for _, value in r] for r in rows]


def label(text, page):
    """A column heading as the page shows it."""
    return sanitize(strip_tags(render(attributes_off(text), Cell(), page, block=False)))


def wikitable_table(text, page):
    header, rows = wikitable(text, page)
    columns = [label(h, page) or "Number" for h in header]
    return Built("wikitable", columns, [[read(c, page) for c in row] for row in rows])


# The first table the old parser would have found on a page: the first of these in the wikitext.
KINDS = (
    ("objectives table header", r"\{\{\s*objectives table header\s*[|}\n]"),
    ("collection table header", r"\{\{\s*collection table header\s*[|}\n]"),
    ("collection table", r"\{\{\s*collection table\s*[|}\n]"),
    ("hall of monuments objectives table", r"\{\{\s*hall of monuments objectives table"),
    ("vendor table", r"\{\{\s*vendor (?:query )?table"),
    ("wikitable", r"^\{\|"),
)


def first_table(text):
    best = None
    for kind, pattern in KINDS:
        found = re.search(pattern, text, re.I | re.M)
        if found and (best is None or found.start() < best[0]):
            best = (found.start(), kind)
    return best[1] if best else None


def build(text, page):
    """(Built, "") for the page's first table, or (None, why it can't be read from wikitext)."""
    kind = first_table(text)
    if kind == "objectives table header":
        return objectives_table(text, page), ""
    if kind == "wikitable":
        return wikitable_table(text, page), ""
    if kind in ("collection table", "collection table header"):
        return None, "{{%s}}: the type, subtype and hint columns come from the wiki's item data" % kind
    return None, "first table is %s: not read from wikitext" % (kind or "absent")


# --------------------------------------------------------------------------------------------------
# Old against new

class Reject(Exception):
    """The new table is worse than the old one in some way."""


def same_link(a, b):
    return urllib.parse.unquote(a) == urllib.parse.unquote(b)


def merge_cell(old, source, meta, counts):
    """The cell to keep for new cell html `source`: the new one, or the old where it is richer."""
    new = parse_cell(source)
    if meta.unknown:
        raise Reject("template not read: " + ", ".join(sorted(set(meta.unknown))))
    kind, value = old["TypeDiscriminator"], old["TypeValue"]
    # A picture inside text is another thing the wiki resizes and hosts itself.
    lookups = bool(meta.lookups) or (new["TypeDiscriminator"] == STRING and "<img" in source)
    if lookups:
        # The wiki's templates filled in what the wikitext can't say; the old cell has it. It stands when
        # it names what the wikitext names.
        if kind == EMPTY:
            counts["cell from wikitext"] += 1
            return new
        if new == old:
            counts["cell same"] += 1
            return old
        if kind in (NUMBER, MAP):
            raise Reject("lookup cell was a %s" % ("number", "", "", "", "image")[kind])
        if kind == STRING:
            missing = set(words(source)) - set(cell_words(old))
            if missing:
                raise Reject("lookup cell names " + " ".join(sorted(missing)[:3]))
        counts["cell carried (wiki lookup)"] += 1
        return old

    if kind == NUMBER:
        if new != old:
            raise Reject("number differs")
    elif kind == MAP:
        if new["TypeDiscriminator"] != MAP or not same_link(new["TypeValue"]["ImageLink"], value["ImageLink"]):
            raise Reject("map image differs")
    elif kind == LINK:
        if new["TypeDiscriminator"] != LINK or not same_link(new["TypeValue"]["Link"], value["Link"]):
            raise Reject("link differs")
        counts["cell same"] += 1
        return old
    elif kind == STRING:
        text = value["Text"]
        if cell_words(new) != cell_words(old) or not hrefs(text) <= hrefs(source):
            if has_extras(text):
                raise Reject("text with pictures or chat links changed")
            if new["TypeDiscriminator"] == EMPTY:
                raise Reject("text lost")
            # The wiki may have added to the text since the snapshot, never taken from it.
            if collections.Counter(cell_words(old)) - collections.Counter(cell_words(new)):
                raise Reject("text rewritten since the snapshot")
            if not hrefs(text) <= hrefs(source):
                raise Reject("a link in the text is gone")
            counts["cell text extended"] += 1
            return new
        if has_extras(text):
            counts["cell carried (pictures)"] += 1
            return old
    elif kind == EMPTY and new["TypeDiscriminator"] != EMPTY:
        counts["cell added"] += 1
        return new
    counts["cell same"] += 1
    return new if kind != STRING else old


def strip_omitted(cell):
    if cell["TypeDiscriminator"] == STRING:
        return {"TypeDiscriminator": STRING, "TypeValue": {"Text": cell["TypeValue"]["Text"].replace(OMITTED, "")}}
    return cell


def compare(built, old, counts):
    """The table's cells merged with the old table's, or Reject."""
    if built.columns != old["ColumnNames"]:
        raise Reject("columns differ: %s" % " | ".join(built.columns))
    if len(built.rows) != len(old["Entries"]):
        raise Reject("%d rows, snapshot had %d" % (len(built.rows), len(old["Entries"])))
    rows = []
    for new_row, old_row in zip(built.rows, old["Entries"]):
        if len(new_row) != len(old_row):
            raise Reject("row has %d cells, snapshot had %d" % (len(new_row), len(old_row)))
        rows.append([strip_omitted(merge_cell(o, *n, counts)) for n, o in zip(new_row, old_row)])
    return rows


def fresh(built, counts):
    rows = []
    for row in built.rows:
        cells = []
        for source, meta in row:
            if meta.unknown:
                raise Reject("template not read: " + ", ".join(sorted(set(meta.unknown))))
            cells.append(strip_omitted(parse_cell(source)))
        rows.append(cells)
    return rows


# --------------------------------------------------------------------------------------------------
# The file

def page_of(link):
    """The wiki page title an achievement's link points at, or None."""
    if not link.startswith("/wiki/"):
        return None
    return urllib.parse.unquote(link[len("/wiki/"):].split("#")[0]).replace("_", " ")


def objectives_of(achievement):
    """How many objectives the achievement lists, 0 where it has none."""
    return len(achievement["Description"]["TypeValue"].get("EntryList") or [])


def assemble(snapshot, achievements, pages):
    """(tables, report lines, counts)"""
    counts = collections.Counter()
    report = []
    built = {}

    def read_page(title):
        if title not in built:
            built[title] = build(pages[title], title) if title in pages else (None, "page not in the exports")
        return built[title]

    tables, seen = [], set()
    for old in snapshot:
        seen.add(old["Id"])
        title = page_of(old["Link"])
        table, why = read_page(title) if title else (None, "not a page link")
        label = "%d %s" % (old["Id"], old["Name"])
        if table is None:
            counts["kept: " + why.split(":")[0].replace("{{", "").replace("}}", "")] += 1
            report.append("kept\t%s\t%s" % (label, why))
            tables.append(old)
            continue
        cells = collections.Counter()
        try:
            rows = compare(table, old, cells)
        except Reject as error:
            counts["kept: " + re.sub(r"\d+", "N", re.sub(r"^(lookup cell) names.*", r"\1 names words the old cell lacks", str(error)).split(":")[0])[:60]] += 1
            report.append("kept\t%s\t%s" % (label, error))
            tables.append(old)
            continue
        counts["rebuilt"] += 1
        counts["rebuilt, every cell as the snapshot had it"] += 0 if cells.keys() - {"cell same", "cell carried (wiki lookup)", "cell carried (pictures)"} else 1
        counts.update(cells)
        report.append("rebuilt\t%s\t%s" % (label, ", ".join("%d %s" % (n, k) for k, n in sorted(cells.items()))))
        tables.append({"Name": old["Name"], "Id": old["Id"], "Link": old["Link"],
                       "ColumnNames": list(table.columns), "Entries": rows})

    for achievement in sorted(achievements.values(), key=lambda a: a["Id"]):
        if achievement["Id"] in seen or not achievement["HasLink"]:
            continue
        title = page_of(achievement["Link"])
        if title is None or title not in pages:
            continue
        table, why = read_page(title)
        label = "%d %s" % (achievement["Id"], achievement["Name"])
        if table is None:
            if first_table(pages[title]) is not None:
                counts["not added: " + why.split(":")[0].replace("{{", "").replace("}}", "")] += 1
                report.append("not added\t%s\t%s" % (label, why))
            continue
        wanted = objectives_of(achievement)
        try:
            if not {c.lower() for c in table.columns} & {"map", "notes", "note"}:
                raise Reject("no Map or Notes column")
            if "#" in achievement["Link"]:
                raise Reject("the link is to a section of a page of several achievements")
            if not wanted:
                raise Reject("the achievement lists no objectives to line rows up with")
            if len(table.rows) != wanted:
                raise Reject("%d rows for %d objectives" % (len(table.rows), wanted))
            rows = fresh(table, counts)
        except Reject as error:
            counts["not added: " + re.sub(r"\d+", "N", str(error).split(":")[0])[:48]] += 1
            report.append("not added\t%s\t%s" % (label, error))
            continue
        counts["added"] += 1
        report.append("added\t%s\t%d rows, columns %s" % (label, len(rows), " | ".join(table.columns)))
        tables.append({"Name": achievement["Name"], "Id": achievement["Id"], "Link": achievement["Link"],
                       "ColumnNames": list(table.columns), "Entries": rows})
    return tables, report, counts


def main(paths):
    paths = paths or sorted(str(p) for p in WIKI.glob("*.xml"))
    if not paths:
        sys.exit("no exports: put Special:Export files in source/wiki/ or name them\n" + __doc__)
    pages = read_pages(paths)
    snapshot = json.loads(subprocess.check_output(
        ["git", "-C", str(DATA), "show", SNAPSHOT + ":data/achievement_tables.json"]))
    achievements = {a["Id"]: a for a in json.loads((DATA / "achievement_data.json").read_text(encoding="utf-8"))}

    tables, report, counts = assemble(snapshot, achievements, pages)
    data = serialise(tables)
    REPORT.write_text("\n".join(report) + "\n", encoding="utf-8")
    for name, count in sorted(counts.items()):
        print("%6d %s" % (count, name))

    changed = data != OUTPUT.read_bytes()
    OUTPUT.write_bytes(data)
    print("%d tables -> %s%s" % (len(tables), OUTPUT, "" if changed else " (unchanged)"))

    if changed:
        version = VERSION.read_text(encoding="utf-8")
        number = json.loads(version)["Version"]
        version = re.sub(r'("Version": )\d+', r"\g<1>%d" % (number + 1), version)
        version = re.sub(r'("AchievementTablesMd5": ")\w+', r"\g<1>" + hashlib.md5(data).hexdigest().upper(), version)
        VERSION.write_bytes(version.encode("ascii"))
        print("version %d -> %s" % (number + 1, VERSION))


if __name__ == "__main__":
    main(sys.argv[1:])
