"""Symmetric physical subsystem health and mission-kill state (no HP bars)."""
from dataclasses import dataclass

from .motion import clamp

SUBSYSTEM_KEYS = ("drive_a", "drive_b", "reactor", "radiators", "sensors", "pd_turret", "rcs_quad", "optics_cam")
VITAL_PRIORITY = ("drive_a", "reactor", "pd_turret", "drive_b", "sensors", "radiators", "rcs_quad")


@dataclass
class SubsystemNode:
    name: str
    health: float = 1.0
    status: str = "NOMINAL"
    stress: float = 0.0

    def apply_damage(self, amount):
        self.health = clamp(self.health - max(0.0, float(amount)), 0.0, 1.0)
        self.stress = clamp(self.stress + 0.35, 0.0, 1.0)
        if self.health <= 0.0:
            self.status = "DESTROYED"
        elif self.health < 0.35:
            self.status = "OFFLINE"
        elif self.health < 0.70:
            self.status = "DEGRADED"
        else:
            self.status = "NOMINAL"

    def restore(self):
        if self.health <= 0.0:
            raise ValueError(f"subsystem_destroyed:{self.name}")
        self.status = "DEGRADED" if self.health < 0.70 else "NOMINAL"

    def to_dict(self):
        return {
            "name": self.name,
            "health": round(self.health, 3),
            "status": self.status,
            "stress": round(self.stress, 3),
        }


class SubsystemSet:
    """Shared subsystem ledger for player ship and tracked multi-system contacts."""

    def __init__(self, seed=0, initial=None):
        self.seed = int(seed)
        self.nodes = {}
        overrides = initial or {}
        for key in SUBSYSTEM_KEYS:
            raw = overrides.get(key, 1.0)
            if isinstance(raw, dict):
                h = clamp(float(raw.get("health", 1.0)), 0.0, 1.0)
                st = str(raw.get("status", "NOMINAL" if h >= 0.7 else ("DEGRADED" if h > 0 else "DESTROYED")))
            else:
                h = clamp(float(raw), 0.0, 1.0)
                st = "DESTROYED" if h <= 0.0 else ("OFFLINE" if h < 0.35 else ("DEGRADED" if h < 0.70 else "NOMINAL"))
            self.nodes[key] = SubsystemNode(key, health=h, status=st)

    def node(self, key):
        return self.nodes[key]

    def mission_kill(self):
        """Return True when propulsion + reactor or reactor alone cannot sustain combat/flight."""
        reactor = self.nodes["reactor"]
        da = self.nodes["drive_a"]
        db = self.nodes["drive_b"]
        pd = self.nodes["pd_turret"]
        if reactor.status == "DESTROYED":
            return True
        drives_down = da.status in ("OFFLINE", "DESTROYED") and db.status in ("OFFLINE", "DESTROYED")
        if drives_down and pd.status in ("OFFLINE", "DESTROYED"):
            return True
        return False

    def apply_hit(self, hit_seq, damage=0.55, *, targeted=False, preferred_subsystem=None):
        """Apply kinetic/thermal hit deterministically to an active subsystem -> (key, node_dict)."""
        active = [k for k in VITAL_PRIORITY if self.nodes[k].status != "DESTROYED"]
        if not active:
            return None, None
        if targeted and preferred_subsystem and preferred_subsystem in self.nodes and self.nodes[preferred_subsystem].status != "DESTROYED":
            target_key = preferred_subsystem
        elif targeted:
            # Focus fire prioritizes currently damaged vital subsystems, else deterministic vital pick.
            vitals = [k for k in ("drive_a", "reactor", "pd_turret", "drive_b") if k in active]
            pool = vitals or active
            pool.sort(key=lambda k: (self.nodes[k].health, VITAL_PRIORITY.index(k)))
            target_key = pool[0]
            # Seed-varied initial hit among top two undamaged systems when healthy
            if self.nodes[target_key].health >= 0.99 and len(pool) >= 2:
                idx = (int(hit_seq) + self.seed) % min(2, len(pool))
                target_key = pool[idx]
        else:
            exposure = ("sensors", "radiators", "pd_turret", "drive_b", "rcs_quad", "reactor", "drive_a")
            pool = [k for k in exposure if k in active]
            target_key = pool[(int(hit_seq) * 5 + self.seed * 3) % len(pool)]
        node = self.nodes[target_key]
        node.apply_damage(damage)
        return target_key, node.to_dict()

    def apply_player_sync(self, systems, sensors):
        """Reflect Engineering resets/isolations/heat states onto player subsystem view."""
        self.nodes["drive_a"].status = systems.banks["a"].status if self.nodes["drive_a"].health > 0 else "DESTROYED"
        self.nodes["drive_b"].status = systems.banks["b"].status if self.nodes["drive_b"].health > 0 else "DESTROYED"
        self.nodes["sensors"].health = clamp(sensors.health, 0.0, 1.0)
        if not systems.sensors_online:
            self.nodes["sensors"].status = "OFFLINE"
        elif self.nodes["sensors"].health < 0.70:
            self.nodes["sensors"].status = "DEGRADED"
        else:
            self.nodes["sensors"].status = "NOMINAL"
        self.nodes["radiators"].health = clamp(systems.radiator_health, 0.0, 1.0)
        if not systems.radiator_deployed:
            self.nodes["radiators"].status = "OFFLINE"
        elif systems.radiator_health < 0.70:
            self.nodes["radiators"].status = "DEGRADED"
        else:
            self.nodes["radiators"].status = "NOMINAL"
        self.nodes["reactor"].health = clamp(systems.reactor_health, 0.0, 1.0)
        if "optics_cam" in self.nodes:
            opt_h = clamp(getattr(systems, "optics_health", 1.0), 0.0, 1.0)
            self.nodes["optics_cam"].health = opt_h
            if opt_h <= 0.0:
                self.nodes["optics_cam"].status = "DESTROYED"
            elif not getattr(systems, "optics_online", True) or opt_h < 0.35:
                self.nodes["optics_cam"].status = "OFFLINE"
            elif opt_h < 0.70:
                self.nodes["optics_cam"].status = "DEGRADED"
            else:
                self.nodes["optics_cam"].status = "NOMINAL"

    def snapshot_dict(self):
        return {k: self.nodes[k].to_dict() for k in SUBSYSTEM_KEYS}

    def compact_snapshot_dict(self):
        return {
            k: {"health": round(self.nodes[k].health, 3), "status": self.nodes[k].status}
            for k in SUBSYSTEM_KEYS
        }
