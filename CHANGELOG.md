# Changelog

## Unreleased

- The Sunken Temple tips no longer tell you to use Exorcism and Holy Wrath on Atal'ai Deathwalker's Spirits. The Spirit is the
  ghost a Deathwalker leaves for about 15 seconds when it dies. It is Undead, but immune to everything your group cast on it
  on 18 and 24 December. The PC also stops counting Spirits as enemies when it works out how many a pull has to kill.
  Their hits on you still count. In the dungeon the panel can't tell a Spirit from another enemy, so it still counts them there.
- Your character's name and ID are no longer in the public settings file. Each PC reads them from its own private
  `config/local.yaml`. Your healers' IDs moved there too. Older versions of the public files still show them.
- Holy Strike counts at its real size again. Since you took Sacred Arbiter its tooltip says 55.2% weapon damage, and the PC
  read that as 2%, then added the talent's 20% a second time. The run reviews gave Holy Strike about half of what your
  logs show, and the gear scores gave weapon damage too little. Replays of your last two dungeons now come within 8% of
  the logged Holy Strikes.
- Runs logged while the laptop's clock is in another time zone reach the tables. On 27 December the laptop wrote its log in
  Pacific time and the desktop read it as Eastern time, so your Blackrock Depths pulls were looked up three hours off: 11 of 24
  were matched to later fights in Mount Hyjal, and the other 13 to nothing. All 24 now match their own fights.
- The run review's tips count the mana they cost you in later pulls, and each rests on three pulls or more. The review after
  Sunken Temple on 24 December told you to cast more Consecration on 5 or more enemies, which over the whole run leaves you short
  of mana and loses threat. With the new rule that run gets no tip. When nothing clearly beats what you cast, the review says so. The
  rest of the review is as before.
- A dungeon you visit with one other player, or alone, no longer changes the advice for full groups. Its pulls stay out of the
  ability orders, the gear scores and the talent order. It still gets its performance report and its run review.
- More weapons that lose read Sell instead of "undecided": 17 of 38 listed ones, where it was 1. Weapons that grant extra
  attacks, such as Ironfoe, Thrash Blade and Flurry Axe, still need a loss larger than the worst error found in a price,
  because the scores count an extra attack for too little. In simulations of eight weapons never tried before, the new
  limit sold none that saves over 1.6% of the fighting time outdoors. Scores, armor and trinkets don't change, and no
  weapon you own today is affected.
- The desktop no longer fills up with old build folders. Each change to the table code left one of about 1 GB, mostly a copy
  of your combat logs, and nothing deleted them: 50 had collected since 21 December. Now only the one in use
  stays, and any that holds a log or measurement found nowhere else.
- When a step of a table build crashes, its worker processes end with it. Up to 16 of them stayed behind before, idle but with
  their memory, until the background service was stopped.
- A PC that builds with few workers can give each build step more time, with `step_minutes` in `config/local.yaml`. On 26 December
  the laptop, building with four workers, needed more than 15 minutes to score your gear, and the build was stopped without new tables.
- You can pause the PC's background builds, for example to use its processor for something else. `tools/pause_builds.py` opens a
  window that says whether they are on and offers to change it. A pause also stops a build that runs now, and it lasts through a
  restart until you resume. Until then that PC makes no new tables and installs no updates.
- With two PCs, new tables arrive even when you `/reload` again before a build ends. The desktop threw such a build away, as it
  did three times in a row on the evening of 26 December. Now the laptop gets the finished tables and the desktop goes on to
  your latest save.
- The Krol'dok set's heal on a block keeps a price in the gear scores after a run with few blocks, such as the first pulls in a new
  dungeon. The set search had counted losing it as nothing then, and could name a best set without it once you own spares for two of its slots.
  The check of the simulator against your logs now plays the heal in every zone, 44 health in Strongholds and Cities and 14 to 22
  elsewhere. No advice changed on the PC's test tables.
- A weapon that wins no fight reads Keep, "undecided if it kills faster in small pulls", unless its loss is larger than any error
  found in the price of weapon damage. In a test with weapons the PC had not simulated before, a finer limit still sold one that
  saves 3% of the fighting time outdoors. Only 1 of 38 listed weapons still reads Sell. Armor and trinkets don't change.
- Buffs that an item or enchant gives by chance count only for the time you fight with them. The scores took combat for one fight
  that never ends, but a buff and its cooldown keep running on the way to the next pull. In your dungeon logs Mark of the Chosen's
  buff was up for 30% of combat, where the scores counted 33%. Its score falls by 2 to 4 points and that of the Crusader enchant by 2
  to 4. In your first tables with it no Wear, Keep or Sell, ability order, seal or aura changed. Only the damage set did: Jewel of the
  Guard Captain replaces the Mark beside Chained Essence.
- Sell now means that you lose nothing by selling. The PC compares your best set without the item with the best one with it, for
  a whole dungeon run, bosses, pulls of 5 or more and questing, and counts the error of that difference. Before, Sell only
  meant that the item won no fight. An item whose loss isn't certain reads Keep and says where it may be better. Of 120
  listed items that read Sell when tried one at a time, 8 become Keep: six weapons that would kill faster in small pulls,
  such as Dragon's Call, and two trinkets for one kind of creature. No Keep or Wear becomes Sell.
- The ability order and the seal before the pull are compared together. The PC settled the order first, always after Seal
  of Fury. At level 60 against 2 to 4 enemies that missed an order that, after Seal of the Crusader, makes 3% more threat for 1%
  less damage in the simulator.
- Boss pulls projected for Blackmaw Hold hold its seven bosses, with the health and hits of public logs. They held ordinary
  elites, which have less than half the health and hit two thirds as hard.
- Argent Defender's block effect counts about a third as often as before, and at most every 20 seconds, as public logs and the
  game files show. The PC had guessed its rate. The Lion Horn of Stormwind and Maw of Min'loth get their pauses of 60 and
  3 seconds, and the tooltip's own estimates respect such pauses for every item the PC knows one for.
- Agility's critical chance follows your level. At 55 the PC used the level 60 value because your saves had not shown it yet,
  so the critical chance from Agility counted a tenth too little. Swapping a trinket with critical chance no longer
  distorts it either.
- Attack power against one creature type counts only against that type. Shard of the Splithooves had its 21 attack power
  against Demons counted against every enemy, while its tooltip said "Not counted". In dungeons, the share of Undead and
  Demons now comes from the enemies you fought there, not from the last ones you met outdoors. The tooltip no longer calls
  the Shard's health regeneration "Not counted" either.
- Item lines that strengthen Seal or Judgement of the Crusader (Libram of Fervor, some PvP gauntlets) count only what
  they add. They were also paid for opening with Seal of the Crusader, which you can do without them.
- Librams that change an ability have steady scores, with a margin. On 25 December, Libram of Law and Sentinel's Libram
  scored 20 to 27 points below an empty slot on bosses, because too few simulated fights measured what a point of
  Stamina is worth there. Both are small improvements.
- Force of Will is worth about half of what it was. Public logs of 20 wearers show that its 51 comes off a hit before your armor,
  where the PC had taken it off afterwards, and that it never takes more than half of a hit.
- Studies of other talent builds count five talents fully: Benediction on Holy Shock, Seal of Command and Repentance, Improved
  Seals on Seal of Command, Conviction on Judgement, Improved Hammer of Justice, and Purifying Power on Holy Wrath. The
  talents you have now and the points up to level 60 in the addon don't change.
- Three set bonuses count at rates from public logs or the game files instead of a guess, and each is worth less than half of
  what it was: the spell damage of Lightforge Armor (5 pieces) and Soulforge Armor (4), the heal of Battlegear of Valor (5)
  and Heroism (4), and the spell damage of Deathbone Guardian (3), which can happen only once a minute.
- The simulated healer spends 11 to 15% less mana on you in pulls of two or more enemies, closer to her logs. The PC had
  counted Holy Nova, Prayer of Healing and Vampiric Embrace as full heals aimed at you, and her heals at a price before her
  15% discount. Item scores move by about 2 points of Stamina. No verdict, ability order or aura that was compared changes.
- Ordinary enemies in pulls projected for Blackrock Spire, Dire Maul, Scholomance and Stratholme deal the magic damage that public
  logs show, 1.5 to 2.5 times what the PC planned with. Blackrock Depths already had about the right total; there more of it now
  comes from creatures with a mana bar. At level 60 armor sets protect about a quarter less than planned before; their ranking stays.
- Pulls projected for Blackrock Depths and Dire Maul let the fire guards and the arcane creatures swing for fire and arcane
  damage, as public logs show. Armor does nothing against those swings, and you block them only while Shieldsworn is up;
  the PC took them for physical ones.
- A new weapon has to make up for the enchant you leave on the old one. The list of gear to wear, keep or sell and the best
  sets compared weapons without enchants, so an unenchanted Fist of the Damned read "Wear" over Inventor's Focal Sword with
  Fiery Weapon. It now reads "Keep: replaces Inventor's Focal Sword once it has Fiery Weapon too".
- After a level-up, a dungeon whose enemies are 6 to 10 levels below you still supplies the tables when you have no closer
  one. At level 55 the PC passed over Sunken Temple and used outdoor pulls, so the bosses' orders and scores were gone.
- A hunter's Trueshot Aura on you no longer stops the PC from building new tables. It raises ranged attack power only, so
  no advice or score changes because of it.
- Neither does Mark of the Chosen's proc, Shieldsworn, the cloud of Chained Essence of Eranikus, Thorns, Healing Stream,
  Aspect of the Pack or Winter Wondervolt when one of them is on you as the addon reads your character.
- The after-run report and the review in game cover the whole run when its log reaches the building PC in parts. On 24 December
  the first 29 pulls of a Sunken Temple run were taken for a finished run, and the other 36 never got a report.
- About 25 unusual item effects whose tooltip leaves out a number have a value: Force Reactive Disk's shock, summoned
  fighters such as Barov Peasant Caller's, Libram of Divinity, Seed of Eternity, the Obsidian armor, the insignias and
  others. Each rests on an assumption written in `model/item_judgements.py`, so its margin is wide and the tooltip calls a
  close comparison uncertain.
- The upgrade plan and the item tooltips have the PC's score for seventeen more items you can earn, buy or have made by
  level 60: four librams (Divinity, Law, Steadfast, Sentinel's), the Hammer of the Fallen Thane from the quests that
  start with Oi!, crafted Justice and thorium plate, Dark Iron Leggings, Ornate Adamantium Breastplate, Vindicator's
  Belt, Stalwart Cloak, Orb of the Darkmoon and Don Julio's Band.
- The upgrade plan and the item tooltips have the PC's score for seven more items that you can buy or earn outside a
  dungeon: The Immovable Object, Avalanchion's Stony Hide, Skullflame Shield, Sacred Protector, Antique Bulwark,
  Enchanted Thorium Helm and Sapphiron's Scale Boots. The plan also says that Lightforge Gauntlets bind on equip.
- Golden Banana (Use: +16 to all stats for 15 seconds) counts its longer duration in Forest and Grassland areas as well as
  its doubled strength. It was worth half as much there as it should be.
- Trinkets below your level by more than ten levels keep a value in the tooltip. Uses that raise your shield's block value
  count.
- Pulls projected for the level 50 and higher dungeons you have not run yet hold the enemies that groups meet there: more ordinary
  creatures among the elites, and health that matches public logs. Dire Maul, Scholomance and Blackmaw Hold no longer borrow
  creatures from your old dungeons.
- Pulls projected for the dungeons you have not run yet use Blizzard's change of 1 December: enemies of the level 50 and higher
  dungeons deal 10% more damage, spells included. At level 54 no order, aura or verdict changes.
- A "when struck" proc, such as Mark of the Chosen's, now counts only on swings that hurt you. In your logs it never came
  from a swing that a block or an absorb stopped whole, about one in five of those that reach you. Items with such a proc
  score a little lower.
- For an item that is not in the score table, the tooltip now counts "Restores 12 Health per 5 sec" (about 7 Stamina's
  worth) and the mana that armor such as the Zealot Plate restores when you are struck. Both counted as nothing.
- For such an item, the tooltip also counts how unsure the value of a proc, use or other effect line is. Its margin was
  more than 30% too small on about one in six such items, so Mindtap Talisman, for example, read as a clear upgrade
  where the PC is unsure.
- Gear scores move less from one refresh to the next. With 5 or more enemies and on bosses the simulation's own error in
  a score falls by more than a third (from 2.9 to 1.8 and from 2.1 to 1.3 Stamina), with 2 to 4 enemies by a tenth. The
  value of Defense gains most.
- The recovery report no longer reads your mana one cast too high when a pull opened with your own cast (about one opening
  in ten). No advice uses it.
- Pulls projected for Scholomance, Dire Maul and Stratholme use each creature's own health, and Upper Blackrock
  Spire, a dungeon for ten, no longer supplies enemies to five-player pulls. Lower Blackrock Spire counts from level 54
  (was 56). No order changes at level 54; gear scores move as you near level 60.
- In a group, no order lists Hammer of Wrath. It was last for one enemy. Over eight of your dungeon runs in the simulator,
  leaving it out saves 0.1% of the survival cost and adds 0.2% threat. The Solo order keeps it above 40% mana.
- The order for one enemy no longer starts with Hammer of Justice, so the panel stops suggesting the stun whenever it is
  ready. In the simulator, leaving it out made no clear difference to survival and added 1.2% threat. A blue cue
  names it while an enemy casts.
- The PC no longer adds Exorcism to the order for 2 to 4 Undead or Demons. It was left out there already, and a near tie
  could have brought it in. It stays for one enemy.
- Gear scores count the mana that Spirit, mana per 5 s, and Intellect restore between pulls. Spirit was worth almost
  nothing and is now worth up to half a point of Stamina, mana per 5 s is worth 1.3 to
  2.6 times what it was, and Intellect gains most on bosses and single enemies. No verdict on an item you own changes.
- The enchants listed for a slot (Shift on a worn item) are ones a Paladin can get now. Zul'Gurub enchants for other
  classes, enchants from content that is not open and kits above your level are gone. The +150 health, +125 armor,
  +8 Stamina, +1% dodge and +8 spell power enchants for head and legs are new.
- Advice and gear scores use measured rates of enemy dodges, parries and glancing blows, and let Judgement miss as a spell.
  Against enemies at or above your level, white swings and Holy Strike are worth less, and bosses three levels above you
  resist one Judgement in eight at your present hit.
- With a full bag, the recommended sets now find an armor set whose bonus comes only with its last piece.
- Librams and gloves with a line about a Paladin ability, such as "Increases the duration of your Seal spells by
  4 sec", now count toward the gear score. The PC step that simulates those lines never ran. From level 57 on this
  matters most for the Steadfast Libram (30% more block value during Holy Shield), which enchanters make and anyone can
  buy, and the Libram of Hope from Dire Maul. The value shows in the item's own tooltip.
- With Fiery Weapon on your weapon, slower weapons score higher and faster ones lower than before: the enchant
  procs 6 times a minute at any weapon speed.
- Items that deal Physical damage when you block, such as the Girdle of Extracted Answers, count for about twice as
  much as before. That damage ignores the enemy's armor.
- Gear scores for 5 or more enemies change about half as much by chance from one update to the next.
- Gear scores for bosses change about 40% less by chance from one update to the next. The value of threat no longer jumps
  when one unusual pull is drawn.
- Out of combat, `/fpl` now names every higher rank to look for at a trainer among the spells you use in a group, such as
  Hammer of Justice, blessings, heals and auras. It covered five spells. Ranks that only a book teaches are left out.
- Enemies of dungeons you haven't recorded have the armor that creatures of their level show in your logs, about a fifth more
  than before. Your physical hits on them are about 7% smaller in the plan, which lowers its threat by 0.2 to 0.3%.
- The Holy Shield hit that Shieldsworn adds to Holy Strike now counts its critical hits: 0.3 to 0.9% more threat in the plan.
- Weapon procs in gear scores also roll on Reckoning's extra attacks. The Crusader enchant scores 2 to 8 points higher and
  Fiery Weapon 2 to 5, most of all against five or more attackers.

## 0.5.171 (2027-01-02)

- Your macro that exchanges two trinkets also turns gold after you use the trinket: out of combat, while more than 3 minutes of its
  cooldown are left and the filler that the macro names is in your bags. Until now it only lit up to put the trinket back on.

## 0.5.170 (2027-01-02)

- An estimate for a new weapon no longer says "Not counted: special effects on" your worn weapon when that weapon has none, as
  with Inventor's Focal Sword. The estimate already compares its damage, speed and stats. The line still shows for a worn
  weapon with a proc, a set, a use, an oil or a stone. No score changes. It takes effect with the first tables built after
  the update.

## 0.5.169 (2026-12-28)

- When you duo a dungeon with a Priest, Consecration comes last in the order for 2 to 4 enemies. Replayed on your Blackrock
  Depths visit of 27 December it makes about 13% more threat, pulls end about 2% sooner, and the
  survival cost is about 4% lower. A full group's
  order still leaves it out there, because in five full-group runs it made no measurable difference to survival. Pulls of 1 or of 5 or more
  enemies, bosses, other partners and a goal you chose in the settings keep the order they had. The run review compares you
  with this order after such a visit.

## 0.5.168 (2026-12-27)

- Outdoors with one Priest, the rotation panel's header reads DUO instead of SOLO. The advice there is the same as before,
  and alone the header still reads SOLO.

## 0.5.167 (2026-12-26)

- Your macro that exchanges two trinkets turns gold on the action bar when a press puts the trinket with the use back on: out of
  combat, with that trinket in your bags and its cooldown down to the seconds that the macro itself names (60 in the one for Chained
  Essence of Eranikus). The addon reads the item and the seconds from the macro's text, so the same macro for another trinket works
  too. `/fpl rotation check` lists the macros it found.

## 0.5.166 (2026-12-26)

- The tooltip's own estimate counts a chance buff only for the time you fight with it, as the PC's scores do now.

## 0.5.165 (2026-12-26)

- When you quest outdoors with one other player and they are a Priest, the rotation panel shows the solo order and
  Retribution Aura. In the simulator a fight and the sitting after it take 26 seconds instead of 30, and you keep as much
  health. Threat warnings still come first. With another class, in a larger group, and in dungeons nothing changes, and
  neither does it for bosses, 5 or more enemies, and elites near your level.
- The cue for Chained Essence of Eranikus comes with two enemies on you for 2 seconds, or on an elite near your level, when
  you are outdoors alone or with one other player. Elsewhere it still waits for five enemies or a boss.
- The tooltip's own estimate of an item counts a buff or a cooldown that runs on between pulls, as the PC does.
- The rotation panel shows the boss order when you target one of Blackmaw Hold's seven bosses. The addon didn't know them
  as bosses before the pull and showed the order for the number of enemies.

## 0.5.164 (2026-12-25)

- The rotation panel's bottom-right corner changes the height as well as the width. It changed only the width of the compact
  panel. The height goes from 160 to 320 (184 before), and the panel keeps the size you give it in and out of pulls. A higher
  panel shows more reminders. In a lower one, "Likely next" and the less urgent cues give way first when several things are
  due. `/fpl rotation height <n|auto>` sets it too, and "Reset position" also resets the height.
- "Try next run" in the run review is ordered by pulls. Each entry is headed by its pulls, such as "Boss pulls (9)", with one
  line for each change of casts and the replay's result below. The entries were headed by an ability and its icon, so advice
  for two pull sizes that both named Holy Strike looked like a repeat.
- The arrow beside nameplates is redrawn at the same height: a sharp point, a dark outline that is closed all round, smooth
  edges, and light shading. The old one had a notch at its point and gaps in its outline. This is the red arrow for an enemy on
  your healer and the gold one for an enemy on another party member.

## 0.5.163 (2026-12-25)

- The red Lay on Hands cue comes under 25% health instead of 20%, which gives you more time to press it. In the simulator,
  answered after 1.5 seconds, that is about 0.5 fewer deaths in 100 pulls that go wrong. Expect the cue about twice as often.
- Your Blessing of Protection on another player no longer hides your own emergency cues for 50 seconds. The addon counted the
  other player's Forbearance as yours and took away the cues for Templar's Bulwark and Divine Shield. In your Sunken Temple run
  of 24 December this happened once, while your health was high enough that no cue was due.
- The rotation panel keeps one size and place. A pull, a boss's name, a cue or a reminder no longer makes it taller or wider,
  so it can't grow over your other frames. "Likely next", the cues and the reminders share a fixed area under the action.
  Auto width is now 300. A text that is too long ends in "...".
- The panel no longer lists a dungeon's enemies between pulls. They are in Preparation under "Dungeon notes". A click on the
  panel's header opens that page.
- When cues are due, an enemy on a party member stays named on the panel. The line takes the place of "Likely next".
- Between pulls the carried consumables are one line, "Use: ...". When the reminders need more than the panel's room, its last
  line says "More in Preparation".
- With Compact off, the panel's grip changes how many abilities are listed. It no longer changes the number of reminders.
- When you should change your aura, Preparation also shows the aura for each pull size.
- The marks on nameplates are much larger: a spell's icon of about 50 pixels on a 1440p screen, where it was 18. They lie in
  front of EllesmereUI's plate instead of behind it. Threat stands at the left with a thick arrow, red for an enemy on your
  healer and gold for one on another member. Hammer of Justice stands at the right in the moving blue border of the action
  buttons. An enemy can carry both.
- Hammer of Justice is marked on every enemy in reach whose cast it would stop. Before, it marked one and moved to the newest cast.
- The Hammer cue no longer misses a cast that opens the fight, one already running when a nameplate appears or when you target
  the enemy, a channel, or an enemy left over after a boss dies. In your Sunken Temple run of 24 December it came on for 67 of
  the 76 casts it was meant for, and 7 of those it missed or showed late had begun with the pull.
- The Hammer's button turns blue only while your target is the one casting. The panel says "Switch to the marked enemy" when it
  is another. In that run, 4 of your 21 stuns went to an enemy that wasn't casting while the cue was up for another one.
- The Cleanse button keeps its own picture. While Cleanse can remove an effect, the button has the animated blue border and no
  longer a blue, green or brown layer over the icon. Your raid frames still show the kind of effect and who has it. The
  border now fits buttons of any size.
- The tooltip of a ring or trinket compares it with both of the ones you wear. It says which one to replace for a whole
  run, or to keep both, and an "Instead of" line for each worn item shows the range of that swap and its survival part.
  Shift lists every pull size and boss in two columns. Before, each pull size showed only the better slot, so one line could
  mix two different swaps. The equipment page's comparison shows both as well.
- "FPL: Wear" names one ring or trinket to take off when that swap wins on every pull size, instead of one per pull size.
- Blue highlights use the game's own blue version of the animated border, and red ones a brighter red, both with the moving
  sparks of the gold border. They looked flat and dark before. The gold border is unchanged.
- The rotation reference lists Exorcism at the place where the live highlight uses it. It stood last, whatever its place.
  The pull sizes that leave it out on purpose say so, and so do the dungeon notes on the preparation page: at present the
  highlight uses it only for a single Undead or Demon. When it lights up does not change.

## 0.5.162 (2026-12-25)

- The tooltip counts "Use" effects on items that are not in the score table. The game hands the addon "(5 Min Cooldown)"
  in a coded form that it did not read. So 126 of the 161 different "Use" lines with a cooldown on items near level 54 said
  "Not counted", and most of the others counted as nothing. All of them now show a value or the reason they have none in a
  fight.
- An absorb or a heal over time that the PC has not valued is named as not counted, instead of being read as damage or as a
  single heal.
- The suggested sets hold the same two trinkets for every pull size and boss, the best pair over your usual mix of pulls. Before,
  they asked for a change by pull size, which you can't make in combat.
- When one of the two is worn for a use with a cooldown of 10 minutes or more, such as Chained Essence of Eranikus, the plan
  names a third trinket to wear while it cools. Between pulls in a dungeon, the panel shows "Put on: Jewel of the Guard
  Captain" after the use and "Put back: Chained Essence of Eranikus" when 60 seconds of the cooldown are left. In the
  simulator that saves 0.4% of the survival cost and adds 1 to 2% threat. "Prep reminders" in the settings turns it off.

## 0.5.161 (2026-12-24)

- After a level-up, Judgement keeps its highlight beside the next cast. Its mana price rises with your level, and the panel
  compared it with the price in the last table, so the pair was missing until the PC's next table was loaded.
- In a dungeon, an arrow at the left of a nameplate marks an enemy that attacks a party member. Red is an enemy on your
  healer, and gold is one on anyone else. Beside it is the spell that brings the enemy back: Judgement or Swift Judgement, or
  Seal of Fury first when it isn't up. Gold shows only while a Judgement is ready. In four dungeon visits of 14 to 18
  December, an enemy on the healer for a second stayed about seven more, and you went for one in seven of them within
  five seconds. `/fpl targetmark off` turns the marks off.
- The note "Not on you" becomes "On your healer" when that is where the enemy is. In dungeons it shows only for the healer,
  and only if the game lets the addon read who holds an enemy there.
- In a pull, the highlight asks for Seal of Fury 1.5 seconds before it runs out, at its place in the order. Until now it
  waited until no seal was up, and the seal was then missing for about four seconds each time. In the simulator a renewal
  that late costs 0.5% more survival cost and 0.5% threat. Outside a pull nothing changes.
- While the panel says "Wait" on a living target, "Likely next" shows the ability that will be ready first. It used to be
  empty then, which is about 30% of your time in combat.
- The big icon looks ahead to the end of the running global cooldown. When Holy Shield, Holy Strike, or Consecration is about
  to be ready, the icon names it at once instead of a lower ability first. Judgement and Swift Judgement also show up about
  a quarter of a second sooner. In a replay of 117 of your dungeon pulls, the next cast is on the icon for the whole global
  cooldown in 82% of cases, up from 69%.
- In Sunken Temple, the list of mobs to open on shows between pulls, Preparation has the dungeon's notes and picture, and a
  boss that has its own order gets it. The game and the combat log use different names for this dungeon, so none of these
  were found.
- Hammer of Justice shows in blue while it is ready and an enemy with mana casts within its reach: a row on the panel, its
  button, and a mark over the caster's nameplate. Your own target goes first. The game hides which spell it is, so read the
  name on the cast bar. Bosses are left out, because most are immune. `/fpl stuncue off` turns it off.
- When you have no group, the highlight follows an order made for playing alone, and the panel's header reads SOLO: Seal of
  the Crusader before each pull, Judgement, Holy Shield, Holy Strike, and Seal of Fury. Consecration and Hammer of Wrath show
  only while 40% of your mana would be left after the cast. In the simulation a fight near your level and the
  drinking after it take 9% less time with 20 seconds between pulls and 22% less with a minute. No recorded fight confirms
  that yet.
  Advice in a group, on bosses, and against five or more enemies is unchanged.
- The rotation reference has a Solo page, which also says how many enemies are safe alone.
- While a boss is the only enemy on you, the highlight leaves out Consecration and keeps the mana. In your logs it makes about a
  third of the threat for its mana that Judgement or Holy Shield makes there. In the replay of your recorded runs, that
  saves about 5% of the damage and healer mana that a boss alone costs. With adds on you it shows as before.
- On a boss with adds, the highlight now keeps the boss order, which has Consecration, until five or more enemies are on
  you. It used to change to the 2-4 order, which has none. In the replay of your recorded runs that makes 8% more threat in
  those pulls and costs your healer nothing extra.
- The rotation reference has a page for a boss with adds. Every opening now starts with Holy Shield about a second before
  you pull: 1.3% more threat over whole runs in the replay, with no more damage taken.
- Preparation names the blessing for each party member who has none of yours: Wisdom for healers and priests, and Kings for
  everyone else. If another paladin has already cast that one, it names the next best.
- New run reviews report Holy Shield coverage and explain which spells to cast more or less often.
- Judgement hints reflect your Seal. Rotation, threat, mana, and Blessing reminders explain what to do in fewer words.
- Selected reminders now have a gold check box. Potion reminders show when the button lights up.
- The panels use simpler icons and shorter explanations. Dungeon notes list likely casters and healers by name.
- Preparation lists Atal'Byzal's enemies under The Drowned City, alongside the enemies on the upper floor.
- Lightforge pieces now say Keep on loot rolls, with the Soulforge piece that a quest chain trades them for from level 58.
  The bag list keeps them for that too, where it would have said Sell once you wore something better.

## 0.5.160 (2026-12-24)

- Cleanse and Purify now use the animated blue highlight around the dispel colour when the client allows it.
- Dungeon headers show the loading screens for the Hall of Thanes, Ruins of Lordaeron, Excavation Site: Wetlands
  and City of Dalaran. With Aegis Forever Instance Journal loaded, they also show its pictures for Alcaz Prison,
  Blackmaw Hold, the Drowned City, Krol'dok Stronghold and the Shaper's Terrace.
- Preparation again follows the chamfered border selected in EllesmereUI. The other windows and the combat
  panel use the same typeface and texture. Change Match EllesmereUI style in Display under `/fpl options`.

## 0.5.159 (2026-12-24)

- Preparation uses a wider two-column layout with a named dungeon selector, shaded rows and a larger title.
  With Match EllesmereUI style on, it uses the font and panel texture from EllesmereUI Forever.

## 0.5.158 (2026-12-22)

- The interface is redrawn in one style, in the bronze of the Forever client. The combat panel, a preparation page, a
  consumables checklist, a rotation reference, an equipment page, the run review and the settings share it. Windows can
  be moved, remember their place and close with Esc.
- The combat panel shows the next action large, a Judgement to use with it on its right, and the two casts that likely
  follow. It is compact by default; turn Compact off for the ability list and the details. Click its header out of
  combat to open the preparation page.
- Buttons light up in three colours: gold for what to press now, blue for something to consider, red for an emergency.
  Red cues also show on the panel, and end with the fight. A trinket such as Chained Essence of Eranikus is gold
  when it is time to use it and it costs no global cooldown, otherwise blue.
- Outdoors, an enemy that attacks a party member gets a small gold mark over its nameplate while a Judgement is ready.
- The preparation page (`/fpl prep`) shows gear to swap, your aura and blessing, who in your group has no blessing of
  yours, the opening for each pull size and notes on the dungeon.
- Reminders to use consumables between pulls are now off until you tick them, one by one, in the consumables checklist
  (`/fpl consumables`). The health potion cue stays on and the mana potion cue off.
- The rotation reference (`/fpl reference`) shows the opening and the ability order for each pull size.
- The equipment page (`/fpl gear`) shows suggested swaps for a goal, what the sets count on, and what to wear, check,
  keep or sell. Click an item to compare it with what you wear. `/fpl gear balanced` still prints the sets in chat.
- Item tooltips start with a verdict, the reason and what the item is compared with. Hold Shift for the value on each
  pull size. Loot etiquette has its own section: armor meant for another class, and a reminder on group loot.
- The run review shows your lowest health in each pull as bars, how much of the enemy melee met Holy Shield, your mana
  after pulls and up to three changes to try. The bars need a run recorded after this update.
- The settings window opens with `/fpl options` or a left-click on the minimap button, also in combat. The complete page
  is still under Esc > Options > AddOns. New switches: `/fpl upcoming`, `/fpl targetmark`, `/fpl tooltips`
  and `/fpl review auto`.
- Between pulls with no seal up and no enemy targeted, the panel's big icon is the seal to put on, until one is up. In a
  dungeon it is the PC's seal for 2-4 enemies, with the seal for every pull size under it, and the seal buttons glow.
  Before, the icon usually showed Holy Shield. A missing Righteous Fury still comes first; other missing buffs move to a
  "Rebuff" note.
- Before a dungeon pull, targeting an enemy keeps the seal that the icon named without a target. Before, the seal for a
  targeted enemy followed one pick over all pull sizes and could differ.
- The addon records which recommendations were on screen, and when, for the last 160 dungeon pulls and 30 outdoor pulls,
  so that later runs can show whether a cue is followed. It also records whether the game says which party member an
  enemy attacks. Neither shows anything in game.
- The panel can suggest recovering threat on your target when the game hides its ID. It pauses suggestions
  to switch enemies while it shows the recovery advice.
- Between pulls in a dungeon the panel lists its mobs one per line, with what to do about each: Crusader and
  Judgement, Exorcism, or caster. Before, the names ran together in three paragraphs.
- Item tooltips start with a verdict in words, such as "Upgrade", "Downgrade (uncertain)" or "Upgrade, but worse on
  Noxxion". A score inside its measured error is marked "(uncertain)" and no longer shows a ± figure.
- Between dungeon pulls the panel shows which seal to open with for each pull size, such as "Seal before a pull:
  Crusader 1-4 and bosses, Fury 5+". Before, it named Seal of the Crusader only with an enemy targeted and left out
  bosses.
- A healing potion you carry gets a red cue on the panel and on its button while you are under 30% health in a pull and
  the potion is ready. A mana potion can do the same in blue under 20% mana. That cue is off until you turn it on in the
  settings or with `/fpl rotation manapotion`.
- Worn items with a use effect that the gear scores count get a cue when they are ready and the pull is worth it. Chained
  Essence of Eranikus shows once five enemies have been on you for 2 seconds, or 5 seconds into a boss pull.

## 0.5.157 (2026-12-22)

- Match EllesmereUI style uses the Forever border selected for Damage Meters, or Chat when the meter has
  no Forever style. The rotation panel also uses the meter's dark inset background and bronze header.

## 0.5.156 (2026-12-22)

- Match EllesmereUI style now uses its background and border on the rotation panel and its accent colour on the
  suggested action, row numbers, highlight, count badge, inner border and dividers.

## 2026-12-24

- Wear, Keep or Sell names the right trinket or ring to take off for each pull size. Before, it named one for all fights.
- Recommended sets and the verdicts say when a score counts on a use with a long cooldown, such as Chained Essence of
  Eranikus: in how many pulls and, in the sets, on how many enemies and what the use is worth.
- Weapon swaps in the sets and the verdicts name the enchant you would lose. It stays out of the score.
- Spare gear for two or more Krol'dok slots no longer switches every set to the older scoring method.
- The advice again uses recorded runs that lie exactly five levels below the nearest one. A rounding error dropped the
  Maraudon run of 14 December.
- Pulls you won count in the advice when each enemy died, also when the log marks a killing blow wrongly or misses some
  damage. Before, one such enemy removed the whole pull, and most pulls of 12 or more enemies were missing.
- Pulls you died in are kept apart with the damage, heals and casts around them, for later work on safety, the healer
  and cooldowns. They never enter the averages.

## 2026-12-23

- The working rules are one page (`AGENTS.md`). A second agent reviews only changes that could lose recorded history,
  write to live files in a new way, or change the objective or the foundations of the model (`REVIEW.md`).
- Removed: the usage meter, the coordinator script, the review launcher, the pending jobs script, and the checks of
  file size, complexity, described flags and changed tests.
- The simulator studies moved from `tools/` to `research/`, with their answers on one page (`research/README.md`).
  Their tests run on request, not with the routine tests. `cooldown_timing.py` was removed because
  `cooldown_planner.py` answers the same question.
- `python tools/restore_addon.py` puts back the last addon and tables from before an update and holds updates until
  `--resume`. The service keeps a copy before each update that changes the addon or how its tables are built, the
  newest five.
- The PC service checks an update with 17 tests of this PC's own setup instead of up to 421. GitHub still runs the
  whole suite before the service takes a commit.
- The PCs install the `release` branch, so merging to master no longer updates them.
- Removed the unused second installer. The scheduled task runs the service of the checkout, as before, and the few tests
  it runs on an update can no longer write to the game folder or your histories.
- The PC service no longer records Claude and Codex usage.
- The aura advice for a pull size changes only when the new aura is better by more than the comparison's error. Before,
  two auras that were nearly equal could swap places from one table to the next. Each pull size is still decided on its own.
- Build steps track source modules loaded at startup and ignore the publication lock when reusing results.
- `tools/protected_run.py` runs tests on the PC so that Windows refuses their writes to the game folder and your histories.

## 2026-12-22

- `tools/flip_maps.py` shows how far each assumption behind the installed auras, ability orders, seals and best items
  can move before another option wins, beside the range that your recorded pulls cover.
- `tools/cooldown_planner.py` compares ways to spend each long cooldown and potion over whole dungeon visits. Over 8
  visits no rule for one cooldown beats the habit by the build's margins, so the advice stays. All of them together save
  4.0% of the survival cost.
- `tools/run_planner.py` asks how hard to spend mana in each pull of a dungeon run and whether to drink first, against
  what the panel shows. Over 32 recorded runs no plan without waiting beats the advice by the build's margins, even with
  the whole run known, so the advice stays.
- The party replay compares attacks on loose enemies with a trial that keeps the recorded enemy targets and heals.
  Before, it compared them with a forecast that chose both by rule. The forecast's rules for enemy targets, swing damage
  and healer mana now come from the recorded swings and casts. Fight length, damage to you and healer mana are closer to
  the logs, but the forecast still does not show who dies. `tools/party_study.py` measures both.
- The healer attack report (`tools/healer_attacks.py`) shows when enemies turn to the healer, whether the healer then
  heals you less, and what more or less of your threat would have changed. 10% more threat would have saved 0.09%
  (0.03% to 0.17%) of the survival cost through the healer, so the simulator's chance of an attacked healer still
  depends on the number of enemies alone. The facts register gains Judgement of Fury's taunt and the fitted threat of
  healing.
- The party replay matches deaths by player in each pull. It accounts for changing maximum health,
  environmental hits, self-damage, passive heals, Dark Sacrifice costs, mana recovery and cheaper heals.
  Players can finish enemies that outlive their recorded killing blows.
- The watcher uses the game folder in config/local.yaml. Service tests use a temporary game and data folder.
- Party replays let the last kill end the fight when recorded damage and healing reproduce every enemy death.
  Healing, utility and attacks share the healer's time and mana, including visible gains. A report
  compares the estimates with each recorded run and identifies pulls without enough evidence.
- The offline party simulation compares damage, healing and deaths for each member when you change melee targets
  to recover threat. The fight length study lets the timing of enemy deaths change with your casts.
- The PC service waits if Git cannot read the update details or either revision's required checks.
- The dungeon replay can show both studies and compare the fight length after changing one decision.
- The offline dungeon replay shows decisions, combat events and the estimated results of alternative casts.
- A scan keeps a copy before replacing older history or dropping recorded sessions. Recovery from a copy is explicit.
- The adaptive replay compares skipping a cast after waiting for mana with using a cheaper spell over a whole run.
- The party threat report tracks each enemy's swing targets, estimated threat before a switch and attacks on the healer.
- The cooldown report uses earlier dungeon visits to compare spending now with saving a cooldown for later pulls.
- The aura advice compares Retribution Aura and Devotion Aura on the same random rolls and measures the error of their
  difference, with 4 to 64 trials a pull as needed. Before, 4 trials with separate errors read most differences as a
  tie, which Retribution wins. The comparison also counts Devotion's armor on the rest of the group and against
  enemies' physical abilities, and Retribution's damage for other members (`pipeline/aura_comparison.py`).
- The gear score build writes `inputs\auto\sampling-errors.json`: the sampling error of each stat value and of each
  ability order and aura comparison (`pipeline/sampling_errors.py`). The after-run job writes
  `weight-error-ranges.json`: how far the stored stat errors move with other dungeon runs
  (`pipeline/error_ranges.py`). No score, margin, order or label reads either file.
- Gear scores, talents and rotation advice plan for a character that always has your own Blessing of Kings and the
  group priest's Fortitude. Before, a snapshot saved without Kings lowered every primary stat, and Fortitude's health
  was never counted. Replays of recorded pulls still use only the buffs those pulls had.
- The accuracy benchmark also plays the planned character against the logged pulls.
- Gear, talent and stat trials keep the group healer's heals at the size they have on your worn gear. More Stamina no
  longer brings larger heals, which had raised Stamina's measured value by 8% against one attacker and by about two
  thirds against five or more and on single bosses. Other stats and effects score higher against Stamina there.
- Authors test required outcomes, opposite cases and earlier corrections together before a review. Reviewers go on past
  a confirmed failure, explain unexpected results, name the earliest revision each failure is known from, and say which
  checks their sandbox blocked. Those checks must pass on the same commit outside the sandbox before a merge
  (AGENTS.md, REVIEW.md, `tools/review.sh`). The posted report says when the review ran.
- Independent review starts once the focused checks pass on a stable commit, and the full suite, score comparison and
  CI run on that commit beside it. Desktop jobs of different threads may overlap without asking. Timing measurements,
  installation rehearsals and migrations reserve the desktop in `inputs/desktop-hold.txt` (AGENTS.md,
  REVIEW.md).

## 2026-12-21

- `tools/review.sh` reviews Codex's pull requests with Claude Opus 5.6 at medium effort.
- `pipeline/recovery.py` (command `pipeline/recovery_report.py`) scans the combat logs for your and the healer's mana, health and position around each gap
  between dungeon pulls, splits your mana change into logged gains, casts, regeneration, measured drinking and the
  rest, and joins the addon's gap records. The refresh writes `recovery.md` and `recovery.json`.
- The addon's gap records are kept in `recovery-archive.json.xz` beside the save copy (`pipeline/recovery_archive.py`),
  so they stay after their pull leaves the save's last 300 pulls. A pull is stored once by character and start
  time, and the more complete record replaces the other. A damaged archive is moved aside and rebuilt from the
  save; one that can't be opened at the moment is left as it is, and the report waits for the next refresh.
- Paired builds send the recovery archive to the builder with the save and return `recovery.md` and
  `recovery.json` with the tables. The builder merges the player's archive into its own, so the history follows a
  switch of the PC played on. These files travel outside the table transaction at every step (send, stage, cleanup,
  receive, publish): one that can't be read, received, removed or replaced is left as it was, a report the builder
  didn't write in this build is not sent, and a failing recovery step never stops the build or the tables'
  installation.
- `recovery_report.py` reads and adds to the archive the background refresh keeps.
- Drinking in a gap is the drink's own rate over the drink's own seconds, measured from the mana ladder's step-ups
  inside the episode less the regeneration and logged gains in the same span, with bounds from the check times
  (`pipeline/recovery_drinks.py`). A drink without two step-ups takes the median rate of that drink at that level
  when one is measured and is otherwise unmeasured; so does a drink in a gap without the snapshot's regeneration
  rates, or in a record with a hidden ladder answer or a capped list of checks. A record that hit its episode
  limit or stopped before the gap ended is counted as incomplete, not as no drinking, and overlapping drinks count
  each second once. Gaps with hidden aura reads are counted apart, not as no
  drinking, and `recovery.without_drinks` returns nothing for them. The report lists rates by drink and level.
- The self-check "Power updates while drinking" says whether `UNIT_POWER_FREQUENT` fired during your drinks. The
  report shows the update counts and does not treat them as drink ticks.
- Dungeon reports compare recorded player and party threat with replay predictions and report how long
  a rival exceeded the melee threat threshold using measured party readings where available.

## 0.5.155 (2026-12-21)

- The addon records each gap between pulls (`Recovery.lua`, the pull's `recovery` field): when your and your party's
  Drink and Food auras began and ended and how they ended (ran out, moved, stopped, combat), moving and standing
  time, your power update times while drinking, and the highest mana cost `C_Spell.IsSpellUsable` says you can pay,
  each time it changes. It reads only out of combat, and nothing is shown. The PC's self-check report says whether
  the client showed these reads.
- Threat recording saves changes in your and your party's threat and tanking status for each
  readable enemy in the pull. The panel and rotation advice do not use these records.
- A worn slot counts as empty only when its link, item ID and icon are all missing and the game's own tooltip of the
  slot names no item. An item the game hides or has not loaded no longer counts as an empty slot, which could show a
  downgrade as an upgrade. The tooltip keeps the comparison with the gear worn when the scores were built, says
  which item it can't read and draws the scores without the upgrade colors. The same grey applies when nothing
  prices the item you wear now.
- "As enchanted" leaves out the enchant of the item the row compares with, not that of another item worn since.
- Two rings or trinkets that changed places, or one moved to the empty slot, count as the same gear: scores,
  verdicts and the "Scored before you changed" line stay as they were.
- A Wear or Sell line changes to Keep, with the reason, when the gear it was compared with has changed or can't be
  read. Sell stays when the item still loses to what you wear now. `/fpl gear list` leaves those items out of the
  Sell total. Another character's table gives no Wear, Keep or Sell lines.
- A snapshot with a worn item it can't read is taken again 3 seconds later, up to three times, and stays marked
  incomplete if the item never loads, so the PC doesn't score against a slot that only looked empty.
  The newest complete snapshot stays whole until there is a newer complete one, so the PC can always build from it.
- The self-check "Worn items readable" records how often the game withheld a worn item, in which way, and how long until
  it was readable again.

## 2026-12-21

- Whole-run drinking uses Forever's vendor drink rates by level (`run_mana.VENDOR_DRINKS`, facts
  `mana.drink_rates`) and drinks through a share of the recorded gap before a pull at no cost in time
  (`run_mana.Drink`). `mana_strategies.py --set drinking` sweeps the drinking line by that share, with the vendor
  drink or the one you carry.
- Paired gear and rotation builds check whole-run picks against the same previous rotation the comparison used.

- Replays count Sanctified Judgement once: its returns are rolled by the simulator and no longer also copied from
  the log. Its rank is the higher of the talent record and the rank the run's logged returns show, and Swift
  Judgement also returns the seal's share. A seal the simulator gives no effect, such as Seal of Righteousness,
  counts as the active seal for the Judgement after it and for a pull that opens under it. Gear scores change with
  the mana these replays leave.
- `pipeline/mana_error.py` splits the replay's mana at the end of each pull against the log into costs, returns,
  logged gains and regeneration. `pipeline/mana_strategies.py` compares mana strategies (no reserves, keeping mana
  for Holy Shield, Seal and Judgement of Wisdom, drinking) with the advice over every recorded run.

- The PC service selects installation tests by the files that changed. Paired PCs reuse verified tables for
  after-run script changes. Whole-run comparisons read the previous rotation before generating its replacement.

- CI selects documentation, addon or full tests and reuses verified pull request results on matching merges.
  Windows 3.11 checks platform-sensitive changes. Coverage and Python 3.13 are available on demand.
  Line length and complexity checks report advice.

- The disagreement analysis prices each pattern over the whole run (`pipeline/run_mana.py`): every pull replayed in
  order, each opening at its recorded mana plus the mana difference the change carries through regeneration and
  your logged mana changes between pulls. That replaces the bounded carry, and the mana a pattern spends is no
  longer a reason for "missing information". A pattern that wins its own pulls but loses more on the pulls after
  them is "better as you played". The run's file adds your casts against the advice over the whole run, without
  and with drinking, and the carry on the replay's own mana against the log's openings. Run files are format 3,
  and older run files are analysed again. `pipeline/whole_run_mana.py` runs the check and the comparison over
  every recorded run.
- A replayed Judgement whose seal the mana delayed or skipped waits for a seal, and is skipped without one, in the
  replays that cast only what the mana pays for.
- A pattern's extra drinking seconds carry each drink's mana to the next pull instead of adding every opening's
  shortfall, and a run without a modeled healer shows its survival cost as unavailable rather than zero.

- The refresh watcher can send a saved character and logs to a paired PC for table builds and after-run reports.
  Both services still install their own tested code. Pairing is off until configured.

- The disagreement analysis replays each cast only when the replay's mana pays for it (`pull_sim.simulate(afford=True)`,
  `pull_sim.afford_casts`): a cast short of mana waits for it until your next press on the same cooldown, and is
  skipped after that. A pattern that spends mana early now loses the later casts it can't afford instead of being
  marked simulator error. The probe takes an earlier pick's mana off before it asks for the next. Run files are
  format 2, and older run files are analysed again. Other replays still force every cast.

## 2026-12-20

- The PC service checks GitHub's certificate with the operating system's verifier (`truststore`, pinned in
  `requirements.lock`) when it reads a commit's CI. Windows installs a trusted third-party root only when its own
  verifier first needs it, and Python's OpenSSL reads the roots already installed, so on 20 December the laptop's
  service could not read CI for PR 456's merge (`unable to get issuer certificate`) for about 20 minutes, until
  Windows added GitHub's new root. Without the package the service uses Python's standard context, which also
  verifies.
- The tests that run `tools\deploy.ps1` (`test_deploy.py`, `test_score_pipeline.py`) pass `-ExecutionPolicy Bypass`, as
  the service's own deploy does. On a PC whose PowerShell policy is the Windows default (Restricted) they failed,
  so the laptop's service rejected PR 456's merge.
- After each finished run, `after_run.py --auto` now also finds where your casts and the advice disagreed
  (`pipeline/play_disagreements.py`, `pipeline/disagreement_report.py`). Each pull is replayed with your casts; at
  each cast and each moment a cooldown sat ready past your median reaction, the advice is asked what it would cast
  in that state without casting it. Disagreements of one kind, pull size and pair of spells form a pattern, valued
  by replaying its pulls with only those moments changed, and judged equivalent, simulator error, missing
  information, likely improvement or cannot conclude from the trial noise, the replay's error against the log on
  the same pulls, the log's facts at each moment and the mana carried to later pulls. The three largest go into the
  after-run report; `inputs/auto/disagreements.md` also lists the patterns and replay errors that recur over runs.
  `after_run.py --disagreements` reruns one run. The advice-alone table now shows the after-run figure with and
  without your reaction time and the pulls you never acted in.
- The scheduled-work machinery is retired. `tools/coordinator.py` keeps `status`, `pause`, `resume` and the
  reviewer availability check `review-check`; the scheduled dispatch (`delegate`, `claim`, `extend`, `checkpoint`,
  `finish`), the local Codex worker and the optional task records (`interactive`, `interactive-finish`) are gone.
  `tools/usage_meter.py` keeps the readings, today's use and the availability check, and drops the pace, the bands,
  the weekly ceiling, the period allowances, the autonomous-use attribution and `log start|end`; the summary no
  longer has a `schedule` section, and `report` lists usage and the last day's review launches. `tools/review.sh`
  drops `--interactive`, so a review is identified by its pull request number alone. The PC's period log and task
  ledger stay where they are as history.
- A pull request that changes Python under `pipeline/`, the PowerShell scripts in `tools/`, `requirements.lock` or the
  test workflow runs the tests on Windows with Python 3.11 and 3.13 before the merge, as master does after it
  (`tools/changed_parts.py`, `windows`). The PC service runs that code on Windows, and a Windows-only failure such as
  PR 447's timeout hang passed the Ubuntu tests. Addon, model, config and docs pull requests keep the Ubuntu check.
- Gear scores keep set bonuses and item effects when a snapshot's tooltips came back before their spell text loaded.
  On such logins each set bonus line reads a bare "Set:" and Equip, Use and Chance on hit lines that quote a spell are
  missing, so snapshot 310 counted no Krol'dok bonus and no effect of Girdle of Extracted Answers, Jewel of the Guard
  Captain or Chained Essence of Eranikus. The item records now take the missing lines from the most complete text the
  addon archived for the same item (`pipeline/item_texts.py`, matched without the link level), and bare set lines the
  archive can't fill from the item catalog's set bonuses with their piece counts. The game's colours still say which
  bonuses are on. A filled record carries `tooltip_filled`. The saved snapshot and its archive stay as saved.
  Krol'dok Resolve is also recognised by its set and piece count, since the catalog's text reads "14 to 23".

## 0.5.154 (2026-12-19)

- Changes to the addon's Lua join one pending version until the game has loaded it, instead of raising the version
  in each pull request. The PC's self-check report (`inputs/auto/in-game-checks.md`) opens with whether the
  installed version has been loaded in game, which tells the next change whether to join it or raise it.
- Each self-check names the build that ran it. `tools/deploy.ps1` writes the commit it installs from into the
  installed `.toc` as `## X-Build`, with `-modified` when the checkout's addon folder differs from that commit. The
  session rows and each pull's `check` record the version and build, `/fpl status` shows the build, and the check
  that the installed addon was loaded compares the build as well as the version. The PC service ignores the build
  line when it compares the installed addon with the checkout.

- Holy Wrath can be cast before the pull. The pull simulator plays a cast made before the pull
  (`Start.holy_wrath_before`): it lands on the Undead and Demon enemies there as the pull opens, with no pushback and
  no swing during the cast, needs and costs its mana and starts its cooldown. The PC's Holy Wrath check compares it
  with the three places in the order on pack sizes (not bosses). When it wins, the table marks the pack size with
  `holy_wrath_before` and keeps the best place in the order for combat, and the panel suggests Holy Wrath before
  the pull against an Undead or Demon target, after the seal and before the opening Judgement, also beside the
  dungeon's prepull seal, when the mana covers the seal, Holy Wrath and the Judgement. With a pack size chosen in
  settings only that size's own result counts. The row casting it before the pull keeps the order's best place for
  later casts and counts the cast time in the pull. `tools/holy_wrath_casts.py` lists each logged cast against the
  pushback rule.
- The Holy Wrath, Exorcism and Turn Undead checks count only the enemies whose logged creature ID is listed as
  Undead or Demon (`config/creature_types.txt`) and play only the pulls with one; a band with none still assumes
  every enemy eligible, and the report says which. Exorcism, a spell on your target that the addon adds only while
  the target is eligible, keeps every enemy of those pulls eligible. A simulated pull counts at least one global
  cooldown (1.5 s), so an opening cast that kills at once still compares. The range answer that tells a hidden
  Undead or Demon target uses the learned Exorcism rank when no profile places Exorcism.

## 0.5.153 (2026-12-19)

- A use effect with a cooldown of 5 minutes or more is no longer counted as saved for bosses. Gear scores and the
  addon's estimate for items outside the table count it on the share of pulls where the whole-run rule spends it,
  by the kind of effect (area damage, damage on your target, defensive) and the profile (boss, 1, 2-4, 5+
  attackers), from 16 recorded dungeon visits (`item_effects.USE_POLICY`, facts `item.long_use_policy`).
  `item_effects.BOSS_READY` is gone. `pipeline/cooldown_runs.py --table` writes the rates by band.
- The profile's band comes from its label (`ASSUMPTIONS USE_BAND`, exported as `effect_rates.use_band`), not from
  rounding its mean attacker count: the 5+ attackers profile has a mean of 4 attackers on you at once and was
  scored with the 2-4 rates.
- The tooltip estimate counts a damage use on several enemies ("all enemies in a cone", "nearby enemies") on the
  area row, as the gear scores do, instead of the single-target row.

## 0.5.152 (2026-12-19)

- The tooltip estimate reads "Equip: Increases healing done by up to H and damage done by up to D" lines: D counts
  as spell power, and the other H - D shows as "No fight value" because the scored pulls cast no heals on yourself.
  These lines no longer show "no matching effect rule". A line that works only in one biome adds its spell power to
  the item's listed stats there, and a biome sentence without the word "areas" ("This effect is doubled in
  Strongholds and Cities.") now counts as a biome multiplier.

## 0.5.151 (2026-12-19)

- Warnings no longer print to chat outside debug mode. Lua errors (a count and the last place), failures to switch
  combat logging, logging without advanced combat logging and a newer SavedVariables file that isn't being saved
  turn the minimap button red and are listed in its tooltip and in `/fpl status`. Opening the bank prints nothing.
  Chat gets one line only when the addon failed to start and the minimap button is hidden or was not built.
- A worn item's tooltip no longer offers Smelting Pants as its best upgrade when the score table predates
  the smelting rule.

## 2026-12-19

- `pipeline/cooldown_runs.py` also values each plan on the owner's survival cost (healer pools for you and the
  group, and your lowest health) and fits the policies on it, beside its own score (`agreement`).
- The gear trial that prices the Krol'dok five-piece bonus (Ogre Dominance) starts each pull from the stacks
  carried in from the pull before, instead of from none. The dungeon history records each pull's opening stacks
  from the contacts before it in the same log (3 s cooldown, 30 s duration, 20 stacks), and a priced trial adds
  them to maximum health until they lapse. Swaps that break the five-piece set, such as Avenguard Helm for the
  Krol'dok helmet, now lose the bonus at its value on chained pulls.
- The usage summary and `coordinator.py status` report each provider as available or not by the reviewer check
  (a current reading with included usage left in the weekly and any five-hour window), and `usage_meter.py report`
  says whether a reviewer of each provider may start. The old pacing ceiling no longer appears as the reason work
  can't start: the pace, ceilings and allowances moved under `schedule`, which only the disabled scheduled dispatch
  reads. Several assignments may be open at once. `review.sh --fallback "<reason>"` passes the reason to
  `review-check`, which checks only the named reviewer and records the reason in the launch log.
- A refresh step or service command that runs past its time limit now ends every process it started, and the
  call returns. On Windows `subprocess.run` ended only the venv launcher and then waited without a limit on output
  pipes that the script's worker processes held open, so a timed-out `build_item_scores.py` kept the watcher, and
  the checkout lock, waiting until the workers were ended by hand (`pipeline/child_process.py`, used by
  `fpl_refresh.step` and `fpl_service.run` and `git`).
- An update that has waited an hour for a running table build is reported in game and in `service.log`, once, and
  the report clears when the update goes in.
- Interactive assignments use no fixed budget. The PC records one assignment at a time, tracks usage
  and checks capacity when launching each reviewer.
- Chained Essence of Eranikus counts its doubled damage against Trolls. `config/creature_races.txt`, written from
  creature models by `pipeline/creature_races_build.py`, lists 422 troll creatures by ID, and each encounter
  profile's share of them among its attackers scales the cloud's damage.
- Sunken Temple pulls recorded under the game's instance name, "The Temple of Atal'Hakkar", count as the catalog's
  Sunken Temple. The temple's projection leaves the planner once it has been run, and the after-run report forecasts
  a first visit under that name from the catalog dungeon (`upcoming_dungeons.GAME_NAMES`, `catalog_name`).
- `pipeline/cooldown_runs.py` compares ways of spending a long cooldown over whole recorded dungeon visits:
  saving it for bosses, using it on cooldown, a threshold on what the use looks worth from what you can see at
  the moment, and the hindsight-best plan. It changes no advice or score yet.
- Dragon's Call's Emerald Dragon Whelp is played in the pull simulator and priced in gear scores. The proc rolls
  4.5 times a minute on landed hits behind its 45 s cooldown (wowsims/forever EV-0021), the cooldown carries between
  the pulls of a whole run, and the whelp casts Acid Spit and swings at its level 57 values with no threat of
  yours. The gear model's new channel "Guardian damage per s" prices it. A proc rate row can carry its own
  relative error (`rate_sd`).
- `tools/review.sh` checks the budget before it starts a reviewer. The caller names the kind of work
  (`--autonomous <task>` or `--interactive <task>`), and `tools/coordinator.py review-check` refuses a review whose
  provider is paused, has no valid reading, has its 5-hour window at 80% or would pass 90% of its week; an autonomous
  review also needs its assignment's reservation and a checkpoint. When the preferred reviewer fails and the author's
  provider passes, the launcher starts the fallback reviewer itself. `coordinator.py interactive` reserves a task
  Chris asked for, outside the checkpoints, and `coordinator.py except` records an exception to one check for one
  provider and one task. Closing work no longer uses the 10-point contingency. The report lists interactive tasks and
  review launches.
- The pacing ceiling credits as personal only use outside every window in which autonomous work may have run:
  each scheduled slot's first 30 minutes, each checkpoint from its slot's start, each assignment until `finish`,
  and a checkpoint closed with work left until the next one opens. A failed, stale or missing reading widens its
  window to the neighbouring readings instead of counting as zero. `coordinator.py checkpoint open|close` brackets
  a scheduled run; `coordinator.py extend` spends a checkpoint on closing the active assignment within `closing`,
  which is zero whenever a pause or an invalid reading stops new work. The status shows `can_close`.
- The coordinator's pacing ceiling keeps personal capacity through the first five days and releases unused
  personal capacity only over the last 48 hours; the contingency is never released. A reading with a passed reset
  time or a missing Claude 5-hour figure starts nothing, and a period whose closing reading failed reports its use
  as unknown. Closing work on an open PR may use up to one point when new work is restricted.
- `tools/usage_meter.py` reads the Claude and Codex subscription meters on the PC without a model turn and works
  out the most points a coordinator period may start from each provider's weekly pace and reserve
  (workflow/COORDINATOR.md). Periods log their plan and measured points (`log`, `report`). The PC service records a reading every
  15 minutes in `inputs/auto/usage/`.
- Reviews use remaining subscription capacity without a reserve or task registration. Job notes no
  longer block stopping. Authorized work may continue after a reset.

## 0.5.150 (2026-12-18)

- Smelting Pants are kept for smelting and excluded from combat upgrades and loadouts.
- Mana sets must stay within both survival and threat limits relative to worn gear.

## 2026-12-18

- Complete gear sets use measured item effects when every candidate has measurements. The comparison
  uses the recorded pull lengths for all sets when any measurement is missing.

## 0.5.149 (2026-12-18)

- Blessing and aura comparisons use measured changes from the event simulator where available.
- Gear scores account separately for healing, absorbs, Cursed Murloc Eye damage and removing a weapon.
- Before a pull, the panel skips auras another paladin supplies when listing the choices by pull size.

## 0.5.148 (2026-12-18)

- Changing aura takes a global cooldown and no mana. The event simulator models it (`Setup.aura_swap`,
  `pull_rules.AURA_GCD`): the change waits for the first free global cooldown and takes it.
  `live_encounters.aura_check` plays each band's pulls a third time, opened on the other aura with a change to the
  pick at the first global cooldown, and `swap_seconds` gives the pull time left from which the change pays for that
  global cooldown, on the measure that decided the pick (survival cost, else threat net of mana, else damage). It
  goes into RotationData as each profile's `aura_swap`; a pick made by the tie rule gets none.
- In a pull the panel suggests a change to the band's aura only when the pull's expected time left (the target's
  recorded lifetime, else the pull's forecast, else the profile's recorded or modeled length) is at least
  `aura_swap`. A profile without `aura_swap` never suggests a change in combat.
- Before a pull the panel shows the aura for each pull size when the sizes take different auras ("Aura by pull
  size: Retribution 1;  Devotion 2-4, 5+").

## 2026-12-18

- A scroll now shares the consumable group of the elixirs of its stat (`config/consumables.yaml`): Scroll of
  Protection III and IV with the armor elixirs, Scroll of Strength IV, Agility IV and Intellect IV with their stat's
  elixirs. The prep list names one armor buff instead of an armor elixir and a Protection scroll, and the buying
  order holds one of them. Facts `consumable.armor_scroll_with_elixir` and `consumable.stat_scroll_with_elixir`.
- Consumable groups kept from an earlier refresh are put back into the current config's groups before they stand in
  for a refresh that cannot value consumables (`advice_data.regroup`).
- The event simulator's trials in `live_encounters.measure` (97% of the item score build, profiled on the staged
  18 December inputs) run on worker processes (`pipeline/sim_pool.py`): one fewer than the CPUs, at most 8, or
  `FPL_SIM_WORKERS`. The runs of each call are cut into pieces of consecutive seeds and come back in order, so every
  result is the same as before. The hit tables are classes instead of closures so that a sheet pickles.
- Item effect channels priced on the event simulator (`gear_trials.ITEM_RATES`): "Threat (%)", "Incoming damage
  (%)", "Enemy armor", "Extra attack chance", "Shield spike damage", "Movement speed (%)" (swim speed in water)
  and "Use mana per pull" (mana restored before the first cast, within the cap: `Start.item_mana`). The simulator
  reads each as a sheet value that is 0 on a plain sheet (`pull_init`): a threat multiplier, a multiplier on all
  damage you take (`_absorb`), armor taken off each enemy, a chance of an extra melee attack per swing and shorter
  movement stretches. Measurements are remade once (`event-orders-8`). The gear model still prices "Use healing per
  s", "Use healing per pull", Cursed Murloc Eye, bare-hands weapon sheets, and a channel whose trial leaves a run
  unfinished or measures no positive Stamina survival cost. Speed changes are priced against your worn speed: in water, worn swim speed adds to it
  (`event_weights._as_measured`).
- `tools/pending_jobs.py` records the PC jobs and reviews a Claude Code thread waits on, with the task it does
  meanwhile, in `.claude/pending-jobs.json` (not committed). The Stop hook in `.claude/settings.json` runs it and
  refuses to end a turn while a recorded job is open, unless the thread recorded why nothing independent is left.
  It gives way after three refusals in one stop and ignores records older than 12 hours.
- AGENTS.md "Fixing bugs": each pull request says what it changes in game, and changes take one of two routes. Docs,
  tests, tools and code changes whose generated tables stay byte-identical merge on `gate` and the author's review;
  changes to advice, scores or Lua get the independent review and one before/after score build, run in the cloud.
  `tests/change_guard.py` reads changed paths NUL-separated and stops when a git command fails; `tools/review.sh`
  reads every page of earlier reviews and tells the reviewer when GitHub could not be read. `tools/score_compare.py`
  builds the score table for two commits at once on staged inputs and reports whether they are byte-identical.
- AGENTS.md "Fixing bugs": a fix starts with a test that fails without it, a changed mechanic ships with tests of its
  invariants, and a part that keeps failing review moves to its own pull request. CI refuses a pull request that
  changes Python under `model/` or `pipeline/` without a test change or a `No-test-change:` reason
  (`tests/change_guard.py`). `tools/review.sh` gives the reviewer the earlier reviews of the pull request, and
  REVIEW.md asks it to mark failures that a later fix caused.
- `tests/test_sim_invariants.py` checks, on 40 generated pulls at two health levels (under a second), that an event
  changing nothing leaves every field of the simulator's result as it was, and that a set bonus with no effect plays
  the same pull.
- Steady item damage in gear scores comes from the event simulator: `gear_trials.item_rates` plays each band's
  trials with 10 physical, Holy or magic damage per second added to your target (`pull_rules.ITEM_RATE_KEYS`), and
  prices "Item physical damage per s", "Item Holy damage per s" and "Item magic damage per s" from the change. Physical item damage meets the enemy's armor and
  magic item damage makes physical threat, as in the gear model. The item damage is credited with the group's
  steady damage (`Pull._group`), the enemy's time of death includes it (`PartyDamage.lethal_time` with a rate),
  and the group exposure count follows your threat rising with it, so none of these depend on how events split
  the time. A "Health" effect is priced as Stamina per point
  of health. The rate model still prices "Use healing per s" (proc heals already discounted for overhealing, and
  self-damage as negative healing) and the other effect channels. Measurements are remade once
  (`event-orders-7`).
- Ogre Dominance stacks that expire at a second come off before any heal or hit at that second, not only before
  damage. An enemy's physical special attack held by a stun waits for the release without adding to the enemy's
  stun delay, so runs with and without Ogre Dominance delay the enemy's other actions alike. The exact group
  exposure count skips an interval in one step when the group is above or below your threat for all of it (the
  excess only grows between events), which took a fifth off a three-enemy test pull. The accuracy benchmark is
  unchanged.
- The simulator counts the seconds a group member out-threatens you exactly between events: the group's
  recorded damage steps and its linear rates are followed inside each interval, so an event that changes nothing
  else no longer changes the count. The accuracy benchmark is unchanged.
- Krol'dok Battlegear's five-piece bonus (Stacking Stamina) is priced on the event simulator:
  `gear_trials.ogre_dominance` plays each band's trials with Ogre Dominance added, its 1 Stamina a stack applied to
  maximum and current health as stacks rise and expire (`Ogre.health`; replays leave it 0 because their recorded
  maximum health already has the stacks). Stacks keep the health fraction, move the healer's maximum, and come off
  30 s after the last gain or refresh. Enemies' physical special attacks give stacks in these trials too: the
  enemy history keeps their times (each log is rescanned once; a session whose log is gone keeps its rows without
  them). It was 69% of what the rate model still priced in gear scores. The tooltip rows at 0 and 20 stacks price
  the stacks as that much Stamina. Measurements are remade once (`event-orders-6`).

## 2026-12-17

- Main-hand damage and speed changes in gear scores, enchant values and the weapon preview come from the event
  simulator: `gear_trials.weapon_curves` plays each band's trials with the weapon's damage per second and its swing
  time each moved up to 35% up and 26% down (natural-log steps of 0.1 and 0.3), and `event_weights.swaps` prices a
  weapon swap from the two curves. A step that leaves a pull unfinished drops only the weapon curves. The rate
  model still prices comparisons against bare hands, which also lose Holy Strike. Measurements are remade once
  (`event-orders-5`).
- Retribution Aura's value in the gear tables comes from the event simulator: `gear_trials.stat_weights` plays
  each band's trials with the aura switched and stores it beside the stat weights, in the same Stamina units as
  Devotion Aura's armor. The rate model priced it with its own Stamina weight, which falls near zero in fights where
  little health is lost (up to 242,798 Stamina equivalents on 17 December). Measurements are remade once
  (`event-orders-4`).
- One definition each for `resist_mean` (`model/ability_formulas.py`), `RESOLVE_HEAL`, `IRON_CREED_THREAT` and
  `LOW_HEALTH`; `tests/test_lua_constants.py` checks that `LOW_HEALTH` and `SAVE_SHARE` (now defined once in `live_encounters`) equal the addon's values.
  `event_replays.cast_counts` and `wisdom_observations.scan_pairs`, which only tests called, are removed.
- `docs/parser-validation.md`'s records of 16 and 17 December moved to the archive; the page keeps the
  index that code comments cite by section title, and says where new comparisons go. Six register entries were
  added for the constants those records back: classic melee hit ratio, Forever boss ratio and ordinary share,
  spawn counts, mana bars by unit class and the attacked healer.
- Seven answered study scripts moved to the archive's `studies/` with their tests and usage: `ability_comparison.py`,
  `exorcism_comparison.py`, `stun_comparison.py`, `cleanse_comparison.py`, `debuff_scan.py`, `joint_search.py` and
  `shieldsworn_respec.py`. Their answers are already in the advice; nothing in the refresh ran them.
- `workflow/IN_GAME_CHECKS.md` is a short list of 15 checks on the current build that need Chris; the per-build
  list up to 17 December moved to the archive. `workflow/HANDOFF.md` keeps only open work; earlier reports moved to
  the archive.
- Dated validation records, older changelog pages, review records, the text-change record and the December
  paladin research reference are in the [archive](docs/archive/README.md).
- `config/facts.yaml` registers 48 game facts the model uses, each with its confidence (A to E), evidence, the
  code that holds it and what would change it; `pipeline/facts.py` writes `docs/facts.md` from it, and
  `tests/test_facts.py` fails when a registered constant changes without its entry.
- After a successful deploy the PC service reports that the installed addon matches the checkout. It reported
  deploy.ps1's last output line, which is one row of the installed file listing.
- CI refuses an accuracy benchmark baseline that gets worse unless the change adds a reason for that score
  (`tests/baseline_guard.py`). `tests/test_owner_rules.py` checks from the addon source that no Blizzard unit or aura
  frame is named or hooked, that `AuraContainer` frames hang from the addon's own frames, that there is no
  `Dispel.lua`, and that chat output comes only from slash commands and the say and debug helpers.
- REVIEW.md defines what a review counts as a failure and how pull requests are reviewed: Codex reviews Claude's,
  Claude reviews Codex's, and a repeat-bug audit runs every 50 pull requests. `tools/review.sh` launches the
  reviewer's CLI on the PC in its own worktree and posts its report on the pull request. AGENTS.md states the
  Cleanse overlay rule (own frames over the Cleanse button, never Blizzard's) and drops descriptions the linked
  documents already give.
- The background refresh reads auction prices from the `Auctionator.lua` beside the game's save. It read them beside
  its own copy of the save, where there is none, so the prep list named no consumable to buy.
- Projected dungeons give an unmeasured creature its classic melee damage times 1.18 (`upcoming_dungeons.CLASSIC_HIT`;
  `melee` lines of `config/dungeon_spawns.txt`, left out for creatures whose classic swing time is a generated one),
  give a boss of Forever's own dungeons 2.1 times the dungeon's trash hit (`FOREVER_BOSS_RATIO`), and aim a Forever
  dungeon's ordinary share at 0.17 (`FOREVER_ORDINARY`, `ordinary_target`). `non_elite` reads the classic class of
  creatures placed in classic dungeons (`rank` lines). Accuracy benchmark baseline updated: first-visit damage taken
  +3.1% to +12.7% on the fixture's 7 pulls, -5.6% to +3.2% on the run's 21 pulls of that band.
- The dungeon tips list casters for dungeons Chris has not run: an enemy without a kind profile counts as having a
  mana bar when `config/dungeon_mana.txt` lists it (classic unit class, written by `pipeline/dungeon_mana_build.py`).
  Sunken Temple's tips are also given under "The Temple of Atal'Hakkar" (`dungeon_tips.ALIASES`).
- Projected dungeons draw their trash in proportion to each creature's placements in the classic world database
  (`config/dungeon_spawns.txt`, written by `pipeline/dungeon_spawn_build.py`), and their share of ordinary enemies
  follows the dungeon's share of ordinary placements in either direction (`upcoming_dungeons.load_spawns`,
  `placement_weights`, `mix(ordinary_share=)`). Held-out first visits use the same share.
- The simulated group healer can be under attack (`Healer.attacked_share`, `Healer.attacked_chance`,
  `Encounter.healer_attacked`): replays read enemy damage on the healer from the log (`party_hits` in the
  trace), other runs draw it by the number of enemies.
- `incoming_healing.py --calibration` replays every healed pull with the shipped healer and prints lowest
  health, coverage and deaths by pull size and for an attacked healer; scanned rows record enemy damage on party
  members (`party_hits`). ROADMAP milestone 2 measures calibration and deaths instead of the single-pull error.
- Add ROADMAP.md, the owner's standing rules in AGENTS.md, and the CI accuracy benchmark
  (`tests/accuracy_benchmark.py`, `tests/test_accuracy_benchmark.py`, `tests/fixtures/benchmark/`).
- `holdout_trials.run_rows(rank=False)` plays only the advice for each source.
- `ability_comparison.bands` calls `enemy_lifetimes.calibrated`; it called a missing `gear_trials.calibrated`.
- Check replay inputs and separate opening Consecration, minimum health and cast issues.
- Check trial records and separate gear controls, stat normalization and omitted spell comparisons.
- Check item changes and condition shares and separate the two mana payment checks.
- Check catalog and auction records and separate item stats, consumable prices and enhancement values.
- Check gear report types and separate aura, worn item and location summaries.
- Check boss spell and aura observations and separate measured melee and cast samples.
- Check enemy observations and separate level selection and landed swing samples.
- Check cumulative history records and separate health corrections, log refresh and pull sampling.
- Check enemy lifetime and projection records and separate health corrections and damage scaling.
- Check performance report records and separate the alternative Holy Strike timing calculation.
- Check defense and talent report inputs and separate shield events, creature levels and critical strike estimates.
- Check Wisdom calibration types and separate ground tick diagnostics and paired returns.
- Check threat samples and separate player events, delayed readings and Righteous Fury observations.
- Check talent planning and build types and separate the spell cost discounts from other talent effects.
- Separate prediction errors, stat changes and report rows and check types in the run comparisons.
- Check validation totals and separate per-measure errors, swing outcomes and shield reports.
- Check recorded cast and shield data and separate target windows, fixed actions and block matching.
- Check export inputs and separate the difference flags and bootstrap errors.
- Check conversion samples and tooltip fits and describe numeric rounding results to mypy.
- Check combat summary and aura records and separate gear parsing and damage totals by school.
- Check log parser statistics and separate regeneration, enchant evidence and per-pull spell ranks.
- Check mana samples and cast ledger types and separate recovery comparisons from reporting.
- Check types in the aura and item parsers and separate tooltip and camp effect checks.
- Check saved snapshot types and separate the pull window, spell lookup and armor comparisons.
- Check types in rotation inputs and separate formula comparisons and profile selection.
- Check the score table inputs and separate attacker overlap, armor kits, blessings and profile details.
- Check run window, kept export and character snapshot fields in the refresh.
- Report lowest health separately when the first landed swing shows a full start and the prior reading is stale.
- Check the event records for each pull and separate swing matching, aura selection and cooldown conversion.
- Declare the combat log event fields and check types in the proc, mana and debuff reports.
- Check model inputs and swap results and separate per-stat calculations from gear comparisons.
- Check gear plan and encounter score types and separate set bonuses, baseline scores and swap descriptions.
- Check the product types for summoned items and separate tooltip triggers, outcomes and proc rates.
- Check types in the item, proc and spell calculations and separate enchant bonuses from scoring.
- Type the healer state and separate recorded healing, reaction time and individual replay trials.
- Mypy checks the shared combat state and the bodies of the pull simulator and its three mixins.
- Split the pull simulator’s targeting, threat, healing, item proc and incoming damage calculations into helpers.
- Mypy checks unannotated functions in new modules and in existing modules that pass on Linux and Windows.
- The replay report compares lowest health with variation between trials and lists pulls outside the simulated
  5th to 95th percentiles.
- The pull simulator skips generated swings while an enemy flees. Recorded swings keep their times.

## 0.5.147 (2026-12-17)

### Added

- The minimap button turns red, and its tooltip and `/fpl status` name the problem, when the PC's last code update
  or table build failed, the tables haven't been built from a save for an hour, or the PC service hasn't run for
  30 minutes (`U.serviceHealth`, `FPLServiceHealth` format 1 from `ServiceHealthData.lua`, written by
  `pipeline/service_health.py`). Nothing prints in chat.

### Changed

- The PC service restarts itself on new service code: the scheduled task's process supervises `fpl_service.py
  --child` and starts it again after an update to `SERVICE_CODE`, or a minute after it stops for another reason.
  On 17 December a service running code older than its checkout ran `deploy.ps1` every idle minute from 11:38 to
  13:41, because it compared the `.toc` without `RunReviewData.lua`; a deploy that leaves the addon different now
  counts as failed.
- Renames of generated files and table rollbacks are tried again for up to 3.1 s on a Windows access or sharing
  error (`generated.replace`).

## 0.5.146 (2026-12-17)

### Added

- A review of the last dungeon run in game (`RunReview.lua`, `/fpl review`). The after-run report
  (`pipeline/run_review.py`) writes it about 35 minutes after the run's last pull as `RunReviewData.lua`
  (`FPLRunReview`, format 1) and installs it; the window opens once after the next /reload or login, out of combat
  and outside an instance. It says where your health got lowest and what was going on then (enemies on the healer,
  Holy Shield's share of the swings at you, mana when the pull opened), Holy Shield's share of the enemy swings over
  the run, your mana at the first and last pull, and up to three pull sizes on which the replay with the advice did
  better than your casts, with the casts that differed most and what the difference was worth. The after-run
  report opens with the same text.
- The after-run rows keep the mean casts per pull of both replays and the log's facts per pull (`play`).
- `tools/deploy.ps1` installs `RunReviewData.lua` from `inputs/`, or an empty one, so the after-run report can
  replace it in the installed addon.

## 0.5.145 (2026-12-17)

### Changed

- Inside instances, where a target's type and GUID are hidden, Exorcism and Holy Wrath join the order when
  Exorcism's range check answers true or false on the target (`RotationAdvice.exorcismReach`).
- The dungeon tips list trash kinds with a mana bar ("Mana bar (casters)"). `enemy_observations` reads each
  creature's power type from the advanced log fields (scan cache version 4) and kind profiles carry `power`.

## 0.5.144 (2026-12-17)

### Changed

- The damage meter reader and the gear and advice table checks read the player GUID inside `pcall`, like the
  rest of the addon's `UnitGUID` calls.

## 0.5.143 (2026-12-17)

### Changed

- The rotation panel's refresh wait is one expression with its rule in a comment; the mock's line counts are
  unchanged (idle 42,242, pull 344,390 lines per minute). `R.rebuild` reads the player GUID once, inside `pcall`.
- The PC service fetches before it takes the checkout lock, so a slow fetch never holds up a build, and reports a
  failed `deploy.ps1` once until the failure changes or a deploy succeeds (it still retries at every check).
- The repository standard's addon cost table has the 17 December figures.

## 0.5.142 (2026-12-17)

### Added

- Workarounds.lua samples, once a second in a pull, whether Holy Strike's range answer on the target changes
  (`events_<place>.reach`). A target that falls under 20% health (Hammer of Wrath turns usable) and then leaves
  melee range is most likely fleeing; this shows whether that range answer is readable in combat.

## 0.5.141 (2026-12-17)

### Added

- Written tips per dungeon (`pipeline/dungeon_tips.py`, RotationData `dungeon_tips`). Between pulls inside a
  dungeon the panel's notes list the trash that lives 15 seconds or more alone there ("Open Crusader + Judgement
  on: ...") and the Undead and Demons seen there ("Exorcism hits: ..."), up to five names each. The game hides each
  mob's name inside a dungeon, so the live glows cannot apply these per mob; the player, who can see it, does.
## 0.5.140 (2026-12-17)

### Added

- When the PC's pre-pull seal differs by pull size (`prepull_bands` in RotationData.lua, one
  `live_encounters.prepull_pick` per size), a dungeon target out of combat makes both Seal of the Crusader and Seal
  of Fury glow, each labelled on its button with the sizes it is for (on the 16 December history: Crusader "1-4",
  Fury "5+"). The Next line names both. A seal already up does not glow again. The pack's size is unknown to the
  addon until the pull starts, so the player, who can see the pack, picks.

## 0.5.139 (2026-12-17)

### Changed

- Before a dungeon trash pull the panel shows the seal the PC picked over all recorded trash pulls
  (`prepull_seal` in RotationData.lua, `live_encounters.prepull_check` and `prepull_pick`). On the 16 December
  history at level 52 that is Seal of the Crusader: sealed before the pull it adds 308 +/- 47 threat per pull net
  of mana, and the boss band's own check (+1,377 +/- 192) makes it the boss opening seal. Inside a dungeon the
  target's name is hidden, so the lifetime-by-name rule could never show Crusader there; it still decides outside
  dungeons. Measurements: docs/parser-validation.md, "Seal of the Crusader before the pull".

## 0.5.138 (2026-12-17)

### Added

- Workarounds.lua records every read that could tell dungeon mobs apart without their hidden names: class, sex,
  power type and maximum, family, creature type, boss and lieutenant flags, cast bars, raid marker, threat, and
  whether Exorcism, Holy Wrath, Turn Undead and Hammer of Wrath answer range or usable on the unit. It also records
  the player's map, map position, subzone and instance. The last 30 targets before a pull are kept per place
  (`targets_instance`, `targets_world`), and a pull counts enemy casts started on nameplates. Nothing here changes
  the display.
## 0.5.137 (2026-12-17)

### Changed

- The tables the PC writes (`ItemScoreData.lua`, `RotationData.lua`, `AdviceData.lua`) carry a `format` number
  (`generated.TABLE_FORMATS`, 1 for each). At load the addon sets aside a table whose number differs from its own
  (`U.TABLE_FORMATS`) and `/fpl status` names it; a table without the field is read as format 1. The PC's
  readers of `RotationData.lua` (`lua_data.read_table`) refuse another format the same way.

## 0.5.136 (2026-12-17)

### Changed

- The addon's version is written only in the .toc's `## Version`; ForeverProtLogger.lua reads it at load with
  GetAddOnMetadata, and the README no longer repeats it.

## 2026-12-17

### Changed

- The handoff lists the items review 7 left open; the review is in `workflow/review-7-2026-12-17.md`.
- The PC service undoes a fast-forward that stopped partway, and falls back to `git reset --hard` when
  `reset --keep` can't move back after failed tests (the tracked files were clean before the update). If HEAD
  still can't move back, the watcher starts no build and the service tries again at each check. A rejected
  commit costs no GitHub requests, and a commit whose CI failed is asked about every 10 minutes instead of every
  minute. Pull requests also run the complexity test, the workflow pins its actions by commit and reads with a
  `contents: read` token, and the user guide and test notes give the 30 snapshots kept and 3 in full.
- An update that changes only the addon or the docs runs the addon's fast tests on the PC (about 30 s); any other
  update also runs the refresh, score pipeline and service tests (about 4 minutes while a build runs).
- The refresh's unattended path annotates every function and mypy requires it: `fpl_refresh`,
  `after_run_job`, `run_orders`, `rotation_report`, `advice_data` and `build_item_scores`. The refresh returns a
  `Built(ok, log)` record; a run to skip is `None` and a failed export step raises `StepFailed`, in place of the
  `SKIP` object and tuple-or-sentinel results.
- Coverage counts branches as well as statements; the floor is 82% of both (the suite covers 82.7%). New tests
  of the rotation comparison report, the whole-run report and the refresh's whole-run order step. The whole-run
  report no longer fails on a run that took no damage. The PC service's fast tests include the run-order,
  whole-run and table-format tests.
- The PC service checks for new commits every minute (was 5) and waits 5 minutes between retries of one
  commit. CI runs a quick set on pull requests (Ubuntu Python 3.11 tests, ruff, and mypy or luacheck for the
  parts that changed, from `tools/changed_parts.py`); the Windows and Python 3.13 tests and coverage run on
  master pushes that change Python. One `gate` job passes when every job that ran passed, and it is the only
  name in `.github/required-checks.txt`.
- `config/constants.yaml` names only the game's install folder. `pipeline/game_paths.py` derives the AddOns,
  Logs and log archive folders and finds the SavedVariables file under `WTF/Account/*/` (the newest when several
  accounts have one), so the account folder is no longer in the repository. An untracked `config/local.yaml`
  overrides any setting for one PC.
- `tools/deploy.ps1` copies the addon and the tables into a staging folder beside the installed addon, then
  renames them into place and replaces the `.toc` last, so a failed copy leaves the installed addon as it was.
  The service, the refresh and `deploy.ps1` read a `.toc`'s file list one way (`table_install.toc_files`), and
  the service finds the addon folder with `table_install.addon_dir`.
- The PC service tries a commit again, up to 3 times, when its fast-forward or pip install fails or its fast
  tests hit the time limit; only failed tests reject a commit at once. A commit must pass the checks listed in
  `.github/required-checks.txt` at the installed commit as well as its own, so it can't drop a check from the
  list. Moving back after a failed update reinstalls the checkout's `requirements.lock` with hashes checked in
  place of an unhashed `pip freeze` list.
- The coverage floor is 83% (was 79%); the suite covers 84%, `fpl_build.py` 87% (the replay fixture runs the
  export in a child process, which coverage now follows) and `fpl_service.py` 82%. New tests: every script's
  `--help` (`tests/test_script_help.py`), the service loop, the watcher process and log trimming.
- CI runs `mypy` over `pipeline/` and `model/`. The service and install code (`fpl_service`, `checkout_lock`,
  `table_install`, `generated`, `step_cache`, `step_trace`, `lua_data`, `snapshot_archive`, `fpl_common`) and
  `model/cast_replay.py` annotate every function, and mypy requires it of them. The service's state file and the
  step cache's entries are `TypedDict` records. `boss_spells.clear_cache()` replaces the attribute that was set on
  `boss_spells.load`.
- Functions that took 12 to 26 parameters take records: replayed pulls reach `row_for` functions as one
  `simulation_residuals.ReplayCase`, cast replay's fight settings are `cast_replay.Opening` and `FightEvents`,
  the refresh's build settings are `fpl_refresh.BuildTarget`, and the gear options scan is
  `model_modes._OptionScan`. Results are unchanged (per-call hashes over the test suite, and every replay
  experiment's rows on the replay fixture).
- Every function in `pipeline/` and `model/` except `forever_prot_weights_model.simulate` has a radon complexity
  of 30 or less, counting `and` and `or`. `tests/test_complexity.py` checks it; radon is in
  `requirements-dev.lock`. The splits keep every result: per-call hashes of the split functions over the test
  suite match the previous master.
- The stat-weight model's command line moved from `model/model_modes.py` to `model/weights_cli.py`.
- The PC service installs a commit only when every check named in that commit's `.github/required-checks.txt`
  finished with success, so a commit whose jobs GitHub has only partly listed waits. It reads the checks without a
  login first and, on 401/403/404 (a private repository), again with `FPL_GITHUB_TOKEN` or the credential git uses for
  github.com.
- `requirements.lock` and `requirements-dev.lock` pin every package with hashes; CI and the PC service install from
  them. CI runs the tests on Windows and Ubuntu with Python 3.11 and 3.13, a coverage job with a floor that also
  measures child processes, and luacheck 1.2.0 from luarocks.
- `pipeline` and `model` are imported as packages everywhere (`from pipeline import fpl_common`) instead of bare
  module names from a path that held both folders; a script run as a file puts the checkout root on the path
  first. No module reads another module's underscore names: the event kinds are `pull_events.EV_*`, and the
  helpers other modules used are public (`pull_rules.run_stats`, `pull_init.random_stream`, `Pull.schedule`,
  `rotation_table.live_plans` and others). `tests/test_import_graph.py` checks both.

### Fixed

- An extra attack (Windfury) in the pull simulator that killed its target applied the landed-hit effects (Judgement
  refresh, seal hit) to the next focused enemy, or raised TypeError when no enemy was left; it now applies them only
  while the struck enemy lives, as a white swing does. `enemy_health.py`'s recorded-cast check stopped on this.
  `enemy_lifetimes.validate_casts` takes the log paths, and the replay fixture test runs it.

## 2026-12-16

### Added

- The refresh's talent order (advice_data.py) keeps the stored plan when a new search ends on another build and that
  build does not win on the newest near whole runs (talent_builds.plan_check), so a one-trial search cannot swap
  points that are tied within its noise. talent_runs.py takes `Stamina+N` builds; its code moved to
  pipeline/talent_builds.py.
- pipeline/boss_auras.py reports, for each boss near your level, the aura and the Hammer of Justice place the event
  simulator picks with that boss in place of the recorded boss pulls' boss. boss_spells.timeline takes a factor per
  spell school for a resistance aura. At level 52 no boss moved off the band's advice, so the addon is unchanged.
- pipeline/talent_runs.py compares talent builds on whole recorded runs with mana, cooldowns and Forbearance
  carried between pulls, as a check on the one-pull talent search. On 16 December it keeps the installed path
  (Sanctified Judgement 53-55, Sacred Arbiter 56, Deflection 57-60): Deflection leads Toughness there by 1.2% of the
  survival cost, where the one-pull search had them tied.
- pipeline/run_orders.py compares each band's installed order and its one-step variants on whole recorded runs
  with mana and cooldowns carried between pulls, and keeps a candidate only when it wins on all runs pooled and on both
  halves by date. The PC refresh runs it (--auto) before the item scores, and the rotation build holds a band's
  pick when it was measured against the installed order. On 16 December it picks dropping Consecration on 2-4
  attackers and dropping the Seal of the Crusader opener on a single boss.
- pipeline/whole_runs.py plays whole dungeon runs with mana, cooldowns and Forbearance carried between pulls, your
  logged spends and Cannibalize between pulls, and compares the advice against the one-pull assumption (fresh
  mana and cooldowns every pull).
- Projected boss pulls cast each boss's own spells from `config/boss_spells.json` (227 bosses), built by
  `boss_spell_build.py` from the cmangos classic database, the 1.12 spell table and the creature spells in the logs
  (`boss_spell_scan.py`). Forever's level scaling of creature spells, the mitigation of each kind of spell and the
  share of timer casts bosses get off are measured from the logs.

### Changed

- The survival cost (live_encounters.survival_costs) adds DEATH_COST, 2.0 healer pools, to a run in which you die.
  A death ended the run's costs early, so it could score less than surviving a long pull.
- The shared run code of run_orders.py (installed orders, the run policy, a pull's survival cost, playing a run, level
  weights and paired totals) moved to pipeline/run_trials.py so talent_runs.py can use it.
- The in-game self-check report (pipeline/client_checks.py) says "waiting" instead of "fail" for an addon or table
  file installed after the game last loaded the addon: the client reads the AddOns folder only at login and
  /reload. The refresh log counts these apart from failures.
- The carried-run simulator adds a fitted step per gap besides the fitted rate between pulls
  (carried_runs.fit_outside); the shared run code moved from whole_runs.py to pipeline/carried_runs.py.
- replay_experiment.load_orders reads the threat profile's reserve_shield: the installed 2-4, 5+ and boss orders
  keep Holy Shield's mana in game, and the replays spent it.
- Boss spell profiles read spells with no cast event from their uses on the group, count hits absorbed whole, fold a
  channel's damage into its cast, and drop database spells the logs never show. Bosses with C++ AI take their timers
  from the mangos-classic ScriptDevAI scripts (13 bosses). The Alcaz Prison bosses, Katerina the Cleaner's Grievous
  Garrote among them, now deal their logged spell damage in projections.
- A projected boss not yet met hits as hard as its dungeon's projected elite trash times the classic ratio of its
  melee to the trash's (times 1.177 from level 40), in place of the melee of the recorded boss it replaces.
- The background refresh scans new logs for creature spells and applies them to the boss spell catalog
  (inputs/auto/boss-spells.json), so a boss met since the catalog was built casts what the logs recorded. The scan
  and build rules moved into boss_spell_logs.py and boss_spell_model.py; boss_spell_scan.py and boss_spell_build.py
  are their command lines.
- A use effect with a 5 minute or longer cooldown counts on a boss profile for the share of boss pulls it is ready
  on (item_effects.BOSS_READY, measured on nine runs: 77% at 5 min, 60% at 10 min, 40% at 20 min) instead of every
  boss pull.

### Fixed

- A replayed pull's recorded changes of maximum health (buffs starting or ending, Setup.hp_changes) keep their size
  against the maximum they were recorded under (Setup.hp_base), so a sheet with more Stamina keeps its extra health
  through them; the survival cost's lowest-health term uses the share of the maximum at that moment
  (live_encounters.lowest_share). On whole runs 10 Stamina had raised the survival cost by 0.67% and now lowers it
  by 2.7%. Gear scores, the talent search and the rotation tables play pulls without such changes and are unchanged.
- Replays of pulls read from a combat log play a group member's Thorns (the pull's logged hit for every enemy swing
  that reaches you) and Windfury Totem's extra attacks at their logged damage, as the party source. Retribution Aura
  answers the enemies' melee abilities there as in the mechanical replays, and Muscle Tear and Sinister Strike count
  as melee abilities. Replays with your casts went from -1.1% threat and -2.9% damage against the log over nine
  held-out runs to -0.1% and -0.5%.
- Replays of pulls read from a combat log (recorded_encounters) gave every pull the item procs of the template
  snapshot's gear: Fiery Weapon and Girdle of Extracted Answers' block damage were played in logs from before you
  wore them. A pull now plays an item's procs only when its COMBATANT_INFO shows the item in that slot, and an
  enchant's only when the slot held the same enchant. Replays with your casts went from 5.4% too much damage and 7.8%
  too much threat over nine held-out runs to -2.9% and -1.1%.
- holdout_runs.py and the after-run report predicted a dungeon's bosses with the boss spell catalog built from every
  log, the run's own included. Each run now uses the catalog rebuilt from the logs before it
  (boss_spell_model.before, `--boss-scan`). The log's threat in the held-out report counts every source, as the
  simulated threat does.
- Replays of recorded pulls set the talents to the log's COMBATANT_INFO ranks instead of the template's. Older logs
  had played with Shieldsworn's mana returns they did not have, so the simulated pulls ended 100 to 250 mana above
  the logs.
- The event simulator hit with Hammer of Wrath rank 1's damage (286 to 314) while it paid the highest learned
  rank's cost. At level 52 that is rank 2 at 360 mana, 369 to 408 damage at zero spell power. The damage now comes
  from the learned rank's tooltip (pull_replay.hammer_range).
- The group healer is fitted on your main healer's pulls only. The Alcaz Prison run of 16 December was healed by another
  priest while your main healer played Shadow; its 36 pulls had been part of her fit and made her look like she cast more,
  smaller heals. That healer has a fit of its own (OTHER_HEALERS) and replays of the pulls it healed use it.
- The group healer's direct heals are fitted on the newest 320 healed pulls and Prayer of Mending on every pull since
  the healer learned it. The model had given her about two thirds of her recent heal casts and 506 Prayer of Mending
  heals where the logs have 370.
- Replays compare lowest health on pulls whose maximum health changes by more than Ogre Dominance's 15 HP steps
  (Mark of the Chosen, party buffs). Alcaz Prison has 31 comparable pulls instead of 14.

- Replay Krol'dok Resolve in Alcaz Prison and halve that heal during recorded Mortal Strike windows.
- Use the 30 second Force of Will cooldown when the item tooltip omits it.
- Simulate worn Fiery Weapon procs. Compare the same damage sources for logged and simulated threat.
- Score Bloodclot Band from level-weighted periodic bleed damage. Exclude non-bleeding debuffs.
- Named bosses keep their cumulative order when no comparison can preserve every utility cast.
- Historical pulls use the preceding sheet for block value when available.
- Enemy profiles recognize off-hand swings even when too few attacks establish a higher miss rate.
- Historical formula replays use the recorded Holy Strike rank for weapon scaling, Holy damage and mana.
- Historical replays follow changes to Retribution Aura during a pull.
- Simulated Judgements follow the current target unless a replay specifies another enemy.
- A lethal hit stops the simulation. Later casts and swings no longer count toward a kill.
  A failed pull cannot earn a faster clear by ending at the time of death.

- Replay reports include Shield Specialization returns from landed Holy Strikes in the refund count.
  The mana balance already included those returns.

- Candidate swaps include Forever set thresholds. Timed spell power bonuses use proc uptime.
  Gear plans and tooltip caveats give the reason for omitted effects.
- Gear plans honor equipped copy limits and score damage per block like the worn tooltip.
- Event reports count pulls, sessions and weight after limiting the sample to nearby levels.
  They apply the level cutoff only after excluding incomplete kills.
- Enemy profiles store level, health and sample count in JSON rows so the PC refresh can write them.
- After-run reports, advice comparisons and defensive studies select the correct attacker band again.
  Holdout forecasts and joint gear and rotation searches use the enemy health module for encounter setup.
- Reports date runs by their first pull and show net mana differences in mana per pull.
- The rotation comparison applies Shieldsworn to Holy Strike and Warchief's Blessing to Cleanse,
  Devotion Aura, Retribution Aura, Hammer of Justice and Divine Shield. A group with no shared priority
  no longer stops the cumulative build. The PC self-check reads snapshot IDs from generated Lua tables.
- The Consecration report shows kill time for event plans and damage relative to Speed for single simulations.
- Alcaz projections use measured creature levels and health after the first recorded visit. Enemy profiles
  show each observed level and health pair and all incoming damage abilities.

### Changed

- Gear comparisons measure hit and expertise gains and losses against the enemy levels in each profile.
- Ruff checks the 120-character line limit. Tooltip exclusion rules have a separate module.
- The analytical gear model separates incoming damage, attacks, mana and item changes.
- Python commands import their shared calculations from library modules. Direct script names stay the same.
- The refresh and saved-run replay share one module for grouping runs and naming exports.
  Holdout checks and gear weights share the same stat conversions.
- The theory report compares event priorities and shows how removing each ability changes the result.
  The timed rate optimizer is retired. The separate payment audit replays supplied casts.
- The event simulator applies haste once to global cooldowns, including casts before combat.
  Holy Strike keeps its 1.5 second global cooldown.
- Shieldsworn allows direct spell blocks for six seconds after Holy Strike. The simulator
  accounts for the blocked damage, Holy Shield charges and mana returns.
- Talent comparisons and the Shieldsworn respec use the same event mechanics on described and recorded
  fights. Removing Shieldsworn or Sanctified Judgement removes its effects. Holy Conduit discounts all
  four spells in its saved text. Failed replanning keeps a compatible cached talent order.
- Performance reports compare event orders on each pull and check their example casts against the payment audit.
- Recorded rotation comparisons use paired event simulations for the shared order, individual pulls,
  held-out pulls, mana reserves and delays between casts. They include heals after the last enemy dies.
- Speed, Sustain and Survival use event trials even when enemy health is incomplete. The trials set
  each opening mana fraction explicitly and compare affordable Consecration ranks while protecting
  Holy Shield. The report shows the chosen rank and ability order.
- The cumulative search plays each order on the event simulator. The 2 to 4 attacker comparison
  measures the threat gained per additional mana spent on Consecration.
- The standalone seal, gear and low-mana comparisons use the same event policies as the live grid.
  Wisdom reports separate unused returns at the mana cap. Hold checks the last five seconds even
  between swings.
- The event simulator builds the in-combat seal tables for single enemies and bosses. It checks the
  group healer's cost, net threat and damage on the cumulative enemy for each band.
- The event simulator compares pre-casting Fury or Crusader and keeping an active Fury before a boss.
  Without enough isolated kills it uses the cumulative boss duration.
- Event item comparisons apply timed per-hit reductions and look up client proc rates by item ID.
  The command identifies unsupported effect lines instead of dropping them.
- Order comparisons read the installed Holy Shield reserve and generic boss priority. They repeat the
  search with Hammer of Justice when its position affects the order.
- Gear stat weights come from paired event simulations for trash and bosses. A pack size missing from
  the latest run still gets a gear profile when the cumulative history supports it.

## 0.5.135 (2026-12-16)

### Changed

- The PC refresh keeps every text of the addon's text archive (`DB.texts`) it reads in
  `inputs/auto/save-copy/text-archive.json.xz` (`snapshot_archive.update`), and `fpl_sv.load_sv` adds them back
  with each entry's first and last snapshot widened over all reads. The gear scores carry `texts_archived = true`,
  and the addon then drops the texts last seen at or before the scores' snapshot. In the mock with the 16 December
  save the addon's Lua memory fell from 14.2 MB to 10.2 MB and the saved file from 2.9 MB to 1.5 MB; the save read
  back through the archive held all 2,350 texts with the same snapshot ranges.

## 0.5.134 (2026-12-16)

### Changed

- The gear score table stores each catalog row (listed items scored on the PC) as an array of its values, with
  caveat and scenario lists stored once (`gear_payload.pack_catalog`); the addon unpacks an entry when a tooltip
  shows it. Tooltips are unchanged: all 395 entries of the 16 December table unpack equal to the old rows. The
  table's Lua memory fell from 2.8 MB to 1.9 MB and its file from 1.22 MB to 0.92 MB.

## 0.5.133 (2026-12-16)

### Changed

- The addon keeps the newest 3 snapshots whole instead of 20, plus every snapshot newer than the one the installed
  gear scores were built from, up to 20: the PC archives every snapshot whole before it builds
  (`pipeline/snapshot_archive.py`), so a slimmed copy in the save loses nothing. A saved
  `keep_full_snapshots = 20`, the old default, becomes 3. In the mock with the 16 December save (30 snapshots) the
  addon's Lua memory fell from 14.8 MB to 9.8 MB and the saved file from 5.0 MB to 3.0 MB.
- `fpl_sv.load_sv` reads a snapshot the save holds slimmed from the archive when the archive holds it whole.

### Removed

- `snapshot-archive.json.xz` in the repository root, a test leftover.

## 0.5.132 (2026-12-16)

### Added

- The PC sorts every gear item in the saved bags and bank into Wear (beats the worn item in every pull size), Keep
  with the fights or situation it wins (a pull size, a boss, swimming, a profession tool, a best balanced or
  survival set, a higher level) or Sell with its vendor price (`pipeline/inventory_verdicts.py`). Off-type armor
  must win by 3 (cloth), 2 (leather) or 1 (mail) times its error margin. The list heads
  `encounter-gear-scores.md`; in game a bag item's tooltip gets one line such as "FPL: Keep (swimming)", and
  `/fpl gear list` prints the whole list with the total vendor value of the Sell items. Item records in the
  export carry the item's vendor price.

## 0.5.131 (2026-12-16)

### Fixed

- A bag or chat copy of the item the score table was built with, taken off since, showed its old "equipped" value.
  It now shows as a candidate against the item worn now in that slot.

## 0.5.130 (2026-12-16)

### Changed

- Refresh the existing Cleanse button layer after learning a dispel or changing action bars out of combat.

## 0.5.129 (2026-12-16)

### Changed

- Keep Holy Shield first below half health in Auto and in manual Survival, even during a threat warning.

## 0.5.128 (2026-12-16)

### Changed

- Estimates for new items use the net change in hit and expertise, including losses at the cap.

## 0.5.127 (2026-12-16)

### Changed

- Split the panel refresh, event handling and startup checks into smaller functions.
  The panel reuses its row data between draws.

## 0.5.126 (2026-12-16)

### Changed

- Tooltip estimates explain why a stat or effect is missing. Item hovers reuse the drawing functions
  and prepare detailed notes only with Shift held.

## 0.5.125 (2026-12-16)

### Changed

- Rotation state, the panel and the gear command use the private addon namespace.
  Other addons can use the former global names without interfering with the panel.

## Earlier entries

- [16 December through 0.5.124](docs/archive/changelog/2026-12-16-through-124.md)
- [15 December](docs/archive/changelog/2026-12-15.md)
- [14 December and earlier](docs/archive/changelog/2026-12-08-to-14.md)
