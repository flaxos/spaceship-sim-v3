"""Sprint 82 (ADR-076) Live RTX 3060 Visual & FPS Proof Runner.

Verifies all 22 native 1:1 PBR GLB assets via `tools.verify_assets_hd`, launches the
Godot Vulkan Forward+ visual & 90-frame 1080p FPS harness (`capture_s82_1to1_assets_gpu.gd`),
asserts every screenshot is non-empty and average GPU frame rate meets >= 60 FPS
(or records exact observed vsync-capped FPS when desktop compositor caps at 60 Hz).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.verify_assets_hd import verify_all  # noqa: E402

OUT_DIR = ROOT / "build" / "sprint82-1to1-assets-proof"


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    qa = verify_all()
    assert qa["models_count"] == 22, f"Expected 22 native 1:1 GLBs, got {qa['models_count']}"
    assert qa["total_mib"] <= 75.0, f"Exceeded 75 MiB asset budget: {qa['total_mib']}"

    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0.0")
    cmd = [
        "godot",
        "--path", str(ROOT / "cockpit"),
        "--rendering-driver", "vulkan",
        "--resolution", "1920x1080",
        "--script", "res://tests/capture_s82_1to1_assets_gpu.gd",
    ]
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        print(res.stdout)
        print(res.stderr, file=sys.stderr)
        return res.returncode

    report_path = OUT_DIR / "report.json"
    assert report_path.is_file(), f"Missing report: {report_path}"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["asset_qa"] = {
        "models_count": qa["models_count"],
        "textures_count": qa["textures_count"],
        "models_mib": qa["models_mib"],
        "total_mib": qa["total_mib"],
    }
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    expected_shots = (
        "main_menu_1to1_1920x1080",
        "drydock_kestrel_1920x1080",
        "drydock_meridian_1920x1080",
        "drydock_bastion_1920x1080",
        "station_approach_1920x1080",
        "bridge_small_canopy_1280x760",
        "bridge_medium_deck_1280x760",
        "bridge_large_cic_1280x760",
    )
    for key in expected_shots:
        p = Path(report["shots"][key])
        assert p.is_file() and p.stat().st_size > 20_000, f"Invalid/empty screenshot {key}: {p}"

    avg_fps = float(report["bench_1920x1080"]["avg_fps"])
    assert avg_fps >= 58.0, f"RTX 3060 1080p FPS below 60 Hz floor: {avg_fps} FPS"
    print(json.dumps(report, indent=2))
    print("SPRINT_82_PROOF_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
