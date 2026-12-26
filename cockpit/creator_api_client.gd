extends Node
## LS-04 (ADR-107): Shared Python Creation Suite & Live Director HTTP REST Client for Native Godot.
## Talks directly to `/api/v2/creator/*` and `/api/v2/admin/director/*` on either:
##   1. Standalone `CreatorStudioServer` (default `http://127.0.0.1:8780`)
##   2. Live Persistent Universe `PersistentApiGateway` (`http://127.0.0.1:8770` or remote URL)
## Zero forked validation, zero second content store, strict Bearer token & loopback admin guard.

signal status_changed(online: bool, summary: String, can_write: bool)
signal catalogue_updated(catalogue: Dictionary)

var base_url := "http://127.0.0.1:8780"
var auth_token := ""
var admin_token := ""
var is_pu_server := false
var last_online := false
var can_write := true
var latest_catalogue: Dictionary = {}
var last_error := ""


static func is_local_url(url: String) -> bool:
	var u := url.strip_edges().to_lower()
	return u.begins_with("http://127.0.0.1") or u.begins_with("http://localhost") or u.begins_with("http://[::1]")


func configure(url: String, bearer_token: String = "", local_admin_token: String = "", pu_mode: bool = false) -> void:
	var clean := url.strip_edges().trim_suffix("/")
	if not clean.is_empty():
		base_url = clean
	auth_token = bearer_token.strip_edges()
	# Local-only admin token guard: NEVER carry local auto-discovered admin token onto non-loopback hosts.
	admin_token = local_admin_token.strip_edges() if is_local_url(base_url) else ""
	is_pu_server = pu_mode


func active_bearer_token(prefer_admin: bool = false) -> String:
	if prefer_admin and not admin_token.is_empty() and is_local_url(base_url):
		return admin_token
	if not auth_token.is_empty():
		return auth_token
	if not admin_token.is_empty() and is_local_url(base_url):
		return admin_token
	return ""


func ensure_local_studio_running() -> Dictionary:
	## Start detached local CreatorStudioServer on :8780 only if targeting loopback :8780 and offline.
	if OS.has_feature("mobile"):
		return {"ok": false, "error": "mobile_remote_only"}
	if not is_local_url(base_url):
		return {"ok": false, "error": "remote_url_not_auto_started"}
	var repo_root := ProjectSettings.globalize_path("res://").trim_suffix("/").trim_suffix("\\").get_base_dir()
	var py_boot := "import sys; sys.path.insert(0, %s); from flight_lab.creation_cli import main; raise SystemExit(main(['quickstart']))" % JSON.stringify(repo_root)
	var out: Array = []
	var rc := OS.execute("python3", ["-c", py_boot], out, true)
	if rc == 0 and out.size() > 0:
		var parsed: Variant = JSON.parse_string(str(out[0]).strip_edges())
		if parsed is Dictionary:
			var d: Dictionary = parsed
			var url := str(d.get("creator_url", "")).strip_edges()
			if url.ends_with("/creator"):
				base_url = url.trim_suffix("/creator")
			return d
	return {"ok": false, "error": "creation_cli_quickstart_failed", "rc": rc}


func _http_method_enum(method_str: String) -> int:
	match method_str.strip_edges().to_upper():
		"GET":
			return HTTPClient.METHOD_GET
		"POST":
			return HTTPClient.METHOD_POST
		"PUT":
			return HTTPClient.METHOD_PUT
		"DELETE":
			return HTTPClient.METHOD_DELETE
		"PATCH":
			return HTTPClient.METHOD_PATCH
		_:
			return HTTPClient.METHOD_GET


func request_json(method: String, path: String, payload: Variant = null, prefer_admin: bool = false, timeout_sec: float = 20.0) -> Dictionary:
	if not is_inside_tree():
		return {"ok": false, "status": 0, "data": {}, "error": "api_client_not_in_tree", "raw": ""}
	var req := HTTPRequest.new()
	req.timeout = timeout_sec
	add_child(req)

	var url := base_url.trim_suffix("/") + (path if path.begins_with("/") else "/" + path)
	var headers := PackedStringArray(["Accept: application/json"])
	var tok := active_bearer_token(prefer_admin)
	if not tok.is_empty():
		headers.push_back("Authorization: Bearer %s" % tok)

	var body_str := ""
	if payload != null:
		headers.push_back("Content-Type: application/json")
		body_str = JSON.stringify(payload)

	var err := req.request(url, headers, _http_method_enum(method), body_str)
	if err != OK:
		req.queue_free()
		last_error = "http_request_error:%d" % err
		return {"ok": false, "status": 0, "data": {}, "error": last_error, "raw": ""}

	var done: Array = await req.request_completed
	req.queue_free()

	var result_code: int = int(done[0])
	var http_status: int = int(done[1])
	var raw_bytes: PackedByteArray = done[3]
	var raw_txt := raw_bytes.get_string_from_utf8()

	if result_code != HTTPRequest.RESULT_SUCCESS:
		last_error = "transport_error:%d" % result_code
		return {"ok": false, "status": http_status, "data": {}, "error": last_error, "raw": raw_txt}

	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.is_empty() else {}
	var data_dict: Dictionary = parsed if parsed is Dictionary else {"value": parsed}
	var is_ok := http_status >= 200 and http_status < 300
	var err_msg := ""
	if not is_ok:
		err_msg = str(data_dict.get("error", data_dict.get("message", "http_%d" % http_status)))
		last_error = err_msg
	elif data_dict.has("ok") and not bool(data_dict["ok"]):
		is_ok = false
		err_msg = str(data_dict.get("error", "request_failed"))
		last_error = err_msg
	else:
		last_error = ""
	return {
		"ok": is_ok,
		"status": http_status,
		"data": data_dict,
		"error": err_msg,
		"raw": raw_txt,
	}


func fetch_catalogue(auto_boot_local: bool = false) -> Dictionary:
	var res := await request_json("GET", "/api/v2/creator/catalogue", null, true, 12.0)
	if not res["ok"] and int(res["status"]) == 0 and auto_boot_local and is_local_url(base_url) and not is_pu_server:
		ensure_local_studio_running()
		res = await request_json("GET", "/api/v2/creator/catalogue", null, true, 12.0)
	if res["ok"] and res["data"] is Dictionary:
		latest_catalogue = res["data"]
		last_online = true
		can_write = bool(latest_catalogue.get("can_write", true))
		var mode_lbl := "PU SERVER" if is_pu_server else "LOCAL STUDIO"
		var rw_lbl := "WRITE OK" if can_write else "READ-ONLY (NON-ADMIN)"
		status_changed.emit(true, "%s · %s · hash=%s" % [mode_lbl, rw_lbl, str(latest_catalogue.get("content_hash", ""))], can_write)
		catalogue_updated.emit(latest_catalogue)
	else:
		last_online = false
		can_write = false
		status_changed.emit(false, "OFFLINE / AUTH ERROR (%s): %s" % [str(res["status"]), str(res["error"])], false)
	return res


# --- CS-01 Shipyard ---

func validate_shipyard(category: String, item_data: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/shipyard/validate", {"category": category, "data": item_data})


func save_shipyard(category: String, item_data: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/shipyard/save", {"category": category, "data": item_data}, true)


func delete_shipyard(category: String, item_id: String) -> Dictionary:
	return await request_json("DELETE", "/api/v2/creator/shipyard/%s/%s" % [category.uri_encode(), item_id.uri_encode()], null, true)


func spawn_pu_ship(payload: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/shipyard/spawn-pu", payload, true)


func playtest_shipyard(payload: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/shipyard/playtest", payload, true)


# --- CS-02 Mission & Freight Contract Editor ---

func load_mission(scenario_id: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/missions/%s" % scenario_id.uri_encode())


func load_mission_preset(preset_kind: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/missions/preset/%s" % preset_kind.uri_encode())


func validate_mission(scenario_data: Dictionary, auto_deconflict: bool = false) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/missions/validate", {"data": scenario_data, "auto_deconflict": auto_deconflict})


func orbit_snap(grav_source: Dictionary, orbit_radius_m: float, phase_deg: float = 0.0, prograde: bool = true) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/missions/orbit-snap", {
		"gravity_source": grav_source,
		"orbit_radius_m": orbit_radius_m,
		"phase_deg": phase_deg,
		"prograde": prograde,
	})


func save_mission(scenario_data: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/missions/save", {"data": scenario_data}, true)


func delete_mission(scenario_id: String) -> Dictionary:
	return await request_json("DELETE", "/api/v2/creator/missions/%s" % scenario_id.uri_encode(), null, true)


func playtest_mission(scenario_id: String, hull_id: String = "", dry_run: bool = false) -> Dictionary:
	var body := {"scenario_id": scenario_id, "dry_run": dry_run}
	if not hull_id.is_empty():
		body["hull_id"] = hull_id
	return await request_json("POST", "/api/v2/creator/missions/playtest", body, true)


# --- CS-03 Story & Campaigns ---

func load_story_preset(preset_kind: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/story/preset/%s" % preset_kind.uri_encode())


func validate_story(narrative: Dictionary, scenario_id: String = "") -> Dictionary:
	var body := {"narrative": narrative}
	if not scenario_id.is_empty():
		body["scenario_id"] = scenario_id
	return await request_json("POST", "/api/v2/creator/story/validate", body)


func simulate_story(narrative: Dictionary, steps: Array = [], initial_iff: String = "COALITION") -> Dictionary:
	return await request_json("POST", "/api/v2/creator/story/simulate", {
		"narrative": narrative,
		"steps": steps,
		"initial_iff": initial_iff,
	})


func attach_story_to_scenario(narrative: Dictionary, target_scenario_id: String, base_scenario_id: String = "") -> Dictionary:
	var body := {"narrative": narrative, "target_scenario_id": target_scenario_id}
	if not base_scenario_id.is_empty():
		body["base_scenario_id"] = base_scenario_id
	return await request_json("POST", "/api/v2/creator/story/attach-scenario", body, true)


func load_campaign(campaign_id: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/campaigns/%s" % campaign_id.uri_encode())


func load_campaign_preset(preset_kind: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/campaigns/preset/%s" % preset_kind.uri_encode())


func validate_campaign(campaign: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/campaigns/validate", {"campaign": campaign})


func save_campaign(campaign: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/campaigns/save", {"campaign": campaign}, true)


func delete_campaign(campaign_id: String) -> Dictionary:
	return await request_json("DELETE", "/api/v2/creator/campaigns/%s" % campaign_id.uri_encode(), null, true)


# --- CS-04 Boss-Mode Live Director (Strict ADMIN RBAC) ---

func director_state(use_explicit_token_only: bool = false) -> Dictionary:
	return await request_json("GET", "/api/v2/admin/director/state", null, not use_explicit_token_only)


func director_post(endpoint: String, body: Dictionary, use_explicit_token_only: bool = false) -> Dictionary:
	return await request_json("POST", "/api/v2/admin/director/%s" % endpoint.trim_prefix("/"), body, not use_explicit_token_only)


# --- CS-05 Attributes & Economy ---

func load_attribute_pack(pack_id: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/attributes/%s" % pack_id.uri_encode())


func load_attribute_preset(kind: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/attributes/preset/%s" % kind.uri_encode())


func validate_attribute_pack(pack: Dictionary, allow_stock_id: bool = false) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/attributes/validate", {"attribute_pack": pack, "allow_stock_id": allow_stock_id})


func save_attribute_pack(pack: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/attributes/save", {"attribute_pack": pack}, true)


func delete_attribute_pack(pack_id: String) -> Dictionary:
	return await request_json("DELETE", "/api/v2/creator/attributes/%s" % pack_id.uri_encode(), null, true)


func simulate_economy(pack: Dictionary, days: int = 30, npc_count: int = 72, seed_val: int = 2026) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/economy/simulate", {
		"attribute_pack": pack,
		"days": days,
		"npc_count": npc_count,
		"seed": seed_val,
	}, false, 30.0)


# --- CS-06 Star System Builder ---

func load_star_system(catalogue_id: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/catalogues/%s" % catalogue_id.uri_encode())


func load_star_system_preset(kind: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/catalogues/preset/%s" % kind.uri_encode())


func validate_star_system(catalogue: Dictionary, verify_live_planner: bool = true) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/catalogues/validate", {
		"catalogue": catalogue,
		"verify_live_planner": verify_live_planner,
	})


func transfer_matrix(catalogue: Dictionary, epoch_ns: int = 0) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/catalogues/transfer-matrix", {"catalogue": catalogue, "epoch_ns": epoch_ns})


func save_star_system(catalogue: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/catalogues/save", {"catalogue": catalogue}, true)


func delete_star_system(catalogue_id: String) -> Dictionary:
	return await request_json("DELETE", "/api/v2/creator/catalogues/%s" % catalogue_id.uri_encode(), null, true)


# --- CS-07 Kitbash & FX ---

func load_kitbash(kitbash_id: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/kitbash/%s" % kitbash_id.uri_encode())


func load_kitbash_preset(kind: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/kitbash/preset/%s" % kind.uri_encode())


func validate_kitbash(kitbash: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/kitbash/validate", {"kitbash": kitbash})


func save_kitbash(kitbash: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/kitbash/save", {"kitbash": kitbash}, true)


func apply_kitbash_to_hull(kitbash: Dictionary, target_hull_id: String) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/kitbash/apply-to-hull", {
		"kitbash": kitbash,
		"target_hull_id": target_hull_id,
	}, true)


func upload_kitbash_asset(kind: String, filename: String, raw_bytes: PackedByteArray) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/kitbash/upload-asset", {
		"kind": kind,
		"filename": filename,
		"content_b64": Marshalls.raw_to_base64(raw_bytes),
	}, true, 30.0)


func delete_kitbash(kitbash_id: String) -> Dictionary:
	return await request_json("DELETE", "/api/v2/creator/kitbash/%s" % kitbash_id.uri_encode(), null, true)


# --- CS-08 Proving Grounds, Replay Splines, Theme/HOTAS & .ssv3pack Manager ---

func proving_presets() -> Dictionary:
	return await request_json("GET", "/api/v2/creator/proving/presets")


func proving_replays() -> Dictionary:
	return await request_json("GET", "/api/v2/creator/proving/replays")


func run_proving_grounds(config: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/proving/run", {"config": config}, true, 35.0)


func load_replay_spline(replay_id: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/proving/spline/%s" % replay_id.uri_encode())


func save_replay_spline(replay_id: String, spline: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/proving/spline/%s" % replay_id.uri_encode(), {"spline": spline}, true)


func packs_list() -> Dictionary:
	return await request_json("GET", "/api/v2/creator/packs/list")


func starter_pack_status() -> Dictionary:
	return await request_json("GET", "/api/v2/creator/starter-pack")


func starter_pack_install(overwrite: bool = true) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/starter-pack/install", {"overwrite": overwrite}, true, 30.0)


func packs_build(pack_spec: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/packs/build", {"pack": pack_spec}, true, 30.0)


func packs_download(pack_id: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/packs/download/%s" % pack_id.uri_encode(), null, true, 20.0)


func packs_install_bytes(filename: String, raw_bytes: PackedByteArray) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/packs/install", {
		"filename": filename,
		"content_b64": Marshalls.raw_to_base64(raw_bytes),
	}, true, 30.0)


func packs_toggle(pack_id: String, enabled: bool) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/packs/toggle", {"pack_id": pack_id, "enabled": enabled}, true)


func packs_delete(pack_id: String) -> Dictionary:
	return await request_json("DELETE", "/api/v2/creator/packs/%s" % pack_id.uri_encode(), null, true)


func load_theme_preset(kind: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/themes/preset/%s" % kind.uri_encode())


func save_theme(theme_doc: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/themes/save", {"theme": theme_doc}, true)


func delete_theme(theme_id: String) -> Dictionary:
	return await request_json("DELETE", "/api/v2/creator/themes/%s" % theme_id.uri_encode(), null, true)


func load_hotas_preset(kind: String) -> Dictionary:
	return await request_json("GET", "/api/v2/creator/hotas/preset/%s" % kind.uri_encode())


func save_hotas(hotas_doc: Dictionary) -> Dictionary:
	return await request_json("POST", "/api/v2/creator/hotas/save", {"hotas": hotas_doc}, true)


func delete_hotas(hotas_id: String) -> Dictionary:
	return await request_json("DELETE", "/api/v2/creator/hotas/%s" % hotas_id.uri_encode(), null, true)
