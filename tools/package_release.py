"""Standalone Linux/Windows release packager and clean-room server verification (ADR-040)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.request import Request, urlopen
import zipfile

from flight_lab.shipos_cli import ShipOSClient
from flight_lab.wire import VERSION_V3

ROOT = Path(__file__).resolve().parents[1]
RELEASE_DIR = ROOT / "build" / "release"
EXCLUDE_DIRS = {"__pycache__", ".godot", ".git", "build", ".venv", "tests", "scratch"}
EXCLUDE_EXTS = {".pyc", ".pyo", ".jsonl"}


def _iter_dist_files():
    for top_dir in ("flight_lab", "cockpit", "web_cockpit"):
        base = ROOT / top_dir
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if path.is_dir():
                continue
            rel = path.relative_to(ROOT)
            if any(part in EXCLUDE_DIRS for part in rel.parts) or path.suffix in EXCLUDE_EXTS:
                continue
            yield path, rel.as_posix()
    for doc in (
        "VERSION",
        "README.md",
        "UAT_PLAYBOOK.md",
        "docs/openapi_v1.json",
        "docs/asyncapi_v1.json",
        "docs/openapi_v2.json",
        "docs/asyncapi_v2.json",
        "docs/LORE_AND_COPY_GUIDE.md",
        "docs/TRACK_F_HARDENING_AUDIT.md",
        "docs/persistent/PU_OPERATIONS_RUNBOOK.md",
    ):
        p = ROOT / doc
        if p.exists():
            yield p, doc


def _launch_scripts(version_str: str) -> dict[str, tuple[str, int]]:
    return {
        "run_client.sh": (
            f"#!/usr/bin/env bash\nset -euo pipefail\ncd \"$(dirname \"$0\")\"\nexec \"${{GODOT:-godot}}\" --path cockpit --single-window --rendering-driver vulkan \"$@\"\n",
            0o755,
        ),
        "run_dedicated_server.sh": (
            f"#!/usr/bin/env bash\nset -euo pipefail\ncd \"$(dirname \"$0\")\"\nexec python3 -m flight_lab.dedicated \"$@\"\n",
            0o755,
        ),
        "run_universe_server.sh": (
            f"#!/usr/bin/env bash\nset -euo pipefail\ncd \"$(dirname \"$0\")\"\nexec python3 -m flight_lab.universe_cli serve \"$@\"\n",
            0o755,
        ),
        "run_client.bat": (
            "@echo off\r\ncd /d \"%~dp0\"\r\nset GODOT_BIN=%GODOT%\r\nif \"%GODOT_BIN%\"==\"\" set GODOT_BIN=godot\r\n%GODOT_BIN% --path cockpit --single-window --rendering-driver vulkan %*\r\n",
            0o644,
        ),
        "run_dedicated_server.bat": (
            "@echo off\r\ncd /d \"%~dp0\"\r\npython -m flight_lab.dedicated %*\r\n",
            0o644,
        ),
        "run_universe_server.bat": (
            "@echo off\r\ncd /d \"%~dp0\"\r\npython -m flight_lab.universe_cli serve %*\r\n",
            0o644,
        ),
    }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_packages() -> dict:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"spaceship-sim-v3-{version}"
    linux_tar = RELEASE_DIR / f"{stem}-linux-x86_64.tar.gz"
    win_zip = RELEASE_DIR / f"{stem}-windows-x86_64.zip"
    scripts = _launch_scripts(version)

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / stem
        stage.mkdir(parents=True, exist_ok=True)
        file_count = 0
        for src, rel in _iter_dist_files():
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            file_count += 1
        for sname, (content, mode) in scripts.items():
            sp = stage / sname
            sp.write_text(content, encoding="utf-8")
            os.chmod(sp, mode)

        with tarfile.open(linux_tar, "w:gz") as tf:
            tf.add(stage, arcname=stem)

        with zipfile.ZipFile(win_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fpath in sorted(stage.rglob("*")):
                if fpath.is_file():
                    zf.write(fpath, arcname=f"{stem}/{fpath.relative_to(stage).as_posix()}")

    checksums = RELEASE_DIR / "SHA256SUMS.txt"
    lines = [
        f"{_sha256_file(linux_tar)}  {linux_tar.name}",
        f"{_sha256_file(win_zip)}  {win_zip.name}",
    ]
    checksums.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "version": version,
        "files_bundled": file_count + len(scripts),
        "linux_tar": str(linux_tar),
        "linux_bytes": linux_tar.stat().st_size,
        "windows_zip": str(win_zip),
        "windows_bytes": win_zip.stat().st_size,
        "checksums": str(checksums),
    }


def verify_clean_room(linux_tar_path: str) -> dict:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    stem = f"spaceship-sim-v3-{version}"
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(linux_tar_path, "r:gz") as tf:
            tf.extractall(tmp, filter="data")
        bundle_dir = Path(tmp) / stem
        ready_file = Path(tmp) / "clean_room_ready.json"
        proc = subprocess.Popen(
            [
                "bash", str(bundle_dir / "run_dedicated_server.sh"),
                "--port", "0", "--scenario", "campaign_m14", "--ready-file", str(ready_file),
            ],
            cwd=bundle_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 10.0
            while not ready_file.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert ready_file.exists(), "Clean-room dedicated server did not announce readiness"
            info = json.loads(ready_file.read_text(encoding="utf-8"))
            assert info["v"] == VERSION_V3
            cli = ShipOSClient("127.0.0.1", int(info["port"]))
            try:
                assert cli.version == VERSION_V3
                ack, rep = cli.run_line("status")
                assert ack["status"] == "accepted", f"Unexpected ack: {ack}"
                assert "rocinante" in rep["text"].lower()
            finally:
                cli.close()
        finally:
            proc.terminate()
            rc = proc.wait(timeout=5.0)
            if proc.stdout:
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
            assert rc in (0, -15), f"Unexpected server exit code {rc}"

        # Also clean-room verify Persistent Universe Sol server + bundled Web Cockpit + operational metrics!
        pu_db = Path(tmp) / "clean_sol.db"
        pu_tokens = Path(tmp) / "clean_tokens.json"
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        subprocess.run(
            [
                sys.executable, "-m", "flight_lab.universe_cli", "create",
                "--db", str(pu_db), "--universe-id", "clean_sol",
                "--catalogue", "sol", "--out-tokens", str(pu_tokens),
            ],
            cwd=bundle_dir, env=clean_env, capture_output=True, text=True, check=True, timeout=30,
        )
        tok_doc = json.loads(pu_tokens.read_text(encoding="utf-8"))
        adm_tok = tok_doc["accounts"]["admin"]["token"]
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            pu_port = int(s.getsockname()[1])
        pu_proc = subprocess.Popen(
            [
                "bash", str(bundle_dir / "run_universe_server.sh"),
                "--db", str(pu_db), "--universe-id", "clean_sol", "--port", str(pu_port), "--rate", "1",
            ],
            cwd=bundle_dir, env=clean_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        pu_npc_ships = 0
        try:
            pu_base = f"http://127.0.0.1:{pu_port}"
            deadline = time.monotonic() + 15.0
            ready_ok = False
            while time.monotonic() < deadline:
                try:
                    with urlopen(f"{pu_base}/ready", timeout=1.5) as resp:
                        if resp.status == 200 and json.loads(resp.read().decode("utf-8")).get("ready"):
                            ready_ok = True
                            break
                except Exception:
                    time.sleep(0.05)
            assert ready_ok, "Clean-room Persistent Universe server did not become READY"
            with urlopen(f"{pu_base}/universe", timeout=3.0) as resp:
                html_txt = resp.read().decode("utf-8")
                assert resp.status == 200 and "PERSISTENT UNIVERSE" in html_txt.upper()
            req_m = Request(f"{pu_base}/api/v2/admin/metrics", headers={"Authorization": f"Bearer {adm_tok}"})
            with urlopen(req_m, timeout=3.0) as resp:
                metrics = json.loads(resp.read().decode("utf-8"))
                assert resp.status == 200 and metrics["ledger"]["ok"], metrics
                assert metrics["alerts"] == [], metrics
                pu_npc_ships = int(metrics["logistics"]["total_npc_vessels"])
                assert pu_npc_ships >= 100, metrics
        finally:
            pu_proc.terminate()
            pu_rc = pu_proc.wait(timeout=8.0)
            if pu_proc.stdout:
                pu_proc.stdout.close()
            if pu_proc.stderr:
                pu_proc.stderr.close()
            assert pu_rc in (0, -15), f"Unexpected PU server exit code {pu_rc}"
        st_post = subprocess.run(
            [sys.executable, "-m", "flight_lab.universe_cli", "status", "--db", str(pu_db), "--universe-id", "clean_sol"],
            cwd=bundle_dir, env=clean_env, capture_output=True, text=True, check=True, timeout=15,
        )
        assert json.loads(st_post.stdout)["lifecycle"] == "READY"
    return {
        "clean_room_verified": True,
        "version": version,
        "wire_version": VERSION_V3,
        "pu_clean_room_verified": True,
        "pu_web_universe_ok": True,
        "pu_npc_ships": pu_npc_ships,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-clean-room", action="store_true", help="extract Linux bundle in temp dir and boot-test dedicated server")
    args = parser.parse_args()
    summary = build_packages()
    if args.verify_clean_room:
        summary["clean_room"] = verify_clean_room(summary["linux_tar"])
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
