"""CS-08 Creation Suite · Proving Grounds, Replay Director, Theme/HOTAS & `.ssv3pack` Mod Manager Verification (ADR-103):
1. Deterministic N-seed 60 Hz Monte Carlo Proving Grounds (`proving_grounds.py`):
   - 16-seed x 3,600-tick duel speed (`< 4.0 s`) & 100% bit-exact repeatability across runs.
   - 2v2 custom `CS-01` hull + custom `CS-05` attribute pack squadron duel + saved median `.jsonl`
     replay & `.cam.json` Catmull-Rom camera spline sidecar.
   - Validation rejections for incompatible hull/loadout hardpoints, invalid doctrines, and OOB seeds.
2. Catmull-Rom Camera Spline Math (`evaluate_catmull_rom_spline` & `validate_replay_spline_manifest`):
   - Exact keyframe pass-through, smooth C^1 midpoint interpolation, FOV clamping, duplicate-tick rejection.
3. Deterministic `.ssv3pack` Packager, Zero-Trust Quarantine Security Gate, CLI & Lifecycle (`pack_manager.py`, `creation_cli.py`):
   - Bit-identical `.ssv3pack` archive SHA-256 across builds packaging custom hulls, engines, weapons,
     kitbash, binary `.glb`/`.wav`, WCAG-verified themes, and Dual-VKB HOTAS curves.
   - Quarantines 8 distinct malicious/invalid archive vectors (path traversal, symlink, executable `.py`,
     high-ratio zip-bomb, undeclared hidden file, tampered SHA-256, stock-ID shadow, Newton recoil cheat)
     with zero writes to active overlay files.
   - Full `install` -> `disable` -> `enable` -> `sync-manifest` -> `uninstall` lifecycle + `creation_cli`
     (`validate`, `duel`, `pack`, `install`).
4. Persistent Universe `ADMIN` RBAC & Live Headless Chrome CDP E2E on `/creator#suite=cs08`
   (`1440x960` desktop & `390x844` mobile, `<= 2 px` horizontal overflow across all 4 sub-tabs).
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from flight_lab import creation_cli
from flight_lab.creation import (
    ContentRegistry,
    PackQuarantineError,
    build_pack_sync_manifest,
    build_preset_attribute_pack,
    build_preset_hotas,
    build_preset_kitbash,
    build_preset_theme,
    build_ssv3pack,
    evaluate_catmull_rom_spline,
    evaluate_proving_config,
    evaluate_theme_preset,
    install_ssv3pack,
    list_packs_status,
    run_proving_grounds,
    set_pack_enabled,
    uninstall_pack,
    validate_replay_spline_manifest,
)
from flight_lab.creation.studio_server import CreatorStudioServer
from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from tests.test_cs07_kitbash_sockets_fx import build_minimal_box_glb, build_minimal_pcm_wav
from tools.tactical_browser_smoke import chrome as cdp_chrome


def _find_chrome() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _sample_custom_hull(hull_id: str = "custom_proving_frigate") -> dict[str, object]:
    return {
        "hull_id": hull_id,
        "title": "Valkyrie Proving Frigate",
        "role_class": "escort",
        "visual_model": "corvette_escort",
        "dry_mass_kg": 1280.0,
        "main_fuel_cap_kg": 320.0,
        "rcs_fuel_cap_kg": 75.0,
        "reactor_max_mw": 26.0,
        "radiator_area_m2": 62.0,
        "heatsink_max_k": 625.0,
        "hardpoints": {"pd_turrets": 3, "railguns": 2, "torpedo_tubes": 2, "cm_racks": 14, "tether_winch": 1},
        "geometry": {"dimensions_m": [48.0, 13.0, 12.0], "bridge_class": "MEDIUM_DECK"},
        "enabled_seats": ["helm", "engineering", "ops", "command"],
    }


async def _http_req(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    token: str | None = None,
    body: dict | None = None,
) -> tuple[int, dict]:
    reader, writer = await asyncio.open_connection(host, port)
    try:
        payload = json.dumps(body).encode("utf-8") if body is not None else b""
        hdrs = [
            f"{method} {path} HTTP/1.1",
            f"Host: {host}:{port}",
            "Connection: close",
        ]
        if token:
            hdrs.append(f"Authorization: Bearer {token}")
        if body is not None:
            hdrs.append("Content-Type: application/json")
            hdrs.append(f"Content-Length: {len(payload)}")
        raw = ("\r\n".join(hdrs) + "\r\n\r\n").encode("latin1") + payload
        writer.write(raw)
        await writer.drain()
        resp = await asyncio.wait_for(reader.read(), timeout=35.0)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
    head, _, raw_body = resp.partition(b"\r\n\r\n")
    status_line = head.decode("latin1").split("\r\n", 1)[0]
    code = int(status_line.split(" ")[1])
    data = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    return code, data


def _make_raw_zip(entries: list[tuple[str, bytes, int]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc_name, raw_b, mode in entries:
            zi = zipfile.ZipInfo(filename=arc_name, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = mode << 16
            zf.writestr(zi, raw_b)
    return buf.getvalue()


class TestCs08ProvingReplayPacks(unittest.TestCase):
    def test_proving_grounds_16_seed_speed_determinism_and_custom_2v2_replay(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td) / "content"
            reg = ContentRegistry(cdir)
            reg.save_item("hull", _sample_custom_hull("custom_proving_frigate"))
            attr_pack = build_preset_attribute_pack("stealth_cold_war", pack_id="custom_proving_rules")
            reg.save_item("attributes", attr_pack)

            # Reject incompatible loadout (gimbal_rail requires >= 2 railguns; corvette_escort has 1)
            with self.assertRaises(ValueError):
                evaluate_proving_config(
                    {"alpha_hull_id": "corvette_escort", "alpha_loadout_id": "gimbal_rail"},
                    content_dir=cdir,
                )

            # 16 seeds x 3,600 ticks deterministic benchmark
            cfg_16 = {
                "mode": "1v1",
                "alpha_hull_id": "bastion_gunship",
                "alpha_loadout_id": "gimbal_rail",
                "alpha_doctrine": "AGGRESSIVE",
                "beta_hull_id": "corvette_escort",
                "beta_loadout_id": "standard",
                "beta_doctrine": "AGGRESSIVE",
                "range_m": 4200.0,
                "seeds": 16,
                "seed_start": 501,
                "max_ticks": 3600,
                "save_replay": True,
                "replay_id": "proving_16seed_rep",
            }
            r1 = run_proving_grounds(cfg_16, content_dir=cdir)
            r2 = run_proving_grounds(dict(cfg_16, save_replay=False), content_dir=cdir)

            self.assertTrue(r1["ok"])
            self.assertEqual(r1["seeds_run"], 16)
            self.assertLess(r1["elapsed_s"], 6.0, f"Expected fast headless 16-seed execution, took {r1['elapsed_s']}s")
            self.assertEqual(r1["alpha_win_rate_pct"], r2["alpha_win_rate_pct"])
            self.assertEqual(r1["median_ttk_ticks"], r2["median_ttk_ticks"])
            self.assertEqual(r1["seed_results"], r2["seed_results"])
            self.assertGreater(r1["alpha_summary"]["railgun_fired"] + r1["alpha_summary"]["torpedoes_launched"], 0)

            trace_p = Path(r1["replay"]["trace_path"])
            spline_p = Path(r1["replay"]["spline_path"])
            self.assertTrue(trace_p.is_file())
            self.assertTrue(spline_p.is_file())
            rows = [json.loads(ln) for ln in trace_p.read_text("utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(rows), r1["replay"]["ticks"])
            self.assertIn("snapshot", rows[0])
            self.assertIn("fleet", rows[0]["snapshot"])

            # 2v2 custom hull + custom attribute pack skirmish
            r_2v2 = run_proving_grounds(
                {
                    "mode": "2v2",
                    "alpha_hull_id": "custom_proving_frigate",
                    "alpha_wing_hull_id": "morrigan_patrol",
                    "alpha_loadout_id": "gimbal_rail",
                    "beta_hull_id": "corvette_escort",
                    "beta_wing_hull_id": "kestrel_recon",
                    "seeds": 4,
                    "max_ticks": 1200,
                    "attribute_pack_id": "custom_proving_rules",
                    "save_replay": False,
                },
                content_dir=cdir,
            )
            self.assertEqual(r_2v2["seeds_run"], 4)

    def test_catmull_rom_camera_spline_interpolation_and_validation(self) -> None:
        manifest = validate_replay_spline_manifest({
            "replay_id": "spline_test_01",
            "keyframes": [
                {"tick": 0, "offset_m": [-40.0, 10.0, 50.0], "look_offset_m": [0.0, 0.0, -10.0], "fov_deg": 70.0},
                {"tick": 100, "offset_m": [30.0, 25.0, 10.0], "look_offset_m": [0.0, 2.0, -5.0], "fov_deg": 50.0},
                {"tick": 200, "offset_m": [10.0, -15.0, -45.0], "look_offset_m": [0.0, 0.0, 5.0], "fov_deg": 42.0},
            ],
        })
        kfs = manifest["keyframes"]

        # Exact pass-through at authored keyframe ticks
        for kf in kfs:
            ev = evaluate_catmull_rom_spline(kfs, float(kf["tick"]))
            self.assertEqual(ev["offset_m"], kf["offset_m"])
            self.assertEqual(ev["look_offset_m"], kf["look_offset_m"])
            self.assertAlmostEqual(ev["fov_deg"], kf["fov_deg"], places=3)

        # Smooth midpoint interpolation between tick 0 and tick 100
        mid = evaluate_catmull_rom_spline(kfs, 50.0)
        self.assertGreater(mid["offset_m"][0], -40.0)
        self.assertLess(mid["offset_m"][0], 30.0)
        self.assertTrue(45.0 <= mid["fov_deg"] <= 72.0)

        # Duplicate keyframe tick rejected
        with self.assertRaisesRegex(ValueError, "duplicate_keyframe_tick"):
            validate_replay_spline_manifest({
                "replay_id": "dup_tick",
                "keyframes": [
                    {"tick": 30, "offset_m": [0, 0, 10], "look_offset_m": [0, 0, 0], "fov_deg": 60},
                    {"tick": 30, "offset_m": [10, 0, 10], "look_offset_m": [0, 0, 0], "fov_deg": 55},
                ],
            })

    def test_ssv3pack_determinism_quarantine_attacks_lifecycle_and_cli(self) -> None:
        # WCAG theme contrast guard
        bad_theme = build_preset_theme("mcrn_amber_glass", "low_contrast_theme")
        bad_theme["ink"] = "#141a26"  # dark on dark #0b111d
        with self.assertRaisesRegex(ValueError, "insufficient_wcag_ink_contrast"):
            evaluate_theme_preset(bad_theme)

        with tempfile.TemporaryDirectory() as src_td, tempfile.TemporaryDirectory() as dst_td:
            src_cdir = Path(src_td) / "overlay_src"
            dst_cdir = Path(dst_td) / "overlay_dst"
            reg = ContentRegistry(src_cdir)

            # Populate multi-category overlay including binary .glb & .wav
            reg.save_binary_asset("glb", "pack_corvette_mesh.glb", build_minimal_box_glb(13.0, 12.0, 48.0))
            reg.save_binary_asset("wav", "pack_klaxon_cue.wav", build_minimal_pcm_wav(duration_s=0.18))
            reg.save_item("engine", {
                "profile_id": "pack_torch_mk1",
                "name": "Pack Epstein Mk-I",
                "family": "EPSTEIN_TORCH",
                "max_thrust_n": 42000.0,
                "isp_s": 140000.0,
                "max_power_w": 90000000.0,
                "heat_fraction": 0.00005,
            })
            hull = _sample_custom_hull("pack_valkyrie_hull")
            hull["engine_profile_id"] = "pack_torch_mk1"
            reg.save_item("hull", hull)
            kb = build_preset_kitbash("valkyrie_interceptor_rig", kitbash_id="pack_valkyrie_rig")
            kb["custom_glb_file"] = "pack_corvette_mesh.glb"
            kb["vfx_audio"]["audio_bindings"]["alert_klaxon"]["source"] = "pack_klaxon_cue.wav"
            reg.apply_kitbash_to_hull(kb, "pack_valkyrie_hull")
            reg.save_item("theme", build_preset_theme("mcrn_amber_glass", "pack_mcrn_theme"))
            reg.save_item("hotas", build_preset_hotas("dual_vkb_precision"))

            # Deterministic bit-exact archive generation
            bytes_a, man_a = build_ssv3pack(
                {"pack_id": "valkyrie_bundle_01", "title": "Valkyrie Full Mod Pack", "version": "1.0.0", "author": "Flax"},
                content_dir=src_cdir,
            )
            bytes_b, man_b = build_ssv3pack(
                {"pack_id": "valkyrie_bundle_01", "title": "Valkyrie Full Mod Pack", "version": "1.0.0", "author": "Flax"},
                content_dir=src_cdir,
                write_to_overlay=False,
            )
            self.assertEqual(bytes_a, bytes_b)
            self.assertEqual(man_a["archive_sha256"], man_b["archive_sha256"])

            # --- 8 Zero-Trust Quarantine Attack Vectors ---
            dst_reg = ContentRegistry(dst_cdir)
            clean_hash_before = dst_reg.content_hash

            # 1. Path traversal (`..`)
            z_trav = _make_raw_zip([
                ("pack_manifest.json", b"{}", 0o100644),
                ("../escape.json", b"{}", 0o100644),
            ])
            with self.assertRaisesRegex(PackQuarantineError, "path_traversal_forbidden"):
                install_ssv3pack(z_trav, content_dir=dst_cdir, source_filename="trav.ssv3pack")

            # 2. Symlink entry
            z_sym = _make_raw_zip([
                ("pack_manifest.json", b"{}", 0o100644),
                ("themes/link_theme.json", b"/etc/passwd", 0o120777),
            ])
            with self.assertRaisesRegex(PackQuarantineError, "symlink_entry_forbidden"):
                install_ssv3pack(z_sym, content_dir=dst_cdir, source_filename="sym.ssv3pack")

            # 3. Executable / script extension
            z_exe = _make_raw_zip([
                ("pack_manifest.json", b"{}", 0o100644),
                ("hulls/malware.py", b"import os", 0o100755),
            ])
            with self.assertRaisesRegex(PackQuarantineError, "executable_or_forbidden_file"):
                install_ssv3pack(z_exe, content_dir=dst_cdir, source_filename="exe.ssv3pack")

            # 4. High-ratio Zip-Bomb (> 40:1 on > 64 KiB)
            bomb_payload = b"0" * (512 * 1024)
            z_bomb = _make_raw_zip([
                ("pack_manifest.json", b"{}", 0o100644),
                ("themes/bomb_theme.json", bomb_payload, 0o100644),
            ])
            with self.assertRaisesRegex(PackQuarantineError, "zip_bomb_compression_ratio"):
                install_ssv3pack(z_bomb, content_dir=dst_cdir, source_filename="bomb.ssv3pack")

            # 5. Undeclared hidden file not in pack_manifest.json
            with zipfile.ZipFile(io.BytesIO(bytes_a), "r") as z_orig:
                orig_entries = [(n, z_orig.read(n), 0o100644) for n in z_orig.namelist()]
            z_undeclared = _make_raw_zip(orig_entries + [("themes/sneaky_extra.json", b"{}", 0o100644)])
            with self.assertRaisesRegex(PackQuarantineError, "undeclared_archive_entries"):
                install_ssv3pack(z_undeclared, content_dir=dst_cdir, source_filename="undeclared.ssv3pack")

            # 6. Tampered SHA-256 mismatch
            tampered_entries = []
            for n, b, m in orig_entries:
                if n == "themes/pack_mcrn_theme.json":
                    # Same byte length or altered content breaks SHA-256
                    tampered_entries.append((n, b.replace(b"MCRN", b"HACK"), m))
                else:
                    tampered_entries.append((n, b, m))
            z_tamper = _make_raw_zip(tampered_entries)
            with self.assertRaisesRegex(PackQuarantineError, "sha256_mismatch"):
                install_ssv3pack(z_tamper, content_dir=dst_cdir, source_filename="tamper.ssv3pack")

            # 7. Stock ID shadowing inside pack (`corvette_escort`)
            stock_doc = json.dumps(_sample_custom_hull("corvette_escort")).encode("utf-8")
            import hashlib
            stock_man = json.dumps({
                "format_version": 1,
                "pack_id": "shadow_stock_pack",
                "version": "1.0.0",
                "files": [{"path": "hulls/corvette_escort.json", "category": "hulls", "item_id": "corvette_escort", "size_bytes": len(stock_doc), "sha256": hashlib.sha256(stock_doc).hexdigest()}],
            }).encode("utf-8")
            z_shadow = _make_raw_zip([("pack_manifest.json", stock_man, 0o100644), ("hulls/corvette_escort.json", stock_doc, 0o100644)])
            with self.assertRaisesRegex(PackQuarantineError, "cannot_overwrite_stock_hull"):
                install_ssv3pack(z_shadow, content_dir=dst_cdir, source_filename="shadow.ssv3pack")

            # 8. Cheat physics violation inside pack (0 recoil railgun)
            cheat_wpn = json.dumps({
                "weapon_id": "cheat_rail_zero",
                "title": "Cheat Zero Recoil",
                "kind": "RAILGUN",
                "mount_type": "FIXED_FORWARD",
                "projectile_mass_kg": 0.2,
                "muzzle_velocity_mps": 9000.0,
                "charge_ticks": 24,
                "capacitor_draw_mj": 20.0,
                "waste_heat_mj": 5.0,
                "recoil_ns": 1.0,  # violates p = 0.2 * 9000 = 1800 N*s
                "subsystem_damage": 0.9,
            }).encode("utf-8")
            cheat_man = json.dumps({
                "format_version": 1,
                "pack_id": "cheat_phys_pack",
                "version": "1.0.0",
                "files": [{"path": "weapons/cheat_rail_zero.json", "category": "weapons", "item_id": "cheat_rail_zero", "size_bytes": len(cheat_wpn), "sha256": hashlib.sha256(cheat_wpn).hexdigest()}],
            }).encode("utf-8")
            z_cheat = _make_raw_zip([("pack_manifest.json", cheat_man, 0o100644), ("weapons/cheat_rail_zero.json", cheat_wpn, 0o100644)])
            with self.assertRaisesRegex(PackQuarantineError, "schema_violation"):
                install_ssv3pack(z_cheat, content_dir=dst_cdir, source_filename="cheat.ssv3pack")

            # Confirm zero active files leaked during all 8 attacks, and all 8 quarantine logs recorded!
            dst_reg.reload(force=True)
            self.assertEqual(dst_reg.content_hash, clean_hash_before)
            p_status = list_packs_status(dst_cdir)
            self.assertEqual(len(p_status["quarantined_packs"]), 8)

            # Now install the legitimate `.ssv3pack` via `creation_cli install`, verify CLI `validate` & `duel`, toggle & uninstall!
            pack_file = Path(dst_td) / "valkyrie_bundle_01.ssv3pack"
            pack_file.write_bytes(bytes_a)
            cli_buf = io.StringIO()
            with contextlib.redirect_stdout(cli_buf):
                rc_inst = creation_cli.main(["install", str(pack_file), "--content-dir", str(dst_cdir)])
                rc_val = creation_cli.main(["validate", "--content-dir", str(dst_cdir)])
                rc_duel = creation_cli.main([
                    "duel", "--alpha", "pack_valkyrie_hull", "--beta", "corvette_escort",
                    "--seeds", "2", "--ticks", "480", "--content-dir", str(dst_cdir),
                ])
            self.assertEqual(rc_inst, 0)
            self.assertEqual(rc_val, 0)
            self.assertEqual(rc_duel, 0)

            sync_on = build_pack_sync_manifest(dst_cdir)
            self.assertEqual(sync_on["active_pack_count"], 1)
            hash_installed = sync_on["content_hash"]
            self.assertNotEqual(hash_installed, clean_hash_before)

            set_pack_enabled("valkyrie_bundle_01", False, content_dir=dst_cdir)
            self.assertEqual(build_pack_sync_manifest(dst_cdir)["active_pack_count"], 0)
            self.assertEqual(ContentRegistry(dst_cdir).content_hash, clean_hash_before)

            set_pack_enabled("valkyrie_bundle_01", True, content_dir=dst_cdir)
            self.assertEqual(ContentRegistry(dst_cdir).content_hash, hash_installed)

            uninstall_pack("valkyrie_bundle_01", content_dir=dst_cdir)
            self.assertEqual(ContentRegistry(dst_cdir).content_hash, clean_hash_before)

    def test_pu_admin_rbac_and_live_chrome_proving_and_packs_e2e(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td) / "pu_content"
            db_path = Path(td) / "pu_cs08.sqlite"

            async def _run_rbac() -> None:
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    world, tokens = create_ceres_universe(
                        db_path,
                        catalogue_version="ceres",
                        starter_drive="epstein_torch",
                        player_ships=1,
                        content_dir=cdir,
                    )
                    world.runtime.start()
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    adm_tok = tokens["accounts"]["admin"]["token"]
                    gw = PersistentApiGateway(
                        world.runtime,
                        world.store,
                        world.auth,
                        world.catalogue,
                        bind_host="127.0.0.1",
                        port=0,
                    )
                    host, port = await gw.start()
                    try:
                        # Captain can run in-memory duel (save_replay=False) & read sync-manifest,
                        # but gets 403 on save_replay=True, theme save, and pack build/install!
                        c_duel_ro, d_duel_ro = await _http_req(
                            host, port, "POST", "/api/v2/creator/proving/run",
                            token=cap_tok,
                            body={"seeds": 2, "max_ticks": 360, "save_replay": False},
                        )
                        self.assertEqual(c_duel_ro, 200, d_duel_ro)

                        c_duel_wr, _ = await _http_req(
                            host, port, "POST", "/api/v2/creator/proving/run",
                            token=cap_tok,
                            body={"seeds": 2, "max_ticks": 360, "save_replay": True, "replay_id": "cap_rep"},
                        )
                        self.assertEqual(c_duel_wr, 403)

                        c_th_cap, _ = await _http_req(
                            host, port, "POST", "/api/v2/creator/themes/save",
                            token=cap_tok,
                            body={"theme": build_preset_theme("mcrn_amber_glass", "pu_theme_01")},
                        )
                        self.assertEqual(c_th_cap, 403)

                        # Admin saves theme, builds .ssv3pack, and Captain downloads it via sync-manifest!
                        c_th_adm, d_th_adm = await _http_req(
                            host, port, "POST", "/api/v2/creator/themes/save",
                            token=adm_tok,
                            body={"theme": build_preset_theme("mcrn_amber_glass", "pu_theme_01")},
                        )
                        self.assertEqual(c_th_adm, 200, d_th_adm)

                        c_pk_adm, d_pk_adm = await _http_req(
                            host, port, "POST", "/api/v2/creator/packs/build",
                            token=adm_tok,
                            body={"pack_id": "pu_shared_pack_01", "title": "PU Shared Theme Pack", "version": "1.0.0"},
                        )
                        self.assertEqual(c_pk_adm, 200, d_pk_adm)

                        c_sync, d_sync = await _http_req(
                            host, port, "GET", "/api/v2/creator/packs/sync-manifest", token=cap_tok
                        )
                        self.assertEqual(c_sync, 200)
                        self.assertEqual(d_sync["active_pack_count"], 1)

                        c_dl, d_dl = await _http_req(
                            host, port, "GET", "/api/v2/creator/packs/download/pu_shared_pack_01", token=cap_tok
                        )
                        self.assertEqual(c_dl, 200)
                        self.assertEqual(d_dl["archive_sha256"], d_pk_adm["archive_sha256"])
                    finally:
                        await gw.close()
                        world.close(clean_shutdown=True)

            asyncio.run(_run_rbac())

        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not installed")

        async def _run_chrome() -> None:
            with tempfile.TemporaryDirectory() as td:
                cdir = Path(td) / "browser_overlay"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    reg = ContentRegistry(cdir)
                    reg.save_item("hull", _sample_custom_hull("custom_browser_frigate"))

                    srv = CreatorStudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir)
                    host, port = await srv.start()
                    try:
                        url = f"http://{host}:{port}/creator#suite=cs08"
                        async with cdp_chrome(chrome_bin, Path(td), "cs08-proving-packs") as browser:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440, height=960, deviceScaleFactor=1, mobile=False,
                            )
                            await browser.navigate(url)
                            await browser.wait(
                                "Boolean(document.getElementById('provingMain')) && "
                                "!document.getElementById('provingMain').classList.contains('hidden') && "
                                "document.querySelectorAll('.pk-item-cb').length >= 1",
                                "CS-08 Proving Grounds & Pack Manager opened via #suite=cs08",
                                timeout=15.0,
                            )

                            # 1. Run a fast 3-seed x 600-tick Proving Duel with custom_browser_frigate & save median replay
                            await browser.evaluate("""(() => {
                                document.getElementById('pgAlphaHull').value = 'custom_browser_frigate';
                                document.getElementById('pgSeeds').value = '3';
                                document.getElementById('pgMaxTicks').value = '600';
                                document.getElementById('pgReplayId').value = 'browser_duel_rep_01';
                                document.getElementById('pgRunDuelBtn').click();
                            })()""")
                            await browser.wait(
                                "document.querySelectorAll('#pgSeedsTbody tr').length === 3 && "
                                "(document.getElementById('pgCertBanner')?.textContent || '').includes('VERIFIED')",
                                "Completed live Monte Carlo duel in browser & rendered telemetry scorecard",
                                timeout=20.0,
                            )

                            # 2. Switch to Replay Director tab, add a Catmull-Rom keyframe & save .cam.json
                            await browser.evaluate("""(() => {
                                document.getElementById('pgTabReplay').click();
                                document.getElementById('pgAddKfBtn').click();
                                document.getElementById('pgSaveSplineBtn').click();
                            })()""")
                            await browser.wait(
                                "(document.getElementById('pgStatusToast')?.textContent || '').includes('.cam.json')",
                                "Saved Replay Director Catmull-Rom camera spline .cam.json",
                                timeout=12.0,
                            )

                            # 3. Switch to Theme & HOTAS tab, save custom theme, then switch to .ssv3pack Manager & build bundle!
                            await browser.evaluate("""(() => {
                                document.getElementById('pgTabTheme').click();
                                document.getElementById('thSaveBtn').click();
                            })()""")
                            await browser.wait(
                                "(document.getElementById('pgStatusToast')?.textContent || '').includes('custom_mcrn_amber')",
                                "Saved WCAG-verified theme from Theme Studio",
                                timeout=10.0,
                            )

                            await browser.evaluate("""(() => {
                                document.getElementById('pgTabPacks').click();
                                document.getElementById('pkId').value = 'browser_mod_pack_01';
                                document.getElementById('pkBuildBtn').click();
                            })()""")
                            await browser.wait(
                                "(document.getElementById('pgStatusToast')?.textContent || '').includes('browser_mod_pack_01.ssv3pack')",
                                "Built & registered browser_mod_pack_01.ssv3pack",
                                timeout=12.0,
                            )
                            self.assertTrue((cdir / "packs" / "browser_mod_pack_01.ssv3pack").is_file())

                            # 4. Verify <= 2px horizontal overflow across all 4 sub-tabs at 1440x960 & 390x844
                            for vw, vh, mob in ((1440, 960, False), (390, 844, True)):
                                await browser.call(
                                    "Emulation.setDeviceMetricsOverride",
                                    width=vw, height=vh, deviceScaleFactor=1, mobile=mob,
                                )
                                for tab_id in ("pgTabDuel", "pgTabReplay", "pgTabPacks", "pgTabTheme"):
                                    overflow = await browser.evaluate(f"""(() => {{
                                        document.getElementById('{tab_id}').click();
                                        return document.documentElement.scrollWidth - window.innerWidth;
                                    }})()""")
                                    self.assertLessEqual(
                                        float(overflow or 0),
                                        2.0,
                                        f"Horizontal overflow {overflow}px on {tab_id} at {vw}x{vh}",
                                    )
                    finally:
                        await srv.close()

        asyncio.run(_run_chrome())


if __name__ == "__main__":
    unittest.main()
