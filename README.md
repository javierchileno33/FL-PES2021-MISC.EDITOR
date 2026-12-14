# EZ MISC. EDITOR (formerly FL: Misc. Editor / FL: OTPE) for SP Football Life 2027

Stealer + Daily Updater for **SP Football Life 2027** (Fox Engine / Sider 7, with future PES 2021 support). Started as a port of **[PES 13: OTPE](https://github.com/PES-GANG/PES-13-OTPE-)**.

Since 0.1.0 the faces, kits and commentary tabs are gone:
- **Faces**: use [AI Face Generator](https://github.com/javierchileno33/FL-pes-2021-ai-face-generator).
- **Kits**: a separate Kit Generator (in progress).

## Features
- **Stealer**: Import squads, starting XI, emblems (`e_XXXXXX_r_l.png`), and kits (`.ftex`) from another Football Life / PES 2021 folder, FL Mod Studio tables, or WEPES Option File (`.ted` + `.png`) into FL 2027 — single team or whole league.
- **Callnames**: see which name the commentator says for each player, search the callname list by typing, listen to it and assign it (one player, a whole team or a league).
- **Chants**: see which chants the fans of each team sing (`ChantList.bin` of `dt44_all.cpk`), type a team to find chants, listen to them and give a team the chants of another (teams without chants only get the generic crowd).
- **Daily Updater**: Live squad, lineup, numbers, and ratings updates from FotMob, Transfermarkt, or AI JSON prompt/import, mapped natively to FL 2027's 25-ability system and saved safely to `livecpk\FLOTPE` and `EDIT00000000`.

The data folder stays `SiderAddons\livecpk\FLOTPE` and settings stay in `%APPDATA%\FLOTPE`, so everything saved with FL: OTPE keeps working.

## Run from source
```powershell
pip install -r requirements.txt
python run_flotpe.py
```

## Self-tests
```powershell
python tools/selftest.py
python tools/selftest.py --real
```

## Credits
- Built on verified FL 2027 technical documentation in [FL-PES-2021-CONOCIMIENTO](https://github.com/javierchileno33/FL-PES-2021-CONOCIMIENTO).
- FL database research informed by [FL Mod Studio](https://github.com/Matozanato/FootballLife-new-leagues) and [PES-13-OTPE](https://github.com/PES-GANG/PES-13-OTPE-).

## Shared core with the sibling tool
`core/` modules `backup`, `cpk`, `editfile`, `ftex`, `gamefiles`, `kits`, `kitreg`, `pesdb` and `uniparam` are identical in [EZ MISC. EDITOR](https://github.com/javierchileno33/FL-PES2021-MISC.EDITOR) and [EZ EDITOR](https://github.com/javierchileno33/FL-PES2021-EZ-EDITOR). Fix them in both and check with `herramientas/check_core_sync.py` from [FL-PES-2021-CONOCIMIENTO](https://github.com/javierchileno33/FL-PES-2021-CONOCIMIENTO/blob/main/10-sincronia-otpe-megaeditor.md).
