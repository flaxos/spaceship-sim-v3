"""Generate 40 crisp 24x24 aerospace SVG vector icons under cockpit/assets/icons/ (Sprint 40 / ADR-044)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICONS_DIR = ROOT / "cockpit" / "assets" / "icons"

SVG_HEAD = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
    'viewBox="0 0 24 24" fill="none" stroke="{stroke}" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round">'
)

ICONS: dict[str, tuple[str, str]] = {
    # Weapons & Tactical (10)
    "railgun": ("#ffb275", '<path d="M3 14h12l6-2-6-2H3z"/><path d="M7 7v3m0 4v3m4-10v3m0 4v3"/>'),
    "torpedo": ("#fd826b", '<path d="M4 12h11l5-2-2 2 2 2-5-2H4z"/><path d="M7 9l-3-2v10l3-2"/>'),
    "pdc_arc": ("#8de4dd", '<path d="M5 17a9 9 0 0 1 14 0"/><circle cx="12" cy="17" r="2.5"/><path d="M12 14.5V6m-4 4l4-4 4 4"/>'),
    "countermeasure": ("#fff1b9", '<circle cx="12" cy="12" r="2"/><path d="M12 3v4m0 10v4M3 12h4m10 0h4M5.6 5.6l2.8 2.8m7.2 7.2 2.8 2.8m0-12.8-2.8 2.8m-7.2 7.2-2.8 2.8"/>'),
    "target_lock": ("#fd826b", '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/><circle cx="12" cy="12" r="3"/>'),
    "boresight": ("#62f5a8", '<circle cx="12" cy="12" r="7"/><path d="M12 2v4m0 12v4M2 12h4m12 0h4"/><circle cx="12" cy="12" r="1.2" fill="#62f5a8"/>'),
    "radar_ping": ("#7ce8ff", '<circle cx="12" cy="12" r="9" opacity="0.45"/><circle cx="12" cy="12" r="5" opacity="0.75"/><path d="M12 12l6-6"/><circle cx="12" cy="12" r="1.5" fill="#7ce8ff"/>'),
    "jammer": ("#b3a1de", '<path d="M6 18L18 6"/><path d="M4 12a8 8 0 0 1 8-8m8 8a8 8 0 0 1-8 8"/><path d="M7 12a5 5 0 0 1 5-5m5 5a5 5 0 0 1-5 5"/>'),
    "iff_transponder": ("#8de4dd", '<polygon points="12,3 21,12 12,21 3,12"/><circle cx="12" cy="12" r="2.4"/>'),
    "alert_red": ("#ff4c44", '<path d="M12 3L21 19H3Z"/><path d="M12 9v4"/><circle cx="12" cy="16.2" r="0.9" fill="#ff4c44"/>'),
    # Engineering & Ship Systems (14)
    "reactor": ("#62f5a8", '<circle cx="12" cy="12" r="3"/><ellipse cx="12" cy="12" rx="9" ry="4"/><ellipse cx="12" cy="12" rx="9" ry="4" transform="rotate(60 12 12)"/><ellipse cx="12" cy="12" rx="9" ry="4" transform="rotate(120 12 12)"/>'),
    "bus_power": ("#7ce8ff", '<polygon points="13,2 5,13 11,13 10,22 19,10 13,10"/>'),
    "radiator": ("#ffb275", '<rect x="3" y="5" width="18" height="14" rx="1.5"/><path d="M7 5v14m5-14v14m5-14v14"/>'),
    "thermal": ("#fd826b", '<path d="M14 14.8V5a2 2 0 1 0-4 0v9.8a4 4 0 1 0 4 0Z"/><circle cx="12" cy="17.5" r="1.6" fill="#fd826b"/>'),
    "fuel_dv": ("#8de4dd", '<path d="M7 4h10v16H7z"/><path d="M7 12h10M10 8h4M10 16h4"/>'),
    "rcs_thruster": ("#7ce8ff", '<path d="M12 3l3 5H9l3-5Zm0 18l3-5H9l3 5ZM3 12l5-3v6l-5-3Zm18 0l-5-3v6l5-3Z"/>'),
    "breach_vac": ("#ff4c44", '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M9 5l3 5-2 4 4 5"/>'),
    "fire_hazard": ("#ffb275", '<path d="M12 3c3 4 6 6.5 6 11a6 6 0 1 1-12 0c0-3 1.8-5.5 4-7.5 0 2 1 3 2 3.5 0-2.5 0-5 0-7Z"/>'),
    "repair_patch": ("#62f5a8", '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L4 17l3 3 5.3-5.3a4 4 0 0 0 5.4-5.4l-2.3 2.3-2.8-2.8 2.1-2.5Z"/>'),
    "dock_collar": ("#8de4dd", '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><path d="M12 2v4m0 12v4M2 12h4m12 0h4"/>'),
    "tether_winch": ("#ffb275", '<circle cx="6" cy="12" r="3"/><circle cx="18" cy="12" r="3"/><path d="M9 12h6M12 9v6"/>'),
    "juice_inject": ("#62f5a8", '<path d="M18 3l3 3-9 9-4 1 1-4 9-9Z"/><path d="M14 7l3 3M5 19l-2 2"/>'),
    "overdrive": ("#b3a1de", '<path d="M4 17l6-10 4 6 6-8"/><path d="M15 5h5v5"/>'),
    "cut_power": ("#ff4c44", '<path d="M12 3v9"/><path d="M6.8 6.8a8 8 0 1 0 10.4 0"/>'),
    # Helm, Navigation & Comms (9)
    "helm_nav": ("#8de4dd", '<circle cx="12" cy="12" r="9"/><polygon points="12,5 15,15 12,13 9,15"/>'),
    "course_plot": ("#7ce8ff", '<circle cx="5" cy="18" r="2"/><circle cx="12" cy="8" r="2"/><circle cx="19" cy="13" r="2"/><path d="M6.4 16.4L10.8 9.6M13.6 9.2L17.4 11.8"/>'),
    "waypoint": ("#ffb275", '<polygon points="12,3 20,12 12,21 4,12"/><circle cx="12" cy="12" r="1.8" fill="#ffb275"/>'),
    "orbit_ring": ("#8de4dd", '<circle cx="12" cy="12" r="4"/><ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(-24 12 12)"/>'),
    "sector_gate": ("#b3a1de", '<polygon points="12,2 20,7 20,17 12,22 4,17 4,7"/><circle cx="12" cy="12" r="3"/>'),
    "comms_hail": ("#8de4dd", '<path d="M4 17V7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H9l-5 3Z"/><path d="M8 10h8M8 13h5"/>'),
    "black_box": ("#ffb275", '<rect x="4" y="6" width="16" height="12" rx="2"/><path d="M8 10h8M8 14h4"/><circle cx="16" cy="14" r="1" fill="#ffb275"/>'),
    "command_c2": ("#ffb275", '<polygon points="12,3 15,9 21,9 16,13 18,20 12,16 6,20 8,13 3,9 9,9"/>'),
    "watch_officer": ("#62f5a8", '<circle cx="12" cy="8" r="3.5"/><path d="M5 20a7 7 0 0 1 14 0"/>'),
    # Controls, Menu & Replay (7)
    "vkb_stick": ("#ffb275", '<rect x="6" y="17" width="12" height="4" rx="1"/><path d="M12 17V7"/><path d="M9 11l3-6 3 6"/>'),
    "vkb_throttle": ("#8de4dd", '<rect x="5" y="17" width="14" height="4" rx="1"/><path d="M9 17l3-8 5-2"/><path d="M14 5l4 3"/>'),
    "vision_fow": ("#b3a1de", '<path d="M2 12s4-6 10-6 10 6 10 6-4 6-10 6-10-6-10-6Z"/><circle cx="12" cy="12" r="2.5"/><path d="M4 20L20 4"/>'),
    "vision_true": ("#62f5a8", '<path d="M2 12s4-6 10-6 10 6 10 6-4 6-10 6-10-6-10-6Z"/><circle cx="12" cy="12" r="2.8"/>'),
    "camera_eye": ("#7ce8ff", '<rect x="3" y="7" width="13" height="10" rx="2"/><polygon points="16,10 21,7 21,17 16,14"/>'),
    "settings_gear": ("#c8d3e6", '<circle cx="12" cy="12" r="3.2"/><path d="M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6l1.5 1.5m9.8 9.8 1.5 1.5m0-12.8-1.5 1.5M7.1 16.9l-1.5 1.5"/>'),
    "drydock_hull": ("#ffb275", '<path d="M3 13l5-5h9l4 4-4 4H8l-5-3Z"/><path d="M9 8V5m6 3V5M9 16v3m6-3v3"/>'),
}


def build_all() -> list[Path]:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, (stroke, body) in sorted(ICONS.items()):
        p = ICONS_DIR / f"{name}.svg"
        p.write_text(SVG_HEAD.format(stroke=stroke) + body + "</svg>\n", encoding="utf-8")
        written.append(p)
    return written


if __name__ == "__main__":
    out = build_all()
    print(f"Generated {len(out)} SVG icons under {ICONS_DIR}")
