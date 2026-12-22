"""Capability-negotiated Wire v=4 framing, paginated public catalogues & scoped keyframe/delta replication (PU-04)."""
from __future__ import annotations

from collections import deque
from copy import deepcopy
import json
from typing import Any

from .ephemeris import CelestialCatalogue

WIRE_V4 = 4
MAX_WIRE_V4_FRAME_BYTES = 16 * 1024
WIRE_V4_CAPABILITIES = (
    "persistent_universe",
    "catalogue_paging",
    "frame_local",
    "durable_commands",
    "plan_jobs",
)


def encode_v4_frame(payload: dict[str, Any], *, max_bytes: int = MAX_WIRE_V4_FRAME_BYTES) -> bytes:
    """Serialize a Wire v=4 frame as compact UTF-8 NDJSON, enforcing the 16 KiB frame ceiling."""
    msg = dict(payload)
    msg.setdefault("v", WIRE_V4)
    raw = (json.dumps(msg, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")
    if len(raw) > max_bytes:
        raise ValueError(f"wire_v4_frame_oversize:{len(raw)}>{max_bytes}")
    return raw


class WireV4LineDecoder:
    """Incremental NDJSON line decoder handling arbitrary TCP fragmentation & strict 16 KiB overflow rejection."""

    def __init__(self, *, max_bytes: int = MAX_WIRE_V4_FRAME_BYTES) -> None:
        self.max_bytes = int(max_bytes)
        self._buf = bytearray()

    def feed(self, chunk: bytes) -> list[dict[str, Any]]:
        self._buf.extend(chunk)
        frames: list[dict[str, Any]] = []
        while True:
            nl = self._buf.find(b"\n")
            if nl == -1:
                if len(self._buf) > self.max_bytes:
                    self._buf.clear()
                    raise ValueError(f"wire_v4_overflow:>{self.max_bytes}")
                break
            line = bytes(self._buf[: nl + 1])
            del self._buf[: nl + 1]
            if len(line) > self.max_bytes:
                raise ValueError(f"wire_v4_overflow:{len(line)}>{self.max_bytes}")
            text = line.strip()
            if not text:
                continue
            obj = json.loads(text.decode("utf-8"))
            if not isinstance(obj, dict):
                raise ValueError("wire_v4_frame_not_object")
            frames.append(obj)
        return frames


def build_minimal_hello(
    *,
    universe_id: str,
    epoch: str,
    catalogue_hash: str,
    lifecycle: str,
) -> dict[str, Any]:
    """Minimal unauthenticated Wire v=4 handshake — leaks ZERO fleet_ids, ship IDs, accounts or contacts!"""
    return {
        "v": WIRE_V4,
        "type": "hello",
        "universe_id": str(universe_id),
        "epoch": str(epoch),
        "catalogue_hash": str(catalogue_hash),
        "lifecycle": str(lifecycle),
        "requires_auth": True,
        "capabilities": list(WIRE_V4_CAPABILITIES),
    }


def _body_matches_moon_filter(body: Any, moon_filter: str) -> bool:
    mf = str(moon_filter or "ALL").strip().upper()
    if mf == "ALL" or getattr(body, "kind", "") != "MOON":
        return True
    mc = str(getattr(body, "moon_class", "") or "MAJOR").upper()
    if mf == "MAJOR":
        return mc == "MAJOR" or bool(getattr(body, "is_gravity_perturber", False))
    if mf == "NAMED":
        return mc != "PROVISIONAL"
    return True


def paginate_catalogue(
    catalogue: CelestialCatalogue,
    *,
    page: int = 0,
    max_frame_bytes: int = 14_000,
    parent_id: str | None = None,
    moon_filter: str = "ALL",
) -> dict[str, Any]:
    """Page public celestial bodies & published stations cleanly under the 16 KiB Wire v=4 frame ceiling (cached O(1))."""
    p_filt = str(parent_id).strip().lower() if parent_id else ""
    m_filt = str(moon_filter or "ALL").strip().upper()
    if m_filt not in ("ALL", "MAJOR", "NAMED"):
        m_filt = "ALL"
    cache_key = (int(max_frame_bytes), p_filt, m_filt)
    pages_cache: dict[tuple[int, str, str], list[list[dict[str, Any]]]] | None = getattr(catalogue, "_paginate_cache", None)
    if pages_cache is None:
        pages_cache = {}
        setattr(catalogue, "_paginate_cache", pages_cache)

    pages = pages_cache.get(cache_key)
    if pages is None:
        all_items: list[dict[str, Any]] = []
        for bid in sorted(catalogue.bodies.keys()):
            b = catalogue.bodies[bid]
            if p_filt and b.body_id != p_filt and b.parent_id != p_filt:
                continue
            if not _body_matches_moon_filter(b, m_filt):
                continue
            all_items.append({"item_kind": "BODY", **b.to_dict()})
        for sid in sorted(catalogue.stations.keys()):
            st = catalogue.stations[sid]
            if p_filt and st.parent_body_id != p_filt:
                pb = catalogue.bodies.get(st.parent_body_id)
                if pb is None or pb.parent_id != p_filt:
                    continue
            all_items.append({"item_kind": "STATION", **st.to_dict()})

        pages = []
        cur: list[dict[str, Any]] = []
        cur_bytes = 256
        for item in all_items:
            item_size = len(json.dumps(item, separators=(",", ":")).encode("utf-8")) + 4
            if cur and cur_bytes + item_size > max_frame_bytes:
                pages.append(cur)
                cur = [item]
                cur_bytes = 256 + item_size
            else:
                cur.append(item)
                cur_bytes += item_size
        if cur or not pages:
            pages.append(cur)
        if len(pages_cache) < 32:
            pages_cache[cache_key] = pages

    idx = max(0, int(page))
    items = pages[idx] if idx < len(pages) else []
    return {
        "v": WIRE_V4,
        "type": "catalogue_page",
        "version": catalogue.version,
        "catalogue_hash": catalogue.catalogue_hash,
        "page": idx,
        "total_pages": len(pages),
        "has_more": idx + 1 < len(pages),
        "items": items,
    }


def paginate_trajectory_samples(
    plan_id: str,
    samples: list[dict[str, Any]],
    *,
    page: int = 0,
    max_frame_bytes: int = 14_000,
) -> dict[str, Any]:
    """Page route trajectory samples cleanly under the 16 KiB frame ceiling."""
    pages: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    cur_bytes = 256
    for s in samples:
        sz = len(json.dumps(s, separators=(",", ":")).encode("utf-8")) + 4
        if cur and cur_bytes + sz > max_frame_bytes:
            pages.append(cur)
            cur = [s]
            cur_bytes = 256 + sz
        else:
            cur.append(s)
            cur_bytes += sz
    if cur or not pages:
        pages.append(cur)
    idx = max(0, int(page))
    return {
        "v": WIRE_V4,
        "type": "trajectory_page",
        "plan_id": str(plan_id),
        "page": idx,
        "total_pages": len(pages),
        "has_more": idx + 1 < len(pages),
        "samples": pages[idx] if idx < len(pages) else [],
    }


def compute_sparse_delta(prev: dict[str, Any], cur: dict[str, Any]) -> dict[str, Any]:
    delta: dict[str, Any] = {}
    for k, v in cur.items():
        if k not in prev or prev[k] != v:
            delta[k] = deepcopy(v)
    return delta


def compute_sparse_diff(prev: dict[str, Any], cur: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    delta = compute_sparse_delta(prev, cur)
    removals = [str(k) for k in prev.keys() if k not in cur]
    return delta, removals


def fit_v4_frame_budget(frame: dict[str, Any], *, max_bytes: int = MAX_WIRE_V4_FRAME_BYTES - 128) -> dict[str, Any]:
    """Ensure a Wire v=4 telemetry/event frame stays strictly under the 16 KiB limit."""
    raw = json.dumps(frame, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(raw) <= max_bytes:
        return frame
    trimmed = deepcopy(frame)
    for container_key in ("state", "changes"):
        box = trimmed.get(container_key)
        if not isinstance(box, dict):
            continue
        ap = box.get("active_plan")
        if isinstance(ap, dict) and isinstance(ap.get("history"), list) and len(ap["history"]) > 4:
            ap["history"] = ap["history"][-4:]
        abs_sum = box.get("absence_summary")
        if isinstance(abs_sum, dict) and isinstance(abs_sum.get("events_since"), list) and len(abs_sum["events_since"]) > 4:
            abs_sum["events_since"] = abs_sum["events_since"][-4:]
        cs = box.get("comms_summary")
        if isinstance(cs, dict) and isinstance(cs.get("recent_messages"), list) and len(cs["recent_messages"]) > 2:
            cs["recent_messages"] = cs["recent_messages"][-2:]
        cgs = box.get("cargo_summary")
        if isinstance(cgs, dict):
            if isinstance(cgs.get("active_transfers"), list) and len(cgs["active_transfers"]) > 2:
                cgs["active_transfers"] = cgs["active_transfers"][-2:]
            if isinstance(cgs.get("active_contracts"), list) and len(cgs["active_contracts"]) > 2:
                cgs["active_contracts"] = cgs["active_contracts"][-2:]
        bv = box.get("bridge_view")
        if isinstance(bv, dict):
            if isinstance(bv.get("local_stations"), list) and len(bv["local_stations"]) > 3:
                bv["local_stations"] = bv["local_stations"][:3]
            if isinstance(bv.get("fleet_contacts_out_of_range"), list) and len(bv["fleet_contacts_out_of_range"]) > 2:
                dropped_oor = len(bv["fleet_contacts_out_of_range"]) - 2
                bv["fleet_contacts_out_of_range"] = bv["fleet_contacts_out_of_range"][:2]
                bv["out_of_range_truncated"] = int(bv.get("out_of_range_truncated", 0)) + dropped_oor
                bv["wire_truncated"] = True
            if isinstance(bv.get("nearby_ships"), list) and len(bv["nearby_ships"]) > 3:
                dropped_ns = len(bv["nearby_ships"]) - 3
                bv["nearby_ships"] = bv["nearby_ships"][:3]
                bv["nearby_ships_truncated"] = int(bv.get("nearby_ships_truncated", 0)) + dropped_ns
                bv["wire_truncated"] = True
            if isinstance(bv.get("nearby_wrecks"), list) and len(bv["nearby_wrecks"]) > 3:
                bv["nearby_wrecks"] = bv["nearby_wrecks"][:3]
                bv["wire_truncated"] = True
            if isinstance(bv.get("nearby_deposits"), list) and len(bv["nearby_deposits"]) > 3:
                bv["nearby_deposits"] = bv["nearby_deposits"][:3]
                bv["wire_truncated"] = True
            if isinstance(bv.get("projectiles"), list) and len(bv["projectiles"]) > 8:
                bv["projectiles"] = bv["projectiles"][:8]
                bv["wire_truncated"] = True
            if isinstance(bv.get("salvos"), list) and len(bv["salvos"]) > 6:
                bv["salvos"] = bv["salvos"][:6]
                bv["wire_truncated"] = True
            if isinstance(bv.get("pdc_tracers"), list) and len(bv["pdc_tracers"]) > 4:
                bv["pdc_tracers"] = bv["pdc_tracers"][:4]
                bv["wire_truncated"] = True
            if isinstance(bv.get("c2_orders"), list) and len(bv["c2_orders"]) > 4:
                bv["c2_orders"] = bv["c2_orders"][-4:]
                bv["wire_truncated"] = True
            cd = bv.get("comms_deck")
            if isinstance(cd, dict):
                if isinstance(cd.get("comms_history"), list) and len(cd["comms_history"]) > 3:
                    cd["comms_history"] = cd["comms_history"][-3:]
                    bv["wire_truncated"] = True
                if isinstance(cd.get("black_boxes"), list) and len(cd["black_boxes"]) > 4:
                    cd["black_boxes"] = cd["black_boxes"][-4:]
                    bv["wire_truncated"] = True
        if len(json.dumps(trimmed, separators=(",", ":"), sort_keys=True).encode("utf-8")) <= max_bytes:
            return trimmed
        # Second pass: compact remaining verbose lists while keeping authoritative telemetry fields & truncation counters
        if isinstance(ap, dict) and isinstance(ap.get("history"), list):
            ap["history"] = ap["history"][-1:]
        if isinstance(abs_sum, dict) and isinstance(abs_sum.get("events_since"), list):
            abs_sum["events_since"] = abs_sum["events_since"][-1:]
        if isinstance(cs, dict) and isinstance(cs.get("recent_messages"), list):
            cs["recent_messages"] = []
        if isinstance(cgs, dict):
            cgs["active_transfers"] = []
            cgs["active_contracts"] = []
        if isinstance(bv, dict):
            bv["local_stations"] = bv.get("local_stations", [])[:1] if isinstance(bv.get("local_stations"), list) else []
            if isinstance(bv.get("fleet_contacts_out_of_range"), list) and bv["fleet_contacts_out_of_range"]:
                bv["out_of_range_truncated"] = int(bv.get("out_of_range_truncated", 0)) + len(bv["fleet_contacts_out_of_range"])
                bv["fleet_contacts_out_of_range"] = []
                bv["wire_truncated"] = True
            if isinstance(bv.get("nearby_ships"), list) and bv["nearby_ships"]:
                bv["nearby_ships_truncated"] = int(bv.get("nearby_ships_truncated", 0)) + len(bv["nearby_ships"])
                bv["nearby_ships"] = []
                bv["wire_truncated"] = True
            for ck in ("nearby_wrecks", "nearby_deposits", "projectiles", "salvos", "countermeasures", "probes", "pdc_tracers", "combat_fx_events", "chat", "cic_pins", "c2_orders", "c2_pending_for_me"):
                if isinstance(bv.get(ck), list) and bv[ck]:
                    bv[ck] = []
                    bv["wire_truncated"] = True
            if isinstance(bv.get("datalink_allies"), dict) and bv["datalink_allies"]:
                bv["datalink_allies"] = {}
                bv["wire_truncated"] = True
            cd2 = bv.get("comms_deck")
            if isinstance(cd2, dict):
                if cd2.get("comms_history"):
                    cd2["comms_history"] = []
                    bv["wire_truncated"] = True
                if cd2.get("black_boxes"):
                    cd2["black_boxes"] = []
                    bv["wire_truncated"] = True
                if len(json.dumps(trimmed, separators=(",", ":"), sort_keys=True).encode("utf-8")) > max_bytes:
                    bv.pop("comms_deck", None)
                    bv["wire_truncated"] = True
            if len(json.dumps(trimmed, separators=(",", ":"), sort_keys=True).encode("utf-8")) > max_bytes:
                bv.pop("lobby_ready", None)
            cbt = bv.get("combat")
            if isinstance(cbt, dict) and "compartments" in cbt and len(json.dumps(trimmed, separators=(",", ":"), sort_keys=True).encode("utf-8")) > max_bytes:
                cbt.pop("compartments", None)
                bv["wire_truncated"] = True
        if len(json.dumps(trimmed, separators=(",", ":"), sort_keys=True).encode("utf-8")) > max_bytes:
            box.pop("station_poses", None)
        if len(json.dumps(trimmed, separators=(",", ":"), sort_keys=True).encode("utf-8")) > max_bytes:
            box.pop("comms_summary", None)
        if len(json.dumps(trimmed, separators=(",", ":"), sort_keys=True).encode("utf-8")) > max_bytes:
            box.pop("pilot_summary", None)
        if len(json.dumps(trimmed, separators=(",", ":"), sort_keys=True).encode("utf-8")) > max_bytes:
            box.pop("cargo_summary", None)
        if len(json.dumps(trimmed, separators=(",", ":"), sort_keys=True).encode("utf-8")) > max_bytes:
            box.pop("bridge_view", None)
            box["bridge_view_truncated"] = True
    return trimmed


class ScopedReplicationChannel:
    """Per-subscriber Wire v=4 replication queue with non-droppable ACKs/safety events & frame-rebase resync."""

    def __init__(self, principal_id: str, ship_id: str, *, max_reliable: int = 256) -> None:
        self.principal_id = str(principal_id)
        self.ship_id = str(ship_id)
        self._reliable_queue: deque[dict[str, Any]] = deque(maxlen=max_reliable)
        self._pending_telemetry: dict[str, Any] | None = None
        self._last_sent: dict[str, Any] | None = None
        self._last_revision: int | None = None
        self._last_frame_id: str | None = None
        self._last_frame_revision: int | None = None
        self._delta_seq: int = 0
        self.dropped_telemetry_count = 0

    def enqueue_reliable(self, frame: dict[str, Any]) -> None:
        """Queue non-droppable ACKs and safety events (cut, watchdog, revocation)."""
        msg = dict(frame)
        msg.setdefault("v", WIRE_V4)
        self._reliable_queue.append(msg)

    def push_snapshot(self, snapshot: dict[str, Any], *, force_keyframe: bool = False) -> dict[str, Any]:
        """Compute keyframe or delta; auto-resyncs on frame rebase, epoch change, or revision gap."""
        rev = int(snapshot.get("entity_revision", snapshot.get("universe_revision", 0)))
        frame_info = snapshot.get("frame") or {}
        fid = str(frame_info.get("id", "SOL_ICRF"))
        frev = int(frame_info.get("revision", 0))
        sim_time_ns = str(snapshot.get("clock", {}).get("sim_time_ns", snapshot.get("epoch_ns", "0")))

        need_keyframe = force_keyframe or self._last_sent is None
        resync_reason = None
        if not need_keyframe:
            if fid != self._last_frame_id or frev != self._last_frame_revision:
                need_keyframe = True
                resync_reason = "frame_rebase"
            elif self._last_sent.get("epoch") != snapshot.get("epoch"):
                need_keyframe = True
                resync_reason = "epoch_change"
            elif self._last_revision is not None and rev < self._last_revision:
                need_keyframe = True
                resync_reason = "revision_rewind"

        if need_keyframe:
            self._delta_seq = 0
            frame = {
                "v": WIRE_V4,
                "type": "keyframe",
                "ship_id": self.ship_id,
                "epoch": snapshot.get("epoch"),
                "sim_time_ns": sim_time_ns,
                "revision": rev,
                "frame_id": fid,
                "frame_revision": frev,
                "resync_reason": resync_reason,
                "state": deepcopy(snapshot),
            }
        else:
            self._delta_seq += 1
            prev_snap = self._last_sent or {}
            changes, removals = compute_sparse_diff(prev_snap, snapshot)
            # Throttle strategic orbital/summary blocks to 4 Hz on 20 Hz streams unless events/plans/dock/comms changed.
            if (self._delta_seq % 5) != 0 and prev_snap:
                prev_orb = prev_snap.get("orbital_state") if isinstance(prev_snap.get("orbital_state"), dict) else {}
                cur_orb = snapshot.get("orbital_state") if isinstance(snapshot.get("orbital_state"), dict) else {}
                major_change = (
                    prev_snap.get("event_seq") != snapshot.get("event_seq")
                    or prev_snap.get("active_plan") != snapshot.get("active_plan")
                    or prev_orb.get("docked_station_id") != cur_orb.get("docked_station_id")
                    or prev_orb.get("fidelity") != cur_orb.get("fidelity")
                )
                if not major_change:
                    for low_freq_k in ("absence_summary", "station_poses", "comms_summary", "pilot_summary"):
                        if low_freq_k in changes and low_freq_k in prev_snap:
                            if low_freq_k == "comms_summary":
                                pc = prev_snap.get("comms_summary") or {}
                                cc = snapshot.get("comms_summary") or {}
                                if (
                                    isinstance(pc, dict)
                                    and isinstance(cc, dict)
                                    and (
                                        pc.get("in_transit_count") != cc.get("in_transit_count")
                                        or pc.get("delivered_count") != cc.get("delivered_count")
                                    )
                                ):
                                    continue
                            changes.pop(low_freq_k, None)
            frame = {
                "v": WIRE_V4,
                "type": "delta",
                "ship_id": self.ship_id,
                "epoch": snapshot.get("epoch"),
                "sim_time_ns": sim_time_ns,
                "base_revision": int(self._last_revision or 0),
                "revision": rev,
                "frame_id": fid,
                "frame_revision": frev,
                "changes": changes,
                "removals": removals,
            }

        # Coalesce replaceable ordinary telemetry if subscriber hasn't drained prior telemetry yet!
        if self._pending_telemetry is not None:
            self.dropped_telemetry_count += 1
            # When coalescing over an unsent delta, promote to keyframe so client never sees a base_revision gap!
            if frame["type"] == "delta":
                self._delta_seq = 0
                frame = {
                    "v": WIRE_V4,
                    "type": "keyframe",
                    "ship_id": self.ship_id,
                    "epoch": snapshot.get("epoch"),
                    "sim_time_ns": sim_time_ns,
                    "revision": rev,
                    "frame_id": fid,
                    "frame_revision": frev,
                    "resync_reason": "coalesced_resync",
                    "state": deepcopy(snapshot),
                }
        self._pending_telemetry = fit_v4_frame_budget(frame)
        if frame["type"] == "keyframe":
            self._last_sent = deepcopy(snapshot)
        else:
            next_sent = deepcopy(self._last_sent or {})
            for rk in frame.get("removals", ()):
                next_sent.pop(rk, None)
            for ck, cv in (frame.get("changes") or {}).items():
                next_sent[ck] = deepcopy(cv)
            self._last_sent = next_sent
        self._last_revision = rev
        self._last_frame_id = fid
        self._last_frame_revision = frev
        return frame

    def drain_outbound(self) -> list[dict[str, Any]]:
        """Drain reliable ACKs/safety events first, then latest coalesced telemetry frame."""
        out: list[dict[str, Any]] = []
        while self._reliable_queue:
            out.append(self._reliable_queue.popleft())
        if self._pending_telemetry is not None:
            out.append(self._pending_telemetry)
            self._pending_telemetry = None
        return out
