extends RefCounted
## Sprint 81 (ADR-075): Canonical 1:1 Realistic Physical Scale Registry (1 Godot unit = 1.0 m).
## Loads playable hull geometry directly from `../flight_lab/hulls/manifests/*.json`
## with identical embedded fallbacks for packaged builds.

const EXTERIOR_CAMERA_NEAR_M := 1.0
const EXTERIOR_CAMERA_FAR_M := 250_000.0
const EXTERIOR_SHADOW_MAX_DIST_M := 1_200.0
const INTERIOR_CAMERA_NEAR_M := 0.04
const INTERIOR_CAMERA_FAR_M := 20.0

const FALLBACK_HULLS := {
	"kestrel_recon": {
		"dimensions_m": [28.0, 8.0, 6.0],
		"bounding_radius_m": 15.0,
		"bridge_class": "SMALL_CANOPY",
		"bridge_eye_offset_m": [5.8, 0.0, 2.85],
		"dock_collar_offset_m": [14.0, 0.0, 0.0],
		"drive_bell_offset_m": [-14.0, 0.0, 0.0],
		"tether_hardpoint_m": [12.5, 0.0, -1.2],
	},
	"lab_courier": {
		"dimensions_m": [32.0, 9.0, 7.0],
		"bounding_radius_m": 17.5,
		"bridge_class": "MEDIUM_DECK",
		"bridge_eye_offset_m": [6.8, 0.0, 3.25],
		"dock_collar_offset_m": [16.0, 0.0, 0.0],
		"drive_bell_offset_m": [-16.0, 0.0, 0.0],
		"tether_hardpoint_m": [14.5, 0.0, -1.6],
	},
	"morrigan_patrol": {
		"dimensions_m": [36.0, 10.0, 8.0],
		"bounding_radius_m": 19.5,
		"bridge_class": "MEDIUM_DECK",
		"bridge_eye_offset_m": [8.2, 0.0, 3.8],
		"dock_collar_offset_m": [18.0, 0.0, 0.0],
		"drive_bell_offset_m": [-18.0, 0.0, 0.0],
		"tether_hardpoint_m": [16.0, 0.0, -1.8],
	},
	"corvette_escort": {
		"dimensions_m": [46.0, 12.0, 12.0],
		"bounding_radius_m": 25.0,
		"bridge_class": "MEDIUM_DECK",
		"bridge_eye_offset_m": [10.5, 0.0, 5.4],
		"dock_collar_offset_m": [23.0, 0.0, 0.0],
		"drive_bell_offset_m": [-23.0, 0.0, 0.0],
		"tether_hardpoint_m": [20.5, 0.0, -2.5],
	},
	"heavy_tug": {
		"dimensions_m": [58.0, 20.0, 16.0],
		"bounding_radius_m": 32.0,
		"bridge_class": "LARGE_CIC",
		"bridge_eye_offset_m": [12.0, 0.0, 6.2],
		"dock_collar_offset_m": [29.0, 0.0, 0.0],
		"drive_bell_offset_m": [-29.0, 0.0, 0.0],
		"tether_hardpoint_m": [27.5, 0.0, -2.2],
	},
	"bastion_gunship": {
		"dimensions_m": [108.0, 28.0, 24.0],
		"bounding_radius_m": 58.0,
		"bridge_class": "LARGE_CIC",
		"bridge_eye_offset_m": [18.0, 0.0, 9.5],
		"dock_collar_offset_m": [54.0, 0.0, 0.0],
		"drive_bell_offset_m": [-54.0, 0.0, 0.0],
		"tether_hardpoint_m": [48.0, 0.0, -6.0],
	},
}

const STRUCTURES := {
	"freighter_hull": {"length_m": 185.0, "beam_m": 36.0, "height_m": 32.0, "bounding_radius_m": 96.0},
	"wreck_hulk": {"length_m": 42.0, "beam_m": 16.0, "height_m": 14.0, "bounding_radius_m": 24.0},
	"salvage_pod": {"length_m": 14.0, "beam_m": 5.0, "height_m": 5.0, "bounding_radius_m": 7.5},
	"nav_beacon": {"length_m": 10.0, "beam_m": 4.0, "height_m": 10.0, "bounding_radius_m": 5.5},
	"belt_station": {"length_m": 640.0, "beam_m": 260.0, "height_m": 260.0, "bounding_radius_m": 340.0, "collar_diameter_m": 18.0},
}

static var _cache: Dictionary = {}


static func sim_to_godot(arr: Variant) -> Vector3:
	if arr is Array and (arr as Array).size() == 3:
		var a: Array = arr
		return Vector3(-float(a[1]), float(a[2]), -float(a[0]))
	return Vector3.ZERO


static func _load_manifest_geometry(hull_id: String) -> Dictionary:
	var project_root := ProjectSettings.globalize_path("res://").path_join("..")
	var path := project_root.path_join("flight_lab/hulls/manifests/%s.json" % hull_id)
	if not FileAccess.file_exists(path):
		return {}
	var txt := FileAccess.get_file_as_string(path)
	if txt.is_empty():
		return {}
	var parsed: Variant = JSON.parse_string(txt)
	if parsed is Dictionary and (parsed as Dictionary).get("geometry") is Dictionary:
		return (parsed as Dictionary)["geometry"] as Dictionary
	return {}


static func hull_spec(hull_id: String) -> Dictionary:
	var key := hull_id if FALLBACK_HULLS.has(hull_id) else "lab_courier"
	if _cache.has(key):
		return _cache[key] as Dictionary
	var raw: Dictionary = _load_manifest_geometry(key)
	if raw.is_empty():
		raw = FALLBACK_HULLS[key] as Dictionary
	var dims: Array = raw.get("dimensions_m", [32.0, 9.0, 7.0])
	var length_m := float(dims[0]) if dims.size() >= 1 else 32.0
	var beam_m := float(dims[1]) if dims.size() >= 2 else 9.0
	var height_m := float(dims[2]) if dims.size() >= 3 else 7.0
	var spec := {
		"hull_id": key,
		"length_m": length_m,
		"beam_m": beam_m,
		"height_m": height_m,
		"bounding_radius_m": float(raw.get("bounding_radius_m", length_m * 0.54)),
		"bridge_class": str(raw.get("bridge_class", "MEDIUM_DECK")),
		"bridge_eye_g": sim_to_godot(raw.get("bridge_eye_offset_m", [length_m * 0.22, 0.0, height_m * 0.45])),
		"dock_collar_x_m": float((raw.get("dock_collar_offset_m", [length_m * 0.5, 0.0, 0.0]) as Array)[0]),
		"dock_collar_g": sim_to_godot(raw.get("dock_collar_offset_m", [length_m * 0.5, 0.0, 0.0])),
		"drive_bell_g": sim_to_godot(raw.get("drive_bell_offset_m", [-length_m * 0.5, 0.0, 0.0])),
		"tether_hardpoint_g": sim_to_godot(raw.get("tether_hardpoint_m", [length_m * 0.45, 0.0, -1.5])),
		"muzzle_offsets_m": raw.get("muzzle_offsets_m", {"railgun": [], "pdc": []}),
		"orbit_distance_m": maxf(12.0, length_m * 1.45),
	}
	_cache[key] = spec
	return spec


static func structure_spec(struct_id: String) -> Dictionary:
	if STRUCTURES.has(struct_id):
		return STRUCTURES[struct_id] as Dictionary
	return STRUCTURES["wreck_hulk"] as Dictionary


static func orbit_camera_distance_m(hull_id: String) -> float:
	return float(hull_spec(hull_id).get("orbit_distance_m", 46.4))


static func visual_station_berth_offset_m(hull_id: String) -> float:
	return float(hull_spec(hull_id).get("dock_collar_x_m", 16.0))


static func resolve_track_model_key(tid: String, tr: Dictionary) -> String:
	var explicit_hull := str(tr.get("hull_id", "")).to_lower()
	if explicit_hull in FALLBACK_HULLS:
		return explicit_hull
	var tkind := str(tr.get("kind", "ship")).to_lower()
	var low := tid.to_lower()
	if tkind == "salvage":
		if "pod" in low or "crate" in low or "container" in low or "cargo" in low:
			return "salvage_pod"
		return "wreck_hulk"
	if tkind == "berth" or "station" in low or "depot" in low or "yards" in low or "collar" in low:
		return "belt_station"
	if "bastion" in low or "gunship" in low or "iron_crown" in low or "enforcer" in low:
		return "bastion_gunship"
	if "tug" in low or "resolute" in low or "mule" in low:
		return "heavy_tug"
	if "prospect" in low and "barge" in low:
		return "wreck_hulk"
	if "freight" in low or "hauler" in low or "barge" in low or "ferry" in low or "lark" in low:
		return "freighter_hull"
	if "kestrel" in low or "skiff" in low or "scout" in low or "jackal" in low:
		return "kestrel_recon"
	if "courier" in low or "halcyon" in low or "hesper" in low:
		return "lab_courier"
	if "corvette" in low or "meridian" in low or "rocinante" in low or "corsair" in low or "raider" in low or "vanguard" in low:
		return "corvette_escort"
	return "morrigan_patrol"


static func target_length_for_model_key(model_key: String) -> float:
	if FALLBACK_HULLS.has(model_key):
		return float(hull_spec(model_key).get("length_m", 36.0))
	if STRUCTURES.has(model_key):
		return float((STRUCTURES[model_key] as Dictionary).get("length_m", 42.0))
	return 36.0


static func target_bounding_radius_m(tid: String, tr: Dictionary) -> float:
	var mkey := resolve_track_model_key(tid, tr)
	if FALLBACK_HULLS.has(mkey):
		return float(hull_spec(mkey).get("bounding_radius_m", 17.5))
	if STRUCTURES.has(mkey):
		return float((STRUCTURES[mkey] as Dictionary).get("bounding_radius_m", 24.0))
	return 19.5


static func tether_attach_range_m(own_hull_id: String, tid: String, tr: Dictionary, base_range_m: float = 85.0, surface_clearance_m: float = 45.0) -> float:
	var own_r := float(hull_spec(own_hull_id).get("bounding_radius_m", 17.5))
	var tgt_r := target_bounding_radius_m(tid, tr)
	return snappedf(maxf(base_range_m, own_r + tgt_r + surface_clearance_m), 0.1)
