"""Opt-in scenario directors. Legacy missions have no Tactical state."""
from .qualification import Qualification
from .services import HeatDebt, QuietPassage, BadReception, ReserveWatch
from .escort import Escort, WatchTransfer
from .recovery import Recovery

def yard(world):
    from .yard import DrydockFitting, FamilyTrials, VariantTrials, MountTrials, RestrictedContract
    classes = (DrydockFitting, FamilyTrials, VariantTrials, MountTrials, RestrictedContract)
    return classes[world.manifest["objective"]["sprint"] - 59](world)


DIRECTORS = {
    **dict.fromkeys(range(59, 64), yard),
    52: Qualification,
    53: Escort,
    54: WatchTransfer,
    55: HeatDebt,
    56: QuietPassage,
    57: BadReception,
    58: ReserveWatch,
    64: Recovery,
    65: Recovery,
    66: Recovery,
}


def validate_operation(data, contact_ids):
    obj = data["objective"]
    seats = data["enabled_seats"]
    if obj.get("sprint") not in DIRECTORS or not data.get("title"):
        raise ValueError("unknown tactical operation")
    if obj.get("watch") not in ("dedicated", "combined") or "ops" not in seats:
        raise ValueError("missing watch policy")
    if ("tactical" in seats) != (obj["watch"] == "dedicated"):
        raise ValueError("inconsistent watch seats")
    if obj.get("target_id") not in contact_ids or (obj["sprint"] == 52 and "kite_07" not in contact_ids):
        raise ValueError("missing operation contact")
    required = {53: {"lark_17", "haven", "pier"}, 54: {"kite_07"}}
    if not required.get(obj["sprint"], set()) <= contact_ids:
        raise ValueError("missing watch contacts")
    if obj["sprint"] >= 64:
        if not {"freight_08", "south_berth"} <= contact_ids:
            raise ValueError("missing recovery module or receiving berth")
        if obj["sprint"] == 66 and not any(s.get("id") == "resolute" for s in data.get("ships", [])):
            raise ValueError("missing relief tug")


def make_operation(world):
    obj = world.manifest["objective"]
    if obj["type"] != "tactical_watch":
        return None
    return DIRECTORS[obj["sprint"]](world)
