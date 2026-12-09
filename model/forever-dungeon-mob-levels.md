# WoW: Forever — average mob level per dungeon (compiled 2026-12-06)

## Method
- Original 19 dungeons: NPC listview on each `wowhead.com/forever/zone=<id>` page.
- New Forever dungeons: Wowhead lists no levels for most of their NPCs. Levels come from Warcraft Wiki `{{Npcbox}}` infoboxes (pages tagged Forever, aggro -1|-1, location = the instance). Where both sources list an NPC (Excavation Site: Highland Lurker, Spider, Horror), the levels agree.
- Kept NPCs hostile to both factions. Dropped critters, level-1 NPCs, skull/"9999" bosses, generic summons, and NPCs listed in more than 3 zones.
- Level of each NPC = (min+max)/2. NPCs that share a name count once.
- This is a mean over NPC types. It is not spawn-weighted. Wings are not split.

## Combined ranking (mean of NPC-type midpoints)
| # | Dungeon | Source | NPC types | Mean | Median | Min–Max |
|---|---|---|---|---|---|---|
| 1 | Ragefire Chasm | Wowhead | 11 | 14.7 | 14 | 13.5–16 |
| 1 | Hall of Thanes (new) | Wiki | 12 | 14.7 | 14.5 | 13.5–16 |
| 3 | Ruins of Lordaeron (new) | Wiki | 30 | 16.3 | 16 | 14–20 |
| 4 | The Deadmines | Wowhead | 25 | 18.8 | 19 | 14.5–21 |
| 5 | Wailing Caverns | Wowhead | 22 | 19.8 | 20 | 17.5–22 |
| 6 | Shadowfang Keep | Wowhead | 32 | 22.7 | 23 | 18.5–26 |
| 7 | The Stockade | Wowhead | 9 | 25.5 | 24.5 | 23.5–29 |
| 7 | Blackfathom Deeps* | Wowhead | 47 | 25.5 | 25.5 | 23.5–28 |
| 9 | Excavation Site (new) | Wiki | 21 | 27.2 | 27 | 26–29 |
| 10 | Razorfen Kraul | Wowhead | 38 | 28.1 | 28.5 | 18–33 |
| 11 | City of Dalaran (new) | Wiki | 31 | 28.8 | 29 | 25–33 |
| 12 | Gnomeregan* | Wowhead | 37 | 35.2 | 35 | 29.5–42 |
| 12 | Scarlet Monastery (all wings) | Wowhead | 40 | 35.2 | 34.75 | 30–42 |
| 14 | Razorfen Downs | Wowhead | 30 | 37.8 | 37.5 | 34–42 |
| 15 | The Drowned City (new) | Wiki | 30 | 37.9 | 37.5 | 35.5–45 |
| 16 | Krol'dok Stronghold (new) | Wiki | 22 | 41.6 | 41.5 | 38.5–45 |
| 17 | Uldaman | Wowhead | 36 | 41.9 | 43.5 | 35–47 |
| 18 | Zul'Farrak | Wowhead | 37 | 44.7 | 45 | 32.5–52 |
| 19 | Maraudon (all wings) | Wowhead | 36 | 46.5 | 46.25 | 42.5–52 |
| 20 | Alcaz Prison (new) | Wiki | 17 | 48.9 | 48.5 | 47–53 |
| 21 | Sunken Temple* | Wowhead | 48 | 50.4 | 50.5 | 45–55 |
| 22 | Blackrock Depths | Wowhead | 87 | 54.3 | 54.5 | 48.5–60 |
| 23 | Blackmaw Hold (new, partial) | Wowhead | 6 of ~38 | 56.1 | 56 | 55.5–57 |
| 24 | Blackrock Spire (LBRS+UBRS) | Wowhead | 87 | 57.8 | 58 | 52.5–62 |
| 25 | Dire Maul (all wings) | Wowhead | 73 | 58.3 | 58.5 | 54–62 |
| 26 | Stratholme | Wowhead | 62 | 58.7 | 58.5 | 55.5–62 |
| 27 | Scholomance | Wowhead | 53 | 59.5 | 60 | 57.5–62 |
| — | Shaper's Terrace (new) | none | 0 | — | — | — |

\* Wowhead's Forever data for these zones also holds level-9999 boss entries and duplicate NPC variants, which look like Season of Discovery raid versions. Gnomeregan's mobs are listed with wide ranges (about 25–41).

## Notes
- Drowned City includes Zin'aka (level 45 elite beast). Without it the mean is about 37.7.
- Shaper's Terrace: no level data on Wowhead, Warcraft Wiki or MetaForge as of 2026-12-06. Only boss pages exist (Vitrix, Snowtalon, Cinder), and they have no levels.
- Blackmaw Hold: Wowhead has levels for only Blackmaw Berserker, Thrall, Headhunter and Champion, Swarming Imp, and Legashi Slayer (55–57).
- Wowhead triggered human verification after about 35 rapid page fetches. Space requests out if this is repeated.
