"""Stdlib-only UAT Click-to-Pin Feedback store, Markdown inbox renderer, and CLI (UAT-01, ADR-149)."""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import sys
from typing import Any

ALLOWED_CATEGORIES = ("bug", "confusing_copy", "not_fun", "layout", "idea")
ALLOWED_SEVERITIES = ("blocker", "annoying", "nit")
ALLOWED_STATUSES = ("OPEN", "TRIAGED", "FIXED", "VERIFIED", "WONTFIX")
MAX_PNG_BYTES = 2_500_000
MAX_NOTE_CHARS = 4000
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
INBOX_JSONL_NAME = "inbox.jsonl"
INBOX_MD_NAME = "UAT_FEEDBACK_INBOX.md"
ALLOWED_STEP_STATUSES = ("PENDING", "PASS", "FLAGGED", "SKIPPED")

UAT_CHECKLIST_TRACKS: tuple[dict[str, Any], ...] = (
    {
        "track_id": "basics",
        "title": "1 · Basics",
        "steps": [
            {"id": "UAT-B01", "title": "Check ship status", "prompt": "Sign in and confirm your ship status and location appear cleanly."},
            {"id": "UAT-B02", "title": "Simple vs Advanced", "prompt": "Toggle Simple vs Advanced Mode and verify clutter hides and expands cleanly."},
            {"id": "UAT-B03", "title": "Plot a local route", "prompt": "Open the Orbital Map, plot a local Ceres route, and inspect flight options."},
            {"id": "UAT-B04", "title": "Watch Burn Timeline", "prompt": "Approve a route or undock and observe the live Burn Timeline and ETA."},
            {"id": "UAT-B05", "title": "Compare drives", "prompt": "Open Visual Shipyard & Sol Range Calculator and compare drive profiles."},
            {"id": "UAT-B06", "title": "Check My Fleet", "prompt": "Open My Fleet Overview and inspect controllable ship cards."},
        ],
    },
    {
        "track_id": "freight",
        "title": "2 · Freight & Industrial",
        "steps": [
            {"id": "UAT-E01", "title": "Pick a local job", "prompt": "Pick a Local Freight Job (verify $0 provided cargo and Active Mission Card)."},
            {"id": "UAT-E02", "title": "Move or deliver cargo", "prompt": "Load, deliver, or advance a freight run and check credit payout."},
            {"id": "UAT-E03", "title": "Refuel at depot", "prompt": "Refuel or service your ship while docked at a depot."},
            {"id": "UAT-E04", "title": "Hangar / Standing jobs", "prompt": "Inspect Station Hangar / Refinery or Standing Contracts."},
        ],
    },
    {
        "track_id": "story_ops",
        "title": "3 · Story, Combat & Pin",
        "steps": [
            {"id": "UAT-C01", "title": "Start a Story Arc", "prompt": "Open Faction Story Arcs, start an arc, pick a branch, and claim Chapter 1."},
            {"id": "UAT-C02", "title": "Check fire guidance", "prompt": "Check Tactical / Ops sensors and fire solution contact guidance."},
            {"id": "UAT-C03", "title": "Check Sector Crises", "prompt": "Inspect Sector Crises or Ambient Events."},
            {"id": "UAT-C04", "title": "Pin feedback", "prompt": "Use BUG / PIN (Alt+F12) to pin any UI element and submit a note."},
        ],
    },
)


def default_feedback_dir() -> Path:
    env = os.environ.get("SSV3_UAT_FEEDBACK_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    return Path.home() / ".local" / "share" / "spaceship-sim-v3" / "uat_feedback"


def _resolve_dir(base_dir: Path | str | None = None) -> Path:
    if base_dir is None:
        return default_feedback_dir()
    return Path(base_dir).expanduser()


def _clean_text(val: Any, max_len: int) -> str:
    s = str(val or "").strip()
    if len(s) > max_len:
        return s[:max_len]
    return s


def _sanitize_element(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for k, lim in (
        ("selector", 300),
        ("node_path", 300),
        ("id", 120),
        ("name", 120),
        ("tag", 64),
        ("kind", 64),
        ("text", 240),
    ):
        v = raw.get(k)
        if v is not None and str(v).strip():
            out[k] = _clean_text(v, lim)
    rect = raw.get("rect")
    if isinstance(rect, dict):
        clean_rect: dict[str, float] = {}
        for rk in ("x", "y", "w", "h"):
            try:
                clean_rect[rk] = round(float(rect.get(rk, 0.0)), 1)
            except (TypeError, ValueError):
                pass
        if clean_rect:
            out["rect"] = clean_rect
    return out


def _sanitize_context(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for k, lim in (
        ("ship_id", 80),
        ("frame_id", 80),
        ("docked_station_id", 80),
        ("ui_mode", 40),
        ("viewport", 64),
        ("url", 320),
        ("client_version", 64),
    ):
        v = raw.get(k)
        if v is not None and str(v).strip():
            out[k] = _clean_text(v, lim)
    if raw.get("sim_time_s") is not None:
        try:
            out["sim_time_s"] = round(float(raw["sim_time_s"]), 2)
        except (TypeError, ValueError):
            pass
    errs = raw.get("recent_errors")
    if isinstance(errs, list):
        clean_errs = [_clean_text(x, 300) for x in errs[:10] if str(x or "").strip()]
        if clean_errs:
            out["recent_errors"] = clean_errs
    return out


def _read_all_entries(target_dir: Path) -> list[dict[str, Any]]:
    jsonl_path = target_dir / INBOX_JSONL_NAME
    if not jsonl_path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in jsonl_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                entries.append(parsed)
        except json.JSONDecodeError:
            continue
    return entries


def _write_all_entries_atomic(target_dir: Path, entries: list[dict[str, Any]]) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = target_dir / INBOX_JSONL_NAME
    tmp_path = target_dir / f".{INBOX_JSONL_NAME}.tmp"
    content = "".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n" for e in entries)
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, jsonl_path)


def _fmt_entry_md(entry: dict[str, Any]) -> str:
    eid = str(entry.get("id", "unknown"))
    ts = str(entry.get("created_at", ""))
    status = str(entry.get("status", "OPEN")).upper()
    sev = str(entry.get("severity", "annoying")).upper()
    cat = str(entry.get("category", "bug"))
    surface = str(entry.get("surface", "unknown"))
    step_id = str(entry.get("uat_step_id", "")).strip()
    note = str(entry.get("note", "")).strip().replace("\r\n", "\n")
    el = entry.get("element") if isinstance(entry.get("element"), dict) else {}
    ctx = entry.get("context") if isinstance(entry.get("context"), dict) else {}

    hdr_parts = [f"### [{status}] `{eid}` · {sev} · `{cat}` · `{surface}`"]
    if step_id:
        hdr_parts.append(f"· step `{step_id}`")
    lines = [" ".join(hdr_parts), f"- **When:** {ts}"]
    who = str(entry.get("principal_id", "")).strip()
    role = str(entry.get("principal_role", "")).strip()
    if who or role:
        lines.append(f"- **Reporter:** `{who or 'local'}` ({role or 'local'})")

    el_path = el.get("selector") or el.get("node_path") or el.get("id") or el.get("name") or ""
    el_txt = el.get("text") or ""
    if el_path or el_txt:
        el_desc = f"`{el_path}`" if el_path else "(unnamed)"
        if el_txt:
            el_desc += f' — "{el_txt}"'
        rect = el.get("rect")
        if isinstance(rect, dict):
            el_desc += f" @ ({rect.get('x', 0)}, {rect.get('y', 0)}, {rect.get('w', 0)}×{rect.get('h', 0)})"
        lines.append(f"- **Element:** {el_desc}")

    ctx_bits: list[str] = []
    for ck in ("ship_id", "frame_id", "docked_station_id", "ui_mode", "viewport"):
        if ctx.get(ck):
            ctx_bits.append(f"{ck}=`{ctx[ck]}`")
    if ctx.get("sim_time_s") is not None:
        ctx_bits.append(f"sim_t=`{ctx['sim_time_s']}s`")
    if entry.get("server_build"):
        ctx_bits.append(f"build=`{entry['server_build']}`")
    if ctx_bits:
        lines.append(f"- **Context:** {', '.join(ctx_bits)}")

    cap = str(entry.get("screenshot_rel", "")).strip()
    if cap:
        lines.append(f"- **Screenshot:** [{cap}]({cap})")

    quoted = "\n".join(f"> {ln}" for ln in note.splitlines()) if note else "> (empty)"
    lines.append("- **Note:**")
    lines.append(quoted)

    errs = ctx.get("recent_errors")
    if isinstance(errs, list) and errs:
        lines.append("- **Recent errors:**")
        for er in errs[:5]:
            lines.append(f"  - `{er}`")

    res_note = str(entry.get("resolution_note", "")).strip()
    if res_note:
        lines.append(f"- **Resolution:** {res_note}")
    lines.append("")
    return "\n".join(lines)


def render_inbox_markdown(base_dir: Path | str | None = None) -> Path:
    target_dir = _resolve_dir(base_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    entries = _read_all_entries(target_dir)
    entries_sorted = list(reversed(entries))
    open_items = [e for e in entries_sorted if str(e.get("status", "OPEN")).upper() == "OPEN"]
    other_items = [e for e in entries_sorted if str(e.get("status", "OPEN")).upper() != "OPEN"]

    parts: list[str] = [
        "# Spaceship Sim V3 · UAT Feedback Inbox",
        "",
        f"Updated: `{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}` · "
        f"Open: **{len(open_items)}** · Total: **{len(entries_sorted)}**",
        "",
        "Generated automatically by `flight_lab/uat_feedback.py`. "
        "Do not edit directly; triage via `python3 -m flight_lab.uat_feedback resolve <id> --status FIXED --note '...'`.",
        "",
        f"## Open ({len(open_items)})",
        "",
    ]
    if open_items:
        for e in open_items:
            parts.append(_fmt_entry_md(e))
    else:
        parts.extend(["_No open feedback items._", ""])

    if other_items:
        parts.extend([f"## Triaged / Resolved ({len(other_items)})", ""])
        for e in other_items:
            parts.append(_fmt_entry_md(e))

    md_path = target_dir / INBOX_MD_NAME
    tmp_path = target_dir / f".{INBOX_MD_NAME}.tmp"
    tmp_path.write_text("\n".join(parts), encoding="utf-8")
    os.replace(tmp_path, md_path)
    return md_path


def save_feedback_entry(
    payload: dict[str, Any],
    *,
    base_dir: Path | str | None = None,
    principal_id: str = "",
    principal_role: str = "",
    server_build: str = "",
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "error": "invalid_payload", "http_status": 400}

    note = _clean_text(payload.get("note"), MAX_NOTE_CHARS)
    if not note:
        return {"ok": False, "error": "note_required", "http_status": 400}

    cat = str(payload.get("category") or "bug").strip().lower()
    if cat not in ALLOWED_CATEGORIES:
        cat = "bug"
    sev = str(payload.get("severity") or "annoying").strip().lower()
    if sev not in ALLOWED_SEVERITIES:
        sev = "annoying"
    surface = _clean_text(payload.get("surface") or "unknown", 64) or "unknown"
    step_id = _clean_text(payload.get("uat_step_id"), 80)

    target_dir = _resolve_dir(base_dir)
    now_dt = datetime.now(timezone.utc)
    stamp = now_dt.strftime("%Y%m%dT%H%M%SZ")
    entry_id = f"uat_{stamp}_{secrets.token_hex(3)}"

    screenshot_rel = ""
    raw_b64 = payload.get("screenshot_png_b64")
    if isinstance(raw_b64, str) and raw_b64.strip():
        b64_data = raw_b64.strip()
        if b64_data.startswith("data:image/png;base64,"):
            b64_data = b64_data.split(",", 1)[1].strip()
        # Reject obviously oversized strings before allocating decode buffer
        if len(b64_data) > ((MAX_PNG_BYTES * 4) // 3) + 64:
            return {"ok": False, "error": "screenshot_too_large", "http_status": 413}
        try:
            png_bytes = base64.b64decode(b64_data, validate=True)
        except Exception:
            return {"ok": False, "error": "invalid_png", "http_status": 400}
        if len(png_bytes) > MAX_PNG_BYTES:
            return {"ok": False, "error": "screenshot_too_large", "http_status": 413}
        if not png_bytes.startswith(PNG_MAGIC):
            return {"ok": False, "error": "invalid_png", "http_status": 400}
        cap_dir = target_dir / "captures"
        cap_dir.mkdir(parents=True, exist_ok=True)
        (cap_dir / f"{entry_id}.png").write_bytes(png_bytes)
        screenshot_rel = f"captures/{entry_id}.png"

    entry: dict[str, Any] = {
        "id": entry_id,
        "status": "OPEN",
        "created_at": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "category": cat,
        "severity": sev,
        "surface": surface,
        "note": note,
        "element": _sanitize_element(payload.get("element")),
        "context": _sanitize_context(payload.get("context")),
    }
    if step_id:
        entry["uat_step_id"] = step_id
    if principal_id:
        entry["principal_id"] = _clean_text(principal_id, 80)
    if principal_role:
        entry["principal_role"] = _clean_text(principal_role, 32)
    if server_build:
        entry["server_build"] = _clean_text(server_build, 48)
    if screenshot_rel:
        entry["screenshot_rel"] = screenshot_rel

    target_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = target_dir / INBOX_JSONL_NAME
    with jsonl_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
    md_path = render_inbox_markdown(target_dir)
    return {"ok": True, "entry": entry, "inbox_md": str(md_path)}


def list_feedback_entries(
    base_dir: Path | str | None = None,
    *,
    status: str | None = None,
    category: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    target_dir = _resolve_dir(base_dir)
    entries = _read_all_entries(target_dir)
    st_filt = status.strip().upper() if isinstance(status, str) and status.strip() else None
    cat_filt = category.strip().lower() if isinstance(category, str) and category.strip() else None
    out: list[dict[str, Any]] = []
    for e in reversed(entries):
        if st_filt and str(e.get("status", "OPEN")).upper() != st_filt:
            continue
        if cat_filt and str(e.get("category", "bug")).lower() != cat_filt:
            continue
        out.append(e)
        if limit > 0 and len(out) >= limit:
            break
    return out


def update_feedback_status(
    entry_id: str,
    status: str,
    *,
    resolution_note: str = "",
    base_dir: Path | str | None = None,
) -> dict[str, Any]:
    eid = str(entry_id or "").strip()
    new_st = str(status or "").strip().upper()
    if new_st not in ALLOWED_STATUSES:
        return {"ok": False, "error": f"invalid_status:{new_st}", "http_status": 400}
    target_dir = _resolve_dir(base_dir)
    entries = _read_all_entries(target_dir)
    found: dict[str, Any] | None = None
    for e in entries:
        if str(e.get("id", "")) == eid:
            e["status"] = new_st
            e["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if resolution_note.strip():
                e["resolution_note"] = _clean_text(resolution_note, 1000)
            found = e
            break
    if found is None:
        return {"ok": False, "error": "not_found", "http_status": 404}
    _write_all_entries_atomic(target_dir, entries)
    md_path = render_inbox_markdown(target_dir)
    return {"ok": True, "entry": found, "inbox_md": str(md_path)}


def save_uat_session_report(
    payload: dict[str, Any],
    *,
    base_dir: Path | str | None = None,
    principal_id: str = "",
    principal_role: str = "",
    server_build: str = "",
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "error": "invalid_payload", "http_status": 400}
    raw_steps = payload.get("steps")
    if not isinstance(raw_steps, dict):
        return {"ok": False, "error": "steps_required", "http_status": 400}

    target_dir = _resolve_dir(base_dir)
    sessions_dir = target_dir / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    now_dt = datetime.now(timezone.utc)
    stamp = now_dt.strftime("%Y%m%dT%H%M%SZ")
    session_id = f"uat_session_{stamp}_{secrets.token_hex(3)}"

    surface = _clean_text(payload.get("surface") or "unknown", 64) or "unknown"
    tester_name = _clean_text(payload.get("tester_name"), 80)
    summary_note = _clean_text(payload.get("summary_note"), 2000)

    clean_steps: dict[str, dict[str, Any]] = {}
    counts = {"PASS": 0, "FLAGGED": 0, "SKIPPED": 0, "PENDING": 0}
    step_meta: dict[str, dict[str, str]] = {}
    for tr in UAT_CHECKLIST_TRACKS:
        for st in tr["steps"]:
            step_meta[st["id"]] = {"title": st["title"], "track": tr["title"]}

    for tr in UAT_CHECKLIST_TRACKS:
        for st in tr["steps"]:
            sid = st["id"]
            item = raw_steps.get(sid) if isinstance(raw_steps.get(sid), dict) else {}
            st_val = str(item.get("status") or "PENDING").strip().upper()
            if st_val not in ALLOWED_STEP_STATUSES:
                st_val = "PENDING"
            counts[st_val] += 1
            clean_steps[sid] = {
                "status": st_val,
                "auto_detected": bool(item.get("auto_detected", False)),
                "note": _clean_text(item.get("note"), 500),
            }

    all_fb = _read_all_entries(target_dir)
    fb_by_step: dict[str, list[str]] = {}
    for fb in all_fb:
        st_id = str(fb.get("uat_step_id") or "").strip()
        if st_id:
            fb_by_step.setdefault(st_id, []).append(str(fb.get("id", "")))

    report = {
        "session_id": session_id,
        "created_at": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "surface": surface,
        "tester_name": tester_name,
        "principal_id": _clean_text(principal_id, 80),
        "principal_role": _clean_text(principal_role, 32),
        "server_build": _clean_text(server_build, 48),
        "summary_note": summary_note,
        "counts": counts,
        "steps": clean_steps,
    }
    json_path = sessions_dir / f"{session_id}.json"
    md_path = sessions_dir / f"{session_id}.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    md_lines = [
        f"# UAT Session Report · `{session_id}`",
        "",
        f"- **Created:** `{report['created_at']}`",
        f"- **Surface:** `{surface}`",
        f"- **Tester:** `{tester_name or principal_id or 'local'}` ({principal_role or 'local'})",
        f"- **Tallies:** **{counts['PASS']} PASS** · **{counts['FLAGGED']} FLAGGED** · **{counts['SKIPPED']} SKIPPED** · **{counts['PENDING']} PENDING**",
        "",
    ]
    if summary_note:
        md_lines.extend(["## Summary Note", "", f"> {summary_note}", ""])
    md_lines.extend([
        "## Checklist Results",
        "",
        "| Step | Track | Check | Result | Auto | Pins | Note |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ])
    for tr in UAT_CHECKLIST_TRACKS:
        for st in tr["steps"]:
            sid = st["id"]
            rec = clean_steps[sid]
            pins = ", ".join(f"`{pid}`" for pid in fb_by_step.get(sid, [])) or "—"
            auto_txt = "yes" if rec["auto_detected"] else "no"
            note_txt = rec["note"].replace("|", "\\|").replace("\n", " ") or "—"
            md_lines.append(f"| `{sid}` | {tr['title']} | {st['title']} | **{rec['status']}** | {auto_txt} | {pins} | {note_txt} |")
    md_lines.append("")
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    return {"ok": True, "session_id": session_id, "report_md": str(md_path), "report_json": str(json_path), "counts": counts}


def list_uat_sessions(base_dir: Path | str | None = None, *, limit: int = 25) -> list[dict[str, Any]]:
    sessions_dir = _resolve_dir(base_dir) / "sessions"
    if not sessions_dir.exists():
        return []
    files = sorted(sessions_dir.glob("uat_session_*.json"), reverse=True)
    out: list[dict[str, Any]] = []
    for fp in files:
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                out.append(d)
        except Exception:
            continue
        if limit > 0 and len(out) >= limit:
            break
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m flight_lab.uat_feedback")
    sub = parser.add_subparsers(dest="cmd")

    p_list = sub.add_parser("list", help="List UAT feedback entries")
    p_list.add_argument("--dir", dest="base_dir", default=None)
    p_list.add_argument("--status", default=None)
    p_list.add_argument("--category", default=None)
    p_list.add_argument("--limit", type=int, default=100)
    p_list.add_argument("--json", action="store_true")

    p_show = sub.add_parser("show", help="Show a single UAT feedback entry")
    p_show.add_argument("entry_id")
    p_show.add_argument("--dir", dest="base_dir", default=None)

    p_res = sub.add_parser("resolve", help="Update entry status and regenerate inbox markdown")
    p_res.add_argument("entry_id")
    p_res.add_argument("--dir", dest="base_dir", default=None)
    p_res.add_argument("--status", required=True, choices=ALLOWED_STATUSES)
    p_res.add_argument("--note", default="")

    p_path = sub.add_parser("path", help="Print resolved feedback directory and markdown inbox path")
    p_path.add_argument("--dir", dest="base_dir", default=None)

    p_sess = sub.add_parser("sessions", help="List exported UAT session reports")
    p_sess.add_argument("--dir", dest="base_dir", default=None)
    p_sess.add_argument("--limit", type=int, default=25)
    p_sess.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd is None:
        args = parser.parse_args(["list"])

    target_dir = _resolve_dir(getattr(args, "base_dir", None))
    if args.cmd == "path":
        print(target_dir)
        print(target_dir / INBOX_MD_NAME)
        return 0

    if args.cmd == "sessions":
        sessions = list_uat_sessions(target_dir, limit=args.limit)
        if args.json:
            print(json.dumps({"ok": True, "sessions": sessions}, indent=2))
            return 0
        if not sessions:
            print(f"No UAT session reports in {target_dir / 'sessions'}")
            return 0
        for s in sessions:
            c = s.get("counts") if isinstance(s.get("counts"), dict) else {}
            print(
                f"{s.get('session_id')} | {s.get('created_at', '')} | {s.get('surface', '')} | "
                f"PASS={c.get('PASS', 0)} FLAGGED={c.get('FLAGGED', 0)} SKIPPED={c.get('SKIPPED', 0)} PENDING={c.get('PENDING', 0)}"
            )
        return 0

    if args.cmd == "list":
        entries = list_feedback_entries(
            target_dir,
            status=args.status,
            category=args.category,
            limit=args.limit,
        )
        if args.json:
            print(json.dumps({"ok": True, "entries": entries}, indent=2))
            return 0
        if not entries:
            print(f"No UAT feedback entries in {target_dir}")
            return 0
        for e in entries:
            el = e.get("element") if isinstance(e.get("element"), dict) else {}
            el_ref = el.get("selector") or el.get("node_path") or el.get("id") or el.get("name") or "-"
            note_one = str(e.get("note", "")).replace("\n", " ")[:90]
            print(
                f"[{e.get('status', 'OPEN')}] {e.get('id')} | {str(e.get('severity', 'annoying')).upper():8s} | "
                f"{e.get('category', 'bug'):14s} | {e.get('surface', 'unknown'):12s} | {el_ref} | {note_one}"
            )
        return 0

    if args.cmd == "show":
        matches = [e for e in _read_all_entries(target_dir) if str(e.get("id", "")) == args.entry_id]
        if not matches:
            print(f"Not found: {args.entry_id}", file=sys.stderr)
            return 1
        print(json.dumps(matches[0], indent=2))
        return 0

    if args.cmd == "resolve":
        res = update_feedback_status(
            args.entry_id,
            args.status,
            resolution_note=args.note,
            base_dir=target_dir,
        )
        if not res.get("ok"):
            print(json.dumps(res), file=sys.stderr)
            return 1
        print(f"Updated {args.entry_id} -> {args.status} ({res['inbox_md']})")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
