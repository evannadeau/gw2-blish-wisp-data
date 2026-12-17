# gw2-blish-wisp-data

Achievement data that the Wisp module for [Blish HUD](https://blishhud.com/) downloads at run time. Wisp's code lives in a separate repository.

## Contents
- `data/achievement_data.json`: achievement names, wiki links, prerequisites, titles, rewards and in-game text, for every achievement the public API lists (plus ones it has since dropped). Built by `scripts/build_achievement_data.py`; see below.
- `data/achievement_tables.json`: the objective tables from each achievement's wiki page (the first table on the page: objectives, with their map pictures and notes). Built by `scripts/build_achievement_tables.py`; see below.
- `data/quest_order.json`: story quest id -> [chapter number, sort key, step number], read from each quest page's Story infobox on the wiki. Wisp uses it to list quests in play order. Not every quest has an entry.
- `data/quest_paths.json`: story quest id -> {"p": previous quest ids, "n": next quest ids}, from the prev/next links on the same wiki infobox. Where a quest has several next ids, the story branches. Wisp uses it to show the path a character took.
- `data/quest_unavailable.json`: story quest ids the game does not currently offer (Wisp hides them). Edit it if that changes.
- `data/story_achievements.json`: story id -> achievement ids related to that story, matched by name from the public API's achievement categories (and hand-mapped for a few). Names only, so some links are loose.
- `data/wiki_order.json`: achievement id -> [category order, category id, row], from the wiki's achievement category pages: `order` and `id` from the category infobox, and the achievement's 0-based row on the page. Wisp uses it for its "Wiki order" sort. Covers only the categories that were exported. Regenerate with `python3 scripts/extract_wiki_order.py` (it reads `source/wiki/*.xml`, or the files you name; it also writes `story_instances.json` and `story_instance_items.json`).
- `data/story_instances.json`: achievement id -> [story quest name, finish only], for achievements that belong to one story instance. "Finish only" (1) is one the instance gives just for completing or attending it. Taken from the API's "Story Instance:" and "Journal:" text, the wiki row's `flavor` and `page`, and, for achievements linked in `story_achievements.json`, a single quest named in the requirement. Name matching, so a few may be off or missing. The name is a chapter's (story) where the API lists no quests for it.
- `data/story_instance_items.json`: achievement id -> [[story quest name or "", item name], ...], for achievements whose items are found in particular instances. One entry per API bit, in bit order. The instance comes from the bit's "Item (Instance)" text, or from what the wiki row's objectives link that bracketed name to; "" is an item tied to no instance. A separate file so that released module versions, which read `story_instances.json`, are unaffected.
- `data/version.json`: version and checksums, so the module only re-downloads when something changed.
- `source/wiki/`: the Special:Export files the scripts read (the achievement category pages and each achievement's own page), unmodified, with the lists of page names they were exported from (`*.txt`). `source/achievement_tables_report.txt` says, for every table, whether it was rebuilt, kept as the old snapshot had it, or added, and why.

`quest_order.json` and `wiki_order.json` are new in this repo; `wiki_order.json`, `story_instances.json` and `story_instance_items.json` were extracted from a Special:Export of the wiki (the latter two with the public API), under the licence below.

`achievement_data.json` is no longer a copy. `python3 scripts/build_achievement_data.py` builds it from the public API and the exports in `source/wiki/` (or the files you name). Every achievement the API lists gets an entry:
- Ones in the old third-party snapshot (commit `b189fce`, a copy of Quarry's and Denrage's file) are carried over. They keep that snapshot's wiki links, game text and hint with their wiki markup, objective rows, rewards, titles, prerequisites and cites, so those parts are still Denrage's and ArranPell's work, from the wiki. The API gives them a current name, and fills what the snapshot left blank (a link, a reward, a title, a prerequisite, text, missing objective rows).
- Ones the snapshot lacks are built from the API (name, text, hint, objective rows in bit order, reward item, title, prerequisite), with page links, objective links and reward tiers read from the export.
- Ones the API no longer lists stay as the snapshot had them, so an id saved or linked before still resolves. One id the game has since given to another achievement is rebuilt from the API.
Achievements the wiki has no page for link to a wiki search of their name. Image paths in rewards and collection rows are empty for the new entries.

`achievement_tables.json` is no longer a copy either. `python3 scripts/build_achievement_tables.py` converts the first table on each achievement's page from the wikitext in `source/wiki/` (`{{Objectives table row}}` templates and plain wikitables) into the cells the module reads. It never fetches anything. The old file was made from the wiki's rendered HTML, so the wikitext can't give all of it back, and the script only replaces a table where the result is at least as good as the old one: same columns and rows, and every number, map picture, link and picture the old table had still there. What that leaves, as of this build:
- Tables read from wikitext and checked against the old snapshot are rebuilt. Most cells come out the same. Where a template looks something up on the wiki (a waypoint's zone and chat link, an event's icon, a pasted picture) the old cell is kept when it names what the wikitext names, so those cells are still the old snapshot's HTML, Denrage's and ArranPell's work. A few cells have more text than before because the wiki has since added to it.
- Tables where the wiki fills the rows in from its own item data (`{{Collection table}}`, and the Type, Subtype and hint columns of `{{Collection table row}}`) can't be read from wikitext. So are ones whose page changed since the snapshot in a way that would lose something (a row count, a column, text, a link or picture). They stay as the old snapshot had them, including its item ids and icon paths.
- Achievements the old file had no table for are added where the wikitext gives a table with one row per objective and a Map or Notes column. Those take no cell from the old snapshot, so a pasted icon or a waypoint's chat link inside them is left out.
`source/achievement_tables_report.txt` lists every table with its outcome. The old snapshot is commit `3078eea`.

The exports are Special:Export files of wiki pages, content under the licence above, kept here so the data can be regenerated. To refresh them, export the pages again from `Special:Export` (the page names are in the `.txt` lists) and replace the files in `source/wiki/`; the scripts read all of them.

## Where it comes from and licence
The data was gathered from the [Guild Wars 2 Wiki](https://wiki.guildwars2.com/). Per the wiki's copyright page, content written by its contributors is available under the GNU Free Documentation License 1.3. Content from Guild Wars 2 itself (game text, concept art, renderings and similar) stays with ArenaNet or NCsoft and is not licensed under the GFDL. In-game text in these files, such as achievement descriptions and hints, is ArenaNet's.

Names, text and objective names from the API are ArenaNet's. The snapshot was originally gathered by [Denrage](https://github.com/Denrage/AchievementTrackerModule) (MIT) and republished by [ArranPell](https://github.com/ArranPell/Quarry) (MIT).

Not affiliated with or endorsed by ArenaNet or NCsoft.
