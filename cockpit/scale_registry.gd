extends RefCounted
## Sprint 81 (ADR-075): Canonical 1:1 Realistic Physical Scale Registry (1 Godot unit = 1.0 m).
## Loads playable hull geometry directly from `../flight_lab/hulls/manifests/*.json`
## with identical embedded fallbacks for packaged builds.

const EXTERIOR_CAMERA_NEAR_M := 1.0
const EXTERIOR_CAMERA_FAR_M := 250_000.0
const EXTERIOR_SHADOW_MAX_DIST_M := 1_200.0
const INTERIOR_CAMERA_NEAR_M := 0.04
const INTERIOR_CAMERA_FAR_M := 20.0

const CORE_GLB_HULLS := [
	"kestrel_recon",
	"lab_courier",
	"morrigan_patrol",
	"corvette_escort",
	"heavy_tug",
	"bastion_gunship",
]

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
	"canton_ice_hauler": {
		"visual_model": "heavy_tug",
		"dimensions_m": [185.0, 36.0, 32.0],
		"bounding_radius_m": 96.0,
		"bridge_class": "LARGE_CIC",
		"bridge_eye_offset_m": [34.0, 0.0, 14.0],
		"dock_collar_offset_m": [92.5, 0.0, 0.0],
		"drive_bell_offset_m": [-92.5, 0.0, 0.0],
		"tether_hardpoint_m": [86.0, 0.0, -6.0],
	},
	"umbra_stealth": {
		"visual_model": "corvette_escort",
		"dimensions_m": [52.0, 14.0, 11.0],
		"bounding_radius_m": 28.0,
		"bridge_class": "MEDIUM_DECK",
		"bridge_eye_offset_m": [11.5, 0.0, 5.2],
		"dock_collar_offset_m": [26.0, 0.0, 0.0],
		"drive_bell_offset_m": [-26.0, 0.0, 0.0],
		"tether_hardpoint_m": [23.0, 0.0, -2.4],
	},
	"kepler_research": {
		"visual_model": "heavy_tug",
		"dimensions_m": [64.0, 20.0, 16.0],
		"bounding_radius_m": 35.0,
		"bridge_class": "LARGE_CIC",
		"bridge_eye_offset_m": [14.0, 0.0, 6.8],
		"dock_collar_offset_m": [32.0, 0.0, 0.0],
		"drive_bell_offset_m": [-32.0, 0.0, 0.0],
		"tether_hardpoint_m": [29.5, 0.0, -2.5],
	},
	"horizon_scout": {
		"visual_model": "kestrel_recon",
		"dimensions_m": [38.0, 10.0, 8.0],
		"bounding_radius_m": 20.5,
		"bridge_class": "SMALL_CANOPY",
		"bridge_eye_offset_m": [8.2, 0.0, 3.6],
		"dock_collar_offset_m": [19.0, 0.0, 0.0],
		"drive_bell_offset_m": [-19.0, 0.0, 0.0],
		"tether_hardpoint_m": [17.0, 0.0, -1.6],
	},
	"zephyr_racer": {
		"visual_model": "kestrel_recon",
		"dimensions_m": [24.0, 6.5, 5.0],
		"bounding_radius_m": 13.0,
		"bridge_class": "SMALL_CANOPY",
		"bridge_eye_offset_m": [5.0, 0.0, 2.3],
		"dock_collar_offset_m": [12.0, 0.0, 0.0],
		"drive_bell_offset_m": [-12.0, 0.0, 0.0],
		"tether_hardpoint_m": [10.5, 0.0, -1.0],
	},
	"belter_ferry": {
		"visual_model": "heavy_tug",
		"dimensions_m": [86.0, 24.0, 20.0],
		"bounding_radius_m": 46.0,
		"bridge_class": "LARGE_CIC",
		"bridge_eye_offset_m": [18.0, 0.0, 8.5],
		"dock_collar_offset_m": [43.0, 0.0, 0.0],
		"drive_bell_offset_m": [-43.0, 0.0, 0.0],
		"tether_hardpoint_m": [39.0, 0.0, -3.5],
	},
	"sol_clipper": {
		"visual_model": "corvette_escort",
		"dimensions_m": [92.0, 22.0, 18.0],
		"bounding_radius_m": 49.0,
		"bridge_class": "MEDIUM_DECK",
		"bridge_eye_offset_m": [20.0, 0.0, 8.0],
		"dock_collar_offset_m": [46.0, 0.0, 0.0],
		"drive_bell_offset_m": [-46.0, 0.0, 0.0],
		"tether_hardpoint_m": [42.0, 0.0, -3.5],
	},
	"helios_yacht": {
		"visual_model": "corvette_escort",
		"dimensions_m": [68.0, 16.0, 14.0],
		"bounding_radius_m": 36.0,
		"bridge_class": "MEDIUM_DECK",
		"bridge_eye_offset_m": [15.0, 0.0, 6.2],
		"dock_collar_offset_m": [34.0, 0.0, 0.0],
		"drive_bell_offset_m": [-34.0, 0.0, 0.0],
		"tether_hardpoint_m": [30.0, 0.0, -2.8],
	},
	"halberd_destroyer": {
		"visual_model": "bastion_gunship",
		"dimensions_m": [136.0, 32.0, 28.0],
		"bounding_radius_m": 72.0,
		"bridge_class": "LARGE_CIC",
		"bridge_eye_offset_m": [24.0, 0.0, 11.5],
		"dock_collar_offset_m": [68.0, 0.0, 0.0],
		"drive_bell_offset_m": [-68.0, 0.0, 0.0],
		"tether_hardpoint_m": [60.0, 0.0, -7.0],
	},
	"aegis_cruiser": {
		"visual_model": "bastion_gunship",
		"dimensions_m": [185.0, 40.0, 34.0],
		"bounding_radius_m": 98.0,
		"bridge_class": "LARGE_CIC",
		"bridge_eye_offset_m": [32.0, 0.0, 14.0],
		"dock_collar_offset_m": [92.5, 0.0, 0.0],
		"drive_bell_offset_m": [-92.5, 0.0, 0.0],
		"tether_hardpoint_m": [82.0, 0.0, -8.5],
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


static func resolve_content_dir() -> String:
	var env_dir := OS.get_environment("SSV3_CONTENT_DIR").strip_edges()
	if not env_dir.is_empty():
		return env_dir
	var home := OS.get_environment("HOME").strip_edges()
	if not home.is_empty():
		return home.path_join(".local/share/spaceship-sim-v3/content")
	return OS.get_user_data_dir().path_join("content")


static func clear_cache() -> void:
	_cache.clear()


static func _build_spec_dict(key: String, raw: Dictionary, visual_model: String, is_custom: bool, hardpoints: Dictionary = {}, kitbash: Dictionary = {}) -> Dictionary:
	var dims: Array = raw.get("dimensions_m", [32.0, 9.0, 7.0])
	var length_m := float(dims[0]) if dims.size() >= 1 else 32.0
	var beam_m := float(dims[1]) if dims.size() >= 2 else 9.0
	var height_m := float(dims[2]) if dims.size() >= 3 else 7.0
	var vis := visual_model if CORE_GLB_HULLS.has(visual_model) else (key if CORE_GLB_HULLS.has(key) else "corvette_escort")
	var kb: Dictionary = kitbash if not kitbash.is_empty() else (raw.get("kitbash", {}) if raw.get("kitbash") is Dictionary else {})
	return {
		"hull_id": key,
		"visual_model": vis,
		"is_custom": is_custom,
		"hardpoints": hardpoints,
		"kitbash": kb,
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


static func _load_kitbash_doc(kitbash_id: String) -> Dictionary:
	var kid := kitbash_id.strip_edges().to_lower()
	if kid.is_empty() or "/" in kid or "\\" in kid or ".." in kid:
		return {}
	var kb_path := resolve_content_dir().path_join("kitbash/%s.json" % kid)
	if not FileAccess.file_exists(kb_path):
		return {}
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(kb_path))
	return parsed as Dictionary if parsed is Dictionary else {}


static func register_dynamic_hull(hull_id: String, geom: Dictionary, visual_model: String = "", hardpoints: Dictionary = {}) -> void:
	if hull_id.is_empty() or FALLBACK_HULLS.has(hull_id) or geom.is_empty():
		return
	var kb: Dictionary = geom.get("kitbash", {}) if geom.get("kitbash") is Dictionary else {}
	_cache[hull_id] = _build_spec_dict(hull_id, geom, visual_model, true, hardpoints, kb)


static func _load_manifest_doc(hull_id: String) -> Dictionary:
	if hull_id.is_empty() or "/" in hull_id or "\\" in hull_id or ".." in hull_id:
		return {}
	var project_root := ProjectSettings.globalize_path("res://").path_join("..")
	var stock_path := project_root.path_join("flight_lab/hulls/manifests/%s.json" % hull_id)
	var path := stock_path
	if not FileAccess.file_exists(path):
		var custom_path := resolve_content_dir().path_join("hulls/%s.json" % hull_id)
		if not FileAccess.file_exists(custom_path):
			return {}
		path = custom_path
	var txt := FileAccess.get_file_as_string(path)
	if txt.is_empty():
		return {}
	var parsed: Variant = JSON.parse_string(txt)
	if parsed is Dictionary and (parsed as Dictionary).get("geometry") is Dictionary:
		return parsed as Dictionary
	return {}


static func has_hull(hull_id: String) -> bool:
	if FALLBACK_HULLS.has(hull_id) or _cache.has(hull_id):
		return true
	return not _load_manifest_doc(hull_id).is_empty()


static func hull_spec(hull_id: String) -> Dictionary:
	if not hull_id.is_empty() and _cache.has(hull_id):
		return _cache[hull_id] as Dictionary
	var doc := _load_manifest_doc(hull_id)
	if not doc.is_empty():
		var raw_g: Dictionary = doc["geometry"] as Dictionary
		var vis := str(doc.get("visual_model", hull_id if FALLBACK_HULLS.has(hull_id) else "corvette_escort"))
		var hp: Dictionary = doc.get("hardpoints", {}) if doc.get("hardpoints") is Dictionary else {}
		var kb: Dictionary = doc.get("kitbash", {}) if doc.get("kitbash") is Dictionary else {}
		if kb.is_empty() and not str(doc.get("kitbash_id", "")).is_empty():
			kb = _load_kitbash_doc(str(doc["kitbash_id"]))
		var spec_loaded := _build_spec_dict(hull_id, raw_g, vis, not FALLBACK_HULLS.has(hull_id), hp, kb)
		_cache[hull_id] = spec_loaded
		return spec_loaded
	var key := hull_id if FALLBACK_HULLS.has(hull_id) else "lab_courier"
	if _cache.has(key):
		return _cache[key] as Dictionary
	var raw: Dictionary = FALLBACK_HULLS[key] as Dictionary
	var fb_vis := str(raw.get("visual_model", key))
	var spec := _build_spec_dict(key, raw, fb_vis, false)
	_cache[key] = spec
	return spec


static func visual_model_for_hull(hull_id: String) -> String:
	if FALLBACK_HULLS.has(hull_id):
		return hull_id
	if has_hull(hull_id):
		return str(hull_spec(hull_id).get("visual_model", "corvette_escort"))
	return "lab_courier"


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
	if not explicit_hull.is_empty() and has_hull(explicit_hull):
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
	if STRUCTURES.has(model_key):
		return float((STRUCTURES[model_key] as Dictionary).get("length_m", 42.0))
	if has_hull(model_key):
		return float(hull_spec(model_key).get("length_m", 36.0))
	return 36.0


static func target_bounding_radius_m(tid: String, tr: Dictionary) -> float:
	var mkey := resolve_track_model_key(tid, tr)
	if STRUCTURES.has(mkey):
		return float((STRUCTURES[mkey] as Dictionary).get("bounding_radius_m", 24.0))
	if has_hull(mkey):
		return float(hull_spec(mkey).get("bounding_radius_m", 17.5))
	return 19.5


static func tether_attach_range_m(own_hull_id: String, tid: String, tr: Dictionary, base_range_m: float = 85.0, surface_clearance_m: float = 45.0) -> float:
	var own_r := float(hull_spec(own_hull_id).get("bounding_radius_m", 17.5))
	var tgt_r := target_bounding_radius_m(tid, tr)
	return snappedf(maxf(base_range_m, own_r + tgt_r + surface_clearance_m), 0.1)
