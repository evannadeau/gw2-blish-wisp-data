# gw2-blish-wisp-data

Achievement data that the Wisp module for [Blish HUD](https://blishhud.com/) downloads at run time. Wisp's code lives in a separate repository.

## Contents
- `data/achievement_data.json`: achievement names, wiki links, prerequisites, titles, rewards and in-game text, for every achievement the public API lists (plus ones it has since dropped). Built by `scripts/build_achievement_data.py`; see below.
- `data/achievement_tables.json`: the objective tables from each achievement's wiki page.
- `data/quest_order.json`: story quest id -> [chapter number, sort key, step number], read from each quest page's Story infobox on the wiki. Wisp uses it to list quests in play order. Not every quest has an entry.
- `data/quest_paths.json`: story quest id -> {"p": previous quest ids, "n": next quest ids}, from the prev/next links on the same wiki infobox. Where a quest has several next ids, the story branches. Wisp uses it to show the path a character took.
- `data/quest_unavailable.json`: story quest ids the game does not currently offer (Wisp hides them). Edit it if that changes.
- `data/story_achievements.json`: story id -> achievement ids related to that story, matched by name from the public API's achievement categories (and hand-mapped for a few). Names only, so some links are loose.
- `data/wiki_order.json`: achievement id -> [category order, category id, row], from the wiki's achievement category pages: `order` and `id` from the category infobox, and the achievement's 0-based row on the page. Wisp uses it for its "Wiki order" sort. Covers only the categories that were exported. Regenerate with `python3 scripts/extract_wiki_order.py EXPORT.xml ...` on a Special:Export of those pages (it also writes `story_instances.json` and `story_instance_items.json`).
- `data/story_instances.json`: achievement id -> [story quest name, finish only], for achievements that belong to one story instance. "Finish only" (1) is one the instance gives just for completing or attending it. Taken from the API's "Story Instance:" and "Journal:" text, the wiki row's `flavor` and `page`, and, for achievements linked in `story_achievements.json`, a single quest named in the requirement. Name matching, so a few may be off or missing. The name is a chapter's (story) where the API lists no quests for it.
- `data/story_instance_items.json`: achievement id -> [[story quest name or "", item name], ...], for achievements whose items are found in particular instances. One entry per API bit, in bit order. The instance comes from the bit's "Item (Instance)" text, or from what the wiki row's objectives link that bracketed name to; "" is an item tied to no instance. A separate file so that released module versions, which read `story_instances.json`, are unaffected.
- `data/version.json`: version and checksums, so the module only re-downloads when something changed.

`achievement_tables.json` is still a byte-for-byte copy of the data Quarry and Denrage's Achievement Tracker publish (the MD5 in `version.json` matches theirs). `quest_order.json` and `wiki_order.json` are new in this repo; `wiki_order.json`, `story_instances.json` and `story_instance_items.json` were extracted from a Special:Export of the wiki (the latter two with the public API), under the licence below.

`achievement_data.json` is no longer a copy. `python3 scripts/build_achievement_data.py EXPORT.xml ...` builds it from the public API and a Special:Export of the wiki's achievement category pages (pass every export in one run). Every achievement the API lists gets an entry:
- Ones in the old third-party snapshot (commit `b189fce`, a copy of Quarry's and Denrage's file) are carried over. They keep that snapshot's wiki links, game text and hint with their wiki markup, objective rows, rewards, titles, prerequisites and cites, so those parts are still Denrage's and ArranPell's work, from the wiki. The API gives them a current name, and fills what the snapshot left blank (a link, a reward, a title, a prerequisite, text, missing objective rows).
- Ones the snapshot lacks are built from the API (name, text, hint, objective rows in bit order, reward item, title, prerequisite), with page links, objective links and reward tiers read from the export.
- Ones the API no longer lists stay as the snapshot had them, so an id saved or linked before still resolves. One id the game has since given to another achievement is rebuilt from the API.
Achievements the wiki has no page for link to a wiki search of their name. Image paths in rewards and collection rows are empty for the new entries.

## Where it comes from and licence
The data was gathered from the [Guild Wars 2 Wiki](https://wiki.guildwars2.com/). Per the wiki's copyright page, content written by its contributors is available under the GNU Free Documentation License 1.3. Content from Guild Wars 2 itself (game text, concept art, renderings and similar) stays with ArenaNet or NCsoft and is not licensed under the GFDL. In-game text in these files, such as achievement descriptions and hints, is ArenaNet's.

Names, text and objective names from the API are ArenaNet's. The snapshot was originally gathered by [Denrage](https://github.com/Denrage/AchievementTrackerModule) (MIT) and republished by [ArranPell](https://github.com/ArranPell/Quarry) (MIT).

Not affiliated with or endorsed by ArenaNet or NCsoft.
