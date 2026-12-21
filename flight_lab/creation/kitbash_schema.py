"""3D Kitbash, Hardpoint Socket Gizmos, MFD Layout Link & Audio/VFX Tweaker Schema & Linter (CS-07 · ADR-102).

Validates declarative kitbash & visual/audio/socket rigs (`content/kitbash/<kitbash_id>.json`)
plus safe binary `.glb` (`content/assets/models/*.glb`) and `.wav` (`content/assets/audio/*.wav`)
imports, enforcing:
1. 1:1 meter-scale bounding box agreement (`dimensions_m`, kitbash sub-modules bounded within `1.25x` envelope,
   and binary glTF 2.0 `POSITION` accessor bounds inspection with external-URI traversal lockout).
2. Unobstructed forward docking collar clearance (`dock_collar_offset_m[0] >= 0.42 * L`, free of protruding
   kitbash modules or railgun barrels inside the 4.5 m forward capture corridor).
3. Bridge canopy sightline & stern drive-bell exhaust cone clearance.
4. PDC muzzle exterior skin clearance (preventing buried/self-occluded turrets, inward-pointing normals,
   or module boresight occlusion) + 4*pi steradian PDC sky coverage computation.
5. Linked `/studio` Custom MFD Wallboard preset & widget grid validation.
6. Volumetric Epstein/Fusion drive-plume RGB & Mach-diamond shader parameters, weapon tracer colors,
   and RIFF/WAVE PCM `.wav` or procedural synth bridge alert audio bindings.
"""
from __future__ import annotations

import copy
import json
import math
import re
import struct
from pathlib import Path
from typing import Any

from ..hulls.schema import VALID_BRIDGE_CLASSES
from ..motion import dot, norm, normalize, sub
from .shipyard_validator import STOCK_VISUAL_MODELS
from .weapons_schema import compute_pdc_sphere_coverage_pct, default_turret_normals, validate_identifier

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
ASSET_FILENAME_RE = re.compile(r"^[a-z][a-z0-9_]{2,47}\.(glb|wav)$")
SYNTH_CUE_RE = re.compile(r"^synth:(\d{2,4})(?::(\d{2,4}))?:(\d{2,4})$")

MAX_GLB_BYTES = 16 * 1024 * 1024  # 16 MiB per custom .glb
MAX_WAV_BYTES = 2 * 1024 * 1024   # 2 MiB per custom alert .wav
MAX_KITBASH_MODULES = 12

STOCK_KITBASH_IDS = frozenset({
    "stock_corvette_rig",
    "stock_bastion_rig",
    "stock_courier_rig",
    "stock_kestrel_rig",
    "stock_morrigan_rig",
    "stock_tug_rig",
})

VALID_MODULE_KINDS = frozenset({
    "nacelle_pod",
    "dorsal_spine",
    "sensor_mast",
    "armor_cheek",
    "radiator_wing",
    "cargo_saddle",
    "torpedo_blister",
    "winch_boom",
})

VALID_STUDIO_PRESETS = frozenset({
    "valkyrie_combat_wall",
    "combat_wall",
    "cic_command_wall",
    "eng_tablet",
    "streamer_strip",
})

VALID_STUDIO_WIDGET_KINDS = frozenset({
    "navball",
    "braking",
    "gauges",
    "decks",
    "radar",
    "fire_control",
    "bridge",
    "pins",
    "miniterm",
    "annunciator",
    "ticker",
    "switches",
})

VALID_STUDIO_SWITCH_BINDINGS = frozenset({
    "cut",
    "designate",
    "salvo_2",
    "pdc_burst",
    "pdc_both",
    "ping",
    "juice",
    "rad_ret",
    "rad_ext",
    "cond_red",
    "vent_all",
    "chaff",
    "shutter_toggle",
    "wall_aft",
    "wall_fwd",
    "pin_beacon",
})

STOCK_AUDIO_FILES = frozenset({
    "alert_klaxon.wav",
    "epstein_hum.wav",
    "heartbeat_g.wav",
    "hull_impact.wav",
    "pdc_burst.wav",
    "railgun_thump.wav",
    "rcs_hiss.wav",
    "suit_breath.wav",
    "torp_launch.wav",
})

VALID_AUDIO_SLOTS = (
    "alert_klaxon",
    "railgun_fired",
    "pdc_strafe",
    "torpedo_launched",
    "epstein_hum",
)

DEFAULT_AUDIO_BINDINGS: dict[str, dict[str, Any]] = {
    "alert_klaxon": {"source": "alert_klaxon.wav", "pitch_scale": 1.0, "gain_db": 0.0},
    "railgun_fired": {"source": "railgun_thump.wav", "pitch_scale": 1.0, "gain_db": 0.0},
    "pdc_strafe": {"source": "pdc_burst.wav", "pitch_scale": 1.0, "gain_db": 0.0},
    "torpedo_launched": {"source": "torp_launch.wav", "pitch_scale": 1.0, "gain_db": 0.0},
    "epstein_hum": {"source": "epstein_hum.wav", "pitch_scale": 1.0, "gain_db": 0.0},
}


def _finite(val: Any) -> bool:
    return type(val) in (int, float) and math.isfinite(float(val))


def _bound(val: Any, lo: float, hi: float, label: str) -> float:
    if not _finite(val):
        raise ValueError(f"invalid_number:{label}")
    f = float(val)
    if f < lo or f > hi:
        raise ValueError(f"out_of_bounds:{label}:{f}_not_in_[{lo},{hi}]")
    return f


def _vec3(val: Any, label: str, lo: float = -500.0, hi: float = 500.0) -> list[float]:
    if not isinstance(val, (list, tuple)) or len(val) != 3:
        raise ValueError(f"invalid_vec3:{label}")
    return [round(_bound(val[i], lo, hi, f"{label}[{i}]"), 3) for i in range(3)]


def _hex_color(val: Any, label: str, default: str = "#7ce8ff") -> str:
    s = str(val if val is not None else default).strip()
    if not HEX_COLOR_RE.match(s):
        raise ValueError(f"invalid_hex_color:{label}:{s!r}_expected_#RRGGBB")
    return s.lower()


def hex_to_rgb_unit(hex_str: str) -> list[float]:
    h = _hex_color(hex_str, "color")
    return [
        round(int(h[1:3], 16) / 255.0, 4),
        round(int(h[3:5], 16) / 255.0, 4),
        round(int(h[5:7], 16) / 255.0, 4),
    ]


# --- Safe Binary Asset Validators (.glb & .wav) ---


def validate_asset_filename(filename: Any, expected_ext: str) -> str:
    s = str(filename or "").strip().lower()
    if "/" in s or "\\" in s or ".." in s or not ASSET_FILENAME_RE.match(s):
        raise ValueError(f"invalid_asset_filename:{filename!r}_must_match_[a-z][a-z0-9_]{{2,47}}.{expected_ext}")
    if not s.endswith(f".{expected_ext}"):
        raise ValueError(f"unexpected_asset_extension:{s}_expected_.{expected_ext}")
    return s


def inspect_glb_bytes(raw: bytes) -> dict[str, Any]:
    """Validate binary glTF 2.0 (.glb) structure, reject external URIs, and measure 1:1 bounds."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < 20:
        raise ValueError("invalid_glb:too_small")
    if len(raw) > MAX_GLB_BYTES:
        raise ValueError(f"invalid_glb:exceeds_max_bytes_{MAX_GLB_BYTES}")
    magic, version, total_len = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67:  # b"glTF"
        raise ValueError("invalid_glb:bad_magic_header")
    if version != 2:
        raise ValueError(f"invalid_glb:unsupported_gltf_version_{version}")
    if total_len != len(raw):
        raise ValueError(f"invalid_glb:length_mismatch_header_{total_len}_vs_{len(raw)}")

    chunk0_len, chunk0_type = struct.unpack_from("<II", raw, 12)
    if chunk0_type != 0x4E4F534A:  # b"JSON"
        raise ValueError("invalid_glb:first_chunk_must_be_JSON")
    if 20 + chunk0_len > len(raw):
        raise ValueError("invalid_glb:truncated_json_chunk")

    try:
        gltf = json.loads(bytes(raw[20 : 20 + chunk0_len]).decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"invalid_glb:malformed_json_chunk:{exc}") from exc
    if not isinstance(gltf, dict):
        raise ValueError("invalid_glb:json_root_must_be_object")

    # Security gate: forbid external buffer/image URIs (only embedded binary buffer or data: allowed)
    for section in ("buffers", "images"):
        items = gltf.get(section)
        if isinstance(items, list):
            for idx, it in enumerate(items):
                if isinstance(it, dict) and "uri" in it:
                    uri = str(it["uri"]).strip()
                    if not uri.startswith("data:"):
                        raise ValueError(f"invalid_glb:external_uri_forbidden_in_{section}[{idx}]")

    meshes = gltf.get("meshes")
    if not isinstance(meshes, list) or len(meshes) == 0:
        raise ValueError("invalid_glb:requires_at_least_one_mesh")

    accessors = gltf.get("accessors") if isinstance(gltf.get("accessors"), list) else []
    mins = [math.inf, math.inf, math.inf]
    maxs = [-math.inf, -math.inf, -math.inf]
    found_bounds = False
    for m in meshes:
        if not isinstance(m, dict):
            continue
        for prim in m.get("primitives") or ():
            if not isinstance(prim, dict):
                continue
            attrs = prim.get("attributes") or {}
            pos_idx = attrs.get("POSITION")
            if isinstance(pos_idx, int) and 0 <= pos_idx < len(accessors):
                acc = accessors[pos_idx]
                if isinstance(acc, dict) and isinstance(acc.get("min"), list) and isinstance(acc.get("max"), list):
                    if len(acc["min"]) == 3 and len(acc["max"]) == 3:
                        for ax in range(3):
                            v_min = float(acc["min"][ax])
                            v_max = float(acc["max"][ax])
                            if not (math.isfinite(v_min) and math.isfinite(v_max)):
                                raise ValueError("invalid_glb:non_finite_accessor_bounds")
                            mins[ax] = min(mins[ax], v_min)
                            maxs[ax] = max(maxs[ax], v_max)
                        found_bounds = True

    if not found_bounds:
        raise ValueError("invalid_glb:missing_POSITION_accessor_min_max_bounds")

    size_xyz = [round(maxs[i] - mins[i], 4) for i in range(3)]
    longest_m = max(size_xyz)
    if longest_m <= 0.05 or longest_m > 2_000.0:
        raise ValueError(f"invalid_glb:degenerate_or_extreme_mesh_span_{longest_m:.3f}m")

    return {
        "valid": True,
        "byte_size": len(raw),
        "mesh_count": len(meshes),
        "aabb_min": [round(x, 4) for x in mins],
        "aabb_max": [round(x, 4) for x in maxs],
        "aabb_size_m": size_xyz,
        "longest_span_m": round(longest_m, 4),
    }


def inspect_wav_bytes(raw: bytes) -> dict[str, Any]:
    """Validate uncompressed RIFF/WAVE PCM (.wav) audio asset."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < 44:
        raise ValueError("invalid_wav:too_small")
    if len(raw) > MAX_WAV_BYTES:
        raise ValueError(f"invalid_wav:exceeds_max_bytes_{MAX_WAV_BYTES}")
    if bytes(raw[0:4]) != b"RIFF" or bytes(raw[8:12]) != b"WAVE":
        raise ValueError("invalid_wav:missing_RIFF_WAVE_header")

    pos = 12
    fmt_info: tuple[int, int, int, int] | None = None
    data_bytes = 0
    while pos + 8 <= len(raw):
        cid = bytes(raw[pos : pos + 4])
        clen = struct.unpack_from("<I", raw, pos + 4)[0]
        cstart = pos + 8
        cend = cstart + clen
        if cend > len(raw):
            raise ValueError("invalid_wav:truncated_chunk")
        if cid == b"fmt ":
            if clen < 16:
                raise ValueError("invalid_wav:fmt_chunk_too_short")
            audio_fmt, channels, sample_rate, _byte_rate, _block_align, bits_per_sample = struct.unpack_from(
                "<HHIIHH", raw, cstart
            )
            if audio_fmt != 1:
                raise ValueError(f"invalid_wav:only_uncompressed_PCM_supported_got_format_{audio_fmt}")
            if channels not in (1, 2):
                raise ValueError(f"invalid_wav:channels_{channels}_not_in_1..2")
            if not (8000 <= sample_rate <= 96000):
                raise ValueError(f"invalid_wav:sample_rate_{sample_rate}_not_in_8000..96000")
            if bits_per_sample not in (8, 16):
                raise ValueError(f"invalid_wav:bits_per_sample_{bits_per_sample}_not_in_(8,16)")
            fmt_info = (audio_fmt, channels, sample_rate, bits_per_sample)
        elif cid == b"data":
            data_bytes = clen
        pos = cend + (clen % 2)

    if fmt_info is None or data_bytes <= 0:
        raise ValueError("invalid_wav:missing_fmt_or_data_chunk")
    _, channels, sample_rate, bits = fmt_info
    bytes_per_sample = channels * (bits // 8)
    duration_s = data_bytes / max(1, sample_rate * bytes_per_sample)
    if not (0.03 <= duration_s <= 15.0):
        raise ValueError(f"invalid_wav:duration_{duration_s:.3f}s_not_in_[0.03,15.0]")

    return {
        "valid": True,
        "byte_size": len(raw),
        "channels": channels,
        "sample_rate_hz": sample_rate,
        "bits_per_sample": bits,
        "duration_s": round(duration_s, 3),
    }


# --- Geometry & Clearance Helpers ---


def _expanded_module_boxes(modules: list[dict[str, Any]]) -> list[tuple[str, tuple[float, float, float], tuple[float, float, float]]]:
    """Return list of (module_id, center_xyz, half_extents_xyz) in Sim ship frame (+X fwd, +Y port, +Z up)."""
    boxes: list[tuple[str, tuple[float, float, float], tuple[float, float, float]]] = []
    for mod in modules:
        mid = str(mod["module_id"])
        ox, oy, oz = mod["offset_m"]
        sx, sy, sz = mod["scale_m"]
        hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
        boxes.append((mid, (ox, oy, oz), (hx, hy, hz)))
        if mod.get("mirror_port_starboard") and abs(oy) > 0.25:
            boxes.append((f"{mid}_mirror", (ox, -oy, oz), (hx, hy, hz)))
    return boxes


def _ray_hits_aabb(
    origin: tuple[float, float, float],
    direction: tuple[float, float, float],
    box_center: tuple[float, float, float],
    box_half: tuple[float, float, float],
    max_t: float = 200.0,
) -> bool:
    tmin = 0.15  # Ignore tiny surface contact at mount root
    tmax = max_t
    for ax in range(3):
        bmin = box_center[ax] - box_half[ax]
        bmax = box_center[ax] + box_half[ax]
        d = direction[ax]
        o = origin[ax]
        if abs(d) < 1e-8:
            if o < bmin or o > bmax:
                return False
        else:
            t1 = (bmin - o) / d
            t2 = (bmax - o) / d
            if t1 > t2:
                t1, t2 = t2, t1
            tmin = max(tmin, t1)
            tmax = min(tmax, t2)
            if tmin > tmax:
                return False
    return tmin <= tmax


# --- Curated Presets ---


def default_sockets_for_dimensions(
    length_m: float,
    beam_m: float,
    height_m: float,
    *,
    bridge_class: str = "MEDIUM_DECK",
    railguns: int = 1,
    pd_turrets: int = 2,
) -> dict[str, Any]:
    L = float(length_m)
    W = float(beam_m)
    H = float(height_m)
    rg_n = max(0, min(4, int(railguns)))
    pd_n = max(0, min(8, int(pd_turrets)))

    rail_pts: list[list[float]] = []
    if rg_n == 1:
        rail_pts = [[round(L * 0.47, 2), 0.0, round(-H * 0.12, 2)]]
    elif rg_n > 1:
        for i in range(rg_n):
            y_off = (i - (rg_n - 1) * 0.5) * min(2.6, max(1.0, W * 0.16))
            rail_pts.append([round(L * 0.47, 2), round(y_off, 2), round(-H * 0.12, 2)])

    normals = default_turret_normals(max(1, pd_n)) if pd_n > 0 else []
    pdc_pts: list[list[float]] = []
    pdc_norms: list[list[float]] = []
    for i in range(pd_n):
        nx, ny, nz = normals[i]
        # Place cleanly on exterior dorsal/ventral/cheek hull skin so skin_ratio >= 0.85
        px = round(L * (0.20 if i % 2 == 0 else -0.18), 2)
        py = round(ny * W * 0.52, 2)
        pz = round((nz if abs(nz) >= 0.25 else (0.55 if i % 2 == 0 else -0.55)) * H * 0.52, 2)
        if abs(py) < W * 0.38 and abs(pz) < H * 0.38:
            pz = round((1.0 if nz >= 0 else -1.0) * H * 0.50, 2)
        out_n = normalize((nx * 0.25, py / max(1.0, W * 0.5), pz / max(1.0, H * 0.5)), fallback=(0.0, 0.0, 1.0))
        pdc_pts.append([px, py, pz])
        pdc_norms.append([round(out_n[0], 4), round(out_n[1], 4), round(out_n[2], 4)])

    return {
        "dimensions_m": [round(L, 2), round(W, 2), round(H, 2)],
        "bounding_radius_m": round(0.5 * math.hypot(L, max(W, H)), 2),
        "bridge_class": bridge_class if bridge_class in VALID_BRIDGE_CLASSES else "MEDIUM_DECK",
        "bridge_eye_offset_m": [round(L * 0.22, 2), 0.0, round(H * 0.44, 2)],
        "dock_collar_offset_m": [round(L * 0.50, 2), 0.0, 0.0],
        "drive_bell_offset_m": [round(-L * 0.50, 2), 0.0, 0.0],
        "tether_hardpoint_m": [round(L * 0.44, 2), 0.0, round(-H * 0.22, 2)],
        "muzzle_offsets_m": {
            "railgun": rail_pts,
            "pdc": pdc_pts,
        },
        "pdc_normals": pdc_norms,
        "pdc_arc_cos_limit": -0.15,
    }


def build_preset_kitbash(kind: str, kitbash_id: str | None = None) -> dict[str, Any]:
    """Return one of 4 curated CS-07 Kitbash, Hardpoint Socket & FX presets."""
    k = str(kind or "valkyrie_interceptor_rig").strip().lower()
    if k == "valkyrie_interceptor_rig":
        cid = kitbash_id or "custom_valkyrie_kit_01"
        return {
            "kitbash_id": cid,
            "title": "Valkyrie Strike Corvette Kitbash",
            "description": "Twin-nacelle fast escort kitbash with sapphire-violet Cherenkov Epstein plume and Valkyrie Combat Wall MFD.",
            "target_hull_id": "",
            "base_visual_model": "corvette_escort",
            "custom_glb_file": "",
            "modules": [
                {
                    "module_id": "nacelle_drive_pods",
                    "part_kind": "nacelle_pod",
                    "offset_m": [-11.5, 5.4, 0.4],
                    "scale_m": [14.0, 2.4, 2.6],
                    "rotation_deg": [0.0, 0.0, 0.0],
                    "mirror_port_starboard": True,
                },
                {
                    "module_id": "dorsal_sensor_fin",
                    "part_kind": "sensor_mast",
                    "offset_m": [-2.0, 0.0, 6.4],
                    "scale_m": [6.5, 0.9, 2.2],
                    "rotation_deg": [0.0, 0.0, 0.0],
                    "mirror_port_starboard": False,
                },
            ],
            "pbr_livery": {
                "albedo_tint_hex": "#c8daf0",
                "trim_accent_hex": "#7ce8ff",
                "roughness_scale": 0.42,
                "metallic_scale": 0.78,
                "emission_hex": "#4ad8ff",
                "emission_energy": 1.45,
            },
            "sockets": default_sockets_for_dimensions(48.0, 13.0, 12.0, bridge_class="MEDIUM_DECK", railguns=1, pd_turrets=3),
            "mfd_layout": {
                "preset_id": "valkyrie_combat_wall",
                "custom_widgets": [],
            },
            "vfx_audio": {
                "plume_core_hex": "#e8f8ff",
                "plume_mid_hex": "#33aaff",
                "plume_tail_hex": "#9b6bff",
                "overdrive_tint_hex": "#52f2ff",
                "mach_diamond_intensity": 1.35,
                "plume_length_scale": 1.15,
                "railgun_beam_hex": "#7ce8ff",
                "pdc_tracer_hex": "#ffb86b",
                "audio_bindings": copy.deepcopy(DEFAULT_AUDIO_BINDINGS),
            },
        }

    if k == "deep_salvage_gantry_rig":
        cid = kitbash_id or "custom_salvage_gantry_01"
        audio = copy.deepcopy(DEFAULT_AUDIO_BINDINGS)
        audio["alert_klaxon"] = {"source": "synth:520:390:120", "pitch_scale": 0.92, "gain_db": -1.5}
        return {
            "kitbash_id": cid,
            "title": "Tycho Heavy Salvage Gantry Rig",
            "description": "Industrial salvage tug kitbash with twin saddle pods, reinforced bow winch boom, amber NTR plume, and Engineering MFD.",
            "target_hull_id": "",
            "base_visual_model": "heavy_tug",
            "custom_glb_file": "",
            "modules": [
                {
                    "module_id": "cargo_saddles",
                    "part_kind": "cargo_saddle",
                    "offset_m": [-3.0, 9.6, -1.2],
                    "scale_m": [20.0, 3.6, 5.0],
                    "rotation_deg": [0.0, 0.0, 0.0],
                    "mirror_port_starboard": True,
                },
                {
                    "module_id": "bow_winch_gantry",
                    "part_kind": "winch_boom",
                    "offset_m": [23.0, 0.0, -4.4],
                    "scale_m": [7.5, 3.2, 1.8],
                    "rotation_deg": [0.0, 0.0, 0.0],
                    "mirror_port_starboard": False,
                },
            ],
            "pbr_livery": {
                "albedo_tint_hex": "#e2c499",
                "trim_accent_hex": "#ffb275",
                "roughness_scale": 0.64,
                "metallic_scale": 0.55,
                "emission_hex": "#ffb275",
                "emission_energy": 1.20,
            },
            "sockets": default_sockets_for_dimensions(60.0, 21.0, 16.0, bridge_class="LARGE_CIC", railguns=0, pd_turrets=2),
            "mfd_layout": {
                "preset_id": "eng_tablet",
                "custom_widgets": [],
            },
            "vfx_audio": {
                "plume_core_hex": "#fff4d8",
                "plume_mid_hex": "#ff9e44",
                "plume_tail_hex": "#ff5226",
                "overdrive_tint_hex": "#ffd275",
                "mach_diamond_intensity": 0.95,
                "plume_length_scale": 0.90,
                "railgun_beam_hex": "#ffb275",
                "pdc_tracer_hex": "#ffd275",
                "audio_bindings": audio,
            },
        }

    if k == "stealth_prowler_rig":
        cid = kitbash_id or "custom_stealth_prowler_01"
        return {
            "kitbash_id": cid,
            "title": "Kestrel Dark-IR Stealth Prowler",
            "description": "Low-albedo faceted recon skiff with dorsal EW spine, suppressed low-bloom ion-blue plume, and Streamer Strip MFD.",
            "target_hull_id": "",
            "base_visual_model": "kestrel_recon",
            "custom_glb_file": "",
            "modules": [
                {
                    "module_id": "cheek_chines",
                    "part_kind": "armor_cheek",
                    "offset_m": [2.0, 3.8, -0.5],
                    "scale_m": [11.0, 1.2, 1.6],
                    "rotation_deg": [0.0, 0.0, 0.0],
                    "mirror_port_starboard": True,
                },
            ],
            "pbr_livery": {
                "albedo_tint_hex": "#4c566a",
                "trim_accent_hex": "#62f5a8",
                "roughness_scale": 0.82,
                "metallic_scale": 0.30,
                "emission_hex": "#62f5a8",
                "emission_energy": 0.65,
            },
            "sockets": default_sockets_for_dimensions(30.0, 8.5, 6.5, bridge_class="SMALL_CANOPY", railguns=1, pd_turrets=1),
            "mfd_layout": {
                "preset_id": "streamer_strip",
                "custom_widgets": [],
            },
            "vfx_audio": {
                "plume_core_hex": "#c8f8ff",
                "plume_mid_hex": "#2878c8",
                "plume_tail_hex": "#183868",
                "overdrive_tint_hex": "#62f5a8",
                "mach_diamond_intensity": 0.60,
                "plume_length_scale": 0.75,
                "railgun_beam_hex": "#62f5a8",
                "pdc_tracer_hex": "#8de4dd",
                "audio_bindings": copy.deepcopy(DEFAULT_AUDIO_BINDINGS),
            },
        }

    if k == "heavy_dreadnought_rig":
        cid = kitbash_id or "custom_bastion_dread_01"
        return {
            "kitbash_id": cid,
            "title": "Bastion Twin-Rail Dreadnought Kitbash",
            "description": "108 m heavy gunship with conformal torpedo blisters, radiator wings, 4-turret spherical PDC grid, and Large CIC Wall.",
            "target_hull_id": "",
            "base_visual_model": "bastion_gunship",
            "custom_glb_file": "",
            "modules": [
                {
                    "module_id": "torpedo_blisters",
                    "part_kind": "torpedo_blister",
                    "offset_m": [8.0, 12.8, 1.5],
                    "scale_m": [24.0, 3.2, 4.2],
                    "rotation_deg": [0.0, 0.0, 0.0],
                    "mirror_port_starboard": True,
                },
                {
                    "module_id": "aft_radiator_wings",
                    "part_kind": "radiator_wing",
                    "offset_m": [-28.0, 14.5, 0.0],
                    "scale_m": [18.0, 6.0, 0.8],
                    "rotation_deg": [0.0, 0.0, 0.0],
                    "mirror_port_starboard": True,
                },
            ],
            "pbr_livery": {
                "albedo_tint_hex": "#b8c4d8",
                "trim_accent_hex": "#fd826b",
                "roughness_scale": 0.48,
                "metallic_scale": 0.82,
                "emission_hex": "#ff6e54",
                "emission_energy": 1.65,
            },
            "sockets": default_sockets_for_dimensions(108.0, 28.0, 24.0, bridge_class="LARGE_CIC", railguns=2, pd_turrets=4),
            "mfd_layout": {
                "preset_id": "cic_command_wall",
                "custom_widgets": [],
            },
            "vfx_audio": {
                "plume_core_hex": "#ffffff",
                "plume_mid_hex": "#4aaeff",
                "plume_tail_hex": "#ff8833",
                "overdrive_tint_hex": "#c878ff",
                "mach_diamond_intensity": 1.75,
                "plume_length_scale": 1.35,
                "railgun_beam_hex": "#88f2ff",
                "pdc_tracer_hex": "#ffaa44",
                "audio_bindings": copy.deepcopy(DEFAULT_AUDIO_BINDINGS),
            },
        }

    raise ValueError(f"unknown_kitbash_preset:{k}")


# --- Main CS-07 Evaluator & Physical Socket Clearance Linter ---


def evaluate_kitbash_design(
    data: dict[str, Any],
    *,
    content_dir: str | Path | None = None,
    allow_stock_id: bool = False,
) -> dict[str, Any]:
    """Validate a CS-07 kitbash, socket gizmo, MFD link & VFX/audio manifest."""
    if not isinstance(data, dict):
        raise ValueError("kitbash_manifest_must_be_object")

    raw_id = str(data.get("kitbash_id") or "").strip().lower()
    if allow_stock_id and raw_id in STOCK_KITBASH_IDS:
        kid = raw_id
    else:
        kid = validate_identifier(raw_id, "kitbash_id")
        if kid in STOCK_KITBASH_IDS:
            raise ValueError(f"cannot_overwrite_stock_kitbash:{kid}")

    title = str(data.get("title") or kid.replace("_", " ").title()).strip()
    if not title or len(title) > 120:
        raise ValueError("invalid_kitbash_title")
    description = str(data.get("description") or "").strip()[:400]
    target_hull_id = str(data.get("target_hull_id") or "").strip().lower()
    if target_hull_id:
        target_hull_id = validate_identifier(target_hull_id, "target_hull_id")

    base_vis = str(data.get("base_visual_model") or "corvette_escort").strip().lower()
    if base_vis not in STOCK_VISUAL_MODELS:
        raise ValueError(f"invalid_base_visual_model:{base_vis}")

    cdir = Path(content_dir).resolve() if content_dir is not None else None
    warnings: list[str] = []

    # 1. Optional Custom .glb Inspection & 1:1 Bounding-Box Agreement
    custom_glb = str(data.get("custom_glb_file") or "").strip().lower()
    glb_inspection: dict[str, Any] | None = None
    if custom_glb:
        custom_glb = validate_asset_filename(custom_glb, "glb")
        if cdir is not None:
            glb_path = cdir / "assets" / "models" / custom_glb
            if not glb_path.is_file() or glb_path.is_symlink():
                raise ValueError(f"missing_custom_glb_asset:{custom_glb}")
            glb_inspection = inspect_glb_bytes(glb_path.read_bytes())

    # 2. Validate 1:1 Dimensions & Sockets First
    raw_sock = data.get("sockets")
    if not isinstance(raw_sock, dict):
        raise ValueError("kitbash_sockets_must_be_object")
    dims = raw_sock.get("dimensions_m")
    if not isinstance(dims, (list, tuple)) or len(dims) != 3:
        raise ValueError("invalid_sockets_dimensions_m")
    L = _bound(dims[0], 12.0, 320.0, "dimensions_m.length")
    W = _bound(dims[1], 4.0, 140.0, "dimensions_m.beam")
    H = _bound(dims[2], 3.5, 140.0, "dimensions_m.height")

    if glb_inspection is not None:
        glb_span = float(glb_inspection["longest_span_m"])
        ratio = glb_span / max(1.0, L)
        if ratio < 0.20 or ratio > 5.0:
            raise ValueError(
                f"glb_scale_mismatch:{custom_glb}:mesh_span={glb_span:.2f}m_disagrees_with_declared_length={L:.2f}m"
            )
        if abs(glb_span - L) > L * 0.15:
            warnings.append(
                f"Custom GLB '{custom_glb}' native span ({glb_span:.1f} m) differs from declared length ({L:.1f} m); AssetLoader will fit uniformly to {L:.1f} m."
            )

    bcls = str(raw_sock.get("bridge_class") or "MEDIUM_DECK").strip().upper()
    if bcls not in VALID_BRIDGE_CLASSES:
        raise ValueError(f"invalid_bridge_class:{bcls}")

    eye = _vec3(raw_sock.get("bridge_eye_offset_m", [L * 0.22, 0.0, H * 0.44]), "bridge_eye_offset_m")
    collar = _vec3(raw_sock.get("dock_collar_offset_m", [L * 0.50, 0.0, 0.0]), "dock_collar_offset_m")
    bell = _vec3(raw_sock.get("drive_bell_offset_m", [-L * 0.50, 0.0, 0.0]), "drive_bell_offset_m")
    tether = _vec3(raw_sock.get("tether_hardpoint_m", [L * 0.44, 0.0, -H * 0.22]), "tether_hardpoint_m")

    # Enforce 1:1 structural socket envelope rules
    if abs(eye[0]) > L * 0.48 or abs(eye[1]) > W * 0.48 or abs(eye[2]) > H * 0.62:
        raise ValueError("socket_out_of_hull_envelope:bridge_eye_offset_m")

    if collar[0] < L * 0.42 or collar[0] > L * 0.62:
        raise ValueError(
            f"dock_collar_clearance_violation:collar_x={collar[0]:.2f}m_must_be_on_forward_bow_[0.42L..0.62L]"
        )
    if abs(collar[1]) > W * 0.28 or abs(collar[2]) > H * 0.32:
        raise ValueError("dock_collar_off_axis_violation:collar_yz_too_far_from_centerline")

    if bell[0] > -L * 0.42 or bell[0] < -L * 0.62:
        raise ValueError(
            f"drive_bell_clearance_violation:bell_x={bell[0]:.2f}m_must_be_on_aft_stern_[-0.62L..-0.42L]"
        )

    if abs(tether[0]) > L * 0.58 or abs(tether[1]) > W * 0.58 or abs(tether[2]) > H * 0.58:
        raise ValueError("socket_out_of_hull_envelope:tether_hardpoint_m")

    # 3. Validate Modular Kitbash Sub-Parts & 1:1 Bounding-Box Envelope Agreement
    raw_mods = data.get("modules") if isinstance(data.get("modules"), list) else []
    if len(raw_mods) > MAX_KITBASH_MODULES:
        raise ValueError(f"too_many_kitbash_modules:{len(raw_mods)}_max_{MAX_KITBASH_MODULES}")

    resolved_mods: list[dict[str, Any]] = []
    seen_mod_ids: set[str] = set()
    for idx, rm in enumerate(raw_mods):
        if not isinstance(rm, dict):
            raise ValueError(f"module_must_be_object:{idx}")
        mid = validate_identifier(rm.get("module_id") or f"mod_part_{idx + 1}", f"modules[{idx}].module_id")
        if mid in seen_mod_ids:
            raise ValueError(f"duplicate_module_id:{mid}")
        seen_mod_ids.add(mid)
        pkind = str(rm.get("part_kind") or "nacelle_pod").strip().lower()
        if pkind not in VALID_MODULE_KINDS:
            raise ValueError(f"invalid_module_part_kind:{mid}:{pkind}")
        off = _vec3(rm.get("offset_m", [0.0, 0.0, 0.0]), f"modules[{idx}].offset_m")
        scl = _vec3(rm.get("scale_m", [4.0, 2.0, 2.0]), f"modules[{idx}].scale_m", lo=0.25, hi=240.0)
        rot = _vec3(rm.get("rotation_deg", [0.0, 0.0, 0.0]), f"modules[{idx}].rotation_deg", lo=-180.0, hi=180.0)
        mirror = bool(rm.get("mirror_port_starboard", False))

        # 1:1 Bounding-box agreement: module outer extents must stay within 1.25x of declared [L, W, H]
        if abs(off[0]) + scl[0] * 0.5 > L * 0.625:
            raise ValueError(f"kitbash_bounding_box_exceeded_length:{mid}")
        if abs(off[1]) + scl[1] * 0.5 > W * 0.625 + 6.0:
            raise ValueError(f"kitbash_bounding_box_exceeded_beam:{mid}")
        if abs(off[2]) + scl[2] * 0.5 > H * 0.625 + 4.0:
            raise ValueError(f"kitbash_bounding_box_exceeded_height:{mid}")

        resolved_mods.append({
            "module_id": mid,
            "part_kind": pkind,
            "offset_m": off,
            "scale_m": scl,
            "rotation_deg": rot,
            "mirror_port_starboard": mirror,
        })

    mod_boxes = _expanded_module_boxes(resolved_mods)

    # Check forward docking collar 4.5 m radial capture corridor against protruding kitbash modules!
    for mid, (cx, cy, cz), (hx, hy, hz) in mod_boxes:
        mod_front_x = cx + hx
        dy = max(0.0, abs(cy - collar[1]) - hy)
        dz = max(0.0, abs(cz - collar[2]) - hz)
        radial_gap = math.hypot(dy, dz)
        if mod_front_x > collar[0] + 0.35 and radial_gap < 4.5:
            raise ValueError(
                f"dock_collar_obstructed_by_module:{mid}:protrudes_to_x={mod_front_x:.2f}m_ahead_of_collar_x={collar[0]:.2f}m"
            )
        # Check stern drive bell exhaust plume cone clearance
        mod_aft_x = cx - hx
        dy_b = max(0.0, abs(cy - bell[1]) - hy)
        dz_b = max(0.0, abs(cz - bell[2]) - hz)
        if mod_aft_x < bell[0] - 0.35 and math.hypot(dy_b, dz_b) < 3.5:
            raise ValueError(f"drive_bell_exhaust_obstructed_by_module:{mid}")

    # Check windowed bridge forward sightline against kitbash module occlusion
    if bcls in ("SMALL_CANOPY", "MEDIUM_DECK"):
        for mid, center, half in mod_boxes:
            if _ray_hits_aabb((eye[0], eye[1], eye[2]), (1.0, 0.0, 0.0), center, half, max_t=L):
                raise ValueError(f"bridge_eye_sightline_occluded_by_module:{mid}")

    # 4. Validate Railgun & PDC Muzzles (Exterior Skin Clearance & Self-Occlusion Prevention)
    raw_muz = raw_sock.get("muzzle_offsets_m")
    if not isinstance(raw_muz, dict):
        raise ValueError("invalid_muzzle_offsets_m")
    raw_rail = raw_muz.get("railgun") if isinstance(raw_muz.get("railgun"), list) else []
    raw_pdc = raw_muz.get("pdc") if isinstance(raw_muz.get("pdc"), list) else []
    if len(raw_rail) > 4:
        raise ValueError("too_many_railgun_muzzles:max_4")
    if len(raw_pdc) > 8:
        raise ValueError("too_many_pdc_muzzles:max_8")

    rail_pts: list[list[float]] = []
    for i, pt in enumerate(raw_rail):
        rp = _vec3(pt, f"muzzle_offsets_m.railgun[{i}]")
        if rp[0] < L * 0.10 or rp[0] > L * 0.60 or abs(rp[1]) > W * 0.58 or abs(rp[2]) > H * 0.58:
            raise ValueError(f"railgun_muzzle_out_of_bounds:{i}")
        # Railgun barrel cannot block docking collar inside 2.2 m capture bore if protruding past collar
        if rp[0] > collar[0] + 0.40 and math.hypot(rp[1] - collar[1], rp[2] - collar[2]) < 2.2:
            raise ValueError(f"dock_collar_obstructed_by_railgun_muzzle:{i}")
        for j, prev in enumerate(rail_pts):
            if norm(sub(tuple(rp), tuple(prev))) < 0.80:
                raise ValueError(f"overlapping_railgun_muzzles:{j}:{i}")
        rail_pts.append(rp)

    raw_norms = raw_sock.get("pdc_normals") if isinstance(raw_sock.get("pdc_normals"), list) else []
    def_norms = default_turret_normals(len(raw_pdc)) if len(raw_pdc) > 0 else []
    pdc_pts: list[list[float]] = []
    pdc_norms: list[list[float]] = []
    pdc_norms_tuples: list[tuple[float, float, float]] = []

    for i, pt in enumerate(raw_pdc):
        pp = _vec3(pt, f"muzzle_offsets_m.pdc[{i}]")
        if abs(pp[0]) > L * 0.58 or abs(pp[1]) > W * 0.65 or abs(pp[2]) > H * 0.65:
            raise ValueError(f"pdc_muzzle_out_of_envelope:{i}")

        # Exterior clearance check: prevent burying a PDC deep inside the solid hull interior!
        skin_ratio = max(
            abs(pp[0]) / max(0.5, L * 0.5),
            abs(pp[1]) / max(0.5, W * 0.5),
            abs(pp[2]) / max(0.5, H * 0.5),
        )
        if skin_ratio < 0.72:
            raise ValueError(
                f"pdc_muzzle_buried_inside_hull:{i}:skin_ratio={skin_ratio:.2f}_lt_0.72_causes_self_occlusion"
            )

        for j, prev in enumerate(pdc_pts):
            sep = norm(sub(tuple(pp), tuple(prev)))
            if sep < 1.50:
                raise ValueError(f"overlapping_pdc_turrets:{j}:{i}:sep={sep:.2f}m_lt_1.50m")

        if i < len(raw_norms) and isinstance(raw_norms[i], (list, tuple)) and len(raw_norms[i]) == 3:
            rn = _vec3(raw_norms[i], f"pdc_normals[{i}]", lo=-1.0, hi=1.0)
            if norm((rn[0], rn[1], rn[2])) < 1e-4:
                raise ValueError(f"degenerate_pdc_normal:{i}")
            nt = normalize((rn[0], rn[1], rn[2]))
        else:
            # Derive outward normal from hull ellipsoid surface gradient if not explicitly supplied
            gx = pp[0] / max(1.0, (L * 0.5) ** 2)
            gy = pp[1] / max(1.0, (W * 0.5) ** 2)
            gz = pp[2] / max(1.0, (H * 0.5) ** 2)
            nt = normalize((gx, gy, gz), fallback=def_norms[i] if i < len(def_norms) else (0.0, 0.0, 1.0))

        # Outward normal guard: turret hemisphere cannot point inward into the ship's own center of mass
        ellipsoid_out = normalize((
            pp[0] / max(1.0, L * 0.5),
            pp[1] / max(1.0, W * 0.5),
            pp[2] / max(1.0, H * 0.5),
        ))
        if dot(nt, ellipsoid_out) < 0.10:
            raise ValueError(f"pdc_normal_points_into_own_hull:{i}:dot={dot(nt, ellipsoid_out):.3f}")

        # Module occlusion guard: PDC boresight normal must not fire straight into a kitbash module!
        for mid, center, half in mod_boxes:
            if _ray_hits_aabb((pp[0], pp[1], pp[2]), nt, center, half, max_t=L * 1.5):
                raise ValueError(f"pdc_muzzle_occluded_by_kitbash_module:{i}:{mid}")

        pdc_pts.append(pp)
        pdc_norms.append([round(nt[0], 4), round(nt[1], 4), round(nt[2], 4)])
        pdc_norms_tuples.append(nt)

    arc_cos = round(_bound(raw_sock.get("pdc_arc_cos_limit", -0.15), -0.35, 0.55, "pdc_arc_cos_limit"), 3)
    pdc_cov_info = (
        compute_pdc_sphere_coverage_pct(pdc_norms_tuples, arc_cos_limit=arc_cos)
        if pdc_norms_tuples
        else {"coverage_pct": 0.0, "multi_overlap_pct": 0.0, "blind_sectors": []}
    )
    pdc_cov_pct = float(pdc_cov_info["coverage_pct"])
    if len(pdc_pts) >= 2 and pdc_cov_pct < 65.0:
        warnings.append(
            f"PDC turret placement covers only {pdc_cov_pct:.1f}% of 4π sky — spread turrets across opposing dorsal/ventral or port/starboard hemispheres to eliminate blind cones."
        )

    min_bound_r = round(0.5 * math.hypot(L, max(W, H)), 2)
    bound_r = round(max(min_bound_r, float(raw_sock.get("bounding_radius_m") or min_bound_r)), 2)

    resolved_sockets = {
        "dimensions_m": [round(L, 2), round(W, 2), round(H, 2)],
        "bounding_radius_m": bound_r,
        "bridge_class": bcls,
        "bridge_eye_offset_m": eye,
        "dock_collar_offset_m": collar,
        "drive_bell_offset_m": bell,
        "tether_hardpoint_m": tether,
        "muzzle_offsets_m": {
            "railgun": rail_pts,
            "pdc": pdc_pts,
        },
        "pdc_normals": pdc_norms,
        "pdc_arc_cos_limit": arc_cos,
    }

    # 5. PBR Livery Overrides
    raw_pbr = data.get("pbr_livery") if isinstance(data.get("pbr_livery"), dict) else {}
    resolved_pbr = {
        "albedo_tint_hex": _hex_color(raw_pbr.get("albedo_tint_hex"), "albedo_tint_hex", "#c8daf0"),
        "trim_accent_hex": _hex_color(raw_pbr.get("trim_accent_hex"), "trim_accent_hex", "#7ce8ff"),
        "roughness_scale": round(_bound(raw_pbr.get("roughness_scale", 0.48), 0.08, 1.0, "roughness_scale"), 3),
        "metallic_scale": round(_bound(raw_pbr.get("metallic_scale", 0.72), 0.0, 1.0, "metallic_scale"), 3),
        "emission_hex": _hex_color(raw_pbr.get("emission_hex"), "emission_hex", "#4ad8ff"),
        "emission_energy": round(_bound(raw_pbr.get("emission_energy", 1.25), 0.0, 4.0, "emission_energy"), 3),
    }

    # 6. Linked `/studio` MFD Wallboard Preset & Custom Widget Grid Validation
    raw_mfd = data.get("mfd_layout") if isinstance(data.get("mfd_layout"), dict) else {}
    mfd_preset = str(raw_mfd.get("preset_id") or "combat_wall").strip().lower()
    if mfd_preset not in VALID_STUDIO_PRESETS:
        raise ValueError(f"invalid_studio_mfd_preset:{mfd_preset}")

    raw_widgets = raw_mfd.get("custom_widgets") if isinstance(raw_mfd.get("custom_widgets"), list) else []
    if len(raw_widgets) > 16:
        raise ValueError("too_many_mfd_widgets:max_16")
    resolved_widgets: list[dict[str, Any]] = []
    for idx, rw in enumerate(raw_widgets):
        if not isinstance(rw, dict):
            raise ValueError(f"mfd_widget_must_be_object:{idx}")
        wkind = str(rw.get("kind") or "").strip().lower()
        if wkind not in VALID_STUDIO_WIDGET_KINDS:
            raise ValueError(f"invalid_mfd_widget_kind:{wkind}")
        wcols = int(_bound(rw.get("cols", 6), 2, 12, f"mfd_widgets[{idx}].cols"))
        wid = validate_identifier(rw.get("id") or f"wgt_{wkind}_{idx + 1}", f"mfd_widgets[{idx}].id")
        w_out: dict[str, Any] = {"id": wid, "kind": wkind, "cols": wcols}
        if wkind == "switches":
            binds = rw.get("bindings") if isinstance(rw.get("bindings"), list) else ["cut", "designate"]
            clean_binds: list[str] = []
            for b in binds[:8]:
                bs = str(b).strip().lower()
                if bs not in VALID_STUDIO_SWITCH_BINDINGS:
                    raise ValueError(f"invalid_mfd_switch_binding:{bs}")
                clean_binds.append(bs)
            w_out["bindings"] = clean_binds
        resolved_widgets.append(w_out)

    resolved_mfd = {
        "preset_id": mfd_preset,
        "custom_widgets": resolved_widgets,
    }

    # 7. Plume Shader, Tracer FX & Bridge Alert Audio Bindings
    raw_fx = data.get("vfx_audio") if isinstance(data.get("vfx_audio"), dict) else {}
    raw_aud = raw_fx.get("audio_bindings") if isinstance(raw_fx.get("audio_bindings"), dict) else {}
    resolved_audio: dict[str, dict[str, Any]] = {}
    custom_wav_count = 0
    for slot in VALID_AUDIO_SLOTS:
        entry = raw_aud.get(slot) if isinstance(raw_aud.get(slot), dict) else DEFAULT_AUDIO_BINDINGS[slot]
        src = str(entry.get("source") or DEFAULT_AUDIO_BINDINGS[slot]["source"]).strip().lower()
        if src in STOCK_AUDIO_FILES:
            pass
        elif SYNTH_CUE_RE.match(src):
            m = SYNTH_CUE_RE.match(src)
            assert m is not None
            f1 = int(m.group(1))
            f2 = int(m.group(2)) if m.group(2) else f1
            dur_ms = int(m.group(3))
            if not (80 <= f1 <= 4000 and 80 <= f2 <= 4000 and 20 <= dur_ms <= 2000):
                raise ValueError(f"invalid_synth_audio_bounds:{slot}:{src}")
        else:
            src = validate_asset_filename(src, "wav")
            custom_wav_count += 1
            if cdir is not None:
                wav_path = cdir / "assets" / "audio" / src
                if not wav_path.is_file() or wav_path.is_symlink():
                    raise ValueError(f"missing_custom_wav_asset:{slot}:{src}")
                inspect_wav_bytes(wav_path.read_bytes())

        resolved_audio[slot] = {
            "source": src,
            "pitch_scale": round(_bound(entry.get("pitch_scale", 1.0), 0.5, 2.0, f"audio.{slot}.pitch_scale"), 3),
            "gain_db": round(_bound(entry.get("gain_db", 0.0), -24.0, 6.0, f"audio.{slot}.gain_db"), 2),
        }

    resolved_fx = {
        "plume_core_hex": _hex_color(raw_fx.get("plume_core_hex"), "plume_core_hex", "#e0f4ff"),
        "plume_mid_hex": _hex_color(raw_fx.get("plume_mid_hex"), "plume_mid_hex", "#2ea8ff"),
        "plume_tail_hex": _hex_color(raw_fx.get("plume_tail_hex"), "plume_tail_hex", "#ff8429"),
        "overdrive_tint_hex": _hex_color(raw_fx.get("overdrive_tint_hex"), "overdrive_tint_hex", "#846bff"),
        "mach_diamond_intensity": round(
            _bound(raw_fx.get("mach_diamond_intensity", 1.0), 0.0, 2.5, "mach_diamond_intensity"), 3
        ),
        "plume_length_scale": round(
            _bound(raw_fx.get("plume_length_scale", 1.0), 0.5, 2.0, "plume_length_scale"), 3
        ),
        "railgun_beam_hex": _hex_color(raw_fx.get("railgun_beam_hex"), "railgun_beam_hex", "#7ce8ff"),
        "pdc_tracer_hex": _hex_color(raw_fx.get("pdc_tracer_hex"), "pdc_tracer_hex", "#ffb86b"),
        "audio_bindings": resolved_audio,
    }

    resolved = {
        "kitbash_id": kid,
        "title": title,
        "description": description,
        "target_hull_id": target_hull_id,
        "base_visual_model": base_vis,
        "custom_glb_file": custom_glb,
        "modules": resolved_mods,
        "pbr_livery": resolved_pbr,
        "sockets": resolved_sockets,
        "mfd_layout": resolved_mfd,
        "vfx_audio": resolved_fx,
    }

    rendered_part_count = sum(2 if m["mirror_port_starboard"] else 1 for m in resolved_mods)
    metrics = {
        "dimensions_m": resolved_sockets["dimensions_m"],
        "bounding_radius_m": bound_r,
        "bridge_class": bcls,
        "module_count": len(resolved_mods),
        "rendered_submesh_count": rendered_part_count,
        "railgun_socket_count": len(rail_pts),
        "pdc_socket_count": len(pdc_pts),
        "pdc_sky_coverage_pct": round(pdc_cov_pct, 1),
        "collar_forward_clearance_m": round(collar[0] - (L * 0.5), 2),
        "mfd_preset_id": mfd_preset,
        "mfd_custom_widget_count": len(resolved_widgets),
        "custom_glb_inspected": glb_inspection,
        "custom_wav_count": custom_wav_count,
    }

    return {
        "valid": True,
        "resolved": resolved,
        "metrics": metrics,
        "warnings": warnings,
    }


def build_compact_hull_kitbash_embed(kitbash_doc: dict[str, Any]) -> dict[str, Any]:
    """Build compact kitbash visual/MFD/audio payload embedded into custom hull manifests & Wire snapshots."""
    return {
        "kitbash_id": str(kitbash_doc["kitbash_id"]),
        "custom_glb_file": str(kitbash_doc.get("custom_glb_file") or ""),
        "modules": copy.deepcopy(kitbash_doc.get("modules") or []),
        "pbr_livery": copy.deepcopy(kitbash_doc.get("pbr_livery") or {}),
        "mfd_layout": copy.deepcopy(kitbash_doc.get("mfd_layout") or {}),
        "vfx_audio": copy.deepcopy(kitbash_doc.get("vfx_audio") or {}),
        "pdc_normals": copy.deepcopy((kitbash_doc.get("sockets") or {}).get("pdc_normals") or []),
        "pdc_arc_cos_limit": float((kitbash_doc.get("sockets") or {}).get("pdc_arc_cos_limit", -0.15)),
    }
