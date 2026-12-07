"""Native Godot + Python smoke for Sprint 4 (HUD-out ShipOS recovery, declutter, tutorial_01, replay --summary)."""
from flight_lab.replay import replay
from .flight_smoke import entry, press, read_rows, run_keys


def sprint4_script():
    return entry() + [
        press("G"),
        press("G", False, wait={"assist_mode": "GOTO_TARGET"}),
        press("V"),
        press("V", False),
        press("V"),
        press("V", False),
        # Claim engineering (solo mode) -> trip HUD bus -> verify hud_bus_online=False -> ShipOS status & cut -> restore HUD
        {"shipos": "claim engineering"},
        {"shipos": "breaker hud trip"},
        {"wait": {"hud_bus_online": False}, "marker": "hud_blackout"},
        {"shipos": "status"},
        {"shipos": "cut"},
        {"wait": {"armed": False}, "marker": "shipos_cut_during_hud_out"},
        # Restore HUD bus via ShipOS
        {"shipos": "breaker hud reset"},
        {"wait": {"hud_bus_online": True}, "marker": "hud_restored"},
        press("Backspace"),
        press("Backspace", False),
        {"shipos": "release engineering"},
        {"wait": {"role": "observer"}, "quit": True},
    ]


def check_sprint4(godot, output, graphical=False):
    folder, ticks = run_keys(
        output, "sprint4-hudout", sprint4_script(), godot,
        timeout=45, scenario="tutorial_01", graphical=graphical,
    )
    summary = replay(folder / "server.jsonl", return_summary=True)
    crows = read_rows(folder / "cockpit.jsonl")
    markers = {r["marker"] for r in crows if r["event"] == "marker"}
    if not {"hud_blackout", "shipos_cut_during_hud_out", "hud_restored"} <= markers:
        raise ValueError(f"missing Sprint 4 HUD-out recovery markers: {markers!r}")
    if not any(r["event"] == "server_event" and r["reason"] == "shipos_reply" for r in crows):
        raise ValueError("missing ShipOS reply during HUD-out recovery")
    return {"ticks": ticks, "summary": summary}
