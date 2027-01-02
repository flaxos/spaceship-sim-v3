extends Node
## PU-07/PU-14 Live Godot Persistent Universe Client:
## Hybrid RFC-6455 WebSocket (/ws/v2/stream) + REST (/api/v2/*) bridge & orbital client.
## Connects to an already-running persistent server without owning or killing its lifecycle.

signal state_updated(orbital_snapshot: Dictionary)
signal flight_snapshot_updated(flight_snapshot: Dictionary)
signal command_acknowledged(cmd_type: String, result: Dictionary)
signal status_message(msg: String, is_error: bool)
signal connection_changed(online: bool, lifecycle: String)
signal auth_failed(code: int, message: String)
signal ships_updated(ships: Array)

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
var latest_standing_contracts: Array = []
var latest_bounties: Array = []
var latest_drydock: Dictionary = {}
var latest_squadron: Dictionary = {}
var latest_mining: Dictionary = {}
var latest_hangar: Dictionary = {}
var latest_career: Dictionary = {}
var latest_charter: Dictionary = {}
var latest_ambient_events: Dictionary = {}
var latest_crises: Dictionary = {}
var latest_sol_markets: Dictionary = {}
var latest_grants: Dictionary = {}
var latest_logistics: Dictionary = {}
var latest_story_arcs: Dictionary = {}
var latest_career_opener: Dictionary = {}
var latest_atmosphere: Dictionary = {}
var latest_crew_ops: Dictionary = {}
var latest_crew_pool: Dictionary = {}
var latest_companies: Array = []
var latest_passengers: Dictionary = {}
var latest_fleet_ops: Dictionary = {}
var market_by_id: Dictionary = {}
var latest_station_stock: Dictionary = {}
var station_services_by_id: Dictionary = {}
var latest_standing_orders: Dictionary = {}
var latest_ready: Dictionary = {}
var available_ships: Array = []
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
var _standing_http: HTTPRequest
var _bounties_http: HTTPRequest
var _drydock_http: HTTPRequest
var _squadron_http: HTTPRequest
var _mining_http: HTTPRequest
var _hangar_http: HTTPRequest
var _career_http: HTTPRequest
var _charter_http: HTTPRequest
var _events_http: HTTPRequest
var _crises_http: HTTPRequest
var _sol_markets_http: HTTPRequest
var _grants_http: HTTPRequest
var _story_arcs_http: HTTPRequest
var _career_opener_http: HTTPRequest
var _atmosphere_http: HTTPRequest
var _crew_ops_http: HTTPRequest
var _crew_pool_http: HTTPRequest
var _companies_http: HTTPRequest
var _passengers_http: HTTPRequest
var _fleet_ops_http: HTTPRequest
var _market_http: HTTPRequest
var _logistics_http: HTTPRequest
var _ships_http: HTTPRequest
var _ships_in_flight := false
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
var _standing_in_flight := false
var _bounties_in_flight := false
var _drydock_in_flight := false
var _squadron_in_flight := false
var _mining_in_flight := false
var _hangar_in_flight := false
var _career_in_flight := false
var _charter_in_flight := false
var _events_in_flight := false
var _crises_in_flight := false
var _sol_markets_in_flight := false
var _grants_in_flight := false
var _story_arcs_in_flight := false
var _career_opener_in_flight := false
var _atmosphere_in_flight := false
var _crew_ops_in_flight := false
var _crew_pool_in_flight_sid := ""
var _companies_in_flight := false
var _passengers_in_flight := false
var _fleet_ops_in_flight := false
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

# PU-14: Real-time WebSocket stream + dedicated low-latency manual control HTTP fallback
var _ws: WebSocketPeer = null
var _ws_stage := 0  # 0=OFF, 1=CONNECTING, 2=WAIT_HELLO, 3=WAIT_AUTH, 4=SUBSCRIBED
var _ws_poll_timer := 0.0
var _ws_reconnect_timer := 0.0
var _bridge_active := false
var use_mobile_sessions := false
var _session_tag := "godot"
var _last_telemetry_us := 0
var _last_flight_rev := 0
var _ctrl_http: HTTPRequest
var _ctrl_in_flight := false
var _ctrl_kind := ""
var _ctrl_queue: Array[Dictionary] = []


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

	_standing_http = HTTPRequest.new()
	_standing_http.timeout = 5.0
	_standing_http.request_completed.connect(_on_standing_contracts_completed)
	add_child(_standing_http)

	_bounties_http = HTTPRequest.new()
	_bounties_http.timeout = 5.0
	_bounties_http.request_completed.connect(_on_bounties_completed)
	add_child(_bounties_http)

	_drydock_http = HTTPRequest.new()
	_drydock_http.timeout = 5.0
	_drydock_http.request_completed.connect(_on_drydock_completed)
	add_child(_drydock_http)

	_squadron_http = HTTPRequest.new()
	_squadron_http.timeout = 5.0
	_squadron_http.request_completed.connect(_on_squadron_completed)
	add_child(_squadron_http)

	_mining_http = HTTPRequest.new()
	_mining_http.timeout = 5.0
	_mining_http.request_completed.connect(_on_mining_completed)
	add_child(_mining_http)

	_hangar_http = HTTPRequest.new()
	_hangar_http.timeout = 5.0
	_hangar_http.request_completed.connect(_on_hangar_completed)
	add_child(_hangar_http)

	_career_http = HTTPRequest.new()
	_career_http.timeout = 5.0
	_career_http.request_completed.connect(_on_career_completed)
	add_child(_career_http)

	_charter_http = HTTPRequest.new()
	_charter_http.timeout = 5.0
	_charter_http.request_completed.connect(_on_charter_completed)
	add_child(_charter_http)

	_events_http = HTTPRequest.new()
	_events_http.timeout = 5.0
	_events_http.request_completed.connect(_on_events_completed)
	add_child(_events_http)

	_crises_http = HTTPRequest.new()
	_crises_http.timeout = 5.0
	_crises_http.request_completed.connect(_on_crises_completed)
	add_child(_crises_http)

	_sol_markets_http = HTTPRequest.new()
	_sol_markets_http.timeout = 5.0
	_sol_markets_http.request_completed.connect(_on_sol_markets_completed)
	add_child(_sol_markets_http)

	_grants_http = HTTPRequest.new()
	_grants_http.timeout = 5.0
	_grants_http.request_completed.connect(_on_grants_completed)
	add_child(_grants_http)

	_story_arcs_http = HTTPRequest.new()
	_story_arcs_http.timeout = 5.0
	_story_arcs_http.request_completed.connect(_on_story_arcs_completed)
	add_child(_story_arcs_http)

	_career_opener_http = HTTPRequest.new()
	_career_opener_http.timeout = 5.0
	_career_opener_http.request_completed.connect(_on_career_opener_completed)
	add_child(_career_opener_http)

	_atmosphere_http = HTTPRequest.new()
	_atmosphere_http.timeout = 5.0
	_atmosphere_http.request_completed.connect(_on_atmosphere_completed)
	add_child(_atmosphere_http)

	_crew_ops_http = HTTPRequest.new()
	_crew_ops_http.timeout = 5.0
	_crew_ops_http.request_completed.connect(_on_crew_ops_completed)
	add_child(_crew_ops_http)

	_crew_pool_http = HTTPRequest.new()
	_crew_pool_http.timeout = 5.0
	_crew_pool_http.request_completed.connect(_on_crew_pool_completed)
	add_child(_crew_pool_http)

	_companies_http = HTTPRequest.new()
	_companies_http.timeout = 5.0
	_companies_http.request_completed.connect(_on_companies_completed)
	add_child(_companies_http)

	_passengers_http = HTTPRequest.new()
	_passengers_http.timeout = 5.0
	_passengers_http.request_completed.connect(_on_passengers_completed)
	add_child(_passengers_http)

	_fleet_ops_http = HTTPRequest.new()
	_fleet_ops_http.timeout = 5.0
	_fleet_ops_http.request_completed.connect(_on_fleet_ops_completed)
	add_child(_fleet_ops_http)

	_market_http = HTTPRequest.new()
	_market_http.timeout = 5.0
	_market_http.request_completed.connect(_on_market_completed)
	add_child(_market_http)

	_logistics_http = HTTPRequest.new()
	_logistics_http.timeout = 5.0
	_logistics_http.request_completed.connect(_on_logistics_completed)
	add_child(_logistics_http)

	_ctrl_http = HTTPRequest.new()
	_ctrl_http.timeout = 3.0
	_ctrl_http.request_completed.connect(_on_ctrl_completed)
	add_child(_ctrl_http)

	_ships_http = HTTPRequest.new()
	_ships_http.timeout = 4.0
	_ships_http.request_completed.connect(_on_ships_completed)
	add_child(_ships_http)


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
	latest_story_arcs = {}
	latest_career_opener = {}
	latest_crew_ops = {}
	latest_crew_pool = {}
	latest_companies = []
	latest_passengers = {}
	latest_fleet_ops = {}
	latest_cargo = {}
	_clear_mining()
	latest_contracts = []
	latest_standing_contracts = []
	market_by_id = {}
	latest_station_stock = {}
	station_services_by_id = {}
	latest_standing_orders = {}
	latest_ready = {}
	available_ships = []
	_ships_in_flight = false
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
	_standing_in_flight = false
	_market_in_flight_sid = ""
	_poll_in_flight = false
	_poll_cycle_count = 0
	_poll_timer = 0.0
	_last_telemetry_us = 0
	_last_flight_rev = 0
	_ctrl_in_flight = false
	_ctrl_kind = ""
	_ctrl_queue.clear()
	_close_ws()
	if _cargo_http != null:
		_cargo_http.cancel_request()
	if _contracts_http != null:
		_contracts_http.cancel_request()
	_cargo_in_flight = false
	_contracts_in_flight = false
	if _action_http != null:
		_action_http.cancel_request()
	if _ctrl_http != null:
		_ctrl_http.cancel_request()
	if _traj_http != null:
		_traj_http.cancel_request()
	if _cat_http != null:
		_cat_http.cancel_request()
	if _svc_http != null:
		_svc_http.cancel_request()
	if _standing_http != null:
		_standing_http.cancel_request()
	_standing_in_flight = false
	if _bounties_http != null:
		_bounties_http.cancel_request()
	_bounties_in_flight = false
	if _drydock_http != null:
		_drydock_http.cancel_request()
	_drydock_in_flight = false
	if _ships_http != null:
		_ships_http.cancel_request()
	if _story_arcs_http != null:
		_story_arcs_http.cancel_request()
	_story_arcs_in_flight = false
	if _career_opener_http != null:
		_career_opener_http.cancel_request()
	_career_opener_in_flight = false
	if _crew_ops_http != null:
		_crew_ops_http.cancel_request()
	_crew_ops_in_flight = false
	if _crew_pool_http != null:
		_crew_pool_http.cancel_request()
	_crew_pool_in_flight_sid = ""
	if _companies_http != null:
		_companies_http.cancel_request()
	_companies_in_flight = false
	if _passengers_http != null:
		_passengers_http.cancel_request()
	_passengers_in_flight = false
	if _fleet_ops_http != null:
		_fleet_ops_http.cancel_request()
	_fleet_ops_in_flight = false
	for req_node in [_poll_http, _comms_http, _squadron_http, _mining_http, _hangar_http, _career_http, _charter_http, _events_http, _crises_http, _sol_markets_http, _grants_http, _atmosphere_http, _market_http, _logistics_http]:
		if req_node != null:
			(req_node as HTTPRequest).cancel_request()
	_comms_in_flight = false
	_squadron_in_flight = false
	_mining_in_flight = false
	_hangar_in_flight = false
	_career_in_flight = false
	_charter_in_flight = false
	_events_in_flight = false
	_crises_in_flight = false
	_sol_markets_in_flight = false
	_grants_in_flight = false
	_atmosphere_in_flight = false
	_market_in_flight_sid = ""
	_logistics_in_flight = false
	status_message.emit("Connecting to %s (%s)..." % [server_url, ship_id], false)
	_open_ws()
	_start_poll_cycle()
	fetch_available_ships()


func switch_ship(new_ship_id: String) -> void:
	var target := new_ship_id.strip_edges()
	if target.is_empty() or target == ship_id or not active:
		return
	ship_id = target
	latest_raw_state = {}
	_clear_mining()
	latest_candidates = []
	latest_trajectory = []
	latest_cargo = {}
	latest_standing_orders = {}
	latest_story_arcs = {}
	_story_arcs_in_flight = false
	if _story_arcs_http != null:
		_story_arcs_http.cancel_request()
	latest_career_opener = {}
	_career_opener_in_flight = false
	if _career_opener_http != null:
		_career_opener_http.cancel_request()
	latest_atmosphere = {}
	_atmosphere_in_flight = false
	if _atmosphere_http != null:
		_atmosphere_http.cancel_request()
	_selected_plan_id = ""
	_traj_plan_id = ""
	_last_flight_rev = 0
	_poll_in_flight = false
	if _poll_http != null:
		_poll_http.cancel_request()
	_close_ws()
	status_message.emit("Switching active ship to %s..." % ship_id, false)
	_open_ws()
	_start_poll_cycle()
	fetch_available_ships()


func fetch_available_ships() -> void:
	if not active or _auth_blocked or _ships_http == null or _ships_in_flight:
		return
	_ships_in_flight = true
	var err := _ships_http.request(
		"%s/api/v2/ships" % server_url,
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_ships_in_flight = false


func _on_ships_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_ships_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if not (parsed is Dictionary):
		return
	var rows: Variant = (parsed as Dictionary).get("ships", [])
	if rows is Array:
		available_ships = rows as Array
		ships_updated.emit(available_ships)
		_emit_combined_snapshot()


func _auth_hint_text() -> String:
	if OS.has_feature("mobile") or use_mobile_sessions:
		return "Open Connect to check or re-enter your token."
	return "Click RE-SYNC LOCAL TOKENS."


func reconnect_stream() -> void:
	if not active:
		return
	_auth_blocked = false
	auth_error_message = ""
	_close_ws()
	_poll_in_flight = false
	if _poll_http != null:
		_poll_http.cancel_request()
	status_message.emit("Reconnecting stream to %s (%s)..." % [server_url, ship_id], false)
	_open_ws()
	_start_poll_cycle()
	fetch_available_ships()


func _current_ship_roles() -> Array[String]:
	var roles: Array[String] = []
	for sv in available_ships:
		if sv is Dictionary and str((sv as Dictionary).get("ship_id", "")) == ship_id:
			for rv in Array((sv as Dictionary).get("roles", [])):
				roles.push_back(str(rv).to_upper())
			break
	if roles.is_empty():
		var pr := str(principal_role).strip_edges().to_upper()
		if not pr.is_empty():
			roles.push_back(pr)
	return roles


func _current_ship_permissions() -> Dictionary:
	var roles := _current_ship_roles()
	var known := not roles.is_empty()
	var can_cmd := true
	var ship_entry_found := false
	for sv in available_ships:
		if sv is Dictionary and str((sv as Dictionary).get("ship_id", "")) == ship_id:
			ship_entry_found = true
			if (sv as Dictionary).has("controllable"):
				can_cmd = bool((sv as Dictionary).get("controllable", true))
			break
	if not ship_entry_found and known:
		can_cmd = false
		for r in roles:
			if r in ["CAPTAIN", "HELM", "NAVIGATION", "ENGINEERING", "OPS", "TACTICAL", "LOGISTICS"]:
				can_cmd = true
				break
	if str(principal_role).strip_edges().to_upper() == "OBSERVER" and not ship_entry_found:
		can_cmd = false
	var can_helm := can_cmd
	var can_trade := can_cmd
	if known and can_cmd:
		can_helm = false
		can_trade = false
		for r in roles:
			if r in ["CAPTAIN", "HELM", "NAVIGATION"]:
				can_helm = true
			if r in ["CAPTAIN", "LOGISTICS", "OPS", "ENGINEERING"]:
				can_trade = true
		if "ADMIN" in roles and roles.size() == 1:
			can_helm = true
			can_trade = true
	return {
		"roles": roles,
		"can_command_ship": can_cmd,
		"can_helm_ship": can_helm,
		"can_trade_ship": can_trade,
	}


func disconnect_from_server() -> void:
	active = false
	_clear_mining()
	_bridge_active = false
	_poll_in_flight = false
	_action_in_flight = false
	_pending_action_kind = ""
	_action_queue.clear()
	_ctrl_in_flight = false
	_ctrl_kind = ""
	_ctrl_queue.clear()
	_auth_blocked = false
	_close_ws()
	if _poll_http != null:
		_poll_http.cancel_request()
	if _cargo_http != null:
		_cargo_http.cancel_request()
	if _contracts_http != null:
		_contracts_http.cancel_request()
	_cargo_in_flight = false
	_contracts_in_flight = false
	if _action_http != null:
		_action_http.cancel_request()
	if _ctrl_http != null:
		_ctrl_http.cancel_request()
	if _traj_http != null:
		_traj_http.cancel_request()
	if _cat_http != null:
		_cat_http.cancel_request()
	if _svc_http != null:
		_svc_http.cancel_request()
	if _standing_http != null:
		_standing_http.cancel_request()
	_standing_in_flight = false
	if _bounties_http != null:
		_bounties_http.cancel_request()
	_bounties_in_flight = false
	if _drydock_http != null:
		_drydock_http.cancel_request()
	_drydock_in_flight = false
	if _story_arcs_http != null:
		_story_arcs_http.cancel_request()
	_story_arcs_in_flight = false
	if _career_opener_http != null:
		_career_opener_http.cancel_request()
	_career_opener_in_flight = false
	if _crew_ops_http != null:
		_crew_ops_http.cancel_request()
	_crew_ops_in_flight = false
	if _crew_pool_http != null:
		_crew_pool_http.cancel_request()
	_crew_pool_in_flight_sid = ""
	if _companies_http != null:
		_companies_http.cancel_request()
	_companies_in_flight = false
	if _passengers_http != null:
		_passengers_http.cancel_request()
	_passengers_in_flight = false
	if _fleet_ops_http != null:
		_fleet_ops_http.cancel_request()
	_fleet_ops_in_flight = false
	_cat_loading = false
	_svc_in_flight_sid = ""
	connection_changed.emit(false, "DISCONNECTED")


func resync_local_tokens() -> bool:
	if OS.has_feature("mobile"):
		status_message.emit("Enter your ZeroTier server URL and token (local token scan unavailable on mobile).", false)
		return false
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
	_poll_ws(delta)
	_poll_timer += delta
	var rest_interval := 1.25 if is_ws_subscribed() else (0.20 if _bridge_active else 0.85)
	if _poll_timer >= rest_interval and not _poll_in_flight:
		_poll_timer = 0.0
		_start_poll_cycle()


func _ws_url() -> String:
	var base := server_url
	if base.begins_with("https://"):
		return "wss://" + base.substr(8) + "/ws/v2/stream"
	if base.begins_with("http://"):
		return "ws://" + base.substr(7) + "/ws/v2/stream"
	return "ws://" + base + "/ws/v2/stream"


func _open_ws() -> void:
	_close_ws()
	if not active or _auth_blocked or account_token.is_empty():
		return
	var peer := WebSocketPeer.new()
	peer.inbound_buffer_size = 65536
	peer.outbound_buffer_size = 32768
	var err := peer.connect_to_url(_ws_url())
	if err != OK:
		return
	if use_mobile_sessions:
		# A new transport must not inherit the previous connection's Helm claim.
		_session_tag = "mobile-%d-%d" % [OS.get_process_id(), Time.get_ticks_usec()]
	_ws = peer
	_ws_stage = 1
	_ws_poll_timer = 0.0
	_ws_reconnect_timer = 0.0


func _close_ws() -> void:
	if _ws != null:
		var st := _ws.get_ready_state()
		if st == WebSocketPeer.STATE_OPEN or st == WebSocketPeer.STATE_CONNECTING:
			_ws.close(1000, "client_disconnect")
		_ws = null
	_ws_stage = 0
	_ws_poll_timer = 0.0


func is_ws_subscribed() -> bool:
	return _ws != null and _ws_stage == 4 and _ws.get_ready_state() == WebSocketPeer.STATE_OPEN


func set_bridge_active(enabled: bool) -> void:
	_bridge_active = enabled
	if enabled and is_ws_subscribed():
		_ws_poll_timer = 0.0
		_ws.send_text(JSON.stringify({"type": "poll"}))


func session_id() -> String:
	var acct := str((latest_universe.get("principal", {}) as Dictionary).get("account_id", ""))
	if acct.is_empty():
		var dot_i := account_token.find(".")
		if dot_i > 0:
			acct = account_token.substr(0, dot_i)
	if acct.is_empty():
		acct = "captain"
	return "%s:%s" % [acct, _session_tag]


func is_helm_holder() -> bool:
	if latest_raw_state.is_empty():
		return false
	var owners: Variant = latest_raw_state.get("seat_owners", {})
	if not (owners is Dictionary):
		return false
	return str((owners as Dictionary).get("helm", "")) == session_id()


func is_armed() -> bool:
	return bool(latest_raw_state.get("armed", false))


func is_online_fresh() -> bool:
	if not active or _auth_blocked or latest_raw_state.is_empty() or _last_telemetry_us <= 0:
		return false
	var max_age_us := 700_000 if is_ws_subscribed() else 2_500_000
	return (Time.get_ticks_usec() - _last_telemetry_us) < max_age_us


func _poll_ws(delta: float) -> void:
	if _ws == null:
		if not account_token.is_empty():
			_ws_reconnect_timer += delta
			if _ws_reconnect_timer >= 2.0:
				_ws_reconnect_timer = 0.0
				_open_ws()
		return
	_ws.poll()
	var st := _ws.get_ready_state()
	if st == WebSocketPeer.STATE_CLOSED:
		_ws = null
		_ws_stage = 0
		_ws_reconnect_timer = 0.0
		return
	if st != WebSocketPeer.STATE_OPEN:
		return
	if _ws_stage == 1:
		_ws_stage = 2
	var received_state := false
	while _ws != null and _ws.get_available_packet_count() > 0:
		var pkt := _ws.get_packet()
		var txt := pkt.get_string_from_utf8()
		if txt.is_empty():
			continue
		var parsed: Variant = JSON.parse_string(txt)
		if not (parsed is Dictionary):
			continue
		var msg: Dictionary = parsed
		var mtype := str(msg.get("type", "")).to_lower()
		if mtype == "hello":
			_ws.send_text(JSON.stringify({"type": "auth", "token": account_token}))
			_ws_stage = 3
		elif mtype == "auth_ok":
			_ws.send_text(JSON.stringify({"type": "subscribe", "ship_id": ship_id}))
			_ws_stage = 4
			_ws_poll_timer = 0.0
		elif mtype in ["auth_error", "session_revoked"]:
			_close_ws()
			_handle_auth_failed("WebSocket authentication failed (%s) — %s" % [str(msg.get("reason", mtype)), _auth_hint_text()])
			return
		elif mtype in ["subscribe_error", "subscription_revoked"]:
			_close_ws()
			return
		elif mtype == "keyframe":
			var st_val: Variant = msg.get("state")
			if st_val is Dictionary:
				latest_raw_state = (st_val as Dictionary).duplicate(true)
				_last_telemetry_us = Time.get_ticks_usec()
				received_state = true
		elif mtype == "delta":
			var ch_val: Variant = msg.get("changes")
			if ch_val is Dictionary:
				for k in (ch_val as Dictionary).keys():
					latest_raw_state[k] = (ch_val as Dictionary)[k]
			var rem_val: Variant = msg.get("removals")
			if rem_val is Array:
				for rk in (rem_val as Array):
					latest_raw_state.erase(rk)
			_last_telemetry_us = Time.get_ticks_usec()
			received_state = true
		elif mtype == "pong":
			_last_telemetry_us = Time.get_ticks_usec()
		elif mtype == "command_ack":
			_last_telemetry_us = Time.get_ticks_usec()
			var ctype := str(msg.get("command_type", ""))
			var res_v: Variant = msg.get("result")
			var res_d: Dictionary = res_v if res_v is Dictionary else {}
			var ok_ack := str(res_d.get("status", "")) == "accepted"
			if ok_ack:
				_apply_optimistic_command_ack(ctype, res_d)
			command_acknowledged.emit(ctype, res_d)
			if ctype != "input":
				if ok_ack:
					status_message.emit("%s: %s" % [ctype.to_upper(), str(res_d.get("reason", "OK"))], false)
				else:
					status_message.emit("%s denied: %s" % [ctype.to_upper(), str(res_d.get("reason", "rejected"))], true)
	if received_state:
		_emit_combined_snapshot()
	if _ws != null and _ws_stage == 4 and _ws.get_ready_state() == WebSocketPeer.STATE_OPEN:
		_ws_poll_timer += delta
		var interval := 0.05 if _bridge_active else 0.25
		if _ws_poll_timer >= interval:
			_ws_poll_timer = 0.0
			_ws.send_text(JSON.stringify({"type": "poll"}))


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
	_ctrl_in_flight = false
	_ctrl_kind = ""
	_ctrl_queue.clear()
	_close_ws()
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
			_handle_auth_failed("Authentication failed (401) — token does not match the running server database. %s" % _auth_hint_text())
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
			var incoming_rev := int(data.get("entity_revision", 0))
			var cur_rev := int(latest_raw_state.get("entity_revision", -1))
			if not is_ws_subscribed() or latest_raw_state.is_empty() or incoming_rev >= cur_rev:
				latest_raw_state = data
				_last_telemetry_us = Time.get_ticks_usec()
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
			if latest_cargo.is_empty() or latest_contracts.is_empty() or (_poll_cycle_count % 2) == 0:
				fetch_trade_data(inspected_station_id if not inspected_station_id.is_empty() else dock_st)
			if latest_career_opener.is_empty() or (_poll_cycle_count % 5) == 0:
				fetch_career_opener()
			if latest_crew_ops.is_empty() or (_poll_cycle_count % 3) == 0:
				fetch_crew_ops()
			if not dock_st.is_empty() and (latest_crew_pool.is_empty() or str(latest_crew_pool.get("station_id", "")) != dock_st or (_poll_cycle_count % 4) == 0):
				fetch_crew_pool(dock_st)
			if latest_companies.is_empty() or (_poll_cycle_count % 4) == 0:
				fetch_companies()
			if latest_passengers.is_empty() or (_poll_cycle_count % 3) == 0:
				fetch_passengers()
			if latest_fleet_ops.is_empty() or (_poll_cycle_count % 3) == 0:
				fetch_fleet_ops()
			if latest_crises.is_empty() or (_poll_cycle_count % 6) == 0:
				fetch_crises()
			if latest_story_arcs.is_empty() or (_poll_cycle_count % 5) == 0:
				fetch_story_arcs()
			if latest_comms.is_empty() or (_poll_cycle_count % 3) == 0:
				fetch_comms(inspected_station_id)
			if available_ships.is_empty() or (_poll_cycle_count % 6) == 0:
				fetch_available_ships()
			if latest_squadron.is_empty() or (_poll_cycle_count % 4) == 0:
				fetch_squadron()
			if latest_hangar.is_empty() or (_poll_cycle_count % 4) == 0:
				fetch_hangar()
			if latest_career.is_empty() or (_poll_cycle_count % 5) == 0:
				fetch_career()
			if latest_charter.is_empty() or (_poll_cycle_count % 4) == 0:
				fetch_charter()
			if latest_ambient_events.is_empty() or (_poll_cycle_count % 6) == 0:
				fetch_ambient_events()
			if latest_sol_markets.is_empty() or (_poll_cycle_count % 8) == 0:
				fetch_sol_markets()
			if latest_grants.is_empty() or (_poll_cycle_count % 6) == 0:
				fetch_ship_grants()
			if latest_atmosphere.is_empty() or (_poll_cycle_count % 4) == 0:
				fetch_atmosphere()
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
			_handle_auth_failed("Authentication failed (401) — token rejected. %s" % _auth_hint_text())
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


static func build_outdated_server_warning(universe_doc: Dictionary) -> String:
	if universe_doc.is_empty():
		return ""
	var caps_v: Variant = universe_doc.get("server_capabilities")
	if not (caps_v is Dictionary):
		return "Older PU server detected — restart your local universe server (Ctrl+C -> make universe-serve) to enable Longburn drive refit, 16x/64x/256x clock speeds, and multi-ship spawn."
	var caps: Dictionary = caps_v
	var rates: Array = Array(caps.get("allowed_rates", []))
	var has_fast := false
	for rv in rates:
		if int(rv) >= 64:
			has_fast = true
			break
	if not bool(caps.get("refit_drive", false)) or not bool(caps.get("epstein_torch", false)) or not has_fast:
		return "Older PU server detected — restart your local universe server (Ctrl+C -> make universe-serve) to enable Longburn drive refit, 16x/64x/256x clock speeds, and multi-ship spawn."
	return ""


static func format_action_error(kind: String, response_code: int, data: Dictionary) -> String:
	var raw_reason := str(data.get("reason", data.get("error", response_code)))
	var low := raw_reason.to_lower()
	if kind == "service_refit_drive":
		if low.contains("unsupported_service"):
			return "Drive refit failed (unsupported_service) — your running PU server is from an older build. Restart it (Ctrl+C -> make universe-serve) to enable drydock refit."
		if low == "ship_must_be_docked":
			return "Drive refit denied: dock at a station berth first."
		if low == "insufficient_credits":
			return "Drive refit denied: need 250 Cr in account wallet."
		return "Drive refit failed: %s" % raw_reason
	if kind == "clock":
		if low == "rate_not_qualified":
			return "Clock rate rejected (rate_not_qualified) — your running PU server predates 16x/64x/256x. Restart the PU server (Ctrl+C -> make universe-serve)."
		if low == "unsafe_rate_manual_or_hazard_active":
			return "Clock speed >4x blocked while manual helm is armed or a proximity hazard is active — disarm helm (Space / Cut thrust) first."
		if response_code == 403 or low == "admin_required":
			return "Shared clock control requires an Admin token — re-sync local tokens or sign in with Admin credentials."
		return "Clock update failed: %s" % raw_reason
	if kind == "advance_milestone":
		if response_code == 404:
			return "Milestone skip unavailable (404) — restart your PU server to enable PU-19+ skip-to-flip."
		if response_code == 409:
			return "Cannot skip: another player has manual helm armed (409)."
		return "Advance failed: %s" % raw_reason
	if kind.begins_with("service_"):
		if low == "ship_must_be_docked":
			return "%s denied: dock at a station berth first." % _humanize_id(kind)
		if low == "insufficient_station_stock":
			return "%s denied: docked station stock exhausted." % _humanize_id(kind)
	return "%s failed: %s" % [_humanize_id(kind), raw_reason]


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
	var perms: Dictionary = _current_ship_permissions()
	var bv_raw: Dictionary = latest_raw_state.get("bridge_view", {}) if latest_raw_state.get("bridge_view") is Dictionary else {}
	var comms_deck_live: Dictionary = _pick_comms_deck(bv_raw)

	var snap := {
		"connected": active and not _auth_blocked,
		"auth_error": auth_error_message,
		"account_id": str(prin.get("account_id", "")),
		"principal_role": principal_role,
		"principal_name": principal_name,
		"principal_is_admin": str(principal_role).to_upper() == "ADMIN" or not admin_token.is_empty(),
		"ship_roles": perms.get("roles", []),
		"can_command_ship": bool(perms.get("can_command_ship", true)),
		"can_helm_ship": bool(perms.get("can_helm_ship", true)),
		"can_trade_ship": bool(perms.get("can_trade_ship", true)),
		"comms_deck": comms_deck_live,
		"pending_action": _pending_action_kind if _action_in_flight else "",
		"universe_id": str(latest_universe.get("universe_id", "ceres_persistent_01")),
		"server_url": server_url,
		"lifecycle": str(latest_ready.get("lifecycle", latest_raw_state.get("lifecycle", "UNKNOWN"))),
		"ready": bool(latest_ready.get("ready", false)),
		"rate_num": rate_num,
		"rate_den": int((rate_obj as Dictionary).get("den", clk.get("rate_den", 1))) if rate_obj is Dictionary else int(clk.get("rate_den", 1)),
		"paused": bool(clk.get("paused", false)) or rate_num == 0,
		"ship_id": str(latest_raw_state.get("ship_id", ship_id)),
		"ship_visible": not latest_raw_state.is_empty(),
		"drive_profile": str(orb.get("profile_id", latest_raw_state.get("drive_profile", ""))),
		"server_capabilities": latest_universe.get("server_capabilities", {}),
		"career_profile": latest_universe.get("career_profile", {}),
		"server_outdated_warning": build_outdated_server_warning(latest_universe),
		"available_ships": available_ships,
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
		"crew_maintenance_summary": latest_raw_state.get("crew_maintenance_summary", {}),
		"company_summary": latest_raw_state.get("company_summary", {}),
		"passenger_summary": latest_raw_state.get("passenger_summary", {}),
		"phase_b_summary": latest_raw_state.get("phase_b_summary", {}),
		"cargo": latest_cargo,
		"cargo_mass_kg": float(cargo_sum.get("cargo_mass_kg", latest_cargo.get("cargo_mass_kg", 0.0))),
		"cargo_cap_kg": float(cargo_sum.get("cargo_cap_kg", latest_cargo.get("cargo_cap_kg", 2000.0))),
		"free_hold_kg": float(cargo_sum.get("free_hold_kg", latest_cargo.get("free_hold_kg", 2000.0))),
		"wallet_balance_minor": int(cargo_sum.get("wallet_balance_minor", latest_cargo.get("wallet_balance_minor", 0))),
		"wallet_cr": float(cargo_sum.get("wallet_cr", latest_cargo.get("wallet_cr", 0.0))),
		"contracts": latest_contracts,
		"standing_contracts": latest_standing_contracts,
		"bounties": latest_bounties,
		"drydock": latest_drydock,
		"hangar": latest_hangar,
		"career": latest_career,
		"charter": latest_charter,
		"ambient_events": latest_ambient_events,
		"crises": latest_crises,
		"sol_markets": latest_sol_markets,
		"story_arcs": latest_story_arcs,
		"career_opener": latest_career_opener,
		"atmosphere": latest_atmosphere,
		"crew_ops": latest_crew_ops,
		"crew_pool": latest_crew_pool,
		"companies": latest_companies,
		"passengers": latest_passengers,
		"fleet_ops": latest_fleet_ops,
		"logistics": latest_logistics,
		"inspected_station_market": market_by_id.get(insp_st, {}),
		"market_by_id": market_by_id,
		"absence_summary": abs_sum,
		"pilot_summary": latest_raw_state.get("pilot_summary", {}) if latest_raw_state.get("pilot_summary") is Dictionary else {},
		"last_preview_hash": last_preview_hash,
		"bridge_view": latest_raw_state.get("bridge_view", {}),
		"ws_connected": is_ws_subscribed(),
	}
	state_updated.emit(snap)
	if not latest_raw_state.is_empty():
		flight_snapshot_updated.emit(build_flight_snapshot())


func build_flight_snapshot() -> Dictionary:
	## Project authoritative PU state + server-subtracted LOCAL bridge_view into FlightView/Instruments/CIC schema.
	if latest_raw_state.is_empty():
		return {}
	_last_flight_rev = maxi(_last_flight_rev + 1, int(latest_raw_state.get("entity_revision", 0)))
	var orb: Dictionary = latest_raw_state.get("orbital_state", {}) if latest_raw_state.get("orbital_state") is Dictionary else {}
	var eng: Dictionary = orb.get("engineering", {}) if orb.get("engineering") is Dictionary else {}
	var clk: Dictionary = latest_raw_state.get("clock", latest_universe.get("clock", {})) if latest_raw_state.get("clock") is Dictionary else latest_universe.get("clock", {})
	var rate_obj: Variant = clk.get("rate", {})
	var rate_num := int((rate_obj as Dictionary).get("num", clk.get("rate_num", 1))) if rate_obj is Dictionary else int(clk.get("rate_num", 1))
	var sim_ns_str := str(clk.get("sim_time_ns", latest_ready.get("sim_time_ns", "0")))
	var sim_s := float(sim_ns_str) / 1e9
	var tick_idx := int(clk.get("tick_index", roundi(sim_s * 60.0)))
	var bv: Dictionary = latest_raw_state.get("bridge_view", {}) if latest_raw_state.get("bridge_view") is Dictionary else {}
	var tel: Dictionary = bv.get("telemetry", {}) if bv.get("telemetry") is Dictionary else {}
	var pbody: Dictionary = bv.get("primary_body", {}) if bv.get("primary_body") is Dictionary else {}
	var ref_st: Dictionary = bv.get("reference_station", {}) if bv.get("reference_station") is Dictionary else {}
	var frame_obj: Dictionary = latest_raw_state.get("frame", {}) if latest_raw_state.get("frame") is Dictionary else {}
	var frame_id := str(bv.get("origin_frame_id", frame_obj.get("id", orb.get("frame_id", "BCI:ceres"))))
	var frame_rev := int(bv.get("frame_revision", frame_obj.get("revision", 0)))
	var q_arr: Array = latest_raw_state.get("q_wxyz", orb.get("q_wxyz", [1.0, 0.0, 0.0, 0.0]))
	if q_arr.size() != 4:
		q_arr = [1.0, 0.0, 0.0, 0.0]
	var omega_arr: Array = latest_raw_state.get("omega_body_rad_s", [0.0, 0.0, 0.0])
	if omega_arr.size() != 3:
		omega_arr = [0.0, 0.0, 0.0]

	var gravs: Array = []
	if not pbody.is_empty() and pbody.get("rel_position_m") is Array:
		gravs.push_back({
			"id": str(pbody.get("body_id", "ceres")),
			"name": str(pbody.get("name", "Ceres")),
			"position_m": pbody.get("rel_position_m", [-700000.0, 0.0, 0.0]),
			"radius_m": float(pbody.get("radius_m", 473000.0)),
			"mu": float(pbody.get("mu", 6.26284e10)),
		})

	var beacon_id := str(ref_st.get("station_id", pbody.get("body_id", "ceres")))
	var ref_berth_id := str(ref_st.get("berth_id", ""))
	var ref_st_id := str(ref_st.get("station_id", ""))
	var berth_pos: Variant = ref_st.get("berth_rel_position_m") if not ref_st.is_empty() else null
	var dock_state := str(ref_st.get("dock_state", "HARD_LATCH" if str(orb.get("fidelity", "")) == "DOCKED" else "FREE"))
	var beacon_pos: Array = (
		ref_st.get("station_rel_position_m", [-80.0, 0.0, 0.0])
		if (dock_state == "HARD_LATCH" and not ref_st.is_empty())
		else ref_st.get("berth_rel_position_m", pbody.get("rel_position_m", [0.0, 0.0, 0.0]))
	)
	var dock_metrics: Dictionary = ref_st.get("dock_metrics", {}) if ref_st.get("dock_metrics") is Dictionary else {}

	# Preserve distinct body-orbit velocity (for [O] BODY_ORBIT / SECTOR_INERTIAL) and authoritative
	# HUD reference velocity (ROTATING_BERTH / STATION_ORBIT / TARGET_SHIP / BODY_ORBIT) separately!
	var body_orb_vel: Array = orb.get("velocity_mps", latest_raw_state.get("velocity_mps", [0.0, 0.0, 0.0]))
	if tel.get("body_orbit_velocity_mps") is Array and (tel.get("body_orbit_velocity_mps") as Array).size() == 3:
		body_orb_vel = tel.get("body_orbit_velocity_mps")
	var vel_local: Array = body_orb_vel
	if tel.get("hud_rel_velocity_mps") is Array and (tel.get("hud_rel_velocity_mps") as Array).size() == 3:
		vel_local = tel.get("hud_rel_velocity_mps")
	elif not ref_st.is_empty() and ref_st.get("berth_rel_velocity_mps") is Array:
		var brv: Array = ref_st.get("berth_rel_velocity_mps")
		if brv.size() == 3 and (float(ref_st.get("range_m", 0.0)) <= 50000.0 or dock_state == "HARD_LATCH"):
			vel_local = [-float(brv[0]), -float(brv[1]), -float(brv[2])]
	var beacon_vel := [
		float(body_orb_vel[0]) - float(vel_local[0]),
		float(body_orb_vel[1]) - float(vel_local[1]),
		float(body_orb_vel[2]) - float(vel_local[2]),
	]
	var velocity_frame := str(tel.get("velocity_frame", "BODY_ORBIT"))

	var tracks: Dictionary = {}
	if not ref_st.is_empty() and not ref_berth_id.is_empty() and berth_pos is Array:
		tracks[ref_berth_id] = {
			"id": ref_berth_id,
			"name": "%s · %s" % [str(ref_st.get("name", _humanize_id(ref_st_id))), _humanize_id(ref_berth_id)],
			"kind": "berth",
			"model_key": "belt_station",
			"position_m": berth_pos,
			"velocity_mps": [0.0, 0.0, 0.0],
			"forward_world": ref_st.get("berth_forward_world", [1.0, 0.0, 0.0]),
			"up_world": ref_st.get("berth_up_world", [0.0, 0.0, 1.0]),
			"range_m": float(ref_st.get("range_m", 0.0)),
			"hostile": false,
			"lost": false,
		}
	var loc_sts: Variant = bv.get("local_stations", [])
	if loc_sts is Array:
		for st_item in (loc_sts as Array):
			if not (st_item is Dictionary):
				continue
			var sd: Dictionary = st_item
			var st_tid := str(sd.get("station_id", ""))
			if st_tid.is_empty() or st_tid == ref_st_id:
				continue
			tracks[st_tid] = {
				"id": st_tid,
				"name": str(sd.get("name", st_tid)),
				"kind": "gate",
				"model_key": "belt_station",
				"position_m": sd.get("rel_position_m", [0.0, 0.0, 0.0]),
				"velocity_mps": sd.get("rel_velocity_mps", [0.0, 0.0, 0.0]),
				"forward_world": sd.get("forward_world", [1.0, 0.0, 0.0]),
				"up_world": sd.get("up_world", [0.0, 0.0, 1.0]),
				"range_m": float(sd.get("range_m", 0.0)),
				"hostile": false,
				"lost": false,
			}
	var near_ships: Variant = bv.get("nearby_ships", [])
	if near_ships is Array:
		for ns_item in (near_ships as Array):
			if not (ns_item is Dictionary):
				continue
			var nsd: Dictionary = ns_item
			var nsid := str(nsd.get("ship_id", ""))
			if nsid.is_empty():
				continue
			tracks[nsid] = {
				"id": nsid,
				"name": _humanize_id(nsid),
				"kind": "ship",
				"hull_id": str(nsd.get("hull_id", "lab_courier")),
				"model_key": str(nsd.get("hull_id", "lab_courier")),
				"position_m": nsd.get("rel_position_m", [0.0, 0.0, 0.0]),
				"velocity_mps": nsd.get("rel_velocity_mps", [0.0, 0.0, 0.0]),
				"forward_world": nsd.get("forward_world", [1.0, 0.0, 0.0]),
				"up_world": nsd.get("up_world", [0.0, 0.0, 1.0]),
				"range_m": float(nsd.get("range_m", 0.0)),
				"occluded": bool(nsd.get("occluded", false)),
				"occluded_by": str(nsd.get("occluded_by", "")) if nsd.get("occluded_by") != null else "",
				"visibility": str(nsd.get("visibility", "OCCLUDED" if bool(nsd.get("occluded", false)) else "CLEAR")),
				"hostile": bool(nsd.get("hostile", false)),
				"hull_integrity": float(nsd.get("hull_integrity", 1.0)),
				"detection": str(nsd.get("detection", "")),
				"umbilical_ready": bool(nsd.get("umbilical_ready", false)),
				"lost": false,
			}
	var near_wrecks: Variant = bv.get("nearby_wrecks", [])
	if near_wrecks is Array:
		for wk_item in (near_wrecks as Array):
			if not (wk_item is Dictionary):
				continue
			var wd: Dictionary = wk_item
			var wid := str(wd.get("wreck_id", ""))
			if wid.is_empty():
				continue
			var orig_id := str(wd.get("origin_entity_id", wid))
			tracks[wid] = {
				"id": wid,
				"name": "WRECK %s" % _humanize_id(orig_id),
				"kind": "salvage",
				"hull_id": str(wd.get("hull_id", "corvette_escort")),
				"model_key": str(wd.get("hull_id", "corvette_escort")),
				"position_m": wd.get("rel_position_m", [0.0, 0.0, 0.0]),
				"velocity_mps": wd.get("rel_velocity_mps", [0.0, 0.0, 0.0]),
				"forward_world": [1.0, 0.0, 0.0],
				"up_world": [0.0, 0.0, 1.0],
				"range_m": float(wd.get("range_m", 0.0)),
				"rel_speed_mps": float(wd.get("rel_speed_mps", 0.0)),
				"alloy_kg": float(wd.get("alloy_kg", 0.0)),
				"cargo_kg": float(wd.get("cargo_kg", 0.0)),
				"salvage_ready": bool(wd.get("salvage_ready", false)),
				"grapple_ready": bool(wd.get("grapple_ready", false)),
				"hostile": false,
				"lost": false,
			}
	var near_deps: Variant = bv.get("nearby_deposits", [])
	if near_deps is Array:
		for dep_item in (near_deps as Array):
			if not (dep_item is Dictionary):
				continue
			var dd: Dictionary = dep_item
			var dep_id := str(dd.get("deposit_id", ""))
			if dep_id.is_empty():
				continue
			var dep_surv := bool(dd.get("surveyed", false))
			var dep_name := str(dd.get("name", _humanize_id(dep_id)))
			if dep_surv and not str(dd.get("commodity_id", "")).is_empty():
				dep_name = "%s [%s]" % [dep_name, _humanize_id(str(dd.get("commodity_id", "")))]
			tracks[dep_id] = {
				"id": dep_id,
				"name": dep_name,
				"kind": "asteroid",
				"model_key": str(dd.get("model_key", "asteroid_01")),
				"radius_m": float(dd.get("radius_m", 22.0)),
				"position_m": dd.get("rel_position_m", [0.0, 0.0, 0.0]),
				"velocity_mps": dd.get("rel_velocity_mps", [0.0, 0.0, 0.0]),
				"forward_world": [1.0, 0.0, 0.0],
				"up_world": [0.0, 0.0, 1.0],
				"range_m": float(dd.get("range_m", 0.0)),
				"rel_speed_mps": float(dd.get("rel_speed_mps", 0.0)),
				"surveyed": dep_surv,
				"depleted": bool(dd.get("depleted", false)),
				"commodity_id": str(dd.get("commodity_id", "UNKNOWN")),
				"composition_grade": str(dd.get("composition_grade", "UNKNOWN")),
				"remaining_kg": float(dd.get("remaining_kg", 0.0)) if dd.get("remaining_kg") != null else 0.0,
				"prospect_ready": bool(dd.get("prospect_ready", false)),
				"extract_ready": bool(dd.get("extract_ready", false)),
				"hostile": false,
				"lost": false,
			}
	var cbt_v: Variant = bv.get("combat")
	var cbt: Dictionary = cbt_v if cbt_v is Dictionary else {}
	var teth_v: Variant = cbt.get("tether")
	var teth: Dictionary = teth_v if teth_v is Dictionary else {}
	var pu_projs: Array = []
	var pu_proj_kinds: Array = []
	var pu_proj_dirs: Array = []
	if bv.get("projectiles") is Array:
		for pr_i in (bv.get("projectiles") as Array):
			if pr_i is Dictionary:
				var pd: Dictionary = pr_i
				var rp: Variant = pd.get("rel_position_m")
				if rp is Array and (rp as Array).size() == 3:
					pu_projs.push_back(rp)
					pu_proj_kinds.push_back(str(pd.get("kind", "railgun")))
					var dv: Variant = pd.get("dir_world")
					pu_proj_dirs.push_back(dv if (dv is Array and (dv as Array).size() == 3) else [1.0, 0.0, 0.0])
	if bv.get("pdc_tracers") is Array:
		for tr_i in (bv.get("pdc_tracers") as Array):
			if tr_i is Dictionary:
				var td: Dictionary = tr_i
				var trp: Variant = td.get("rel_position_m")
				if trp is Array and (trp as Array).size() == 3:
					pu_projs.push_back(trp)
					pu_proj_kinds.push_back("pdc_tracer")
					var tdv: Variant = td.get("dir_world")
					pu_proj_dirs.push_back(tdv if (tdv is Array and (tdv as Array).size() == 3) else [1.0, 0.0, 0.0])
	var pu_threats: Array = []
	var pu_salvos_in: Array = []
	var pu_sdirs_in: Array = []
	var pu_salvos_out: Array = []
	var pu_sdirs_out: Array = []
	if bv.get("salvos") is Array:
		for sl_i in (bv.get("salvos") as Array):
			if sl_i is Dictionary:
				var sd2: Dictionary = sl_i
				var srp: Variant = sd2.get("rel_position_m")
				if not (srp is Array and (srp as Array).size() == 3):
					continue
				var sdv: Variant = sd2.get("dir_world")
				var sdir_use: Array = sdv if (sdv is Array and (sdv as Array).size() == 3) else [1.0, 0.0, 0.0]
				if bool(sd2.get("incoming", false)):
					pu_threats.push_back({
						"id": str(sd2.get("id", "")),
						"kind": str(sd2.get("kind", "torpedo")),
						"position_m": srp,
						"velocity_mps": sd2.get("rel_velocity_mps", [0.0, 0.0, 0.0]),
						"tti_s": sd2.get("tti_s"),
					})
					pu_salvos_in.push_back(srp)
					pu_sdirs_in.push_back(sdir_use)
				else:
					pu_salvos_out.push_back(srp)
					pu_sdirs_out.push_back(sdir_use)
	var pu_salvos: Array = []
	pu_salvos.append_array(pu_salvos_in)
	pu_salvos.append_array(pu_salvos_out)
	var pu_salvo_dirs: Array = []
	pu_salvo_dirs.append_array(pu_sdirs_in)
	pu_salvo_dirs.append_array(pu_sdirs_out)
	var pu_cms: Array = []
	if bv.get("countermeasures") is Array:
		for cm_i in (bv.get("countermeasures") as Array):
			if cm_i is Dictionary:
				var crp: Variant = (cm_i as Dictionary).get("rel_position_m")
				if crp is Array and (crp as Array).size() == 3:
					pu_cms.push_back(crp)
	var pu_probes: Array = []
	if bv.get("probes") is Array:
		for pr_i in (bv.get("probes") as Array):
			if pr_i is Dictionary:
				var prd: Dictionary = pr_i
				var prp: Variant = prd.get("rel_position_m")
				if prp is Array and (prp as Array).size() == 3:
					pu_probes.push_back({
						"id": str(prd.get("id", "prb")),
						"label": str(prd.get("label", "PRB")),
						"owner_ship": str(prd.get("owner_ship", ship_id)),
						"position_m": prp,
						"velocity_mps": prd.get("rel_velocity_mps", [0.0, 0.0, 0.0]),
						"range_m": float(prd.get("range_m", 12000.0)),
						"pulsing": bool(prd.get("pulsing", false)),
						"pulse_used": bool(prd.get("pulse_used", false)),
						"battery_pct": int(prd.get("battery_pct", 100)),
						"ttl_s": float(prd.get("ttl_s", 0.0)),
					})
	var pu_fx: Array = bv.get("combat_fx_events", []) if bv.get("combat_fx_events") is Array else []
	var pu_cic_pins: Array = []
	var raw_pins: Variant = bv.get("cic_pins", [])
	if raw_pins is Array:
		for pv in (raw_pins as Array):
			if pv is Dictionary:
				var pd: Dictionary = pv
				var prp: Variant = pd.get("rel_position_m", pd.get("position_m"))
				if prp is Array and (prp as Array).size() == 3:
					pu_cic_pins.push_back({
						"id": str(pd.get("id", "")),
						"kind": str(pd.get("kind", "WAYPOINT")),
						"label": str(pd.get("label", "PIN")),
						"seat": str(pd.get("seat", "cic")),
						"owner_ship": str(pd.get("owner_ship", "")),
						"target_id": pd.get("target_id"),
						"position_m": prp,
						"tick": int(pd.get("tick", tick_idx)),
					})
	var pu_c2_orders: Array = []
	var raw_c2: Variant = bv.get("c2_orders", [])
	if raw_c2 is Array:
		for ov in (raw_c2 as Array):
			if ov is Dictionary:
				var od: Dictionary = (ov as Dictionary).duplicate()
				if od.get("rel_position_m") is Array:
					od["position_m"] = od.get("rel_position_m")
				pu_c2_orders.push_back(od)
	var pu_c2_pending: Array = []
	var raw_c2p: Variant = bv.get("c2_pending_for_me", [])
	if raw_c2p is Array:
		for pv2 in (raw_c2p as Array):
			if pv2 is Dictionary:
				var pd2: Dictionary = (pv2 as Dictionary).duplicate()
				if pd2.get("rel_position_m") is Array:
					pd2["position_m"] = pd2.get("rel_position_m")
				pu_c2_pending.push_back(pd2)
	var pu_allies: Dictionary = {}
	var raw_allies: Variant = bv.get("datalink_allies", {})
	if raw_allies is Dictionary:
		for aid in (raw_allies as Dictionary).keys():
			var av: Variant = (raw_allies as Dictionary).get(aid)
			if av is Dictionary:
				var ad: Dictionary = (av as Dictionary).duplicate()
				if ad.get("rel_position_m") is Array:
					ad["position_m"] = ad.get("rel_position_m")
				if ad.get("rel_velocity_mps") is Array:
					ad["velocity_mps"] = ad.get("rel_velocity_mps")
				pu_allies[str(aid)] = ad

	var owners: Dictionary = latest_raw_state.get("seat_owners", {}) if latest_raw_state.get("seat_owners") is Dictionary else {}
	var my_sess := session_id()
	var held_seats: Array = []
	for sname in owners.keys():
		if str(owners.get(sname, "")) == my_sess:
			held_seats.push_back(str(sname))
	var ap: Variant = latest_raw_state.get("active_plan")
	var ap_active := ap is Dictionary and str((ap as Dictionary).get("status", "")).to_upper() in ["EXECUTING", "HOLDING", "APPROVED"]
	var armed_flag := bool(latest_raw_state.get("armed", false))
	var la_v: Variant = bv.get("local_assist")
	var la: Dictionary = la_v if la_v is Dictionary else {}
	var la_mode := str(la.get("mode", latest_raw_state.get("assist_mode", "MANUAL"))).to_upper()
	var la_phase := str(la.get("phase", latest_raw_state.get("assist_phase", "IDLE"))).to_upper()
	var la_active := la_mode != "MANUAL" and not la_mode.is_empty()
	var la_target := str(la.get("target_id", "")) if la.get("target_id") != null else ""
	var sel_tgt := str(bv.get("selected_target_id", "")) if bv.get("selected_target_id") != null else ""
	var hid := str(latest_raw_state.get("hull_id", "lab_courier"))
	var main_fuel := float(eng.get("main_fuel_kg", latest_raw_state.get("main_fuel_kg", 0.0)))
	var rcs_fuel := float(eng.get("rcs_fuel_kg", latest_raw_state.get("rcs_fuel_kg", 0.0)))
	var fid := str(orb.get("fidelity", latest_raw_state.get("fidelity", "DOCKED")))

	var eff_tgt_id := la_target if not la_target.is_empty() else (sel_tgt if not sel_tgt.is_empty() else ref_st_id)
	var eff_tgt_disp := _station_or_entity_display_name(eff_tgt_id, ref_st)
	var ap_phase_disp := la_phase
	if not la_active and ap_active and not armed_flag and ap is Dictionary:
		var ap_st := str((ap as Dictionary).get("status", "")).to_upper()
		var ap_prog_v: Variant = (ap as Dictionary).get("progress")
		var ap_ph := str((ap_prog_v as Dictionary).get("phase", "")) if ap_prog_v is Dictionary else ""
		ap_phase_disp = "HOLDING" if ap_st == "HOLDING" else (ap_ph if not ap_ph.is_empty() else ap_st)
	return {
		"v": 4,
		"type": "snapshot",
		"persistent_mode": true,
		"epoch": str(latest_raw_state.get("epoch", latest_universe.get("epoch", "pu"))),
		"session": my_sess,
		"tick": tick_idx,
		"revision": _last_flight_rev,
		"sim_time_s": sim_s,
		"sector_id": "%s:%d" % [frame_id, frame_rev],
		"fixture": "persistent_universe",
		"ship_id": str(latest_raw_state.get("ship_id", ship_id)),
		"hull_id": hid,
		"bridge_class": "MEDIUM_DECK",
		"bridge_shutter_closed": false,
		"cam_wall_mode": "FWD_OPTICAL",
		"optics_status": "NOMINAL",
		"position_m": [0.0, 0.0, 0.0],
		"velocity_mps": body_orb_vel,
		"q": q_arr,
		"omega_body_rad_s": omega_arr,
		"rate_rad_s": omega_arr,
		"heading_deg": float(tel.get("heading_deg", 0.0)),
		"pitch_deg": float(tel.get("pitch_deg", 0.0)),
		"roll_deg": float(tel.get("roll_deg", 0.0)),
		"beacon_id": beacon_id,
		"beacon_position_m": beacon_pos,
		"beacon_velocity_mps": beacon_vel,
		"velocity_frame": velocity_frame,
		"berth_id": ref_berth_id if not ref_berth_id.is_empty() else null,
		"berth_position_m": berth_pos,
		"dock_state": dock_state,
		"dock_metrics": dock_metrics,
		"gravity_sources": gravs,
		"tracks": tracks,
		"mode": "assist" if (la_active or (ap_active and not armed_flag)) else "manual",
		"assist_mode": la_mode if la_active else ("ORBIT_PLAN" if (ap_active and not armed_flag) else "MANUAL"),
		"assist_phase": ap_phase_disp,
		"hard_flip_countdown_s": float(la.get("countdown_s", latest_raw_state.get("hard_flip_countdown_s", 0.0))),
		"assist_target": la_target,
		"assist_target_id": la_target,
		"target_id": eff_tgt_id,
		"target_display_name": eff_tgt_disp,
		"selected_target_id": sel_tgt,
		"owner": owners.get("helm"),
		"seat_owners": owners,
		"held_seats": held_seats,
		"enabled_seats": ["helm", "engineering", "ops", "command"],
		"role": "pilot" if ("helm" in held_seats) else "observer",
		"armed": armed_flag,
		"neutral_ready": true,
		"requested": float(latest_raw_state.get("requested", 0.0)),
		"available": float(latest_raw_state.get("available", 1.0)),
		"delivered": float(tel.get("delivered", latest_raw_state.get("delivered", 0.0))),
		"delivered_n": float(tel.get("delivered_n", 0.0)),
		"rcs_delivered_n": tel.get("rcs_delivered_n", [0.0, 0.0, 0.0]),
		"main_fuel_kg": main_fuel,
		"main_fuel_cap_kg": float(tel.get("main_fuel_cap_kg", eng.get("main_fuel_cap_kg", 1200.0))),
		"rcs_fuel_kg": rcs_fuel,
		"rcs_fuel_cap_kg": float(tel.get("rcs_fuel_cap_kg", eng.get("rcs_fuel_cap_kg", 150.0))),
		"drive_s": main_fuel,
		"rcs_s": rcs_fuel,
		"drive_temp_k": float(eng.get("temp_k", latest_raw_state.get("drive_temp_k", 300.0))),
		"o2_kg": float(tel.get("o2_kg", eng.get("o2_kg", 80.0))),
		"hull_integrity": float(tel.get("hull_integrity", eng.get("hull_integrity", 1.0))),
		"range_m": float(tel.get("range_m", 0.0)),
		"speed_mps": float(tel.get("speed_mps", 0.0)),
		"closing_mps": float(tel.get("closing_mps", 0.0)),
		"altitude_m": float(tel.get("altitude_m", 0.0)),
		"accel_g": float(tel.get("accel_g", 0.0)),
		"nav_guidance": tel.get("nav_guidance", {}),
		"hud_bus_online": bool(cbt.get("hud_bus_online", true)),
		"alert_condition": str(cbt.get("alert_condition", "GREEN")).to_upper(),
		"dc_priority_deck": cbt.get("dc_priority_deck"),
		"iff_mode": str(cbt.get("iff_mode", "COALITION")).to_upper(),
		"watch_officers": cbt.get("watch_officers", {}) if cbt.get("watch_officers") is Dictionary else {},
		"transfer_manifold": cbt.get("transfer_manifold", {}) if cbt.get("transfer_manifold") is Dictionary else {},
		"tether_state": str(teth.get("state", "FREE")).to_upper(),
		"tether_target": teth.get("target_id"),
		"tether_target_kind": teth.get("target_kind"),
		"tether_rest_m": float(teth.get("rest_length_m", 0.0)),
		"tether_tension_n": float(teth.get("tension_n", 0.0)),
		"tether_max_n": float(teth.get("max_tension_n", 12000.0)),
		"tether_peak_n": float(teth.get("peak_tension_n", 0.0)),
		"tether_spool": str(teth.get("spool_mode", "HOLD")).to_upper(),
		"tether_deliver_ready": bool(teth.get("deliver_ready", false)),
		"tether_deliver_station_id": teth.get("deliver_station_id"),
		"tether": teth,
		"chat_log": bv.get("chat", []) if bv.get("chat") is Array else [],
		"sas_enabled": true,
		"cruise_rate": maxi(1, rate_num),
		"finished": false,
		"alerts": [],
		"sensor_mode": "ACTIVE_PING" if bool(cbt.get("ping_active", false)) else "PASSIVE",
		"sensor_ping_ticks": int(round(float(cbt.get("ping_remaining_s", 0.0)) * 60.0)),
		"sensor_health": 1.0,
		"weapon_mount": str(cbt.get("weapon_mount", "FIXED_FORWARD")),
		"weapon_gimbal_deg": float(cbt.get("weapon_gimbal_deg", 0.0)),
		"loadout_id": str(cbt.get("loadout_id", latest_drydock.get("loadout_id", "standard"))),
		"railgun_ammo": int(cbt.get("railgun_ammo", 0)),
		"railgun_ammo_cap": int(cbt.get("railgun_ammo_cap", 0)),
		"torpedo_ammo": int(cbt.get("torpedo_ammo", 0)),
		"torpedo_ammo_cap": int(cbt.get("torpedo_ammo_cap", 0)),
		"ordnance_family": str(cbt.get("ordnance_family", "torpedo")),
		"ordnance_ammo": int(cbt.get("ordnance_ammo", 0)),
		"cm_ammo": int(cbt.get("cm_ammo", 0)),
		"pd_ammo": int(cbt.get("pd_ammo", 0)),
		"probe_ammo": int(cbt.get("probe_ammo", 0)),
		"probe_ammo_cap": int(cbt.get("probe_ammo_cap", 0)),
		"probes": pu_probes,
		"cic_pins": pu_cic_pins,
		"c2_orders": pu_c2_orders,
		"c2_pending_for_me": pu_c2_pending,
		"datalink_allies": pu_allies,
		"pd_capacitor_mj": float(cbt.get("pd_capacitor_mj", 0.0)),
		"pd_capacitor_max_mj": float(cbt.get("pd_capacitor_max_mj", 12.0)),
		"pdc_mode": str(cbt.get("pdc_mode", "HOLD")),
		"pdc_blind_arc": bool(cbt.get("pdc_blind_arc", false)),
		"boresight_target_id": cbt.get("boresight_target_id"),
		"boresight_err_deg": cbt.get("boresight_err_deg"),
		"boresight_aligned": bool(cbt.get("boresight_aligned", false)),
		"fire_solution": cbt.get("fire_solution", null),
		"subsystems": cbt.get("subsystems", {}),
		"radiator_deployed": bool(cbt.get("radiator_deployed", eng.get("radiator_deployed", true))),
		"heatsink_temp_k": float(eng.get("temp_k", latest_raw_state.get("drive_temp_k", 300.0))),
		"t_warn_k": float(eng.get("t_warn_k", 780.0)),
		"thermal_trip": bool(eng.get("thermal_tripped", false)),
		"thermal_limit": 0.0 if bool(eng.get("thermal_tripped", false)) else 1.0,
		"reactor_mw": float(eng.get("reactor_power_w", 500000.0)) / 1000000.0,
		"reactor_cap": 1.0,
		"ir_signature_kw": float(cbt.get("ir_signature_kw", 0.0)),
		"jammer_enabled": bool(cbt.get("jammer_enabled", false)),
		"jammer_active": bool(cbt.get("jammer_active", false)),
		"target_subsystem": cbt.get("target_subsystem"),
		"juice_doses": int(cbt.get("juice_doses", 3)),
		"juice_doses_cap": int(cbt.get("juice_doses_cap", 3)),
		"juice_active": bool(cbt.get("juice_active", false)),
		"juice_active_ticks": int(round(float(cbt.get("juice_timer_s", 0.0)) * 60.0)),
		"stim_load": float(cbt.get("stim_load", eng.get("stim_load", 0.0))),
		"effective_max_safe_g": float(cbt.get("effective_max_safe_g", eng.get("max_safe_g", 1.0))),
		"compartments": cbt.get("compartments", {}),
		"nearby_wrecks": near_wrecks if near_wrecks is Array else [],
		"nearby_deposits": near_deps if near_deps is Array else [],
		"projectiles": pu_projs,
		"projectile_kinds": pu_proj_kinds,
		"projectile_dirs": pu_proj_dirs,
		"threats": pu_threats,
		"salvos": pu_salvos,
		"salvo_dirs": pu_salvo_dirs,
		"countermeasures": pu_cms,
		"combat_fx_events": pu_fx,
		"pu_frame_id": frame_id,
		"pu_frame_revision": frame_rev,
		"pu_fidelity": fid,
		"pu_lifecycle": str(latest_ready.get("lifecycle", latest_raw_state.get("lifecycle", "RUNNING"))),
		"pu_rate_num": rate_num,
		"pu_primary_body_name": str(pbody.get("name", "Ceres")),
		"pu_reference_station_id": ref_st_id,
		"pu_reference_station_name": str(ref_st.get("name", "")),
		"pu_reference_hub_visual": ref_st.get("hub_visual", {}) if ref_st.get("hub_visual") is Dictionary else {},
		"pu_ws_connected": is_ws_subscribed(),
		"pilot_summary": latest_raw_state.get("pilot_summary", {}) if latest_raw_state.get("pilot_summary") is Dictionary else {},
		"nearby_ships_range_m": float(bv.get("nearby_ships_range_m", 100_000.0)),
		"nearby_ships_truncated": int(bv.get("nearby_ships_truncated", 0)),
		"out_of_range_ship_count": int(bv.get("out_of_range_ship_count", 0)),
		"fleet_contacts_out_of_range": bv.get("fleet_contacts_out_of_range", []),
		"wire_truncated": bool(bv.get("wire_truncated", false)),
		"active_hail": _pick_comms_deck(bv).get("active_hail", null),
		"comms_history": _pick_comms_deck(bv).get("comms_history", []),
		"black_boxes": _pick_comms_deck(bv).get("black_boxes", []),
		"reputation": _pick_comms_deck(bv).get("reputation", {"tycho_union": 0, "ceres_combine": 0, "pallas_syndicate": 0, "coalition_navy": 0}),
		"narrative_briefing": str(_pick_comms_deck(bv).get("narrative_briefing", "Persistent Sol Comms Guard · Monitoring Wideband")),
		"can_decode_docked": bool(_pick_comms_deck(bv).get("can_decode_docked", false)),
		"pu_mode": true,
		"squadron_state": _build_pu_squadron_snapshot(bv),
		"handoff_offers": _pick_handoff_offers(bv),
		"ship_grants": latest_grants,
	}


func _pick_handoff_offers(bv: Dictionary) -> Dictionary:
	var ho: Variant = bv.get("handoff_offers", null)
	if ho is Dictionary and not (ho as Dictionary).is_empty():
		return ho as Dictionary
	var ships_arr: Variant = latest_squadron.get("ships", [])
	if ships_arr is Array:
		for item in (ships_arr as Array):
			if item is Dictionary and str((item as Dictionary).get("ship_id", "")) == ship_id:
				var sho: Variant = (item as Dictionary).get("handoff_offers", {})
				if sho is Dictionary:
					return sho as Dictionary
	return {}


func _build_pu_squadron_snapshot(bv: Dictionary) -> Dictionary:
	var out: Dictionary = latest_squadron.duplicate(true) if not latest_squadron.is_empty() else {"ships": [], "ready_count": 0, "you_ready": false}
	var lr: Variant = bv.get("lobby_ready", null)
	if lr is Dictionary and not (lr as Dictionary).is_empty():
		out["you_ready"] = bool((lr as Dictionary).get("you_ready", out.get("you_ready", false)))
		out["ready_count"] = int((lr as Dictionary).get("ready_count", out.get("ready_count", 0)))
	return out


func _pick_comms_deck(bv: Dictionary) -> Dictionary:
	var cd: Variant = bv.get("comms_deck", null)
	if cd is Dictionary and not (cd as Dictionary).is_empty():
		return cd as Dictionary
	if not latest_comms.is_empty():
		return latest_comms
	return {}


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
		req_dict["dest_station_id"] = target_station
		if not target_berth.is_empty():
			req_dict["dest_berth_id"] = target_berth
	var body := JSON.stringify(req_dict)
	_enqueue_action(
		"plans",
		"%s/api/v2/ships/%s/plans" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Solving %s N-body/Lambert routes to %s..." % [mode_up, _station_or_entity_display_name(target_station, {})]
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
		"Transmitting light-delayed dispatch to %s..." % _station_or_entity_display_name(tgt, {})
	)


func reply_hail(hail_id: String, choice_id: String) -> void:
	var cid := choice_id.strip_edges()
	if cid.is_empty():
		status_message.emit("Select a comms hail choice first.", true)
		return
	var payload := JSON.stringify({
		"hail_id": hail_id.strip_edges(),
		"choice_id": cid,
		"session": session_id(),
	})
	_enqueue_action(
		"hail_reply",
		"%s/api/v2/ships/%s/comms/reply" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		payload,
		"Transmitting hail reply..."
	)


func decode_black_box(box_id: String) -> void:
	var bid := box_id.strip_edges()
	if bid.is_empty():
		status_message.emit("No undecoded black box selected.", true)
		return
	var payload := JSON.stringify({"box_id": bid})
	_enqueue_action(
		"black_box_decode",
		"%s/api/v2/ships/%s/comms/blackbox-decode" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		payload,
		"Decoding black-box flight recorder..."
	)


func fetch_squadron() -> void:
	if not active or _squadron_http == null or _auth_blocked or _squadron_in_flight:
		return
	_squadron_in_flight = true
	var err := _squadron_http.request(
		"%s/api/v2/squadron" % server_url,
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_squadron_in_flight = false


func _on_squadron_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_squadron_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_squadron = parsed as Dictionary
		_emit_combined_snapshot()


func _clear_mining() -> void:
	latest_mining = {}
	_mining_in_flight = false
	if _mining_http != null:
		_mining_http.cancel_request()


func fetch_mining() -> void:
	if not active or _mining_http == null or _auth_blocked or _mining_in_flight or ship_id.is_empty():
		return
	_mining_in_flight = true
	var err := _mining_http.request(
		"%s/api/v2/ships/%s/mining" % [server_url, ship_id],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_mining_in_flight = false


func _on_mining_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_mining_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_mining = parsed as Dictionary
		_emit_combined_snapshot()


func send_prospect_deposit(deposit_id: String = "") -> void:
	var req := {"session": session_id()}
	if not deposit_id.strip_edges().is_empty():
		req["deposit_id"] = deposit_id.strip_edges()
	_enqueue_action(
		"prospect_deposit",
		"%s/api/v2/ships/%s/mining/prospect" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(req),
		"Running LIDAR/spectrometer prospect scan..."
	)


func send_extract_deposit(deposit_id: String = "", amount_kg: float = 60.0) -> void:
	var req := {"amount_kg": amount_kg, "session": session_id()}
	if not deposit_id.strip_edges().is_empty():
		req["deposit_id"] = deposit_id.strip_edges()
	_enqueue_action(
		"extract_deposit",
		"%s/api/v2/ships/%s/mining/extract" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(req),
		"Firing thermal mining laser..."
	)


func fetch_hangar(station_id: String = "") -> void:
	if not active or _hangar_http == null or _auth_blocked or _hangar_in_flight or ship_id.is_empty():
		return
	_hangar_in_flight = true
	var q := ("?station_id=%s" % station_id.uri_encode()) if not station_id.strip_edges().is_empty() else ""
	var err := _hangar_http.request(
		"%s/api/v2/ships/%s/hangar%s" % [server_url, ship_id, q],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_hangar_in_flight = false


func _on_hangar_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_hangar_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_hangar = parsed as Dictionary
		_emit_combined_snapshot()


func hangar_transfer(action: String, commodity_id: String, amount_kg: float = -1.0) -> void:
	var act := action.strip_edges().to_lower()
	var cid := commodity_id.strip_edges()
	if act.is_empty() or cid.is_empty():
		return
	var req := {
		"action": act,
		"commodity_id": cid,
		"command_id": "godot-hangar-%s-%s-%d" % [act, cid, Time.get_ticks_usec()],
	}
	if amount_kg > 0.0:
		req["amount_kg"] = amount_kg
	_enqueue_action(
		"hangar_" + act,
		"%s/api/v2/ships/%s/hangar/transfer" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(req),
		"Executing station hangar %s (%s)..." % [act, _humanize_id(cid)]
	)


func start_refinery_job(recipe_id: String, batches: int = 1) -> void:
	var rid := recipe_id.strip_edges().to_lower()
	if rid.is_empty():
		return
	var req := {
		"recipe_id": rid,
		"batches": maxi(1, batches),
		"command_id": "godot-refine-%s-%d" % [rid, Time.get_ticks_usec()],
	}
	_enqueue_action(
		"refinery_start",
		"%s/api/v2/ships/%s/refinery/start" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(req),
		"Starting conserved refinery batch (%s x%d)..." % [_humanize_id(rid), maxi(1, batches)]
	)


func cancel_refinery_job(job_id: String) -> void:
	var jid := job_id.strip_edges()
	if jid.is_empty():
		return
	_enqueue_action(
		"refinery_cancel",
		"%s/api/v2/ships/%s/refinery/cancel" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify({"job_id": jid}),
		"Cancelling refinery work order..."
	)


func fetch_career() -> void:
	if not active or _career_http == null or _auth_blocked or _career_in_flight:
		return
	_career_in_flight = true
	var err := _career_http.request(
		"%s/api/v2/career" % server_url,
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_career_in_flight = false


func _on_career_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_career_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_career = parsed as Dictionary
		_emit_combined_snapshot()


func fetch_charter() -> void:
	if not active or _charter_http == null or _auth_blocked or _charter_in_flight or ship_id.is_empty():
		return
	_charter_in_flight = true
	var err := _charter_http.request(
		"%s/api/v2/ships/%s/charter" % [server_url, ship_id],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_charter_in_flight = false


func _on_charter_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_charter_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_charter = parsed as Dictionary
		_emit_combined_snapshot()


func transfer_credits(to_account_id: String, amount_cr: float, memo: String = "") -> void:
	var dst := to_account_id.strip_edges()
	if dst.is_empty() or amount_cr < 1.0:
		return
	var req := {
		"to_account_id": dst,
		"amount_cr": amount_cr,
		"memo": memo.strip_edges(),
		"command_id": "godot-pay-%s-%d" % [dst, Time.get_ticks_usec()],
	}
	_enqueue_action(
		"wallet_transfer",
		"%s/api/v2/wallet/transfer" % server_url,
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(req),
		"Sending %.0f Cr to %s..." % [amount_cr, dst]
	)


func manage_charter(payload: Dictionary) -> void:
	if ship_id.is_empty():
		return
	var act := str(payload.get("action", "start")).strip_edges().to_lower()
	_enqueue_action(
		"charter_" + act,
		"%s/api/v2/ships/%s/charter" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload),
		"Updating fleet charter (%s)..." % act
	)


func fetch_ambient_events() -> void:
	if not active or _events_http == null or _auth_blocked or _events_in_flight:
		return
	_events_in_flight = true
	var err := _events_http.request(
		"%s/api/v2/events" % server_url,
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_events_in_flight = false


func _on_events_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_events_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_ambient_events = parsed as Dictionary
		_emit_combined_snapshot()


func request_rendezvous(target_id: String, auto_undock: bool = true, advance: bool = false) -> void:
	var tid := target_id.strip_edges()
	if ship_id.is_empty() or tid.is_empty():
		return
	_enqueue_action(
		"rendezvous",
		"%s/api/v2/ships/%s/rendezvous" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify({"target_id": tid, "auto_undock": auto_undock, "advance": advance, "session": session_id()}),
		"Engaging rendezvous to %s..." % tid
	)


func configure_ambient_events(payload: Dictionary) -> void:
	_enqueue_action(
		"events_config",
		"%s/api/v2/events/config" % server_url,
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload),
		"Updating ambient Sol event director..."
	)


func fetch_crises() -> void:
	if not active or _crises_http == null or _auth_blocked or _crises_in_flight:
		return
	_crises_in_flight = true
	var err := _crises_http.request(
		"%s/api/v2/crises" % server_url,
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_crises_in_flight = false


func _on_crises_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_crises_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_crises = parsed as Dictionary
		_emit_combined_snapshot()


func trigger_crisis(kind: String = "") -> void:
	var body_d: Dictionary = {}
	if not kind.strip_edges().is_empty():
		body_d["kind"] = kind.strip_edges().to_upper()
	_enqueue_action(
		"crisis_trigger",
		"%s/api/v2/crises/trigger" % server_url,
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(body_d),
		"Launching Sol sector crisis..."
	)


func fetch_sol_markets(commodity_id: String = "") -> void:
	if not active or _sol_markets_http == null or _auth_blocked or _sol_markets_in_flight:
		return
	_sol_markets_in_flight = true
	var q := ""
	if not commodity_id.strip_edges().is_empty():
		q = "?commodity_id=" + commodity_id.strip_edges().uri_encode()
	var err := _sol_markets_http.request(
		"%s/api/v2/markets/sol%s" % [server_url, q],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_sol_markets_in_flight = false


func _on_sol_markets_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_sol_markets_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_sol_markets = parsed as Dictionary
		_emit_combined_snapshot()


func fetch_ship_grants() -> void:
	if not active or _grants_http == null or _auth_blocked or _grants_in_flight or ship_id.is_empty():
		return
	_grants_in_flight = true
	var err := _grants_http.request(
		"%s/api/v2/ships/%s/grants" % [server_url, ship_id],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_grants_in_flight = false


func _on_grants_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_grants_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_grants = parsed as Dictionary
		_emit_combined_snapshot()


func fetch_story_arcs() -> void:
	if not active or _story_arcs_http == null or _auth_blocked or _story_arcs_in_flight or ship_id.is_empty():
		return
	_story_arcs_in_flight = true
	var err := _story_arcs_http.request(
		"%s/api/v2/story-arcs?ship_id=%s" % [server_url, ship_id.uri_encode()],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_story_arcs_in_flight = false


func _on_story_arcs_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_story_arcs_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_story_arcs = parsed as Dictionary
		_emit_combined_snapshot()


func fetch_career_opener() -> void:
	if not active or _career_opener_http == null or _auth_blocked or _career_opener_in_flight or ship_id.is_empty():
		return
	_career_opener_in_flight = true
	var err := _career_opener_http.request(
		"%s/api/v2/career-opener?ship_id=%s" % [server_url, ship_id.uri_encode()],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_career_opener_in_flight = false


func _on_career_opener_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_career_opener_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_career_opener = parsed as Dictionary
		_emit_combined_snapshot()


func career_opener_action(action: String) -> void:
	var act := action.strip_edges().to_lower()
	if act.is_empty():
		return
	_enqueue_action(
		"career_opener_%s" % act,
		"%s/api/v2/career-opener/action" % server_url,
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify({"action": act, "ship_id": ship_id}),
		"Updating career opener..."
	)


func fetch_atmosphere() -> void:
	if not active or _atmosphere_http == null or _auth_blocked or _atmosphere_in_flight or ship_id.is_empty():
		return
	_atmosphere_in_flight = true
	var err := _atmosphere_http.request(
		"%s/api/v2/ships/%s/atmosphere" % [server_url, ship_id.uri_encode()],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_atmosphere_in_flight = false


func _on_atmosphere_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_atmosphere_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_atmosphere = parsed as Dictionary
		_emit_combined_snapshot()


func ack_atmosphere_payoff(card_id: String) -> void:
	var cid := card_id.strip_edges()
	if cid.is_empty() or ship_id.is_empty():
		return
	_enqueue_action(
		"atmosphere_ack",
		"%s/api/v2/ships/%s/atmosphere/ack" % [server_url, ship_id.uri_encode()],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify({"card_id": cid}),
		""
	)


func fetch_crew_ops() -> void:
	if not active or _crew_ops_http == null or _auth_blocked or _crew_ops_in_flight or ship_id.is_empty():
		return
	_crew_ops_in_flight = true
	var err := _crew_ops_http.request(
		"%s/api/v2/ships/%s/crew-ops" % [server_url, ship_id.uri_encode()],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_crew_ops_in_flight = false


func _on_crew_ops_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_crew_ops_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_crew_ops = parsed as Dictionary
		_emit_combined_snapshot()


func fetch_crew_pool(station_id: String) -> void:
	var st := station_id.strip_edges()
	if not active or _crew_pool_http == null or _auth_blocked or st.is_empty() or _crew_pool_in_flight_sid == st:
		return
	_crew_pool_in_flight_sid = st
	var err := _crew_pool_http.request(
		"%s/api/v2/stations/%s/crew-pool" % [server_url, st.uri_encode()],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_crew_pool_in_flight_sid = ""


func _on_crew_pool_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_crew_pool_in_flight_sid = ""
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_crew_pool = parsed as Dictionary
		_emit_combined_snapshot()


func fetch_companies() -> void:
	if not active or _companies_http == null or _auth_blocked or _companies_in_flight:
		return
	_companies_in_flight = true
	var err := _companies_http.request(
		"%s/api/v2/companies" % server_url,
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_companies_in_flight = false


func _on_companies_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_companies_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		var cos_v: Variant = (parsed as Dictionary).get("companies", [])
		latest_companies = cos_v if cos_v is Array else []
		_emit_combined_snapshot()


func fetch_passengers() -> void:
	if not active or _passengers_http == null or _auth_blocked or _passengers_in_flight or ship_id.is_empty():
		return
	_passengers_in_flight = true
	var err := _passengers_http.request(
		"%s/api/v2/ships/%s/passengers" % [server_url, ship_id.uri_encode()],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_passengers_in_flight = false


func _on_passengers_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_passengers_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_passengers = parsed as Dictionary
		_emit_combined_snapshot()


func fetch_fleet_ops() -> void:
	if not active or _fleet_ops_http == null or _auth_blocked or _fleet_ops_in_flight or ship_id.is_empty():
		return
	_fleet_ops_in_flight = true
	var err := _fleet_ops_http.request(
		"%s/api/v2/ships/%s/fleet-ops" % [server_url, ship_id.uri_encode()],
		_auth_headers(false, false),
		HTTPClient.METHOD_GET
	)
	if err != OK:
		_fleet_ops_in_flight = false


func _on_fleet_ops_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_fleet_ops_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var parsed: Variant = JSON.parse_string(body.get_string_from_utf8())
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_fleet_ops = parsed as Dictionary
		_emit_combined_snapshot()


func start_story_arc(arc_id: String) -> void:
	var aid := arc_id.strip_edges()
	if aid.is_empty():
		return
	_enqueue_action(
		"story_arc_start",
		"%s/api/v2/story-arcs/%s/start" % [server_url, aid.uri_encode()],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify({"ship_id": ship_id}),
		"Starting faction story arc..."
	)


func choose_story_arc_option(arc_id: String, choice_id: String) -> void:
	var aid := arc_id.strip_edges()
	var cid := choice_id.strip_edges()
	if aid.is_empty() or cid.is_empty():
		return
	_enqueue_action(
		"story_arc_choose",
		"%s/api/v2/story-arcs/%s/choose" % [server_url, aid.uri_encode()],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify({"ship_id": ship_id, "choice_id": cid}),
		"Recording story choice..."
	)


func claim_story_arc_reward(arc_id: String, choice_id: String = "") -> void:
	var aid := arc_id.strip_edges()
	if aid.is_empty():
		return
	var payload: Dictionary = {"ship_id": ship_id}
	if not choice_id.strip_edges().is_empty():
		payload["choice_id"] = choice_id.strip_edges()
	_enqueue_action(
		"story_arc_claim",
		"%s/api/v2/story-arcs/%s/claim" % [server_url, aid.uri_encode()],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload),
		"Claiming story chapter reward..."
	)


func submit_uat_feedback(payload: Dictionary) -> void:
	_enqueue_action(
		"uat_feedback",
		"%s/api/v2/uat/feedback" % server_url,
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload),
		"Sending UAT feedback..."
	)


func submit_uat_session(payload: Dictionary) -> void:
	_enqueue_action(
		"uat_session",
		"%s/api/v2/uat/sessions" % server_url,
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload),
		"Exporting UAT session report..."
	)


func send_handoff(action: String, seat: String, target_account: String = "") -> void:
	var act := action.strip_edges().to_lower()
	var st := seat.strip_edges().to_lower()
	if act.is_empty() or st.is_empty():
		return
	var req := {"action": act, "seat": st, "session": session_id()}
	if not target_account.strip_edges().is_empty():
		req["target_account"] = target_account.strip_edges()
	_enqueue_action(
		"handoff_" + act,
		"%s/api/v2/ships/%s/handoff" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(req),
		"Executing %s handoff (%s)..." % [st.to_upper(), act]
	)


func set_lobby_ready(rdy: bool) -> void:
	_enqueue_action(
		"lobby_ready",
		"%s/api/v2/ships/%s/ready" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify({"ready": rdy, "session": session_id()}),
		"Updating sortie readiness..."
	)


func grant_ship_role(account_id: String, role: String) -> void:
	var acct := account_id.strip_edges()
	var r := role.strip_edges().to_upper()
	if acct.is_empty() or r.is_empty():
		status_message.emit("Enter account ID and role to grant.", true)
		return
	_enqueue_action(
		"grant_add",
		"%s/api/v2/ships/%s/grants" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify({"account_id": acct, "role": r}),
		"Granting %s role to %s..." % [r, acct]
	)


func revoke_ship_grant(grant_id: String) -> void:
	var gid := grant_id.strip_edges()
	if gid.is_empty():
		return
	_enqueue_action(
		"grant_revoke",
		"%s/api/v2/ships/%s/grants/%s" % [server_url, ship_id, gid.uri_encode()],
		false,
		HTTPClient.METHOD_DELETE,
		"",
		"Revoking crew grant..."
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
	if bool(data.get("has_more", false)) and _cat_pending_page < 256:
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
	var cmd_id := "godot-svc-%s-%d" % [service, Time.get_ticks_usec()]
	var body := JSON.stringify({"service": service, "amount_kg": amount_kg, "command_id": cmd_id})
	_enqueue_action(
		"service_" + service,
		"%s/api/v2/ships/%s/services" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		body
	)


func crew_ops_action(payload: Dictionary) -> void:
	var body_d := payload.duplicate(true)
	if not body_d.has("command_id"):
		body_d["command_id"] = "godot-crew-%s-%d" % [str(body_d.get("action", "act")), Time.get_ticks_usec()]
	_enqueue_action(
		"crew_ops_" + str(body_d.get("action", "act")),
		"%s/api/v2/ships/%s/crew-ops/action" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(body_d),
		"Updating crew and maintenance..."
	)


func company_action(payload: Dictionary) -> void:
	var body_d := payload.duplicate(true)
	var co_id := str(body_d.get("company_id", "")).strip_edges()
	var act := str(body_d.get("action", "create")).strip_edges().to_lower()
	if not body_d.has("command_id"):
		body_d["command_id"] = "godot-co-%s-%d" % [act, Time.get_ticks_usec()]
	if act == "create" or co_id.is_empty():
		_enqueue_action(
			"company_create",
			"%s/api/v2/companies" % server_url,
			false,
			HTTPClient.METHOD_POST,
			JSON.stringify(body_d),
			"Founding transport company..."
		)
	else:
		body_d.erase("company_id")
		_enqueue_action(
			"company_" + act,
			"%s/api/v2/companies/%s/action" % [server_url, co_id.uri_encode()],
			false,
			HTTPClient.METHOD_POST,
			JSON.stringify(body_d),
			"Updating company operations..."
		)


func passenger_action(payload: Dictionary) -> void:
	var body_d := payload.duplicate(true)
	var act := str(body_d.get("action", "board")).strip_edges().to_lower()
	if not body_d.has("command_id"):
		body_d["command_id"] = "godot-pax-%s-%d" % [act, Time.get_ticks_usec()]
	_enqueue_action(
		"pax_" + act,
		"%s/api/v2/ships/%s/passengers/action" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(body_d),
		"Updating passenger manifest..."
	)


func fleet_ops_action(payload: Dictionary) -> void:
	var body_d := payload.duplicate(true)
	var act := str(body_d.get("action", "accept_survey")).strip_edges().to_lower()
	if not body_d.has("command_id"):
		body_d["command_id"] = "godot-fops-%s-%d" % [act, Time.get_ticks_usec()]
	_enqueue_action(
		"fops_" + act,
		"%s/api/v2/ships/%s/fleet-ops/action" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(body_d),
		"Updating fleet operations..."
	)


func accept_bounty(bounty_id: String) -> void:
	var bid := bounty_id.strip_edges()
	if bid.is_empty():
		return
	var cmd_id := "godot-bty-acc-%s-%d" % [bid, Time.get_ticks_usec()]
	var body := JSON.stringify({"ship_id": ship_id, "command_id": cmd_id})
	_enqueue_action(
		"bounty_accept",
		"%s/api/v2/bounties/%s/accept" % [server_url, bid.uri_encode()],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Accepting bounty %s..." % _humanize_id(bid)
	)


func cancel_bounty(bounty_id: String) -> void:
	var bid := bounty_id.strip_edges()
	if bid.is_empty():
		return
	var cmd_id := "godot-bty-can-%s-%d" % [bid, Time.get_ticks_usec()]
	var body := JSON.stringify({"command_id": cmd_id})
	_enqueue_action(
		"bounty_cancel",
		"%s/api/v2/bounties/%s/cancel" % [server_url, bid.uri_encode()],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Cancelling bounty %s..." % _humanize_id(bid)
	)


func commission_replacement(station_id: String = "") -> void:
	var payload: Dictionary = {}
	if not station_id.strip_edges().is_empty():
		payload["station_id"] = station_id.strip_edges()
	_enqueue_action(
		"commission_replacement",
		"%s/api/v2/ships/%s/commission-replacement" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload),
		"Commissioning replacement hull..."
	)


func refit_drive(drive_profile: String) -> void:
	var drv := drive_profile.strip_edges()
	if drv.is_empty():
		return
	var cmd_id := "godot-refit-%s-%d" % [drv, Time.get_ticks_usec()]
	var body := JSON.stringify({"service": "refit_drive", "drive_profile": drv, "command_id": cmd_id})
	_enqueue_action(
		"service_refit_drive",
		"%s/api/v2/ships/%s/services" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Refitting drive bay to %s..." % _humanize_id(drv)
	)


func refit_loadout(loadout_id: String) -> void:
	var lid := loadout_id.strip_edges().to_lower()
	if lid.is_empty():
		return
	var cmd_id := "godot-ddrefit-%s-%d" % [lid, Time.get_ticks_usec()]
	var body := JSON.stringify({"loadout_id": lid, "command_id": cmd_id})
	_enqueue_action(
		"drydock_refit",
		"%s/api/v2/ships/%s/drydock/refit" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Refitting ship loadout -> %s..." % _humanize_id(lid)
	)


func purchase_ship(hull_id: String, drive_profile: String = "epstein_torch") -> void:
	var hid := hull_id.strip_edges().to_lower()
	if hid.is_empty():
		return
	var cmd_id := "godot-buyship-%s-%d" % [hid, Time.get_ticks_usec()]
	var payload := {"hull_id": hid, "command_id": cmd_id}
	if not drive_profile.strip_edges().is_empty():
		payload["drive_profile"] = drive_profile.strip_edges()
	_enqueue_action(
		"drydock_purchase",
		"%s/api/v2/ships/%s/drydock/purchase-ship" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload),
		"Purchasing %s hull at shipyard..." % _humanize_id(hid)
	)


func advance_to_milestone(milestone: String = "NEXT_FLIP") -> void:
	var ms := milestone.strip_edges().to_upper()
	if ms.is_empty():
		ms = "NEXT_FLIP"
	var body := JSON.stringify({"milestone": ms})
	_enqueue_action(
		"advance_milestone",
		"%s/api/v2/ships/%s/plans/advance-to-milestone" % [server_url, ship_id],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Advancing universe clock to %s..." % _humanize_id(ms)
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
		var ek := _contracts_http.request("%s/api/v2/contracts?ship_id=%s" % [server_url, ship_id.uri_encode()], _auth_headers(false, false), HTTPClient.METHOD_GET)
		if ek != OK:
			_contracts_in_flight = false
	if _standing_http != null and not _standing_in_flight:
		_standing_in_flight = true
		var es := _standing_http.request("%s/api/v2/standing-contracts?ship_id=%s" % [server_url, ship_id.uri_encode()], _auth_headers(false, false), HTTPClient.METHOD_GET)
		if es != OK:
			_standing_in_flight = false
	if _bounties_http != null and not _bounties_in_flight:
		_bounties_in_flight = true
		var eb := _bounties_http.request("%s/api/v2/bounties?ship_id=%s" % [server_url, ship_id.uri_encode()], _auth_headers(false, false), HTTPClient.METHOD_GET)
		if eb != OK:
			_bounties_in_flight = false
	fetch_drydock()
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


func fetch_drydock() -> void:
	if not active or _auth_blocked or _drydock_http == null or _drydock_in_flight:
		return
	_drydock_in_flight = true
	var edd := _drydock_http.request("%s/api/v2/ships/%s/drydock" % [server_url, ship_id], _auth_headers(false, false), HTTPClient.METHOD_GET)
	if edd != OK:
		_drydock_in_flight = false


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


func enroll_standing_contract(series_id: String) -> void:
	var sid := series_id.strip_edges()
	if sid.is_empty():
		status_message.emit("Select a standing freight contract series first.", true)
		return
	var cmd_id := "godot-std-enroll-%s-%d" % [sid, Time.get_ticks_usec()]
	var body := JSON.stringify({"ship_id": ship_id, "command_id": cmd_id})
	_enqueue_action(
		"standing_enroll",
		"%s/api/v2/standing-contracts/%s/enroll" % [server_url, sid.uri_encode()],
		false,
		HTTPClient.METHOD_POST,
		body,
		"Enrolling in standing freight contract %s..." % sid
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


func send_ship_command(cmd_type: String, extra: Dictionary = {}, durable: bool = true) -> bool:
	if not active or _auth_blocked:
		return false
	var cmd: Dictionary = extra.duplicate(true)
	cmd["type"] = cmd_type
	var sess := session_id()
	if is_ws_subscribed():
		var ws_msg := {
			"type": "command",
			"ship_id": ship_id,
			"session": sess,
			"command": cmd,
		}
		if durable:
			ws_msg["command_id"] = "godot-%s-%d" % [cmd_type, Time.get_ticks_usec()]
		return _ws.send_text(JSON.stringify(ws_msg)) == OK
	# Dedicated non-blocking REST fallback
	if _ctrl_http == null:
		return false
	if cmd_type == "input" and _ctrl_in_flight:
		return false
	var body := JSON.stringify({
		"command_id": "godot-%s-%d" % [cmd_type, Time.get_ticks_usec()],
		"session": sess,
		"command": cmd,
	})
	var req := {"kind": cmd_type, "body": body}
	if cmd_type == "cut" and _ctrl_in_flight and _ctrl_kind != "cut":
		_ctrl_http.cancel_request()
		_ctrl_in_flight = false
		_ctrl_queue.clear()
	if _ctrl_in_flight:
		if _ctrl_queue.size() < 8:
			_ctrl_queue.push_back(req)
		return true
	_dispatch_ctrl_req(req)
	return true


func _dispatch_ctrl_req(req: Dictionary) -> void:
	if not active or _ctrl_http == null or _auth_blocked:
		_ctrl_in_flight = false
		_ctrl_kind = ""
		return
	_ctrl_in_flight = true
	_ctrl_kind = str(req.get("kind", ""))
	var err := _ctrl_http.request(
		"%s/api/v2/ships/%s/commands" % [server_url, ship_id],
		_auth_headers(false, true),
		HTTPClient.METHOD_POST,
		str(req.get("body", ""))
	)
	if err != OK:
		_ctrl_in_flight = false
		_ctrl_kind = ""


func _apply_optimistic_command_ack(cmd_type: String, res: Dictionary) -> void:
	if latest_raw_state.is_empty():
		return
	var rev_v: Variant = res.get("revision")
	if rev_v != null and int(rev_v) > int(latest_raw_state.get("entity_revision", 0)):
		latest_raw_state["entity_revision"] = int(rev_v)
	match cmd_type:
		"claim":
			var seat_c := str(res.get("seat", "helm"))
			var owners_v: Variant = latest_raw_state.get("seat_owners", {})
			var owners_d: Dictionary = owners_v.duplicate() if owners_v is Dictionary else {}
			owners_d[seat_c] = session_id()
			latest_raw_state["seat_owners"] = owners_d
		"release":
			var seat_r := str(res.get("seat", "helm"))
			var owners_rv: Variant = latest_raw_state.get("seat_owners", {})
			var owners_rd: Dictionary = owners_rv.duplicate() if owners_rv is Dictionary else {}
			owners_rd[seat_r] = null
			latest_raw_state["seat_owners"] = owners_rd
			if seat_r == "helm":
				latest_raw_state["armed"] = false
		"arm":
			latest_raw_state["armed"] = true
			_last_telemetry_us = Time.get_ticks_usec()
		"cut":
			latest_raw_state["armed"] = false
			latest_raw_state["assist_mode"] = "MANUAL"


func _on_ctrl_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	var kind := _ctrl_kind
	_ctrl_in_flight = false
	_ctrl_kind = ""
	if not active:
		return
	if response_code == 401:
		_handle_auth_failed("401 Unauthorized on ship command — %s" % _auth_hint_text())
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	var data: Dictionary = parsed if parsed is Dictionary else {}
	if result == HTTPRequest.RESULT_SUCCESS:
		var ok_c := response_code >= 200 and response_code < 300 and str(data.get("status", "")) == "accepted"
		if ok_c:
			_apply_optimistic_command_ack(kind, data)
		command_acknowledged.emit(kind, data)
		if kind != "input":
			if ok_c:
				status_message.emit("%s: %s" % [kind.to_upper(), str(data.get("reason", "OK"))], false)
				_start_poll_cycle()
			else:
				status_message.emit("%s denied: %s" % [kind.to_upper(), str(data.get("reason", data.get("error", response_code)))], true)
	if not _ctrl_queue.is_empty():
		var nxt: Dictionary = _ctrl_queue.pop_front()
		_dispatch_ctrl_req(nxt)


func claim_helm() -> bool:
	return send_ship_command("claim", {"seat": "helm"}, true)


func release_helm() -> bool:
	return send_ship_command("release", {"seat": "helm"}, true)


func arm_helm() -> bool:
	return send_ship_command("arm", {
		"throttle": 0.0,
		"translation": [0.0, 0.0, 0.0],
		"rate": [0.0, 0.0, 0.0],
	}, true)


func send_manual_input(demand: Dictionary) -> bool:
	return send_ship_command("input", {
		"throttle": float(demand.get("throttle", 0.0)),
		"translation": demand.get("translation", [0.0, 0.0, 0.0]),
		"rate": demand.get("rate", [0.0, 0.0, 0.0]),
	}, false)


func hard_cut() -> bool:
	return send_ship_command("cut", {}, true)


func undock_ship() -> bool:
	return send_ship_command("undock", {}, true)


func dock_ship(station_id: String = "", berth_id: String = "") -> bool:
	var extra: Dictionary = {}
	if not station_id.is_empty():
		extra["station_id"] = station_id
	if not berth_id.is_empty():
		extra["berth_id"] = berth_id
	return send_ship_command("dock", extra, true)


func engage_assist(mode: String, target_id: String = "", berth_id: String = "", countdown_s: float = 0.0) -> bool:
	var extra: Dictionary = {"mode": mode.to_upper()}
	if not target_id.is_empty():
		extra["target_id"] = target_id
	if not berth_id.is_empty():
		extra["berth_id"] = berth_id
	if countdown_s > 0.0:
		extra["countdown_s"] = countdown_s
	return send_ship_command("assist", extra, true)


func abort_assist() -> bool:
	return send_ship_command("abort_assist", {}, true)


func select_target(target_id: String = "", berth_id: String = "") -> bool:
	var extra: Dictionary = {"target_id": target_id if not target_id.is_empty() else null}
	if not berth_id.is_empty():
		extra["berth_id"] = berth_id
	return send_ship_command("select_target", extra, true)


func fire_railgun(target_id: String = "", target_subsystem: String = "") -> bool:
	var extra: Dictionary = {}
	if not target_id.is_empty():
		extra["target_id"] = target_id
	if not target_subsystem.is_empty():
		extra["target_subsystem"] = target_subsystem
	return send_ship_command("fire", extra, true)


func launch_torpedo(target_id: String = "", ordnance_kind: String = "auto") -> bool:
	var extra: Dictionary = {"ordnance_kind": ordnance_kind}
	if not target_id.is_empty():
		extra["target_id"] = target_id
	return send_ship_command("launch_torpedo" if ordnance_kind == "torpedo" else "launch_ordnance", extra, true)


func launch_countermeasure() -> bool:
	return send_ship_command("launch_countermeasure", {}, true)


func set_pdc_mode(mode: String) -> bool:
	return send_ship_command("set_pdc_mode", {"mode": mode.to_upper()}, true)


func trigger_sensor_ping() -> bool:
	return send_ship_command("sensor_ping", {}, true)


func salvage_wreck(wreck_id: String = "") -> bool:
	var extra: Dictionary = {}
	if not wreck_id.is_empty():
		extra["wreck_id"] = wreck_id
	return send_ship_command("salvage_wreck", extra, true)


func send_tether(action: String, params: Dictionary = {}) -> bool:
	var act := action.strip_edges().to_lower()
	if act.is_empty():
		return false
	var extra: Dictionary = {"action": act}
	for k in params.keys():
		if str(k) != "type" and str(k) != "action":
			extra[k] = params[k]
	return send_ship_command("tether", extra, true)


func claim_seat(seat: String) -> bool:
	var s := seat.strip_edges().to_lower()
	if s.is_empty():
		s = "helm"
	return send_ship_command("claim", {"seat": s}, true)


func release_seat(seat: String) -> bool:
	var s := seat.strip_edges().to_lower()
	if s.is_empty():
		s = "helm"
	return send_ship_command("release", {"seat": s}, true)


func send_engineering_action(action: String, params: Dictionary = {}) -> bool:
	return send_ship_command("engineering", {"action": action.strip_edges().to_lower(), "params": params}, true)


func send_ops_action(action: String, params: Dictionary = {}) -> bool:
	return send_ship_command("ops", {"action": action.strip_edges().to_lower(), "params": params}, true)


func send_command_action(action: String, params: Dictionary = {}) -> bool:
	return send_ship_command("command", {"action": action.strip_edges().to_lower(), "params": params}, true)


func send_watch_officer(seat: String, enabled: bool, doctrine: String = "CONSERVATIVE") -> bool:
	return send_ship_command("watch_officer", {"seat": seat.strip_edges().to_lower(), "enabled": enabled, "doctrine": doctrine.strip_edges().to_upper()}, true)


func send_resupply_ship(target_ship_id: String, resource: String, amount: float = 0.0) -> bool:
	var tgt := target_ship_id.strip_edges()
	var res := resource.strip_edges().to_lower()
	if tgt.is_empty() or res.is_empty():
		return false
	var payload := {"target_ship_id": tgt, "resource": res}
	if amount > 0.0:
		payload["amount"] = amount
	return send_ship_command("resupply_ship", payload, true)


func send_shipos(line: String) -> bool:
	var trimmed := line.strip_edges()
	if trimmed.is_empty():
		return false
	return send_ship_command("shipos", {"line": trimmed}, true)


func send_chat(text: String) -> bool:
	var trimmed := text.strip_edges()
	if trimmed.is_empty():
		return false
	return send_ship_command("chat", {"text": trimmed}, true)


func send_cic_pin(payload: Dictionary) -> bool:
	var body := payload.duplicate(true)
	body.erase("type")
	body.erase("ship_id")
	if not body.has("action"):
		body["action"] = "add"
	return send_ship_command("cic_pin", body, true)


func send_c2_order(payload: Dictionary) -> bool:
	var body := payload.duplicate(true)
	body.erase("type")
	body.erase("ship_id")
	return send_ship_command("c2_order", body, true)


func send_c2_response(order_id: String, decision: String) -> bool:
	var oid := order_id.strip_edges()
	var dec := decision.strip_edges().to_upper()
	if oid.is_empty() or dec.is_empty():
		return false
	return send_ship_command("c2_response", {"order_id": oid, "decision": dec}, true)


func send_c2_cancel(order_id: String) -> bool:
	var oid := order_id.strip_edges()
	if oid.is_empty():
		return false
	return send_ship_command("c2_cancel", {"order_id": oid}, true)


func active_assist_mode() -> String:
	var bv_v: Variant = latest_raw_state.get("bridge_view")
	if bv_v is Dictionary:
		var la_v: Variant = (bv_v as Dictionary).get("local_assist")
		if la_v is Dictionary:
			return str((la_v as Dictionary).get("mode", "MANUAL")).to_upper()
	return str(latest_raw_state.get("assist_mode", "MANUAL")).to_upper()


func toggle_helm_seat(claim: bool) -> void:
	if claim:
		claim_helm()
	else:
		release_helm()


func set_clock_rate(rate: int) -> void:
	var payload := {"action": "pause"} if rate <= 0 else {"action": "resume", "rate_num": rate, "rate_den": 1}
	_enqueue_action(
		"clock",
		server_url + "/api/v2/admin/clock",
		true,
		HTTPClient.METHOD_POST,
		JSON.stringify(payload)
	)


func set_career_profile(profile_id: String) -> void:
	var payload := {"profile": profile_id.strip_edges().to_upper()}
	_enqueue_action(
		"career_profile",
		server_url + "/api/v2/admin/career-profile",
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
		var previous := _ship_contract_statuses(latest_contracts)
		latest_contracts = Array((parsed as Dictionary).get("contracts", []))
		if _ship_contract_statuses(latest_contracts) != previous:
			fetch_career_opener()
		_emit_combined_snapshot()


func _ship_contract_statuses(contracts: Array) -> Dictionary:
	var statuses := {}
	for contract: Dictionary in contracts:
		if contract.get("assigned_ship_id") == ship_id:
			statuses[contract.get("contract_id", "")] = contract.get("status", "")
	return statuses


func _on_standing_contracts_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_standing_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if parsed is Dictionary and (parsed as Dictionary).has("standing_contracts"):
		latest_standing_contracts = Array((parsed as Dictionary).get("standing_contracts", []))
		_emit_combined_snapshot()


func _on_bounties_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_bounties_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if parsed is Dictionary and (parsed as Dictionary).has("bounties"):
		latest_bounties = Array((parsed as Dictionary).get("bounties", []))
		_emit_combined_snapshot()


func _on_drydock_completed(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
	_drydock_in_flight = false
	if not active or result != HTTPRequest.RESULT_SUCCESS or response_code != 200:
		return
	var raw_txt := body.get_string_from_utf8()
	var parsed: Variant = JSON.parse_string(raw_txt) if not raw_txt.strip_edges().is_empty() else null
	if parsed is Dictionary and bool((parsed as Dictionary).get("ok", false)):
		latest_drydock = parsed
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
		_handle_auth_failed("401 Unauthorized — %s" % _auth_hint_text())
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
	elif kind == "advance_milestone":
		if ok:
			var clk_m: Variant = data.get("clock")
			if clk_m is Dictionary:
				latest_raw_state["clock"] = (clk_m as Dictionary).duplicate(true)
				latest_universe["clock"] = (clk_m as Dictionary).duplicate(true)
			var adv_s := float(data.get("sim_advanced_s", 0.0))
			var stop_r := _humanize_id(str(data.get("stop_reason", "reached")))
			var early_b := bool(data.get("stopped_early", false))
			status_message.emit(
				"Advanced +%.1f min · %s%s" % [adv_s / 60.0, stop_r, " (halted early)" if early_b else ""],
				early_b
			)
			_start_poll_cycle()
		else:
			status_message.emit(format_action_error(kind, response_code, data), true)
	elif kind == "service_refit_drive":
		if ok:
			latest_candidates = []
			var drv_name := _humanize_id(str(data.get("drive_profile", "epstein_torch")))
			if bool(data.get("already_equipped", false)):
				status_message.emit("%s already installed." % drv_name, false)
			else:
				var cap_kg := float(data.get("ship_main_fuel_cap_kg", 0.0))
				var fuel_kg := float(data.get("ship_main_fuel_kg", 0.0))
				status_message.emit(
					"Drive refitted -> %s (Fuel %.0f / %.0f kg) — click FILL TANK (FULL) to top up for interplanetary transit!" % [drv_name, fuel_kg, cap_kg],
					false
				)
			fetch_available_ships()
			fetch_trade_data(inspected_station_id)
			_start_poll_cycle()
		else:
			status_message.emit(format_action_error(kind, response_code, data), true)
	elif kind == "clock":
		if ok:
			var clk_d: Variant = data.get("clock")
			if clk_d is Dictionary:
				latest_raw_state["clock"] = (clk_d as Dictionary).duplicate(true)
				latest_universe["clock"] = (clk_d as Dictionary).duplicate(true)
			if data.has("lifecycle"):
				latest_ready["lifecycle"] = str(data.get("lifecycle"))
				latest_raw_state["lifecycle"] = str(data.get("lifecycle"))
			var r_lbl := "PAUSED (0x)"
			if clk_d is Dictionary and not bool((clk_d as Dictionary).get("paused", false)):
				var ro: Variant = (clk_d as Dictionary).get("rate", {})
				var rn := int((ro as Dictionary).get("num", (clk_d as Dictionary).get("rate_num", 1))) if ro is Dictionary else int((clk_d as Dictionary).get("rate_num", 1))
				r_lbl = "%dx" % rn
			status_message.emit("Shared clock set to %s" % r_lbl, false)
			_emit_combined_snapshot()
			_start_poll_cycle()
		else:
			status_message.emit(format_action_error(kind, response_code, data), true)
	else:
		if ok:
			if kind == "action_abort" or kind == "action_cut":
				latest_candidates = []
				latest_trajectory = []
				_traj_plan_id = ""
			if kind == "service_refuel_main" and data.has("transferred_kg"):
				var xfer_kg := float(data.get("transferred_kg", 0.0))
				var ship_f := float(data.get("ship_main_fuel_kg", 0.0))
				var ship_c := float(data.get("ship_main_fuel_cap_kg", 0.0))
				if xfer_kg <= 0.01:
					status_message.emit("Main propellant tank already full (%.0f / %.0f kg)." % [ship_f, ship_c], false)
				else:
					status_message.emit("Refueled +%.1f kg main propellant for %.2f Cr (Tank %.0f / %.0f kg)." % [
						xfer_kg, float(data.get("cost_minor", 0)) / 100.0, ship_f, ship_c,
					], false)
				fetch_career_opener()
			elif kind in ["prospect_deposit", "extract_deposit"]:
				var deposit_name := str(data.get("name", data.get("deposit_id", "deposit")))
				if kind == "prospect_deposit":
					status_message.emit("Surveyed %s · %s · %.0f kg remaining." % [
						deposit_name, _humanize_id(str(data.get("commodity_id", ""))), float(data.get("remaining_kg", 0.0)),
					], false)
				else:
					status_message.emit("Extracted %.0f kg from %s." % [float(data.get("extracted_kg", 0.0)), deposit_name], false)
				fetch_mining()
			elif kind == "service_rearm_weapons":
				if bool(data.get("already_armed", false)):
					status_message.emit("Weapons magazines already at 100% capacity.", false)
				else:
					status_message.emit("Rearmed magazines (RAIL %d · TORP %d · CM %d · PDC %d)." % [
						int(data.get("railgun_ammo", 0)), int(data.get("torpedo_ammo", 0)),
						int(data.get("cm_ammo", 0)), int(data.get("pd_ammo", 0)),
					], false)
			elif kind == "service_repair_hull":
				var sr: Array = data.get("subsystems_repaired", []) if data.get("subsystems_repaired") is Array else []
				status_message.emit("Hull %.0f%% repaired%s." % [
					float(data.get("hull_integrity", 1.0)) * 100.0,
					(" · %d subsystems restored" % sr.size()) if not sr.is_empty() else "",
				], false)
			elif kind == "commission_replacement" and data.has("new_ship_id"):
				status_message.emit("Commissioned replacement hull: %s" % str(data.get("new_ship_id", "")), false)
				fetch_available_ships()
			elif kind == "drydock_refit":
				status_message.emit("Drydock loadout refitted -> %s (%.0f Cr)." % [_humanize_id(str(data.get("loadout_id", ""))), float(data.get("cost_cr", 0.0))], false)
			elif kind == "drydock_purchase" and data.has("new_ship_id"):
				status_message.emit("Shipyard purchased %s (%s) docked @ %s!" % [str(data.get("new_ship_id", "")), _humanize_id(str(data.get("hull_id", ""))), _humanize_id(str(data.get("berth_id", "")))], false)
				fetch_available_ships()
			elif kind == "hail_reply":
				var note := str(data.get("outcome_note", "Hail reply acknowledged."))
				status_message.emit("COMMS: %s" % note, not bool(data.get("iff_matched", true)))
				fetch_comms(inspected_station_id)
				fetch_trade_data(inspected_station_id)
			elif kind == "black_box_decode":
				status_message.emit("Decoded black box -> +%d %s standing (%d pts)." % [
					int(data.get("standing_delta", 2)),
					str(data.get("faction_name", "faction")),
					int(data.get("standing_points", 0)),
				], false)
				fetch_comms(inspected_station_id)
				fetch_trade_data(inspected_station_id)
			elif kind.begins_with("handoff_") or kind == "lobby_ready":
				status_message.emit("SQUADRON: %s" % _humanize_id(str(data.get("reason", kind))), false)
				fetch_squadron()
			elif kind == "grant_add" or kind == "grant_revoke":
				status_message.emit("CREW GRANTS updated.", false)
				fetch_ship_grants()
				fetch_squadron()
			elif kind.begins_with("story_arc_"):
				if data.has("arcs"):
					latest_story_arcs = data
				if kind == "story_arc_claim":
					status_message.emit("Story chapter claimed! +%.0f Cr, +%d standing." % [float(data.get("paid_cr", 0.0)), int(data.get("standing_pts", 0))], false)
				else:
					status_message.emit("Faction story arc updated.", false)
				fetch_story_arcs()
				fetch_trade_data(inspected_station_id)
			elif kind.begins_with("career_opener_"):
				if data.has("steps"):
					latest_career_opener = data
				if kind == "career_opener_claim_bonus":
					status_message.emit("Opener graduation claimed! +%.0f Cr, +%d standing." % [float(data.get("paid_cr", 0.0)), int(data.get("standing_pts", 0))], false)
				fetch_career_opener()
				fetch_trade_data(inspected_station_id)
			elif kind == "uat_feedback":
				var fb_e: Dictionary = data.get("entry", {}) if data.get("entry") is Dictionary else {}
				status_message.emit("Saved UAT feedback %s" % str(fb_e.get("id", "")), false)
			elif kind == "uat_session":
				status_message.emit("Exported UAT session %s" % str(data.get("session_id", "")), false)
			else:
				status_message.emit("%s: OK" % _humanize_id(kind), false)
			if kind in ["contract_accept", "contract_cancel", "standing_enroll", "bounty_accept", "bounty_cancel", "commission_replacement", "drydock_refit", "drydock_purchase"] or kind.begins_with("trade_") or kind.begins_with("service_"):
				fetch_trade_data(inspected_station_id)
			if kind.begins_with("charter_") or kind.begins_with("contract_") or kind.begins_with("drydock_") or kind == "service_refit_drive":
				fetch_available_ships()
			if kind.begins_with("charter_"):
				fetch_charter()
			if kind.begins_with("crew_ops_"):
				fetch_crew_ops()
				var orb_c: Dictionary = latest_raw_state.get("orbital_state", {}) if latest_raw_state.get("orbital_state") is Dictionary else {}
				var dst_c := str(orb_c.get("docked_station_id", "") if orb_c.get("docked_station_id") != null else "")
				if not dst_c.is_empty():
					fetch_crew_pool(dst_c)
				fetch_trade_data(inspected_station_id)
			if kind.begins_with("company_"):
				fetch_companies()
				fetch_trade_data(inspected_station_id)
			if kind.begins_with("pax_") or kind == "drydock_refit":
				fetch_passengers()
				fetch_career_opener()
				fetch_atmosphere()
				fetch_companies()
				fetch_trade_data(inspected_station_id)
			if kind.begins_with("fops_"):
				fetch_fleet_ops()
				fetch_crew_ops()
				fetch_atmosphere()
				fetch_trade_data(inspected_station_id)
			if kind == "wallet_transfer":
				fetch_career()
				fetch_trade_data(inspected_station_id)
			if kind == "events_config":
				fetch_ambient_events()
			_start_poll_cycle()
		else:
			status_message.emit(format_action_error(kind, response_code, data), true)
	_drain_action_queue()


static func _humanize_id(raw_id: String) -> String:
	var s := raw_id.strip_edges()
	if s.is_empty():
		return ""
	if s.to_lower().ends_with("_kg"):
		s = s.substr(0, s.length() - 3)
	var parts := s.replace("-", "_").split("_", false)
	var out: Array[String] = []
	for p in parts:
		var ps := str(p)
		var pl := ps.to_lower()
		if pl in ["rcs", "pdc", "o2", "npc", "au", "l4", "l5", "sol", "hq"]:
			out.push_back(ps.to_upper())
		elif ps.is_valid_int():
			out.push_back(ps)
		else:
			out.push_back(ps.substr(0, 1).to_upper() + ps.substr(1).to_lower())
	return " ".join(out) if not out.is_empty() else s


func _station_or_entity_display_name(entity_id: String, ref_st: Dictionary) -> String:
	var eid := entity_id.strip_edges()
	if eid.is_empty():
		return ""
	if eid == str(ref_st.get("station_id", "")) and not str(ref_st.get("name", "")).is_empty():
		return str(ref_st.get("name"))
	if catalogue_stations.has(eid) and catalogue_stations[eid] is Dictionary:
		var nm := str((catalogue_stations[eid] as Dictionary).get("name", ""))
		if not nm.is_empty():
			return nm
	return _humanize_id(eid)
