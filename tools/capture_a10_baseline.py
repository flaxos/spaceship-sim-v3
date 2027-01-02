"""Capture reproducible before/after visual & DOM usability baselines for A10.

Runs against an isolated disposable seed-2026 Sol universe in /dev/shm (never
touches the live PU or user saves). Captures matched viewports in headless
Chrome and records objective DOM metrics (font sizes, touch target sizes,
ALL-CAPS labels, raw entity IDs, and 2-second glance text).

Usage:
    python3 -m tools.capture_a10_baseline --out docs/persistent/a10_inventory/baseline
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import shutil
import tempfile
from typing import Any

from PIL import Image

from flight_lab.universe import ceres_world
from tests.test_ls02_freight_economy_and_career_depth import _make_gateway
from tools.tactical_browser_smoke import chrome

ROOT = Path(__file__).resolve().parents[1]
SHIP = "hesper_01"


def _optimize_png(path: Path) -> int:
    img = Image.open(path).convert("RGB")
    quant = img.quantize(colors=128, method=Image.Quantize.MEDIANCUT)
    quant.save(path, format="PNG", optimize=True)
    return path.stat().st_size


async def _collect_dom_metrics(browser: Any) -> dict[str, Any]:
    return await browser.evaluate("""(() => {
        const bodyStyle = getComputedStyle(document.body);
        const btns = [...document.querySelectorAll('button')].filter(b => {
            const r = b.getBoundingClientRect();
            const s = getComputedStyle(b);
            return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
        });
        const btnHeights = btns.map(b => Math.round(b.getBoundingClientRect().height));
        const btnFonts = btns.map(b => parseFloat(getComputedStyle(b).fontSize) || 0);
        const allCapsBtns = btns.filter(b => {
            const t = (b.textContent || '').trim();
            return t.length >= 4 && /[A-Z]/.test(t) && t === t.toUpperCase();
        }).map(b => (b.textContent || '').trim());
        const visibleText = (document.body.innerText || '').slice(0, 2000);
        const rawIdHits = (visibleText.match(/\\b(hesper_01|ceres_low_depot|ceres_high_depot|epstein_torch|ctr_[a-z0-9_]+)\\b/gi) || []);
        const missionCard = (document.getElementById('puMissionCard')?.innerText || '').trim().slice(0, 240);
        const topBar = (document.querySelector('header, .pu-topbar, .topbar')?.innerText || '').trim().slice(0, 240);
        return {
            viewport: { w: window.innerWidth, h: window.innerHeight },
            body_font_px: parseFloat(bodyStyle.fontSize) || 0,
            body_font_family: bodyStyle.fontFamily,
            visible_button_count: btns.length,
            buttons_below_48px: btnHeights.filter(h => h < 48).length,
            buttons_below_44px: btnHeights.filter(h => h < 44).length,
            min_button_height_px: btnHeights.length ? Math.min(...btnHeights) : 0,
            min_button_font_px: btnFonts.length ? Math.min(...btnFonts) : 0,
            all_caps_button_count: allCapsBtns.length,
            all_caps_sample: allCapsBtns.slice(0, 15),
            raw_id_hits_in_first_2000_chars: rawIdHits.slice(0, 12),
            horizontal_overflow_px: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
            top_bar_preview: topBar,
            mission_card_preview: missionCard,
        };
    })()""")


async def capture(out_dir: Path, label: str) -> dict[str, Any]:
    chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if not chrome_bin:
        raise RuntimeError("No Chromium/Chrome binary found on PATH")

    out_dir.mkdir(parents=True, exist_ok=True)
    shm_root = Path("/dev/shm") if Path("/dev/shm").is_dir() else None
    with tempfile.TemporaryDirectory(prefix="a10-capture-", dir=shm_root) as td:
        tmp = Path(td)
        db = tmp / "sol_seed2026.db"
        world, creds = ceres_world.create_sol_universe(
            db, seed=2026, starter_drive="epstein_torch", npc_count=4,
        )
        world.runtime.start()
        gateway = _make_gateway(world)
        await gateway.start()
        base = f"http://127.0.0.1:{gateway.bound_port}"
        cap = creds["accounts"]["captain"]["token"]
        metrics: dict[str, Any] = {
            "label": label,
            "seed": 2026,
            "ship": SHIP,
            "captures": {},
            "console_errors": [],
        }
        try:
            async with chrome(chrome_bin, tmp, "a10-cap") as browser:
                # 1. Desktop 1440x900 (Simple mode, Hesper docked at Ceres Low)
                await browser.call(
                    "Emulation.setDeviceMetricsOverride",
                    width=1440, height=900, deviceScaleFactor=1, mobile=False,
                )
                await browser.navigate(f"{base}/universe#token={cap}&ship={SHIP}")
                await browser.wait(
                    "document.getElementById('puStreamPill')?.textContent?.trim().length > 0",
                    "stream status populated",
                )
                await asyncio.sleep(0.5)
                p1 = out_dir / f"{label}_desktop_1440_bridge.png"
                await browser.screenshot(p1)
                sz1 = _optimize_png(p1)
                m1 = await _collect_dom_metrics(browser)
                m1["file"] = p1.name
                m1["bytes"] = sz1
                metrics["captures"]["desktop_1440_bridge"] = m1

                # 2. Desktop 1280x720 (Route planner with live transfer candidates to Ceres High)
                await browser.call(
                    "Emulation.setDeviceMetricsOverride",
                    width=1280, height=720, deviceScaleFactor=1, mobile=False,
                )
                await browser.evaluate("""(() => {
                    const sel = document.getElementById('puDestSelect');
                    if (sel) {
                        for (const o of sel.options) {
                            if (o.value === 'ceres_high_depot') { sel.value = o.value; break; }
                        }
                        sel.dispatchEvent(new Event('change', { bubbles: true }));
                    }
                    const btn = document.getElementById('puPlanBtn');
                    if (btn) btn.click();
                    return true;
                })()""")
                await browser.wait(
                    "!document.getElementById('puApproveBtn')?.disabled || document.getElementById('puPlanList')?.innerText?.includes('Ceres')",
                    "transfer candidates rendered",
                )
                await asyncio.sleep(0.4)
                p2 = out_dir / f"{label}_desktop_1280_route.png"
                await browser.screenshot(p2)
                sz2 = _optimize_png(p2)
                m2 = await _collect_dom_metrics(browser)
                m2["file"] = p2.name
                m2["bytes"] = sz2
                metrics["captures"]["desktop_1280_route"] = m2

                # 3. Phone Portrait 390x844 (Emulated mobile touch)
                await browser.call(
                    "Emulation.setDeviceMetricsOverride",
                    width=390, height=844, deviceScaleFactor=2, mobile=True,
                )
                await browser.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
                await browser.navigate(f"{base}/universe#token={cap}&ship={SHIP}")
                await browser.wait(
                    "document.getElementById('puStreamPill')?.textContent?.trim().length > 0",
                    "mobile stream status populated",
                )
                await asyncio.sleep(0.5)
                p3 = out_dir / f"{label}_phone_390_portrait.png"
                await browser.screenshot(p3)
                sz3 = _optimize_png(p3)
                m3 = await _collect_dom_metrics(browser)
                m3["file"] = p3.name
                m3["bytes"] = sz3
                metrics["captures"]["phone_390_portrait"] = m3

                metrics["console_errors"] = list(browser.errors)
        finally:
            await gateway.close()
            if hasattr(world, "close"):
                world.close()

    metrics_path = out_dir / f"{label}_metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Capture matched A10 before/after Chrome visual baselines")
    parser.add_argument("--out", default="docs/persistent/a10_inventory/baseline", help="Output directory")
    parser.add_argument("--label", default="before", help="Prefix label (before | after)")
    args = parser.parse_args(argv)
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    metrics = asyncio.run(capture(out_dir, args.label))
    total_bytes = sum(v["bytes"] for v in metrics["captures"].values())
    print(f"Captured {len(metrics['captures'])} views ({total_bytes / 1024:.1f} KiB total) to {out_dir}")
    for name, m in metrics["captures"].items():
        print(
            f"  {name}: body={m['body_font_px']}px, btns={m['visible_button_count']} "
            f"(<48px={m['buttons_below_48px']}, all_caps={m['all_caps_button_count']}), "
            f"overflow={m['horizontal_overflow_px']}px, file={m['file']} ({m['bytes']/1024:.1f} KiB)"
        )
    if metrics["console_errors"]:
        print("  console_errors:", metrics["console_errors"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
