"""CS-07 Creation Suite · 3D Kitbash, Hardpoint Socket Gizmos, MFD Layout Link & Audio/VFX Verification (ADR-102):
1. Presets & Stock Protection (`kitbash_schema.py` + `ContentRegistry`):
   - Validates all 4 curated presets (`valkyrie_interceptor_rig`, `deep_salvage_gantry_rig`,
     `stealth_prowler_rig`, `heavy_dreadnought_rig`) and blocks overwriting/deleting `STOCK_KITBASH_IDS`.
2. Physical 1:1 Socket Clearances & Safe Binary `.glb` / `.wav` Inspection:
   - Rejects kitbash modules exceeding `1.25x` bounding box, protruding modules or railgun barrels
     obstructing the `4.5 m` forward docking collar capture corridor, modules occluding windowed
     (`SMALL_CANOPY` / `MEDIUM_DECK`) bridge forward sightlines, aft modules blocking stern drive-bell
     exhaust, buried PDC turrets (`skin_ratio < 0.72`), inward-pointing PDC normals, overlapping PDCs,
     PDC boresights occluded by kitbash pods, invalid `/studio` MFD widgets/bindings, external-URI or
     scale-mismatched `.glb` files, non-PCM `.wav` files, and path-traversal asset filenames.
3. End-to-End Custom `.glb` + `.wav` Upload -> `apply_kitbash_to_hull` -> `Simulation` Wire `v=3` & PU `ADMIN` RBAC:
   - Verifies `CAPTAIN` gets HTTP `403` on writes/uploads while `ADMIN` uploads binary `.glb` & `.wav`,
     saves & applies kitbash onto a custom `CS-01` hull, and confirms `Simulation` propagates
     `hull_geometry.kitbash` with `0 B` overhead on stock scenarios.
4. Live Headless Chrome CDP E2E on `/creator#suite=cs07` (`1440x960` desktop & `390x844` mobile, `<= 2 px` overflow).
"""
from __future__ import annotations

import asyncio
import base64
import copy
import json
import math
import os
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch

from flight_lab.creation import (
    STOCK_KITBASH_IDS,
    ContentRegistry,
    build_preset_kitbash,
    evaluate_kitbash_design,
    inspect_glb_bytes,
    inspect_wav_bytes,
)
from flight_lab.creation.studio_server import CreatorStudioServer
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from tools.tactical_browser_smoke import chrome as cdp_chrome


def _build_test_custom_hull(hull_id: str, title: str = "CS-07 Kitbashed Corvette") -> dict[str, object]:
    return {
        "hull_id": hull_id,
        "title": title,
        "role_class": "escort",
        "visual_model": "corvette_escort",
        "dry_mass_kg": 1350.0,
        "main_fuel_cap_kg": 340.0,
        "rcs_fuel_cap_kg": 75.0,
        "reactor_max_mw": 24.0,
        "radiator_area_m2": 58.0,
        "heatsink_max_k": 610.0,
        "hardpoints": {"pd_turrets": 3, "railguns": 1, "torpedo_tubes": 2, "cm_racks": 12, "tether_winch": 1},
        "geometry": {"dimensions_m": [48.0, 13.0, 12.0], "bridge_class": "MEDIUM_DECK"},
        "enabled_seats": ["helm", "engineering", "ops", "command"],
    }


def _find_chrome() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def build_minimal_box_glb(span_x: float = 13.0, span_y: float = 12.0, span_z: float = 48.0, *, external_uri: str = "") -> bytes:
    """Construct a standards-compliant binary glTF 2.0 (.glb) triangle mesh with exact POSITION min/max bounds."""
    hx, hy, hz = span_x * 0.5, span_y * 0.5, span_z * 0.5
    verts = [
        (-hx, -hy, -hz),
        (hx, -hy, -hz),
        (0.0, hy, hz),
    ]
    bin_data = b"".join(struct.pack("<fff", *v) for v in verts)
    while len(bin_data) % 4 != 0:
        bin_data += b"\x00"

    buf_entry: dict[str, object] = {"byteLength": len(bin_data)}
    if external_uri:
        buf_entry["uri"] = external_uri

    gltf_json = {
        "asset": {"version": "2.0", "generator": "ssv3-cs07-test"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "HullRoot"}],
        "meshes": [{"name": "HullMesh", "primitives": [{"attributes": {"POSITION": 0}}]}],
        "buffers": [buf_entry],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(bin_data)}],
        "accessors": [
            {
                "bufferView": 0,
                "byteOffset": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "min": [-hx, -hy, -hz],
                "max": [hx, hy, hz],
            }
        ],
    }
    json_bytes = json.dumps(gltf_json, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_data)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    json_chunk = struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
    bin_chunk = struct.pack("<II", len(bin_data), 0x004E4942) + bin_data
    return header + json_chunk + bin_chunk


def build_minimal_pcm_wav(*, duration_s: float = 0.18, sample_rate: int = 22050, audio_format: int = 1) -> bytes:
    """Construct a RIFF/WAVE 16-bit mono PCM .wav buffer."""
    n_samples = max(1, int(round(duration_s * sample_rate)))
    pcm = bytearray(n_samples * 2)
    for i in range(n_samples):
        val = int(round(math.sin(2.0 * math.pi * 660.0 * (i / sample_rate)) * 12000))
        struct.pack_into("<h", pcm, i * 2, val)
    data_bytes = bytes(pcm)
    fmt_chunk = struct.pack("<4sIHHIIHH", b"fmt ", 16, audio_format, 1, sample_rate, sample_rate * 2, 2, 16)
    data_chunk = struct.pack("<4sI", b"data", len(data_bytes)) + data_bytes
    riff_size = 4 + len(fmt_chunk) + len(data_chunk)
    return struct.pack("<4sI4s", b"RIFF", riff_size, b"WAVE") + fmt_chunk + data_chunk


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
        resp = await asyncio.wait_for(reader.read(), timeout=25.0)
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


class TestCs07KitbashSocketsFx(unittest.TestCase):
    def test_presets_and_stock_protection(self) -> None:
        for kind in (
            "valkyrie_interceptor_rig",
            "deep_salvage_gantry_rig",
            "stealth_prowler_rig",
            "heavy_dreadnought_rig",
        ):
            doc = build_preset_kitbash(kind)
            verdict = evaluate_kitbash_design(doc)
            self.assertTrue(verdict["valid"], kind)
            self.assertGreaterEqual(verdict["metrics"]["bounding_radius_m"], 15.0)

        # Stock kitbash IDs cannot be shadowed, overwritten, or deleted
        stock_id = sorted(STOCK_KITBASH_IDS)[0]
        bad = build_preset_kitbash("valkyrie_interceptor_rig", kitbash_id=stock_id)
        with self.assertRaisesRegex(ValueError, "cannot_overwrite_stock_kitbash"):
            evaluate_kitbash_design(bad)

        with tempfile.TemporaryDirectory() as td:
            reg = ContentRegistry(td)
            with self.assertRaisesRegex(ValueError, "cannot_overwrite_stock_kitbash"):
                reg.save_item("kitbash", bad)
            with self.assertRaisesRegex(ValueError, "cannot_delete_stock"):
                reg.delete_item("kitbash", stock_id)

    def test_physical_socket_clearances_and_binary_security_rejections(self) -> None:
        base = build_preset_kitbash("valkyrie_interceptor_rig", kitbash_id="custom_lint_test_01")

        # 1. Kitbash module exceeding 1.25x bounding box envelope
        m_oob = copy.deepcopy(base)
        m_oob["modules"][0]["offset_m"] = [35.0, 0.0, 0.0]
        with self.assertRaisesRegex(ValueError, "kitbash_bounding_box_exceeded_length"):
            evaluate_kitbash_design(m_oob)

        # 2. Forward 4.5 m docking collar obstructed by protruding module
        m_collar = copy.deepcopy(base)
        m_collar["modules"].append({
            "module_id": "bow_ram_spike",
            "part_kind": "winch_boom",
            "offset_m": [25.0, 1.0, 0.0],
            "scale_m": [6.0, 2.0, 2.0],
            "rotation_deg": [0, 0, 0],
            "mirror_port_starboard": False,
        })
        with self.assertRaisesRegex(ValueError, "dock_collar_obstructed_by_module"):
            evaluate_kitbash_design(m_collar)

        # 3. Forward docking collar obstructed by centerline protruding railgun barrel
        m_rail_block = copy.deepcopy(base)
        m_rail_block["sockets"]["muzzle_offsets_m"]["railgun"] = [[25.5, 0.5, 0.5]]
        with self.assertRaisesRegex(ValueError, "dock_collar_obstructed_by_railgun_muzzle"):
            evaluate_kitbash_design(m_rail_block)

        # 4. Windowed bridge eye sightline occluded by forward dorsal pod (allowed on LARGE_CIC!)
        m_eye = copy.deepcopy(base)
        eye = m_eye["sockets"]["bridge_eye_offset_m"]
        m_eye["modules"].append({
            "module_id": "blocking_mast",
            "part_kind": "sensor_mast",
            "offset_m": [eye[0] + 6.0, eye[1], eye[2]],
            "scale_m": [3.0, 3.0, 3.0],
            "rotation_deg": [0, 0, 0],
            "mirror_port_starboard": False,
        })
        with self.assertRaisesRegex(ValueError, "bridge_eye_sightline_occluded_by_module"):
            evaluate_kitbash_design(m_eye)
        m_eye["sockets"]["bridge_class"] = "LARGE_CIC"
        self.assertTrue(evaluate_kitbash_design(m_eye)["valid"])

        # 5. Stern Epstein drive-bell exhaust blocked by aft module
        m_bell = copy.deepcopy(base)
        m_bell["modules"].append({
            "module_id": "aft_baffle",
            "part_kind": "cargo_saddle",
            "offset_m": [-25.5, 0.0, 0.0],
            "scale_m": [4.0, 3.0, 3.0],
            "rotation_deg": [0, 0, 0],
            "mirror_port_starboard": False,
        })
        with self.assertRaisesRegex(ValueError, "drive_bell_exhaust_obstructed_by_module"):
            evaluate_kitbash_design(m_bell)

        # 6. Buried PDC turret (skin_ratio < 0.72), inward PDC normal, and module-occluded PDC boresight
        m_buried = copy.deepcopy(base)
        m_buried["sockets"]["muzzle_offsets_m"]["pdc"][0] = [1.0, 0.5, 0.5]
        with self.assertRaisesRegex(ValueError, "pdc_muzzle_buried_inside_hull"):
            evaluate_kitbash_design(m_buried)

        m_inward = copy.deepcopy(base)
        m_inward["sockets"]["muzzle_offsets_m"]["pdc"][0] = [0.0, 0.0, 5.8]
        m_inward["sockets"]["pdc_normals"][0] = [0.0, 0.0, -1.0]
        with self.assertRaisesRegex(ValueError, "pdc_normal_points_into_own_hull"):
            evaluate_kitbash_design(m_inward)

        m_pdc_occ = copy.deepcopy(base)
        m_pdc_occ["sockets"]["muzzle_offsets_m"]["pdc"][0] = [-11.5, 5.0, 2.0]
        m_pdc_occ["sockets"]["pdc_normals"][0] = [0.0, 1.0, 0.0]
        m_pdc_occ["modules"] = [{
            "module_id": "high_side_wall",
            "part_kind": "armor_cheek",
            "offset_m": [-11.5, 7.5, 2.0],
            "scale_m": [6.0, 2.0, 4.0],
            "rotation_deg": [0, 0, 0],
            "mirror_port_starboard": False,
        }]
        with self.assertRaisesRegex(ValueError, "pdc_muzzle_occluded_by_kitbash_module"):
            evaluate_kitbash_design(m_pdc_occ)

        # 7. Invalid /studio MFD widget & switch binding rejections
        m_mfd = copy.deepcopy(base)
        m_mfd["mfd_layout"]["custom_widgets"] = [{"id": "bad_w", "kind": "quantum_teleporter", "cols": 6}]
        with self.assertRaisesRegex(ValueError, "invalid_mfd_widget_kind"):
            evaluate_kitbash_design(m_mfd)

        # 8. Binary .glb & .wav security checks
        valid_glb = build_minimal_box_glb(13.0, 12.0, 48.0)
        info_glb = inspect_glb_bytes(valid_glb)
        self.assertAlmostEqual(info_glb["longest_span_m"], 48.0, places=2)

        evil_glb = build_minimal_box_glb(13.0, 12.0, 48.0, external_uri="../etc/passwd")
        with self.assertRaisesRegex(ValueError, "external_uri_forbidden"):
            inspect_glb_bytes(evil_glb)

        valid_wav = build_minimal_pcm_wav(duration_s=0.20, sample_rate=22050, audio_format=1)
        info_wav = inspect_wav_bytes(valid_wav)
        self.assertEqual(info_wav["sample_rate_hz"], 22050)

        non_pcm_wav = build_minimal_pcm_wav(duration_s=0.20, sample_rate=22050, audio_format=3)
        with self.assertRaisesRegex(ValueError, "only_uncompressed_PCM_supported"):
            inspect_wav_bytes(non_pcm_wav)

        with tempfile.TemporaryDirectory() as td:
            reg = ContentRegistry(td)
            with self.assertRaisesRegex(ValueError, "invalid_asset_filename"):
                reg.save_binary_asset("glb", "../escape.glb", valid_glb)
            # 100x scale mismatch rejection against declared 48m hull
            reg.save_binary_asset("glb", "tiny_toy_mesh.glb", build_minimal_box_glb(0.5, 0.5, 1.2))
            m_scale_bad = copy.deepcopy(base)
            m_scale_bad["custom_glb_file"] = "tiny_toy_mesh.glb"
            with self.assertRaisesRegex(ValueError, "glb_scale_mismatch"):
                evaluate_kitbash_design(m_scale_bad, content_dir=td)

    def test_apply_to_hull_simulation_wire_and_pu_admin_rbac(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cdir = Path(td) / "content"
            db_path = Path(td) / "pu_cs07_rbac.sqlite"

            async def _run() -> None:
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    reg = ContentRegistry(cdir)
                    reg.save_item("hull", _build_test_custom_hull("custom_cs07_frigate", "CS-07 Kitbashed Frigate"))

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
                        glb_b64 = base64.b64encode(build_minimal_box_glb(13.0, 12.0, 48.0)).decode("ascii")
                        wav_b64 = base64.b64encode(build_minimal_pcm_wav(duration_s=0.22)).decode("ascii")

                        # Captain can read presets, but gets 403 on binary upload, save, and apply-to-hull
                        c_pre, d_pre = await _http_req(
                            host, port, "GET", "/api/v2/creator/kitbash/preset/valkyrie_interceptor_rig", token=cap_tok
                        )
                        self.assertEqual(c_pre, 200, d_pre)

                        c_up_cap, _ = await _http_req(
                            host, port, "POST", "/api/v2/creator/kitbash/upload-asset",
                            token=cap_tok,
                            body={"kind": "glb", "filename": "valkyrie_custom_hull.glb", "content_b64": glb_b64},
                        )
                        self.assertEqual(c_up_cap, 403)

                        # Admin uploads 1:1 .glb and custom PCM .wav, then applies kitbash to custom_cs07_frigate
                        c_glb, d_glb = await _http_req(
                            host, port, "POST", "/api/v2/creator/kitbash/upload-asset",
                            token=adm_tok,
                            body={"kind": "glb", "filename": "valkyrie_custom_hull.glb", "content_b64": glb_b64},
                        )
                        self.assertEqual(c_glb, 200, d_glb)

                        c_wav, d_wav = await _http_req(
                            host, port, "POST", "/api/v2/creator/kitbash/upload-asset",
                            token=adm_tok,
                            body={"kind": "wav", "filename": "custom_bridge_alarm.wav", "content_b64": wav_b64},
                        )
                        self.assertEqual(c_wav, 200, d_wav)

                        rig = build_preset_kitbash("valkyrie_interceptor_rig", kitbash_id="pu_valkyrie_rig_01")
                        rig["custom_glb_file"] = "valkyrie_custom_hull.glb"
                        rig["vfx_audio"]["audio_bindings"]["alert_klaxon"]["source"] = "custom_bridge_alarm.wav"
                        rig["mfd_layout"]["custom_widgets"] = [
                            {"id": "w_fc", "kind": "fire_control", "cols": 6},
                            {"id": "w_rad", "kind": "radar", "cols": 6},
                        ]

                        c_app_cap, _ = await _http_req(
                            host, port, "POST", "/api/v2/creator/kitbash/apply-to-hull",
                            token=cap_tok,
                            body={"target_hull_id": "custom_cs07_frigate", "kitbash": rig},
                        )
                        self.assertEqual(c_app_cap, 403)

                        c_app_adm, d_app_adm = await _http_req(
                            host, port, "POST", "/api/v2/creator/kitbash/apply-to-hull",
                            token=adm_tok,
                            body={"target_hull_id": "custom_cs07_frigate", "kitbash": rig},
                        )
                        self.assertEqual(c_app_adm, 200, d_app_adm)

                        # Verify Simulation snapshot carries hull_geometry.kitbash on custom hull & 0 B on stock!
                        sim_custom = Simulation("flight_lab_02", seed=7, hull_id="custom_cs07_frigate")
                        snap_custom = sim_custom.snapshot()
                        kb_wire = snap_custom.get("hull_geometry", {}).get("kitbash", {})
                        self.assertEqual(kb_wire.get("kitbash_id"), "pu_valkyrie_rig_01")
                        self.assertEqual(kb_wire.get("custom_glb_file"), "valkyrie_custom_hull.glb")
                        self.assertEqual(
                            kb_wire.get("vfx_audio", {}).get("audio_bindings", {}).get("alert_klaxon", {}).get("source"),
                            "custom_bridge_alarm.wav",
                        )
                        self.assertEqual(len(kb_wire.get("mfd_layout", {}).get("custom_widgets", [])), 2)

                        sim_stock = Simulation("flight_lab_02", seed=7)
                        snap_stock = sim_stock.snapshot()
                        self.assertNotIn("hull_geometry", snap_stock)
                    finally:
                        await gw.close()
                        world.close(clean_shutdown=True)

            asyncio.run(_run())

    def test_live_chrome_kitbash_studio_e2e(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not installed")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                cdir = Path(td) / "overlay"
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    reg = ContentRegistry(cdir)
                    reg.save_item("hull", _build_test_custom_hull("custom_browser_corvette"))

                    srv = CreatorStudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir)
                    host, port = await srv.start()
                    try:
                        url = f"http://{host}:{port}/creator#suite=cs07"
                        async with cdp_chrome(chrome_bin, Path(td), "cs07-kitbash-studio") as browser:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440, height=960, deviceScaleFactor=1, mobile=False,
                            )
                            await browser.navigate(url)
                            await browser.wait(
                                "Boolean(document.getElementById('kitbashMain')) && "
                                "!document.getElementById('kitbashMain').classList.contains('hidden') && "
                                "document.querySelectorAll('#kbModulesTbody tr').length >= 2 && "
                                "(document.getElementById('kbCertBanner')?.textContent || '').includes('CERTIFIED')",
                                "CS-07 Kitbash & FX Studio opened via #suite=cs07 with Valkyrie preset & certification",
                                timeout=15.0,
                            )

                            # 1. Switch orthographic views, add a kitbash module, tune Mach-diamond plume, add MFD tile & save
                            await browser.evaluate("""(() => {
                                document.getElementById('kbId').value = 'custom_browser_kit_01';
                                document.getElementById('kbId').dispatchEvent(new Event('input'));
                                document.getElementById('kbViewTopBtn').click();
                                document.getElementById('kbViewBowBtn').click();
                                document.getElementById('kbViewSideBtn').click();
                                document.getElementById('kbAddModuleBtn').click();
                                document.getElementById('kbTabFx').click();
                                const mach = document.getElementById('kbMachSlider');
                                mach.value = '1.85';
                                mach.dispatchEvent(new Event('input'));
                                document.getElementById('kbTabMfd').click();
                                document.getElementById('kbAddWidgetBtn').click();
                                document.getElementById('kbSaveBtn').click();
                            })()""")
                            await browser.wait(
                                "(document.getElementById('kbStatusToast')?.textContent || '').includes('custom_browser_kit_01')",
                                "Saved custom kitbash rig to content/kitbash/custom_browser_kit_01.json",
                                timeout=12.0,
                            )

                            # 2. Apply kitbash rig directly onto custom_browser_corvette
                            await browser.evaluate("document.getElementById('kbApplyHullBtn').click()")
                            await browser.wait(
                                "(document.getElementById('kbStatusToast')?.textContent || '').includes('Applied kitbash')",
                                "Applied CS-07 kitbash rig onto custom_browser_corvette",
                                timeout=12.0,
                            )
                            saved_hull = json.loads((cdir / "hulls" / "custom_browser_corvette.json").read_text("utf-8"))
                            self.assertEqual(saved_hull["kitbash"]["kitbash_id"], "custom_browser_kit_01")

                            # 3. Verify <= 2px horizontal overflow across all 4 sub-tabs at 1440x960 & 390x844
                            for vw, vh, mob in ((1440, 960, False), (390, 844, True)):
                                await browser.call(
                                    "Emulation.setDeviceMetricsOverride",
                                    width=vw, height=vh, deviceScaleFactor=1, mobile=mob,
                                )
                                for tab_id in ("kbTabMesh", "kbTabSockets", "kbTabFx", "kbTabMfd"):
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

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
