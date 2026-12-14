"""Sprint 73 Live End-to-End Salvage Job Proof & Matched Visual Captures.

Runs real FlightServer (--scenario salvage_job_01 --wire-v3 --sector-save <path>),
real Ship API Gateway, real native Godot client (Vulkan Forward+ on DISPLAY=:0.0),
and real headless Google Chrome (/helm & /ops at 1280x760 and 1920x1080) to prove:
  1. Job framing (Accept milestone) in Native Godot + Chrome /helm & /ops
  2. Accept job -> Grapple pod -> Wrong-berth rejection at Ceres North Collar (custody kept, 0 cr)
  3. Recovery to Tycho South Collar -> Custody receipt + 650 cr payout
  4. Disk checkpoint save (sector_save) -> Cold reload from disk (--load-save)
     with preserved receipt/credits and strict denial of duplicate accept/delivery.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT_DIR = ROOT / "build" / "sprint73-salvage-proof"
CHROME = "/usr/bin/google-chrome"


def http_json(url: str, *, method: str = "GET", token: str | None = None, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {"raw": raw}
        return err.code, parsed


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_stack(scenario: str, *, save_path: Path | None = None, load_save: Path | None = None):
    srv_cmd = [
        sys.executable, "-m", "flight_lab.server",
        "--port", "0", "--scenario", scenario, "--bind", "127.0.0.1", "--wire-v3",
    ]
    if save_path:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        srv_cmd.extend(["--sector-save", str(save_path)])
    if load_save:
        srv_cmd.extend(["--load-save", str(load_save)])
    srv = subprocess.Popen(srv_cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    ready_line = srv.stdout.readline()
    if not ready_line:
        raise RuntimeError(f"server exited early: {srv.stderr.read()}")
    sim_port = json.loads(ready_line)["port"]

    gw_port = free_port()
    fd, ready_str = tempfile.mkstemp(prefix="s73_gw_", suffix=".json")
    os.close(fd)
    gw_ready = Path(ready_str)
    gw_ready.unlink(missing_ok=True)
    gw_cmd = [
        sys.executable, "-m", "flight_lab.api_gateway",
        "--sim-host", "127.0.0.1", "--sim-port", str(sim_port),
        "--web-bind", "127.0.0.1", "--web-port", str(gw_port),
        "--ready-file", str(gw_ready),
    ]
    gw = subprocess.Popen(gw_cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 8.0
    while not gw_ready.exists() and gw.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if not gw_ready.exists():
        raise RuntimeError(f"gateway failed: {gw.stderr.read()}")
    ginfo = json.loads(gw_ready.read_text(encoding="utf-8"))
    gw_ready.unlink(missing_ok=True)
    base = f"http://127.0.0.1:{gw_port}"
    status, paired = http_json(f"{base}/api/v1/pair/claim", method="POST", body={"pin": ginfo["initial_pin"], "label": "s73-proof"})
    assert status == 200 and paired.get("token"), f"pair failed: {status} {paired}"
    return srv, gw, sim_port, base, paired["token"], ginfo["admin_token"]


def stop_stack(srv, gw):
    for p in (gw, srv):
        if p is not None and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()


def issue_pin(base: str, admin_token: str, label: str, scopes: list[str]) -> str:
    st, res = http_json(
        f"{base}/api/v1/pair/create", method="POST", token=admin_token,
        body={"label": label, "ships": ["*"], "scopes": scopes},
    )
    assert st == 200 and res.get("pin"), f"pin issue failed: {st} {res}"
    return res["pin"]


def capture_chrome(url: str, width: int, height: int, out_png: Path, wait_ms: int = 1600) -> dict:
    """Capture a headless Chrome screenshot and run DOM overflow / console checks via CDP."""
    cdp_port = free_port()
    prof = tempfile.mkdtemp(prefix="s73_chrome_")
    proc = subprocess.Popen([
        CHROME, "--headless=new", "--disable-gpu", "--no-sandbox",
        f"--user-data-dir={prof}", f"--remote-debugging-port={cdp_port}",
        f"--window-size={width},{height}", "about:blank",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        # Wait for CDP
        ws_url = None
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/list", timeout=1) as r:
                    tabs = json.loads(r.read().decode("utf-8"))
                    if tabs:
                        ws_url = tabs[0]["webSocketDebuggerUrl"]
                        break
            except Exception:
                time.sleep(0.1)
        assert ws_url, "Chrome CDP failed to open"
        # Minimal synchronous RFC-6455 client for CDP
        import base64
        import hashlib
        import struct
        from urllib.parse import urlparse
        u = urlparse(ws_url)
        sock = socket.create_connection((u.hostname, u.port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += sock.recv(4096)
        extra = buf.split(b"\r\n\r\n", 1)[1]

        def ws_send(obj: dict):
            payload = json.dumps(obj).encode("utf-8")
            mask = os.urandom(4)
            hdr = bytearray([0x81])
            n = len(payload)
            if n < 126:
                hdr.append(0x80 | n)
            elif n < 65536:
                hdr.append(0x80 | 126)
                hdr.extend(struct.pack("!H", n))
            else:
                hdr.append(0x80 | 127)
                hdr.extend(struct.pack("!Q", n))
            hdr.extend(mask)
            masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            sock.sendall(bytes(hdr) + masked)

        rx = bytearray(extra)

        def recv_exact(n: int) -> bytes:
            while len(rx) < n:
                chunk = sock.recv(65536)
                if not chunk:
                    raise EOFError("CDP closed")
                rx.extend(chunk)
            out = bytes(rx[:n])
            del rx[:n]
            return out

        def ws_recv() -> dict:
            while True:
                b1, b2 = recv_exact(2)
                op = b1 & 0x0F
                ln = b2 & 0x7F
                if ln == 126:
                    ln = struct.unpack("!H", recv_exact(2))[0]
                elif ln == 127:
                    ln = struct.unpack("!Q", recv_exact(8))[0]
                data = recv_exact(ln)
                if op == 1:
                    return json.loads(data.decode("utf-8"))

        console_errors: list[str] = []
        seq = 1

        def cdp(method: str, params: dict | None = None):
            nonlocal seq
            cid = seq
            seq += 1
            ws_send({"id": cid, "method": method, "params": params or {}})
            while True:
                msg = ws_recv()
                if msg.get("method") == "Runtime.exceptionThrown":
                    console_errors.append(str(msg.get("params")))
                elif msg.get("method") == "Log.entryAdded":
                    ent = msg.get("params", {}).get("entry", {})
                    if ent.get("level") == "error":
                        console_errors.append(f"{ent.get('source')}: {ent.get('text')}")
                if msg.get("id") == cid:
                    return msg.get("result", {})

        cdp("Page.enable")
        cdp("Runtime.enable")
        cdp("Log.enable")
        cdp("Emulation.setDeviceMetricsOverride", {
            "width": width, "height": height, "deviceScaleFactor": 1, "mobile": False,
        })
        cdp("Page.navigate", {"url": url})
        time.sleep(wait_ms / 1000.0)
        ev = cdp("Runtime.evaluate", {
            "expression": """(() => {
                const de = document.documentElement;
                const sp = document.querySelector('.salvage-panel');
                const rc = document.querySelector('.salvage-receipt-card');
                const rj = document.querySelector('.salvage-alert');
                return {
                    overflow_x: de.scrollWidth > de.clientWidth + 2,
                    scroll_w: de.scrollWidth,
                    client_w: de.clientWidth,
                    salvage_visible: sp ? !sp.hidden : null,
                    receipt_visible: rc ? !rc.hidden : null,
                    reject_visible: rj ? !rj.hidden : null,
                    body_text: document.body.innerText.slice(0, 1200),
                };
            })()""",
            "returnByValue": True,
        })
        metrics = ev.get("result", {}).get("value", {})
        shot = cdp("Page.captureScreenshot", {"format": "png"})
        out_png.parent.mkdir(parents=True, exist_ok=True)
        out_png.write_bytes(base64.b64decode(shot["data"]))
        sock.close()
        metrics["console_errors"] = console_errors
        return metrics
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


def capture_godot(sim_port: int, width: int, height: int, out_png: Path, ui_scale: float = 1.0):
    """Capture a live Vulkan Forward+ Godot cockpit frame connected to sim_port."""
    with tempfile.TemporaryDirectory(prefix="s73_godot_") as tmp_dir:
        tmp = Path(tmp_dir)
        user_dir = tmp / "godot" / "app_userdata" / "Spaceship Sim V3 · Helm"
        user_dir.mkdir(parents=True, exist_ok=True)
        (user_dir / "ui_settings.json").write_text(
            json.dumps({"ui_font_scale": ui_scale, "palette_mode": "DEFAULT"}), encoding="utf-8",
        )
        script_path = tmp / "script.json"
        steps = [
            {"wait": {"online": True, "stale": False, "fixture": "salvage_job_01"}, "timeout_ms": 15000},
            {"after_ms": 500, "capture": str(out_png)},
            {"after_ms": 150, "quit": True},
        ]
        script_path.write_text(json.dumps(steps), encoding="utf-8")
        env = dict(os.environ)
        env["DISPLAY"] = env.get("DISPLAY", ":0.0")
        env["XDG_DATA_HOME"] = tmp_dir
        env["__GL_THREADED_OPTIMIZATIONS"] = "0"
        out_png.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "godot", "--path", str(ROOT / "cockpit"),
            "--resolution", f"{width}x{height}",
            "--", "--host", "127.0.0.1", "--port", str(sim_port),
            "--station", "helm", "--fps", "60",
            "--key-script", str(script_path),
        ]
        res = subprocess.run(cmd, env=env, cwd=ROOT, capture_output=True, text=True, timeout=35)
        assert out_png.exists() and out_png.stat().st_size > 10_000, f"Godot shot missing ({res.returncode}): {res.stderr[-400:]}"


def wait_snap(base: str, token: str, pred, timeout: float = 8.0) -> dict:
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        st, body = http_json(f"{base}/api/v1/ships/resolute/snapshot", token=token)
        if st == 200 and isinstance(body, dict):
            last = body.get("snapshot", body) if isinstance(body.get("snapshot"), dict) else body
            if pred(last):
                return last
        time.sleep(0.1)
    raise AssertionError(f"condition not met within {timeout}s; last keys: credits={last.get('credits')} active={last.get('active_contract_id')} tether={last.get('tether_state')} rej={last.get('salvage_rejection')} rcp={last.get('salvage_receipt')}")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    save_file = OUT_DIR / "salvage_job_01_cold_save.json"
    save_file.unlink(missing_ok=True)
    report: dict = {"stages": {}, "captures": {}, "chrome_checks": {}}

    # ---- RUN 1: Live job start -> Accept -> Grapple -> Wrong Berth -> Booked Berth Receipt -> Disk Save ----
    srv, gw, sim_port, base, tok, admin_tok = start_stack("salvage_job_01", save_path=save_file)
    try:
        snap0 = wait_snap(base, tok, lambda s: "salvage_ice_core_01" in (s.get("contracts") or {}))
        report["stages"]["1_initial"] = {"credits": snap0["credits"], "status": snap0["contracts"]["salvage_ice_core_01"]["status"]}

        # Capture Stage 1 (Accept Job framing)
        capture_godot(sim_port, 1280, 760, OUT_DIR / "native_1_accept_1280x760.png")
        capture_godot(sim_port, 1920, 1080, OUT_DIR / "native_1_accept_1920x1080.png")
        p1 = issue_pin(base, admin_tok, "helm-1", ["seat:helm", "seat:ops", "seat:engineering", "shipos:exec"])
        m1 = capture_chrome(f"{base}/helm?pin={p1}", 1280, 760, OUT_DIR / "web_helm_1_accept_1280x760.png")
        assert m1["salvage_visible"] and not m1["overflow_x"] and not m1["console_errors"], f"web helm stage 1 failed: {m1}"
        report["chrome_checks"]["web_helm_1_accept_1280x760"] = {"overflow_x": m1["overflow_x"], "errors": m1["console_errors"]}

        # Claim Helm & Accept Job via live API Gateway
        st, r = http_json(f"{base}/api/v1/ships/resolute/seats/helm/claim", method="POST", token=tok, body={})
        assert st == 200 and r.get("ok"), f"claim failed: {st} {r}"
        st, r = http_json(f"{base}/api/v1/ships/resolute/actions", method="POST", token=tok, body={
            "type": "contract", "contract_id": "salvage_ice_core_01",
        })
        assert st == 200 and r.get("ok"), f"accept failed: {st} {r}"
        wait_snap(base, tok, lambda s: s.get("active_contract_id") == "salvage_ice_core_01")

        # Keep neutral pilot input heartbeat alive during live assisted burns (satisfies dead-man watchdog)
        hb_stop = threading.Event()
        def _hb():
            while not hb_stop.is_set():
                try:
                    http_json(f"{base}/api/v1/ships/resolute/actions", method="POST", token=tok, body={
                        "type": "input", "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0],
                    })
                except Exception:
                    pass
                hb_stop.wait(0.4)
        hb_thread = threading.Thread(target=_hb, daemon=True)
        hb_thread.start()
        try:
            wait_snap(base, tok, lambda s: bool(s.get("neutral_ready", False)), timeout=6.0)
            st, r = http_json(f"{base}/api/v1/ships/resolute/actions", method="POST", token=tok, body={
                "type": "arm", "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0],
            })
            assert st == 200 and r.get("ok"), f"arm failed: {st} {r}"
            st, r = http_json(f"{base}/api/v1/ships/resolute/actions", method="POST", token=tok, body={
                "type": "assist", "mode": "GOTO_TARGET", "target_id": "freight_pod_08",
            })
            assert st == 200 and r.get("ok"), f"goto pod failed: {st} {r}"
            snap_near_pod = wait_snap(
                base, tok,
                lambda s: (s.get("tracks", {}).get("freight_pod_08", {}).get("range_m") or 9999.0) <= 21.0
                and float(s.get("speed_mps", 99.0)) <= 0.50,
                timeout=60.0,
            )
            print(f"Live flight reached Freight Pod 08: range={snap_near_pod['tracks']['freight_pod_08']['range_m']:.1f}m speed={snap_near_pod['speed_mps']:.2f}m/s", flush=True)

            # Attach grapple via live API Gateway!
            st, r = http_json(f"{base}/api/v1/ships/resolute/actions", method="POST", token=tok, body={
                "type": "tether", "action": "attach", "target_id": "freight_pod_08",
            })
            assert st == 200 and r.get("ok") and r.get("ack", {}).get("status") == "accepted", f"attach failed: {st} {r}"
            snap_tow = wait_snap(base, tok, lambda s: s.get("tether_state") == "ATTACHED")
            report["stages"]["2_grappled"] = {"tether_state": snap_tow["tether_state"], "target": snap_tow["tether_target"]}

            # Fly live WITH cargo under tow to the WRONG berth (ceres_north_collar) using 10% max throttle (<900 N peak load!)
            st, r = http_json(f"{base}/api/v1/ships/resolute/actions", method="POST", token=tok, body={
                "type": "plot_course", "destination": None, "target_id": "ceres_north_collar", "arrival_mode": "RENDEZVOUS", "max_throttle": 0.10, "execute": True,
            })
            assert st == 200 and r.get("ok"), f"plot wrong berth failed: {st} {r}"
            snap_wrong = wait_snap(base, tok, lambda s: isinstance(s.get("salvage_rejection"), dict), timeout=110.0)
            assert snap_wrong["salvage_rejection"]["berth_id"] == "ceres_north_collar"
            assert snap_wrong["salvage_rejection"]["expected_berth"] == "tycho_south_collar"
            assert snap_wrong["tether_state"] == "ATTACHED"
            assert snap_wrong["credits"] == 0
            print(f"Live wrong-berth rejection verified at {snap_wrong['salvage_rejection']['berth_id']} (custody={snap_wrong['salvage_rejection']['custodian']}, credits=0)", flush=True)
            report["stages"]["3_wrong_berth"] = snap_wrong["salvage_rejection"]

            # Capture Stage 2 (Wrong Berth Rejection Banner in Native Godot + Chrome /helm!)
            capture_godot(sim_port, 1920, 1080, OUT_DIR / "native_2_wrong_berth_1920x1080.png")
            p2 = issue_pin(base, admin_tok, "helm-2", ["seat:helm", "seat:ops", "seat:engineering", "shipos:exec"])
            m2 = capture_chrome(f"{base}/helm?pin={p2}", 1280, 760, OUT_DIR / "web_helm_2_wrong_berth_1280x760.png")
            assert m2["reject_visible"] and not m2["overflow_x"] and not m2["console_errors"], f"web wrong berth failed: {m2}"
            report["chrome_checks"]["web_helm_2_wrong_berth_1280x760"] = {"overflow_x": m2["overflow_x"], "errors": m2["console_errors"]}

            # Divert live WITH cargo still under tow to the BOOKED berth (tycho_south_collar) -> Custody Receipt + 650 cr!
            st, r = http_json(f"{base}/api/v1/ships/resolute/actions", method="POST", token=tok, body={
                "type": "plot_course", "destination": None, "target_id": "tycho_south_collar", "arrival_mode": "RENDEZVOUS", "max_throttle": 0.10, "execute": True,
            })
            assert st == 200 and r.get("ok"), f"plot booked berth failed: {st} {r}"
            snap_done = wait_snap(base, tok, lambda s: isinstance(s.get("salvage_receipt"), dict) and s.get("credits") == 650, timeout=120.0)
            assert snap_done["salvage_receipt"]["id"] == "RCV-salvage_ice_core_01"
            assert snap_done["salvage_receipt"]["custodian"] == "tycho_south_collar"
            assert snap_done["salvage_receipt"]["reward_credits"] == 650
            assert snap_done.get("salvage_rejection") is None
            print(f"Live delivery verified! Receipt={snap_done['salvage_receipt']['id']} credits={snap_done['credits']} peak={snap_done['salvage_receipt']['peak_load_n']}N", flush=True)
            report["stages"]["4_delivered"] = snap_done["salvage_receipt"]
        finally:
            hb_stop.set()
            hb_thread.join(timeout=2.0)

        # Capture Stage 3 (Delivered Receipt in Native Godot 1280x760 & 1920x1080 + Chrome /helm & /ops!)
        capture_godot(sim_port, 1280, 760, OUT_DIR / "native_3_receipt_1280x760.png")
        capture_godot(sim_port, 1920, 1080, OUT_DIR / "native_3_receipt_1920x1080.png")
        p3 = issue_pin(base, admin_tok, "helm-3", ["seat:helm", "seat:ops", "seat:engineering", "shipos:exec"])
        m3 = capture_chrome(f"{base}/helm?pin={p3}", 1920, 1080, OUT_DIR / "web_helm_3_receipt_1920x1080.png")
        assert m3["receipt_visible"] and not m3["overflow_x"] and not m3["console_errors"], f"web helm receipt failed: {m3}"
        p4 = issue_pin(base, admin_tok, "ops-3", ["seat:ops", "shipos:exec"])
        m4 = capture_chrome(f"{base}/ops?pin={p4}", 1920, 1080, OUT_DIR / "web_ops_3_receipt_1920x1080.png")
        assert not m4["overflow_x"] and not m4["console_errors"], f"web ops receipt failed: {m4}"
        assert "RCV-salvage_ice_core_01" in m4["body_text"] and "650" in m4["body_text"], f"ops receipt missing text: {m4['body_text'][:400]}"
        report["chrome_checks"]["web_helm_3_receipt_1920x1080"] = {"overflow_x": m3["overflow_x"], "errors": m3["console_errors"]}
        report["chrome_checks"]["web_ops_3_receipt_1920x1080"] = {"overflow_x": m4["overflow_x"], "errors": m4["console_errors"]}

        # Save checkpoint to disk via live sector_save action!
        st, r = http_json(f"{base}/api/v1/ships/resolute/actions", method="POST", token=tok, body={
            "type": "sector_save",
        })
        assert st == 200 and r.get("ok"), f"sector_save failed: {st} {r}"
        time.sleep(0.3)
        assert save_file.exists() and save_file.stat().st_size > 200, "cold save file not written"
    finally:
        stop_stack(srv, gw)

    # ---- RUN 2: Cold reload from disk (--load-save) -> verify preserved receipt/credits & NO double payout! ----
    srv2, gw2, sim_port2, base2, tok2, admin_tok2 = start_stack("salvage_job_01", load_save=save_file)
    try:
        snap_cold = wait_snap(base2, tok2, lambda s: s.get("credits") == 650 and isinstance(s.get("salvage_receipt"), dict))
        assert snap_cold["salvage_receipt"]["id"] == "RCV-salvage_ice_core_01"
        assert snap_cold["completed_contracts"] == ["salvage_ice_core_01"]
        assert snap_cold["contracts"]["salvage_ice_core_01"]["status"] == "COMPLETED"

        # Claim helm & ops and try duplicate accept + duplicate deliver -> both MUST be denied with credits staying 650!
        http_json(f"{base2}/api/v1/ships/resolute/seats/helm/claim", method="POST", token=tok2, body={})
        http_json(f"{base2}/api/v1/ships/resolute/seats/ops/claim", method="POST", token=tok2, body={})
        st_a, r_a = http_json(f"{base2}/api/v1/ships/resolute/actions", method="POST", token=tok2, body={
            "type": "contract", "contract_id": "salvage_ice_core_01",
        })
        assert r_a.get("ack", {}).get("status") == "denied" and "contract_already_completed" in str(r_a.get("ack", {}).get("reason")), f"duplicate accept should be denied: {st_a} {r_a}"
        st_d, r_d = http_json(f"{base2}/api/v1/ships/resolute/actions", method="POST", token=tok2, body={
            "type": "ops", "action": "deliver_salvage", "params": {},
        })
        assert r_d.get("ack", {}).get("status") == "denied" and r_d.get("ack", {}).get("reason") == "no_active_salvage_contract", f"duplicate deliver should be denied: {st_d} {r_d}"
        time.sleep(0.5)
        snap_after = wait_snap(base2, tok2, lambda s: s.get("credits") == 650)
        assert snap_after["credits"] == 650
        p5 = issue_pin(base2, admin_tok2, "helm-cold", ["seat:helm", "seat:ops", "shipos:exec"])
        m5 = capture_chrome(f"{base2}/helm?pin={p5}", 1280, 760, OUT_DIR / "web_helm_4_cold_reload_1280x760.png")
        assert m5["receipt_visible"] and not m5["overflow_x"] and not m5["console_errors"], f"cold reload web failed: {m5}"
        report["chrome_checks"]["web_helm_4_cold_reload_1280x760"] = {"overflow_x": m5["overflow_x"], "errors": m5["console_errors"]}
        report["stages"]["5_cold_reload"] = {
            "credits": snap_after["credits"],
            "receipt_id": snap_after["salvage_receipt"]["id"],
            "duplicate_accept_reason": r_a.get("ack", {}).get("reason"),
            "duplicate_deliver_reason": r_d.get("ack", {}).get("reason"),
        }
    finally:
        stop_stack(srv2, gw2)

    (OUT_DIR / "proof_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("SPRINT 73 LIVE SALVAGE JOB PROOF PASSED! Report:", OUT_DIR / "proof_report.json")


def recapture_connected_native():
    """Fast recapture of connected RTX 3060 native frames for Accept, Wrong-Berth, and Cold-Reloaded Receipt."""
    from flight_lab.server import FlightServer
    from flight_lab.simulation import Simulation
    from flight_lab.wire import VERSION_V3

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # 1) Accept stage (fresh salvage_job_01)
    sim1 = Simulation("salvage_job_01", seed=73, solo_mode=True)
    with FlightServer(sim1, 0, bind_host="127.0.0.1", wire_version=VERSION_V3) as srv:
        t = threading.Thread(target=srv.run, daemon=True)
        t.start()
        capture_godot(srv.address[1], 1280, 760, OUT_DIR / "native_1_accept_1280x760.png")
        capture_godot(srv.address[1], 1920, 1080, OUT_DIR / "native_1_accept_1920x1080.png")

    # 2) Wrong-berth rejection stage (active tow at ceres_north_collar)
    sim2 = Simulation("salvage_job_01", seed=73, solo_mode=True)
    seq = 1
    def _d(k, **kw):
        nonlocal seq
        seq += 1
        return sim2.step([("p", {"v": 2, "type": k, "epoch": sim2.epoch, "session": "p", "seq": seq, "seen_tick": sim2.tick, **kw})])
    _d("claim", seat="helm")
    _d("contract", contract_id="salvage_ice_core_01")
    pod = sim2._find_contact("freight_pod_08")
    wrong = sim2._find_contact("ceres_north_collar")
    sim2.primary_ship.motion.position = (pod["position_m"][0] - 12.0, pod["position_m"][1], 0.0)
    _d("tether", action="attach", target_id="freight_pod_08")
    sim2.primary_ship.motion.position = (wrong["position_m"][0] + 24.0, wrong["position_m"][1], 0.0)
    pod["position_m"] = [wrong["position_m"][0] + 36.0, wrong["position_m"][1], 0.0]
    sim2.step()
    assert sim2.primary_ship.sector.last_salvage_rejection is not None
    with FlightServer(sim2, 0, bind_host="127.0.0.1", wire_version=VERSION_V3) as srv:
        t = threading.Thread(target=srv.run, daemon=True)
        t.start()
        capture_godot(srv.address[1], 1920, 1080, OUT_DIR / "native_2_wrong_berth_1920x1080.png")

    # 3) Cold-reloaded Delivered Receipt stage from the real disk save written by the live proof!
    save_file = OUT_DIR / "salvage_job_01_cold_save.json"
    assert save_file.exists(), f"missing {save_file}"
    sim3 = Simulation.from_checkpoint(save_file, solo_mode=True)
    with FlightServer(sim3, 0, bind_host="127.0.0.1", wire_version=VERSION_V3) as srv:
        t = threading.Thread(target=srv.run, daemon=True)
        t.start()
        capture_godot(srv.address[1], 1280, 760, OUT_DIR / "native_3_receipt_1280x760.png")
        capture_godot(srv.address[1], 1920, 1080, OUT_DIR / "native_3_receipt_1920x1080.png")
    print("CONNECTED NATIVE RTX 3060 CAPTURES COMPLETE")


if __name__ == "__main__":
    if "--native-captures" in sys.argv:
        recapture_connected_native()
    else:
        main()
