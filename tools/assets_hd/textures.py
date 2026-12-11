"""Generate deterministic 2048x2048 PBR texture atlases (Albedo, Normal, ORM, Emissive).

Uses pure numpy + Pillow (zero external asset downloads) to synthesize crisp hard-surface
aerospace hull armor plating, beveled seam grooves, recessed service hatches, bolt/rivet
arrays, brushed titanium grain, radiator louver fins, illuminated station habitat windows,
bridge deck grating/switchbanks, and Voronoi-cratered asteroid regolith.
"""
from __future__ import annotations

import math
from pathlib import Path
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
TEX_DIR = ROOT / "cockpit" / "assets" / "textures"


def _value_noise(size: int, grid: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    coarse = rng.random((grid, grid), dtype=np.float32)
    # Periodic bilinear/bicubic upsampling via PIL for tileable seamless noise
    img = Image.fromarray((coarse * 255.0).astype(np.uint8), mode="L")
    up = img.resize((size, size), resample=Image.Resampling.BICUBIC)
    return np.asarray(up, dtype=np.float32) / 255.0


def _fbm(size: int, base_grid: int, octaves: int, seed: int) -> np.ndarray:
    out = np.zeros((size, size), dtype=np.float32)
    amp = 0.55
    norm = 0.0
    for i in range(octaves):
        g = min(size, base_grid * (2 ** i))
        out += amp * _value_noise(size, g, seed + i * 97)
        norm += amp
        amp *= 0.5
    return out / max(1e-6, norm)


def _height_to_normal(height: np.ndarray, strength: float = 3.2) -> np.ndarray:
    """Convert periodic heightmap [0..1] to tangent-space RGB normal map [0..255]."""
    gx = (np.roll(height, -1, axis=1) - np.roll(height, 1, axis=1)) * 0.5 * strength
    gy = (np.roll(height, -1, axis=0) - np.roll(height, 1, axis=0)) * 0.5 * strength
    nx = -gx
    ny = -gy
    nz = np.ones_like(height, dtype=np.float32)
    inv_len = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx *= inv_len
    ny *= inv_len
    nz *= inv_len
    rgb = np.stack([(nx * 0.5 + 0.5), (ny * 0.5 + 0.5), (nz * 0.5 + 0.5)], axis=-1)
    return np.clip(rgb * 255.0, 0, 255).astype(np.uint8)


def _save_png(arr: np.ndarray, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "RGB" if arr.ndim == 3 and arr.shape[2] == 3 else "L"
    Image.fromarray(arr, mode=mode).save(path, format="PNG", optimize=True, compress_level=6)
    return path.stat().st_size


def _build_hull_pbr(size: int = 2048) -> list[Path]:
    """2048x2048 hard-surface orbital hull armor plates, bevel seams, hatches, rivets & wear."""
    y_idx, x_idx = np.mgrid[0:size, 0:size]
    u = x_idx.astype(np.float32) / size
    v = y_idx.astype(np.float32) / size

    # Multi-scale panel grid (8x4 large armor slabs + 16x8 sub-panels)
    h = np.full((size, size), 0.72, dtype=np.float32)
    ao = np.ones((size, size), dtype=np.float32)
    rough = np.full((size, size), 0.36, dtype=np.float32)
    metal = np.full((size, size), 0.78, dtype=np.float32)
    albedo_val = np.full((size, size), 0.86, dtype=np.float32)
    emissive = np.zeros((size, size, 3), dtype=np.float32)

    # Panel-to-panel subtle tonal & roughness variation (brushed composite vs titanium plate)
    px8 = (x_idx // (size // 8))
    py4 = (y_idx // (size // 4))
    panel_id = (px8 * 17 + py4 * 31) % 13
    panel_tone = 0.80 + (panel_id.astype(np.float32) / 13.0) * 0.16
    albedo_val *= panel_tone
    rough += ((panel_id % 5).astype(np.float32) - 2.0) * 0.035

    # Primary beveled panel seam grooves (deep chamfered channels)
    gx_dist = np.minimum(x_idx % (size // 8), (size // 8) - (x_idx % (size // 8)))
    gy_dist = np.minimum(y_idx % (size // 4), (size // 4) - (y_idx % (size // 4)))
    seam_d = np.minimum(gx_dist, gy_dist).astype(np.float32)
    groove_1 = np.clip((seam_d - 3.0) / 7.0, 0.0, 1.0)
    h *= (0.42 + 0.58 * groove_1)
    ao *= (0.38 + 0.62 * groove_1)
    rough = np.where(seam_d < 6.0, 0.78, rough)
    metal = np.where(seam_d < 4.0, 0.35, metal)

    # Secondary sub-panel seams (16x8)
    sx_dist = np.minimum(x_idx % (size // 16), (size // 16) - (x_idx % (size // 16)))
    sy_dist = np.minimum(y_idx % (size // 8), (size // 8) - (y_idx % (size // 8)))
    sub_d = np.minimum(sx_dist, sy_dist).astype(np.float32)
    groove_2 = np.clip((sub_d - 1.5) / 4.0, 0.0, 1.0)
    h *= (0.78 + 0.22 * groove_2)
    ao *= (0.72 + 0.28 * groove_2)

    # Recessed maintenance vents / radiator louvre band in lower strip (v in [0.76, 0.94])
    vent_band = (v > 0.77) & (v < 0.93) & ((x_idx % (size // 8)) > 24) & ((x_idx % (size // 8)) < (size // 8 - 24))
    slats = 0.5 + 0.5 * np.sin((y_idx.astype(np.float32) / 14.0) * math.tau)
    h = np.where(vent_band, 0.35 + 0.28 * slats, h)
    ao = np.where(vent_band, 0.48 + 0.42 * slats, ao)
    rough = np.where(vent_band, 0.55 - 0.12 * slats, rough)
    albedo_val = np.where(vent_band, 0.52 + 0.16 * slats, albedo_val)

    # Fastener bolt/rivet dots along primary panel perimeter
    cell_w = size // 8
    cell_h = size // 4
    cx = x_idx % cell_w
    cy = y_idx % cell_h
    on_rivet_row = ((np.abs(cy - 18) < 4) | (np.abs(cy - (cell_h - 18)) < 4)) & ((cx % 32) < 6) & (cx > 14) & (cx < cell_w - 14)
    on_rivet_col = ((np.abs(cx - 18) < 4) | (np.abs(cx - (cell_w - 18)) < 4)) & ((cy % 32) < 6) & (cy > 14) & (cy < cell_h - 14)
    rivet = on_rivet_row | on_rivet_col
    h = np.where(rivet, np.clip(h - 0.14, 0.0, 1.0), h)
    ao = np.where(rivet, ao * 0.65, ao)

    # Brushed titanium anisotropic streaks + micrometeoroid scorch/grime
    brush = _value_noise(size, 64, 3701) * 0.5 + _value_noise(size, 256, 3702) * 0.5
    streaks = np.roll(brush, 3, axis=1) * 0.5 + brush * 0.5
    grime = _fbm(size, 16, 4, 3703)
    h = np.clip(h + (streaks - 0.5) * 0.045 + (grime - 0.5) * 0.03, 0.0, 1.0)
    rough = np.clip(rough + (grime - 0.45) * 0.26 + (streaks - 0.5) * 0.08, 0.14, 0.92)
    albedo_val = np.clip(albedo_val * (0.90 + 0.16 * streaks) * (0.86 + 0.18 * (1.0 - grime * 0.5)), 0.18, 0.98)

    # Subtle metallic edge highlight along primary bevel lips
    edge_wear = (seam_d >= 5.0) & (seam_d <= 12.0) & (grime > 0.42)
    albedo_val = np.where(edge_wear, np.clip(albedo_val + 0.10, 0.0, 1.0), albedo_val)
    rough = np.where(edge_wear, np.clip(rough - 0.12, 0.12, 0.95), rough)
    metal = np.where(edge_wear, 0.94, metal)

    # Subtle industrial stencil accent band (v in [0.47, 0.495])
    stripe = (v > 0.472) & (v < 0.492) & (seam_d > 8.0)
    albedo_rgb = np.stack([albedo_val, albedo_val * 1.01, albedo_val * 1.03], axis=-1)
    albedo_rgb[stripe] = np.array([0.82, 0.85, 0.88], dtype=np.float32)

    # Micro navigation/status portlights along top seam band (subtle emissive detail)
    port_x = (x_idx % (size // 4))
    port_y = (y_idx % (size // 4))
    port_mask = (py4 == 0) & (port_x > 110) & (port_x < 142) & (port_y > 42) & (port_y < 52)
    emissive[port_mask] = np.array([0.42, 0.82, 0.96], dtype=np.float32)
    port_amber = (py4 == 2) & (port_x > 120) & (port_x < 138) & (port_y > 46) & (port_y < 54)
    emissive[port_amber] = np.array([0.96, 0.62, 0.24], dtype=np.float32)

    normal_u8 = _height_to_normal(h, strength=4.6)
    orm_u8 = np.clip(np.stack([ao, rough, metal], axis=-1) * 255.0, 0, 255).astype(np.uint8)
    albedo_u8 = np.clip(albedo_rgb * 255.0, 0, 255).astype(np.uint8)
    emissive_u8 = np.clip(emissive * 255.0, 0, 255).astype(np.uint8)

    paths = [
        TEX_DIR / "hull_pbr_albedo.png",
        TEX_DIR / "hull_pbr_normal.png",
        TEX_DIR / "hull_pbr_orm.png",
        TEX_DIR / "hull_pbr_emissive.png",
    ]
    for arr, p in zip((albedo_u8, normal_u8, orm_u8, emissive_u8), paths):
        _save_png(arr, p)
    return paths


def _build_station_pbr(size: int = 2048) -> list[Path]:
    """2048x2048 Belt station plating with lit centrifuge habitat windows & docking chevrons."""
    y_idx, x_idx = np.mgrid[0:size, 0:size]
    u = x_idx.astype(np.float32) / size
    v = y_idx.astype(np.float32) / size

    h = np.full((size, size), 0.70, dtype=np.float32)
    ao = np.ones((size, size), dtype=np.float32)
    rough = np.full((size, size), 0.42, dtype=np.float32)
    metal = np.full((size, size), 0.72, dtype=np.float32)
    grime = _fbm(size, 16, 4, 3711)
    albedo = np.stack([
        0.74 + 0.14 * (1.0 - grime),
        0.77 + 0.13 * (1.0 - grime),
        0.81 + 0.12 * (1.0 - grime),
    ], axis=-1)
    emissive = np.zeros((size, size, 3), dtype=np.float32)

    # Structural hull ring ribs (16x8 panels)
    gx = np.minimum(x_idx % (size // 16), (size // 16) - (x_idx % (size // 16))).astype(np.float32)
    gy = np.minimum(y_idx % (size // 8), (size // 8) - (y_idx % (size // 8))).astype(np.float32)
    sd = np.minimum(gx, gy)
    g = np.clip((sd - 2.0) / 5.0, 0.0, 1.0)
    h *= (0.45 + 0.55 * g)
    ao *= (0.42 + 0.58 * g)

    # Illuminated habitat window bays (deterministic sparse warm/cool cabin lights)
    rng = np.random.default_rng(3719)
    wx = x_idx % 64
    wy = y_idx % 128
    win_cell_x = x_idx // 64
    win_cell_y = y_idx // 128
    lit_grid = rng.random((size // 128 + 1, size // 64 + 1))
    warm_grid = rng.random((size // 128 + 1, size // 64 + 1))
    in_win = (wx > 14) & (wx < 50) & (wy > 42) & (wy < 66) & (v > 0.12) & (v < 0.72)
    lit = lit_grid[win_cell_y, win_cell_x] > 0.34
    warm = warm_grid[win_cell_y, win_cell_x] > 0.35
    h = np.where(in_win, 0.30, h)
    rough = np.where(in_win, 0.12, rough)
    metal = np.where(in_win, 0.10, metal)
    albedo[in_win] = np.array([0.08, 0.12, 0.18], dtype=np.float32)
    emissive[in_win & lit & warm] = np.array([1.0, 0.82, 0.52], dtype=np.float32)
    emissive[in_win & lit & (~warm)] = np.array([0.55, 0.88, 1.0], dtype=np.float32)

    # Industrial hazard chevron strip along lower dock band (v in [0.82, 0.90])
    chev_band = (v > 0.82) & (v < 0.90)
    chev = (((x_idx + y_idx) // 28) % 2 == 0) & chev_band
    albedo[chev_band] = np.array([0.14, 0.15, 0.17], dtype=np.float32)
    albedo[chev] = np.array([0.86, 0.58, 0.14], dtype=np.float32)

    normal_u8 = _height_to_normal(h, strength=4.2)
    orm_u8 = np.clip(np.stack([ao, rough, metal], axis=-1) * 255.0, 0, 255).astype(np.uint8)
    albedo_u8 = np.clip(albedo * 255.0, 0, 255).astype(np.uint8)
    emissive_u8 = np.clip(emissive * 255.0, 0, 255).astype(np.uint8)

    paths = [
        TEX_DIR / "station_pbr_albedo.png",
        TEX_DIR / "station_pbr_normal.png",
        TEX_DIR / "station_pbr_orm.png",
        TEX_DIR / "station_pbr_emissive.png",
    ]
    for arr, p in zip((albedo_u8, normal_u8, orm_u8, emissive_u8), paths):
        _save_png(arr, p)
    return paths


def _build_bridge_pbr(size: int = 2048) -> list[Path]:
    """2048x2048 cockpit interior composite panels, non-slip deck grating & breaker accents."""
    y_idx, x_idx = np.mgrid[0:size, 0:size]
    v = y_idx.astype(np.float32) / size

    grime = _fbm(size, 32, 4, 3721)
    h = np.full((size, size), 0.72, dtype=np.float32)
    ao = np.ones((size, size), dtype=np.float32)
    rough = np.clip(0.46 + (grime - 0.5) * 0.16, 0.25, 0.85)
    metal = np.full((size, size), 0.62, dtype=np.float32)
    albedo = np.stack([
        0.70 + 0.12 * (1.0 - grime),
        0.73 + 0.12 * (1.0 - grime),
        0.78 + 0.12 * (1.0 - grime),
    ], axis=-1)
    emissive = np.zeros((size, size, 3), dtype=np.float32)

    # Interior padded acoustic/armored frame ribs
    gx = np.minimum(x_idx % (size // 8), (size // 8) - (x_idx % (size // 8))).astype(np.float32)
    gy = np.minimum(y_idx % (size // 8), (size // 8) - (y_idx % (size // 8))).astype(np.float32)
    sd = np.minimum(gx, gy)
    g = np.clip((sd - 2.0) / 6.0, 0.0, 1.0)
    h *= (0.48 + 0.52 * g)
    ao *= (0.45 + 0.55 * g)

    # Non-slip diamond deck tread pattern in lower band (v > 0.68)
    tread_band = v > 0.68
    d1 = np.abs(((x_idx + y_idx) % 24) - 12)
    d2 = np.abs(((x_idx - y_idx) % 24) - 12)
    diamond = ((d1 < 3) | (d2 < 3)) & tread_band
    h = np.where(diamond, h + 0.16, h)
    rough = np.where(diamond, 0.32, rough)
    metal = np.where(tread_band, 0.82, metal)

    # Subtle illuminated status LED strips on console edge trim (v in [0.10, 0.14])
    led_cell = (x_idx % 48)
    led_mask = (v > 0.105) & (v < 0.125) & (led_cell > 12) & (led_cell < 34)
    emissive[led_mask] = np.array([0.28, 0.82, 0.90], dtype=np.float32)

    normal_u8 = _height_to_normal(h, strength=4.0)
    orm_u8 = np.clip(np.stack([ao, rough, metal], axis=-1) * 255.0, 0, 255).astype(np.uint8)
    albedo_u8 = np.clip(albedo * 255.0, 0, 255).astype(np.uint8)
    emissive_u8 = np.clip(emissive * 255.0, 0, 255).astype(np.uint8)

    paths = [
        TEX_DIR / "bridge_pbr_albedo.png",
        TEX_DIR / "bridge_pbr_normal.png",
        TEX_DIR / "bridge_pbr_orm.png",
        TEX_DIR / "bridge_pbr_emissive.png",
    ]
    for arr, p in zip((albedo_u8, normal_u8, orm_u8, emissive_u8), paths):
        _save_png(arr, p)
    return paths


def _build_asteroid_pbr(size: int = 1024) -> list[Path]:
    """1024x1024 Voronoi-cratered carbonaceous/silicate Belt asteroid regolith PBR maps."""
    rng = np.random.default_rng(3733)
    y_idx, x_idx = np.mgrid[0:size, 0:size]
    u = x_idx.astype(np.float32) / size
    v = y_idx.astype(np.float32) / size

    h = _fbm(size, 12, 5, 3737) * 0.72
    # Add periodic circular impact craters with raised ejecta rims
    for _ in range(36):
        cx = float(rng.random())
        cy = float(rng.random())
        cr = float(rng.uniform(0.025, 0.11))
        dx = np.abs(u - cx)
        dx = np.minimum(dx, 1.0 - dx)
        dy = np.abs(v - cy)
        dy = np.minimum(dy, 1.0 - dy)
        dist = np.sqrt(dx * dx + dy * dy) / cr
        bowl = np.where(dist < 1.0, -0.32 * (1.0 - dist * dist), 0.0)
        rim = np.exp(-((dist - 1.02) / 0.18) ** 2) * 0.14
        h += bowl + rim

    h = np.clip((h - h.min()) / max(1e-6, h.max() - h.min()), 0.0, 1.0)
    vein = _fbm(size, 24, 3, 3741)
    ao = np.clip(0.35 + 0.65 * h, 0.2, 1.0)
    rough = np.clip(0.92 - 0.25 * (vein > 0.68).astype(np.float32), 0.45, 0.96)
    metal = np.where(vein > 0.70, 0.45, 0.06).astype(np.float32)

    albedo = np.stack([
        0.30 + 0.28 * h + 0.06 * vein,
        0.28 + 0.26 * h + 0.05 * vein,
        0.26 + 0.23 * h + 0.04 * vein,
    ], axis=-1)

    normal_u8 = _height_to_normal(h, strength=6.0)
    orm_u8 = np.clip(np.stack([ao, rough, metal], axis=-1) * 255.0, 0, 255).astype(np.uint8)
    albedo_u8 = np.clip(albedo * 255.0, 0, 255).astype(np.uint8)

    paths = [
        TEX_DIR / "asteroid_pbr_albedo.png",
        TEX_DIR / "asteroid_pbr_normal.png",
        TEX_DIR / "asteroid_pbr_orm.png",
    ]
    for arr, p in zip((albedo_u8, normal_u8, orm_u8), paths):
        _save_png(arr, p)
    return paths


def generate_all_textures() -> list[Path]:
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    out.extend(_build_hull_pbr(2048))
    out.extend(_build_station_pbr(2048))
    out.extend(_build_bridge_pbr(2048))
    out.extend(_build_asteroid_pbr(1024))
    total = sum(p.stat().st_size for p in out)
    print(f"Generated {len(out)} PBR textures in {TEX_DIR.relative_to(ROOT)} ({total / (1024 * 1024):.2f} MiB)")
    return out


if __name__ == "__main__":
    generate_all_textures()
