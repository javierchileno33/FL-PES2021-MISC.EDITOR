"""Self-test suite for EZ MISC. EDITOR (synthetic + optional --real read-only check on FL 2027)."""

import io
import os
import sys
import tempfile

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flotpe.core import ftex
from flotpe.core.pesdb import PlayerRecord
from flotpe.core.session import FLSession, detect_fl2027_dir, get_player_callname_id, set_player_callname_id
from flotpe.daily import daily_sources, daily_updater


def test_ftex_roundtrip():
    img = Image.new("RGBA", (64, 64), (210, 45, 30, 255))
    blob = ftex.from_image(img)
    out = ftex.to_image(blob)
    assert out.size == (64, 64), out.size
    assert out.getpixel((10, 10))[:3] == (210, 45, 30)
    print("[OK] FTEX round-trip")


def test_miniface():
    from flotpe.core import miniface
    img = Image.new("RGB", (300, 300), (30, 100, 200))
    for x in range(100, 200):
        for y in range(60, 240):
            img.putpixel((x, y), (200, 150, 120))
    out = miniface.process_png(img, ai=False)
    assert out.size == (128, 128) and out.getpixel((2, 2))[3] == 0 and out.getpixel((64, 64))[3] == 255
    dds = miniface.make_dds(out)
    assert len(dds) == 16512 and dds[84:88] == b"DXT5"
    print("[OK] miniface cut + DXT5")


def test_team_miniface(tmp=None):
    import os, tempfile
    from flotpe.core import miniface
    d = tempfile.mkdtemp()
    img = Image.new("RGB", (200, 200), (30, 100, 200))
    for x in range(70, 130):
        for y in range(40, 160):
            img.putpixel((x, y), (200, 150, 120))
    for n in ("101.png", "Kylian Mbappé.png", "202_x.png"):
        img.save(os.path.join(d, n))
    open(os.path.join(d, "bad.png"), "wb").write(b"nope")
    files = miniface.scan_folder(d)
    players = [(101, ["A"]), (7, ["Kylian Mbappe", "Mbappe"]), (202, ["Z"]), (9, ["Nobody Here"])]
    m = miniface.match_team_images(players, files)
    assert m[101][1] == "id" and m[7][1] == "name" and m[202][1] == "id" and 9 not in m, m
    lc = tempfile.mkdtemp()
    jobs = [(p, m[p][0]) for p in (101, 7, 202)] + [(55, os.path.join(d, "bad.png"))]
    done, failed, _b = miniface.install_batch(lc, jobs)
    assert sorted(done) == [7, 101, 202] and len(failed) == 1 and failed[0][0] == 55
    n, _ = miniface.undo_batch(lc)
    assert n == 3 and not os.path.exists(os.path.join(lc, miniface.REL_DIR, "101.dds"))
    print("[OK] team miniface match/batch/undo")


def test_prompt_zip():
    import os, tempfile, zipfile
    from flotpe.core import miniface
    t = miniface.build_ai_prompt("Colo-Colo", [(63462, "Test Player", 9, "ST")])
    assert "63462 | Test Player" in t and "Python" not in t
    u = miniface.parse_url_list("63462 | https://a/b.png\n7: https://c/d.jpg.\n9 | NONE\n- 5 | <https://e/f.webp>")
    assert u == {63462: "https://a/b.png", 7: "https://c/d.jpg", 5: "https://e/f.webp"}, u
    d = tempfile.mkdtemp()
    zp = os.path.join(d, "a.zip")
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("Team/101.png", b"x")
        z.writestr("../evil.png", b"x")
        z.writestr("readme.txt", b"x")
    out = miniface.extract_zip(zp, os.path.join(d, "o"))
    assert os.listdir(out).count("101.png") == 1 and not os.path.exists(os.path.join(d, "evil.png"))
    print("[OK] prompt + zip")


def test_white():
    import numpy as np
    from flotpe.core import miniface
    img = Image.new("RGB", (200, 200), (255, 255, 255))
    for x in range(70, 130):
        for y in range(40, 160):
            img.putpixel((x, y), (200, 150, 120))
    out = miniface.process_png(img, ai=False)
    a = np.asarray(out)[..., 3]
    assert a[2, 2] == 0 and a[64, 64] == 255
    ghost = miniface.clean_white(Image.new("RGBA", (50, 50), (250, 250, 250, 255)))
    assert np.asarray(ghost)[..., 3].max() == 0
    print("[OK] white background cleanup")


def test_webfaces():
    import tempfile
    from flotpe.core import webfaces
    fake = {"query": {"pages": [
        {"title": "Kylian Mbappé", "index": 1, "extract": "Kylian Mbappé is a French professional footballer",
         "original": {"source": "https://upload.wikimedia.org/x/Mbappe.jpg"}}]}}
    assert webfaces.find_image_url("Kylian Mbappe", fetch=lambda l, p: fake) is not None
    assert webfaces.find_image_url("Zzz Nobody", fetch=lambda l, p: {"query": {"pages": []}}) is None
    d = tempfile.mkdtemp()
    path, msg = webfaces.download("Kylian Mbappe", 7, d, find=lambda n: ("https://h/a.jpg", "K"), get=lambda u, t: b"img")
    assert path and open(path, "rb").read() == b"img"
    assert webfaces.download("x", 7, d)[1] == "cached"
    print("[OK] webfaces (mocked)")


def test_xi_and_bench():
    LP = daily_sources.LivePlayer
    pos = ["GK", "RB", "CB", "CB", "LB", "CDM", "CM", "CM", "RW", "ST", "LW"]
    xi = [LP(name=f"S{i}", position=p) for i, p in enumerate(pos)]
    slots = [0, 3, 1, 1, 2, 4, 5, 5, 10, 12, 9]  # RWF slot 8 -> RB role 3 etc. (game slot order)
    shuffled = list(reversed(xi))
    arranged = daily_updater.arrange_xi(shuffled, slots)
    assert [daily_updater._live_pos(x) for x in arranged] == [0, 3, 1, 1, 2, 4, 5, 5, 10, 12, 9], arranged
    others = (
        [LP(name=f"G{i}", position="GK", starts=i) for i in range(3)]
        + [LP(name=f"D{i}", position="CB", starts=i) for i in range(6)]
        + [LP(name=f"M{i}", position="CM", starts=i) for i in range(5)]
        + [LP(name=f"F{i}", position="ST", starts=i) for i in range(5)]
    )
    bench, res = daily_updater.pick_bench(others)
    lines = [daily_updater._line(daily_updater._live_pos(b)) for b in bench]
    assert lines == ["GK"] + ["DEF"] * 4 + ["MID"] * 3 + ["FWD"] * 3, lines
    assert bench[0].name == "G2" and len(res) == len(others) - 11
    short, _ = daily_updater.pick_bench([LP(name="G", position="GK")] + [LP(name=f"M{i}", position="CM") for i in range(12)])
    assert len(short) == 11 and sum(1 for b in short if b.position == "GK") == 1
    pool = ([LP(name=f"G{i}", position="GK") for i in range(3)] + [LP(name=f"C{i}", position="CB") for i in range(8)]
            + [LP(name=f"L{i}", position="LB") for i in range(2)] + [LP(name=f"R{i}", position="RB") for i in range(2)]
            + [LP(name=f"M{i}", position="CM") for i in range(6)] + [LP(name=f"W{i}", position="RW") for i in range(2)]
            + [LP(name=f"F{i}", position="ST") for i in range(3)])
    got = daily_updater.auto_xi(pool, [0, 3, 1, 1, 2, 5, 5, 5, 10, 12, 9], 11)
    kinds = [daily_updater._line(daily_updater._live_pos(x)) for x in got]
    assert len(got) == 11 and kinds.count("GK") == 1 and kinds.count("DEF") == 4 and kinds.count("MID") == 3 and kinds.count("FWD") == 3, kinds
    assert daily_sources.is_avg_mode("avg") and not daily_sources.is_avg_mode("last")
    print("[OK] XI slot order + 1/4/3/3 bench")


def test_lineup_positions_nations():
    from types import SimpleNamespace as NS
    # pitch rows -> labels (San Luis, Transfermarkt match 5149216 coordinates)
    of = [("Meza", 63, 28), ("Munoz", 63, 52), ("Duran", 61, 8), ("Avello", 61, 73), ("Torres", 39, 40),
          ("Alis", 28, 27), ("Catalan", 28, 53), ("Parada", 10, 15), ("Pastenes", 10, 65), ("Pinilla", 3, 40)]
    lab = dict(zip([o[0] for o in of], daily_sources._pitch_labels(of)))
    assert lab["Duran"] == "LB" and lab["Avello"] == "RB" and lab["Meza"] == "CB" and lab["Torres"] == "CDM", lab
    assert lab["Alis"] == "CM" and lab["Catalan"] == "CM" and lab["Parada"] == "LW" and lab["Pinilla"] == "ST", lab
    row = '<td><img src="x.png" title="Argentina" alt="Argentina" class="flaggenrahmen" /></td>'
    assert daily_sources._tm_nationality(row) == "Argentina"
    LP = daily_sources.LivePlayer
    xi = [LP(name="g", position="GK")] + [LP(name=n, position=p) for n, p in
          (("a", "RB"), ("b", "CB"), ("c", "CB"), ("d", "LB"), ("e", "CDM"), ("f", "CM"), ("h", "CM"), ("i", "RW"), ("j", "ST"), ("k", "LW"))]
    order, slots = daily_updater.formation_from_xi(xi)
    assert [x.name for x in order][:5] == ["g", "b", "c", "d", "a"] and slots[0].role == 0 and slots[-1].role == 12
    assert all(3 <= sl.depth <= 46 and 0 <= sl.width <= 100 for sl in slots)
    pl = {i: NS(nation=9) for i in range(20)}
    pl.update({100 + i: NS(nation=33) for i in range(20)})
    db = NS(teams={10: NS(name="Argentina"), 200: NS(name="Colo-Colo")},
            team_squads={10: [NS(player_id=i) for i in range(20)], 200: [NS(player_id=100 + i) for i in range(20)]},
            players=pl)
    nations = daily_updater.nation_index(NS(db=db))
    assert nations["argentina"] == 9 and daily_updater._nat_key("Türkiye") == "turkey"
    print("[OK] pitch labels, flags, formation from XI, nations from national teams")


def test_daily_and_callname():
    lp = daily_sources.LivePlayer(name="Test Striker", position="ST", rating=7.8, transfer_value=30_000_000)
    ovr = daily_updater.estimate_ovr(lp, 74)
    assert 70 <= ovr <= 90, ovr
    ab = daily_updater.synth_fl27_abilities(12, ovr)
    assert len(ab) == 25 and all(40 <= x <= 99 for x in ab)

    prec = PlayerRecord.from_bytes(bytes(312))
    set_player_callname_id(prec, 7511)
    assert get_player_callname_id(prec) == 7511
    print("[OK] Daily Updater engine & Player.bin callname_id")


def test_uniparam_kit_registration():
    """UniformParameter.bin/UniColor.bin round-trip + registering a new club (temp dirs only)."""
    import struct
    import types

    from flotpe.core import kitreg, uniparam

    assert uniparam.kit_key(71582) == (6046, "6046_ACL_")
    assert uniparam.kit_key(101) == (101, "101_DEF_")
    assert uniparam.entry_name(71590, "1st_realUni") == "6054_ACL_1st_realUni.bin"

    tmpl = bytearray(120)
    tmpl[0:4] = b"\x01\x90\x3e\x01"
    tmpl[4:10] = bytes([0xC0, 0x30, 0x31, 0xD7, 0xD7, 0xD7])
    tmpl = uniparam.with_textures(bytes(tmpl), ["u0101p1", "u0101p1_back", "", "u0101p1_leg", "u0101p1_name"])
    up = uniparam.UniformParameter(
        [("101_DEF_1st_realUni.bin", tmpl), ("101_DEF_2nd_realUni.bin", tmpl), ("101_DEF_GK1st_realUni.bin", tmpl)],
        prefix=b"\x00\x01\x01",
    )
    data = up.build()
    assert data[3:8] == b"WESYS"
    up2 = uniparam.UniformParameter.parse(data)
    assert up2.items == up.items and up2.prefix == b"\x00\x01\x01"
    assert uniparam.UniformParameter.parse(uniparam.UniformParameter(up.items).build()).items == up.items

    uc_rec = struct.pack("<IB", 101, 1) + b"\x00\x00" + bytes(6) + (b"\x00\x00" + b"\xff" * 6) * 9
    assert len(uc_rec) == uniparam.UC_REC

    with tempfile.TemporaryDirectory() as td:
        game = {uniparam.UNIPARAM_PATH: data, uniparam.UNICOLOR_PATH: uc_rec}
        gf = types.SimpleNamespace(read=lambda inner: game.get(inner))
        sess = types.SimpleNamespace(output_livecpk_dir=os.path.join(td, "FLOTPE"), game_files=gf)
        kit = Image.new("RGBA", (256, 256), (200, 20, 30, 255))
        slots = {
            "p1": {"u71582p1.ftex": ftex.from_image(kit), "u71582p1_back.ftex": ftex.from_image(kit)},
            "g1": {"u71582g1.ftex": ftex.from_image(kit)},
            "p2": {"u71582p2.ftex": ftex.from_image(kit)},
        }
        kitreg.write_club_kits(sess, 71582, slots)
        # second club: must keep the first one's entries (reads our own livecpk copy first)
        kitreg.write_club_kits(sess, 71590, {"p1": {"x.ftex": ftex.from_image(kit)}})

        out = os.path.join(sess.output_livecpk_dir, *uniparam.UNIPARAM_PATH.split("/"))
        with open(out, "rb") as fh:
            got = uniparam.UniformParameter.parse(fh.read())
        names = [n for n, _ in got.items]
        assert names[:3] == [n for n, _ in up.items]
        assert names[3:6] == ["6046_ACL_1st_realUni.bin", "6046_ACL_2nd_realUni.bin", "6046_ACL_GK1st_realUni.bin"], names
        assert names[6:] == ["6054_ACL_1st_realUni.bin"], names
        b = got.get("6046_ACL_1st_realUni.bin")
        assert b[40:48] == b"u71582p1" and b[56:66] == b"u71582p1_b"
        assert uniparam.colours_of(b)[0][0] > 150  # painted red from the texture
        loose = os.path.join(sess.output_livecpk_dir, *uniparam.loose_path(71582, "1st_realUni").split("/"))
        assert os.path.isfile(loose) and "6046" in loose
        with open(os.path.join(sess.output_livecpk_dir, *uniparam.UNICOLOR_PATH.split("/")), "rb") as fh:
            uc = uniparam.UniColor.parse(fh.read())
        assert sorted(uc.recs) == [101, 71582, 71590] and uc.recs[71582][4] == 3
        assert kitreg.is_registered(sess, 71582) and not kitreg.is_registered(sess, 71583)
        # new club cloned from 101 (no Kitserver folder): gets 101's definitions under its engine name
        sess.kits = types.SimpleNamespace(sider_map={}, refresh_sider_map=lambda: None)
        kitreg.clone_team_kits(sess, 101, 71583)
        with open(out, "rb") as fh:
            got = uniparam.UniformParameter.parse(fh.read())
        assert got.get("6047_ACL_1st_realUni.bin") == tmpl and got.get("6047_ACL_GK1st_realUni.bin") == tmpl
        assert kitreg.is_registered(sess, 71583)
        # the other tool (sibling livecpk folder) sees and keeps these clubs; both copies end identical
        sess2 = types.SimpleNamespace(
            output_livecpk_dir=os.path.join(td, "PES21EditorAIo"), game_files=gf, kits=sess.kits
        )
        kitreg.clone_team_kits(sess2, 101, 71584)
        out2 = os.path.join(sess2.output_livecpk_dir, *uniparam.UNIPARAM_PATH.split("/"))
        with open(out, "rb") as f1, open(out2, "rb") as f2:
            a, b2 = f1.read(), f2.read()
        assert a == b2
        names = uniparam.UniformParameter.parse(a).names()
        assert {"6046_ACL_1st_realUni.bin", "6047_ACL_1st_realUni.bin", "6048_ACL_1st_realUni.bin"} <= names
    print("[OK] UniformParameter.bin / UniColor.bin kit registration")


def test_gui_offscreen():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from flotpe.gui import MainWindow

    app = QApplication.instance() or QApplication([])
    # Prevent auto-loading full game in fast CI test by passing empty settings
    win = MainWindow.__new__(MainWindow)
    QApplication.processEvents()
    # Clean full instantiation without auto-load side effects:
    from flotpe.daily.daily_tab import DailyTab
    from flotpe.stealer.stealer_tab import StealerTab

    class _DummyWin:
        session = None
        def set_status(self, _m): pass

    dw = _DummyWin()
    for cls in (StealerTab, DailyTab):
        w = cls(dw)
        w.deleteLater()
    app.processEvents()
    print("[OK] Offscreen Qt GUI tabs instantiation")


def test_real_fl2027_readonly():
    gd = detect_fl2027_dir()
    if not gd:
        print("[SKIP] SP Football Life 2027 not installed locally")
        return
    sess = FLSession(gd)
    assert len(sess.db.teams) > 500 and len(sess.db.players) > 10000
    # Full MainWindow load + both tabs populated against real FL 2027 (read-only)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from flotpe.gui import MainWindow

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    app.processEvents()
    assert win.session is not None, "MainWindow failed to load FL 2027 session"
    assert win.stealer_tab.dst_list.count() > 500
    # Verify KitEntry.slot works on both base CPK and Sider kits
    ars_kits = win.session.kits.list_kits(101)
    assert ars_kits and ars_kits[0].slot == "p1"
    assert win.daily_tab.league_cb.count() > 15
    assert win.daily_tab.team_table.rowCount() > 0
    assert win.daily_tab.team_table.cellWidget(0, 2) is not None  # Auto button
    assert win.daily_tab.team_table.cellWidget(0, 3) is not None  # Manual button
    win.daily_tab.select_visible_league()
    assert len(win.daily_tab._checked_tids) == win.daily_tab.team_table.rowCount()
    # Verify build_daily_plan with real LiveSquad(starting_xi, members)
    sample_tid = next(iter(win.session.db.teams.keys()))
    lsq = daily_sources.LiveSquad(
        club_name="Test FC",
        source="FotMob",
        formation="4-3-3",
        starting_xi=[("Test Keeper", "GK"), ("Test Striker", "ST")],
        members=[
            daily_sources.LivePlayer(name="Test Keeper", position="GK", shirt=1, age=26, rating=7.2),
            daily_sources.LivePlayer(name="Test Striker", position="ST", shirt=9, age=24, rating=7.8),
        ],
    )
    dplan = daily_updater.build_daily_plan(win.session, sample_tid, lsq)
    assert len(dplan.rows) == 2 and dplan.rows[0].is_starter
    win.daily_tab.pitch.set_plan(dplan)
    pm = win.daily_tab.pitch.grab()
    assert not pm.isNull() and pm.width() > 0

    # Optional read-only check on GigaPack-1.0.zip if present in Downloads
    giga = r"C:\Users\Javier\Downloads\SPFL27\GigaPack-1.0.zip"
    if os.path.isfile(giga):
        from flotpe.stealer import steal
        zsrc = steal.StealSource("zip_world", giga)
        assert len(zsrc.teams) > 4000 and len(zsrc.leagues) > 100
        # Verify emblem + kits decode directly from zip for an injected club (71581)
        emb = zsrc.get_emblem(71581)
        kits = zsrc.get_kits(71581)
        assert emb is not None and len(kits) >= 2
        # Test replacing an FL 2027 league in an isolated temp output_livecpk_dir (never touches real game!)
        with tempfile.TemporaryDirectory() as tmp_out:
            tmp_sess = FLSession(gd, output_livecpk_dir=tmp_out)
            tmp_sess.sider_dir = ""  # avoid touching real sider.ini / content/kits
            src_lg = zsrc.teams[71581].league
            src_clubs = [t for t in zsrc.teams.values() if t.league == src_lg][:2]
            dst_cid = next(cid for cid, c in tmp_sess.db.competitions.items() if c.is_league and len(tmp_sess.db.comp_teams.get(cid, [])) >= 2)
            dst_tids = tmp_sess.db.comp_teams[dst_cid][:2]
            logs = steal.steal_whole_league(
                zsrc, tmp_sess, src_lg, dst_cid,
                list(zip(src_clubs, dst_tids)),
                new_league_name="Test Replaced League",
                steal_kits=False,
                save_now=True,
            )
            assert any("Saved" in l for l in logs)
            assert os.path.isfile(os.path.join(tmp_out, "common", "etc", "pesdb", "CompetitionRegulation.bin"))
            assert os.path.isfile(os.path.join(tmp_out, "common", "etc", "pesdb", "PlayerAssignment.bin"))
        print(f"[OK] GigaPack-1.0.zip direct read + Whole League replace test: {len(zsrc.teams)} teams, {len(zsrc.leagues)} leagues")
    win.close()
    win.deleteLater()
    app.processEvents()

    print(
        f"[OK] Real FL 2027 read-only check + full MainWindow: {len(sess.db.teams)} teams, "
        f"{len(sess.db.players)} players"
    )


def test_callnames():
    import struct
    from flotpe.core import callnames as cn
    rows = [("AG_A1_P0_R056314", "ABAN"), ("AG_A1_P0_R007511", "MESSI"), ("AG_A1_P0_R000725", "GONZÁLEZ")]
    hdr = bytearray(0x90)
    hdr[:4] = b"SEPD"
    struct.pack_into("<I", hdr, 0x10, len(rows))
    body = b"".join(c.encode().ljust(32, b"\0") + n.encode().ljust(64, b"\0") for c, n in rows)
    names = cn.parse_sepd(bytes(hdr) + body)
    assert names[0][:2] == (56314, "ABAN") and names[2][1] == "GONZÁLEZ", names
    assert cn.norm("Yasuhito Endō") == "YASUHITO ENDO"

    class Com:
        cues = {56314: [], 7511: [], 725: []}
        def has_audio(self, c):
            return c in self.cues
    Com.names = names
    p = PlayerRecord.from_bytes(bytearray(312))
    p.id = 99999
    p.names = ["Matías González", "GONZALEZ", "GONZALEZ", "Matías González"]
    idx = cn.build_index(Com(), {})
    assert cn.suggest(p, idx) == 725
    assert cn.get_callname(p) == 0 and cn.effective_id(p) == 99999
    cn.set_callname(p, 725)
    assert cn.get_callname(p) == 725 and cn.effective_id(p) == 725
    assert struct.unpack_from("<I", p.to_bytes(), 4)[0] == 725
    print("[OK] callnames list, auto-match and Player.bin +0x04")


def test_chants():
    import struct
    from flotpe.core import chants as ch

    def rec(cue, tag):
        r = bytearray(ch.REC)
        r[:len(cue)] = cue.encode()
        r[80:80 + len(tag)] = tag.encode()
        return bytes(r)

    teams = {11001: [(0, rec("SP_M0001_001C", "-"))],
             108: [(0x481, rec("SP_R0108_001A", "BARC_01")), (0x481, rec("SP_R0108_004A", "BARC_02"))],
             1256: [(0x481, rec("SP_R1256_001A", "COLO_01"))]}
    order = sorted(teams)
    recs, rows, slots, ri = [], [], [], {}
    for t in [11001] + [t for t in order if t != 11001]:
        ri[t] = len(recs)
        recs += [r for _f, r in teams[t]]
    for t in order:
        rows.append(struct.pack("<IIHHI", t, len(slots), 2, 10, 1))
        slots += [struct.pack("<II", f, ri[t] + k) for k, (f, _r) in enumerate(teams[t])]
    rows.append(struct.pack("<IIHHI", 0xFFFFFFFF, len(slots), 2, 60, 0))
    data = (b"SECD\0\0\x15\x20\x02\0\x01\0" + struct.pack("<III", len(order), len(slots), len(recs)) + bytes(8)
            + b"".join(rows) + b"".join(slots) + b"".join(recs))
    cl = ch.ChantList(data)
    assert cl.build() == data
    assert cl.teams[1256].source_team() == 1256 and cl.teams[108].tag() == "BARC"
    cl.set_from(71584, 108)
    cl.remove(1256)
    cl2 = ch.ChantList(cl.build())
    assert sorted(cl2.teams) == [108, 11001, 71584]
    assert cl2.teams[71584].cue_names() == ["SP_R0108_001A", "SP_R0108_004A"]
    assert cl2.teams[11001].cue_names() == ["SP_M0001_001C"]
    print("[OK] ChantList.bin read / give chants / rebuild")


def test_adboards():
    from flotpe.core import adboards as ab
    d = tempfile.mkdtemp()
    sider = os.path.join(d, "SiderAddons")
    os.makedirs(os.path.join(sider, "livecpk", "PackAd", "common", "bg", "model", "bg", "bill", "p_custom", "movie"))
    os.makedirs(os.path.join(sider, "livecpk", "PackAd", "common", "bg", "model", "bg", "bill", "config"))
    with open(os.path.join(sider, "sider.ini"), "w", encoding="utf-8") as fh:
        fh.write('cpk.root = ".\\livecpk\\FLOTPE"\ncpk.root = ".\\livecpk\\PackAd"\n')
    base_xml = (
        "<bill>\r\n"
        "// base comment\r\n"
        '  <condition stid="-1" compeid="9" hometeamid="-1" teamexclusion="-1" language="-1" region="-1" title="-1" pattern="p_engpremierleague" />\r\n'
        '  <condition stid="-1" compeid="-1" hometeamid="101" teamexclusion="0" language="-1" region="-1" title="-1" pattern="p_arsenal" />\r\n'
        '  <condition stid="-1" compeid="-1" hometeamid="102" teamexclusion="0" language="-1" region="-1" title="-1" pattern="p_chelsea" />\r\n'
        '  <condition stid="-1" compeid="-1" hometeamid="-1" teamexclusion="-1" language="-1" region="-1" title="-1" pattern="p_global" />\r\n'
        "</bill>\r\n"
    )
    with open(os.path.join(sider, "livecpk", "PackAd", "common", "bg", "model", "bg", "bill", "config", "config.xml"), "w", encoding="utf-8") as fh:
        fh.write(base_xml)

    data = ab.load_adboards(d, sider)
    assert "p_custom" in data.patterns and data.patterns["p_custom"].source == "pack"
    assert data.effective_comp(9) == "p_engpremierleague"
    assert data.effective_team(101) == "p_arsenal"

    data.own_comps[23] = "p_custom"
    data.generic_teams.add(102)
    out_p = ab.save_adboards(sider, data, backup_root=None)
    assert os.path.isfile(out_p)
    saved_xml = open(out_p, encoding="utf-8").read()
    pats = [c.pattern for c in ab.parse_config(saved_xml)]
    assert "p_chelsea" not in pats and pats[0] == "p_arsenal" and pats[-1] == "p_arsenal"
    assert "p_custom" in pats

    reloaded = ab.load_adboards(d, sider)
    assert reloaded.own_comps == {23: "p_custom"}
    assert reloaded.generic_teams == {102}
    assert reloaded.effective_comp(23) == "p_custom"
    assert reloaded.effective_team(102) == ""

    # Clearing all overrides removes FLOTPE config.xml cleanly
    reloaded.own_comps.clear()
    reloaded.generic_teams.clear()
    assert ab.save_adboards(sider, reloaded, backup_root=None) == ""
    assert not os.path.exists(out_p)
    # PyAV MPEG-1 encode + frame splitter check
    m1v = ab.encode_images_to_m1v([(Image.new("RGB", (256, 32), (10, 120, 40)), 1.0)], 256, 32)
    frs = ab._split_m1v_frames(m1v)
    assert len(frs) == 30, len(frs)
    print("[OK] adboards discovery / merge_config / save / reset / PyAV m1v")


if __name__ == "__main__":
    test_ftex_roundtrip()
    test_miniface()
    test_team_miniface()
    test_webfaces()
    test_white()
    test_prompt_zip()
    test_xi_and_bench()
    test_lineup_positions_nations()
    test_daily_and_callname()
    test_callnames()
    test_chants()
    test_adboards()
    test_uniparam_kit_registration()
    test_gui_offscreen()
    if "--real" in sys.argv:
        test_real_fl2027_readonly()
    print("ALL SELFTESTS PASSED.")
