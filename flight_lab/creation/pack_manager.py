"""CS-08 `.ssv3pack` Mod Packager, Quarantine Gate & Theme/HOTAS Preset Studio (ADR-103).

Packages custom Creation Suite content (`hulls`, `engines`, `weapons`, `pdcs`, `loadouts`,
`scenarios`, `campaigns`, `attributes`, `catalogues`, `kitbash`, `themes`, `hotas`, and
referenced `.glb` / `.wav` binary assets) into deterministic, versioned, checksummed,
data-only `.ssv3pack` ZIP archives with `pack_manifest.json`.

Enforces a zero-trust quarantine gate on import:
- Rejects path traversal (`..`, `/`, `\\`), symlinks, zip-bombs (declared & streaming byte caps,
  compression-ratio cap), undeclared/missing files, SHA-256 hash mismatches, stock-ID shadowing,
  executable/script extensions, and schema/conservation-law errors before touching active overlay files.
- Supports enable / disable / uninstall lifecycle and static `content_hash` server-to-client parity sync.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
from pathlib import Path
import re
import shutil
import tempfile
import time
from typing import Any
import zipfile

from .kitbash_schema import inspect_glb_bytes, inspect_wav_bytes, validate_asset_filename
from .registry import REPO_ROOT, ContentRegistry, get_content_registry, resolve_content_dir
from .weapons_schema import validate_identifier

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[a-zA-Z0-9._-]+)?$")

MAX_PACK_ARCHIVE_BYTES = 32 * 1024 * 1024       # 32 MiB compressed archive cap
MAX_PACK_UNCOMPRESSED_BYTES = 48 * 1024 * 1024  # 48 MiB total uncompressed cap
MAX_SINGLE_ENTRY_BYTES = 16 * 1024 * 1024       # 16 MiB single entry cap
MAX_PACK_ENTRIES = 256
MAX_COMPRESSION_RATIO = 40.0                    # Zip-bomb guard for entries > 64 KiB
DETERMINISTIC_ZIP_DT = (2026, 1, 1, 0, 0, 0)

PACKABLE_JSON_CATEGORIES = (
    "engines",
    "weapons",
    "pdcs",
    "loadouts",
    "kitbash",
    "hulls",
    "scenarios",
    "campaigns",
    "attributes",
    "catalogues",
    "themes",
    "hotas",
)

FORBIDDEN_EXTENSIONS = frozenset({
    ".py", ".pyc", ".pyo", ".pyd", ".gd", ".gdc", ".tscn", ".tres", ".gdshader",
    ".sh", ".bash", ".bat", ".cmd", ".ps1", ".exe", ".dll", ".so", ".dylib",
    ".js", ".mjs", ".cjs", ".ts", ".html", ".htm", ".wasm", ".pck", ".jar", ".php",
})

STOCK_THEME_IDS = frozenset({"expanse_default", "stock_expanse"})
STOCK_HOTAS_IDS = frozenset({"vkb_dual_default", "stock_vkb_dual"})


class PackQuarantineError(ValueError):
    """Raised when an imported `.ssv3pack` archive fails security, integrity, or schema checks."""


def _engine_version() -> str:
    vp = REPO_ROOT / "VERSION"
    if vp.is_file():
        return vp.read_text(encoding="utf-8").strip() or "2.0.0"
    return "2.0.0"


def _hex(val: Any, label: str, default: str) -> str:
    raw = str(val if val is not None else default).strip().lower()
    if not HEX_COLOR_RE.match(raw):
        raise ValueError(f"invalid_hex_color:{label}:{raw!r}")
    return raw


def _rel_luminance(hex_color: str) -> float:
    r = int(hex_color[1:3], 16) / 255.0
    g = int(hex_color[3:5], 16) / 255.0
    b = int(hex_color[5:7], 16) / 255.0

    def _chan(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _rel_luminance(fg_hex)
    l2 = _rel_luminance(bg_hex)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return round((hi + 0.05) / (lo + 0.05), 2)


# --- Theme & HOTAS Profile Validators (CS-08 Studio Extensions) ---


def build_preset_theme(kind: str = "mcrn_amber_glass", theme_id: str | None = None) -> dict[str, Any]:
    k = str(kind or "mcrn_amber_glass").strip().lower()
    if k == "mcrn_amber_glass":
        return {
            "theme_id": theme_id or "custom_mcrn_amber",
            "title": "MCRN Tactical Amber & Obsidian",
            "bg_void": "#04060c",
            "bg_panel": "#0b111d",
            "ink": "#f4f0e6",
            "accent_teal": "#7ce8ff",
            "accent_amber": "#ffb275",
            "accent_green": "#62f5a8",
            "alert_red": "#ff5c52",
            "hud_font_scale": 1.05,
        }
    if k == "belter_high_contrast":
        return {
            "theme_id": theme_id or "custom_belter_hc",
            "title": "Tycho High-Contrast EVA Gold",
            "bg_void": "#020408",
            "bg_panel": "#080d16",
            "ink": "#ffffff",
            "accent_teal": "#8cf0ff",
            "accent_amber": "#ffd166",
            "accent_green": "#70ffaf",
            "alert_red": "#ff6b6b",
            "hud_font_scale": 1.15,
        }
    return {
        "theme_id": theme_id or "custom_un_cobalt",
        "title": "UNN Deep Cobalt CIC",
        "bg_void": "#030812",
        "bg_panel": "#091426",
        "ink": "#eef5ff",
        "accent_teal": "#6be4ff",
        "accent_amber": "#ffbe76",
        "accent_green": "#69f0ae",
        "alert_red": "#ff6363",
        "hud_font_scale": 1.0,
    }


def evaluate_theme_preset(data: dict[str, Any]) -> dict[str, Any]:
    """Validate a declarative HUD/UI theme palette preset with WCAG >= 4.5:1 legibility check."""
    if not isinstance(data, dict):
        raise ValueError("theme_must_be_object")
    raw_id = str(data.get("theme_id") or "").strip().lower()
    if raw_id in STOCK_THEME_IDS:
        raise ValueError(f"cannot_overwrite_stock_theme:{raw_id}")
    tid = validate_identifier(raw_id, "theme_id")
    if tid in STOCK_THEME_IDS:
        raise ValueError(f"cannot_overwrite_stock_theme:{tid}")

    title = str(data.get("title") or tid.replace("_", " ").title()).strip()[:100]
    if not title:
        raise ValueError("invalid_theme_title")

    bg_void = _hex(data.get("bg_void"), "bg_void", "#04060c")
    bg_panel = _hex(data.get("bg_panel"), "bg_panel", "#0b111d")
    ink = _hex(data.get("ink"), "ink", "#eef4ff")
    teal = _hex(data.get("accent_teal"), "accent_teal", "#7ce8ff")
    amber = _hex(data.get("accent_amber"), "accent_amber", "#ffb275")
    green = _hex(data.get("accent_green"), "accent_green", "#62f5a8")
    red = _hex(data.get("alert_red"), "alert_red", "#ff5c52")

    fscale_raw = data.get("hud_font_scale", 1.0)
    if type(fscale_raw) not in (int, float) or not math.isfinite(float(fscale_raw)):
        raise ValueError("non_finite_hud_font_scale")
    fscale = round(float(fscale_raw), 2)
    if not (0.85 <= fscale <= 1.50):
        raise ValueError(f"out_of_bounds_hud_font_scale:{fscale}")

    ink_ratio = wcag_contrast_ratio(ink, bg_panel)
    if ink_ratio < 4.5:
        raise ValueError(f"insufficient_wcag_ink_contrast:{ink_ratio}_lt_4.5")
    teal_ratio = wcag_contrast_ratio(teal, bg_panel)
    amber_ratio = wcag_contrast_ratio(amber, bg_panel)
    if min(teal_ratio, amber_ratio) < 3.5:
        raise ValueError(f"insufficient_accent_contrast:min={min(teal_ratio, amber_ratio)}_lt_3.5")

    resolved = {
        "theme_id": tid,
        "title": title,
        "bg_void": bg_void,
        "bg_panel": bg_panel,
        "ink": ink,
        "accent_teal": teal,
        "accent_amber": amber,
        "accent_green": green,
        "alert_red": red,
        "hud_font_scale": fscale,
        "is_stock": False,
    }
    return {
        "valid": True,
        "resolved": resolved,
        "metrics": {
            "ink_contrast_ratio": ink_ratio,
            "teal_contrast_ratio": teal_ratio,
            "amber_contrast_ratio": amber_ratio,
        },
        "warnings": [],
    }


def build_preset_hotas(kind: str = "dual_vkb_precision") -> dict[str, Any]:
    k = str(kind or "dual_vkb_precision").strip().lower()
    if k == "single_stick_hotas":
        return {
            "profile_id": "custom_single_hotas_01",
            "title": "Single Stick + Dedicated Throttle Quadrant",
            "layout": "STICK_AND_THROTTLE",
            "pitch_deadzone": 0.05,
            "yaw_deadzone": 0.05,
            "roll_deadzone": 0.06,
            "translation_deadzone": 0.08,
            "attitude_expo": 0.35,
            "translation_expo": 0.25,
            "throttle_detent_pct": 0.0,
            "invert_pitch": False,
            "invert_throttle": True,
        }
    return {
        "profile_id": "custom_dual_vkb_01",
        "title": "Dual-VKB Gladiator NXT + Left Omni-Throttle",
        "layout": "DUAL_STICK_6DOF",
        "pitch_deadzone": 0.04,
        "yaw_deadzone": 0.04,
        "roll_deadzone": 0.05,
        "translation_deadzone": 0.06,
        "attitude_expo": 0.42,
        "translation_expo": 0.30,
        "throttle_detent_pct": 5.0,
        "invert_pitch": False,
        "invert_throttle": False,
    }


def evaluate_hotas_preset(data: dict[str, Any]) -> dict[str, Any]:
    """Validate a declarative HOTAS / Dual-VKB deadzone & response-curve profile."""
    if not isinstance(data, dict):
        raise ValueError("hotas_profile_must_be_object")
    raw_id = str(data.get("profile_id") or "").strip().lower()
    if raw_id in STOCK_HOTAS_IDS:
        raise ValueError(f"cannot_overwrite_stock_hotas:{raw_id}")
    pid = validate_identifier(raw_id, "profile_id")
    if pid in STOCK_HOTAS_IDS:
        raise ValueError(f"cannot_overwrite_stock_hotas:{pid}")

    title = str(data.get("title") or pid.replace("_", " ").title()).strip()[:100]
    layout = str(data.get("layout") or "DUAL_STICK_6DOF").strip().upper()
    if layout not in ("DUAL_STICK_6DOF", "STICK_AND_THROTTLE", "GAMEPAD_TWIN"):
        raise ValueError(f"invalid_hotas_layout:{layout}")

    def _f(key: str, lo: float, hi: float, default: float) -> float:
        v = data.get(key, default)
        if type(v) not in (int, float) or not math.isfinite(float(v)):
            raise ValueError(f"non_finite_{key}")
        fv = float(v)
        if fv < lo or fv > hi:
            raise ValueError(f"out_of_bounds_{key}:{fv}_not_in_[{lo},{hi}]")
        return round(fv, 3)

    resolved = {
        "profile_id": pid,
        "title": title,
        "layout": layout,
        "pitch_deadzone": _f("pitch_deadzone", 0.0, 0.35, 0.04),
        "yaw_deadzone": _f("yaw_deadzone", 0.0, 0.35, 0.04),
        "roll_deadzone": _f("roll_deadzone", 0.0, 0.35, 0.05),
        "translation_deadzone": _f("translation_deadzone", 0.0, 0.35, 0.06),
        "attitude_expo": _f("attitude_expo", 0.0, 0.85, 0.40),
        "translation_expo": _f("translation_expo", 0.0, 0.85, 0.30),
        "throttle_detent_pct": _f("throttle_detent_pct", 0.0, 25.0, 5.0),
        "invert_pitch": bool(data.get("invert_pitch", False)),
        "invert_throttle": bool(data.get("invert_throttle", False)),
        "is_stock": False,
    }
    return {"valid": True, "resolved": resolved, "metrics": {"layout": layout}, "warnings": []}


# --- Deterministic `.ssv3pack` Builder & Zero-Trust Quarantine Importer ---


def _validate_archive_entry_path(arc_path: str) -> tuple[str, str]:
    """Validate internal ZIP path & return `(kind_or_cat, filename)` or raise `PackQuarantineError`."""
    if not isinstance(arc_path, str) or not arc_path:
        raise PackQuarantineError("pack_quarantined:empty_entry_path")
    if "\x00" in arc_path or "\\" in arc_path or arc_path.startswith("/") or ":" in arc_path:
        raise PackQuarantineError(f"pack_quarantined:path_traversal_forbidden:{arc_path!r}")
    parts = arc_path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise PackQuarantineError(f"pack_quarantined:path_traversal_forbidden:{arc_path!r}")

    lower_ext = Path(parts[-1]).suffix.lower()
    if lower_ext in FORBIDDEN_EXTENSIONS:
        raise PackQuarantineError(f"pack_quarantined:executable_or_forbidden_file:{arc_path}")

    if arc_path == "pack_manifest.json":
        return ("manifest", "pack_manifest.json")

    if len(parts) == 2 and parts[0] in PACKABLE_JSON_CATEGORIES:
        fname = parts[1]
        if not fname.endswith(".json"):
            raise PackQuarantineError(f"pack_quarantined:executable_or_forbidden_file:{arc_path}")
        stem = fname[:-5]
        try:
            validate_identifier(stem, f"{parts[0]}.stem")
        except ValueError as exc:
            raise PackQuarantineError(f"pack_quarantined:invalid_item_filename:{arc_path}:{exc}") from exc
        return (parts[0], fname)

    if len(parts) == 3 and parts[0] == "assets" and parts[1] in ("models", "audio"):
        ext = "glb" if parts[1] == "models" else "wav"
        try:
            clean_asset = validate_asset_filename(parts[2], ext)
        except ValueError as exc:
            raise PackQuarantineError(f"pack_quarantined:executable_or_forbidden_file:{arc_path}:{exc}") from exc
        if clean_asset != parts[2]:
            raise PackQuarantineError(f"pack_quarantined:non_canonical_asset_name:{arc_path}")
        return (f"assets/{parts[1]}", clean_asset)

    raise PackQuarantineError(f"pack_quarantined:executable_or_forbidden_file:{arc_path}")


def _extract_referenced_assets(doc: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Collect any custom `.glb` and `.wav` filenames referenced by a hull or kitbash JSON doc."""
    glbs: set[str] = set()
    wavs: set[str] = set()

    def _scan_kb(kb: dict[str, Any]) -> None:
        g = str(kb.get("custom_glb_file") or "").strip().lower()
        if g.endswith(".glb"):
            glbs.add(g)
        aud = (kb.get("vfx_audio") or {}).get("audio_bindings") or {}
        if isinstance(aud, dict):
            for entry in aud.values():
                if isinstance(entry, dict):
                    src = str(entry.get("source") or "").strip().lower()
                    if src.endswith(".wav"):
                        wavs.add(src)

    _scan_kb(doc)
    if isinstance(doc.get("kitbash"), dict):
        _scan_kb(doc["kitbash"])
    return glbs, wavs


def build_ssv3pack(
    pack_spec: dict[str, Any],
    *,
    content_dir: str | Path | None = None,
    write_to_overlay: bool = True,
) -> tuple[bytes, dict[str, Any]]:
    """Build a deterministic, checksummed `.ssv3pack` archive from selected custom overlay items."""
    if not isinstance(pack_spec, dict):
        raise ValueError("pack_spec_must_be_object")
    cdir = resolve_content_dir(content_dir)
    reg = ContentRegistry(cdir)

    pack_id = validate_identifier(pack_spec.get("pack_id") or "custom_mod_pack_01", "pack_id")
    title = str(pack_spec.get("title") or pack_id.replace("_", " ").title()).strip()[:120]
    if not title:
        raise ValueError("invalid_pack_title")
    version = str(pack_spec.get("version") or "1.0.0").strip()
    if not SEMVER_RE.match(version):
        raise ValueError(f"invalid_pack_semver:{version}")
    author = str(pack_spec.get("author") or "Commander").strip()[:80] or "Commander"
    description = str(pack_spec.get("description") or "").strip()[:400]
    min_engine = str(pack_spec.get("min_engine_version") or _engine_version()).strip()[:32]

    include_filter = pack_spec.get("include") if isinstance(pack_spec.get("include"), dict) else None
    payload_blobs: dict[str, tuple[str, str, bytes]] = {}  # arc_path -> (category, item_id, bytes)
    want_glbs: set[str] = set()
    want_wavs: set[str] = set()

    for cat in PACKABLE_JSON_CATEGORIES:
        cat_dir = cdir / cat
        if not cat_dir.is_dir():
            continue
        allowed_ids: set[str] | None = None
        if include_filter is not None:
            raw_list = include_filter.get(cat)
            if isinstance(raw_list, list):
                allowed_ids = {str(x).strip().lower() for x in raw_list if str(x).strip()}
            else:
                allowed_ids = set()
        for p in sorted(cat_dir.glob("*.json")):
            if p.is_symlink() or p.name.startswith("."):
                continue
            item_id = p.stem.lower()
            if allowed_ids is not None and item_id not in allowed_ids:
                continue
            doc = json.loads(p.read_text(encoding="utf-8"))
            # Canonical deterministic formatting
            canonical_bytes = (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode("utf-8")
            arc_path = f"{cat}/{item_id}.json"
            payload_blobs[arc_path] = (cat, item_id, canonical_bytes)
            if cat in ("kitbash", "hulls"):
                g_set, w_set = _extract_referenced_assets(doc)
                want_glbs.update(g_set)
                want_wavs.update(w_set)

    # Include explicitly requested or auto-referenced binary .glb / .wav assets
    if include_filter is not None:
        for g in include_filter.get("glb_assets") or ():
            want_glbs.add(str(g).strip().lower())
        for w in include_filter.get("wav_assets") or ():
            want_wavs.add(str(w).strip().lower())

    for gname in sorted(want_glbs):
        gp = cdir / "assets" / "models" / gname
        if gp.is_file() and not gp.is_symlink():
            raw_g = gp.read_bytes()
            inspect_glb_bytes(raw_g)
            payload_blobs[f"assets/models/{gname}"] = ("assets/models", gname, raw_g)

    for wname in sorted(want_wavs):
        wp = cdir / "assets" / "audio" / wname
        if wp.is_file() and not wp.is_symlink():
            raw_w = wp.read_bytes()
            inspect_wav_bytes(raw_w)
            payload_blobs[f"assets/audio/{wname}"] = ("assets/audio", wname, raw_w)

    if not payload_blobs:
        raise ValueError("pack_empty:select_at_least_one_custom_overlay_item")

    files_manifest: list[dict[str, Any]] = []
    total_bytes = 0
    for arc_path in sorted(payload_blobs.keys()):
        cat, item_id, raw_b = payload_blobs[arc_path]
        if len(raw_b) > MAX_SINGLE_ENTRY_BYTES:
            raise ValueError(f"pack_entry_too_large:{arc_path}:{len(raw_b)}")
        total_bytes += len(raw_b)
        files_manifest.append({
            "path": arc_path,
            "category": cat,
            "item_id": item_id,
            "size_bytes": len(raw_b),
            "sha256": hashlib.sha256(raw_b).hexdigest(),
        })

    if total_bytes > MAX_PACK_UNCOMPRESSED_BYTES:
        raise ValueError(f"pack_exceeds_byte_budget:{total_bytes}_gt_{MAX_PACK_UNCOMPRESSED_BYTES}")

    content_digest = hashlib.sha256(
        json.dumps(files_manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    manifest_doc: dict[str, Any] = {
        "format_version": 1,
        "pack_id": pack_id,
        "title": title,
        "version": version,
        "author": author,
        "description": description,
        "min_engine_version": min_engine,
        "total_bytes": total_bytes,
        "file_count": len(files_manifest),
        "pack_content_hash": content_digest,
        "files": files_manifest,
    }
    manifest_bytes = (json.dumps(manifest_doc, indent=2, sort_keys=True) + "\n").encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        def _write_det(arc_name: str, data_b: bytes) -> None:
            zi = zipfile.ZipInfo(filename=arc_name, date_time=DETERMINISTIC_ZIP_DT)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.create_system = 3
            zi.external_attr = 0o100644 << 16
            zf.writestr(zi, data_b)

        _write_det("pack_manifest.json", manifest_bytes)
        for arc_path in sorted(payload_blobs.keys()):
            _write_det(arc_path, payload_blobs[arc_path][2])

    pack_bytes = buf.getvalue()
    pack_sha256 = hashlib.sha256(pack_bytes).hexdigest()
    manifest_doc["archive_bytes"] = len(pack_bytes)
    manifest_doc["archive_sha256"] = pack_sha256

    if write_to_overlay:
        packs_dir = cdir / "packs"
        inst_dir = packs_dir / "installed"
        packs_dir.mkdir(parents=True, exist_ok=True)
        inst_dir.mkdir(parents=True, exist_ok=True)
        arch_path = packs_dir / f"{pack_id}.ssv3pack"
        tmp_arch = packs_dir / f".{pack_id}.ssv3pack.tmp"
        tmp_arch.write_bytes(pack_bytes)
        tmp_arch.replace(arch_path)

        inst_record = dict(manifest_doc, enabled=True, archive_filename=f"{pack_id}.ssv3pack")
        (inst_dir / f"{pack_id}.json").write_text(json.dumps(inst_record, indent=2) + "\n", encoding="utf-8")
        reg.reload(force=True)

    return pack_bytes, manifest_doc


def _read_zip_entry_bounded(zf: zipfile.ZipFile, zinfo: zipfile.ZipInfo) -> bytes:
    """Stream-decompress a ZipInfo entry enforcing strict zip-bomb byte & ratio ceilings."""
    mode_bits = (zinfo.external_attr >> 16) & 0o170000
    if mode_bits == 0o120000:
        raise PackQuarantineError(f"pack_quarantined:symlink_entry_forbidden:{zinfo.filename}")
    if zinfo.is_dir():
        raise PackQuarantineError(f"pack_quarantined:directory_entries_disallowed:{zinfo.filename}")
    if zinfo.file_size < 0 or zinfo.file_size > MAX_SINGLE_ENTRY_BYTES:
        raise PackQuarantineError(f"pack_quarantined:zip_bomb_entry_too_large:{zinfo.filename}:{zinfo.file_size}")
    if zinfo.file_size > 65536 and zinfo.compress_size > 0:
        ratio = float(zinfo.file_size) / float(max(1, zinfo.compress_size))
        if ratio > MAX_COMPRESSION_RATIO:
            raise PackQuarantineError(f"pack_quarantined:zip_bomb_compression_ratio:{zinfo.filename}:{ratio:.1f}")

    hard_limit = min(MAX_SINGLE_ENTRY_BYTES, zinfo.file_size + 1)
    chunks: list[bytes] = []
    total = 0
    with zf.open(zinfo, "r") as fp:
        while True:
            blk = fp.read(65536)
            if not blk:
                break
            total += len(blk)
            if total > hard_limit or total > MAX_SINGLE_ENTRY_BYTES:
                raise PackQuarantineError(f"pack_quarantined:zip_bomb_stream_overflow:{zinfo.filename}")
            chunks.append(blk)
    data = b"".join(chunks)
    if len(data) != zinfo.file_size:
        raise PackQuarantineError(f"pack_quarantined:declared_size_mismatch:{zinfo.filename}")
    return data


def inspect_ssv3pack_bytes(
    raw_bytes: bytes,
    *,
    existing_content_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Perform full zero-trust security, SHA-256, and schema inspection on raw `.ssv3pack` bytes."""
    if not isinstance(raw_bytes, (bytes, bytearray)) or len(raw_bytes) < 22:
        raise PackQuarantineError("pack_quarantined:not_a_valid_zip_archive")
    if len(raw_bytes) > MAX_PACK_ARCHIVE_BYTES:
        raise PackQuarantineError(f"pack_quarantined:archive_exceeds_max_bytes:{len(raw_bytes)}")

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes), "r")
    except Exception as exc:
        raise PackQuarantineError(f"pack_quarantined:corrupt_zip_header:{exc}") from exc

    extracted: dict[str, bytes] = {}
    with zf:
        infos = zf.infolist()
        if len(infos) == 0 or len(infos) > MAX_PACK_ENTRIES:
            raise PackQuarantineError(f"pack_quarantined:invalid_entry_count:{len(infos)}")

        declared_sum = 0
        seen_names: set[str] = set()
        for zi in infos:
            _validate_archive_entry_path(zi.filename)
            if zi.filename in seen_names:
                raise PackQuarantineError(f"pack_quarantined:duplicate_zip_entry:{zi.filename}")
            seen_names.add(zi.filename)
            declared_sum += max(0, int(zi.file_size))
            if declared_sum > MAX_PACK_UNCOMPRESSED_BYTES:
                raise PackQuarantineError(f"pack_quarantined:zip_bomb_total_size:{declared_sum}")
            extracted[zi.filename] = _read_zip_entry_bounded(zf, zi)

    if "pack_manifest.json" not in extracted:
        raise PackQuarantineError("pack_quarantined:missing_pack_manifest_json")

    try:
        manifest = json.loads(extracted["pack_manifest.json"].decode("utf-8"))
    except Exception as exc:
        raise PackQuarantineError(f"pack_quarantined:invalid_manifest_json:{exc}") from exc

    if not isinstance(manifest, dict) or int(manifest.get("format_version", 0)) != 1:
        raise PackQuarantineError("pack_quarantined:unsupported_format_version")

    try:
        pack_id = validate_identifier(manifest.get("pack_id") or "", "pack_id")
    except ValueError as exc:
        raise PackQuarantineError(f"pack_quarantined:invalid_pack_id:{exc}") from exc

    version = str(manifest.get("version") or "").strip()
    if not SEMVER_RE.match(version):
        raise PackQuarantineError(f"pack_quarantined:invalid_semver:{version!r}")

    files_list = manifest.get("files")
    if not isinstance(files_list, list) or len(files_list) == 0:
        raise PackQuarantineError("pack_quarantined:manifest_files_empty")

    non_manifest_entries = set(extracted.keys()) - {"pack_manifest.json"}
    declared_paths: set[str] = set()
    for fentry in files_list:
        if not isinstance(fentry, dict):
            raise PackQuarantineError("pack_quarantined:invalid_file_entry")
        fpath = str(fentry.get("path") or "")
        _validate_archive_entry_path(fpath)
        if fpath == "pack_manifest.json" or fpath in declared_paths:
            raise PackQuarantineError(f"pack_quarantined:invalid_or_duplicate_manifest_path:{fpath}")
        if fpath not in extracted:
            raise PackQuarantineError(f"pack_quarantined:missing_declared_file:{fpath}")
        declared_paths.add(fpath)

        raw_item = extracted[fpath]
        exp_size = int(fentry.get("size_bytes", -1))
        exp_sha = str(fentry.get("sha256") or "").strip().lower()
        act_sha = hashlib.sha256(raw_item).hexdigest()
        if len(raw_item) != exp_size:
            raise PackQuarantineError(f"pack_quarantined:size_mismatch:{fpath}:got_{len(raw_item)}_expected_{exp_size}")
        if act_sha != exp_sha:
            raise PackQuarantineError(f"pack_quarantined:sha256_mismatch:{fpath}")

    undeclared = non_manifest_entries - declared_paths
    if undeclared:
        raise PackQuarantineError(f"pack_quarantined:undeclared_archive_entries:{sorted(undeclared)[0]}")

    # Stage inside an isolated temp overlay (seeded with existing valid custom dependencies if provided)
    # and run every authoritative Creation Suite schema, conservation-law & binary inspector!
    with tempfile.TemporaryDirectory() as tmp_stage:
        stage_dir = Path(tmp_stage) / "stage_content"
        stage_dir.mkdir(parents=True, exist_ok=True)

        if existing_content_dir is not None:
            src_cdir = resolve_content_dir(existing_content_dir)
            if src_cdir.is_dir():
                for cat in PACKABLE_JSON_CATEGORIES:
                    sc = src_cdir / cat
                    if sc.is_dir():
                        dc = stage_dir / cat
                        dc.mkdir(parents=True, exist_ok=True)
                        for p in sc.glob("*.json"):
                            if p.is_file() and not p.is_symlink():
                                shutil.copy2(p, dc / p.name)
                for acat in ("assets/models", "assets/audio"):
                    sa = src_cdir / acat
                    if sa.is_dir():
                        da = stage_dir / acat
                        da.mkdir(parents=True, exist_ok=True)
                        for p in sa.iterdir():
                            if p.is_file() and not p.is_symlink():
                                shutil.copy2(p, da / p.name)

        # Write binary assets first so kitbash/hull validators can inspect them on disk
        for fpath in sorted(declared_paths):
            raw_b = extracted[fpath]
            if fpath.startswith("assets/models/"):
                try:
                    inspect_glb_bytes(raw_b)
                except Exception as exc:
                    raise PackQuarantineError(f"pack_quarantined:invalid_glb:{fpath}:{exc}") from exc
                dst = stage_dir / fpath
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(raw_b)
            elif fpath.startswith("assets/audio/"):
                try:
                    inspect_wav_bytes(raw_b)
                except Exception as exc:
                    raise PackQuarantineError(f"pack_quarantined:invalid_wav:{fpath}:{exc}") from exc
                dst = stage_dir / fpath
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(raw_b)

        stage_reg = ContentRegistry(stage_dir)
        # Validate JSON categories in dependency order!
        ordered_json = sorted(
            (fp for fp in declared_paths if fp.endswith(".json")),
            key=lambda fp: PACKABLE_JSON_CATEGORIES.index(fp.split("/", 1)[0]),
        )
        for fpath in ordered_json:
            cat, fname = fpath.split("/", 1)
            stem = fname[:-5]
            try:
                doc = json.loads(extracted[fpath].decode("utf-8"))
            except Exception as exc:
                raise PackQuarantineError(f"pack_quarantined:corrupt_json:{fpath}:{exc}") from exc
            if not isinstance(doc, dict):
                raise PackQuarantineError(f"pack_quarantined:json_must_be_object:{fpath}")

            try:
                if cat == "themes":
                    ev_t = evaluate_theme_preset(doc)
                    if ev_t["resolved"]["theme_id"] != stem:
                        raise ValueError("id_filename_mismatch")
                elif cat == "hotas":
                    ev_h = evaluate_hotas_preset(doc)
                    if ev_h["resolved"]["profile_id"] != stem:
                        raise ValueError("id_filename_mismatch")
                else:
                    saved = stage_reg.save_item(cat, doc)
                    if saved["item_id"] != stem:
                        raise ValueError(f"id_filename_mismatch:{saved['item_id']}_vs_{stem}")
            except Exception as exc:
                raise PackQuarantineError(f"pack_quarantined:schema_violation:{fpath}:{exc}") from exc

    archive_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    return {
        "valid": True,
        "pack_id": pack_id,
        "title": str(manifest.get("title") or pack_id),
        "version": version,
        "author": str(manifest.get("author") or "Unknown"),
        "description": str(manifest.get("description") or ""),
        "min_engine_version": str(manifest.get("min_engine_version") or "2.0.0"),
        "file_count": len(declared_paths),
        "total_bytes": sum(len(extracted[p]) for p in declared_paths),
        "archive_bytes": len(raw_bytes),
        "archive_sha256": archive_sha256,
        "pack_content_hash": str(manifest.get("pack_content_hash") or ""),
        "manifest": manifest,
        "_extracted": extracted,
    }


def _record_quarantine_incident(cdir: Path, source_name: str, reason: str, archive_bytes: int) -> dict[str, Any]:
    qdir = cdir / "packs" / "quarantine"
    qdir.mkdir(parents=True, exist_ok=True)
    safe_base = re.sub(r"[^a-zA-Z0-9_.-]+", "_", source_name or "uploaded_pack")[:48]
    stamp = int(time.time() * 1000) % 10_000_000
    qid = f"{safe_base}_{stamp}"
    rec = {
        "quarantine_id": qid,
        "source_filename": source_name or "uploaded.ssv3pack",
        "reason": reason,
        "archive_bytes": int(archive_bytes),
    }
    (qdir / f"{qid}.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    return rec


def install_ssv3pack(
    raw_bytes: bytes,
    *,
    content_dir: str | Path | None = None,
    source_filename: str = "",
    record_quarantine: bool = True,
) -> dict[str, Any]:
    """Inspect & atomically install a `.ssv3pack` archive, quarantining rejected archives without touching active files."""
    cdir = resolve_content_dir(content_dir)
    try:
        report = inspect_ssv3pack_bytes(raw_bytes, existing_content_dir=cdir)
    except PackQuarantineError as exc:
        if record_quarantine:
            _record_quarantine_incident(cdir, source_filename, str(exc), len(raw_bytes) if isinstance(raw_bytes, (bytes, bytearray)) else 0)
        raise

    extracted: dict[str, bytes] = report.pop("_extracted")
    pack_id = report["pack_id"]
    manifest = report["manifest"]

    # Write all verified files atomically into content/<category>/
    for fentry in manifest["files"]:
        rel_p = str(fentry["path"])
        raw_b = extracted[rel_p]
        dst = cdir / rel_p
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.parent / f".{dst.name}.tmp"
        tmp.write_bytes(raw_b)
        tmp.replace(dst)

    packs_dir = cdir / "packs"
    inst_dir = packs_dir / "installed"
    dis_dir = packs_dir / "disabled" / pack_id
    if dis_dir.is_dir():
        shutil.rmtree(dis_dir, ignore_errors=True)
    packs_dir.mkdir(parents=True, exist_ok=True)
    inst_dir.mkdir(parents=True, exist_ok=True)

    arch_path = packs_dir / f"{pack_id}.ssv3pack"
    tmp_arch = packs_dir / f".{pack_id}.ssv3pack.tmp"
    tmp_arch.write_bytes(bytes(raw_bytes))
    tmp_arch.replace(arch_path)

    inst_record = dict(
        manifest,
        enabled=True,
        archive_filename=f"{pack_id}.ssv3pack",
        archive_bytes=report["archive_bytes"],
        archive_sha256=report["archive_sha256"],
    )
    (inst_dir / f"{pack_id}.json").write_text(json.dumps(inst_record, indent=2) + "\n", encoding="utf-8")

    reg = get_content_registry(cdir)
    reg.reload(force=True)
    return {
        "ok": True,
        "pack_id": pack_id,
        "version": report["version"],
        "file_count": report["file_count"],
        "archive_sha256": report["archive_sha256"],
        "content_hash": reg.content_hash,
        "pack": inst_record,
    }


def set_pack_enabled(pack_id: str, enabled: bool, *, content_dir: str | Path | None = None) -> dict[str, Any]:
    """Enable or disable an installed `.ssv3pack` by moving its files between active overlay & disabled stash."""
    pid = validate_identifier(pack_id, "pack_id")
    cdir = resolve_content_dir(content_dir)
    inst_path = cdir / "packs" / "installed" / f"{pid}.json"
    if not inst_path.is_file():
        raise KeyError(f"unknown_installed_pack:{pid}")

    record = json.loads(inst_path.read_text(encoding="utf-8"))
    cur_enabled = bool(record.get("enabled", True))
    dis_root = cdir / "packs" / "disabled" / pid

    if bool(enabled) == cur_enabled:
        reg = get_content_registry(cdir)
        reg.reload(force=True)
        return {"ok": True, "pack_id": pid, "enabled": cur_enabled, "content_hash": reg.content_hash}

    if not enabled:
        dis_root.mkdir(parents=True, exist_ok=True)
        for fentry in record.get("files") or ():
            rel_p = str(fentry.get("path") or "")
            active_p = cdir / rel_p
            stash_p = dis_root / rel_p
            if active_p.is_file() and not active_p.is_symlink():
                stash_p.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(active_p), str(stash_p))
        record["enabled"] = False
    else:
        for fentry in record.get("files") or ():
            rel_p = str(fentry.get("path") or "")
            active_p = cdir / rel_p
            stash_p = dis_root / rel_p
            if stash_p.is_file() and not stash_p.is_symlink():
                active_p.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(stash_p), str(active_p))
        if dis_root.is_dir():
            shutil.rmtree(dis_root, ignore_errors=True)
        record["enabled"] = True

    inst_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    reg = get_content_registry(cdir)
    reg.reload(force=True)
    return {"ok": True, "pack_id": pid, "enabled": bool(record["enabled"]), "content_hash": reg.content_hash}


def uninstall_pack(pack_id: str, *, content_dir: str | Path | None = None) -> dict[str, Any]:
    """Uninstall a `.ssv3pack` cleanly, removing its active/stashed overlay files and archive."""
    pid = validate_identifier(pack_id, "pack_id")
    cdir = resolve_content_dir(content_dir)
    inst_path = cdir / "packs" / "installed" / f"{pid}.json"
    if not inst_path.is_file():
        raise KeyError(f"unknown_installed_pack:{pid}")

    record = json.loads(inst_path.read_text(encoding="utf-8"))
    for fentry in record.get("files") or ():
        rel_p = str(fentry.get("path") or "")
        active_p = cdir / rel_p
        if active_p.is_file() and not active_p.is_symlink():
            active_p.unlink(missing_ok=True)

    dis_root = cdir / "packs" / "disabled" / pid
    if dis_root.is_dir():
        shutil.rmtree(dis_root, ignore_errors=True)

    arch_p = cdir / "packs" / f"{pid}.ssv3pack"
    arch_p.unlink(missing_ok=True)
    inst_path.unlink(missing_ok=True)

    reg = get_content_registry(cdir)
    reg.reload(force=True)
    return {"ok": True, "uninstalled_pack_id": pid, "content_hash": reg.content_hash}


def get_pack_archive_bytes(pack_id: str, *, content_dir: str | Path | None = None) -> bytes:
    pid = validate_identifier(pack_id, "pack_id")
    cdir = resolve_content_dir(content_dir)
    arch_p = cdir / "packs" / f"{pid}.ssv3pack"
    if not arch_p.is_file() or arch_p.is_symlink():
        raise KeyError(f"pack_archive_not_found:{pid}")
    return arch_p.read_bytes()


def list_packs_status(content_dir: str | Path | None = None) -> dict[str, Any]:
    """Return installed `.ssv3pack` bundles and quarantine incident log."""
    cdir = resolve_content_dir(content_dir)
    reg = ContentRegistry(cdir)
    inst_dir = cdir / "packs" / "installed"
    q_dir = cdir / "packs" / "quarantine"

    installed: list[dict[str, Any]] = []
    if inst_dir.is_dir():
        for p in sorted(inst_dir.glob("*.json")):
            if p.is_file() and not p.is_symlink():
                try:
                    doc = json.loads(p.read_text(encoding="utf-8"))
                    installed.append(doc)
                except Exception:
                    continue

    quarantined_packs: list[dict[str, Any]] = []
    if q_dir.is_dir():
        for p in sorted(q_dir.glob("*.json")):
            if p.is_file() and not p.is_symlink():
                try:
                    quarantined_packs.append(json.loads(p.read_text(encoding="utf-8")))
                except Exception:
                    continue

    return {
        "ok": True,
        "engine_version": _engine_version(),
        "content_hash": reg.content_hash,
        "installed_packs": installed,
        "quarantined_packs": quarantined_packs,
    }


def build_pack_sync_manifest(content_dir: str | Path | None = None) -> dict[str, Any]:
    """Build lightweight server-to-client static metadata parity manifest (`content_hash` + active pack digests)."""
    status = list_packs_status(content_dir)
    active_packs = [
        {
            "pack_id": p["pack_id"],
            "title": p.get("title", p["pack_id"]),
            "version": p.get("version", "1.0.0"),
            "author": p.get("author", ""),
            "file_count": int(p.get("file_count", 0)),
            "archive_bytes": int(p.get("archive_bytes", 0)),
            "archive_sha256": str(p.get("archive_sha256") or ""),
            "pack_content_hash": str(p.get("pack_content_hash") or ""),
            "download_path": f"/api/v2/creator/packs/download/{p['pack_id']}",
        }
        for p in status["installed_packs"]
        if p.get("enabled", True)
    ]
    return {
        "ok": True,
        "engine_version": status["engine_version"],
        "content_hash": status["content_hash"],
        "active_pack_count": len(active_packs),
        "active_packs": active_packs,
    }


def explain_pack_error(raw_error: Any) -> str:
    """Translate strict `.ssv3pack` quarantine/validation codes into plain-English creator messages."""
    msg = str(raw_error or "").strip()
    low = msg.lower()
    if "pack_empty" in low:
        return "Nothing selected — tick at least one custom ship, mission, or item before building a pack."
    if "invalid_pack_semver" in low or "invalid_semver" in low:
        return "Version must use three numbers separated by dots (for example, 1.0.0)."
    if "corrupt_zip_header" in low:
        return "Not a valid .ssv3pack ZIP archive — make sure the file isn't corrupted or renamed."
    if "zip_bomb" in low or "too_large" in low or "exceeds_byte_budget" in low:
        return "Archive rejected by safety size limits (exceeds safe uncompressed size or compression ratio)."
    if "symlink_entry_forbidden" in low:
        return "Archive rejected by security gate: symbolic links inside packs are not allowed."
    if "executable_or_forbidden_file" in low:
        return "Archive rejected by security gate: unexpected or executable files are blocked inside .ssv3pack bundles."
    if "sha256_mismatch" in low or "size_mismatch" in low:
        return "Archive integrity check failed — a file inside the pack does not match the manifest checksum."
    if "missing_pack_manifest_json" in low:
        return "Invalid pack — missing required pack_manifest.json at the archive root."
    return msg or "Pack operation rejected by validator."
