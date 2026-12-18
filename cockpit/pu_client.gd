extends Node
## PU-07 Live Godot Persistent Universe Client (REST /api/v2/* over built-in HTTPRequest).
## Connects to an already-running persistent server without owning or killing its lifecycle.

signal state_updated(orbital_snapshot: Dictionary)
signal status_message(msg: String, is_error: bool)
signal connection_changed(online: bool, lifecycle: String)
signal auth_failed(code: int, message: String)

var server_url := "http://127.0.0.1:8770"
var account_token := ""
var admin_token := ""
var ship_id := "hesper_01"
var active := false

var latest_universe: Dictionary = {}
var latest_raw_state: Dictionary = {}
var latest_candidates: Array = []
var latest_trajectory: Array = []
var latest_comms: Dictionary = {}
var latest_cargo: Dictionary = {}
var latest_contracts: Array = []
var latest_logistics: Dictionary = {}
var market_by_id: Dictionary = {}
var latest_station_stock: Dictionary = {}
var station_services_by_id: Dictionary = {}
var latest_standing_orders: Dictionary = {}
var latest_ready: Dictionary = {}
var last_preview_hash := ""
var auth_error_message := ""
var principal_role := ""
var principal_name := ""

var catalogue_version := ""
var catalogue_hash := ""
var catalogue_loaded := false
var catalogue_bodies: Dictionary = {}
var catalogue_stations: Dictionary = {}
var inspected_station_id := ""

var _poll_timer := 0.0
var _poll_in_flight := false
var _poll_cycle_count := 0
var _auth_blocked := false
var _poll_stage := 0  # 0=/ready, 1=/universe, 2=/ships/{id}/state, 3=/stations/{id}/services, 4=/standing-orders
var _poll_http: HTTPRequest
var _action_http: HTTPRequest
var _traj_http: HTTPRequest
var _cat_http: HTTPRequest
var _svc_http: HTTPRequest
var _comms_http: HTTPRequest
var _cargo_http: HTTPRequest
var _contracts_http: HTTPRequest
var _market_http: HTTPRequest
var _logistics_http: HTTPRequest
var _pending_action_kind := ""
var _action_in_flight := false
var _action_queue: Array[Dictionary] = []
var _selected_plan_id := ""
var _traj_plan_id := ""
var _traj_pending_page := 0
var _traj_tmp_samples: Array = []
var _comms_in_flight := false
var _cargo_in_flight := false
var _contracts_in_flight := false
var _market_in_flight_sid := ""
var _logistics_in_flight := false
var _cat_loading := false
var _cat_loading_hash := ""
var _cat_pending_page := 0
var _cat_tmp_bodies: Dictionary = {}
var _cat_tmp_stations: Dictionary = {}
var _svc_in_flight_sid := ""
var _resync_thread: Thread
var _resync_running := false


func _ready() -> void:
	_poll_http = HTTPRequest.new()
	_poll_http.timeout = 4.0
	_poll_http.request_completed.connect(_on_poll_completed)
	add_child(_poll_http)

	_action_http = HTTPRequest.new()
	_action_http.timeout = 8.0
	_action_http.request_completed.connect(_on_action_completed)
	add_child(_action_http)

	_traj_http = HTTPRequest.new()
	_traj_http.timeout = 6.0
	_traj_http.request_completed.connect(_on_traj_completed)
	add_child(_traj_http)

	_cat_http = HTTPRequest.new()
	_cat_http.timeout = 6.0
	_cat_http.request_completed.connect(_on_catalogue_completed)
	add_child(_cat_http)

	_svc_http = HTTPRequest.new()
	_svc_http.timeout = 5.0
	_svc_http.request_completed.connect(_on_station_svc_completed)
	add_child(_svc_http)

	_comms_http = HTTPRequest.new()
	_comms_http.timeout = 5.0
	_comms_http.request_completed.connect(_on_comms_completed)
	add_child(_comms_http)

	_cargo_http = HTTPRequest.new()
	_cargo_http.timeout = 5.0
	_cargo_http.request_completed.connect(_on_cargo_completed)
	add_child(_cargo_http)

	_contracts_http = HTTPRequest.new()
	_contracts_http.timeout = 5.0
	_contracts_http.request_completed.connect(_on_contracts_completed)
	add_child(_contracts_http)

	_market_http = HTTPRequest.new()
	_market_http.timeout = 5.0
	_market_http.request_completed.connect(_on_market_completed)
	add_child(_market_http)

	_logistics_http = HTTPRequest.new()
	_logistics_http.timeout = 5.0
	_logistics_http.request_completed.connect(_on_logistics_completed)
	add_child(_logistics_http)


func _exit_tree() -> void:
	if _resync_thread != null and _resync_thread.is_started():
		_resync_thread.wait_to_finish()


func connect_to_server(url: String, token: String, ship: String = "hesper_01", adm_tok: String = "") -> void:
	server_url = url.strip_edges().trim_suffix("/")
	if server_url.is_empty():
		server_url = "http://127.0.0.1:8770"
	account_token = token.strip_edges()
	admin_token = adm_tok.strip_edges()
	ship_id = ship.strip_edges()
	if ship_id.is_empty():
		ship_id = "hesper_01"
	active = true
	_auth_blocked = false
	auth_error_message = ""
	principal_role = ""
	principal_name = ""
	latest_universe = {}
	latest_raw_state = {}
	latest_candidates = []
	latest_trajectory = []
	latest_comms = {}
	latest_logistics = {}
	latest_cargo = {}
	latest_contracts = []
	market_by_id = {}
	latest_station_stock = {}
	station_services_by_id = {}
	latest_standing_orders = {}
	latest_ready = {}
	last_preview_hash = ""
	catalogue_version = ""
	catalogue_hash = ""
	catalogue_loaded = false
	catalogue_bodies = {}
	catalogue_stations = {}
	inspected_station_id = ""
	_selected_plan_id = ""
	_traj_plan_id = ""
	_pending_action_kind = ""
	_action_in_flight = false
	_action_queue.clear()
	_cat_loading = false
	_cat_loading_hash = ""
	_cat_pending_page = 0
	_cat_tmp_bodies = {}
	_cat_tmp_stations = {}
	_svc_in_flight_sid = ""
	_comms_in_flight = false
	_cargo_in_flight = false
	_contracts_in_flight = false
	_market_in_flight_sid = ""
	_poll_in_flight = false
	_poll_cycle_count = 0
	_poll_timer = 0.0
	if _action_http != null:
		_action_http.cancel_request()
	if _traj_http != null:
		_traj_http.cancel_request()
	if _cat_http != null:
		_cat_http.cancel_request()
	if _svc_http != null:
		_svc_http.cancel_request()
	status_message.emit("Connecting to %s (%s)..." % [server_url, ship_id], false)
	_start_poll_cycle()


func disconnect_from_server() -> void:
	active = false
	_poll_in_flight = false
	_action_in_flight = false
	_pending_action_kind = ""
	_action_queue.clear()
	_auth_blocked = false
	if _poll_http != null:
		_poll_http.cancel_request()
	if _action_http != null:
		_action_http.cancel_request()
	if _traj_http != null:
		_traj_http.cancel_request()
	if _cat_http != null:
		_cat_http.cancel_request()
	if _svc_http != null:
		_svc_http.cancel_request()
	_cat_loading = false
	_svc_in_flight_sid = ""
	connection_changed.emit(false, "DISCONNECTED")


func resync_local_tokens() -> bool:
	if _resync_running:
		return true
	if _resync_thread != null and _resync_thread.is_started():
		_resync_thread.wait_to_finish()
	_resync_running = true
	var target_url := server_url
	var cur_tok := account_token
	var cur_role := principal_role.to_lower()
	var repo_root := ProjectSettings.globalize_path("res://").trim_suffix("/").trim_suffix("\\").get_base_dir()
	status_message.emit("Scanning local token files for %s..." % target_url, false)
	_resync_thread = Thread.new()
	_resync_thread.start(func() -> void:
		var py_code := "import os, sys; os.chdir(sys.argv[1]); sys.path.insert(0, os.getcwd()); from flight_lab.universe_cli import main; sys.exit(main(['discover', '--url', sys.argv[2]]))"
		var output := []
		var rc := OS.execute("python3", PackedStringArray(["-c", py_code, repo_root, target_url]), output, true)
		var raw := "\n".join(output).strip_edges()
		var parsed: Variant = JSON.parse_string(raw)
		call_deferred("_finish_resync_local_tokens", rc, parsed, target_url, cur_tok, cur_role)
	)
	return true


func _finish_resync_local_tokens(rc: int, parsed: Variant, target_url: String, prev_tok: String, prev_role: String) -> void:
	_resync_running = false
	if _resync_thread != null and _resync_thread.is_started():
		_resync_thread.wait_to_finish()
	if target_url != server_url:
		return
	if rc != 0 or not (parsed is Dictionary) or not bool((parsed as Dictionary).get("matched", false)):
		status_message.emit("No matching local ceres_tokens.json found for %s — check Main Menu." % server_url, true)
		return
	var d: Dictionary = parsed
	var accs: Dictionary = d.get("accounts", {})
	var chosen_role := ""
	for rk in accs.keys():
		var rv: Variant = accs.get(rk)
		if rv is Dictionary and str((rv as Dictionary).get("token", "")) == prev_tok and not prev_tok.is_empty():
			chosen_role = str(rk)
			break
	if chosen_role.is_empty() and not prev_role.is_empty() and accs.has(prev_role):
		chosen_role = prev_role
	if chosen_role.is_empty():
		for fallback_r in ["captain", "crew", "admin", "observer"]:
			if accs.has(fallback_r):
				chosen_role = fallback_r
				break
	var new_tok := str((accs.get(chosen_role, {}) as Dictionary).get("token", ""))
	var new_adm := str((accs.get("admin", {}) as Dictionary).get("token", ""))
	if new_tok.is_empty():
		status_message.emit("Matched token file lacked a usable account token.", true)
		return
	# Persist refreshed working connection so next launch also succeeds
	var save_p := ProjectSettings.globalize_path("user://pu_connection.json")
	var f := FileAccess.open(save_p, FileAccess.WRITE)
	if f != null:
		f.store_string(JSON.stringify({
			"server_url": server_url,
			"account_token": new_tok,
			"admin_token": new_adm,
			"ship_id": str(d.get("ship_id", ship_id)),
		}, "\t"))
		f.close()
	connect_to_server(server_url, new_tok, str(d.get("ship_id", ship_id)), new_adm)
	status_message.emit("Re-synced verified %s credentials from %s!" % [chosen_role.to_upper(), str(d.get("tokens_path", "ceres_tokens.json"))], false)


func _process(delta: float) -> void:
	if not active or _auth_blocked:
		return
	_poll_timer += delta
	if _poll_timer >= 0.85 and not _poll_in_flight:
		_poll_timer = 0.0
		_start_poll_cycle()


func _auth_headers(use_admin: bool = false, with_json: bool = false) -> PackedStringArray:
	var tok := admin_token if (use_admin and not admin_token.is_empty()) else account_token
	var h := PackedStringArray()
	if not tok.is_empty():
		h.push_back("Authorization: Bearer " + tok)
	if with_json:
		h.push_back("Content-Type: application/json")
	return h


func _start_poll_cycle() -> void:
	if not active or _poll_http == null or _auth_blocked:
		return
	if _poll_in_flight:
		_poll_http.cancel_request()
	_poll_in_flight = true
	_poll_cycle_count += 1
	_poll_stage = 0
	var err := _poll_http.request(server_url + "/ready", PackedStringArray(), HTTPClient.METHOD_GET)
	if err != OK:
		_poll_in_flight = false
		connection_changed.emit(false, "OFFLINE")
		status_message.emit("Cannot reach %s (err %d)" % [server_url, err], true)


func _handle_auth_failed(msg: String) -> void:
	_poll_in_flight = false
	_action_in_flight = false
	_pending_action_kind = ""
	_action_queue.clear()
	_auth_blocked = true
	auth_error_message = msg
	status_message.emit(auth_error_message, true)
	auth_failed.emit(401, auth_error_message)
	_emit_combined_snapshot()


func _has_candidate_id(pid: String) -> bool:
	for c in latest_candidates:
		if c is Dictionary and str((c as Dictionary).get("plan_id", "")) == pid:
			return true
	return false


func _on_poll_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	if not active:
		_poll_in_flight = false
		return
	if result != HTTPRequest.RESULT_SUCCESS:
		_poll_in_flight = false
		connection_changed.emit(false, "OFFLINE")
		status_message.emit("Persistent server unreachable at %s" % server_url, true)
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	var data: Dictionary = parsed if parsed is Dictionary else {}

	if _poll_stage == 0:
		latest_ready = data
		var lc := str(data.get("lifecycle", "UNKNOWN"))
		connection_changed.emit(true, lc)
		if response_code == 503:
			status_message.emit("Server requires outage recovery or resume (%s)" % lc, true)
		# Always fetch /api/v2/universe (Stage 1) even during 503 so principal role, admin flag & live clock update!
		_poll_stage = 1
		var err := _poll_http.request(
			server_url + "/api/v2/universe",
			_auth_headers(false, false),
			HTTPClient.METHOD_GET
		)
		if err != OK:
			_poll_in_flight = false
		return

	if _poll_stage == 1:
		if response_code == 401:
			_handle_auth_failed("Authentication failed (401) — token does not match the running server database. Click RE-SYNC LOCAL TOKENS or check Main Menu.")
			return
		if response_code == 200:
			latest_universe = data
			var prin: Dictionary = data.get("principal", {})
			principal_role = str(prin.get("role", ""))
			principal_name = str(prin.get("display_name", prin.get("account_id", "")))
			auth_error_message = ""
			var srv_cat_hash := str(data.get("catalogue_hash", ""))
			if not srv_cat_hash.is_empty() and srv_cat_hash != catalogue_hash and not (_cat_loading and srv_cat_hash == _cat_loading_hash):
				_begin_catalogue_paging(srv_cat_hash)
		elif response_code >= 400:
			status_message.emit("Universe metadata error (%d)" % response_code, true)
		# Stage 2: fetch scoped ship state
		_poll_stage = 2
		var err := _poll_http.request(
			"%s/api/v2/ships/%s/state" % [server_url, ship_id],
			_auth_headers(false, false),
			HTTPClient.METHOD_GET
		)
		if err != OK:
			_poll_in_flight = false
		return

	if _poll_stage == 2:
		if response_code == 200:
			latest_raw_state = data
			# Auto-fetch trajectory for an executing/holding plan on reconnect, or clear stale trajectories after completion/abort!
			var ap: Variant = data.get("active_plan")
			if ap is Dictionary:
				var ap_d: Dictionary = ap
				var ap_id := str(ap_d.get("plan_id", ""))
				var ap_st := str(ap_d.get("status", "")).to_upper()
				if ap_st in ["COMPLETED", "ABORTED"]:
					if not _traj_plan_id.is_empty() and _traj_plan_id == ap_id and not _has_candidate_id(_traj_plan_id):
						latest_trajectory = []
						_traj_plan_id = ""
				else:
					if _has_candidate_id(ap_id):
						latest_candidates = []
					if not ap_id.is_empty() and ap_id != _traj_plan_id:
						fetch_trajectory(ap_id)
			elif not _traj_plan_id.is_empty() and not _has_candidate_id(_traj_plan_id):
				latest_trajectory = []
				_traj_plan_id = ""
			var orb: Dictionary = data.get("orbital_state", {})
			var dock_st := str(orb.get("docked_station_id", "") if orb.get("docked_station_id") != null else "")
			if not dock_st.is_empty():
				_poll_stage = 3
				var err := _poll_http.request(
					"%s/api/v2/stations/%s/services" % [server_url, dock_st],
					_auth_headers(false, false),
					HTTPClient.METHOD_GET
				)
				if err == OK:
					return
			if not inspected_station_id.is_empty() and inspected_station_id != dock_st and (not station_services_by_id.has(inspected_station_id) or (_poll_cycle_count % 3) == 0):
				fetch_station_services(inspected_station_id)
			if latest_comms.is_empty() or (_poll_cycle_count % 3) == 0:
				fetch_comms(inspected_station_id)
			if latest_cargo.is_empty() or latest_contracts.is_empty() or (_poll_cycle_count % 2) == 0:
				fetch_trade_data(inspected_station_id if not inspected_station_id.is_empty() else dock_st)
			if latest_standing_orders.is_empty() or (_poll_cycle_count % 4) == 0:
				_poll_stage = 4
				var err_so := _poll_http.request(
					"%s/api/v2/ships/%s/standing-orders" % [server_url, ship_id],
					_auth_headers(false, false),
					HTTPClient.METHOD_GET
				)
				if err_so == OK:
					return
			_poll_in_flight = false
			_emit_combined_snapshot()
			return
		elif response_code == 401:
			_handle_auth_failed("Authentication failed (401) — token rejected. Click RE-SYNC LOCAL TOKENS.")
			return
		elif response_code == 404:
			_poll_in_flight = false
			if principal_role == "ADMIN":
				status_message.emit("HOST ADMIN view: Fog-of-War hides crew ships. Clock & recovery active; switch to CAPTAIN to fly %s." % ship_id, false)
			else:
				status_message.emit("Ship '%s' is not visible to this account (404)" % ship_id, true)
			_emit_combined_snapshot()
			return
		_poll_in_flight = false
		status_message.emit("Ship state error (%d): %s" % [response_code, str(data.get("reason", data.get("error", "")))], true)
		_emit_combined_snapshot()
		return

	if _poll_stage == 3:
		if response_code == 200 and data.has("stock"):
			latest_station_stock = data.get("stock", {})
			var svc_sid := str(data.get("station_id", ""))
			if not svc_sid.is_empty():
				station_services_by_id[svc_sid] = data
		if not inspected_station_id.is_empty() and inspected_station_id != str(data.get("station_id", "")) and (not station_services_by_id.has(inspected_station_id) or (_poll_cycle_count % 3) == 0):
			fetch_station_services(inspected_station_id)
		if latest_standing_orders.is_empty() or (_poll_cycle_count % 4) == 0:
			_poll_stage = 4
			var err_so := _poll_http.request(
				"%s/api/v2/ships/%s/standing-orders" % [server_url, ship_id],
				_auth_headers(false, false),
				HTTPClient.METHOD_GET
			)
			if err_so == OK:
				return
		_poll_in_flight = false
		_emit_combined_snapshot()
		return

	if _poll_stage == 4:
		if response_code == 200:
			latest_standing_orders = data
		_poll_in_flight = false
		_emit_combined_snapshot()


func _emit_combined_snapshot() -> void:
	var orb: Dictionary = latest_raw_state.get("orbital_state", {})
	var eng: Dictionary = orb.get("engineering", {})
	var clk: Dictionary = latest_raw_state.get("clock", latest_universe.get("clock", {}))
	var rate_obj: Variant = clk.get("rate", {})
	var rate_num := int((rate_obj as Dictionary).get("num", clk.get("rate_num", 1))) if rate_obj is Dictionary else int(clk.get("rate_num", 1))
	var abs_sum: Dictionary = latest_raw_state.get("absence_summary", {})
	var ap: Variant = latest_raw_state.get("active_plan")
	var sim_ns_str := str(clk.get("sim_time_ns", latest_ready.get("sim_time_ns", "0")))
	var sim_s := float(sim_ns_str) / 1e9
	var prin: Dictionary = latest_universe.get("principal", {})
	var dock_st := str(orb.get("docked_station_id", "") if orb.get("docked_station_id") != null else "")
	var insp_st := inspected_station_id if not inspected_station_id.is_empty() else dock_st
	var insp_svc: Dictionary = station_services_by_id.get(insp_st, {}) if not insp_st.is_empty() else {}
	var cargo_sum: Dictionary = latest_raw_state.get("cargo_summary", {}) if latest_raw_state.get("cargo_summary") is Dictionary else {}

	var snap := {
		"connected": active and not _auth_blocked,
		"auth_error": auth_error_message,
		"account_id": str(prin.get("account_id", "")),
		"principal_role": principal_role,
		"principal_name": principal_name,
		"principal_is_admin": str(principal_role).to_upper() == "ADMIN" or not admin_token.is_empty(),
		"pending_action": _pending_action_kind if _action_in_flight else "",
		"universe_id": str(latest_universe.get("universe_id", "ceres_persistent_01")),
		"server_url": server_url,
		"lifecycle": str(latest_ready.get("lifecycle", latest_raw_state.get("lifecycle", "UNKNOWN"))),
		"ready": bool(latest_ready.get("ready", false)),
		"rate_num": rate_num,
		"paused": bool(clk.get("paused", false)) or rate_num == 0,
		"ship_id": str(latest_raw_state.get("ship_id", ship_id)),
		"ship_visible": not latest_raw_state.is_empty(),
		"frame_id": str(orb.get("frame_id", "BCI:ceres")),
		"fidelity": str(orb.get("fidelity", "DOCKED")),
		"sim_time_s": sim_s,
		"position_m": orb.get("position_m", [700000.0, 0.0, 0.0]),
		"velocity_mps": orb.get("velocity_mps", [0.0, 299.1, 0.0]),
		"main_fuel_kg": float(eng.get("main_fuel_kg", latest_raw_state.get("main_fuel_kg", 0.0))),
		"main_fuel_cap_kg": float(eng.get("main_fuel_cap_kg", 1200.0)),
		"rcs_fuel_kg": float(eng.get("rcs_fuel_kg", latest_raw_state.get("rcs_fuel_kg", 0.0))),
		"temp_k": float(eng.get("temp_k", latest_raw_state.get("drive_temp_k", 300.0))),
		"o2_kg": float(eng.get("o2_kg", 80.0)),
		"hull_integrity": float(eng.get("hull_integrity", 1.0)),
		"docked_station_id": dock_st,
		"docked_berth_id": str(orb.get("docked_berth_id", "") if orb.get("docked_berth_id") != null else ""),
		"station_stock": latest_station_stock,
		"inspected_station_id": insp_st,
		"inspected_station_services": insp_svc,
		"station_services_by_id": station_services_by_id,
		"station_poses": latest_raw_state.get("station_poses", {}),
		"catalogue": {
			"loaded": catalogue_loaded,
			"version": catalogue_version,
			"hash": catalogue_hash,
			"bodies": catalogue_bodies,
			"stations": catalogue_stations,
		},
		"standing_orders": latest_standing_orders,
		"seat_owners": latest_raw_state.get("seat_owners", {}),
		"active_plan": ap if ap is Dictionary else {},
		"candidates": latest_candidates,
		"trajectory_samples": latest_trajectory,
		"comms_summary": latest_raw_state.get("comms_summary", {}),
		"comms": latest_comms,
		"cargo_summary": cargo_sum,
		"cargo": latest_cargo,
		"cargo_mass_kg": float(cargo_sum.get("cargo_mass_kg", latest_cargo.get("cargo_mass_kg", 0.0))),
		"cargo_cap_kg": float(cargo_sum.get("cargo_cap_kg", latest_cargo.get("cargo_cap_kg", 2000.0))),
		"free_hold_kg": float(cargo_sum.get("free_hold_kg", latest_cargo.get("free_hold_kg", 2000.0))),
		"wallet_balance_minor": int(cargo_sum.get("wallet_balance_minor", latest_cargo.get("wallet_balance_minor", 0))),
		"wallet_cr": float(cargo_sum.get("wallet_cr", latest_cargo.get("wallet_cr", 0.0))),
		"contracts": latest_contracts,
		"logistics": latest_logistics,
		"inspected_station_market": market_by_id.get(insp_st, {}),
		"market_by_id": market_by_id,
		"absence_summary": abs_sum,
		"last_preview_hash": last_preview_hash,
	}
	state_updated.emit(snap)


func _enqueue_action(kind: String, url: String, use_admin: bool, method: int, body: String = "", start_status: String = "") -> void:
	if not active or _action_http == null or _auth_blocked:
		return
	var req := {
		"kind": kind,
		"url": url,
		"use_admin": use_admin,
		"method": method,
		"body": body,
		"status": start_status,
	}
	if _action_in_flight:
		if _action_queue.size() < 16:
			_action_queue.push_back(req)
		return
	_dispatch_action_req(req)


func _dispatch_action_req(req: Dictionary) -> void:
	if not active or _action_http == null or _auth_blocked:
		_action_in_flight = false
		_pending_action_kind = ""
		return
	_action_in_flight = true
	_pending_action_kind = str(req.get("kind", ""))
	var st_msg := str(req.get("status", ""))
	if not st_msg.is_empty():
		status_message.emit(st_msg, false)
	var body_str := str(req.get("body", ""))
	var use_adm := bool(req.get("use_admin", false))
	var headers := _auth_headers(use_adm, not body_str.is_empty())
	var err := _action_http.request(
		str(req.get("url", "")),
		headers,
		int(req.get("method", HTTPClient.METHOD_POST)),
		body_str
	)
	if err != OK:
		_action_in_flight = false
		var k := _pending_action_kind
		_pending_action_kind = ""
		status_message.emit("%s failed to send (err %d)" % [k.to_upper(), err], true)
		_drain_action_queue()


func _drain_action_queue() -> void:
	if _action_in_flight or _action_queue.is_empty() or not active or _auth_blocked:
		return
	var nxt: Dictionary = _action_queue.pop_front()
	_dispatch_action_req(nxt)


func default_berth_for_station(station_id: String) -> String:
	var st_val: Variant = catalogue_stations.get(station_id)
	if st_val is Dictionary:
		var ports: Array = Array((st_val as Dictionary).get("ports", []))
		if not ports.is_empty() and ports[0] is Dictionary:
			var bid := str((ports[0] as Dictionary).get("berth_id", ""))
			if not bid.is_empty():
				return bid
	return "berth_alpha"


func compute_plans(dest_station_id: String = "", dest_berth_id: String = "", arrival_mode: String = "DOCK") -> void:
	var target_station := dest_station_id.strip_edges()
	var mode_up := arrival_mode.strip_edges().to_upper()
	if mode_up.is_empty():
		mode_up = "DOCK"
	if target_station.is_empty():
		var orb: Dictionary = latest_raw_state.get("orbital_state", {})
		var dock_st := str(orb.get("docked_station_id", "") if orb.get("docked_station_id") != null else "")
		var frame_parts := str(orb.get("frame_id", "BCI:ceres")).split(":")
		var pbody := frame_parts[1] if frame_parts.size() > 1 else "ceres"
		for sid in catalogue_stations.keys():
			var st: Dictionary = catalogue_stations[sid]
			if str(st.get("parent_body_id", "")) == pbody and str(sid) != dock_st:
				target_station = str(sid)
				break
		if target_station.is_empty():
			target_station = "ceres_high_depot"
	var req_dict := {"arrival_mode": mode_up}
	if target_station.begins_with("BODY:"):
		req_dict["dest_body_id"] = target_station.substr(5)
	else:
		var target_berth := dest_berth_id.strip_edges()
		if target_berth.is_empty():
			target_berth = default_berth_for_station(target_station)
		req_dict["dest_station_id"] = target_station
		req_dict["dest_berth_id"] = target_berth
	var body := JSON.stringify(req_dict)
	_enqueue_action(
		"plans",
		"%s/api/v2/ships/%s/plans" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Solving %s N-body/Lambert routes to %s..." % [mode_up, target_station]
	)


func fetch_comms(target_id: String = "") -> void:
	if not active or _comms_http == null or _auth_blocked or _comms_in_flight:
		return
	var tgt := target_id.strip_edges()
	var url := "%s/api/v2/ships/%s/comms" % [server_url, ship_id]
	if not tgt.is_empty():
		url += "?target_id=" + tgt.uri_encode()
	_comms_in_flight = true
	var err := _comms_http.request(url, _auth_headers(false, false), HTTPClient.METHOD_GET)
	if err != OK:
		_comms_in_flight = false


func send_comms(target_id: String, body_txt: String, kind: String = "HAIL") -> void:
	var tgt := target_id.strip_edges()
	var txt := body_txt.strip_edges()
	if tgt.is_empty() or txt.is_empty():
		status_message.emit("Enter a message and target to transmit.", true)
		return
	var payload := JSON.stringify({"target_id": tgt, "body": txt, "kind": kind.to_upper()})
	_enqueue_action(
		"comms",
		"%s/api/v2/ships/%s/comms" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		payload,
		"Transmitting light-delayed dispatch to %s..." % tgt
	)


func fetch_station_services(station_id: String) -> void:
	var sid := station_id.strip_edges()
	inspected_station_id = sid
	if not active or _svc_http == null or sid.is_empty() or _auth_blocked:
		return
	if _svc_in_flight_sid == sid:
		return
	if _svc_http.get_http_client_status() != HTTPClient.STATUS_DISCONNECTED:
		_svc_http.cancel_request()
	_svc_in_flight_sid = sid
	var err := _svc_http.request(
		"%s/api/v2/stations/%s/services" % [server_url, sid.uri_encode()],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_svc_in_flight_sid = ""


func _begin_catalogue_paging(target_hash: String) -> void:
	if not active or _cat_http == null or _auth_blocked:
		return
	if _cat_http.get_http_client_status() != HTTPClient.STATUS_DISCONNECTED:
		_cat_http.cancel_request()
	_cat_loading = true
	_cat_loading_hash = target_hash
	_cat_pending_page = 0
	_cat_tmp_bodies = {}
	_cat_tmp_stations = {}
	_request_catalogue_page(0)


func _request_catalogue_page(page_idx: int) -> void:
	if not active or _cat_http == null or _auth_blocked:
		_cat_loading = false
		return
	_cat_pending_page = page_idx
	var err := _cat_http.request(
		"%s/api/v2/catalogue/bodies?page=%d" % [server_url, page_idx],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_cat_loading = false


func _on_catalogue_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	if not active:
		_cat_loading = false
		return
	if result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		_cat_loading = false
		if response_code == 401:
			_handle_auth_failed("Authentication failed (401) while paging catalogue.")
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if not (parsed is Dictionary):
		_cat_loading = false
		return
	var data: Dictionary = parsed
	var items: Array = Array(data.get("items", []))
	for it in items:
		if not (it is Dictionary):
			continue
		var d: Dictionary = it
		var kind := str(d.get("item_kind", "")).to_upper()
		if kind == "BODY":
			var bid := str(d.get("body_id", ""))
			if not bid.is_empty():
				_cat_tmp_bodies[bid] = d
		elif kind == "STATION":
			var sid := str(d.get("station_id", ""))
			if not sid.is_empty():
				_cat_tmp_stations[sid] = d
	if bool(data.get("has_more", false)) and _cat_pending_page < 128:
		_request_catalogue_page(_cat_pending_page + 1)
		return
	catalogue_bodies = _cat_tmp_bodies
	catalogue_stations = _cat_tmp_stations
	catalogue_version = str(data.get("version", ""))
	catalogue_hash = str(data.get("catalogue_hash", _cat_loading_hash))
	catalogue_loaded = true
	_cat_loading = false
	if not inspected_station_id.is_empty() and catalogue_stations.has(inspected_station_id):
		fetch_station_services(inspected_station_id)
	_emit_combined_snapshot()


func _on_station_svc_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_svc_in_flight_sid = ""
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if parsed is Dictionary:
		var d: Dictionary = parsed
		var sid := str(d.get("station_id", ""))
		if not sid.is_empty():
			station_services_by_id[sid] = d
			_emit_combined_snapshot()


func fetch_trajectory(plan_id: String, page: int = 0) -> void:
	if not active or _traj_http == null or plan_id.is_empty():
		return
	_selected_plan_id = plan_id
	_traj_plan_id = plan_id
	_traj_pending_page = maxi(0, page)
	if _traj_pending_page == 0:
		_traj_tmp_samples = []
	_traj_http.cancel_request()
	_traj_http.request(
		"%s/api/v2/plans/%s/trajectory?page=%d" % [server_url, plan_id, _traj_pending_page],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)


func approve_plan(plan_id: String, candidate_hash: String) -> void:
	if plan_id.is_empty():
		return
	var body := JSON.stringify({
		"candidate_hash": candidate_hash,
		"allow_offline_execution": true,
		"supersede_existing": true,
	})
	_enqueue_action(
		"approve",
		"%s/api/v2/plans/%s/approve" % [server_url, plan_id],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Approving autonomous transfer plan..."
	)


func plan_action(action: String) -> void:
	if not active or _action_http == null or _auth_blocked:
		return
	var ap: Variant = latest_raw_state.get("active_plan")
	var pid := str((ap as Dictionary).get("plan_id", "")) if ap is Dictionary else ""
	if pid.is_empty():
		pid = _selected_plan_id
	if pid.is_empty():
		status_message.emit("No active or selected plan for %s" % action.to_upper(), true)
		return
	var body := JSON.stringify({"action": action})
	_enqueue_action(
		"action_" + action,
		"%s/api/v2/plans/%s/actions" % [server_url, pid],
		false,
		HTTPClient.METHOD_POST,
		body
	)


func request_service(service: String, amount_kg: float = 150.0) -> void:
	var body := JSON.stringify({"service": service, "amount_kg": amount_kg})
	_enqueue_action(
		"service_" + service,
		"%s/api/v2/ships/%s/services" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		body
	)


func fetch_trade_data(station_id: String = "") -> void:
	if not active or _auth_blocked:
		return
	if _cargo_http != null and not _cargo_in_flight:
		_cargo_in_flight = true
		var ec := _cargo_http.request("%s/api/v2/ships/%s/cargo" % [server_url, ship_id], _auth_headers(false, false), HTTPClient.METHOD_GET)
		if ec != OK:
			_cargo_in_flight = false
	if _contracts_http != null and not _contracts_in_flight:
		_contracts_in_flight = true
		var ek := _contracts_http.request("%s/api/v2/contracts" % [server_url], _auth_headers(false, false), HTTPClient.METHOD_GET)
		if ek != OK:
			_contracts_in_flight = false
	if _logistics_http != null and not _logistics_in_flight:
		_logistics_in_flight = true
		var el := _logistics_http.request("%s/api/v2/logistics/summary" % [server_url], _auth_headers(false, false), HTTPClient.METHOD_GET)
		if el != OK:
			_logistics_in_flight = false
	var sid := station_id.strip_edges()
	if _market_http != null and not sid.is_empty() and _market_in_flight_sid != sid:
		_market_in_flight_sid = sid
		if _market_http.get_http_client_status() != HTTPClient.STATUS_DISCONNECTED:
			_market_http.cancel_request()
		var em := _market_http.request("%s/api/v2/stations/%s/market" % [server_url, sid.uri_encode()], _auth_headers(false, false), HTTPClient.METHOD_GET)
		if em != OK:
			_market_in_flight_sid = ""


func accept_contract(contract_id: String, partial_policy: String = "ALL_OR_NOTHING") -> void:
	var cid := contract_id.strip_edges()
	if cid.is_empty():
		status_message.emit("Select a freight contract first.", true)
		return
	var cmd_id := "godot-ctr-acc-%s-%d" % [cid, Time.get_ticks_usec()]
	var body := JSON.stringify({"ship_id": ship_id, "partial_policy": partial_policy, "command_id": cmd_id})
	_enqueue_action(
		"contract_accept",
		"%s/api/v2/contracts/%s/accept" % [server_url, cid.uri_encode()],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Accepting freight contract %s..." % cid
	)


func cancel_contract(contract_id: String) -> void:
	var cid := contract_id.strip_edges()
	if cid.is_empty():
		return
	var cmd_id := "godot-ctr-can-%s-%d" % [cid, Time.get_ticks_usec()]
	var body := JSON.stringify({"ship_id": ship_id, "command_id": cmd_id})
	_enqueue_action(
		"contract_cancel",
		"%s/api/v2/contracts/%s/cancel" % [server_url, cid.uri_encode()],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Cancelling freight contract %s..." % cid
	)


func trade_action(action: String, extra: Dictionary = {}) -> void:
	var act := action.strip_edges().to_lower()
	if act.is_empty():
		return
	var payload: Dictionary = extra.duplicate(true)
	payload["action"] = act
	if not payload.has("command_id"):
		payload["command_id"] = "godot-trade-%s-%d" % [act, Time.get_ticks_usec()]
	_enqueue_action(
		"trade_" + act,
		"%s/api/v2/ships/%s/trade" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload),
		"Submitting %s..." % act.to_upper()
	)


func update_standing_orders(orders: Dictionary) -> void:
	_enqueue_action(
		"standing_orders",
		"%s/api/v2/ships/%s/standing-orders" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_PUT,
		JSON.stringify(orders)
	)


func toggle_helm_seat(claim: bool) -> void:
	var kind := "claim_helm" if claim else "release_helm"
	var cmd_id := "godot-%s-%d" % [kind, Time.get_ticks_usec()]
	var acct := str((latest_universe.get("principal", {}) as Dictionary).get("account_id", "captain"))
	var body := JSON.stringify({
		"command_id": cmd_id,
		"session": "%s:godot" % acct,
		"command": {"type": "claim" if claim else "release", "seat": "helm"},
	})
	_enqueue_action(
		kind,
		"%s/api/v2/ships/%s/commands" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		body
	)


func set_clock_rate(rate: int) -> void:
	var payload := {"action": "pause"} if rate <= 0 else {"action": "resume", "rate_num": rate, "rate_den": 1}
	_enqueue_action(
		"clock",
		server_url + "/api/v2/admin/clock",
		true,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload)
	)


func preview_recovery(mode: String, duration_s: float = 60.0) -> void:
	var payload := {"mode": mode.to_upper()}
	if mode.to_upper() == "ADVANCE":
		payload["duration_ns"] = int(round(duration_s * 1e9))
	_enqueue_action(
		"rec_preview",
		server_url + "/api/v2/admin/recovery/preview",
		true,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload)
	)


func commit_recovery() -> void:
	if last_preview_hash.is_empty():
		return
	_enqueue_action(
		"rec_commit",
		server_url + "/api/v2/admin/recovery/commit",
		true,
		HTTPClient.METHOD_POST,
		JSON.stringify({"preview_hash": last_preview_hash})
	)


func _on_comms_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_comms_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_comms = parsed
		_emit_combined_snapshot()


func _on_cargo_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_cargo_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_cargo = parsed
		_emit_combined_snapshot()


func _on_contracts_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_contracts_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if parsed is Dictionary and (parsed as Dictionary).has("contracts"):
		latest_contracts = Array((parsed as Dictionary).get("contracts", []))
		_emit_combined_snapshot()


func _on_market_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_market_in_flight_sid = ""
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if parsed is Dictionary:
		var d: Dictionary = parsed
		var sid := str(d.get("station_id", ""))
		if not sid.is_empty():
			market_by_id[sid] = d
			_emit_combined_snapshot()


func _on_logistics_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_logistics_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_logistics = parsed
		_emit_combined_snapshot()


func _on_traj_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	if result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if parsed is Dictionary:
		var d: Dictionary = parsed
		if str(d.get("plan_id", "")) != _traj_plan_id:
			return
		for sp in Array(d.get("samples", [])):
			_traj_tmp_samples.push_back(sp)
		if bool(d.get("has_more", false)):
			var nxt_pg := int(d.get("page", _traj_pending_page)) + 1
			fetch_trajectory(_traj_plan_id, nxt_pg)
			return
		latest_trajectory = _traj_tmp_samples.duplicate()
		_emit_combined_snapshot()


func _on_action_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	var kind := _pending_action_kind
	_action_in_flight = false
	_pending_action_kind = ""
	if not active:
		return
	if result != HTTPRequest.RESULT_SUCCESS:
		status_message.emit("Request failed (network error)", true)
		_drain_action_queue()
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	var data: Dictionary = parsed if parsed is Dictionary else {}
	var ok := response_code >= 200 and response_code < 300

	if response_code == 401:
		_handle_auth_failed("401 Unauthorized — click RE-SYNC LOCAL TOKENS to refresh credentials.")
		return

	if kind == "plans":
		if ok and data.has("candidates"):
			latest_candidates = Array(data.get("candidates", []))
			var pick_id := ""
			for c in latest_candidates:
				if c is Dictionary and str((c as Dictionary).get("profile_name", "")) == "BALANCED":
					pick_id = str((c as Dictionary).get("plan_id", ""))
					break
			if pick_id.is_empty() and not latest_candidates.is_empty():
				pick_id = str((latest_candidates[0] as Dictionary).get("plan_id", ""))
			if not pick_id.is_empty():
				fetch_trajectory(pick_id)
			status_message.emit("Computed %d orbital transfer profiles — pick one & click APPROVE" % latest_candidates.size(), false)
			_emit_combined_snapshot()
		else:
			status_message.emit("Planner error: %s" % str(data.get("reason", data.get("error", response_code))), true)
	elif kind == "approve":
		if ok:
			latest_candidates = []
			status_message.emit("Autonomous transfer APPROVED — ship departing & executing offline!", false)
			_start_poll_cycle()
		else:
			status_message.emit("Approval rejected: %s" % str(data.get("reason", data.get("error", response_code))), true)
	elif kind == "standing_orders":
		if ok:
			var so_val: Variant = data.get("standing_orders", data)
			if so_val is Dictionary:
				latest_standing_orders = so_val
			status_message.emit("Standing orders updated on server.", false)
			_emit_combined_snapshot()
		else:
			status_message.emit("Standing orders failed: %s" % str(data.get("reason", data.get("error", response_code))), true)
	elif kind == "comms":
		if ok:
			var msg_d: Dictionary = data.get("message", {}) if data.get("message") is Dictionary else {}
			status_message.emit("Transmission queued (1-way light delay %.2f s)" % float(msg_d.get("one_way_delay_s", 0.0)), false)
			fetch_comms(inspected_station_id)
		else:
			status_message.emit("Comms failed: %s" % str(data.get("reason", data.get("error", response_code))), true)
			_emit_combined_snapshot()
	elif kind == "rec_preview":
		if ok and data.has("preview_hash"):
			last_preview_hash = str(data.get("preview_hash", ""))
			status_message.emit("Recovery preview ready (%s) — click COMMIT RECOVERY" % last_preview_hash.substr(0, 10), false)
			_emit_combined_snapshot()
		else:
			status_message.emit("Recovery preview failed: %s" % str(data.get("reason", data.get("error", response_code))), true)
	elif kind == "rec_commit":
		if ok:
			last_preview_hash = ""
			status_message.emit("Outage recovery COMMITTED (gen %s) — universe READY!" % str(data.get("generation", "?")), false)
			_start_poll_cycle()
		else:
			status_message.emit("Recovery commit failed: %s" % str(data.get("reason", data.get("error", response_code))), true)
	else:
		if ok:
			if kind == "action_abort" or kind == "action_cut":
				latest_candidates = []
				latest_trajectory = []
				_traj_plan_id = ""
			status_message.emit("%s: OK" % kind.to_upper(), false)
			if kind == "contract_accept" or kind == "contract_cancel" or kind.begins_with("trade_") or kind.begins_with("service_"):
				fetch_trade_data(inspected_station_id)
			_start_poll_cycle()
		else:
			status_message.emit("%s failed: %s" % [kind.to_upper(), str(data.get("reason", data.get("error", response_code)))], true)
	_drain_action_queue()
