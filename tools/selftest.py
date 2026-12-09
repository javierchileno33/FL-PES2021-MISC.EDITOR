"""Self-test suite for FL: OTPE (synthetic + optional --real read-only check on FL 2027)."""

import io
import os
import sys
import tempfile

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flotpe.commentary import acb_awb
from flotpe.core import ftex
from flotpe.core.pesdb import PlayerRecord
from flotpe.core.session import FLSession, detect_fl2027_dir, get_player_callname_id, set_player_callname_id
from flotpe.daily import daily_sources, daily_updater
from flotpe.faces import facemaker, fpk
from flotpe.kits import kit21, kit3d, kitmaker, kitphoto


def test_ftex_roundtrip():
    img = Image.new("RGBA", (64, 64), (210, 45, 30, 255))
    blob = ftex.from_image(img)
    out = ftex.to_image(blob)
    assert out.size == (64, 64), out.size
    assert out.getpixel((10, 10))[:3] == (210, 45, 30)
    print("[OK] FTEX round-trip")


def test_afs2_roundtrip():
    entries = [(0, b"HCA\x00" + b"A" * 40), (1, b"HCA\x00" + b"B" * 95), (7, b"HCA\x00" + b"C" * 12)]
    blob = acb_awb.build_afs2(entries, align=32)
    align, ids, slices = acb_awb.parse_afs2_header(io.BytesIO(blob))
    assert align == 32 and ids == [0, 1, 7]
    for (_, payload), (off, sz) in zip(entries, slices):
        assert blob[off : off + sz] == payload
    print("[OK] CRI AFS2/AWB round-trip")


def test_kits_3d_photo_config():
    k = kit21.plain_kit()
    assert k.size == (2048, 2048)
    uv = kit21.uv_test_kit()
    assert uv.size == (2048, 2048)

    m = kit3d.Model(step=0.01)
    arr = m.render(k, 0.0, 200, 240)
    assert arr.shape == (240, 200, 3)

    fake_photo = Image.new("RGB", (300, 360), (245, 245, 245))
    for y in range(40, 320):
        for x in range(50, 250):
            fake_photo.putpixel((x, y), (20, 70, 180))
    gen = kitphoto.generate_kit_from_photo(fake_photo)
    assert gen.size == (2048, 2048)

    with tempfile.TemporaryDirectory() as td:
        cfg_p = os.path.join(td, "config.txt")
        cfg = dict(kitmaker.DEFAULT_CONFIG)
        cfg["Collar"] = "40"
        kitmaker.write_config(cfg_p, cfg, "u101p1")
        parsed = kitmaker.parse_config(cfg_p)
        assert parsed["Collar"] == "40" and parsed["KitFile"] == "u101p1"
    print("[OK] Kits 2D/3D/Photo/config.txt")


def test_faces_bake_and_fpk():
    donor = Image.new("RGBA", (256, 256), (200, 160, 130, 255))
    photo = Image.new("RGB", (200, 240), (185, 140, 115))
    baked = facemaker.bake_face_texture(photo, donor, match_skin=True)
    assert baked.size == (256, 256)

    fake_fpk = b"foxfpk\x00win" + b"\x00" * 22 + b"face_high.fmdl\x00hair_high.fmdl\x00"
    info = fpk.inspect_fpk(fake_fpk)
    assert info["valid"] and "face_high.fmdl" in info["assets"]
    print("[OK] Faces baker & FPK inspector")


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
    from flotpe.commentary.commentary_tab import CommentaryTab
    from flotpe.daily.daily_tab import DailyTab
    from flotpe.faces.faces_tab import FacesTab
    from flotpe.kits.kits_tab import KitsTab
    from flotpe.stealer.stealer_tab import StealerTab

    class _DummyWin:
        session = None
        def set_status(self, _m): pass

    dw = _DummyWin()
    for cls in (StealerTab, KitsTab, FacesTab, DailyTab, CommentaryTab):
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
    fidx = fpk.FaceIndex(sess.game_files)
    if fidx.face_ids:
        sample_pid = next(iter(fidx.face_ids))
        img = fidx.read_texture(sample_pid)
        assert img is not None, f"Failed to decode face texture for {sample_pid}"
        info = fidx.inspect_player_fpk(sample_pid)
        assert info["valid"]

    langs = acb_awb.list_commentary_languages(gd)
    assert "eng" in langs
    bank = acb_awb.CommentaryBank(sess, "eng", "00_TEAM")
    assert len(bank.cues) > 100
    clip = bank.extract_clip(bank.cues[0].awb_id)
    assert clip and clip.startswith(b"HCA\x00")

    # Full MainWindow load + all 5 tabs populated against real FL 2027 (read-only)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from flotpe.gui import MainWindow

    app = QApplication.instance() or QApplication([])
    win = MainWindow()
    app.processEvents()
    assert win.session is not None, "MainWindow failed to load FL 2027 session"
    assert win.stealer_tab.dst_list.count() > 500
    assert win.kits_tab.team_cb.count() > 500
    assert win.kits_tab.current_kit is not None and win.kits_tab.current_kit.size == (2048, 2048)
    # Verify KitEntry.slot works on both base CPK and Sider kits
    ars_kits = win.session.kits.list_kits(101)
    assert ars_kits and ars_kits[0].slot == "p1"
    assert win.faces_tab.plist.count() > 0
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
    assert win.commentary_tab.p_list.count() > 0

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
        f"{len(sess.db.players)} players, {len(fidx.face_ids)} real faces, "
        f"{len(bank.cues)} 00_TEAM commentary cues"
    )


if __name__ == "__main__":
    test_ftex_roundtrip()
    test_afs2_roundtrip()
    test_kits_3d_photo_config()
    test_faces_bake_and_fpk()
    test_daily_and_callname()
    test_uniparam_kit_registration()
    test_gui_offscreen()
    if "--real" in sys.argv:
        test_real_fl2027_readonly()
    print("ALL SELFTESTS PASSED.")
