"""Deterministic emissions, sensor degradation, honest track uncertainty, last-known memory, and distant thermal flares."""
import math

from .gravity import segment_occluded_by_gravity
from .motion import ZERO, add, clamp, norm, scale, sub


VALID_IFF_MODES = frozenset({"DARK", "MERCHANT", "COALITION", "CUSTOM"})

DEFAULT_SENSOR_CONFIG = {
    "passive_range_m": 4500.0,
    "active_range_mult": 3.0,
    "ping_range_mult": 10.0,
    "bearing_range_mult": 7.5,
    "flare_detect_range_m": 65000.0,
    "flare_emission_threshold": 1.85,
    "flare_persist_ticks": 900,
    "flare_cone_deg": 9.5,
    "last_known_ttl_ticks": 1800,
}


def normalize_sensor_config(raw=None):
    cfg = dict(DEFAULT_SENSOR_CONFIG)
    if isinstance(raw, dict):
        for k, default in DEFAULT_SENSOR_CONFIG.items():
            if k in raw and raw[k] is not None:
                cfg[k] = int(raw[k]) if isinstance(default, int) else float(raw[k])
    return cfg


def ship_emission(systems, delivered_drive=0.0, sensor_mode="PASSIVE", ping_active=False):
    """Map ship thermal/radar output into SensorSuite's detection multiplier (scaled by hull stealth coating)."""
    if ping_active:
        return 2.5
    sig_m = max(0.15, min(3.0, float(getattr(systems, "signature_multiplier", 1.0) or 1.0)))
    ir_kw = systems.ir_signature_kw(delivered_drive)
    if sensor_mode == "ACTIVE":
        base = max(2.0, 0.85 * sig_m + ir_kw * 0.08)
    elif not systems.radiator_deployed and delivered_drive <= 0.01 and not systems.jammer_active():
        base = 0.35 * sig_m
    else:
        base = 0.85 * sig_m + ir_kw * 0.08
    if systems.jammer_active():
        base = max(base, 2.1)
    return clamp(base, 0.12 if sig_m < 0.99 else 0.35, 2.8 if sig_m > 1.01 else 2.5)


class SensorSuite:
    def __init__(self, seed=0, config=None):
        self.seed = int(seed)
        self.config = normalize_sensor_config(config)
        self.mode = "PASSIVE"  # PASSIVE | ACTIVE
        self.health = 1.0
        self.tracks = {}
        self.ping_active_ticks = 0
        self.ping_cooldown_ticks = 0
        self.unmasked_ids = set()
        # Authoritative sensor memory: frozen last-known fixes & anonymous distant thermal flares
        self.last_known = {}
        self.prev_quality = {}
        self.track_changes = {}  # cid -> {"tick": int, "text": str, "from_flare": str | None}
        self.flares = {}         # internal source cid -> anonymous flare record (cid NEVER exported)
        self.flare_seq = 0
        self.pending_events = []
        self.sensor_coverage = {
            "passive_range_m": round(self.config["passive_range_m"], 1),
            "active_range_m": round(self.config["passive_range_m"], 1),
            "bearing_range_m": round(self.config["passive_range_m"] * self.config["bearing_range_mult"], 1),
            "flare_range_m": round(self.config["flare_detect_range_m"], 1),
            "eff": 1.0,
            "ping_active": False,
        }

    def start_ping(self, active_ticks=180, cooldown_ticks=300):
        self.ping_active_ticks = max(1, int(active_ticks))
        self.ping_cooldown_ticks = max(self.ping_active_ticks, int(cooldown_ticks))

    def step_ping(self):
        if self.ping_active_ticks > 0:
            self.ping_active_ticks -= 1
        if self.ping_cooldown_ticks > 0:
            self.ping_cooldown_ticks -= 1

    def set_mode(self, mode):
        upper = str(mode).upper()
        if upper not in ("PASSIVE", "ACTIVE"):
            raise ValueError(f"unknown sensor mode {mode}")
        self.mode = upper

    def drain_events(self):
        out = list(self.pending_events)
        self.pending_events.clear()
        return out

    def public_flares(self, tick=None):
        """Return strictly anonymous distant thermal flare returns (never exposing source contact ID or position)."""
        out = []
        for rec in self.flares.values():
            if tick is not None and int(tick) > int(rec["expires_tick"]):
                continue
            out.append({
                "id": rec["id"],
                "bearing_unit": list(rec["bearing_unit"]),
                "cone_deg": float(rec["cone_deg"]),
                "band": rec["band"],
                "first_tick": int(rec["first_tick"]),
                "last_tick": int(rec["last_tick"]),
                "expires_tick": int(rec["expires_tick"]),
                "active_burn": bool(rec["active_burn"]),
            })
        out.sort(key=lambda item: item["id"])
        return out

    def export_state(self):
        return {
            "mode": self.mode,
            "health": float(self.health),
            "ping_active_ticks": int(self.ping_active_ticks),
            "ping_cooldown_ticks": int(self.ping_cooldown_ticks),
            "unmasked_ids": sorted(self.unmasked_ids),
            "last_known": {
                cid: {
                    "pos": list(v["pos"]),
                    "vel": list(v["vel"]),
                    "tick": int(v["tick"]),
                    "unc_m": float(v["unc_m"]),
                    "kind": str(v["kind"]),
                    "hostile": bool(v["hostile"]),
                    "iff_mode": str(v["iff_mode"]),
                    "iff_code": str(v["iff_code"]),
                    "iff_unmasked": bool(v["iff_unmasked"]),
                    "classification": str(v["classification"]),
                }
                for cid, v in self.last_known.items()
            },
            "prev_quality": dict(self.prev_quality),
            "track_changes": {cid: dict(v) for cid, v in self.track_changes.items()},
            "flares": {
                cid: {
                    "id": rec["id"],
                    "bearing_unit": list(rec["bearing_unit"]),
                    "cone_deg": float(rec["cone_deg"]),
                    "band": rec["band"],
                    "first_tick": int(rec["first_tick"]),
                    "last_tick": int(rec["last_tick"]),
                    "expires_tick": int(rec["expires_tick"]),
                    "active_burn": bool(rec["active_burn"]),
                    "reason": rec["reason"],
                }
                for cid, rec in self.flares.items()
            },
            "flare_seq": int(self.flare_seq),
        }

    def restore_state(self, data):
        if not isinstance(data, dict):
            return
        if "mode" in data:
            self.set_mode(data["mode"])
        if "health" in data:
            self.health = clamp(float(data["health"]), 0.0, 1.0)
        if "ping_active_ticks" in data:
            self.ping_active_ticks = max(0, int(data["ping_active_ticks"]))
        if "ping_cooldown_ticks" in data:
            self.ping_cooldown_ticks = max(0, int(data["ping_cooldown_ticks"]))
        if isinstance(data.get("unmasked_ids"), list):
            self.unmasked_ids = set(str(x) for x in data["unmasked_ids"])
        if isinstance(data.get("last_known"), dict):
            self.last_known = {
                str(cid): {
                    "pos": [float(x) for x in v["pos"]],
                    "vel": [float(x) for x in v.get("vel", ZERO)],
                    "tick": int(v["tick"]),
                    "unc_m": float(v.get("unc_m", 0.0)),
                    "kind": str(v.get("kind", "contact")),
                    "hostile": bool(v.get("hostile", False)),
                    "iff_mode": str(v.get("iff_mode", "UNKNOWN")),
                    "iff_code": str(v.get("iff_code", "")),
                    "iff_unmasked": bool(v.get("iff_unmasked", False)),
                    "classification": str(v.get("classification", "UNKNOWN")),
                }
                for cid, v in data["last_known"].items()
                if isinstance(v, dict) and isinstance(v.get("pos"), list) and len(v["pos"]) == 3
            }
        if isinstance(data.get("prev_quality"), dict):
            self.prev_quality = {str(k): str(v) for k, v in data["prev_quality"].items()}
        if isinstance(data.get("track_changes"), dict):
            self.track_changes = {str(k): dict(v) for k, v in data["track_changes"].items() if isinstance(v, dict)}
        if isinstance(data.get("flares"), dict):
            self.flares = {
                str(cid): {
                    "id": str(rec["id"]),
                    "bearing_unit": [float(x) for x in rec["bearing_unit"]],
                    "cone_deg": float(rec.get("cone_deg", self.config["flare_cone_deg"])),
                    "band": str(rec.get("band", "THERMAL")),
                    "first_tick": int(rec.get("first_tick", 0)),
                    "last_tick": int(rec.get("last_tick", 0)),
                    "expires_tick": int(rec.get("expires_tick", 0)),
                    "active_burn": bool(rec.get("active_burn", False)),
                    "reason": str(rec.get("reason", "Unidentified drive flare beyond tracking range")),
                }
                for cid, rec in data["flares"].items()
                if isinstance(rec, dict) and isinstance(rec.get("bearing_unit"), list) and len(rec["bearing_unit"]) == 3
            }
        if "flare_seq" in data:
            self.flare_seq = max(0, int(data["flare_seq"]))

    def _noise_vec(self, tick, idx, magnitude):
        if magnitude <= 0.0:
            return ZERO
        # Smooth, low-frequency bounded drift inside uncertainty_m (no 60 Hz teleport jitter).
        t = float(tick) * 0.0045
        base = (self.seed + 1) * 1.13 + idx * 2.17
        return (
            math.sin(base + t * 0.71) * math.cos(base * 0.5 + t * 0.31) * magnitude,
            math.cos(base * 1.3 + t * 0.59) * math.sin(base * 0.7 + t * 0.23) * magnitude,
            math.sin(base * 1.9 + t * 0.43 + 0.7) * 0.65 * magnitude,
        )

    def _valid_last_known(self, cid, tick):
        lk = self.last_known.get(cid)
        if lk is None:
            return None
        ttl = int(self.config["last_known_ttl_ticks"])
        if tick - int(lk["tick"]) > ttl:
            self.last_known.pop(cid, None)
            return None
        return lk

    def own_ir_detect_range_m(self, systems, delivered_drive=0.0):
        """Return how far an enemy passive sensor sees our ship (reduced steeply when stealth-soaked or stealth-coated)."""
        sig_m = max(0.15, min(3.0, float(getattr(systems, "signature_multiplier", 1.0) or 1.0)))
        sig_kw = systems.ir_signature_kw(delivered_drive)
        base = 900.0 * sig_m + sig_kw * 140.0
        if self.ping_active_ticks > 0:
            base = max(base, 9500.0)
        elif systems.jammer_active():
            base = max(base, 7200.0)
        elif self.mode == "ACTIVE":
            base = max(base, 5500.0)
        return clamp(base, 220.0 if sig_m < 0.99 else 450.0, 14000.0 if sig_m > 1.01 else 12000.0)

    def _compute_occluded_wedges(self, ship_pos, gravity_sources, max_dist_m):
        wedges = []
        for g in gravity_sources:
            radius = float(getattr(g, "radius_m", 0.0))
            if radius <= 0.0:
                continue
            gpos = tuple(getattr(g, "position_m", ZERO))
            rel = sub(gpos, ship_pos)
            d = norm(rel)
            if d <= radius * 1.02 or d > max_dist_m:
                continue
            half_deg = round(math.degrees(math.asin(clamp(radius / d, 0.0, 0.995))), 1)
            if half_deg < 1.0:
                continue
            dir_u = [round(c / d, 3) for c in rel]
            wedges.append({
                "body_id": str(getattr(g, "id", "body")),
                "dir_unit": dir_u,
                "half_angle_deg": half_deg,
                "dist_m": round(d, 0),
                "radius_m": round(radius, 0),
            })
        return wedges

    def update(self, tick, ship_pos, ship_vel, systems, contacts, countermeasures=(), gravity_sources=(), *, sensor_scale=1.0, remote_observers=()):
        """Return track dict keyed by contact id; degraded/unpowered/occluded sensors obscure truth."""
        cfg = self.config
        bus_frac = clamp(systems.bus_mw("sensors") / 0.35, 0.0, 1.0)
        eff = bus_frac * self.health if systems.sensors_online else 0.0
        passive_base = float(cfg["passive_range_m"])
        range_mult = (
            float(cfg["ping_range_mult"]) if self.ping_active_ticks > 0
            else (float(cfg["active_range_mult"]) if self.mode == "ACTIVE" else 1.0)
        )
        passive_range = passive_base * max(0.0, eff) * float(sensor_scale)
        max_range = passive_range * range_mult
        flare_max_range = float(cfg["flare_detect_range_m"]) * max(0.0, eff) * float(sensor_scale)
        flare_thresh = float(cfg["flare_emission_threshold"])
        flare_persist = int(cfg["flare_persist_ticks"])
        flare_cone = float(cfg["flare_cone_deg"])
        lk_ttl = int(cfg["last_known_ttl_ticks"])

        cov = {
            "passive_range_m": round(passive_range, 1),
            "active_range_m": round(max_range, 1),
            "bearing_range_m": round(passive_base * float(cfg["bearing_range_mult"]) * max(0.0, eff), 1),
            "flare_range_m": round(flare_max_range, 1),
            "eff": round(eff, 3),
            "ping_active": self.ping_active_ticks > 0,
        }
        self.occluded_wedges = self._compute_occluded_wedges(ship_pos, gravity_sources, max(flare_max_range, 100000.0))
        self.sensor_coverage = cov

        refreshed_flare_sources = set()
        tracks = {}
        for idx, contact in enumerate(contacts):
            cid = contact["id"]
            cpos = tuple(contact["position_m"])
            cvel = tuple(contact.get("velocity_mps", ZERO))
            dist_m = norm(sub(cpos, ship_pos))
            emission = float(contact.get("emission", 1.0))
            em_clamped = clamp(emission, 0.35, 2.5)
            detect_range = max_range * em_clamped
            bearing_range = passive_base * float(cfg["bearing_range_mult"]) * max(0.0, eff) * em_clamped
            # Static beacons/berths/gates remain registered nav aids inside nominal sensor power,
            # while solid gravity bodies still mask direct line of sight cleanly.
            is_nav_aid = contact.get("kind") in ("beacon", "berth", "gate")
            occluded = segment_occluded_by_gravity(ship_pos, cpos, gravity_sources) is not None
            iff_mode = str(contact.get("iff_mode", "COALITION")).upper()
            iff_code = str(contact.get("iff_code", ""))
            true_hostile = bool(contact.get("hostile", False))
            spoofable = (not is_nav_aid) and iff_mode in ("MERCHANT", "CUSTOM")
            jam_on = bool(contact.get("jammer_active", False))
            anon_only = bool(contact.get("anonymous_until_tracked", False))
            prev_q = self.prev_quality.get(cid)

            # Sprint 87: Evaluate active friendly Recon / Sensor Probes from each probe's own 3D LOS
            best_probe = None
            if remote_observers:
                for obs in remote_observers:
                    obs_pos = tuple(float(c) for c in obs["position_m"])
                    obs_rng = float(obs.get("range_m", 3500.0)) * float(sensor_scale)
                    obs_pulsing = bool(obs.get("pulsing", False))
                    if gravity_sources and segment_occluded_by_gravity(obs_pos, cpos, gravity_sources) is not None:
                        continue
                    obs_dist = norm(sub(cpos, obs_pos))
                    obs_detect = obs_rng * em_clamped
                    if not is_nav_aid and obs_dist > obs_detect:
                        continue
                    if is_nav_aid and obs_dist > max(obs_rng, 6000.0):
                        continue
                    if obs_pulsing or is_nav_aid or obs_dist <= obs_detect * 0.72:
                        pq = "LOCKED"
                        p_unc = 0.0
                        p_vnoise = 0.0
                    else:
                        pq = "COARSE"
                        p_unc = max(12.0, obs_dist * 0.018)
                        p_vnoise = p_unc * 0.04
                    cand = {
                        "id": str(obs.get("id", "probe")),
                        "quality": pq,
                        "unc_m": p_unc,
                        "vel_noise": p_vnoise,
                        "dist_m": obs_dist,
                        "pulsing": obs_pulsing,
                    }
                    if best_probe is None:
                        best_probe = cand
                    elif cand["quality"] == "LOCKED" and best_probe["quality"] != "LOCKED":
                        best_probe = cand
                    elif cand["quality"] == best_probe["quality"] and cand["dist_m"] < best_probe["dist_m"]:
                        best_probe = cand

            # Distant hot thermal flare beyond ordinary tracking range ("something burned out there")
            # Fires when a hot burn occurs beyond bearing_range, or on an anonymous_until_tracked source beyond detect_range.
            beyond_for_flare = (dist_m > bearing_range) or (anon_only and dist_m > detect_range and cid not in self.last_known)
            if (
                best_probe is None
                and eff > 0.05
                and not occluded
                and not is_nav_aid
                and beyond_for_flare
                and dist_m <= flare_max_range
                and emission >= flare_thresh
            ):
                rel_f = sub(cpos, ship_pos)
                raw_f = scale(rel_f, 1.0 / max(1e-6, dist_m))
                # Broad deterministic directional blur anchored to flare first_tick (smooth, never 5 Hz snapping)
                existing = self.flares.get(cid)
                flare_seed_tick = int(existing["first_tick"]) if existing is not None else int(tick)
                cone_rad = math.radians(flare_cone * 0.45)
                blur = self._noise_vec(flare_seed_tick, idx + 71, max(0.03, cone_rad))
                f_dir = add(raw_f, blur)
                f_n = max(1e-6, norm(f_dir))
                f_unit = [round(c / f_n, 4) for c in f_dir]
                f_band = "TORCH" if emission >= 2.0 else "THERMAL"
                if existing is None:
                    self.flare_seq += 1
                    fid = f"flare_{self.flare_seq}"
                    self.flares[cid] = {
                        "id": fid,
                        "bearing_unit": f_unit,
                        "cone_deg": round(flare_cone + (1.0 - eff) * 6.0, 1),
                        "band": f_band,
                        "first_tick": int(tick),
                        "last_tick": int(tick),
                        "expires_tick": int(tick) + flare_persist,
                        "active_burn": True,
                        "reason": "Brief drive flare detected beyond tracking range",
                    }
                    self.pending_events.append({
                        "kind": "thermal_flare_detected",
                        "flare_id": fid,
                        "band": f_band,
                        "bearing_unit": f_unit,
                        "cone_deg": round(flare_cone + (1.0 - eff) * 6.0, 1),
                    })
                else:
                    existing["bearing_unit"] = f_unit
                    existing["band"] = f_band
                    existing["last_tick"] = int(tick)
                    existing["expires_tick"] = int(tick) + flare_persist
                    existing["active_burn"] = True
                refreshed_flare_sources.add(cid)

            if (
                best_probe is None
                and eff > 0.05
                and not occluded
                and not is_nav_aid
                and dist_m > detect_range
                and dist_m <= bearing_range
                and not (anon_only and cid not in self.last_known)
            ):
                if spoofable and (self.ping_active_ticks > 0 or emission >= 1.65 or jam_on):
                    self.unmasked_ids.add(cid)
                unmasked = (not spoofable) or (cid in self.unmasked_ids)
                shown_hostile = true_hostile if unmasked else False
                rel = sub(cpos, ship_pos)
                raw_dir = scale(rel, 1.0 / max(1e-6, dist_m))
                jitter = self._noise_vec(tick, idx + 31, max(0.0, (1.0 - eff) * 0.14))
                b_dir = add(raw_dir, jitter)
                b_n = max(1e-6, norm(b_dir))
                b_unit = [round(c / b_n, 4) for c in b_dir]
                band = "TORCH" if emission >= 1.7 else ("MED" if emission >= 0.9 else "LOW")
                lk = self._valid_last_known(cid, tick)
                # Never leak true hostility/IFF/hull on a bearing-only return that was never tracked!
                b_hostile = bool(lk["hostile"]) if lk is not None else False
                b_iff_mode = lk["iff_mode"] if lk is not None else "UNKNOWN"
                b_iff_code = lk["iff_code"] if lk is not None else ""
                b_unmasked = bool(lk["iff_unmasked"]) if lk is not None else False
                b_class = lk["classification"] if lk is not None else "UNKNOWN"
                tr_b = {
                    "id": cid,
                    "kind": lk["kind"] if lk is not None else contact.get("kind", "contact"),
                    "lock_quality": "BEARING_ONLY",
                    "lost": True,
                    "bearing_only": True,
                    "occluded": False,
                    "bearing_unit": b_unit,
                    "emission_band": band,
                    "position_m": list(lk["pos"]) if lk is not None else None,
                    "velocity_mps": list(ZERO),
                    "uncertainty_m": 9999.0,
                    "range_m": None,
                    "hostile": b_hostile,
                    "jammed": False,
                    "iff_mode": b_iff_mode,
                    "iff_code": b_iff_code,
                    "iff_unmasked": b_unmasked,
                    "classification": b_class,
                    "subsystems": None,
                }
                cone_b = round(4.5 + (1.0 - eff) * 8.0, 1)
                if cone_b > 4.6:
                    tr_b["bearing_cone_deg"] = cone_b
                if lk is not None:
                    tr_b["has_last_known"] = True
                    tr_b["last_seen_tick"] = int(lk["tick"])
                    tr_b["last_known_pos_m"] = list(lk["pos"])
                    tr_b["last_known_ttl_ticks"] = lk_ttl
                    tr_b["lost_reason"] = "bearing_only"
                tracks[cid] = tr_b
                if prev_q in ("LOCKED", "COARSE"):
                    self.pending_events.append({
                        "kind": "track_degraded",
                        "target_id": cid,
                        "reason": "bearing_only",
                    })
                self.prev_quality[cid] = "BEARING_ONLY"
                continue

            ship_can_track = (eff > 0.05) and (not occluded) and (is_nav_aid or dist_m <= detect_range)
            if not ship_can_track and best_probe is None:
                lk = self._valid_last_known(cid, tick)
                if anon_only and lk is None and not occluded:
                    self.prev_quality[cid] = "NONE"
                    continue
                lost_reason = (
                    "sensors_offline" if eff <= 0.05
                    else ("occluded" if occluded else ("cold_signature" if em_clamped <= 0.55 else "out_of_range"))
                )
                if lk is not None:
                    # Strictly serve frozen last-known observation — NEVER follow the hidden contact
                    tr_l = {
                        "id": cid,
                        "kind": lk["kind"],
                        "lock_quality": "LOST",
                        "lost": True,
                        "bearing_only": False,
                        "occluded": occluded,
                        "position_m": list(lk["pos"]),
                        "velocity_mps": list(ZERO),
                        "uncertainty_m": 9999.0,
                        "range_m": None,
                        "hostile": bool(lk["hostile"]),
                        "jammed": False,
                        "iff_mode": lk["iff_mode"],
                        "iff_code": lk["iff_code"],
                        "iff_unmasked": bool(lk["iff_unmasked"]),
                        "classification": lk["classification"],
                        "subsystems": None,
                        "has_last_known": True,
                        "last_seen_tick": int(lk["tick"]),
                        "last_known_pos_m": list(lk["pos"]),
                        "last_known_vel_mps": list(lk["vel"]),
                        "last_known_ttl_ticks": lk_ttl,
                        "lost_reason": lost_reason,
                    }
                    if prev_q in ("LOCKED", "COARSE"):
                        self.pending_events.append({
                            "kind": "track_lost",
                            "target_id": cid,
                            "reason": lost_reason,
                        })
                else:
                    # Never observed with a positional fix — scrub position, identity, and hostile truth
                    tr_l = {
                        "id": cid,
                        "kind": contact.get("kind", "contact") if is_nav_aid else "unknown",
                        "lock_quality": "LOST",
                        "lost": True,
                        "bearing_only": False,
                        "occluded": occluded,
                        "position_m": None,
                        "velocity_mps": list(ZERO),
                        "uncertainty_m": 9999.0,
                        "range_m": None,
                        "hostile": False,
                        "jammed": False,
                        "iff_mode": iff_mode if is_nav_aid else "UNKNOWN",
                        "iff_code": iff_code if is_nav_aid else "",
                        "iff_unmasked": False,
                        "classification": "NAV_AID" if is_nav_aid else "UNKNOWN",
                        "subsystems": None,
                    }
                    if occluded or eff <= 0.05:
                        tr_l["lost_reason"] = lost_reason
                tracks[cid] = tr_l
                self.prev_quality[cid] = "LOST"
                continue

            probe_unmask = best_probe is not None and (best_probe["pulsing"] or best_probe["dist_m"] <= 1200.0)
            if spoofable and (self.ping_active_ticks > 0 or dist_m <= 1200.0 or emission >= 1.65 or jam_on or probe_unmask):
                self.unmasked_ids.add(cid)
            unmasked = (not spoofable) or (cid in self.unmasked_ids)
            shown_hostile = true_hostile if unmasked else False

            used_probe = None
            if ship_can_track:
                if self.ping_active_ticks > 0 and eff >= 0.50:
                    quality = "LOCKED"
                    unc_m = 0.0 if eff >= 0.75 else max(0.0, (1.0 - eff) * 16.0)
                    vel_noise = 0.0
                elif eff >= 0.75 and (is_nav_aid or self.mode == "ACTIVE" or dist_m <= detect_range * 0.65):
                    quality = "LOCKED"
                    unc_m = 0.0 if is_nav_aid and eff >= 0.75 else max(0.0, (1.0 - eff) * 20.0)
                    vel_noise = 0.0
                else:
                    quality = "COARSE"
                    unc_m = max(12.0, (1.0 - eff) * 140.0 + dist_m * (0.025 if self.mode == "PASSIVE" else 0.008))
                    vel_noise = unc_m * 0.04
                if best_probe is not None and (
                    (best_probe["quality"] == "LOCKED" and quality != "LOCKED")
                    or (best_probe["quality"] == quality and best_probe["unc_m"] + 5.0 < unc_m)
                ):
                    used_probe = best_probe
                    quality = best_probe["quality"]
                    unc_m = best_probe["unc_m"]
                    vel_noise = best_probe["vel_noise"]
            else:
                used_probe = best_probe
                quality = best_probe["quality"]
                unc_m = best_probe["unc_m"]
                vel_noise = best_probe["vel_noise"]

            if not is_nav_aid and countermeasures:
                for cm in countermeasures:
                    if not cm.get("active", True):
                        continue
                    if cm.get("owner_ship") == cid and norm(sub(tuple(cm["position_m"]), cpos)) <= 700.0:
                        quality = "COARSE"
                        unc_m = max(unc_m, 75.0)
                        vel_noise = max(vel_noise, 8.0)
                        break

            jammed = False
            probe_burn_through = used_probe is not None and used_probe["pulsing"] and used_probe["dist_m"] <= 2200.0
            if not is_nav_aid and jam_on and not (self.ping_active_ticks > 0 and dist_m <= 2500.0) and not probe_burn_through:
                quality = "COARSE"
                unc_m = max(unc_m, 140.0 + dist_m * 0.035)
                vel_noise = max(vel_noise, 14.0)
                jammed = True

            est_pos = add(cpos, self._noise_vec(tick, idx, unc_m))
            est_vel = add(cvel, self._noise_vec(tick, idx + 17, vel_noise))
            fw_raw = contact.get("forward_world")
            uw_raw = contact.get("up_world")
            cls_str = (
                "NAV_AID" if is_nav_aid else (
                    iff_mode if not unmasked else (
                        "SPOOFED_HOSTILE" if (spoofable and true_hostile) else ("HOSTILE" if true_hostile else iff_mode)
                    )
                )
            )
            track_source = (
                "NAV_TRANSPONDER" if is_nav_aid else (
                    "RECON_PROBE" if used_probe is not None else (
                        "LIDAR_PING" if self.ping_active_ticks > 0 else (
                            "ACTIVE_RADAR" if self.mode == "ACTIVE" else "PASSIVE_IR"
                        )
                    )
                )
            )
            eff_conf = 0.96 if used_probe is not None else eff
            confidence = (
                round(clamp(0.88 + 0.12 * eff_conf - unc_m * 0.005, 0.80, 1.0), 2)
                if quality == "LOCKED"
                else round(clamp(0.74 - unc_m / 360.0 - (0.18 if jammed else 0.0), 0.22, 0.72), 2)
            )

            # Correlate & promote any prior anonymous thermal flare into this real track
            if cid in self.flares:
                prior_flare = self.flares.pop(cid)
                via = (
                    "Recon Probe" if used_probe is not None else (
                        "Active LIDAR sweep" if self.ping_active_ticks > 0 else (
                            "active radar" if self.mode == "ACTIVE" else "closing passive range"
                        )
                    )
                )
                chg_txt = f"Resolved earlier thermal flare via {via}"
                self.track_changes[cid] = {"tick": int(tick), "text": chg_txt, "from_flare": prior_flare["id"]}
                ev_prom = {
                    "kind": "track_promoted",
                    "target_id": cid,
                    "flare_id": prior_flare["id"],
                    "quality": quality,
                    "via": track_source,
                    "text": chg_txt,
                }
                if used_probe is not None:
                    ev_prom["probe_id"] = used_probe["id"]
                self.pending_events.append(ev_prom)
            elif not is_nav_aid and prev_q in ("BEARING_ONLY", "LOST", "COARSE", "NONE", None) and (quality == "LOCKED" or used_probe is not None):
                if used_probe is not None:
                    chg_txt = (
                        "Detected by Recon Probe (cleared occlusion)" if occluded
                        else "Detected by Recon Probe"
                    )
                    self.track_changes[cid] = {"tick": int(tick), "text": chg_txt, "from_flare": None}
                    if prev_q in ("BEARING_ONLY", "LOST", "NONE", None):
                        self.pending_events.append({
                            "kind": "track_promoted",
                            "target_id": cid,
                            "quality": quality,
                            "via": "RECON_PROBE",
                            "probe_id": used_probe["id"],
                            "text": chg_txt,
                        })
                elif prev_q in ("BEARING_ONLY", "LOST", "COARSE", "NONE"):
                    via = "Active LIDAR sweep" if self.ping_active_ticks > 0 else ("active radar" if self.mode == "ACTIVE" else "range closure")
                    chg_txt = f"Track upgraded ({prev_q.lower().replace('_', ' ')} -> confirmed) via {via}"
                    self.track_changes[cid] = {"tick": int(tick), "text": chg_txt, "from_flare": None}

            pos_list = [round(float(x), 3) for x in est_pos]
            vel_list = [round(float(x), 3) for x in est_vel]
            tr_entry = {
                "id": cid,
                "kind": contact.get("kind", "contact"),
                "lock_quality": quality,
                "lost": False,
                "bearing_only": False,
                "occluded": False,
                "position_m": pos_list,
                "velocity_mps": vel_list,
                "uncertainty_m": round(unc_m, 2),
                "range_m": round(norm(sub(est_pos, ship_pos)), 2),
                "hostile": shown_hostile,
                "jammed": jammed,
                "iff_mode": iff_mode,
                "iff_code": "" if (iff_mode == "DARK" and not is_nav_aid) else iff_code,
                "iff_unmasked": bool(unmasked),
                "classification": cls_str,
                "forward_world": [round(float(x), 4) for x in fw_raw] if fw_raw is not None else None,
                "up_world": [round(float(x), 4) for x in uw_raw] if uw_raw is not None else None,
                "subsystems": contact["subsystems"].compact_snapshot_dict() if ("subsystems" in contact and quality == "LOCKED") else None,
            }
            if quality != "LOCKED" or confidence < 0.99:
                tr_entry["confidence"] = confidence
            if not is_nav_aid and (quality != "LOCKED" or track_source in ("LIDAR_PING", "RECON_PROBE")):
                tr_entry["track_source"] = track_source
            if used_probe is not None:
                tr_entry["probe_id"] = used_probe["id"]
            if quality == "LOCKED" and contact.get("hull_id"):
                tr_entry["hull_id"] = str(contact["hull_id"])
            chg = self.track_changes.get(cid)
            if chg is not None:
                if int(tick) - int(chg["tick"]) <= 600:
                    tr_entry["track_change"] = chg["text"]
                else:
                    self.track_changes.pop(cid, None)
            tracks[cid] = tr_entry
            self.last_known[cid] = {
                "pos": pos_list,
                "vel": vel_list,
                "tick": int(tick),
                "unc_m": round(unc_m, 2),
                "kind": str(contact.get("kind", "contact")),
                "hostile": bool(shown_hostile),
                "iff_mode": iff_mode,
                "iff_code": "" if (iff_mode == "DARK" and not is_nav_aid) else iff_code,
                "iff_unmasked": bool(unmasked),
                "classification": cls_str,
            }
            self.prev_quality[cid] = quality

        # Age unrefreshed thermal flares (freezes bearing_unit and last_tick when burn stops) and prune expired
        expired_f = []
        for f_cid, rec in self.flares.items():
            if f_cid not in refreshed_flare_sources:
                rec["active_burn"] = False
            if eff <= 0.05 or int(tick) > int(rec["expires_tick"]):
                expired_f.append(f_cid)
        for f_cid in expired_f:
            self.flares.pop(f_cid, None)

        self.tracks = tracks
        return tracks
