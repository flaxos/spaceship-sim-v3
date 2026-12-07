"""Suspend an owned server under thrust, then observe the real cockpit and recovery."""
import json
import os
from pathlib import Path
import signal
import sys
import time

from flight_lab.replay import replay
from .flight_smoke import ROOT, entry, press, read_rows, running


def wait_for(path, predicate, proc, timeout=6):
    deadline = time.monotonic() + timeout
    cursor = 0
    partial = ""
    while time.monotonic() < deadline:
        if path.exists():
            with path.open() as handle:
                handle.seek(cursor)
                text = partial + handle.read()
                lines = text.split("\n")
                partial = lines.pop()
                cursor = handle.tell()
            for line in lines:
                if line and predicate(record := json.loads(line)):
                    return record
        if proc.poll() is not None:
            raise RuntimeError(f"process exited ({proc.returncode}) waiting for {path}")
        time.sleep(.015)
    raise TimeoutError(f"no matching event in {path}")


def check_link(godot, output):
    folder = output/"link-loss"
    folder.mkdir()
    steps = entry() + [press("1"), press("1", False, wait={"delivered_n": 1000}),
                       {"marker": "burning"}, {"wait": {"stale": True}, "marker": "stale"},
                       {"wait": {"stale": False, "armed": False, "role": "observer"}, "marker": "recovered"},
                       {"after_ms": 150, "quit": True}]
    (folder/"keys.json").write_text(json.dumps(steps))
    server_trace = folder/"server.jsonl"
    command = [sys.executable, "-m", "flight_lab.server", "--trace", str(server_trace)]
    with running(command, folder/"server.log") as server:
        port = wait_for(folder/"server.log", lambda r: "port" in r, server)["port"]
        trace = folder/"cockpit.jsonl"
        cmd = [godot, "--headless", "--path", str(ROOT/"cockpit"), "--", "--port", str(port),
               "--fps", "60", "--key-script", str(folder/"keys.json"), "--trace", str(trace)]
        env = dict(os.environ, XDG_DATA_HOME=str(output/"godot-data"))
        with running(cmd, folder/"cockpit.log", env) as client:
            wait_for(trace, lambda r: r["event"] == "marker" and r["marker"] == "burning", client)
            server.send_signal(signal.SIGSTOP)
            try:
                wait_for(trace, lambda r: r["event"] == "marker" and r["marker"] == "stale", client)
                time.sleep(.1)
            finally:
                server.send_signal(signal.SIGCONT)
            if client.wait(timeout=8):
                raise RuntimeError(f"link-loss client failed; see {folder}")
    rows = read_rows(server_trace)
    revoke = next(row for row in rows if any(e["reason"] == "backlog" for e in row["events"]))
    if revoke["snapshot"]["delivered_n"] or revoke["snapshot"]["armed"] or revoke["snapshot"]["owner"]:
        raise ValueError("resumed server retained control across a backlog")
    return dict(replayed_ticks=replay(server_trace), revocation_tick=revoke["tick"], stale_visible=True)


def check_restart(godot, output):
    folder = output/"restart"
    folder.mkdir()
    steps = folder/"keys.json"
    steps.write_text(json.dumps(entry() + [press("1"), {"wait": {"delivered_n": 1000}, "marker": "restart"},
                                          press("F5", after_ms=500)]))
    trace = folder/"server.jsonl"
    cockpit = folder/"cockpit.jsonl"
    command = [sys.executable, "-m", "flight_lab.launch", "--godot", godot, "--headless",
               "--server-trace", str(trace), "--", "--key-script", str(steps), "--trace", str(cockpit)]
    env = dict(os.environ, XDG_DATA_HOME=str(output/"godot-data"))
    with running(command, folder/"restart.log", env) as launcher:
        wait_for(cockpit, lambda r: r["event"] == "marker" and r["marker"] == "restart", launcher, timeout=12)
        # The first cockpit has already read its script. Its successor reads this
        # ordinary observer check after F5 starts a fresh server and process.
        steps.write_text(json.dumps([{"wait": {"role": "observer", "armed": False, "delivered": 0},
                                      "after_ms": 100, "quit": True}]))
        if launcher.wait(timeout=15):
            raise RuntimeError(f"restart failed; see {folder}")
    first = read_rows(trace)
    second = read_rows(folder/"server.2.jsonl")
    if first[-1]["snapshot"]["epoch"] == second[0]["snapshot"]["epoch"]:
        raise ValueError("F5 retained the old epoch")
    if first[-1]["snapshot"]["speed_mps"] <= 0 or second[-1]["snapshot"]["speed_mps"] != 0:
        raise ValueError("F5 did not reset a moving ship to rest")
    observations = [next(r for r in read_rows(file) if r["event"] == "hello")
                    for file in (cockpit, folder/"cockpit.2.jsonl")]
    if observations[0]["session"] == observations[1]["session"] or observations[1]["role"] != "observer":
        raise ValueError("restart retained client ownership")
    return {"first_ticks": replay(trace), "second_ticks": replay(folder/"server.2.jsonl"), "fresh_epoch": True}
