"""Sprint 76 automated invariants: Display/Drydock manifest parity, Flagship Menu & Original Lore."""

from __future__ import annotations

import json
import pathlib
import re
import unittest

from flight_lab.campaigns.iron_in_the_dust import CAMPAIGN_MISSIONS
from flight_lab.hulls.loadouts import LOADOUT_PRESETS
from flight_lab.hulls.schema import MANIFEST_DIR, VALID_HULLS
from flight_lab.simulation import Simulation

ROOT = pathlib.Path(__file__).resolve().parent.parent

FORBIDDEN_LORE_RE = re.compile(
    r"(rocinante|\btachi\b|\bmorrigan\b|\bmcrn\b|\bunn\b|\bepstein\b|ceres union|belter!)",
    re.IGNORECASE,
)
RAW_ENTITY_ID_RE = re.compile(
    r"\b(?:prospect_barge_01|ceres_berth|tycho_dock|cryo_hauler_09|ceres_station_dock|"
    r"pallas_drop|syndicate_picket_01|syndicate_enforcer_01|escape_nav|raider_corvette_01|"
    r"mule_tug|courier_halcyon|ceres_ring_station|syndicate_relay_01|gunship_hulk_04|"
    r"coalition_scrapper_01|syndicate_jammer_01|ganymede_outpost)\b"
)


class TestSprint76DisplayDrydockAndLore(unittest.TestCase):
    def test_hull_manifest_titles_original_lore(self) -> None:
        titles: dict[str, str] = {}
        for hid in VALID_HULLS:
            data = json.loads((MANIFEST_DIR / f"{hid}.json").read_text(encoding="utf-8"))
            title = str(data.get("title", ""))
            self.assertTrue(title, f"hull {hid} missing title")
            self.assertIsNone(
                FORBIDDEN_LORE_RE.search(title),
                f"hull {hid} title contains forbidden off-lore term: {title!r}",
            )
            titles[hid] = title
        self.assertEqual(titles["corvette_escort"], "Meridian-Class Belt Escort")
        self.assertEqual(titles["morrigan_patrol"], "Vanguard Fast Patrol Interceptor")
        self.assertEqual(titles["lab_courier"], "Hesper-Class Training Courier")

    def test_all_14_campaign_narratives_clean_and_original(self) -> None:
        manifests_dir = ROOT / "flight_lab" / "scenarios" / "manifests"
        for idx in range(1, 15):
            path = manifests_dir / f"campaign_m{idx:02d}.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            nar = data.get("narrative") or {}
            texts: list[tuple[str, str]] = [("briefing", str(nar.get("briefing", "")))]
            for hail in nar.get("hails", []):
                hid = str(hail.get("id", ""))
                texts.append((f"hail.{hid}.sender", str(hail.get("sender", ""))))
                texts.append((f"hail.{hid}.text", str(hail.get("text", ""))))
                for ch in hail.get("choices", []):
                    cid = str(ch.get("id", ""))
                    texts.append((f"hail.{hid}.{cid}.label", str(ch.get("label", ""))))
                    eff = ch.get("effects") or {}
                    if isinstance(eff.get("alert"), dict):
                        texts.append((f"hail.{hid}.{cid}.alert", str(eff["alert"].get("text", ""))))
                    feff = eff.get("fail_effects") or {}
                    if isinstance(feff.get("alert"), dict):
                        texts.append((f"hail.{hid}.{cid}.fail_alert", str(feff["alert"].get("text", ""))))
            for bb in nar.get("black_boxes", []):
                bid = str(bb.get("id", ""))
                texts.append((f"bbox.{bid}.title", str(bb.get("title", ""))))
                texts.append((f"bbox.{bid}.summary", str(bb.get("summary", ""))))

            for field, text in texts:
                self.assertIsNone(
                    FORBIDDEN_LORE_RE.search(text),
                    f"{path.name} {field} has off-lore term: {text!r}",
                )
                self.assertIsNone(
                    RAW_ENTITY_ID_RE.search(text),
                    f"{path.name} {field} leaks raw entity ID: {text!r}",
                )

    def test_drydock_fallback_specs_match_python_hull_and_loadout_truth(self) -> None:
        gd_text = (ROOT / "cockpit" / "menu" / "drydock_hangar.gd").read_text(encoding="utf-8")
        # Extract each HULL_SPECS line in drydock_hangar.gd and compare with Python manifests
        for hid in VALID_HULLS:
            manifest = json.loads((MANIFEST_DIR / f"{hid}.json").read_text(encoding="utf-8"))
            m = re.search(rf'"{hid}"\s*:\s*\{{([^\n]+)\}}', gd_text)
            self.assertIsNotNone(m, f"drydock_hangar.gd missing HULL_SPECS entry for {hid}")
            line = m.group(1)
            self.assertIn(f'"title": "{manifest["title"]}"', line)
            self.assertIn(f'"dry_kg": {int(round(manifest["dry_mass_kg"]))}', line)
            self.assertIn(f'"fuel_kg": {int(round(manifest["main_fuel_cap_kg"]))}', line)
            self.assertIn(f'"thrust_n": {int(round(manifest["main_max_n"]))}', line)
            self.assertIn(f'"main_ve": {int(round(manifest["main_ve"]))}', line)
            hp = manifest["hardpoints"]
            self.assertIn(f'"pdc": {int(hp["pd_turrets"])}', line)
            self.assertIn(f'"rail": {int(hp["railguns"])}', line)
            self.assertIn(f'"torp": {int(hp["torpedo_tubes"])}', line)
            self.assertIn(f'"winch": {int(hp["tether_winch"])}', line)

        # Verify LOADOUT_SPECS dry/fuel deltas match Python LOADOUT_PRESETS
        for lid, preset in LOADOUT_PRESETS.items():
            m = re.search(rf'"{lid}"\s*:\s*\{{([^\n]+)\}}', gd_text)
            self.assertIsNotNone(m, f"drydock_hangar.gd missing LOADOUT_SPECS entry for {lid}")
            line = m.group(1)
            self.assertIn(f'"d_dry": {int(round(preset["dry_mass_delta_kg"]))}', line)
            self.assertIn(f'"d_fuel": {int(round(preset["main_fuel_cap_delta_kg"]))}', line)

    def test_main_menu_campaign_titles_and_flagship_knife_fight_wired(self) -> None:
        mm_text = (ROOT / "cockpit" / "menu" / "main_menu.gd").read_text(encoding="utf-8")
        for mission in CAMPAIGN_MISSIONS:
            self.assertIn(
                mission["title"],
                mm_text,
                f"main_menu.gd missing exact campaign title {mission['title']!r} ({mission['scenario_id']})",
            )
        self.assertIn('"knife_fight_01"', mm_text)
        self.assertIn("Valkyrie Pass", mm_text)
        self.assertNotIn("Foundry Dock", mm_text)

    def test_settings_panel_exposes_display_modes_resolutions_and_145_scale(self) -> None:
        sp_text = (ROOT / "cockpit" / "menu" / "settings_panel.gd").read_text(encoding="utf-8")
        for mode in ("WINDOWED", "BORDERLESS", "FULLSCREEN"):
            self.assertIn(f'"{mode}"', sp_text)
        for res in ("1280x760", "1600x900", "1920x1080", "2560x1440"):
            self.assertIn(f'"{res}"', sp_text)
        self.assertIn("1.45", sp_text)
        self.assertIn("apply_display_settings", sp_text)

    def test_sector_sandbox_v2_wire_snapshot_within_15kb_budget(self) -> None:
        sim = Simulation("sector_sandbox_v2")
        snap = sim.snapshot()
        raw = json.dumps(snap, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(raw), 15_000, f"sector_sandbox_v2 snapshot grew to {len(raw)} B")


if __name__ == "__main__":
    unittest.main()
