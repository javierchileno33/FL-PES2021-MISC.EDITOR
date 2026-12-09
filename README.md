# FL: OTPE (Off The Pitch Editor for SP Football Life 2027)

Port of **[PES 13: OTPE](https://github.com/PES-GANG/PES-13-OTPE-)** to **SP Football Life 2027** (Fox Engine / Sider 7, with future PES 2021 support).

## Features (0.0.1)
- **Stealer**: Import squads, starting XI, emblems (`e_XXXXXX_r_l.png`), and kits (`.ftex`) from another Football Life / PES 2021 folder, FL Mod Studio tables, or WEPES Option File (`.ted` + `.png`) into FL 2027 — single team or whole league.
- **Kits**: 2048×2048 FTEX Kit Studio with 2D front/back preview, interactive 3D viewer, Blender 4/5 painting bridge, Photo-to-Kit projection, Sider Kitserver `config.txt` editor, and non-destructive installation to `SiderAddons\content\kits`.
- **Faces**: Fox Engine face browser across `livecpk` and `download\01_smkdb_fa*.cpk`, `face.fpk` & `face_bsm_alp.ftex` inspector, and Photo-to-Face texture baker installed non-destructively into `SiderAddons\livecpk\FLOTPE`.
- **Daily Updater**: Live squad, lineup, numbers, and ratings updates from FotMob, Transfermarkt, or AI JSON prompt/import, mapped natively to FL 2027's 25-ability system and saved safely to `livecpk\FLOTPE` and `EDIT00000000`.
- **Commentary**: Browser for `dt41_<lang>_all.cpk` CRI `.acb`/`.awb` commentary and player/team callnames, non-destructive `livecpk\FLOTPE` AWB track replacement, and `Player.bin` (`+0x04`) callname ID assignment.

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
`core/` modules `backup`, `cpk`, `editfile`, `ftex`, `gamefiles`, `kits`, `kitreg`, `pesdb` and `uniparam` are identical in [FL: OTPE](https://github.com/javierchileno33/Football-Life-OPTE) and [FL/PES 2021 MEGA EDITOR](https://github.com/javierchileno33/Footbal-Life-and-PES-2021--MEGA-EDITOR). Fix them in both and check with `herramientas/check_core_sync.py` from [FL-PES-2021-CONOCIMIENTO](https://github.com/javierchileno33/FL-PES-2021-CONOCIMIENTO/blob/main/10-sincronia-otpe-megaeditor.md).
