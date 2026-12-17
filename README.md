# gw2-blish-wisp-data

Achievement data that the Wisp module for [Blish HUD](https://blishhud.com/) downloads at run time. Wisp's code lives in a separate repository.

## Contents
- `data/achievement_data.json`: achievement names, wiki links, prerequisites, titles, rewards and in-game text.
- `data/achievement_tables.json`: the objective tables from each achievement's wiki page.
- `data/quest_order.json`: story quest id -> [chapter number, sort key, step number], read from each quest page's Story infobox on the wiki. Wisp uses it to list quests in play order. Not every quest has an entry.
- `data/quest_paths.json`: story quest id -> {"p": previous quest ids, "n": next quest ids}, from the prev/next links on the same wiki infobox. Where a quest has several next ids, the story branches. Wisp uses it to show the path a character took.
- `data/quest_unavailable.json`: story quest ids the game does not currently offer (Wisp hides them). Edit it if that changes.
- `data/story_achievements.json`: story id -> achievement ids related to that story, matched by name from the public API's achievement categories (and hand-mapped for a few). Names only, so some links are loose.
- `data/wiki_order.json`: achievement id -> [category order, category id, row], from the wiki's achievement category pages: `order` and `id` from the category infobox, and the achievement's 0-based row on the page. Wisp uses it for its "Wiki order" sort. Covers only the categories that were exported. Regenerate with `python3 scripts/extract_wiki_order.py EXPORT.xml ...` on a Special:Export of those pages (it also writes `story_instances.json` and `story_instance_items.json`).
- `data/story_instances.json`: achievement id -> [story quest name, finish only], for achievements that belong to one story instance. "Finish only" (1) is one the instance gives just for completing or attending it. Taken from the API's "Story Instance:" and "Journal:" text, the wiki row's `flavor` and `page`, and, for achievements linked in `story_achievements.json`, a single quest named in the requirement. Name matching, so a few may be off or missing. The name is a chapter's (story) where the API lists no quests for it.
- `data/story_instance_items.json`: achievement id -> [[story quest name or "", item name], ...], for achievements whose items are found in particular instances. One entry per API bit, in bit order. The instance comes from the bit's "Item (Instance)" text, or from what the wiki row's objectives link that bracketed name to; "" is an item tied to no instance. A separate file so that released module versions, which read `story_instances.json`, are unaffected.
- `data/version.json`: version and checksums, so the module only re-downloads when something changed.

The two achievement files are byte-for-byte copies of the data Quarry and Denrage's Achievement Tracker publish (MD5s in `version.json` match). `quest_order.json` and `wiki_order.json` are new in this repo; `wiki_order.json` and `story_instances.json` were extracted from a Special:Export of the wiki (the latter with the public API), under the licence below.

## Where it comes from and licence
The data was gathered from the [Guild Wars 2 Wiki](https://wiki.guildwars2.com/). Per the wiki's copyright page, content written by its contributors is available under the GNU Free Documentation License 1.3. Content from Guild Wars 2 itself (game text, concept art, renderings and similar) stays with ArenaNet or NCsoft and is not licensed under the GFDL. In-game text in these files, such as achievement descriptions and hints, is ArenaNet's.

Originally gathered by [Denrage](https://github.com/Denrage/AchievementTrackerModule) (MIT) and republished by [ArranPell](https://github.com/ArranPell/Quarry) (MIT).

Not affiliated with or endorsed by ArenaNet or NCsoft.
