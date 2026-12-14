# Changelog

## 0.1.35
- **Adboards preview now spans the ENTIRE video (0% to 100%) using the USM `@SFV` seek table.** Long videos like `p_global` (367 MB, ~11 minutes, 1,532 keyframes) previously only sampled the first ~20 seconds; now 30 keyframes are sampled evenly across the full duration via instant byte-offset seeks (showing all rotating sponsors: BMW, McDonald's, BOSS, Nike, Hyundai, Yokohama, Gatorade, Hublot, etc., with exact timestamp in seconds).

## 0.1.34
- **Adboards tab: instant in-memory preview (no external `ffmpeg` needed) + Custom Adboard Creator & Injector.**
  - Uses `PyAV` bundled inside the `.exe` and fast partial reads from `Data\\dt90_x64.cpk` (head+tail seek, ~0.04s instead of reading full 367 MB `.usm` files).
  - Clicking any pattern (such as `p_global`, `p_engpremierleague`, etc.) immediately shows its native resolution, duration and up to 10 sampled LED frames with a frame slider (`<` / `>`) plus **Export PNG template** at exact native dimensions (e.g. `1024x96`).
  - **+ Create custom adboard...**: build a new LED adboard from 1 or more PNG/JPG/WEBP images (static or animated loop with configurable seconds per slide) or from a video (`.mp4`/`.webm`/`.avi`/`.mov`), encode to 30 fps MPEG-1, mux into a valid CRI `.usm` using the chosen base pattern's shell/models/collision, and inject directly into `livecpk\\FLOTPE`.

## 0.1.33
- **New Adboards tab: browse and assign LED adboards (`bill` patterns) to any competition (`comp_id`) or home club (`team_id`).** Reads all available patterns from `Data\\dt90_x64.cpk` (game defaults) and active Sider `livecpk` roots (adboard packs and PES KitLab `KitCreator`), parses `common/bg/model/bg/bill/config/config.xml` safely (ignoring `//` and `###` comments), and writes overrides to `livecpk\\FLOTPE\\common\\bg\\model\\bg\\bill\\config\\config.xml` with *Save adboards* or *Save All* without touching game CPKs or packs. Rules are placed both at the top and bottom of `<bill>` keeping club priority over competition, with *Use competition's adboard* (suppresses a base club rule), *Restore original*, and optional first-frame `.usm` preview when `ffmpeg` is available.

## 0.1.32
- **Daily Updater: new rating model, calibrated on EA FC 26.** Players that the game does not have (or free agents reused for them) used to get `0.55 x squad average + 0.45 x a value bracket`, so a 200 M player and a 80 M one came out the same and nobody passed ~88. Now:
  1. The Transfermarkt market value gives a FIFA-scale overall (log scale: 0.1 M = 58, 1 M = 68, 10 M = 78, 70 M = 87, 200 M = 91, for a 24-28 year old), plus up to +6 for players over 28 (Kane 32 at 65 M = 90) and +2.5 for keepers. The FotMob season rating, when there is one, adds or takes up to 4 (3 per point from 7.0). Checked against 33 EA FC 26 ratings sent by Javier (Mbappé, Haaland, Kane, Pedri, Rodri, Van Dijk, Courtois...): mean error about 1.5.
  2. FIFA scale to FL scale: FL squeezes the range (its club players average 74.9; the same references average 84.2 outfield and 90.8 in goal), so FL = 74.9 + 0.40 x (FIFA - 66), keepers 78 + 0.6 x (FIFA - 66). A 200 M striker gets 85-86, a 1.5 M Colo-Colo midfielder 76, a 0.3 M Primera B forward 74.
  3. Abilities: instead of the same flat numbers for everyone, a new player copies the profile of a real FL player with the same position and a similar level, height and age, moved to the wanted overall. A short winger gets speed and dribbling, a tall centre-back heading and jump, in FL's own proportions.
  The division fit of 0.1.31 still runs afterwards. Players the game already has keep their FL abilities as before. Not yet verified in game.

## 0.1.31
- **Daily Updater: top clubs keep their ratings.** In 0.1.30 *Own league (auto)* pulled a club down to the strongest other club of its league, so PSG (3.5 above the rest of Ligue 1 in FL), Bayern (3.2) or Real Madrid (0.7) would have lost points. Now, in its own league, a club is only moved when it is more than a division (4 OVR) outside the range of the other clubs. Checked on Javier's tables: PSG, Bayern, Real Madrid (Mbappé stays 83), Colo-Colo and the Primera B clubs are left as they are; *Level as* a league plus divisions below works as before (Colina 74.4 -> 69.4).

## 0.1.30
- **Daily Updater: realistic ratings for each division.** The stars a club gets in the game come from its squad (average overall of its 11 best players). The updater kept the FL rating of every player it recognised by name, and FL rates many lower-division players like top-flight ones: Atletico Colina (Chilean third tier) came out at 74.4, above almost all of Primera B (71.4 to 74.6; Primera 76.0 to 78.1), with 2.5 stars. Now, after building the squad, every player of the club is moved by the same amount (matched players keep their own profile) until the club's level falls between the weakest and the strongest club of its league. New row under the source bar: *Fit ratings to the club's division* (on by default) and *Level as* (type to search): *Own league (auto)*, or a league plus how many divisions below it the club plays (about 4 OVR per division, capped at that division's average). The choice is remembered per club (`%LOCALAPPDATA%\FLOTPE\daily\division_levels.json`), so a club with no league in the game, like Colina, only needs it once. Checked on Javier's tables: Colina with *Primera B, 1 division below* goes from 74.4 to 69.4 (every player -5); Primera and Primera B clubs already fit and are left as they are; a second run changes nothing. Not yet verified in game.

## 0.1.29
- **New Chants tab: see and change the chants (cánticos) the fans of each team sing.** The game links each team id to its songs in `common/sound/match/ChantList.bin` (`Data\\dt44_all.cpk`, format "SECD": team rows -> slots -> 144-byte records with the `CHANT.acb` cue name, e.g. `SP_R1256_001A` = Colo-Colo). The tab lists every team (filter by league or by typing; red = no chants, only the generic crowd; blue = changed), shows the songs of the selected team with their length, and plays them (CRI HCA from `CHANT.awb` with `cridecoder`). On the right, type a team, tag or id to find chants and **Give** them (or double-click) to the selected team; **Remove chants** and **Restore original** undo it. The file is rebuilt (checked byte-identical against the game's own) and written to `livecpk\\FLOTPE\\common\\sound\\match\\ChantList.bin` with *Save chants* or *Save All*; the CPK is never touched. New audio (real chants of clubs that have none) is not added yet: only songs already in the game can be assigned.

## 0.1.28
- **New Callnames tab: see and change the name the commentator says for each player.** Pick the commentary language (found from `Data\\dt41_<lang>_all.cpk`, Argentine first) and a team: every player shows his callname (`Player.bin` +0x04, 0 = his own id), the name it says and whether the commentator has audio for it (red = he says nothing). On the right, type a name or id to search all callnames with audio (the game's own edit list `EditPlayerName_<LANG>.bin` plus every player id that has audio), press **Play** to hear it and **Assign** (or double-click) to give it to the selected player. **Auto-match team / league** gives every player without audio the callname of his surname when it exists. *Use his own name (0)* undoes it. Written with *Save All* (livecpk and EDIT00000000). Audio preview decodes the game's CRI HCA clips with `cridecoder` (MIT).

## 0.1.27
- **eFootball PES 2021 support (beta).** The game folder can now be a plain PES 2021 (it is recognised by `PES2021.exe`): Sider is looked for next to the exe (no `SiderAddons`) and the output goes to `livecpk\\FLOTPE`, registered in `sider.ini`. New *Use PES 2021* button (finds the Steam install and the newest `EDIT00000000` of `Documents\\KONAMI\\eFootball PES 2021 SEASON UPDATE`); FL 2027 is still detected first. Checked on the real PES 2021 tables (663 teams, 17,782 players). Not yet verified in game: Daily Updater, Stealer, Minifaces. Install Sider with EZ EDITOR 0.1.6+ first.

## 0.1.26
- **Warning when the source lists more than 40 players.** The game's squad record holds 40, so the rest cannot be written (Colo-Colo lists 45 on Transfermarkt). The plan now warns and names who is left out (the least used).
- **New players no longer inherit a commentary name.** Players created from the template copied its `callname_id`, so the commentator could say another player's name; it is now 0 (use the player's own id).

## 0.1.25
- **FotMob "Last XI" keeps the positions and sides the players really played.** It used to rebuild the lineup into a canonical formation, so e.g. Palestino's RW / CAM / LW (Alegría, Abrigo, Munder) came out as LM / AM / RM, and the pairs of midfielders and centre-backs were swapped left/right. Now the most recent match's initial XI is used as FotMob shows it (each row read left to right), and the formation written to the team follows it. The *Average of last 5* mode is unchanged. Checked against FotMob's data for Palestino (4-2-3-1).

## 0.1.24
- **The team plays the formation it really used.** When the XI comes from a real lineup (Transfermarkt match report or FotMob), the club's formation in the game (all 3 tactic variants, and the Game Plan of EDIT00000000) is rewritten with the positions those 11 played: e.g. San Luis de Quillota 4-3-3 = Peranic; Durán LB, Meza CB, Muñoz CB, Avello RB; Torres DMF; Muñoz Alister CMF, Catalán CMF; Parada LWF, Pinilla CF, Pastenes RWF. Before, the real XI was squeezed into whatever formation the club had in the game. Without a real lineup the old behaviour (fit into the game formation) stays.
- **Transfermarkt pitch reading:** a pair of midfielders behind a front line that already has wingers are central midfielders (CMF), not LMF/RMF.
- **Nationalities are written.** Before, the Daily Updater never wrote nationality, and players created from a template kept the template's (Facundo Juárez showed as Afghan). Now every updated player gets the nationality the source gives, using the game's own nation ids learned from its national teams (the id shared by the Argentina squad is "Argentina", etc.). Countries the game has no national team for are listed as a warning and left unchanged. Transfermarkt nationalities were empty because the flag's title comes before its class in the page: fixed (San Luis 43/43, Antofagasta 32/32).

## 0.1.23
- **Transfermarkt XI positions follow the pitch.** The starting XI of each match report is now placed by where each player stands: players are grouped by row and ordered left to right, so a back four reads LB, CB, CB, RB and the front three LW, ST, RW. Before, the depth bands put Meza (left back on the pitch) as a centre back and the wingers in the wrong place (San Luis de Quillota, match 5149216). The match-lineup cache was renamed so old labels are not reused.

## 0.1.22
- **FotMob: the keeper is no longer guessed from the list order.** FotMob does not always list the goalkeeper first, so for San Luis de Quillota the striker Yerald Pinilla (listed first) appeared as the goalkeeper. The player FotMob flags as GK is now put first; the "first one is the keeper" rule only applies if none is flagged. Affects *Last XI* and the 5-match average when FotMob is the source (Transfermarkt was already right).

## 0.1.21
- **Default Auto Source** now lists only "Transfermarkt (main) > FotMob (backup) > browser"; the other entries (FotMob alone, browser only, Sofascore, AI import) were removed from the selector.

## 0.1.20
- **Sources chosen after testing 8 Primera B clubs (squads, formation, last XI, last 5 matches):** default is now **Transfermarkt (main) > FotMob (backup) > browser window**. Transfermarkt gives complete squads, ages, values and a lineup for the last match; FotMob works too (squad, positions, per-match lineups). If Transfermarkt fails or returns fewer than 14 players the program tries FotMob by itself, and only then opens the browser window (open the club page and press *Use this page*; link remembered per club). The preview label says when the backup was used. "Transfermarkt (browser only)", "FotMob (live)" and the experimental "Sofascore + Transfermarkt backup" stay in the list (Sofascore refuses non-browser access).
- **FotMob fixes found while testing:** the club search failed for official names ("Deportes Antofagasta" -> FotMob calls it "Antofagasta"): prefixes like Deportes/Club/Deportivo are now dropped and the city qualifier tried; *Last XI* failed when FotMob had no lineup for the very latest match: it now walks back to the most recent match that has one (and the 5-match average always gets 5 matches when they exist).
- A Transfermarkt read with fewer than 14 players is no longer cached or used: it fails with the page sizes and saves the page it received to `%LOCALAPPDATA%\FLOTPE\daily\cache\tm_debug_<id>.html` so the parsing can be fixed. An earlier bad 1-player read is ignored.

## 0.1.19
- **Safety: a squad is never replaced by a tiny one.** A source that returned a single player (Transfermarkt backup on Deportes Antofagasta) wrote a 1-player squad over the club. Applying now refuses plans with fewer than 14 players ("nothing was changed"), the Transfermarkt/FotMob browser reads count as failed below 14 players (so the next source or the manual page is used), and when the Sofascore read fails and a backup source is used, the source label in the preview/log says why Sofascore failed.

## 0.1.18
- **Sofascore team pages are recognised** in their current address form (`sofascore.com/football/team/<name>/<id>`): *Use this page* said "open a team page" on a real Sofascore team page. The automatic search also tries a second search endpoint and, when it finds no team, the window now says what Sofascore answered (number of results, names) instead of an empty "()".

## 0.1.17
- **Sofascore manual fallback.** If the automatic Sofascore read fails (and there is no Transfermarkt backup link), the browser window stays open on Sofascore's search for the club: open its team page and press *Use this page* to take the data from there. When Sofascore refuses the in-page request, the importer now opens the API address itself in the window and reads the JSON the browser shows (a check can be solved by hand), instead of giving up.

## 0.1.16
- **Daily Updater: Sofascore is now the main source, Transfermarkt the backup.** New default source "Sofascore (main) + Transfermarkt backup": a browser window opens, finds the club on Sofascore by name (no clicks), reads squad, positions, ages, market values, match ratings and the lineups through the page itself (Sofascore answers browsers, not scripts) and closes. *Last XI* = starting XI (initial starters) of the last finished match; *Average of last 5* = most used formation and, slot by slot, the most frequent starter; ratings are averaged from those matches so the OVR estimate varies. If Sofascore fails, the club's saved Transfermarkt link is used; if there is none, the window stays open on Transfermarkt's search so you pick the page and press *Use this page*. The Sofascore id is remembered per club. FotMob, Transfermarkt, AI and the manual "Browser" source stay in the list. Sofascore's JSON was written from its public API format and could not be tested against the live site while building: if a club fails, the window says why.

## 0.1.15
- **Daily Updater: new source "Browser (FotMob / Transfermarkt / more)".** Opens an embedded real browser (same engine as *Pick photos*) with buttons for FotMob, Transfermarkt, Sofascore, BeSoccer and Google and an editable search box. Find the club, open its team page and press **Use this page**: the squad, stats and match lineups are then loaded by that same browser, so bot filters (Transfermarkt's WAF, FotMob blocks) answer like they do to a person, and a check can be solved in the window. The link is remembered per club: next time *Auto* goes straight to it. Works with "Last XI / Average of last 5" and with the batch/league buttons (one window per club). Imports exist for FotMob and Transfermarkt team pages; Sofascore/BeSoccer/Google are there to look things up.

## 0.1.14
- **Daily Updater "Last XI" now uses the starting XI of the last match** (read from the match page, where a player who was later substituted is still a starter); the team page's "last lineup" is only a fallback. Lineup names are matched to the squad more loosely (e.g. "Montreal" vs "Joaquin Montreal Soto"), and any lineup name that still can't be matched is shown as a `[WARN]` in the log instead of being silently replaced by another player.

## 0.1.13
- **Minifaces are listed in squad order**: new *Role* column and row shading separate the starting XI (green), the bench (yellow) and the rest of the squad. The Google picker and the AI prompt go through the players in that same order, so the starters come first.

## 0.1.12
- **Daily Updater no longer shows every player as 67.** Players already in FL 2027 now show their real OVR (Est. OVR column and the pitch's XI OVR). For new/reused players without a FotMob rating or market value (typical in lower leagues) the estimate now varies around the team average by playing time, goals+assists and age, plus a small stable per-name offset, instead of the same number for everyone.
- **White backgrounds**: after the AI cut, a cleanup removes white backdrops the model kept (flood from the photo border over near-white pixels) and the white halo around the person's edge. Teeth and white shirts inside the figure are untouched. Always applied together with *Remove background*.
- **Google: selected player** now sits right next to *Pick photos (Google Images)*.

## 0.1.10
- **Better face cut, like MiniFace Maker**: the background is now removed by an AI model (silueta through onnxruntime, 43 MB, downloaded once to `%APPDATA%\\FLOTPE\\models` the first time you install or preview) instead of the old colour flood fill, which is kept as a fallback when the model is not available. New **Crop selected...** button: drag a square over the face (mouse wheel / corner resize) and only that part is cut out. The Pick-photos browser has a *Crop each photo* tick (on) that opens that crop editor after each click. Without a manual crop, the bulk run picks head and shoulders automatically from the AI mask (full-body photos are no longer shrunk to a tiny figure). Untick *Remove background* for photos that are already cut out.

## 0.1.9
- **Google: selected player** button in Minifaces: opens the Google Images browser for only the selected row (search text editable), to redo a photo that came out wrong in the bulk run. It replaces that row's image; the player's old file is only touched when you install.

## 0.1.8
- **Pick photos (Google Images)** in Minifaces: an embedded browser opens Google Images for each player ("name team", editable); click the photo that works and the program takes it (the large preview, or the thumbnail if that fails), assigns it and jumps to the next player. *Skip player* leaves him without image, *Finish* ends. Review the rows before installing. The exe is bigger because it now contains the browser engine.

## 0.1.7
- **The single-player Minifaces tab is gone**; the team tab (renamed **Minifaces**) replaces it. To do one player, pick his team and untick the rest, or choose his image by hand with a double-click on his row.

## 0.1.6
- **Copy AI prompt, no Python**: the prompt now asks a chatbot with web search for a plain list `<player_id> | <direct image URL>` (never invented URLs, `NONE` when there is no photo). Copy its answer and press **Paste AI answer**: the program downloads every image itself, fills the table and you review before installing. (Zip/folder loading still works.)

## 0.1.5
- **Daily Updater XI fixes (seen on Primera B clubs).** *Last XI* gave 3 keepers + 8 defenders when FotMob's team page had no last lineup (common outside the top leagues): it now reads the lineup of the most recent finished match, and if there is none at all it builds a balanced XI for the team's formation (1 GK + best fits by recent starts/rating/value). *Average of last 5* put 2 LB, 5 CMF and no RB/CB pair because players were placed by their squad position: each starter now keeps the position he actually played in the lineup slot (RB, CB, CB, LB, ...).

## 0.1.4
- **Daily Updater applies the best XI and a balanced bench at once.** New *Apply instantly after download* option (on by default): loading a club with Auto/Manual writes it to the game immediately (files are backed up as before; untick to only preview). The Starting XI is the real lineup placed in the game's formation-slot order (the game fields `order` 0..10 by slot, so it no longer starts with keepers/defenders). The bench is 11 subs ordered by position: **1 GK, 4 DEF, 3 MID, 3 FWD**, picking in each line the players most involved in recent matchdays (starts + bench appearances, then rating, then market value); a short line is filled with the best remaining outfielders. The rest of the squad follows by position.
- **Play with: Last XI / Average of last 5 matches** selector. *Last XI* = lineup and formation of the most recent match. *Average* = the most used formation of the last 5 finished matches and, slot by slot, the player who started there most often (ties go to the most recent starter). The preview shows the source (e.g. "FotMob (Avg 5 matches)"). Replaces the old fixed 6-match average.

## 0.1.3
- **Copy AI prompt** (Team minifaces): copies a ready-made prompt with the squad for any chat AI. Chatbots usually cannot browse or make files, so the prompt asks for a complete Python script (Sofifa, then Transfermarkt, then Wikipedia, looked up by name, no invented URLs) that you run on your PC to get one zip of `<id>.png`; an AI that can make files may just give the zip. Load it with **Choose folder / zip...** (zips are accepted now) and install: nothing else to arrange.
- **Every search lets you type the name**: the team selector of Team minifaces and the league selectors of the Stealer are now editable boxes with a "contains" filter (type part of a name). New **Search online for** field in Team minifaces: it fills with the selected player's name, you can correct it (e.g. a nickname) and press Enter to search that exact text.

## 0.1.2
- **New "Team minifaces" tab**: pick a team, choose a folder of player images and install the minifaces of the whole squad in one go. Images are matched to players by id (`63462.png`, `63462_name.png`) or by player name (accents/case ignored, sub-folders searched); double-click a row to pick another image by hand, untick rows to skip them. Progress bar, then a summary: how many were installed, which failed (one bad image never stops the rest) and which players had no image. **Find missing online** searches Sofifa first (transparent portraits) and Wikipedia (English, then Spanish) as fallback for every player without an image, downloads the lead photo (cached in `livecpk\_miniface_web`) and fills the row as "online" so you can review it before installing. The run is one batch: *Undo last batch* restores every previous file. Same background removal and DXT5 output as the Minifaces tab; the single-player tab is unchanged.

## 0.1.1
- **Ko-fi button** in the top-right corner of EZ MISC. EDITOR: opens https://ko-fi.com/javierchileno33 in the browser.

## 0.1.0
- **FL: Misc. Editor is now EZ MISC. EDITOR** and the version counter restarts at 0.1.0 (last FL: Misc. Editor build was 0.1.1; every entry below is the history before the rename). The exe is `EZ.MISC.EDITOR.<version>.exe` and releases use the tag `ez-v<version>` (old `v0.x` tags are the pre-rename OTPE / Misc. Editor builds). Data folders and settings keep their names (`livecpk\FLOTPE`, `content\kits\FLOTPE`, `%APPDATA%\FLOTPE`), so nothing saved before is lost. No functional changes.

## 0.1.1
- **New Minifaces tab**: load PNGs of players, the background is cut out automatically (kept if the PNG is already transparent; tolerance slider), the face is centred and saved as a 128x128 DXT5 `.dds` identical in layout to the FL26 Regen pack minifaces, into `SiderAddons\livecpk\FLOTPE\common\render\symbol\player\<player id>.dds`. Files named `<id>.png` pick their id automatically. Old files are backed up and *Undo last install* restores them.

## 0.1.0
- **FL: OTPE is now FL: Misc. Editor**: only the **Stealer** and the **Daily Updater** tabs remain. Faces moved to AI Face Generator (FL-pes-2021-ai-face-generator) and kits will live in a separate Kit Generator. The Commentary tab was removed too.
- The exe is now `FL.Misc.Editor.<version>.exe`. The data folder (`SiderAddons\livecpk\FLOTPE`), Sider kits folder (`content\kits\FLOTPE`) and settings (`%APPDATA%\FLOTPE`) keep their names, so nothing saved before is lost.
- Shared `core/` unchanged: still identical to FL/PES 2021 MEGA EDITOR 0.2.24 (doc 10). The Stealer still uses the kit core (`kits.py`, `kitreg.py`, `uniparam.py`) to import kits.

## 0.0.22
- Synced with FL/PES 2021 MEGA EDITOR 0.2.24: new shared `core/chaincups.py` (managed `CUPS` line in `fl26chain.lua`, what FL Mod Studio does with `cupall=1`) and `PesDatabase.comp_reg_id()`. OTPE has no cups screen, so nothing visible changes here.

## 0.0.21
- **Squads show the in-game Starting XI**: without a readable `EDIT00000000`, squads were reordered with a computed best XI; FL 2027 fields `PlayerAssignment.bin` `order` 0..10, so they now keep that order. Same change as FL/PES 2021 MEGA EDITOR 0.2.23.

## 0.0.20
- Shared core synced with FL/PES 2021 MEGA EDITOR 0.2.22: `PesDatabase.fix_starting_elevens()` / `best_eleven_for_formation()`. Without `EDIT00000000` FL 2027 fields `PlayerAssignment.bin` `order` 0..10 as the Starting XI, and the game data sorts that table by position (GK, GK, GK, CB...), so teams started with keepers and defenders. MEGA has the button (Tools > Fix starting XIs); OTPE only copies the core (doc 10).

## 0.0.19
- **Clubs added to a cup no longer replace the ones already in it** (`PesDatabase._next_entry_row()` / `repair_entry_row_ids()`): only the low 16 bits of a `CompetitionEntry.bin` row id are a row number; group-stage cups (EURO) pack extra data in the high bytes (`0x1829209c`). New rows were numbered `max(row_id) + 1`, so they inherited those high bytes (`0x182920d3`), and FL 2027 then kept only those clubs: after adding the Primera B to Copa Chile the game showed only the 16 Primera B clubs out of 32. New rows now take `max(row_id & 0xFFFF) + 1`, and on load the entries of leagues and knockout cups that already had packed high bytes get a plain row id (save once to write the fix). EURO entries are left untouched.
- Synced with FL/PES 2021 MEGA EDITOR 0.2.20 (same `pesdb.py`, doc 10).

## 0.0.18
- **Flag of new leagues in Select Team now actually loads**: `flflags.lua` (0.2.15 / 0.0.15) stopped with *"attempt to call global 'next' (a nil value)"* and Sider left it *NOT activated*, because Sider's Lua sandbox has no `next()` (nor `pcall()`). It now counts with `pairs()` and declares its own `flflags_VirtualAlloc` (no clash with `fl26comptab`). Tested against a Lua environment with only Sider's globals.

## 0.0.17
- Shared core synced with FL/PES 2021 MEGA EDITOR 0.2.18: `PesDatabase.add_league_to_comp()` (enter every club of a league into a cup, skipping the ones already in it) and `grow_cup_num_teams()` (raise `num_teams`, `CompetitionRegulation.bin` `+11`, of a pure knockout cup to its number of entries). OTPE has no cups screen, so nothing changes in its interface (doc 10).
## 0.0.16
- **New clubs no longer disappear after saving with the other tool** (`PesDatabase.stale_tables()`): when saving, every `pesdb` table already present in the tool's own livecpk folder (`Team`, `PlayerAssignment`, `Tactics`, `TacticsFormation` and the `Competition*` tables) is rewritten from what the editor loaded. Before, saving with MEGA put `PES21EditorAIo` first in `sider.ini` while its old `Team.bin` (from before OTPE created clubs 71581-71596) hid OTPE's, and the game showed `(PT)(C)` and blank crests for those clubs. `Player.bin` is not rewritten (it carries the `EDIT00000000` overlay in memory).
- Synced with FL/PES 2021 MEGA EDITOR 0.2.17 (doc 10).

## 0.0.15
- **Flag next to new leagues in Select Team** (new shared module `core/leagueflags.py`): the game does not read that flag from `Competition.bin` (`area`); `FL_2027.exe` answers it from a hard-coded list of 23 `{slot -> country}` pairs, so leagues on the free native `reg_id`s (`11, 60, 61, ...`, e.g. Primera B de Chile) never had one. On save, the tools now write the Sider module `SiderAddons\modules\flflags.lua` (hook by Stagnant09 / Matozanato's `fl26comptab.lua`, MIT) with `{reg_id -> country}` for every new league and register it in `sider.ini`. The country comes from the league's `area` (Chile -> `flag_147`) unless a flag was chosen by hand.
- **Competition tables no longer shadowed**: when saving, the `Competition*.bin` tables already present in the tool's own livecpk folder are rewritten too, so an old copy there cannot hide the newer one written by the other tool once this folder moves first in `sider.ini` (doc 10).
- Stealer: creating a brand-new league no longer fails with `create_new_league() got an unexpected keyword argument`.
- Synced with FL/PES 2021 MEGA EDITOR 0.2.15 (doc 10).

## 0.0.14
- **OTPE and MEGA EDITOR share their kit registrations**: `UniformParameter.bin` / `UniColor.bin` in `livecpk\FLOTPE` and `livecpk\PES21EditorAIo` are merged and kept identical, so the clubs registered by either tool keep their kits whichever folder is first in `sider.ini`.
- **Synced with FL/PES 2021 MEGA EDITOR 0.2.14**: both tools now share the same core modules (`pesdb.py`, `ftex.py`, `kits.py`, `uniparam.py`, `kitreg.py`, `cpk.py`, `editfile.py`, `backup.py`, `gamefiles.py`), following FL-PES-2021-CONOCIMIENTO doc 10.
- **New clubs get both `Tactics.bin` rows** (FL 2027 keeps 2 rows per team): cloning a club now copies every tactics row and formation of the source club, and deleting a club removes all of them.
- **New leagues use the 15 native selectable `reg_id`s** (`11, 60, 61, 62, 93, ...`) so they show up in Select Team / Master League, and `create_new_league()` accepts the country/flag `area` (`Competition.bin` byte `+3`).
- **Black kit previews fixed**: BC7 kits that store `alpha = 0` on the fabric are previewed without the alpha channel.
- `kitreg.clone_team_kits()`: gives a freshly created club its own Kitserver kits, or the source club's kit definitions, registered in `UniformParameter.bin`.

## 0.0.13
- **Kits of new clubs fixed in game (`UniformParameter.bin`)**: Sider's `kits.lua` logged *"we have kitserver kits for: <tid>, but the team is unlicensed. Disabling kits."* because new clubs had no entry in `UniformParameter.bin`. OTPE now registers every club it gives kits to in `livecpk\FLOTPE\...\uniform\team\UniformParameter.bin` (+ `UniColor.bin`, so all its kits are offered in the kit menus).
- **Correct engine kit names**: kit definitions are named after `num = tid & 0x23FFF` + a range tag, not the raw id: club `71582` is looked up as `6046/6046_ACL_1st_realUni.bin`. The old `71582/71582_DEF_*` files (never read by the game) are removed when a club is re-registered.
- **Kits tab**: new **FIX KITS OF NEW CLUBS** button registers every club with Kitserver kits that is still missing from `UniformParameter.bin` (fixes clubs stolen with older versions without stealing again). Installing a kit from the Kits tab also registers the club.
- Kit definitions take their shirt/second colours from the kit texture (menus and scoreboards).
- `map.txt`: a new line is no longer glued to a last line without a newline (`# end of map71582, ...`).

## 0.0.12
- **Sider `sider.ini` top priority fix**: `ensure_sider_livecpk_root()` now moves `cpk.root = ".\livecpk\FLOTPE"` to the **#1 top slot** on Save (above `PES21EditorAIo` or any other `livecpk` folder) so stolen leagues, clubs, squads, and crests are never shadowed by older `pesdb` files.

## 0.0.11
- **Kits in-game fix (Sider Kitserver + Edit Mode `realUni.bin`)**:
  - Always writes mandatory `order.ini` and `gk_order.ini` for `SiderAddons\modules\common\kits.lua`.
  - Normalizes kit folder names in `content\kits\FLOTPE\` and `map.txt` to pure ASCII (prevents Windows LuaJIT UTF-8/ANSI path failures on accented names like `Copiapó`, `Curicó`, `Unión Española`).
  - Also writes native Fox Engine `livecpk\FLOTPE\common\character0\model\character\uniform\team\<tid>\<tid>_DEF_*_realUni.bin` + `Asset\...\uniform\texture\#windx11\*.ftex` so stolen kits display cleanly in **Edit Mode** too.
- **Crests & League Logos**: writes all 3 mandatory crest sizes (`_r_ll.png` 512×512, `_r_l.png`, `_r.png`) and all 6 mandatory competition logo variants (`_l`, `_ll`, `_w_l`, `_w_ll`, `_b_l`, `_b_ll`).

## 0.0.10
- **Daily Updater**: sorted both the Starting XI and substitutes by tactical position (`GK -> DEF -> MID -> FWD`) instead of shirt number, and improved `TacticalPitchWidget` spacing with wider margins and a collision-repulsion pass so player badges never crowd or overlap.

## 0.0.9
- **Daily Updater — Tactical Pitch**: added a live 2D tactical pitch (`TacticalPitchWidget`) right next to the dry-run squad table showing the previewed Starting XI (formation, shirt numbers, surnames, positions, estimated OVR, average XI OVR, and color-coded status: GK / Matched / Reuse Free Agent / New).

## 0.0.8
- **FTEX BC7 (`fmt=11`) fix**: `ftex.to_image()` now reads the exact Fox Engine pixel format field (`+8`) and decodes **BC7 (`fmt=11`)** via a DX10 DDS header (`DXGI_FORMAT_BC7_UNORM = 98`), fixing rainbow/confetti corruption on BC7 kits (e.g. GigaPack / Primera B de Chile).
- **Stealer lossless kit copy**: stealing kits from GigaPack / World Pack `.zip` now copies original `.ftex` files + `_back`/`_leg`/`_name` fonts + `config.txt` byte-for-byte (preserving BC7/DXT5 and all 12 mipmaps without re-encoding).

## 0.0.7
- **Stealer — Whole League Replacement & Creation**: `STEAL WHOLE LEAGUE...` now lets you pick an **entire FL 2027 league to replace** (auto-mapping every club slot-by-slot, renaming the league in `CompetitionRegulation.bin`, stealing/installing the league logo `emblemLc/emb_XXXX_l.png`, and creating extra clubs if the source league is larger) or **create a brand-new league** (`create_new_league` + `create_new_team`).
- **Core `pesdb` & `session`**: synced full competition/league/team creation & editing support from `PES2021-Editor-AIo` and fixed `FLSession.save()` to call `db.write_livecpk()` with clean table names (`PlayerAssignment`, `Competition`, `CompetitionEntry`, `CompetitionRegulation`, etc.).

## 0.0.6
- **Stealer**: added direct **GigaPack / FL Mod Studio World Pack (`.zip`)** source reader (`ZipWorldAdapter`) — steals individual clubs or whole leagues (squads, players, emblems, and 2048×2048 FTEX kits) straight from `GigaPack-1.0.zip` into a clean FL 2027 without unpacking the zip or installing the full megapack.

## 0.0.5
- **Daily Updater**: fixed `AttributeError: 'LiveSquad' object has no attribute 'starters'` (aligned `daily_updater.py` and `daily_tab.py` to `LiveSquad.starting_xi` and `LiveSquad.members`, plus native Transfermarkt link persistence in `save_link`).

## 0.0.4
- **Daily Updater**: redesigned UI with dual **Auto / Manual** loaders — `[Auto] [Manual]` right next to the **League** selector (whole-league auto-update or manual links table) and `[Auto] [Manual]` right next to **each club row**, with persistent manual FotMob/Transfermarkt link saving (`★`).
- **Faces**: automatically unchecks "Only players with real face" on clean FL 2027 installs without the optional SmokePatch facepack so all players remain browsable.

## 0.0.3
- **Kits**: fixed `KitEntry.slot` property so both base CPK kits (`dt34_g4.cpk`) and Sider Kitserver / FL Mod Studio kits (`content\kits\map.txt`) load and auto-preview when switching team or slot.
- **Faces**: fixed Fox Engine `face_bsm_alp.ftex` preview rendering (the alpha channel is a hair/beard mask with `alpha=0` on skin; now rendered as opaque RGB by default, with an optional "Apply alpha channel" toggle).
- **Daily Updater**: redesigned modularly by **League** (all 426 base + FL Mod Studio `FootballLife-new-leagues` injected leagues + national teams), with per-club checkboxes, **Select League**, and **Batch Update Checked** (single club, custom subset, or entire league).

## 0.0.2
- Fixed `AttributeError: 'TeamRecord' object has no attribute 'team_id'` (and aligned `PlayerRecord` / `CompetitionRecord` property access) on startup when loading SP Football Life 2027.
- Added full offscreen `MainWindow` load check against real FL 2027 in `tools/selftest.py --real`.

## 0.0.1
- Initial port of PES 13: OTPE to **SP Football Life 2027** (Fox Engine / Sider 7).
- **Stealer tab**: steal/import squads, starting XI, emblems, and kits from another FL/PES 2021 installation, FL Mod Studio unpacked tables, or WEPES Option File (`.ted` + `.png`) directly into FL 2027 (`livecpk\FLOTPE`, Sider `content\kits`, and `EDIT00000000`), including single-team and whole-league steal.
- **Kits tab**: 2048×2048 FTEX Kit Studio with 2D front/back preview, interactive 3D viewer, Blender 4/5 3D paint integration, Photo-to-Kit generator, Sider `config.txt` editor (collar, model, name/number placement), and Sider Kitserver installer.
- **Faces tab**: Fox Engine face browser (`livecpk` + `01_smkdb_fa*.cpk`), FPK (`foxfpk`) + FTEX (`face_bsm_alp.ftex`) inspector/preview, and Photo-to-Face texture baker with non-destructive `livecpk\FLOTPE` installation.
- **Daily Updater tab**: live squad & lineup updates from FotMob, Transfermarkt, or AI JSON prompt/import, native PES 2021/FL 25-ability OVR estimator, tactical pitch dry-run preview, and safe saving to `livecpk\FLOTPE` + `EDIT00000000`.
- **Commentary tab**: CRI ACB (`@UTF`) + AWB (`AFS2`) commentary & callnames browser (`dt41_eng_all.cpk`), non-destructive `livecpk\FLOTPE` audio clip replacement, and `Player.bin` callname ID editor (`+0x04`).
