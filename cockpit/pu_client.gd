extends Node
## PU-07 Live Godot Persistent Universe Client (REST /api/v2/* over built-in HTTPRequest).
## Connects to an already-running persistent server without owning or killing its lifecycle.

signal state_updated(orbital_snapshot: Dictionary)
signal status_message(msg: String, is_error: bool)
signal connection_changed(online: bool, lifecycle: String)

var server_url := "http://127.0.0.1:8770"
var account_token := ""
var admin_token := ""
var ship_id := "hesper_01"
var active := false

var latest_raw_state: Dictionary = {}
var latest_candidates: Array = []
var latest_trajectory: Array = []
var latest_station_stock: Dictionary = {}
var latest_ready: Dictionary = {}
var last_preview_hash := ""

var _poll_timer := 0.0
var _poll_in_flight := false
var _poll_stage := 0  # 0=/ready, 1=/state, 2=/services
var _poll_http: HTTPRequest
var _action_http: HTTPRequest
var _traj_http: HTTPRequest
var _pending_action_kind := ""
var _selected_plan_id := ""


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
	latest_raw_state = {}
	latest_candidates = []
	latest_trajectory = []
	latest_station_stock = {}
	latest_ready = {}
	last_preview_hash = ""
	_poll_in_flight = false
	_poll_timer = 0.0
	status_message.emit("Connecting to %s (%s)..." % [server_url, ship_id], false)
	_start_poll_cycle()


func disconnect_from_server() -> void:
	active = false
	_poll_in_flight = false
	if _poll_http != null:
		_poll_http.cancel_request()
	if _action_http != null:
		_action_http.cancel_request()
	if _traj_http != null:
		_traj_http.cancel_request()
	connection_changed.emit(false, "DISCONNECTED")


func _process(delta: float) -> void:
	if not active:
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
	if not active or _poll_http == null:
		return
	_poll_in_flight = true
	_poll_stage = 0
	var err := _poll_http.request(server_url + "/ready", PackedStringArray(), HTTPClient.METHOD_GET)
	if err != OK:
		_poll_in_flight = false
		connection_changed.emit(false, "OFFLINE")
		status_message.emit("Cannot reach %s (err %d)" % [server_url, err], true)


func _on_poll_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	if not active:
		_poll_in_flight = false
		return
	if result != HTTPRequest.RESULT_SUCCESS:
		_poll_in_flight = false
		connection_changed.emit(false, "OFFLINE")
		status_message.emit("Persistent server unreachable at %s" % server_url, true)
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	var data: Dictionary = parsed if parsed is Dictionary else {}

	if _poll_stage == 0:
		latest_ready = data
		var lc := str(data.get("lifecycle", "UNKNOWN"))
		connection_changed.emit(true, lc)
		if response_code == 503:
			_poll_in_flight = false
			status_message.emit("Server requires recovery or resume (%s)" % lc, true)
			_emit_combined_snapshot()
			return
		# Stage 1: fetch ship state
		_poll_stage = 1
		var err := _poll_http.request(
			"%s/api/v2/ships/%s/state" % [server_url, ship_id],
			_auth_headers(false, false),
			HTTPClient.METHOD_GET
		)
		if err != OK:
			_poll_in_flight = false
		return

	if _poll_stage == 1:
		if response_code == 200:
			latest_raw_state = data
			var orb: Dictionary = data.get("orbital_state", {})
			var dock_st := str(orb.get("docked_station_id", ""))
			if not dock_st.is_empty():
				_poll_stage = 2
				var err := _poll_http.request(
					"%s/api/v2/stations/%s/services" % [server_url, dock_st],
					_auth_headers(false, false),
					HTTPClient.METHOD_GET
				)
				if err == OK:
					return
			_poll_in_flight = false
			_emit_combined_snapshot()
			return
		elif response_code == 401:
			_poll_in_flight = false
			status_message.emit("Authentication failed (401) — check Account Token", true)
			return
		elif response_code == 404:
			_poll_in_flight = false
			status_message.emit("Ship '%s' not visible to this account (404)" % ship_id, true)
			return
		_poll_in_flight = false
		return

	if _poll_stage == 2:
		if response_code == 200 and data.has("stock"):
			latest_station_stock = data.get("stock", {})
		_poll_in_flight = false
		_emit_combined_snapshot()


func _emit_combined_snapshot() -> void:
	var orb: Dictionary = latest_raw_state.get("orbital_state", {})
	var eng: Dictionary = orb.get("engineering", {})
	var clk: Dictionary = latest_raw_state.get("clock", {})
	var abs_sum: Dictionary = latest_raw_state.get("absence_summary", {})
	var ap: Variant = latest_raw_state.get("active_plan")
	var sim_ns_str := str(clk.get("sim_time_ns", latest_ready.get("sim_time_ns", "0")))
	var sim_s := float(sim_ns_str) / 1e9

	var snap := {
		"connected": active,
		"server_url": server_url,
		"lifecycle": str(latest_ready.get("lifecycle", latest_raw_state.get("lifecycle", "UNKNOWN"))),
		"ready": bool(latest_ready.get("ready", false)),
		"rate_num": int(clk.get("rate_num", 1)),
		"paused": bool(clk.get("paused", false)),
		"ship_id": str(latest_raw_state.get("ship_id", ship_id)),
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
		"docked_station_id": str(orb.get("docked_station_id", "") if orb.get("docked_station_id") != null else ""),
		"station_stock": latest_station_stock,
		"active_plan": ap if ap is Dictionary else {},
		"candidates": latest_candidates,
		"trajectory_samples": latest_trajectory,
		"absence_summary": abs_sum,
		"last_preview_hash": last_preview_hash,
	}
	state_updated.emit(snap)


func compute_plans(dest_station_id: String = "ceres_high_depot") -> void:
	if not active or _action_http == null:
		return
	_action_http.cancel_request()
	_pending_action_kind = "plans"
	var body := JSON.stringify({"dest_station_id": dest_station_id, "dest_berth_id": "berth_alpha"})
	status_message.emit("Solving finite-burn Lambert routes to %s..." % dest_station_id, false)
	_action_http.request(
		"%s/api/v2/ships/%s/plans" % [server_url, ship_id],
		_auth_headers(false, true),
		HTTPClient.METHOD_POST,
		body
	)


func fetch_trajectory(plan_id: String) -> void:
	if not active or _traj_http == null or plan_id.is_empty():
		return
	_selected_plan_id = plan_id
	_traj_http.cancel_request()
	_traj_http.request(
		"%s/api/v2/plans/%s/trajectory?page=0" % [server_url, plan_id],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)


func approve_plan(plan_id: String, candidate_hash: String) -> void:
	if not active or _action_http == null or plan_id.is_empty():
		return
	_action_http.cancel_request()
	_pending_action_kind = "approve"
	var body := JSON.stringify({
		"candidate_hash": candidate_hash,
		"allow_offline_execution": true,
		"supersede_existing": true,
	})
	status_message.emit("Approving autonomous transfer plan...", false)
	_action_http.request(
		"%s/api/v2/plans/%s/approve" % [server_url, plan_id],
		_auth_headers(false, true),
		HTTPClient.METHOD_POST,
		body
	)


func plan_action(action: String) -> void:
	if not active or _action_http == null:
		return
	var ap: Variant = latest_raw_state.get("active_plan")
	var pid := str((ap as Dictionary).get("plan_id", "")) if ap is Dictionary else ""
	if pid.is_empty():
		pid = _selected_plan_id
	if pid.is_empty():
		status_message.emit("No active or selected plan for %s" % action.to_upper(), true)
		return
	_action_http.cancel_request()
	_pending_action_kind = "action_" + action
	var body := JSON.stringify({"action": action})
	_action_http.request(
		"%s/api/v2/plans/%s/actions" % [server_url, pid],
		_auth_headers(false, true),
		HTTPClient.METHOD_POST,
		body
	)


func request_service(service: String, amount_kg: float = 150.0) -> void:
	if not active or _action_http == null:
		return
	_action_http.cancel_request()
	_pending_action_kind = "service_" + service
	var body := JSON.stringify({"service": service, "amount_kg": amount_kg})
	_action_http.request(
		"%s/api/v2/ships/%s/services" % [server_url, ship_id],
		_auth_headers(false, true),
		HTTPClient.METHOD_POST,
		body
	)


func set_clock_rate(rate: int) -> void:
	if not active or _action_http == null:
		return
	_action_http.cancel_request()
	_pending_action_kind = "clock"
	var payload := {"action": "pause"} if rate <= 0 else {"action": "resume", "rate_num": rate, "rate_den": 1}
	_action_http.request(
		server_url + "/api/v2/admin/clock",
		_auth_headers(true, true),
		HTTPClient.METHOD_POST,
		JSON.stringify(payload)
	)


func preview_recovery(mode: String, duration_s: float = 60.0) -> void:
	if not active or _action_http == null:
		return
	_action_http.cancel_request()
	_pending_action_kind = "rec_preview"
	var payload := {"mode": mode.to_upper()}
	if mode.to_upper() == "ADVANCE":
		payload["duration_ns"] = int(round(duration_s * 1e9))
	_action_http.request(
		server_url + "/api/v2/admin/recovery/preview",
		_auth_headers(true, true),
		HTTPClient.METHOD_POST,
		JSON.stringify(payload)
	)


func commit_recovery() -> void:
	if not active or _action_http == null or last_preview_hash.is_empty():
		return
	_action_http.cancel_request()
	_pending_action_kind = "rec_commit"
	_action_http.request(
		server_url + "/api/v2/admin/recovery/commit",
		_auth_headers(true, true),
		HTTPClient.METHOD_POST,
		JSON.stringify({"preview_hash": last_preview_hash})
	)


func _on_traj_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	if result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary:
		latest_trajectory = Array((parsed as Dictionary).get("samples", []))
		_emit_combined_snapshot()


func _on_action_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	if result != HTTPRequest.RESULT_SUCCESS:
		status_message.emit("Request failed (network error)", true)
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	var data: Dictionary = parsed if parsed is Dictionary else {}
	var ok := response_code >= 200 and response_code < 300

	if _pending_action_kind == "plans":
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
			status_message.emit("Computed %d Ceres transfer profiles — pick one & click APPROVE" % latest_candidates.size(), false)
			_emit_combined_snapshot()
		else:
			status_message.emit("Planner error: %s" % str(data.get("reason", data.get("error", response_code))), true)
	elif _pending_action_kind == "approve":
		if ok:
			status_message.emit("Autonomous transfer APPROVED — ship departing & executing offline!", false)
			_start_poll_cycle()
		else:
			status_message.emit("Approval rejected: %s" % str(data.get("reason", data.get("error", response_code))), true)
	elif _pending_action_kind == "rec_preview":
		if ok and data.has("preview_hash"):
			last_preview_hash = str(data.get("preview_hash", ""))
			status_message.emit("Recovery preview ready (%s) — click COMMIT RECOVERY" % last_preview_hash.substr(0, 10), false)
			_emit_combined_snapshot()
		else:
			status_message.emit("Recovery preview failed: %s" % str(data.get("reason", data.get("error", response_code))), true)
	elif _pending_action_kind == "rec_commit":
		if ok:
			last_preview_hash = ""
			status_message.emit("Outage recovery COMMITTED (gen %s) — universe READY!" % str(data.get("generation", "?")), false)
			_start_poll_cycle()
		else:
			status_message.emit("Recovery commit failed: %s" % str(data.get("reason", data.get("error", response_code))), true)
	else:
		if ok:
			status_message.emit("%s: OK" % _pending_action_kind.to_upper(), false)
			_start_poll_cycle()
		else:
			status_message.emit("%s failed: %s" % [_pending_action_kind.to_upper(), str(data.get("reason", data.get("error", response_code)))], true)
