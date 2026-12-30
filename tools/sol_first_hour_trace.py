"""Trace two fresh Ceres careers through the live v2 gateway and an isolated save."""
from __future__ import annotations

import argparse
import base64
import asyncio
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
from time import monotonic
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.civilian_encounters import RATIONS_ID
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from tools.tactical_browser_smoke import chrome


REPORT = "RATIONS_WATCH_REPORT"
RECEIPT = "RATIONS_WATCH_RECEIPT"


async def answer_native(base: str, token: str, ship: str, hail_id: str, choice: str,
                        note: str, root: Path) -> None:
    cockpit = Path(__file__).resolve().parents[1] / "cockpit"
    env = {**os.environ, "XDG_DATA_HOME": str(root / "native-data"),
           "XDG_CONFIG_HOME": str(root / "native-config"), "PU_TEST_URL": base, "PU_TEST_TOKEN": token,
           "PU_TEST_SHIP": ship, "PU_TEST_HAIL": hail_id, "PU_TEST_CHOICE": choice, "PU_TEST_OUTCOME": note}
    godot = shutil.which("godot") or shutil.which("godot4")
    assert godot, "Godot is required for the native Comms trace"
    run = await asyncio.to_thread(
        subprocess.run, [godot, "--headless", "--path", str(cockpit),
                         "--script", "res://tests/run_a2_civilian_comms.gd"],
        env=env, capture_output=True, text=True, timeout=25,
    )
    assert run.returncode == 0 and "PASS Main Menu join" in run.stdout, (run.stdout, run.stderr)


async def answer_chrome(base: str, token: str, ship: str, hail: dict, choice: str,
                        note: str, root: Path, screenshot: Path | None = None) -> None:
    executable = shutil.which("google-chrome") or shutil.which("chromium")
    assert executable, "Chrome or Chromium is required for Comms UI checks"
    async with chrome(executable, root, choice) as browser:
        await browser.navigate(f"{base}/universe#token={token}&ship={ship}")
        number, label = next((idx, c["label"]) for idx, c in enumerate(hail["choices"], 1) if c["id"] == choice)
        await browser.button(f"[{number}] {label}", "#puHailChoices button")
        await browser.text("#puHailHistoryLog", note)
        if screenshot is not None:
            await browser.evaluate("document.getElementById('puHailHistoryLog').scrollIntoView({block:'center'})")
            shot = await browser.call("Page.captureScreenshot", format="png", fromSurface=True)
            screenshot.write_bytes(base64.b64decode(shot["data"]))


async def trace(
    db: Path, career: str, seed: int, screenshots: Path | None = None, *, watch: str | None = None,
    native: bool = False, roll_call: bool = False,
) -> dict:
    started = monotonic()
    world, creds = create_ceres_universe(db, seed=seed, player_ships=3)
    account = creds["accounts"]["captain"]
    ship = "hesper_01" if career == "freight" else "meridian_02"
    ship_path = f"/api/v2/ships/{ship}"
    start_st, high_st = "ceres_low_depot", "ceres_high_depot"
    wallet = world.trade.account_wallet_id(account["account_id"])
    opening_balance = world.trade.wallets[wallet]["balance_minor"]
    rows = []
    watch_trace = {}

    async def start_gateway() -> PersistentApiGateway:
        world.runtime.start()
        gw = PersistentApiGateway(
            world.runtime, world.store, world.auth, world.catalogue, port=0,
            recovery_mgr=world.recovery, planner_handler=world.autonomy.request_transfer_plans,
            autonomy_handler=world.autonomy, service_handler=world.services,
        )
        await gw.start()
        return gw

    gateway = await start_gateway()

    async def api(path: str, *, token=None, expect=200, **payload) -> dict:
        def request() -> dict:
            req = Request(
                f"http://127.0.0.1:{gateway.bound_port}{path}",
                data=json.dumps(payload).encode() if payload else None,
                headers={"Authorization": f"Bearer {token or account['token']}", "Content-Type": "application/json"},
            )
            try:
                with urlopen(req, timeout=5) as response:
                    status, data = response.status, json.load(response)
            except HTTPError as error:
                status, data = error.code, json.load(error)
            if status != expect or (expect == 200 and data.get("ok") is False):
                raise RuntimeError((path, data))
            return data
        return await asyncio.to_thread(request)

    async def rejoin() -> None:
        nonlocal world, gateway
        await gateway.close()
        world.close(clean_shutdown=True)
        world = open_ceres_universe(db)
        gateway = await start_gateway()

    async def comms() -> dict:
        return await api(ship_path + "/comms")

    async def reply(hail: dict, choice: str, **request) -> dict:
        return await api(ship_path + "/comms/reply", hail_id=hail["id"], choice_id=choice, **request)

    async def answer(hail: dict, choice: str, expected_note: str) -> None:
        base = f"http://127.0.0.1:{gateway.bound_port}"
        if native:
            await answer_native(base, account["token"], ship, hail["id"], choice, expected_note, db.parent)
            watch_trace.setdefault("native", []).append(choice)
        elif screenshots is not None:
            await answer_chrome(base, account["token"], ship, hail, choice, expected_note, db.parent,
                                screenshots / f"{career}-comms-{choice}.png")
        else:
            command_id = f"trace-{hail['id']}:{choice}"
            response = await reply(hail, choice, command_id=command_id)
            assert expected_note in response["outcome_note"], response
            assert (await reply(hail, choice, command_id=command_id)) == {**response, "replayed": True}
            assert (await reply(hail, "wrong", command_id=command_id, expect=409))["reason"] == "command_id_conflict"
            await rejoin()
            assert (await reply(hail, choice, command_id=command_id)) == {**response, "replayed": True}

    async def sample(beat: str) -> None:
        state = await api(ship_path + "/state")
        orbital = state["orbital_state"]
        opener = await api(f"/api/v2/career-opener?ship_id={ship}")
        node = world.scheduler.nodes[ship]
        rows.append({
            "beat": beat,
            "sim_s": world.runtime.clock.sim_time_ns / 1e9,
            "station": orbital.get("docked_station_id"),
            "fidelity": orbital["fidelity"],
            "position_m": node.position_m,
            "fuel_kg": orbital["engineering"]["main_fuel_kg"],
            "cargo_kg": node.engineering.cargo_mass_kg,
            "passengers": world.passengers.boarded_passenger_count(ship),
            "paid_cr": (world.trade.wallets[wallet]["balance_minor"] - opening_balance) / 100,
            "plan": (state.get("active_plan") or {}).get("status"),
            "opener_step": (opener.get("current_step") or {}).get("step_id"),
            "career_guide": opener.get("career_guide"),
        })

    async def capture(name: str) -> None:
        if screenshots is None:
            return
        executable = next((p for bin_name in ("google-chrome", "chromium")
                           if (p := shutil.which(bin_name))), None)
        if not executable:
            raise RuntimeError("Chrome or Chromium is required for screenshots")
        width, height = (390, 844) if career == "passengers" else (1440, 960)
        async with chrome(executable, db.parent, f"{career}-{name}") as browser:
            await browser.call("Emulation.setDeviceMetricsOverride", width=width, height=height,
                               deviceScaleFactor=1, mobile=width == 390)
            await browser.navigate(f"http://127.0.0.1:{gateway.bound_port}/universe#token={account['token']}&ship={ship}")
            await browser.wait("document.getElementById('puCeresCareerMessage')?.textContent.length > 0"
                               " || document.querySelectorAll('#puOpenerBeats .pu-opener-beat').length === 5",
                               "Career guidance loaded")
            await browser.evaluate("document.getElementById('puActiveMissionCard').scrollIntoView()")
            if (rows[-1].get("career_guide") or {}).get("message"):
                await browser.wait("!document.getElementById('puCeresCareer')?.hidden", "Ceres guide visible")
                assert await browser.evaluate("document.documentElement.scrollWidth <= innerWidth")
            data = await browser.call("Page.captureScreenshot", format="png", fromSurface=True)
            (screenshots / f"{career}-{name}.png").write_bytes(base64.b64decode(data["data"]))
            if name == "start" and (guide := rows[-1].get("career_guide")):
                if width == 390:
                    browser.touch = True
                    await browser.call("Emulation.setTouchEmulationEnabled", enabled=True)
                offer = next(o for o in guide["offers"] if o["kind"] == career)
                await browser.button(offer["label"], "#puCeresCareerActions button")
                await browser.text("#puMissionBadge", "ACTIVE MISSION")
            if name == "outbound-settled" and (rows[-1]["career_guide"] or {}).get("outcome"):
                await browser.button("REVIEW FUEL TOP-UP", "#puOpenerActionBtn")
                assert await browser.evaluate("document.activeElement.dataset.careerOffer === 'refuel'")
                assert (await api(ship_path + "/state"))["orbital_state"]["engineering"]["main_fuel_kg"] == rows[-1]["fuel_kg"]

    async def fly(destination: str, *, checkpoints: bool = False) -> None:
        plan_data = await api(ship_path + "/plans", dest_station_id=destination)
        plan = next(p for p in plan_data["candidates"] if p["profile_name"] == "BALANCED")
        await api(f"/api/v2/plans/{plan['plan_id']}/approve",
                  candidate_hash=plan["candidate_hash"], allow_offline_execution=True)
        await sample(f"approved_{destination}")
        limits = [900, 1800, 3600] if checkpoints else []
        end = float(plan["arrival_epoch_ns"]) / 1e9 + 180
        while world.runtime.clock.sim_time_ns / 1e9 < end:
            now = world.runtime.clock.sim_time_ns / 1e9
            remaining = max(0, limits[0] - now) if limits else 60
            world.advance_by_seconds(min(60, remaining, end - now))
            now = world.runtime.clock.sim_time_ns / 1e9
            if watch and destination == start_st and not watch_trace and watch != "offline":
                state = await api(ship_path + "/state")
                hail = (state.get("bridge_view", {}).get("comms_deck", {}).get("active_hail") or {})
                if hail.get("encounter_kind") == REPORT:
                    await rejoin()
                    assert (await comms())["active_hail"]["id"] == hail["id"]
                    crew_token = creds["accounts"]["crew"]["token"]
                    crew_deck = await api(ship_path + "/comms", token=crew_token)
                    assert (crew_deck.get("active_hail") or {}).get("id") != hail["id"]
                    assert all(item["id"] != hail["id"] for item in crew_deck["comms_history"])
                    assert (await reply(hail, "confirm", token=crew_token, expect=404))["reason"] == "unknown_hail"
                    watch_trace["report"] = {"id": hail["id"], "sender": hail["sender"], "time_s": now}
                    if watch == "expire":
                        world.advance_by_seconds(hail["remaining_s"] + 2)
                        assert (await reply(hail, "confirm", expect=409))["reason"] == "hail_not_active:expired"
                    else:
                        choice = "confirm" if watch == "accept" else "decline"
                        note = "Low Depot logged your report" if watch == "accept" else "Receiving will use the regular manifest"
                        await answer(hail, choice, note)
                        assert (await reply(hail, choice, expect=409))["reason"] == "hail_not_active:resolved"
            if limits and now + 0.001 >= limits[0]:
                await sample(f"checkpoint_{limits.pop(0) // 60}m")
            if world.scheduler.nodes[ship].docked_station_id == destination:
                break
        await sample(f"arrived_{destination}")
        assert rows[-1]["station"] == destination, rows[-1]

    async def freight_action(action: str, cid: str) -> dict:
        return await api(ship_path + "/trade", action=action, contract_id=cid, command_id=f"{action}-{cid}")

    async def pax_action(action: str, manifest: dict) -> dict:
        result = await api(ship_path + "/passengers/action", action=action,
                           manifest_id=manifest["manifest_id"], expected_revision=manifest["revision"],
                           command_id=f"{action}-{manifest['manifest_id']}")
        return result["manifest"]

    try:
        await sample("fresh")
        await capture("start")
        accepted_through_ui = screenshots is not None and bool(rows[-1]["career_guide"])
        if career == "freight":
            cid = "ctr_ceres_water_01"
            if not accepted_through_ui:
                await api(f"/api/v2/contracts/{cid}/accept", ship_id=ship, command_id="freight-outbound")
            await freight_action("load_contract", cid)
            world.advance_by_seconds(60)
        else:
            view = await api(ship_path + "/passengers")
            if accepted_through_ui:
                manifest = next(m for m in view["active_manifests"] if m["service_code"] == "CERES-ROT-OUT")
            else:
                manifest = next(m for m in view["available_services"] if m["service_code"] == "CERES-ROT-OUT")
                manifest = await pax_action("accept", manifest)
            manifest = await pax_action("board", manifest)
        await sample("loaded_or_boarded")
        await fly(high_st, checkpoints=True)
        if watch:
            assert RATIONS_ID not in world.ambient_events.civilian_watch.journal.get(account["account_id"], {}), "First voyage should have no receiving opportunity"
        await rejoin()
        await sample("rejoined_before_settlement")
        if career == "freight":
            await freight_action("deliver_contract", cid)
            world.advance_by_seconds(60)
        else:
            await pax_action("disembark", manifest)
            if roll_call:
                await api(ship_path + "/state")
                world.advance_by_seconds(70)
                world.advance_by_seconds(2)
                deck = await comms()
                hail = deck["active_hail"]
                assert hail and hail["encounter_kind"] == "ROTATION_ROLL_CALL", deck
                await answer(hail, "keep", "Passenger Desk held")
                contact = world.story_arcs.civilian_contact(
                    account["account_id"], "passengers", ship, high_st, world.runtime.clock.sim_time_ns)
                assert contact["target_id"] in world.passengers.civilian_holds
                watch_trace["rotation"] = contact["target_id"]
        await sample("outbound_settled")
        await capture("outbound-settled")
        guide = rows[-1]["career_guide"] or {}
        fuel_offer = next((o for o in guide.get("offers", []) if o["kind"] == "refuel"), None)
        await api(ship_path + "/services", service="refuel_main",
                  amount_kg=fuel_offer["amount_kg"] if fuel_offer else 10000)
        world.advance_by_seconds(60)
        await sample("outbound_refuelled")
        if career == "freight":
            cid = "ctr_ceres_rations_return_03"
            await api(f"/api/v2/contracts/{cid}/accept", ship_id=ship, command_id="freight-return")
            await freight_action("load_contract", cid)
            world.advance_by_seconds(60)
        else:
            offers = (await api(ship_path + "/passengers"))["available_services"]
            manifest = next(m for m in offers if m["service_code"] == "CERES-ROT-RET")
            if roll_call:
                assert watch_trace["rotation"] == manifest["manifest_id"]
            manifest = await pax_action("accept", manifest)
            manifest = await pax_action("board", manifest)
        await fly(start_st)
        if watch:
            assert ((await comms())["active_hail"] or {}).get("encounter_kind") not in (REPORT, RECEIPT), \
                "Freight unload takes priority"
        if watch == "accept":
            assert world.ambient_events.civilian_watch.journal[account["account_id"]][RATIONS_ID].phase == "awaiting_follow_up"
        if career == "freight":
            await freight_action("deliver_contract", cid)
            world.advance_by_seconds(60)
        else:
            await pax_action("disembark", manifest)
        await sample("return_settled")
        if watch:
            watch_standing = world.trade.get_account_standing(account["account_id"])["ceres_combine"]["points"]
            watch_balance = world.trade.wallets[wallet]["balance_minor"]
            world.advance_by_seconds(65)
            active = (await comms())["active_hail"] or {}
            if watch == "accept":
                for _ in range(6):
                    if active.get("encounter_kind") == RECEIPT:
                        break
                    await api(ship_path + "/state")
                    world.advance_by_seconds(60)
                    active = (await comms())["active_hail"] or {}
                assert active.get("encounter_kind") == RECEIPT, await comms()
                await rejoin()
                assert (await comms())["active_hail"]["id"] == active["id"]
                await answer(active, "sign", "receiving log signed")
                await rejoin()
                assert (await reply(active, "sign", expect=409))["reason"] == "hail_not_active:resolved"
                assert world.trade.get_account_standing(account["account_id"])["ceres_combine"]["points"] == watch_standing + 2
                watch_trace["receipt"] = (await comms())["civilian_watch"]
            else:
                assert active.get("encounter_kind") not in (REPORT, RECEIPT)
                expected = {"expire": "expired", "decline": "declined", "offline": None}[watch]
                record = world.ambient_events.civilian_watch.journal.get(account["account_id"], {}).get(RATIONS_ID)
                assert (record.phase if record else None) == expected
                assert world.trade.get_account_standing(account["account_id"])["ceres_combine"]["points"] == watch_standing
            assert world.trade.contracts[cid].delivered_minor == 250_000
            assert world.trade.wallets[wallet]["balance_minor"] == watch_balance
            payouts = [entry["amount_minor"] for entry in world.trade.money_ledger
                       if entry["reason"] == f"contract_payout:{cid}"]
            assert payouts == [140_000], payouts
        assert world.trade.reconcile_ledger()["ok"]
        if guide:
            assert guide["outcome"]["paid_cr"] == (2200 if career == "freight" else 850)
            assert rows[-1]["paid_cr"] > (3500 if career == "freight" else 1600)
            assert any(o["kind"] == "services" for o in rows[-1]["career_guide"]["offers"])
        return {"career": career, "seed": seed, "ship": ship, "trace": rows, "receiving_watch": watch_trace if watch else {}, "rotation_hold": watch_trace.get("rotation"),
                "elapsed_wall_s": round(monotonic() - started, 3)}
    finally:
        await gateway.close()
        world.close(clean_shutdown=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--career", choices=("freight", "passengers", "both"), default="both")
    parser.add_argument("--screenshots", type=Path)
    parser.add_argument("--native", action="store_true", help="Answer via native Godot F2 instead of REST or Chrome")
    parser.add_argument("--roll-call", action="store_true", help="Accept the passenger desk’s paired rotation hold")
    parser.add_argument("--watch", choices=("accept", "decline", "expire", "offline"))
    args = parser.parse_args()
    if args.roll_call and args.career != "passengers":
        parser.error("--roll-call requires --career passengers")
    if args.screenshots and args.native:
        parser.error("Use separate traces for native replies and Chrome screenshots")
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    careers = ("freight", "passengers") if args.career == "both" else (args.career,)
    with tempfile.TemporaryDirectory(prefix="sol-first-hour-") as tmp:
        rows = [asyncio.run(trace(Path(tmp) / f"{career}.db", career, args.seed, args.screenshots,
                                  watch=args.watch if career == "freight" else None, native=args.native, roll_call=args.roll_call)) for career in careers]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "diff", "--name-only"], text=True).strip())
    print(json.dumps({"revision": revision, "tracked_worktree_changes": dirty, "runs": rows}, indent=2))


if __name__ == "__main__":
    main()
