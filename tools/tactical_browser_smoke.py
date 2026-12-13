"""Exercise Mission 0B with real Chrome clicks on a disposable local server."""
from __future__ import annotations

import argparse
import asyncio
import base64
from contextlib import asynccontextmanager, suppress
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3
from flight_lab.ws_client import AsyncWsClient, http_json


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = "tactical_qualification_01"
LOOPBACK = "127.0.0.1"
SEED = 52


class Browser:
    def __init__(self, client):
        self.client = client
        self.counter = 0
        self.errors = []
        self.touch = False

    async def call(self, method, **params):
        self.counter += 1
        await self.client.send_json({"id": self.counter, "method": method, "params": params})
        async with asyncio.timeout(10):
            while True:
                packet = await self.client.recv_json()
                if packet is None:
                    raise RuntimeError("Chrome DevTools disconnected")
                if packet.get("id") == self.counter:
                    if "error" in packet:
                        raise RuntimeError(f"{method}: {packet['error']['message']}")
                    return packet["result"]
                if packet.get("method") == "Runtime.exceptionThrown":
                    exc = packet["params"]["exceptionDetails"]
                    self.errors.append(exc.get("exception", {}).get("description", exc.get("text")))
                if packet.get("method") == "Log.entryAdded":
                    entry = packet["params"]["entry"]
                    if entry["level"] == "error":
                        self.errors.append(f"{urlsplit(entry.get('url', '')).path} {entry['text']}".strip())
                if packet.get("method") == "Runtime.consoleAPICalled" and packet["params"]["type"] == "error":
                    self.errors.append(" ".join(str(a.get("value") or a.get("description"))
                                                for a in packet["params"]["args"]))

    async def evaluate(self, expression):
        result = await self.call("Runtime.evaluate", expression=expression, returnByValue=True)
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"]["text"])
        return result["result"].get("value")

    async def wait(self, expression, description, timeout=8):
        stop = time.monotonic() + timeout
        while time.monotonic() < stop:
            if value := await self.evaluate(expression):
                return value
            await asyncio.sleep(0.06)
        page = await self.evaluate("({pathname: location.pathname, title: document.title, "
                                   "text: document.body?.innerText.slice(0, 600)})")
        raise AssertionError(f"Expected {description}. Page {page}. Browser errors {self.errors}")

    async def navigate(self, url):
        result = await self.call("Page.navigate", url=url)
        if result.get("errorText"):
            raise RuntimeError(f"Could not load local page. {result['errorText']}")

    async def button(self, label, selector="button"):
        rect = await self.wait(
            f"""(() => {{
              const button = [...document.querySelectorAll({json.dumps(selector)})].find(b =>
                  b.textContent.trim() === {json.dumps(label)} && b.getClientRects().length &&
                  !b.disabled && b.getAttribute('aria-disabled') !== 'true');
              if (!button) return null;
              button.scrollIntoView({{block: 'center'}});
              const r = button.getBoundingClientRect();
              const x = r.left + r.width / 2, y = r.top + r.height / 2;
              return button.contains(document.elementFromPoint(x,y)) ? {{x,y}} : null;
            }})()""",
            f"enabled, visible {label!r} button",
        )
        if self.touch:
            await self.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[rect])
            await self.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        else:
            await self.call("Input.dispatchMouseEvent", type="mousePressed", button="left", clickCount=1, **rect)
            await self.call("Input.dispatchMouseEvent", type="mouseReleased", button="left", clickCount=1, **rect)

    async def text(self, selector, text):
        await self.wait(
            f"document.querySelector({json.dumps(selector)})?.textContent.includes({json.dumps(text)})",
            f"{text!r} in {selector}",
        )

    async def screenshot(self, path):
        await self.evaluate("window.scrollTo(0,0)")
        data = await self.call("Page.captureScreenshot", format="png", fromSurface=True)
        path.write_bytes(base64.b64decode(data["data"]))


@asynccontextmanager
async def chrome(executable, out_dir, name):
    with tempfile.TemporaryDirectory(prefix="ssv3-browser-", ignore_cleanup_errors=True) as profile:
        with (out_dir / f"{name}-chrome.log").open("wb") as log:
            process = await asyncio.create_subprocess_exec(
                executable, "--headless=new", "--disable-gpu", "--disable-background-networking",
                "--disable-component-update", "--disable-default-apps", "--disable-sync",
                "--no-first-run", "--no-default-browser-check", "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                f"--remote-debugging-address={LOOPBACK}", "--remote-debugging-port=0",
                f"--user-data-dir={profile}", "about:blank",
                stdout=asyncio.subprocess.DEVNULL, stderr=log,
            )
            client = None
            try:
                port_file = Path(profile) / "DevToolsActivePort"
                async with asyncio.timeout(10):
                    while not port_file.exists() and process.returncode is None:
                        await asyncio.sleep(0.05)
                if not port_file.is_file():
                    raise RuntimeError(f"Chrome did not start. See {log.name}")
                port = int(port_file.read_text().splitlines()[0])
                status, _, targets = await asyncio.to_thread(http_json, f"http://{LOOPBACK}:{port}/json/list")
                if status != 200:
                    raise RuntimeError("Chrome target discovery failed")
                page = next(target for target in targets if target["type"] == "page")
                client = AsyncWsClient(LOOPBACK, port, urlsplit(page["webSocketDebuggerUrl"]).path)
                if await client.connect() != 101:
                    raise RuntimeError("Chrome DevTools WebSocket upgrade failed")
                browser = Browser(client)
                for domain in ("Runtime", "Page", "Log"):
                    await browser.call(domain + ".enable")
                yield browser
            finally:
                if process.returncode is None:
                    if client and client.status_code == 101:
                        with suppress(ConnectionError):
                            await client.send_json({"id": browser.counter + 1, "method": "Browser.close"})
                    else:
                        process.terminate()
                    try:
                        await asyncio.wait_for(process.wait(), timeout=3)
                    except TimeoutError:
                        process.kill()
                        await process.wait()
                if client:
                    await client.close()


async def qualify(browser, base, pin, width, height, out_dir, name):
    browser.touch = name == "tablet"
    await browser.call("Emulation.setDeviceMetricsOverride", width=width, height=height,
                       deviceScaleFactor=2 if browser.touch else 1, mobile=browser.touch)
    await browser.call("Emulation.setTouchEmulationEnabled", enabled=browser.touch)
    await browser.navigate(base + "/")
    # Use the hub route and native pairing dialog. This creates the same scoped
    # game connection as a real tablet, without preloading browser state.
    await browser.wait("Boolean(document.querySelector('#pair-dialog[open]'))", "pairing dialog")
    await browser.evaluate("document.querySelector('#pair-dialog input').focus()")
    await browser.call("Input.insertText", text=pin)
    await browser.button("CLAIM PIN")
    await browser.wait("!document.querySelector('#pair-dialog')?.open", "completed pairing")
    await browser.button("OPEN /TACTICAL", "a")
    await browser.text(".tactical-watch", "Take the watch")
    await browser.button("Claim Tactical")
    await browser.text(".tactical-owner", "Your watch")
    await browser.button("Report ready")
    await browser.text(".tactical-pin-list", "KITE 07")
    await browser.text(".tactical-pin-list", "RANGE A")
    layout = await browser.evaluate("""(() => {
      const radar = document.querySelector("expanse-radar-plot");
      const canvas = radar.shadowRoot.querySelector("canvas");
      const r = canvas.getBoundingClientRect();
      return {width: innerWidth, height: innerHeight, scrollWidth: document.documentElement.scrollWidth,
        plotCssWidth: r.width, plotPixelWidth: canvas.width, dpr: devicePixelRatio};
    })()""")
    if layout["width"] != width or layout["scrollWidth"] > width:
        raise AssertionError(f"Unexpected horizontal scroll at {width} × {height}. {layout}")
    if abs(layout["plotPixelWidth"] - layout["plotCssWidth"] * layout["dpr"]) > 3:
        raise AssertionError(f"Plot backing resolution does not match device pixel ratio. {layout}")
    await browser.screenshot(out_dir / f"{name}-readback.png")
    await browser.button("MICA 12")
    await browser.text(".tactical-feedback", "Check pin")
    await browser.button("KITE 07")
    await browser.button("12 available")
    await browser.button("Authorise exercise · 2 credits")
    await browser.button("Authorise exercise · 3 credits")
    await browser.button("Review service request")
    await browser.button("Engineering", ".tactical-actions button")
    await browser.button("Begin interruption")
    await browser.button("Resume current attempt")
    await browser.button("Dummy · 3 credits")
    await browser.button("Ferry · 2 credits")
    await browser.button("Stand down and debrief")
    await browser.text(".tactical-brief", "10 credits spent")
    await browser.screenshot(out_dir / f"{name}-qualified.png")

    # A shipmate can inspect the same completed operation on another station.
    # This paired Tactical principal cannot claim Engineering.
    await browser.navigate(base + "/engineering")
    await browser.text(".tactical-brief", "10 credits spent")
    can_claim_engineering = await browser.evaluate(
        "[...document.querySelectorAll('.tactical-watch button')].some(b => "
        "b.textContent === 'Claim Engineering' && b.getClientRects().length > 0)"
    )
    if can_claim_engineering:
        raise AssertionError("Tactical pairing exposed an Engineering task claim")
    if browser.errors:
        raise AssertionError(f"Chrome reported page errors. {browser.errors}")
    return layout


async def run_case(chrome_path, width, height, out_dir, name):
    sim = Simulation(FIXTURE, seed=SEED, solo_mode=False)
    with FlightServer(sim, 0, bind_host=LOOPBACK, wire_version=VERSION_V3) as server:
        worker = threading.Thread(target=server.run, daemon=True)
        worker.start()
        gateway = ShipApiGateway(LOOPBACK, server.address[1], web_bind=LOOPBACK, web_port=0)
        try:
            _, port = await gateway.start()
            pin = gateway.registry.create_pin(label=f"smoke-{name}", ships=[sim.primary_ship_id],
                                              scopes=["seat:tactical"], ttl_s=180)
            async with chrome(chrome_path, out_dir, name) as browser:
                layout = await qualify(browser, f"http://{LOOPBACK}:{port}", pin.pin, width, height, out_dir, name)
        finally:
            await gateway.close()
            server.stop()
            worker.join(timeout=3)
            if worker.is_alive():
                raise RuntimeError("FlightServer did not stop")
    debrief = sim.debrief or {}
    result = debrief.get("tactical", {})
    if sim.outcome != "QUALIFIED" or any(result.get(key) != value for key, value in {
        "protection": 2, "dummy": 2, "spent": 10, "stood_down": True, "skipped": [],
    }.items()):
        raise AssertionError(f"{name} did not record a full qualification. {sim.outcome} {result}")
    return {"viewport": layout, "input": "touch" if name == "tablet" else "mouse",
            "finish_tick": debrief["finish_tick"], "result": result}


async def run(chrome_path, out_dir):
    results = {"fixture": FIXTURE, "seed": SEED, "wire": VERSION_V3,
               "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
               "dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip()),
               "browser": subprocess.check_output([chrome_path, "--version"], text=True).strip()}
    for name, width, height in (("desktop", 1440, 960), ("tablet", 1024, 768)):
        results[name] = await run_case(chrome_path, width, height, out_dir, name)
    (out_dir / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    print(out_dir)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium"),
                        help="Chrome or Chromium executable")
    args = parser.parse_args()
    if not args.chrome:
        parser.error("Specify a local Chrome or Chromium executable with --chrome.")
    out_dir = ROOT / "build" / datetime.now().strftime("tactical-browser-%Y%m%d-%H%M%S-%f")
    out_dir.mkdir(parents=True)
    print(f"Browser smoke evidence in {out_dir}", flush=True)
    asyncio.run(run(args.chrome, out_dir))


if __name__ == "__main__":
    main()
