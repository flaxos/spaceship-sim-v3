extends Node

const Link = preload("res://local_link.gd")
const SnapshotBuffer = preload("res://snapshot_buffer.gd")
const Pilot = preload("res://pilot_input.gd")
const CombatHotkeys = preload("res://combat_hotkeys.gd")
const FlightView = preload("res://flight_view.gd")
const ShipOSPanel = preload("res://shipos_panel.gd")
const EngineeringPanel = preload("res://engineering_panel.gd")
const CalibrationPanel = preload("res://calibration_panel.gd")
const OpsPanel = preload("res://ops_panel.gd")
const CommandPanel = preload("res://command_panel.gd")
const TacticalPanel = preload("res://tactical_panel.gd")
const CommsPanel = preload("res://comms_panel.gd")
const LobbyPanel = preload("res://lobby_panel.gd")
const HelmNavPanel = preload("res://helm_nav_panel.gd")
const HelmPlotPanel = preload("res://helm_plot_panel.gd")
const DockingScope = preload("res://docking_scope.gd")
const OrientationGhostPiP = preload("res://orientation_ghost_pip.gd")
const CicHolotableOverlay = preload("res://cic_holotable_overlay.gd")
const ContextualGuide = preload("res://contextual_guide.gd")
const TrainingGuidance = preload("res://training_guidance.gd")
const ReadoutLabels = preload("res://readout_labels.gd")
const InstrumentInspector = preload("res://instrument_inspector.gd")
const MainMenu = preload("res://menu/main_menu.gd")
const PuClient = preload("res://pu_client.gd")
const MobilePuHud = preload("res://mobile_pu_hud.gd")
const UatFeedbackOverlay = preload("res://uat_feedback_overlay.gd")
const UatChecklistDrawer = preload("res://uat_checklist_drawer.gd")
const ReplayTheatre = preload("res://replay_theatre.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const LayoutRails = preload("res://theme/layout_rails.gd")
const TactileWidgets = preload("res://theme/tactile_widgets.gd")
const KEY_SCRIPT_PATH := "res://tests/key_script.gd"
const REFRESH_US := 50_000

var _link := Link.new()
var _buffer := SnapshotBuffer.new()
var _pilot := Pilot.new()
var _combat_hotkeys := CombatHotkeys.new()
var _view: Node3D
var _shipos: Control
var _engineering: Control
var _calibration: Control
var _ops: Control
var _command: Control
var _tactical: Control
var _tactical_epoch := ""
var _return_lobby_to_tactical := false
var _comms: Control
var _lobby: Control
var _helm_nav: Control
var _helm_plot: Control
var _dock_scope: Control
var _orientation_pip: Control
var _cic_holotable: Control
var _contextual_guide: Control
var _instrument_inspector: Control
var _uat_feedback: CanvasLayer
var _uat_checklist: CanvasLayer
var _main_menu: Control
var _pu_client: Node
var _mobile_hud: CanvasLayer
var _mobile_mode := false
var _pu_context := "ORBITAL"  # "ORBITAL" | "BRIDGE" | "TACTICAL"
var _pu_last_input_us := 0
var _pu_last_fx_tick := -1
const PU_INPUT_HEARTBEAT_US := 50_000
var _pause_menu: Control
var _replay_theatre: Control
var _cic_dock: HBoxContainer
var _cut_guard: HBoxContainer
var _embedded_server_pid := -1
var _embedded_ready_path := ""
var _embedded_err_path := ""
var _embedded_launch_started_us := 0
var _last_launch_cfg: Dictionary = {}
var _dock_btns: Dictionary = {}
var _shakedown_bar: HBoxContainer
var _shakedown_cal_btn: Button
var _shakedown_mode_btn: Button
var _shakedown_mute_btn: Button
var _last_hud_tier := 5
var _last_layout: Dictionary = {}
var _prev_shk_gate := ""
var _prev_shk_coach := ""
var _prev_retro_locked := false
var _cic_panels_enabled := true
var _presentation_epoch := ""
var _key_script: RefCounted
var _trace_file: FileAccess
var _displayed: Dictionary = {}
var _last_sent_us := -REFRESH_US
var _last_demand: Dictionary = {}
var _focused := true
var _seen_link := false
var _stale := false
var _wait_for_cut := false
var _key_id := 0
var _notice := ""
var _notice_until_us := 0
var _lesson_feedback := ""
var _lesson_feedback_until_us := 0
var _feedback_gate := ""
var _station := "helm"
var _token := ""
var _target_ship := ""
var _selected_target_id := ""
var _last_shakedown_target_id := ""
var _last_shipos_line := ""
var _freelook_dragging := false
var _mission_card_open := false
var _camera_toast_until_us := 0


func _ready() -> void:
	get_tree().auto_accept_quit = false
	var options := _command_line()
	if DisplayServer.get_name() == "headless" and options.has("key-script"):
		# Headless Godot can supply a 64×64 dummy window even with --resolution.
		get_window().size = get_window().size.max(get_window().content_scale_size)
	if options.has("error"):
		push_error(options.error)
		get_tree().quit(2)
		return
	if options.has("trace"):
		_trace_file = FileAccess.open(options.trace, FileAccess.WRITE)
		if _trace_file == null:
			push_error("Cannot open Helm trace file")
			get_tree().quit(2)
			return
	_view = FlightView.new()
	add_child(_view)
	_view.instruments.telemetry_drawn.connect(_on_display)
	var shipos_layer := CanvasLayer.new()
	shipos_layer.layer = 10
	add_child(shipos_layer)
	_shipos = ShipOSPanel.new()
	_shipos.position = Vector2(28, 102)
	_shipos.command_submitted.connect(func(line: String) -> void:
		_last_shipos_line = line
		if _in_persistent_mode():
			_pu_client.send_shipos(line)
		else:
			_send("shipos", {"line": line})
	)
	_shipos.chat_submitted.connect(func(text: String) -> void:
		if _in_persistent_mode():
			_pu_client.send_chat(text)
		else:
			_send("chat", {"text": text})
	)
	_shipos.draft_requested.connect(func(line: String) -> void:
		if _in_persistent_mode():
			_pu_client.send_shipos("plan " + line)
		else:
			_send("phrase_draft", {"line": line})
	)
	_shipos.draft_confirmed.connect(func(did: Variant, accept: bool) -> void:
		if did != null:
			_send("phrase_confirm", {"draft_id": int(did), "accept": accept})
	)
	_shipos.panel_closed.connect(func() -> void: _pilot.clear_demand())
	shipos_layer.add_child(_shipos)
	_engineering = EngineeringPanel.new()
	_engineering.position = Vector2(728, 102)
	_engineering.seat_toggle_requested.connect(func(seat: String, claim: bool) -> void:
		if _in_persistent_mode():
			if claim:
				_pu_client.claim_seat(seat)
			else:
				_pu_client.release_seat(seat)
		else:
			_send("claim" if claim else "release", {"seat": seat})
	)
	_engineering.engineering_requested.connect(func(act: String, p: Dictionary) -> void:
		if _in_persistent_mode():
			_pu_client.send_engineering_action(act, p)
		else:
			_send("engineering", {"action": act, "params": p})
	)
	_engineering.standby_requested.connect(func(pol: String) -> void:
		_send("eng_policy", {"policy": pol})
	)
	_engineering.service_requested.connect(func(act: String) -> void:
		_send("service", {"action": act, "params": {}})
	)
	_engineering.loadout_requested.connect(func(lid: String) -> void:
		_send("loadout", {"loadout_id": lid}, _key_id)
	)
	_engineering.service_transfer_requested.connect(func(tgt: String, res_name: String) -> void:
		if _in_persistent_mode():
			_pu_client.send_resupply_ship(tgt, res_name)
			return
		_send("service", {"action": "transfer", "params": {"target_ship": tgt, "resource": res_name}}, _key_id)
	)
	_engineering.service_abort_transfer_requested.connect(func() -> void:
		_send("service", {"action": "abort_transfer", "params": {}}, _key_id)
	)
	shipos_layer.add_child(_engineering)
	_calibration = CalibrationPanel.new()
	_calibration.position = Vector2(410, 140)
	_calibration.bind(_pilot, options.get("device-profile", ""))
	_calibration.profile_saved.connect(func(p: String) -> void: _notify("HOTAS profile saved: %s" % p))
	shipos_layer.add_child(_calibration)
	_ops = OpsPanel.new()
	_ops.position = Vector2(728, 102)
	_ops.seat_toggle_requested.connect(func(seat: String, claim: bool) -> void:
		if _in_persistent_mode():
			if claim:
				_pu_client.claim_seat(seat)
			else:
				_pu_client.release_seat(seat)
		else:
			_send("claim" if claim else "release", {"seat": seat})
	)
	_ops.ops_requested.connect(func(act: String, p: Dictionary) -> void:
		if _in_persistent_mode():
			_pu_client.send_ops_action(act, p)
		else:
			_send("ops", {"action": act, "params": p})
	)
	_ops.target_selected.connect(func(tid: String) -> void:
		_set_selected_target(tid)
		_notify("TARGET: %s" % tid.to_upper(), 1_400_000)
	)
	_ops.sector_action_requested.connect(func(req_type: String, p: Dictionary) -> void:
		_send(req_type, p, _key_id)
	)
	_ops.salvo_count_changed.connect(func(cnt: int) -> void:
		_combat_hotkeys.set_salvo_count(cnt)
	)
	shipos_layer.add_child(_ops)

	_command = CommandPanel.new()
	_command.position = Vector2(568, 102)
	_command.seat_toggle_requested.connect(func(seat: String, claim: bool) -> void:
		if _in_persistent_mode():
			if claim:
				_pu_client.claim_seat(seat)
			else:
				_pu_client.release_seat(seat)
			return
		_send("claim" if claim else "release", {"seat": seat})
	)
	_command.command_requested.connect(func(act: String, p: Dictionary) -> void:
		if _in_persistent_mode():
			_pu_client.send_command_action(act, p)
			return
		_send("command", {"action": act, "params": p}, _key_id)
	)
	_command.watch_officer_requested.connect(func(st: String, en: bool, doc: String) -> void:
		if _in_persistent_mode():
			_pu_client.send_watch_officer(st, en, doc)
			return
		_send("watch_officer", {"seat": st, "enabled": en, "doctrine": doc}, _key_id)
	)
	_command.c2_order_requested.connect(func(payload: Dictionary) -> void:
		if _in_persistent_mode():
			_pu_client.send_c2_order(payload)
			return
		_send("c2_order", payload, _key_id)
	)
	_command.c2_response_requested.connect(func(oid: String, dec: String) -> void:
		if _in_persistent_mode():
			_pu_client.send_c2_response(oid, dec)
			return
		_send("c2_response", {"order_id": oid, "decision": dec}, _key_id)
	)
	shipos_layer.add_child(_command)

	_tactical = TacticalPanel.new()
	_tactical.seat_requested.connect(func(action: String, seat: String) -> void:
		if _link.online and not _stale:
			_send(action, {"seat": seat}, _key_id)
	)
	_tactical.action_requested.connect(_send_tactical)
	_tactical.crew_requested.connect(func() -> void:
		_return_lobby_to_tactical = true
		_tactical.hide()
		_lobby.show()
		_lobby.update_state(_buffer.latest)
		_layout_cic_panels()
		_sync_cic_panels()
	)
	_tactical.open_cic_requested.connect(_toggle_holotable)
	_tactical.closed.connect(func() -> void: _toggle_station_panel("tactical"))
	shipos_layer.add_child(_tactical)

	_comms = CommsPanel.new()
	_comms.visible = false
	_comms.position = Vector2(568, 102)
	_comms.hail_reply_requested.connect(func(hid: String, cid: String) -> void:
		if _in_persistent_mode() and _pu_client != null:
			_pu_client.reply_hail(hid, cid)
		else:
			_send("hail_reply", {"hail_id": hid, "choice": cid}, _key_id)
	)
	if _comms.has_signal("black_box_decode_requested"):
		_comms.black_box_decode_requested.connect(func(bid: String) -> void:
			if _in_persistent_mode() and _pu_client != null:
				_pu_client.decode_black_box(bid)
		)
	shipos_layer.add_child(_comms)

	_lobby = LobbyPanel.new()
	_lobby.position = Vector2(312, 160)
	_lobby.connect_requested.connect(func(h: String, p: int, tok: String) -> void:
		_token = tok
		_link.connect_to(h, p)
	)
	_lobby.select_ship_requested.connect(func(sid: String) -> void:
		if _in_persistent_mode() and _pu_client != null:
			_pu_client.switch_ship(sid)
		else:
			_target_ship = sid
			_send("select_ship", {"ship_id": sid}, _key_id)
	)
	_lobby.seat_toggle_requested.connect(func(st: String, claim: bool) -> void:
		if _in_persistent_mode() and _pu_client != null:
			if claim:
				_pu_client.claim_seat(st)
			else:
				_pu_client.release_seat(st)
		else:
			_send("claim" if claim else "release", {"seat": st}, _key_id)
	)
	_lobby.watch_officer_requested.connect(func(st: String, en: bool, doc: String) -> void:
		if _in_persistent_mode() and _pu_client != null:
			_pu_client.send_watch_officer(st, en, doc)
		else:
			_send("watch_officer", {"seat": st, "enabled": en, "doctrine": doc}, _key_id)
	)
	_lobby.ready_toggled.connect(func(rdy: bool) -> void:
		if _in_persistent_mode() and _pu_client != null:
			_pu_client.set_lobby_ready(rdy)
		else:
			_send("lobby_ready", {"ready": rdy}, _key_id)
	)
	if _lobby.has_signal("handoff_action_requested"):
		_lobby.handoff_action_requested.connect(func(act: String, st: String, tgt: String) -> void:
			if _in_persistent_mode() and _pu_client != null:
				_pu_client.send_handoff(act, st, tgt)
		)
	if _lobby.has_signal("grant_action_requested"):
		_lobby.grant_action_requested.connect(func(act: String, acct: String, role_or_gid: String) -> void:
			if _in_persistent_mode() and _pu_client != null:
				if act == "add":
					_pu_client.grant_ship_role(acct, role_or_gid)
				elif act == "revoke":
					_pu_client.revoke_ship_grant(role_or_gid)
		)
	_lobby.closed_requested.connect(_restore_tactical_after_lobby)
	shipos_layer.add_child(_lobby)

	_helm_nav = HelmNavPanel.new()
	_helm_nav.heading_requested.connect(func(hdg: float, pit: float, rol: float) -> void:
		_pilot.clear_demand()
		_last_demand = {}
		_send("set_heading", {"heading_deg": hdg, "pitch_deg": pit, "roll_deg": rol}, _key_id)
	)
	_helm_nav.assist_preset_requested.connect(func(mode: String, tid: Variant) -> void:
		_send_assist(mode, tid)
	)
	_helm_nav.hard_flip_requested.connect(func(countdown_s: float) -> void:
		_trigger_hard_flip(countdown_s)
	)
	_helm_nav.abort_requested.connect(func() -> void:
		if _in_persistent_mode():
			_pu_client.abort_assist()
		else:
			_send("abort_assist", {}, _key_id)
	)
	_helm_nav.sas_toggle_requested.connect(func() -> void:
		var cur_sas: bool = _buffer.latest.get("sas_enabled", true)
		_send("sas", {"enabled": not cur_sas}, _key_id)
	)
	_helm_nav.juice_requested.connect(func() -> void:
		if _in_persistent_mode():
			_pu_client.send_engineering_action("inject_juice", {})
		else:
			_send("engineering", {"action": "inject_juice", "params": {}}, _key_id)
	)
	shipos_layer.add_child(_helm_nav)

	_helm_plot = HelmPlotPanel.new()
	_helm_plot.course_requested.connect(func(payload: Dictionary) -> void:
		if bool(payload.get("execute", false)):
			_pilot.clear_demand()
			_last_demand = {}
		_send("plot_course", payload, _key_id)
	)
	_helm_plot.target_selected.connect(func(tid: String) -> void:
		_set_selected_target(tid)
		_notify("TARGET: %s" % tid.to_upper(), 1_400_000)
	)
	_helm_plot.ping_requested.connect(func() -> void:
		if _in_persistent_mode():
			_pu_client.trigger_sensor_ping()
		else:
			_send("ops", {"action": "sensor_ping", "params": {}}, _key_id)
	)
	_helm_plot.c2_response_requested.connect(func(oid: String, dec: String) -> void:
		if _in_persistent_mode():
			_pu_client.send_c2_response(oid, dec)
			return
		_send("c2_response", {"order_id": oid, "decision": dec}, _key_id)
	)
	_helm_plot.expand_holotable_requested.connect(_toggle_holotable)
	shipos_layer.add_child(_helm_plot)

	_dock_scope = DockingScope.new()
	_dock_scope.visible = false
	shipos_layer.add_child(_dock_scope)

	_orientation_pip = OrientationGhostPiP.new()
	_orientation_pip.visible = false
	shipos_layer.add_child(_orientation_pip)

	var cic_layer := CanvasLayer.new()
	cic_layer.layer = 16
	add_child(cic_layer)
	_cic_holotable = CicHolotableOverlay.new()
	_cic_holotable.visible = false
	_cic_holotable.target_selected.connect(func(tid: String) -> void:
		_set_selected_target(tid)
		_notify("TARGET: %s" % ReadoutLabels.contact_name(tid), 1_400_000)
	)
	_cic_holotable.course_coord_picked.connect(func(sim_pos: Vector3, add_wp: bool) -> void:
		if _helm_plot != null:
			if add_wp and _helm_plot._via_waypoints.size() < 4:
				_helm_plot._via_waypoints.push_back([sim_pos.x, sim_pos.y, sim_pos.z])
			else:
				_helm_plot._use_custom_xyz = true
				_helm_plot._custom_dest = sim_pos
				_helm_plot._sync_dest_ui()
			_send("plot_course", _helm_plot.build_payload(false), _key_id)
	)
	_cic_holotable.cic_pin_requested.connect(func(payload: Dictionary) -> void:
		if _in_persistent_mode():
			_pu_client.send_cic_pin(payload)
		else:
			_send("cic_pin", payload, _key_id)
		var p_act := str(payload.get("action", "add")).to_upper()
		_notify("CIC PIN: %s" % ("CLEARED" if p_act == "CLEAR" else str(payload.get("label", "MARK"))), 1_400_000)
	)
	_cic_holotable.ops_action_requested.connect(func(act: String, params: Dictionary) -> void:
		if _in_persistent_mode():
			_pu_client.send_ops_action(act, params)
			return
		if _link.online and not _stale:
			_send("ops", {"action": act, "params": params}, _key_id)
	)
	_cic_holotable.tactical_action_requested.connect(_send_tactical)
	_cic_holotable.seat_claim_requested.connect(func(seat: String) -> void:
		if _in_persistent_mode():
			_pu_client.claim_seat(seat)
			return
		if _link.online and not _stale:
			_send("claim", {"seat": seat}, _key_id)
	)
	_cic_holotable.alert_ack_requested.connect(func() -> void:
		if _link.online and not _stale:
			_send("alert_ack", {"target": "all"}, _key_id)
	)
	_cic_holotable.bridge_view_requested.connect(func() -> void:
		if _in_persistent_mode():
			set_pu_context("BRIDGE")
	)
	_cic_holotable.orbital_mode_changed.connect(func(en: bool) -> void:
		if _in_persistent_mode() and _cic_holotable.visible:
			_pu_context = "ORBITAL" if en else "TACTICAL"
			if _pu_client != null:
				_pu_client.set_bridge_active(not en)
			_sync_cic_panels()
	)
	_cic_holotable.closed.connect(_on_cic_closed)
	cic_layer.add_child(_cic_holotable)

	# PU-07/PU-14: Live Godot Persistent Universe WS+REST client bound to 3D Bridge, Orbital Map & 3D Tactical CIC
	_pu_client = PuClient.new()
	add_child(_pu_client)
	_pu_client.flight_snapshot_updated.connect(_on_pu_flight_snapshot)
	_pu_client.command_acknowledged.connect(_on_pu_command_ack)
	_pu_client.state_updated.connect(func(snap: Dictionary) -> void:
		if _cic_holotable != null:
			_cic_holotable.update_orbital_snapshot(snap)
			if _pu_client.active:
				var pname := str(snap.get("principal_name", snap.get("principal_role", "CREW"))).to_upper()
				var sid := str(snap.get("ship_id", "HESPER_01")).to_upper()
				var lc := str(snap.get("lifecycle", "RUNNING"))
				var r_arr: Array = snap.get("position_m", [700000.0, 0.0, 0.0])
				var v_arr: Array = snap.get("velocity_mps", [0.0, 0.0, 0.0])
				var r_km := Vector3(float(r_arr[0]), float(r_arr[1]), float(r_arr[2])).length() / 1000.0
				var v_mps := Vector3(float(v_arr[0]), float(v_arr[1]), float(v_arr[2])).length()
				var role_txt := ("%s · %s · %s" % [pname, sid, lc]) if str(snap.get("auth_error", "")).is_empty() else "AUTH ERROR (401)"
				var frame_s := str(snap.get("frame_id", "BCI:ceres"))
				var b_parts := frame_s.split(":")
				var b_id := b_parts[1] if b_parts.size() >= 2 else "ceres"
				var bodies_d: Dictionary = ((snap.get("catalogue", {}) as Dictionary).get("bodies", {}) as Dictionary)
				var b_name := str((bodies_d.get(b_id, {}) as Dictionary).get("name", b_id)).to_upper()
				var stat_txt := "%s SECTOR · R %.1f km · V %.1f m/s · MODE %s" % [b_name, r_km, v_mps, str(snap.get("fidelity", "DOCKED"))]
				_cic_holotable.update_persistent_header(role_txt, stat_txt)
		if _mobile_hud != null:
			_mobile_hud.update_orbital_state(snap)
	)
	_pu_client.status_message.connect(func(msg: String, is_err: bool) -> void:
		if _cic_holotable != null and _cic_holotable.orbital_panel != null and _cic_holotable.orbital_panel.has_method("set_feedback"):
			_cic_holotable.orbital_panel.set_feedback(msg, is_err)
		if _main_menu != null and _main_menu.visible:
			_main_menu.set_launch_status(msg, is_err)
		if _mobile_hud != null:
			_mobile_hud.set_status_text(msg, is_err)
	)
	_pu_client.connection_changed.connect(func(online: bool, lifecycle: String) -> void:
		if _cic_holotable != null and _pu_client.active:
			_cic_holotable.update_persistent_header(
				("PERSISTENT UNIVERSE · " + lifecycle) if online else "PERSISTENT UNIVERSE · OFFLINE",
				""
			)
	)
	if _cic_holotable.orbital_panel != null:
		var op: Control = _cic_holotable.orbital_panel
		op.plan_compute_requested.connect(func(dest: String) -> void:
			var bid := ""
			if op.has_method("selected_station_id") and op.has_method("selected_berth_id") and dest == op.selected_station_id():
				bid = op.selected_berth_id()
			var arr_m: String = op.selected_arrival_mode() if op.has_method("selected_arrival_mode") else "DOCK"
			_pu_client.compute_plans(dest, bid, arr_m)
		)
		if op.has_signal("comms_send_requested"):
			op.comms_send_requested.connect(func(tgt: String, msg: String) -> void:
				_pu_client.send_comms(tgt, msg)
			)
		if op.has_signal("contract_accept_requested"):
			op.contract_accept_requested.connect(func(cid: String) -> void:
				_pu_client.accept_contract(cid)
			)
		if op.has_signal("contract_cancel_requested"):
			op.contract_cancel_requested.connect(func(cid: String) -> void:
				_pu_client.cancel_contract(cid)
			)
		if op.has_signal("standing_enroll_requested"):
			op.standing_enroll_requested.connect(func(sid: String) -> void:
				_pu_client.enroll_standing_contract(sid)
			)
		if op.has_signal("bounty_accept_requested"):
			op.bounty_accept_requested.connect(func(bid: String) -> void:
				_pu_client.accept_bounty(bid)
			)
		if op.has_signal("bounty_cancel_requested"):
			op.bounty_cancel_requested.connect(func(bid: String) -> void:
				_pu_client.cancel_bounty(bid)
			)
		if op.has_signal("commission_replacement_requested"):
			op.commission_replacement_requested.connect(func(st_id: String) -> void:
				_pu_client.commission_replacement(st_id)
			)
		if op.has_signal("trade_action_requested"):
			op.trade_action_requested.connect(func(act: String, extra: Dictionary) -> void:
				_pu_client.trade_action(act, extra)
			)
		op.destination_selected.connect(func(sid: String, _bid: String) -> void:
			_pu_client.fetch_station_services(sid)
			_pu_client.fetch_trade_data(sid)
		)
		op.candidate_selected.connect(func(pid: String) -> void: _pu_client.fetch_trajectory(pid))
		op.plan_approve_requested.connect(func(pid: String, ch: String) -> void: _pu_client.approve_plan(pid, ch))
		op.plan_action_requested.connect(func(act: String) -> void: _pu_client.plan_action(act))
		op.career_refuel_requested.connect(func(kg: float) -> void: _pu_client.request_service("refuel_main", kg))
		op.station_service_requested.connect(func(svc: String) -> void:
			if svc == "refuel_main_full":
				_pu_client.request_service("refuel_main", 10000.0)
			elif svc == "refuel_rcs":
				_pu_client.request_service("refuel_rcs", 30.0)
			elif svc == "rearm_weapons":
				_pu_client.request_service("rearm_weapons", 0.0)
			else:
				_pu_client.request_service(svc)
		)
		if op.has_signal("advance_milestone_requested"):
			op.advance_milestone_requested.connect(func(ms: String) -> void: _pu_client.advance_to_milestone(ms))
		if op.has_signal("crew_ops_action_requested"):
			op.crew_ops_action_requested.connect(func(p: Dictionary) -> void: _pu_client.crew_ops_action(p))
		if op.has_signal("company_action_requested"):
			op.company_action_requested.connect(func(p: Dictionary) -> void: _pu_client.company_action(p))
		if op.has_signal("passenger_action_requested"):
			op.passenger_action_requested.connect(func(p: Dictionary) -> void: _pu_client.passenger_action(p))
		if op.has_signal("fleet_ops_action_requested"):
			op.fleet_ops_action_requested.connect(func(p: Dictionary) -> void: _pu_client.fleet_ops_action(p))
		if op.has_signal("drive_refit_requested"):
			op.drive_refit_requested.connect(func(drv: String) -> void: _pu_client.refit_drive(drv))
		if op.has_signal("loadout_refit_requested"):
			op.loadout_refit_requested.connect(func(lid: String) -> void: _pu_client.refit_loadout(lid))
		if op.has_signal("purchase_ship_requested"):
			op.purchase_ship_requested.connect(func(hid: String, drv: String) -> void: _pu_client.purchase_ship(hid, drv))
		if op.has_signal("hangar_transfer_requested"):
			op.hangar_transfer_requested.connect(func(act: String, cid: String, amt: float) -> void: _pu_client.hangar_transfer(act, cid, amt))
		if op.has_signal("refinery_start_requested"):
			op.refinery_start_requested.connect(func(rid: String, b_cnt: int) -> void: _pu_client.start_refinery_job(rid, b_cnt))
		if op.has_signal("refinery_cancel_requested"):
			op.refinery_cancel_requested.connect(func(jid: String) -> void: _pu_client.cancel_refinery_job(jid))
		if op.has_signal("charter_action_requested"):
			op.charter_action_requested.connect(func(p: Dictionary) -> void: _pu_client.manage_charter(p))
		if op.has_signal("wallet_transfer_requested"):
			op.wallet_transfer_requested.connect(func(dst: String, cr: float, memo: String) -> void: _pu_client.transfer_credits(dst, cr, memo))
		if op.has_signal("rendezvous_requested"):
			op.rendezvous_requested.connect(func(tid: String, adv: bool) -> void: _pu_client.request_rendezvous(tid, true, adv))
		if op.has_signal("ambient_events_action_requested"):
			op.ambient_events_action_requested.connect(func(p: Dictionary) -> void: _pu_client.configure_ambient_events(p))
		if op.has_signal("crisis_trigger_requested"):
			op.crisis_trigger_requested.connect(func(kind: String) -> void: _pu_client.trigger_crisis(kind))
		op.clock_rate_requested.connect(func(rate: int) -> void: _pu_client.set_clock_rate(rate))
		if op.has_signal("career_profile_requested"):
			op.career_profile_requested.connect(func(profile_id: String) -> void: _pu_client.set_career_profile(profile_id))
		op.recovery_preview_requested.connect(func(mode: String) -> void: _pu_client.preview_recovery(mode, 60.0))
		op.recovery_commit_requested.connect(func() -> void: _pu_client.commit_recovery())
		op.resync_tokens_requested.connect(func() -> void: _pu_client.resync_local_tokens())
		op.standing_orders_changed.connect(func(orders: Dictionary) -> void: _pu_client.update_standing_orders(orders))
		op.helm_seat_toggled.connect(func(claim: bool) -> void: _pu_client.toggle_helm_seat(claim))
		op.open_web_requested.connect(func() -> void:
			var frag := "token=%s&ship=%s" % [
				_pu_client.account_token.uri_encode(),
				_pu_client.ship_id.uri_encode(),
			]
			if not _pu_client.admin_token.is_empty():
				frag += "&admin_token=%s" % _pu_client.admin_token.uri_encode()
			OS.shell_open("%s/universe#%s" % [_pu_client.server_url, frag])
		)
		op.return_to_menu_requested.connect(_exit_persistent_to_menu)
		if op.has_signal("ship_switch_requested"):
			op.ship_switch_requested.connect(func(new_sid: String) -> void:
				if _pu_client != null and _in_persistent_mode():
					_pu_client.switch_ship(new_sid)
			)
		if op.has_signal("fly_bridge_requested"):
			op.fly_bridge_requested.connect(func() -> void:
				if _in_persistent_mode():
					set_pu_context("BRIDGE")
			)
		if op.has_signal("pu_audio_toggled"):
			op.pu_audio_toggled.connect(func(enabled: bool) -> void:
				if _view != null and _view.sound_engine != null and _view.sound_engine.has_method("set_pu_audio_enabled"):
					_view.sound_engine.set_pu_audio_enabled(enabled)
			)
		if op.has_signal("pu_audio_cue_requested"):
			op.pu_audio_cue_requested.connect(func(cue_kind: String) -> void:
				if _view != null and _view.sound_engine != null and _view.sound_engine.has_method("play_pu_cue"):
					_view.sound_engine.play_pu_cue(cue_kind)
			)
		if op.has_signal("story_arc_start_requested"):
			op.story_arc_start_requested.connect(func(aid: String) -> void: _pu_client.start_story_arc(aid))
		if op.has_signal("story_arc_choice_requested"):
			op.story_arc_choice_requested.connect(func(aid: String, cid: String) -> void: _pu_client.choose_story_arc_option(aid, cid))
		if op.has_signal("story_arc_claim_requested"):
			op.story_arc_claim_requested.connect(func(aid: String, cid: String) -> void: _pu_client.claim_story_arc_reward(aid, cid))
		if op.has_signal("career_opener_action_requested"):
			op.career_opener_action_requested.connect(func(act: String) -> void: _pu_client.career_opener_action(act))
		if op.has_signal("payoff_ack_requested"):
			op.payoff_ack_requested.connect(func(cid: String) -> void: _pu_client.ack_atmosphere_payoff(cid))
		if op.has_signal("uat_feedback_requested"):
			op.uat_feedback_requested.connect(func() -> void:
				if _uat_feedback != null:
					_uat_feedback.enter_pick_mode()
			)
		if op.has_signal("uat_checklist_requested"):
			op.uat_checklist_requested.connect(func() -> void:
				if _uat_checklist != null:
					_uat_checklist.toggle_open()
			)
		if op.has_signal("hail_reply_requested"):
			op.hail_reply_requested.connect(func(hid: String, cid: String) -> void:
				if _in_persistent_mode() and _pu_client != null:
					_pu_client.reply_hail(hid, cid)
			)
		if op.has_signal("black_box_decode_requested"):
			op.black_box_decode_requested.connect(func(bid: String) -> void:
				if _in_persistent_mode() and _pu_client != null:
					_pu_client.decode_black_box(bid)
			)

	_uat_feedback = UatFeedbackOverlay.new()
	_uat_feedback.set_context_provider(func() -> Dictionary:
		var st_d: Dictionary = _pu_client.latest_raw_state if _pu_client != null else {}
		var orb_d: Dictionary = st_d.get("orbital_state", {}) if st_d.get("orbital_state") is Dictionary else {}
		return {
			"surface": "godot_pu" if _in_persistent_mode() else "godot_standalone",
			"ship_id": _pu_client.ship_id if (_pu_client != null and _in_persistent_mode()) else str(_buffer.latest.get("ship_id", "")),
			"frame_id": str(orb_d.get("frame_id", st_d.get("frame_id", ""))),
			"docked_station_id": str(st_d.get("docked_station_id", "")),
			"ui_mode": "persistent" if _in_persistent_mode() else "flight",
			"sim_time_s": float(st_d.get("sim_time_s", _buffer.latest.get("sim_time_s", 0.0))),
		}
	)
	_uat_feedback.set_pu_submitter(func(payload: Dictionary) -> bool:
		if _pu_client != null and _in_persistent_mode() and _pu_client.active:
			_pu_client.submit_uat_feedback(payload)
			return true
		return false
	)
	_uat_feedback.feedback_submitted.connect(func(payload: Dictionary) -> void:
		if _uat_checklist != null:
			_uat_checklist.mark_pin_submitted(str(payload.get("uat_step_id", "")))
	)
	add_child(_uat_feedback)

	_uat_checklist = UatChecklistDrawer.new()
	_uat_checklist.set_context_provider(func() -> Dictionary:
		var st_d: Dictionary = _pu_client.latest_raw_state if _pu_client != null else {}
		var op_d: Control = _cic_holotable.orbital_panel if (_cic_holotable != null and _cic_holotable.orbital_panel != null) else null
		var ap_d: Dictionary = st_d.get("active_plan", {}) if st_d.get("active_plan") is Dictionary else {}
		var sa_d: Dictionary = _pu_client.latest_story_arcs if (_pu_client != null and _pu_client.latest_story_arcs is Dictionary) else {}
		var act_sa: Variant = sa_d.get("active_arc")
		var ctrs: Array = _pu_client.latest_contracts if (_pu_client != null and _pu_client.latest_contracts is Array) else []
		var my_sid: String = str(_pu_client.ship_id) if _pu_client != null else ""
		var has_my_ctr := false
		for cv in ctrs:
			if cv is Dictionary and str((cv as Dictionary).get("assigned_ship_id", "")) == my_sid and str((cv as Dictionary).get("status", "")) in ["RESERVED", "ACCEPTED", "IN_PROGRESS"]:
				has_my_ctr = true
				break
		var sy_box: Control = op_d.find_child("PuShipyardVisualBox", true, false) as Control if op_d != null else null
		var fl_box: Control = op_d.find_child("PuFleetOverviewBox", true, false) as Control if op_d != null else null
		return {
			"signed_in": _pu_client != null and _pu_client.active and not _pu_client.account_token.is_empty(),
			"ship_id": my_sid,
			"pu_ui_mode": str(op_d._ui_mode) if op_d != null else "simple",
			"has_candidates": _pu_client != null and not _pu_client.latest_candidates.is_empty(),
			"has_active_plan": not ap_d.is_empty() and not (str(ap_d.get("status", "IDLE")).to_upper() in ["IDLE", "COMPLETED", "ABORTED"]),
			"has_active_contract": has_my_ctr,
			"has_active_story": act_sa is Dictionary and not (act_sa as Dictionary).is_empty(),
			"fleet_count": _pu_client.available_ships.size() if _pu_client != null else 0,
			"shipyard_open": sy_box != null and sy_box.visible,
			"fleet_open": fl_box != null and fl_box.visible,
		}
	)
	_uat_checklist.set_session_submitter(func(payload: Dictionary) -> bool:
		if _pu_client != null and _in_persistent_mode() and _pu_client.active:
			_pu_client.submit_uat_session(payload)
			return true
		return false
	)
	_uat_checklist.flag_step_requested.connect(func(step_id: String) -> void:
		if _uat_feedback != null:
			_uat_feedback.enter_pick_mode(step_id)
	)
	add_child(_uat_checklist)
	var cmd_args := OS.get_cmdline_args() + OS.get_cmdline_user_args()
	if "--uat" in cmd_args:
		_uat_checklist.set_open(true)

	_replay_theatre = ReplayTheatre.new()
	_replay_theatre.bind_view(_view)
	_replay_theatre.exited_to_menu.connect(func() -> void:
		if _main_menu != null:
			_main_menu.visible = true
	)
	shipos_layer.add_child(_replay_theatre)

	var menu_layer := CanvasLayer.new()
	menu_layer.layer = 20
	add_child(menu_layer)
	_main_menu = MainMenu.new()
	_main_menu.visible = false
	_main_menu.launch_local_requested.connect(_start_embedded_server)
	_main_menu.join_persistent_requested.connect(_enter_persistent_universe)
	_main_menu.join_remote_requested.connect(func(cfg: Dictionary) -> void:
		var r_host := str(cfg.get("host", "127.0.0.1")).strip_edges()
		var r_port := int(cfg.get("port", 0))
		if r_host.is_empty() or r_port not in range(1, 65536):
			_main_menu.set_launch_status("Enter a valid server host and port (1-65535).", true)
			return
		_stop_embedded_server()
		_buffer.clear()
		_displayed = {}
		_seen_link = false
		_stale = false
		_wait_for_cut = false
		_link.host = r_host
		_link.port = r_port
		_token = str(cfg.get("token", ""))
		_station = str(cfg.get("station", "helm"))
		_tactical.visible = _station == "tactical"
		_layout_companion_panels()
		_main_menu.visible = false
		_link.reconnect()
	)
	_main_menu.replay_requested.connect(func(trace_path: String) -> void:
		if _replay_theatre != null and _replay_theatre.load_trace(trace_path):
			_main_menu.visible = false
			_layout_cic_panels()
		else:
			_notify("Cannot load replay trace: %s" % trace_path, 3_000_000)
	)
	_main_menu.quit_requested.connect(func() -> void: _leave(0))
	menu_layer.add_child(_main_menu)

	_pause_menu = _build_pause_menu()
	_pause_menu.visible = false
	menu_layer.add_child(_pause_menu)

	var all_cli := OS.get_cmdline_args() + OS.get_cmdline_user_args()
	var mob_opt := str(options.get("mobile-ui", "")).to_lower()
	_mobile_mode = OS.has_feature("mobile") or (mob_opt in ["1", "true", "yes", "on"]) or ("--mobile-ui" in all_cli and mob_opt not in ["0", "false", "no", "off"])
	if _mobile_mode:
		_pu_client.use_mobile_sessions = true
		Input.emulate_mouse_from_touch = true
		if _view != null:
			_view.set_mobile_performance_mode(true)
			_view.camera_mode = "ORBIT_EXTERIOR"
		_mobile_hud = MobilePuHud.new()
		add_child(_mobile_hud)
		_mobile_hud.bind(_pu_client, _view, _cic_holotable.orbital_panel)
		get_tree().quit_on_go_back = false
		_mobile_hud.connect_requested.connect(func(s_url: String, tok: String, s_id: String) -> void:
			_enter_persistent_universe({"server_url": s_url, "account_token": tok, "ship_id": s_id})
		)
		_mobile_hud.disconnect_requested.connect(_exit_persistent_to_menu)
		_mobile_hud.open_menu_requested.connect(func() -> void:
			if _pause_menu != null:
				_pause_menu.visible = not _pause_menu.visible
		)
		if _mobile_hud.has_signal("uat_feedback_requested"):
			_mobile_hud.uat_feedback_requested.connect(func() -> void:
				if _uat_feedback != null:
					_uat_feedback.enter_pick_mode()
			)
		_mobile_hud.action_requested.connect(func(action_id: String, payload: Dictionary) -> void:
			match action_id:
				"arm":
					_claim_or_arm()
				"assist":
					var m := str(payload.get("mode", "")).to_upper()
					if m == "HARD_FLIP_BURN":
						_trigger_hard_flip(0.0)
					elif m == "KILL_VELOCITY":
						_send_assist("KILL_VELOCITY", null)
					elif m == "ALIGN_TARGET":
						_send_assist("ALIGN_TARGET", _active_target(""))
					elif m == "DOCK_ALIGN":
						_send_assist("DOCK_ALIGN", _active_target(str(_buffer.latest.get("berth_id", ""))))
				"hard_cut":
					_key_id += 1
					_suspend("Mobile Hard Cut", _key_id)
					_notify("PU HARD CUT LATCHED", 1_600_000)
				"cycle_cam":
					_cycle_camera_view()
				"double_tap_lock":
					if _view != null:
						var lbl: String = _view.reset_orbit_camera_to_target(_buffer.display_pose(Time.get_ticks_usec()), _buffer.latest)
						_notify("EXTERIOR CAM · %s" % lbl, 1_400_000)
		)

	_cic_dock = HBoxContainer.new()
	_cic_dock.visible = false
	_cic_dock.add_theme_constant_override("separation", 4)
	_cic_dock.theme = ExpanseTheme.build_theme()
	for pair in [
		["MENU", "menu", "settings_gear"],
		["NAV", "cic", "helm_nav"], ["CIC [\\]", "holo", "target_lock"], ["PIP", "pip", "boresight"],
		["ENG", "eng", "reactor"], ["OPS", "ops", "target_lock"],
		["TAC", "tac", "watch_officer"],
		["CMD", "cmd", "command_c2"], ["COM", "comms", "comms_hail"], ["LBY", "lobby", "watch_officer"],
		["SOS", "shipos", "bus_power"], ["HOT", "hotas", "vkb_stick"],
		["SHTR", "shutter", "bus_power"], ["WALL", "wall", "camera_eye"],
		["CAM", "cam", "camera_eye"], ["MSN", "mission", "comms_hail"], ["HUD", "hud", "boresight"], ["?", "inspect", "boresight"],
	]:
		var btn := Button.new()
		btn.text = pair[0]
		btn.tooltip_text = {
			"cic": "Navigation panels [F11]", "holo": "Full-screen 3D CIC command seat [\\]", "pip": "Nose and travel inset",
			"eng": "Engineering [F6]", "ops": "Operations [F7]", "cmd": "Command [F12]",
			"comms": "Communications", "lobby": "Crew lobby", "shipos": "ShipOS terminal [F1]",
			"hotas": "Stick settings [F8]", "shutter": "Bridge shutters", "wall": "Camera wall",
			"cam": "Change camera [C]", "mission": "Mission briefing & ship situation [Alt+M]", "hud": "Change display detail [V]", "inspect": "Explain an instrument [?]",
		}.get(pair[1], pair[0])
		btn.focus_mode = Control.FOCUS_NONE
		btn.add_theme_font_size_override("font_size", 10)
		var ic := ExpanseTheme.icon(str(pair[2]), 0.58)
		if ic != null:
			btn.icon = ic
			btn.expand_icon = false
		var tag: String = pair[1]
		btn.pressed.connect(func() -> void: _handle_dock_action(tag))
		_cic_dock.add_child(btn)
		_dock_btns[tag] = btn
		if tag == "tac":
			btn.visible = false
			btn.focus_mode = Control.FOCUS_ALL
			btn.tooltip_text = "Tactical operations [Alt+F7]"
	_cut_guard = TactileWidgets.GuardedSwitch.new("CUT", Color("ff4c44"), "cut_power")
	_cut_guard.triggered.connect(func() -> void:
		if _in_persistent_mode():
			_suspend("Guarded Master Cut", _key_id)
			_notify("GUARDED MASTER CUT SENT", 1_600_000)
			return
		_pilot.clear_demand()
		_last_demand = {}
		_send("cut", {}, _key_id)
		_notify("GUARDED MASTER CUT SENT", 1_600_000)
	)
	_cic_dock.add_child(_cut_guard)
	shipos_layer.add_child(_cic_dock)

	_shakedown_bar = HBoxContainer.new()
	_shakedown_bar.visible = false
	_shakedown_bar.add_theme_constant_override("separation", 6)
	_shakedown_bar.theme = ExpanseTheme.build_theme()
	_shakedown_cal_btn = Button.new()
	_shakedown_cal_btn.text = "Check display"
	_shakedown_cal_btn.focus_mode = Control.FOCUS_NONE
	_shakedown_cal_btn.add_theme_font_size_override("font_size", 10)
	_shakedown_cal_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_shakedown_cal_btn.pressed.connect(func() -> void: _send("shakedown", {"action": "ack_cal"}, _key_id))
	_shakedown_bar.add_child(_shakedown_cal_btn)
	var skip_btn := Button.new()
	skip_btn.text = "Skip lesson"
	skip_btn.tooltip_text = "Move on without marking this lesson as passed."
	skip_btn.focus_mode = Control.FOCUS_NONE
	skip_btn.add_theme_font_size_override("font_size", 10)
	skip_btn.add_theme_color_override("font_color", Color("ffb275"))
	skip_btn.pressed.connect(func() -> void: _send("shakedown", {"action": "skip_gate"}, _key_id))
	_shakedown_bar.add_child(skip_btn)
	var replay_btn := Button.new()
	replay_btn.text = "Retry lesson"
	replay_btn.tooltip_text = "Restart this lesson from your current position and speed."
	replay_btn.focus_mode = Control.FOCUS_NONE
	replay_btn.add_theme_font_size_override("font_size", 10)
	replay_btn.add_theme_color_override("font_color", Color("8de4dd"))
	replay_btn.pressed.connect(func() -> void: _send("shakedown", {"action": "replay_gate"}, _key_id))
	_shakedown_bar.add_child(replay_btn)
	_shakedown_mode_btn = Button.new()
	_shakedown_mode_btn.text = "Cadet"
	_shakedown_mode_btn.tooltip_text = "Cadet introduces instruments gradually. Qualified shows all instruments. Veteran hides lessons."
	_shakedown_mode_btn.focus_mode = Control.FOCUS_NONE
	_shakedown_mode_btn.add_theme_font_size_override("font_size", 10)
	_shakedown_mode_btn.add_theme_color_override("font_color", Color("b3a1de"))
	_shakedown_mode_btn.pressed.connect(func() -> void:
		var shk_v: Variant = _buffer.latest.get("shakedown")
		var cur_m := str((shk_v as Dictionary).get("mode", "CADET")).to_upper() if shk_v is Dictionary else "CADET"
		var next_m := "QUALIFIED" if cur_m == "CADET" else ("VETERAN" if cur_m == "QUALIFIED" else "CADET")
		_send("shakedown", {"action": "set_mode", "mode": next_m}, _key_id)
	)
	_shakedown_bar.add_child(_shakedown_mode_btn)
	_shakedown_mute_btn = Button.new()
	_shakedown_mute_btn.text = "HINTS: ON"
	_shakedown_mute_btn.focus_mode = Control.FOCUS_NONE
	_shakedown_mute_btn.add_theme_font_size_override("font_size", 10)
	_shakedown_mute_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_shakedown_mute_btn.pressed.connect(func() -> void:
		if _contextual_guide != null:
			_contextual_guide.set_hints_muted(not _contextual_guide.hints_muted)
			_sync_cic_panels()
	)
	_shakedown_bar.add_child(_shakedown_mute_btn)
	shipos_layer.add_child(_shakedown_bar)

	var guide_layer := CanvasLayer.new()
	guide_layer.layer = 12
	add_child(guide_layer)
	_contextual_guide = ContextualGuide.new()
	_contextual_guide.inspector_requested.connect(func() -> void:
		if _instrument_inspector != null:
			_instrument_inspector.set_active(true)
			_sync_cic_panels()
	)
	_contextual_guide.mute_toggled.connect(func(m: bool) -> void:
		if _view != null:
			_view.ghost_hints_enabled = not m
		_notify("SPOTLIGHT HINTS: %s" % ("MUTED" if m else "ON"), 1_200_000)
	)
	guide_layer.add_child(_contextual_guide)

	var insp_layer := CanvasLayer.new()
	insp_layer.layer = 15
	add_child(insp_layer)
	_instrument_inspector = InstrumentInspector.new()
	_instrument_inspector.closed.connect(func() -> void: _sync_cic_panels())
	insp_layer.add_child(_instrument_inspector)
	if _main_menu.settings_panel != null:
		_main_menu.settings_panel.settings_changed.connect(_apply_ui_settings)
		_apply_ui_settings(_main_menu.settings_panel.config)
	if _main_menu.hotas_wizard != null:
		_main_menu.hotas_wizard.bind(_pilot)
	_layout_cic_panels()
	_link.opened.connect(_on_hello)
	_link.closed.connect(_on_closed)
	_link.snapshot_received.connect(_on_snapshot)
	_link.acknowledged.connect(_on_ack)
	_link.event_received.connect(_on_server_event)
	get_window().focus_entered.connect(func() -> void: _set_focus(true))
	get_window().focus_exited.connect(func() -> void: _set_focus(false))
	get_window().close_requested.connect(func() -> void: _leave(0))
	get_window().size_changed.connect(func() -> void:
		_layout_companion_panels()
		_layout_cic_panels()
	)
	Input.joy_connection_changed.connect(_on_device)
	if options.has("host"):
		_link.host = options["host"]
	if options.has("station"):
		_station = options["station"]
		if _station == "engineering":
			_engineering.visible = true
		elif _station == "ops":
			_ops.visible = true
		elif _station == "command":
			_command.visible = true
		elif _station == "tactical":
			_tactical.visible = true
		_layout_companion_panels()
	_layout_cic_panels()
	if options.has("token"):
		_token = options["token"]
	if options.has("ship"):
		_target_ship = options["ship"]
	if options.has("lobby") and _lobby != null:
		_lobby.visible = true
	if _lobby != null:
		_lobby.set_connection_info(_link.host, int(options.get("port", 0)), _token)
	if options.has("device-profile"):
		_pilot.load_profile(options["device-profile"])
	for id in Input.get_connected_joypads():
		_on_device(id, true)
	if options.has("fps"):
		DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
		Engine.max_fps = int(options.fps)
	if options.has("key-script"):
		var ks_res := ResourceLoader.load(KEY_SCRIPT_PATH)
		if ks_res == null:
			push_error("Cannot load KeyScript helper")
			get_tree().quit(2)
			return
		_key_script = ks_res.new()
		if not _key_script.load_steps(options["key-script"], Time.get_ticks_usec()):
			push_error("Cannot load Helm key script")
			get_tree().quit(2)
			return
		_key_script.marker_reached.connect(func(label: String) -> void: _trace("marker", {"marker": label}))
		_key_script.synthetic_focus_changed.connect(_set_focus)
		_key_script.reconnect_requested.connect(_link.reconnect)
		_key_script.capture_requested.connect(_capture)
		_key_script.shipos_requested.connect(func(line: String) -> void:
			_last_shipos_line = line
			_send("shipos", {"line": line})
		)
		_key_script.assist_requested.connect(_send_assist)
		_key_script.engineering_requested.connect(func(act: String, p: Dictionary) -> void: _send("engineering", {"action": act, "params": p}))
		_key_script.ops_requested.connect(func(act: String, p: Dictionary) -> void: _send("ops", {"action": act, "params": p}))
		_key_script.command_requested.connect(func(act: String, p: Dictionary) -> void: _send("command", {"action": act, "params": p}))
		_key_script.tactical_requested.connect(func(action: String, serial: int) -> void:
			if serial >= 0:
				_send_tactical(action, serial)
			elif _cic_holotable != null and _cic_holotable.visible and _cic_holotable.action_available(action):
				_cic_holotable.submit_action(action)
			elif _tactical.visible:
				_tactical.submit_action(action)
		)
		_key_script.watch_officer_requested.connect(func(st: String, en: bool, doc: String) -> void: _send("watch_officer", {"seat": st, "enabled": en, "doctrine": doc}))
		_key_script.standby_requested.connect(func(pol: String) -> void: _send("eng_policy", {"policy": pol}))
		_key_script.chat_requested.connect(func(txt: String) -> void: _send("chat", {"text": txt}))
		_key_script.phrase_requested.connect(func(line: String) -> void: _send("phrase_draft", {"line": line}))
		_key_script.confirm_requested.connect(func(accept: bool) -> void:
			if _shipos != null and _shipos._active_draft_id != null:
				_send("phrase_confirm", {"draft_id": int(_shipos._active_draft_id), "accept": accept})
		)
		_key_script.fire_requested.connect(func() -> void: _send("fire", {}))
		_key_script.cruise_requested.connect(func(r: int) -> void: _send("cruise_skip", {"rate": r}))
		_key_script.service_requested.connect(func(act: String) -> void: _send("service", {"action": act, "params": {}}))
		_key_script.contract_requested.connect(func(cid: String) -> void: _send("contract", {"contract_id": cid}))
		_key_script.dock_requested.connect(func(act: String) -> void: _send(act, {}))
		_key_script.seat_requested.connect(func(act: String, st: String) -> void: _send(act, {"seat": st}))
		_key_script.select_ship_requested.connect(func(sid: String) -> void: _send("select_ship", {"ship_id": sid}))
		_key_script.lobby_ready_requested.connect(func(rdy: bool) -> void: _send("lobby_ready", {"ready": rdy}))
		_key_script.service_transfer_requested.connect(func(pr: Dictionary) -> void: _send("service", {"action": "transfer", "params": pr}))
		_key_script.c2_order_requested.connect(func(pl: Dictionary) -> void: _send("c2_order", pl))
		_key_script.c2_response_requested.connect(func(oid: String, dec: String) -> void: _send("c2_response", {"order_id": oid, "decision": dec}))
		_key_script.hail_reply_requested.connect(func(hid: String, ch: String) -> void: _send("hail_reply", {"hail_id": hid, "choice": ch}))
		_key_script.menu_action_requested.connect(_handle_key_script_menu_action)
		_key_script.panel_tab_requested.connect(func(tab: String) -> void:
			if tab.to_lower() == "comms" and _comms != null:
				_toggle_station_panel("comms")
				return
			if tab in ["tactical", "tactical_heat"] and _tactical != null:
				if not _tactical.visible:
					_toggle_station_panel("tactical")
				if tab == "tactical_heat":
					_tactical.show_heat_history()
				return
			if _engineering != null:
				if tab == "thermal":
					_engineering.update_state(_buffer.latest, _link.online and not _stale)
					if not _engineering.visible:
						_toggle_station_panel("engineering")
				_engineering.set_tab(tab)
				_engineering.visible = true
				if _ops != null:
					_ops.visible = false
				_layout_cic_panels()
				_sync_cic_panels()
		)
		_key_script.finished.connect(_leave)
	_link.port = int(options.get("port", 0))
	if options.has("palette") and _view != null and _view.instruments != null:
		var opt_pal := str(options["palette"])
		_propagate_palette(opt_pal)
	if options.has("replay"):
		var rp := str(options["replay"])
		if not _replay_theatre.load_trace(rp):
			push_error("Cannot load replay trace: %s" % rp)
			get_tree().quit(2)
			return
		_layout_cic_panels()
	elif options.has("pu-url"):
		_enter_persistent_universe({
			"server_url": str(options.get("pu-url", "http://127.0.0.1:8770")),
			"account_token": str(options.get("pu-token", "")),
			"admin_token": str(options.get("pu-admin-token", "")),
			"ship_id": str(options.get("pu-ship", "hesper_01")),
		})
		var req_ctx := str(options.get("pu-context", "bridge" if _mobile_mode else "orbital")).to_upper()
		if req_ctx in ["BRIDGE", "ORBITAL", "TACTICAL"]:
			set_pu_context(req_ctx)
		if _mobile_mode and _mobile_hud != null:
			_mobile_hud.set_active(true, false)
	elif _mobile_mode and options.get("menu", "0") != "1" and not options.has("key-script"):
		if _main_menu != null:
			_main_menu.visible = false
		if _view != null and _view.has_method("set_cic_obscured"):
			_view.set_cic_obscured(false)
		if _mobile_hud != null:
			_mobile_hud.set_active(true, true)
	elif options.get("menu", "0") == "1" or (_link.port == 0 and not options.has("key-script")):
		if _main_menu != null:
			_main_menu.visible = true
			if options.has("menu-tab"):
				_main_menu.select_tab(str(options["menu-tab"]))
	elif _link.port == 0:
		_notify("Launch local flight lab to connect", 86_400_000_000)


func _process(_delta: float) -> void:
	if _view == null:
		return
	_poll_embedded_server()
	if _replay_theatre != null and _replay_theatre.visible:
		if _key_script != null:
			var rstate := {
				"replay_visible": true,
				"replay_tick": _replay_theatre.current_idx,
				"replay_truth": _replay_theatre.truth_mode,
			}
			_key_script.advance(Time.get_ticks_usec(), rstate)
		return
	if _main_menu != null and _main_menu.visible:
		if _key_script != null:
			var mstate := {
				"menu_visible": true,
				"drydock_visible": _main_menu.drydock != null and _main_menu.drydock.visible,
				"hotas_visible": _main_menu.hotas_wizard != null and _main_menu.hotas_wizard.visible,
				"settings_visible": _main_menu.settings_panel != null and _main_menu.settings_panel.visible,
			}
			_key_script.advance(Time.get_ticks_usec(), mstate)
		return
	var now := Time.get_ticks_usec()
	var in_pu := _in_persistent_mode()
	if not in_pu:
		if _link.online and not _buffer.latest.is_empty() and _buffer.stale(now) and not _stale:
			_stale = true
			if str(_buffer.latest.get("assist_mode", "MANUAL")) == "MANUAL":
				_suspend("Telemetry stale")
			else:
				# Dead-man stale watchdog only cuts live manual thrust; leave active shipboard assist running.
				_pilot.clear_demand()
				_last_demand = {}
				_trace("safety", {"reason": "Telemetry stale"})
		_link.poll(now)
		_apply_sortie_presentation()
	else:
		if _mobile_hud != null and (not _can_send_motion() or not _pu_client.is_helm_holder() or not _pu_client.is_armed()):
			_mobile_hud.clear_flight_touch()
		_stale = not _pu_client.is_online_fresh()
	_refresh(now)
	var active_tgt := _active_target("")
	if not in_pu and _pilot.device_active and _link.version >= 2 and _link.online and _focused and not _buffer.latest.is_empty():
		for hbtn in _pilot.poll_button_presses():
			_dispatch_combat_action(_combat_hotkeys.resolve_hotas_button(hbtn, _buffer.latest, active_tgt, _is_pilot(), now))
	_view.selected_target_id = active_tgt
	_view.instruments.selected_target_id = active_tgt
	var link_online: bool = bool(_pu_client.is_online_fresh()) if in_pu else _link.online
	var pose_time := now
	if _stale or not link_online:
		pose_time = _buffer.received_us + SnapshotBuffer.STALE_US
	var lesson := {} if in_pu else _training_prompt(now, active_tgt)
	var active_rd_rect := Rect2()
	var active_comp_rect := Rect2()
	if not in_pu:
		if _station == "helm":
			for dp in [_tactical, _ops, _engineering, _command, _comms]:
				if dp != null and (dp as Control).visible:
					active_rd_rect = (dp as Control).get_global_rect()
					break
		else:
			var cp_ctrl: Control = _tactical if _station == "tactical" else (_engineering if _station == "engineering" else (_ops if _station == "ops" else _command))
			if cp_ctrl != null and cp_ctrl.visible:
				active_comp_rect = cp_ctrl.get_global_rect()
	var pu_mb := {}
	var pu_ms := {}
	if in_pu and _pu_client != null:
		var pu_pair := _build_pu_mission_overlay()
		pu_mb = pu_pair["brief"]
		pu_ms = pu_pair["status"]
	_view.show_flight(_buffer.display_pose(pose_time), _buffer.latest, {
		"online": link_online and not _buffer.latest.is_empty(),
		"stale": _stale,
		"station": "helm" if in_pu else _station,
		"fullscreen_holo_open": _cic_holotable != null and _cic_holotable.visible,
		"right_drawer_rect": active_rd_rect,
		"companion_panel_rect": active_comp_rect,
		"orientation_inset_rect": _orientation_pip.get_global_rect() if _orientation_pip.visible else Rect2(),
		"cic_dock_rect": _cic_dock.get_global_rect() if (_cic_dock != null and _cic_dock.visible) else Rect2(),
		"helm_nav_rect": _helm_nav.get_global_rect() if (_helm_nav != null and _helm_nav.visible) else Rect2(),
		"helm_plot_rect": _helm_plot.get_global_rect() if (_helm_plot != null and _helm_plot.visible) else Rect2(),
		"shakedown_bar_rect": _shakedown_bar.get_global_rect() if (_shakedown_bar != null and _shakedown_bar.visible) else Rect2(),
		"tactical_drawer_x": _tactical.position.x if _station == "helm" and _tactical.visible else -1.0,
		"action": _next_action(now),
		"lesson": lesson,
		"lesson_feedback": _lesson_feedback if now < _lesson_feedback_until_us else "",
		"lesson_panel_open": _engineering.visible or _ops.visible or _shipos.visible,
		"neutral": _pilot.can_recover(), "cut_pending": _wait_for_cut, "shipos": _shipos.visible,
		"source": "HOTAS" if _pilot.device_active else "KEYBOARD",
		"demand": _pilot.demand(),
		"mapping": _pilot.mapping_label(),
		"activity": _device_activity(),
		"salvo_count": _combat_hotkeys.salvo_count,
		"hotkey_flash_slot": _combat_hotkeys.active_flash_slot(now),
		"mission_card_open": _mission_card_open,
		"camera_toast_until_us": _camera_toast_until_us,
		"pu_mission_brief": pu_mb,
		"pu_mission_status": pu_ms,
	})
	if _engineering != null and _engineering.visible and not _buffer.latest.is_empty():
		_engineering.update_state(_buffer.latest, link_online and not _stale)
	if _ops != null and _ops.visible and not _buffer.latest.is_empty():
		_ops.update_state(_buffer.latest)
	if _command != null and _command.visible and not _buffer.latest.is_empty():
		_command.update_state(_buffer.latest)
	if _tactical != null and _tactical.visible:
		_tactical.update_state(_buffer.latest, _link.online and not _stale and not _buffer.latest.is_empty())
		_tactical.set_camera_label(_view.camera_mode)
	if _comms != null and _comms.visible and not _buffer.latest.is_empty():
		_comms.update_state(_buffer.latest)
	if _lobby != null and _lobby.visible and not _buffer.latest.is_empty():
		_lobby.update_state(_buffer.latest)
	if _shipos != null and not _buffer.latest.is_empty():
		_shipos.update_state(_buffer.latest)
	_sync_cic_panels(lesson)
	if _mobile_mode and _mobile_hud != null:
		if _cic_dock != null:
			_cic_dock.visible = false
		_mobile_hud.update_pose(_buffer.display_pose(pose_time))
		_mobile_hud.update_snapshot(_buffer.latest, link_online and not _stale)
	if _calibration != null and _calibration.visible:
		_calibration.refresh()
	if _key_script != null:
		var state := _displayed.duplicate()
		state["stale"] = _stale
		state["online"] = _link.online
		state["focused"] = _focused
		state["menu_visible"] = false
		state["pause_visible"] = _pause_menu != null and _pause_menu.visible
		state["camera_mode"] = _view.camera_mode
		if not lesson.is_empty():
			state["lesson_action"] = lesson.action
			state["lesson_selected"] = active_tgt
		state["orbit_frame"] = _view.instruments.orbit_frame
		var exercise: Dictionary = _buffer.latest.get("tactical", {})
		state["tactical_step"] = exercise.get("step", 0)
		state["tactical_stage"] = exercise.get("stage", "")
		state["tactical_state"] = exercise.get("state", "")
		state["tactical_serial"] = exercise.get("serial", -1)
		var cic_tac_open: bool = _cic_holotable != null and _cic_holotable.visible and not exercise.is_empty()
		state["cic_visible"] = _cic_holotable != null and _cic_holotable.visible
		if _cic_holotable != null and _cic_holotable.holotable != null:
			state["cic_focus_kind"] = str(_cic_holotable.holotable.focus_kind)
			state["cic_focus_label"] = str(_cic_holotable.holotable.focus_label)
		state["tactical_panel_visible"] = _tactical.visible or cic_tac_open
		state["tactical_ready"] = (_tactical.visible and _tactical.has_available_action()) or (cic_tac_open and _cic_holotable.has_available_action())
		for option in exercise.get("options", []):
			if option is Array and option.size() >= 2:
				var action := str(option[0])
				state["tactical_action_" + action] = (_tactical.visible and _tactical.action_available(action)) or (cic_tac_open and _cic_holotable.action_available(action))
		if _ops != null and _ops._map != null:
			state["map_zoom"] = _ops._map.zoom_idx
		_key_script.advance(now, state)


func _input(event: InputEvent) -> void:
	if _view == null:
		return
	if event is InputEventKey and event.pressed and not event.echo and _uat_feedback != null:
		var uat_kev := event as InputEventKey
		var uat_code := Pilot.event_key(uat_kev)
		if (uat_code == KEY_F12 and uat_kev.alt_pressed) or (uat_code == KEY_F and uat_kev.ctrl_pressed and uat_kev.shift_pressed):
			if _uat_feedback.is_pick_mode():
				_uat_feedback.cancel_pick_mode()
			else:
				_uat_feedback.enter_pick_mode()
			get_viewport().set_input_as_handled()
			return
		if uat_code == KEY_F11 and uat_kev.alt_pressed and _uat_checklist != null:
			_uat_checklist.toggle_open()
			get_viewport().set_input_as_handled()
			return
	if _main_menu != null and _main_menu.visible:
		if event is InputEventKey and event.pressed and not event.echo and Pilot.event_key(event) == KEY_ESCAPE:
			if _main_menu.has_open_subpanel():
				_main_menu.close_subpanels()
				get_viewport().set_input_as_handled()
		return
	if _replay_theatre != null and _replay_theatre.visible:
		if event is InputEventKey and event.pressed and not event.echo and Pilot.event_key(event) == KEY_ESCAPE:
			_replay_theatre.visible = false
			if _main_menu != null:
				_main_menu.visible = true
			get_viewport().set_input_as_handled()
		return
	if _pause_menu != null and _pause_menu.visible:
		if event is InputEventKey and event.pressed and not event.echo and Pilot.event_key(event) == KEY_ESCAPE:
			_pause_menu.visible = false
			get_viewport().set_input_as_handled()
		return
	if _mobile_mode and not OS.has_feature("mobile") and _mobile_hud != null and event.is_action_pressed("ui_cancel", false) and _mobile_hud.close_page():
		get_viewport().set_input_as_handled()
		return
	if _mobile_mode and _mobile_hud != null and _mobile_hud.handle_touch_event(event):
		get_viewport().set_input_as_handled()
		return
	if _cic_holotable != null and _cic_holotable.visible:
		var in_pu: bool = _in_persistent_mode()
		if event is InputEventKey:
			var cic_kev := event as InputEventKey
			var cic_code := Pilot.event_key(cic_kev)
			var cic_focus := get_viewport().gui_get_focus_owner()
			var cic_text_focus: bool = cic_focus is LineEdit or cic_focus is TextEdit
			if cic_text_focus:
				if cic_kev.pressed and not cic_kev.echo and cic_code == KEY_ESCAPE:
					cic_focus.release_focus()
					get_viewport().set_input_as_handled()
				return
			if in_pu and cic_kev.pressed and not cic_kev.echo:
				if cic_code == KEY_F1:
					set_pu_context("BRIDGE")
					get_viewport().set_input_as_handled()
					return
				if cic_code == KEY_M:
					set_pu_context("BRIDGE" if _pu_context == "ORBITAL" else "ORBITAL")
					get_viewport().set_input_as_handled()
					return
			if cic_kev.pressed and not cic_kev.echo and cic_code in [KEY_ESCAPE, KEY_BACKSLASH]:
				if cic_code == KEY_ESCAPE and _cic_holotable.handle_cic_key(KEY_ESCAPE, true, cic_kev.shift_pressed):
					get_viewport().set_input_as_handled()
					return
				if in_pu:
					if cic_code == KEY_ESCAPE and _pause_menu != null:
						_pause_menu.visible = not _pause_menu.visible
						get_viewport().set_input_as_handled()
					elif cic_code == KEY_BACKSLASH:
						set_pu_context("BRIDGE" if _pu_context == "TACTICAL" else "TACTICAL")
						get_viewport().set_input_as_handled()
					return
				_toggle_holotable()
				get_viewport().set_input_as_handled()
				return
			if not cic_kev.echo and _cic_holotable.handle_cic_key(cic_code, cic_kev.pressed, cic_kev.shift_pressed):
				get_viewport().set_input_as_handled()
			# Never forward flight/weapon/seat hotkeys to the ship while navigating full-screen CIC
			return
		if event is InputEventMouseButton or event is InputEventMouseMotion:
			return
	if event is InputEventMouseButton:
		var mb := event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_RIGHT:
			if mb.double_click and mb.pressed:
				if _view != null and _view.camera_mode == "ORBIT_EXTERIOR":
					var lock_lbl: String = _view.reset_orbit_camera_to_target(_buffer.display_pose(Time.get_ticks_usec()), _buffer.latest)
					_notify("EXTERIOR CAM · %s" % lock_lbl, 1_400_000)
				else:
					_view.freelook_yaw = 0.0
					_view.freelook_pitch = 0.0
				_freelook_dragging = false
				get_viewport().set_input_as_handled()
				return
			if not mb.pressed or not _is_pointer_over_ui(mb.position):
				_freelook_dragging = mb.pressed
		elif mb.button_index in [MOUSE_BUTTON_WHEEL_UP, MOUSE_BUTTON_WHEEL_DOWN] and mb.pressed:
			if _view != null and _view.camera_mode in ["ORBIT_EXTERIOR", "REPLAY_TACTICAL", "REPLAY_TORPEDO"] and not _is_pointer_over_ui(mb.position):
				_view.adjust_orbit_zoom(1.0 if mb.button_index == MOUSE_BUTTON_WHEEL_UP else -1.0)
				get_viewport().set_input_as_handled()
				return
		elif mb.button_index in [MOUSE_BUTTON_LEFT, MOUSE_BUTTON_MIDDLE] and mb.pressed:
			if _link.version >= 2 and _link.online and _focused and not _buffer.latest.is_empty():
				var mact := _combat_hotkeys.resolve_mouse_button(
					mb.button_index, mb.pressed, mb.double_click, _is_pointer_over_ui(mb.position),
					_buffer.latest, _active_target(""), _is_pilot(), Time.get_ticks_usec()
				)
				if _dispatch_combat_action(mact):
					get_viewport().set_input_as_handled()
					return
	elif event is InputEventMouseMotion and _freelook_dragging:
		var mm := event as InputEventMouseMotion
		if _view.camera_mode == "ORBIT_EXTERIOR":
			_view.orbit_drag(mm.relative)
			get_viewport().set_input_as_handled()
			return
		elif _view.camera_mode in ["HELM_COCKPIT", "CONSOLE_LOOK"]:
			_view.freelook_yaw = clampf(_view.freelook_yaw - mm.relative.x * _view.freelook_sensitivity, -0.72, 0.72)
			_view.freelook_pitch = clampf(_view.freelook_pitch - mm.relative.y * _view.freelook_sensitivity, -0.48, 0.48)
			get_viewport().set_input_as_handled()
			return
	if event is InputEventJoypadMotion and _trace_file != null:
		_trace("joy_motion", {"device": event.device, "axis": event.axis, "raw": event.axis_value})
	if event is InputEventKey and event.pressed and not event.echo:
		var raw_code := Pilot.event_key(event)
		var kev := event as InputEventKey
		if raw_code == KEY_F7 and kev.alt_pressed and _link.version >= 2:
			_toggle_station_panel("tactical")
			get_viewport().set_input_as_handled()
			return
		var ui_focus := get_viewport().gui_get_focus_owner()
		var text_input_focus: bool = ui_focus is LineEdit or ui_focus is TextEdit
		if text_input_focus:
			if raw_code == KEY_ESCAPE:
				if _shipos != null and _shipos.visible and _shipos.has_text_focus():
					_shipos.toggle_open()
				else:
					ui_focus.release_focus()
				get_viewport().set_input_as_handled()
			elif raw_code == KEY_F1:
				if _shipos != null:
					_shipos.toggle_open()
				get_viewport().set_input_as_handled()
			return
		var tac_focus: bool = _tactical != null and (_tactical.manages_focus() or ui_focus == _dock_btns.get("tac"))
		var lobby_focus := _lobby != null and _lobby.visible and ui_focus != null and _lobby.is_ancestor_of(ui_focus)
		var engineering_focus: bool = _engineering != null and _engineering.visible and ui_focus == _engineering._thermal_tab_btn
		if (tac_focus or lobby_focus or engineering_focus) and raw_code in [KEY_ENTER, KEY_KP_ENTER, KEY_TAB, KEY_LEFT, KEY_RIGHT, KEY_UP, KEY_DOWN]:
			return
		if (tac_focus or lobby_focus or engineering_focus) and raw_code == KEY_SPACE and not _is_pilot():
			return
		if raw_code == KEY_F1 and kev.alt_pressed and _contextual_guide != null:
			var exp_p: bool = _contextual_guide.toggle_physics_drawer()
			_notify("PHYSICS DRAWER: %s" % ("EXPANDED" if exp_p else "COLLAPSED"), 1_000_000)
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_H and kev.alt_pressed and _contextual_guide != null:
			_contextual_guide.set_hints_muted(not _contextual_guide.hints_muted)
			_sync_cic_panels()
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_SLASH and kev.shift_pressed and _instrument_inspector != null:
			var on_insp: bool = _instrument_inspector.toggle_active()
			_sync_cic_panels()
			_notify("INSTRUMENT INSPECTOR [?]: %s" % ("ACTIVE" if on_insp else "CLOSED"), 1_200_000)
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_QUOTELEFT:
			_shipos.toggle_open()
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_F1:
			if _in_persistent_mode():
				set_pu_context("ORBITAL")
				get_viewport().set_input_as_handled()
				return
			_shipos.toggle_open()
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_F2 and kev.shift_pressed:
			_switch_input()
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_F2 and (_in_persistent_mode() or _link.version >= 2) and _comms != null:
			_toggle_station_panel("comms")
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_F6 and (_in_persistent_mode() or _link.version >= 2) and _engineering != null:
			_toggle_station_panel("engineering")
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_F7 and (_in_persistent_mode() or _link.version >= 2) and _ops != null:
			_toggle_station_panel("ops")
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_F12 and (_in_persistent_mode() or _link.version >= 2) and _command != null:
			_toggle_station_panel("command")
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_F4 and (_in_persistent_mode() or (_link.version >= 2 and _link.online)):
			var held_ops: Array = _buffer.latest.get("held_seats", [])
			if _in_persistent_mode():
				if "ops" in held_ops:
					_pu_client.release_seat("ops")
				else:
					_pu_client.claim_seat("ops")
			else:
				_send("release" if "ops" in held_ops else "claim", {"seat": "ops"}, _key_id)
			return
		if raw_code == KEY_F8 and _calibration != null:
			_calibration.visible = not _calibration.visible
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_F11:
			if _in_persistent_mode():
				set_pu_context("ORBITAL")
				get_viewport().set_input_as_handled()
				return
			_handle_dock_action("cic")
			_notify("Navigation panels %s" % ("on" if _cic_panels_enabled else "off"), 1_000_000)
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_F3 and (_in_persistent_mode() or (_link.version >= 2 and _link.online)):
			var held: Array = _buffer.latest.get("held_seats", [])
			if _in_persistent_mode():
				if "engineering" in held:
					_pu_client.release_seat("engineering")
				else:
					_pu_client.claim_seat("engineering")
			else:
				_send("release" if "engineering" in held else "claim", {"seat": "engineering"}, _key_id)
			return
		if raw_code == KEY_ESCAPE:
			if _lobby != null and _lobby.visible and _return_lobby_to_tactical:
				_lobby.hide()
				_restore_tactical_after_lobby()
				get_viewport().set_input_as_handled()
				return
			if _instrument_inspector != null and _instrument_inspector.active:
				_instrument_inspector.set_active(false)
				_sync_cic_panels()
				get_viewport().set_input_as_handled()
				return
			if _shipos != null and _shipos._active_draft_id != null:
				_send("phrase_confirm", {"draft_id": int(_shipos._active_draft_id), "accept": false})
				get_viewport().set_input_as_handled()
				return
			if _shipos != null and _shipos.visible:
				_shipos.toggle_open()
				get_viewport().set_input_as_handled()
				return
			if _pause_menu != null:
				_pause_menu.visible = not _pause_menu.visible
				if _pause_menu.visible:
					_pilot.clear_demand()
				get_viewport().set_input_as_handled()
				return
		if raw_code == KEY_SPACE:
			_key_id += 1
			_trace("key", {"key_id": _key_id, "key": "Space", "down": true})
			_suspend("Hard cut requested", _key_id)
			return
		if raw_code == KEY_F5:
			_restart_current_sortie()
			return
		if _shipos != null and _shipos.has_text_focus():
			return
		if raw_code == KEY_TAB and (_in_persistent_mode() or _link.version >= 2) and not _buffer.latest.is_empty():
			if _in_persistent_mode():
				var new_pu_tgt := _cycle_pu_local_target(-1 if kev.shift_pressed else 1)
				if not new_pu_tgt.is_empty():
					_notify("PU TARGET · %s" % ReadoutLabels.text(new_pu_tgt), 1_400_000)
				get_viewport().set_input_as_handled()
				return
			var new_tgt := _cycle_target(-1 if kev.shift_pressed else 1)
			if not new_tgt.is_empty():
				_notify("Selected · %s" % ReadoutLabels.text(new_tgt), 1_400_000)
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_F9 and _link.version >= 2 and _link.online:
			_send("sector_save", {}, _key_id)
			return
		if raw_code == KEY_F10 and (_in_persistent_mode() or (_link.version >= 2 and _link.online)):
			if event.shift_pressed and _lobby != null:
				_lobby.visible = not _lobby.visible
				if not _lobby.visible:
					_restore_tactical_after_lobby()
				else:
					if _in_persistent_mode() and _pu_client != null:
						_pu_client.fetch_squadron()
						_pu_client.fetch_ship_grants()
					_sync_cic_panels()
				get_viewport().set_input_as_handled()
				return
			_cycle_ship()
			return
		if raw_code == KEY_SEMICOLON and _link.version >= 2 and _link.online:
			_send("alert_ack", {"target": "all"}, _key_id)
			_notify("ALERTS ACKNOWLEDGED", 1_000_000)
			return
		if raw_code == KEY_B and kev.alt_pressed and not kev.shift_pressed and _link.version >= 2 and _link.online:
			_toggle_bridge_shutter()
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_C and (event as InputEventKey).alt_pressed and _link.version >= 2 and _link.online:
			_cycle_cam_wall_mode()
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_C:
			_cycle_camera_view()
			return
		if raw_code == KEY_M and kev.alt_pressed:
			_mission_card_open = not _mission_card_open
			_sync_cic_panels()
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_Z and kev.alt_pressed and _view != null and _view.synthetic_wall != null:
			var mag: int = _view.synthetic_wall.cycle_optical_zoom()
			_notify("OPTICAL TARGET ZOOM: %s [ALT+Z]" % ("OFF" if mag <= 1 else "%d×" % mag), 1_400_000)
			get_viewport().set_input_as_handled()
			return
		if raw_code == KEY_Z and _ops != null:
			_ops.cycle_map_zoom()
			return
		if raw_code == KEY_O:
			var frames := ["TARGET_REL", "SECTOR_INERTIAL", "BODY_ORBIT"]
			var oidx := (frames.find(_view.instruments.orbit_frame) + 1) % frames.size()
			_view.instruments.orbit_frame = frames[oidx]
			_notify("FRAME: %s" % frames[oidx], 1_000_000)
			return
		if raw_code == KEY_V:
			var modes := ["TACTICAL", "FULL", "MINIMAL"] if str(_buffer.latest.get("fixture", "")) in ["tutorial_01", "shakedown_00"] else ["FULL", "TACTICAL", "MINIMAL"]
			var idx := (modes.find(_view.instruments.declutter_mode) + 1) % modes.size()
			_view.instruments.declutter_mode = modes[idx]
			_layout_cic_panels()
			_sync_cic_panels()
			_notify("HUD: %s" % modes[idx], 1_000_000)
			return
		if raw_code == KEY_BACKSLASH or (raw_code == KEY_M and ((event as InputEventKey).shift_pressed or not ("ops" in _buffer.latest.get("held_seats", [])))):
			if _in_persistent_mode():
				set_pu_context("TACTICAL" if raw_code == KEY_BACKSLASH else "ORBITAL")
				get_viewport().set_input_as_handled()
				return
			_toggle_holotable()
			return
		if _in_persistent_mode():
			if raw_code == KEY_U:
				_pu_client.undock_ship()
				get_viewport().set_input_as_handled()
				return
			if raw_code == KEY_L:
				_pu_client.dock_ship()
				get_viewport().set_input_as_handled()
				return
			if _focused and _pu_context == "BRIDGE":
				var pu_ref_sid: String = str(_buffer.latest.get("pu_reference_station_id", ""))
				var pu_ref_bid: String = str(_buffer.latest.get("berth_id", "")) if _buffer.latest.get("berth_id") != null else ""
				var pu_sel: String = str(_buffer.latest.get("selected_target_id", ""))
				if pu_sel.is_empty():
					pu_sel = _selected_target_id
				var pu_berth := ""
				if not pu_ref_bid.is_empty() and pu_sel == pu_ref_bid:
					pu_berth = pu_ref_bid
					pu_sel = pu_ref_sid
				match raw_code:
					KEY_H:
						_pilot.clear_demand()
						_last_demand = {}
						_pu_client.engage_assist("HOLD_ATTITUDE")
						get_viewport().set_input_as_handled()
						return
					KEY_K:
						_pilot.clear_demand()
						_last_demand = {}
						_pu_client.engage_assist("KILL_VELOCITY", pu_sel, pu_berth)
						get_viewport().set_input_as_handled()
						return
					KEY_B:
						if kev.shift_pressed:
							_trigger_hard_flip(3.0 if kev.alt_pressed else 0.0)
						else:
							_pilot.clear_demand()
							_last_demand = {}
							_pu_client.engage_assist("FLIP_RETROGRADE", pu_sel, pu_berth)
						get_viewport().set_input_as_handled()
						return
					KEY_N:
						_pilot.clear_demand()
						_last_demand = {}
						_pu_client.engage_assist("ALIGN_TARGET", pu_sel, pu_berth)
						get_viewport().set_input_as_handled()
						return
					KEY_I:
						_pilot.clear_demand()
						_last_demand = {}
						var dock_sid: String = pu_ref_sid if not pu_ref_sid.is_empty() else pu_sel
						_pu_client.engage_assist("DOCK_ALIGN", dock_sid, pu_berth if not pu_berth.is_empty() else pu_ref_bid)
						get_viewport().set_input_as_handled()
						return
					KEY_X:
						_pu_client.abort_assist()
						get_viewport().set_input_as_handled()
						return
					KEY_P:
						if kev.shift_pressed:
							_pu_client.trigger_sensor_ping()
							_notify("ACTIVE LIDAR PING (30 km · 1.0 MJ)", 1_800_000)
						else:
							_pu_client.fire_railgun(pu_sel)
							_notify("RAILGUN FIRE", 1_100_000)
						get_viewport().set_input_as_handled()
						return
					KEY_SLASH:
						_pu_client.launch_torpedo(pu_sel)
						_notify("ORDNANCE SALVO LAUNCHED", 1_400_000)
						get_viewport().set_input_as_handled()
						return
					KEY_G:
						_pu_client.launch_countermeasure()
						_notify("COUNTERMEASURE FLARE DEPLOYED", 1_400_000)
						get_viewport().set_input_as_handled()
						return
					KEY_Y:
						var pdc_order := ["HOLD", "INTERCEPT", "STRAFE", "BOTH"]
						var cur_pdc := str(_buffer.latest.get("pdc_mode", "HOLD")).to_upper()
						var next_pdc: String = pdc_order[(pdc_order.find(cur_pdc) + 1) % pdc_order.size()]
						_pu_client.set_pdc_mode(next_pdc)
						_notify("PDC MODE: %s" % next_pdc, 1_500_000)
						get_viewport().set_input_as_handled()
						return
					KEY_T:
						var pu_teth_st := str(_buffer.latest.get("tether_state", "FREE")).to_upper()
						if kev.shift_pressed:
							if pu_teth_st == "ATTACHED" and bool(_buffer.latest.get("tether_deliver_ready", false)):
								if _pu_client.has_method("send_tether"):
									_pu_client.send_tether("deliver", {})
								_notify("TOW DELIVERY TO BERTH · [Shift+T]", 1_800_000)
							elif pu_teth_st == "ATTACHED":
								var next_sp := "HOLD" if str(_buffer.latest.get("tether_spool", "HOLD")).to_upper() == "REEL" else "REEL"
								if _pu_client.has_method("send_tether"):
									_pu_client.send_tether("spool", {"mode": next_sp})
								_notify("TOW WINCH %s · [Shift+T]" % next_sp, 1_500_000)
							else:
								var t_params: Dictionary = {}
								if not pu_sel.is_empty():
									t_params["target_id"] = pu_sel
								if _pu_client.has_method("send_tether"):
									_pu_client.send_tether("attach", t_params)
								_notify("TOW TETHER GRAPPLE · [Shift+T]", 1_600_000)
						elif pu_teth_st == "ATTACHED":
							if _pu_client.has_method("send_tether"):
								_pu_client.send_tether("detach", {})
							_notify("TOW TETHER DETACHED · [T]", 1_400_000)
						elif pu_sel.begins_with("wreck_") or not _pu_client.has_method("send_tether"):
							var wk_id := pu_sel if pu_sel.begins_with("wreck_") else ""
							_pu_client.salvage_wreck(wk_id)
							_notify("SALVAGE GRAPPLE ENGAGED · [T]", 1_600_000)
						else:
							var t_params2: Dictionary = {}
							if not pu_sel.is_empty():
								t_params2["target_id"] = pu_sel
							_pu_client.send_tether("attach", t_params2)
							_notify("TOW TETHER GRAPPLE · [T]", 1_600_000)
						get_viewport().set_input_as_handled()
						return
					KEY_J:
						var dep_tgt := pu_sel if pu_sel.begins_with("belt_") else ""
						if kev.shift_pressed:
							if _pu_client.has_method("send_extract_deposit"):
								_pu_client.send_extract_deposit(dep_tgt, 60.0)
							_notify("THERMAL MINING LASER · [Shift+J]", 1_800_000)
						else:
							if _pu_client.has_method("send_prospect_deposit"):
								_pu_client.send_prospect_deposit(dep_tgt)
							_notify("LIDAR PROSPECT SCAN · [J]", 1_600_000)
						get_viewport().set_input_as_handled()
						return
		if raw_code == KEY_APOSTROPHE and _orientation_pip != null:
			var pmode_pip: String = _orientation_pip.cycle_display_mode()
			_layout_cic_panels()
			_sync_cic_panels()
			_notify("ORIENTATION GHOST PiP: %s" % pmode_pip, 1_200_000)
			return
		if _link.version >= 2 and _link.online and _focused and not _buffer.latest.is_empty():
			var cact := _combat_hotkeys.resolve_key(
				raw_code, kev.shift_pressed, _buffer.latest, _active_target(""), _is_pilot(), Time.get_ticks_usec()
			)
			if _dispatch_combat_action(cact):
				get_viewport().set_input_as_handled()
				return
		if _link.version >= 2 and _focused and "ops" in _buffer.latest.get("held_seats", []):
			if raw_code == KEY_M:
				_send("ops", {"action": "launch_countermeasure", "params": {}}, _key_id)
				return
			if raw_code == KEY_SLASH and _buffer.latest.get("armed", false):
				var trp_tgt := _active_target("")
				_send("ops", {"action": "launch_torpedo", "params": {"target_id": trp_tgt if not trp_tgt.is_empty() else null}}, _key_id)
				return
		if _link.version >= 2 and _focused and _is_pilot():
			if raw_code == KEY_PERIOD:
				_step_cruise(1)
				return
			if raw_code == KEY_COMMA:
				_step_cruise(-1)
				return
			if raw_code == KEY_Y:
				var cur_sas: bool = _buffer.latest.get("sas_enabled", true)
				_send("sas", {"enabled": not cur_sas}, _key_id)
				return
			if raw_code == KEY_T:
				var tethered := str(_buffer.latest.get("tether_state", "FREE")) == "ATTACHED"
				var t_tgt: Variant = null if tethered else (_selected_target_id if not _selected_target_id.is_empty() else null)
				_send("tether", {"action": "detach" if tethered else "attach", "target_id": t_tgt}, _key_id)
				return
		if _link.version >= 2 and _focused and _is_pilot() and _buffer.latest.get("armed", false):
			match raw_code:
				KEY_G:
					var g_tgt := _active_target(str(_buffer.latest.get("beacon_id", "approach_beacon")))
					_send_assist("GOTO_TARGET", g_tgt if not g_tgt.is_empty() else "approach_beacon")
					return
				KEY_H:
					_send_assist("HOLD_ATTITUDE", null)
					return
				KEY_K:
					_send_assist("KILL_VELOCITY", null)
					return
				KEY_B:
					if kev.shift_pressed:
						_trigger_hard_flip(3.0 if kev.alt_pressed else 0.0)
					else:
						_send_assist("FLIP_RETROGRADE", null)
					return
				KEY_N:
					var tgt := _active_target(str(_buffer.latest.get("beacon_id", "")))
					_send_assist("ALIGN_TARGET", tgt if not tgt.is_empty() else null)
					return
				KEY_J:
					_send_assist("ORBIT_HOLD", null)
					return
				KEY_I:
					var d_tgt := _active_target(str(_buffer.latest.get("berth_id", "berth_alpha")))
					_send_assist("DOCK_ALIGN", d_tgt if not d_tgt.is_empty() else "berth_alpha")
					return
				KEY_P:
					_send("fire", {}, _key_id)
					return
				KEY_X:
					_send("abort_assist", {})
					return
				KEY_L:
					_send("dock_latch", {})
					return
				KEY_U:
					_send("undock", {})
					return
	if not event is InputEventKey or not _pilot.accept_key(event):
		return
	var code := Pilot.event_key(event)
	_key_id += 1
	_trace("key", {"key_id": _key_id, "key": OS.get_keycode_string(code), "down": event.pressed})
	if not _focused:
		_pilot.clear_demand()
		return
	if event.pressed:
		match code:
			KEY_F5:
				_restart_current_sortie()
				return
			KEY_F2:
				_switch_input()
				return
			KEY_SPACE:
				_suspend("Hard cut requested", _key_id)
				return
			KEY_BACKSPACE:
				if _in_persistent_mode():
					if _is_pilot():
						_pu_client.release_helm()
						_pilot.clear_demand()
						_last_demand = {}
					return
				if _is_pilot():
					_send("release", {"seat": _station} if _link.version >= 2 else {}, _key_id)
					_pilot.clear_demand()
					_wait_for_cut = true
				elif _link.version >= 2 and _station in _buffer.latest.get("held_seats", []):
					_send("release", {"seat": _station}, _key_id)
				return
			KEY_ENTER:
				_claim_or_arm()
				return
	_refresh(Time.get_ticks_usec(), _key_id)


func _send_assist(mode: String, target_id: Variant, countdown_s: float = 0.0) -> void:
	_pilot.clear_demand()
	_last_demand = {}
	if _in_persistent_mode():
		var pu_ref_sid: String = str(_buffer.latest.get("pu_reference_station_id", ""))
		var pu_ref_bid: String = str(_buffer.latest.get("berth_id", "")) if _buffer.latest.get("berth_id") != null else ""
		var pu_sel: String = str(target_id) if (target_id != null and not str(target_id).is_empty()) else str(_buffer.latest.get("selected_target_id", ""))
		if pu_sel.is_empty():
			pu_sel = _selected_target_id
		var pu_berth := ""
		if not pu_ref_bid.is_empty() and pu_sel == pu_ref_bid:
			pu_berth = pu_ref_bid
			pu_sel = pu_ref_sid
		_pu_client.engage_assist(mode, pu_sel, pu_berth, countdown_s)
		return
	var payload: Dictionary = {"mode": mode, "target_id": target_id}
	if countdown_s > 0.0:
		payload["countdown_s"] = countdown_s
	_send("assist", payload, _key_id)


func _trigger_hard_flip(countdown_s: float = 0.0) -> void:
	var cd := clampf(countdown_s, 0.0, 30.0)
	_send_assist("HARD_FLIP_BURN", null, cd)
	if cd > 0.0:
		_notify("HARD FLIP & BURN · BRACE %.0fs [SHIFT+B MARK]" % cd, 1_800_000)
	else:
		_notify("HARD FLIP & BURN · MARK!", 1_600_000)


func _claim_or_arm() -> void:
	if _in_persistent_mode():
		if not _can_send_motion():
			return
		if not _pu_client.is_helm_holder():
			_pu_client.claim_helm()
		elif not _pu_client.is_armed() and _pilot.can_recover():
			_pu_client.arm_helm()
		return
	var snapshot := _buffer.latest
	if not _can_send_motion():
		return
	if _link.version >= 2 and _station != "helm":
		if _station not in snapshot.get("held_seats", []):
			_send("claim", {"seat": _station}, _key_id)
		return
	if not _is_pilot():
		_send("claim", {"seat": "helm"} if _link.version >= 2 else {}, _key_id)
	elif not snapshot.armed and snapshot.neutral_ready and _pilot.can_recover():
		_send("arm", Pilot.NEUTRAL, _key_id)


func _refresh(now: int, key_id: int = 0) -> void:
	if _in_persistent_mode():
		if not _is_pilot() or not _can_send_motion() or not _pu_client.is_armed():
			return
		var pu_demand: Dictionary = _mobile_hud.touch_demand() if _mobile_hud != null else _pilot.demand()
		if now - _pu_last_input_us < PU_INPUT_HEARTBEAT_US and pu_demand == _last_demand:
			return
		if _pu_client.send_manual_input(pu_demand):
			_pu_last_input_us = now
			_last_demand = pu_demand
		return
	if not _is_pilot() or not _can_send_motion():
		return
	var armed: bool = _buffer.latest.armed
	if not armed and not _pilot.can_recover():
		return
	var demand: Dictionary = _pilot.demand() if armed else Pilot.NEUTRAL
	if now - _last_sent_us < REFRESH_US and demand == _last_demand:
		return
	if _send("input", demand, key_id) > 0:
		_last_sent_us = now
		_last_demand = demand


func _can_send_motion() -> bool:
	if _in_persistent_mode():
		return _pu_context == "BRIDGE" and _focused and not _wait_for_cut and _pu_client.is_online_fresh() \
			and (not _mobile_mode or _pu_client.is_ws_subscribed())
	return _link.online and _focused and not _stale and not _wait_for_cut \
		and not _buffer.latest.is_empty() and not _buffer.stale(Time.get_ticks_usec())


func _is_pilot() -> bool:
	if _in_persistent_mode():
		return _pu_client.is_helm_holder()
	if _buffer.latest.is_empty():
		return false
	if _link.version >= 2:
		return "helm" in _buffer.latest.get("held_seats", [])
	return _buffer.latest.get("role") == "pilot"


func _send(request: String, demand: Dictionary = {}, key_id: int = 0) -> int:
	if _buffer.latest.is_empty():
		return 0
	var tick := int(_buffer.latest.tick)
	var seq := _link.send(request, tick, demand)
	if seq > 0 and _trace_file != null:
		var entry := {"request_type": request, "seq": seq, "key_id": key_id, "seen_tick": tick,
			"epoch": _link.epoch, "session": _link.session}
		entry.merge(demand)
		_trace("sent", entry)
	return seq


func _send_tactical(action: String, serial: int) -> void:
	if serial < 0 or _stale or _buffer.stale(Time.get_ticks_usec()):
		return
	var seq := _send("tactical", {"action": action, "serial": serial}, _key_id)
	if _tactical != null:
		_tactical.mark_pending(seq)
	if _cic_holotable != null:
		_cic_holotable.mark_pending_tactical(seq)


func _suspend(reason: String, key_id: int = 0) -> void:
	if _mobile_hud != null:
		_mobile_hud.cancel_interaction()
	_pilot.clear_demand()
	_last_demand = {}
	if _in_persistent_mode():
		if _pu_client.is_helm_holder() or _pu_client.is_armed():
			_wait_for_cut = true
			_pu_client.hard_cut()
		_trace("safety", {"reason": reason, "mode": "pu"})
		return
	if _is_pilot() and _link.online:
		_wait_for_cut = true
		_send("cut", {}, key_id)
	_trace("safety", {"reason": reason})


func _set_focus(focused: bool) -> void:
	if _focused == focused:
		return
	_focused = focused
	if not focused:
		_suspend("Window focus lost")
	else:
		_pilot.clear_demand()
	_trace("focus", {"focused": focused})


func _switch_input() -> void:
	_pilot.resolve_devices()
	if not _pilot.device_active and not _pilot.device_issue.is_empty():
		_notify(_pilot.device_issue)
		return
	_pilot.device_active = not _pilot.device_active
	_suspend("Input source changed", _key_id)


func _on_device(id: int, connected: bool) -> void:
	_pilot.resolve_devices()
	_trace("device", {"id": id, "connected": connected, "name": Input.get_joy_name(id), "guid": Input.get_joy_guid(id)})
	if _calibration != null and _calibration.visible:
		_calibration.refresh()
	if _pilot.needs_role_confirm:
		if _pilot.device_active:
			_pilot.device_active = false
			_suspend("HOTAS roles ambiguous")
		_notify("HOTAS roles ambiguous — press F8 to assign Right Flight / Left Throttle", 3_500_000)
		return
	if _pilot.device_active and not _pilot.device_issue.is_empty():
		_pilot.device_active = false
		_suspend("HOTAS unavailable")
		_notify("HOTAS unavailable · Keyboard selected")


func _on_hello(hello: Dictionary) -> void:
	_seen_link = true
	_tactical_epoch = ""
	var en_v: Variant = hello.get("enabled_seats")
	var sm_v: Variant = hello.get("static_meta")
	var hello_fix := str((sm_v as Dictionary).get("fixture", "")) if sm_v is Dictionary else ""
	if en_v is Array and ("tactical" in (en_v as Array)) and not ("helm" in (en_v as Array)):
		_station = "tactical"
		if hello_fix in ["tactical_lesson_01", "tactical_weapons_01"]:
			if _tactical != null:
				_tactical.visible = false
			if _cic_holotable != null:
				_cic_holotable.visible = true
				if _view != null and _view.has_method("set_cic_obscured"):
					_view.set_cic_obscured(true)
		elif _tactical != null:
			_tactical.visible = true
		_layout_companion_panels()
		_layout_cic_panels()
	_buffer.clear()
	_displayed = {}
	_wait_for_cut = false
	_pilot.clear_demand()
	_last_demand = {}
	_trace("hello", hello)
	if not _token.is_empty():
		_link.send("auth", int(hello.tick), {"token": _token})
	if not _target_ship.is_empty() and _link.version >= 2:
		_link.send("select_ship", int(hello.tick), {"ship_id": _target_ship})


func _on_server_event(event: Dictionary) -> void:
	_trace("server_event", event)
	var reason := str(event.get("reason", ""))
	if _view != null and reason in ["railgun_fired", "rocket_fired", "missile_launched", "torpedo_launched", "pd_intercept", "escort_pd_intercept", "npc_pd_intercept", "pdc_strafe", "incoming_salvo", "salvo_impact", "sector_jumped"]:
		_view.trigger_fx(reason)
	if _cic_holotable != null and _cic_holotable.has_method("trigger_cic_event") and reason in ["railgun_fired", "missile_launched", "torpedo_launched", "pd_intercept", "escort_pd_intercept", "npc_pd_intercept", "cm_spoof", "target_subsystem_hit", "target_neutralized", "sensor_ping", "probe_launched", "probe_pulsed", "probe_destroyed"]:
		_cic_holotable.trigger_cic_event(event)
	if reason == "sector_jumped":
		_notify("TRANSIT -> %s" % str(event.get("to_sector", "")).to_upper(), 2_500_000)
	elif reason == "loadout_installed":
		_notify("LOADOUT: %s" % str(event.get("loadout_id", "")).to_upper(), 2_200_000)
	elif reason == "cargo_received":
		_notify("CARGO DELIVERED TO %s (%s)" % [ReadoutLabels.contact_name(event.get("custodian", "")), str(event.get("id", ""))], 2_500_000)
	elif reason == "salvage_transfer_rejected":
		_notify("BERTH %s REFUSED · DIVERT TO %s" % [
			ReadoutLabels.contact_name(event.get("berth_id", "")),
			ReadoutLabels.contact_name(event.get("expected_berth", "")),
		], 2_800_000)
	elif reason == "smart_ordnance_retargeted":
		_notify("SMART SEEKER RETARGET -> %s" % str(event.get("target_id", "")).to_upper(), 2_000_000)
	elif reason == "incoming_salvo":
		_notify("INCOMING SALVO — CHECK CIC PDC / EVADE", 2_600_000)
	elif reason == "salvo_impact":
		_notify("HULL IMPACT — CHECK ENGINEERING STATUS", 2_800_000)
	elif reason == "cm_spoof":
		_notify("COUNTERMEASURE SPOOFED INCOMING SALVO", 2_200_000)
	elif reason == "target_subsystem_hit":
		var sub_name := str(event.get("subsystem", "")).replace("_", " ").to_upper()
		var sub_status := str(event.get("status", "")).to_upper()
		var is_prec := bool(event.get("precision", false))
		var hit_body := sub_name if not sub_name.is_empty() else "HULL"
		var status_tag := (" · %s" % sub_status) if sub_status in ["OFFLINE", "DESTROYED"] else ""
		var hit_prefix := "PRECISION" if is_prec else "HIT"
		var hit_kind := "crit" if sub_status in ["OFFLINE", "DESTROYED"] else ("precision" if is_prec else "hit")
		if _view != null:
			_view.trigger_fx("precision_hit" if is_prec else "target_subsystem_hit")
			if _view.instruments != null:
				_view.instruments.trigger_hit_marker("%s · %s%s" % [hit_prefix, hit_body, status_tag], hit_kind)
		_notify("%s · %s%s" % ["PRECISION HIT" if is_prec else "TARGET HIT", hit_body, status_tag], 2_200_000)
	elif reason == "target_neutralized":
		var tid := str(event.get("target_id", ""))
		var kill_kind := str(event.get("kill_kind", "hull_shatter"))
		var klabel := ReadoutLabels.text(kill_kind).to_upper()
		var pos_sim := Vector3.ZERO
		var has_pos := false
		var pv: Variant = event.get("position_m")
		if pv is Array and (pv as Array).size() == 3:
			pos_sim = Vector3(float(pv[0]), float(pv[1]), float(pv[2]))
			has_pos = true
		else:
			var tr_v: Variant = _displayed.get("tracks", {}).get(tid)
			if tr_v is Dictionary and (tr_v as Dictionary).get("position_m") is Array:
				var tp: Array = (tr_v as Dictionary).get("position_m")
				if tp.size() == 3:
					pos_sim = Vector3(float(tp[0]), float(tp[1]), float(tp[2]))
					has_pos = true
		var vel_sim := Vector3.ZERO
		var vv: Variant = event.get("velocity_mps")
		if vv is Array and (vv as Array).size() == 3:
			vel_sim = Vector3(float(vv[0]), float(vv[1]), float(vv[2]))
		if _view != null:
			if has_pos:
				_view.trigger_kill_breakup(pos_sim, vel_sim, kill_kind, tid)
			else:
				_view.trigger_fx("ship_detonation")
			if _view.instruments != null:
				_view.instruments.trigger_hit_marker("KILL · %s" % klabel, "kill")
		_notify("HOSTILE DESTROYED · %s (%s)" % [ReadoutLabels.contact_name(tid), klabel], 3_200_000)
	elif reason == "shakedown_gate_certified" and _view != null and _view.sound_engine != null:
		_view.sound_engine.play_instructor_cue("gate_certified")
	if _shipos == null:
		return
	if reason == "shipos_reply" and event.has("text"):
		_shipos.append_line(str(event.text))
	elif reason in ["manual_takeover", "assist_fault", "thermal_spike", "hud_trip", "docked_latched", "tether_attached", "tether_detached", "tether_spool_reel", "tether_spool_payout", "tether_spool_hold", "tether_snapped", "sas_changed", "cm_spoof", "eng_policy_changed", "eng_standby_yielded", "draft_executed", "draft_cancelled", "railgun_fired", "rocket_fired", "missile_launched", "torpedo_launched", "smart_ordnance_retargeted", "projectile_surface_impact", "pd_intercept", "escort_pd_intercept", "npc_pd_intercept", "target_subsystem_hit", "target_neutralized", "cruise_changed", "service_started", "service_completed", "contract_accepted", "contract_completed", "cargo_received", "salvage_transfer_rejected", "berth_selected", "sector_saved", "sector_jumped", "loadout_installed", "field_patch_complete", "g_stress_high", "g_loc", "fleet_order_yielded", "heading_commanded", "course_plotted", "course_executed", "course_cleared"]:
		_shipos.append_line("EVENT: %s" % reason, "ffb275")


func _on_snapshot(snapshot: Dictionary) -> void:
	var previous := _buffer.latest
	if not _buffer.accept(snapshot, Time.get_ticks_usec()):
		return
	_stale = false
	if _tactical != null:
		if snapshot.get("tactical") is Dictionary and _tactical_epoch != str(snapshot["epoch"]):
			_tactical_epoch = str(snapshot["epoch"])
			if str(snapshot.get("fixture", "")) in ["tactical_lesson_01", "tactical_weapons_01"] and _cic_holotable != null:
				_tactical.visible = false
				if not _cic_holotable.visible:
					_cic_holotable.visible = true
					if _view != null and _view.has_method("set_cic_obscured"):
						_view.set_cic_obscured(true)
					_layout_cic_panels()
					_sync_cic_panels()
				_cic_holotable.update_state(snapshot, _active_target(""), _stale, _link.online)
			elif not _tactical.visible:
				_toggle_station_panel("tactical")
			else:
				_tactical.update_state(snapshot)
				_tactical.focus_open.call_deferred()
		elif not snapshot.has("tactical") and _station != "tactical" and _tactical.visible:
			_tactical.visible = false
	if snapshot.get("shakedown") is Dictionary:
		var shk_tgt := str((snapshot["shakedown"] as Dictionary).get("target_id", ""))
		if not shk_tgt.is_empty() and shk_tgt != _last_shakedown_target_id:
			if _selected_target_id.is_empty() or _selected_target_id == _last_shakedown_target_id:
				_set_selected_target(shk_tgt)
			_last_shakedown_target_id = shk_tgt
	else:
		_last_shakedown_target_id = ""
	if not snapshot.armed or snapshot.role != "pilot":
		_wait_for_cut = false
	if previous.get("role") != snapshot.role or (previous.get("armed", false) and not snapshot.armed):
		_pilot.clear_demand()
		_last_demand = {}
	if not previous.is_empty() and not previous.armed and snapshot.armed and snapshot.role == "pilot":
		_view.tone("armed")
	if previous.get("armed", false) and not snapshot.armed:
		_view.tone("cut")
	if previous.get("dock_state", "FREE") != "HARD_LATCH" and snapshot.get("dock_state", "FREE") == "HARD_LATCH":
		_view.tone("latch")
	if (not previous.get("thermal_trip", false) and snapshot.get("thermal_trip", false)) or (previous.get("hud_bus_online", true) and not snapshot.get("hud_bus_online", true)):
		_view.tone("alarm")
	if not previous.get("finished", false) and snapshot.finished:
		_view.tone("finished")
	if _view != null and _view.sound_engine != null:
		var ng_v: Variant = snapshot.get("nav_guidance")
		var ret_now := bool((ng_v as Dictionary).get("retro_locked", false)) if ng_v is Dictionary else false
		if ret_now and not _prev_retro_locked:
			_view.sound_engine.play_instructor_cue("retro_lock")
		_prev_retro_locked = ret_now
		var shk_v: Variant = snapshot.get("shakedown")
		if shk_v is Dictionary:
			var shk_d: Dictionary = shk_v
			var gid_now := str(shk_d.get("gate_id", ""))
			if not _prev_shk_gate.is_empty() and gid_now != _prev_shk_gate:
				_view.sound_engine.play_instructor_cue("gate_open")
			_prev_shk_gate = gid_now
			var coach_v: Variant = shk_d.get("coaching")
			var coach_code := str((coach_v as Dictionary).get("code", "")) if coach_v is Dictionary else ""
			if not coach_code.is_empty() and coach_code != _prev_shk_coach:
				_view.sound_engine.play_instructor_cue("coach_caution")
			_prev_shk_coach = coach_code


func _on_closed(reason: String) -> void:
	_pilot.clear_demand()
	_wait_for_cut = false
	_last_demand = {}
	_stale = _seen_link
	_trace("disconnect", {"reason": reason})


func _on_ack(ack: Dictionary) -> void:
	_trace("ack", ack)
	if _tactical != null and ack.request_type == "tactical":
		_tactical.handle_ack(ack)
	if _cic_holotable != null and ack.request_type == "tactical":
		_cic_holotable.handle_tactical_ack(ack)
	if _shipos != null and ack.request_type == "shipos" and ack.status == "denied":
		if ack.reason == "unknown_shipos_command" and not _last_shipos_line.is_empty():
			var retry := _last_shipos_line
			_last_shipos_line = ""
			_send("phrase_draft", {"line": retry})
			return
		_shipos.append_line("DENIED: %s" % ack.reason, "fd826b")
	if _shipos != null and ack.request_type == "phrase_draft" and ack.status == "denied":
		_shipos.append_line("DENIED: %s" % ack.reason, "fd826b")
	if ack.status == "denied" and ack.request_type != "input":
		var reason := "%s · %s" % [ack.request_type.capitalize(), ReadoutLabels.reason_label(ack.reason)]
		if ack.reason == "out_of_tether_range" and ack.has("max_range_m"):
			reason = "Tether · Too far to grapple — close within %.0f m (<= 0.85 m/s)" % float(ack.get("max_range_m", 85.0))
		if _buffer.latest.has("shakedown"):
			if ack.request_type == "dock_latch" and ack.reason == "outside_dock_corridor":
				reason = DockingScope.latch_hint(_buffer.latest, _link.online and not _stale)
			_lesson_notice(reason)
		_notify(reason, 2_400_000)


func _on_display(snapshot: Dictionary) -> void:
	_displayed = snapshot
	_trace("display", snapshot)


func _next_action(now: int) -> String:
	if now < _notice_until_us:
		return _notice
	if _in_persistent_mode():
		if _buffer.latest.is_empty() or not _pu_client.is_online_fresh():
			return "PERSISTENT UNIVERSE · SYNCING TELEMETRY"
		if not _focused:
			return "FOCUS LOST · RETURN TO BRIDGE TO RECOVER"
		var dst := str(_buffer.latest.get("dock_state", "FREE"))
		var st_name := str(_buffer.latest.get("pu_reference_station_name", "")).to_upper()
		if not _pu_client.is_helm_holder():
			return "PU BRIDGE · ENTER CLAIM HELM · M ORBITAL · \\ CIC"
		if dst == "HARD_LATCH":
			return "DOCKED %s · U UNDOCK · M ORBITAL · \\ CIC" % (st_name if not st_name.is_empty() else "BERTH")
		if _wait_for_cut:
			return "WAITING FOR CUT CONFIRMATION"
		var pu_am := str(_buffer.latest.get("assist_mode", "MANUAL")).to_upper()
		var pu_ph := str(_buffer.latest.get("assist_phase", "")).to_upper()
		var dm_v: Variant = _buffer.latest.get("dock_metrics")
		var corr_ok: bool = dm_v is Dictionary and bool((dm_v as Dictionary).get("corridor_ok", false))
		if pu_am != "MANUAL" and pu_am != "ORBIT_PLAN":
			if pu_am == "DOCK_ALIGN" and corr_ok:
				return "DOCK ALIGN · READY TO LATCH · L DOCK · X ABORT · SPACE CUT"
			return "PU ASSIST · %s (%s) · X ABORT · SPACE CUT · WASD TAKEOVER" % [pu_am.replace("_", " "), pu_ph if not pu_ph.is_empty() else "ACTIVE"]
		if _pu_client.is_armed():
			if corr_ok:
				return "DOCK CORRIDOR READY · L LATCH · SPACE CUT · M ORBITAL"
			return "PU HELM LIVE (1×) · WASD/RF RCS · I DOCK ALIGN · K KILL VEL · SPACE CUT"
		if not _pilot.can_recover():
			return "NEUTRAL CONTROLS TO ARM PU HELM"
		return "ENTER ARM HELM · I DOCK ALIGN · K KILL VEL · H HOLD · SPACE CUT"
	if _stale:
		return "TELEMETRY FROZEN · WAIT FOR LOCAL LINK"
	if not _link.online or _buffer.latest.is_empty():
		return "WAITING FOR LOCAL FLIGHT LAB"
	if not _focused:
		return "FOCUS LOST · RETURN TO HELM TO RECOVER"
	if _link.version >= 2 and _station != "helm":
		var held: Array = _buffer.latest.get("held_seats", [])
		if _station in held:
			return "%s SEAT ACTIVE · BACKSPACE RELEASE" % _station.to_upper()
		if _station == "tactical":
			if "tactical" not in _buffer.latest.get("enabled_seats", []):
				return "TACTICAL SEAT UNAVAILABLE ON THIS SHIP"
			if _tactical.manages_focus():
				var claim_caption: String = _tactical.focused_claim_caption()
				return ("ENTER · " + claim_caption.to_upper()) if not claim_caption.is_empty() else "USE THE TACTICAL PANEL TO CLAIM A WATCH"
		var seat_owner: Variant = _buffer.latest.get("seat_owners", {}).get(_station)
		return "ENTER TO CLAIM %s SEAT" % _station.to_upper() if seat_owner == null else "%s SEAT OCCUPIED" % _station.to_upper()
	if not _is_pilot():
		return "ENTER TO CLAIM THE PILOT SEAT" if _buffer.latest.owner == null else "PILOT SEAT OCCUPIED"
	if _buffer.latest.get("dock_state", "FREE") == "HARD_LATCH":
		return "DOCKED HARD LATCH · U TO UNDOCK"
	if _wait_for_cut:
		return "WAITING FOR CUT CONFIRMATION"
	if _buffer.latest.armed:
		return "PILOT INPUT LIVE"
	if not _pilot.can_recover():
		return "NEUTRAL CONTROLS TO ARM"
	if not _buffer.latest.neutral_ready:
		return "WAITING FOR NEUTRAL CONFIRMATION"
	return "ENTER TO ARM · SPACE TO CUT"


func _device_activity() -> String:
	var labels := PackedStringArray()
	var activity := _pilot.raw_activity()
	for axis in Pilot.DEVICE_AXES:
		if activity.has(axis):
			labels.push_back("%s %+.2f" % [axis, activity[axis]])
	return "  ".join(labels)


func _notify(message: String, duration_us: int = 2_000_000) -> void:
	_notice = message
	_notice_until_us = Time.get_ticks_usec() + duration_us


func _trace(kind: String, fields: Dictionary) -> void:
	if _trace_file == null:
		return
	var entry := fields.duplicate()
	entry["event"] = kind
	entry["time_us"] = Time.get_ticks_usec()
	_trace_file.store_line(JSON.stringify(entry))
	_trace_file.flush()


func _capture(path: String) -> void:
	if DisplayServer.get_name() == "headless":
		return
	var image := get_viewport().get_texture().get_image()
	if image != null:
		image.save_png(path)


func _apply_sortie_presentation() -> void:
	if _buffer.latest.is_empty():
		return
	var epoch := str(_buffer.latest.get("epoch", ""))
	if epoch.is_empty() or epoch == _presentation_epoch:
		return
	_presentation_epoch = epoch
	_lesson_feedback_until_us = 0
	var tutorial := str(_buffer.latest.get("fixture", "")) in ["tutorial_01", "shakedown_00"]
	_cic_panels_enabled = not tutorial
	_view.instruments.declutter_mode = "TACTICAL" if tutorial else "FULL"
	_layout_cic_panels()


func _shakedown_hud_tier() -> int:
	var shk_v: Variant = _buffer.latest.get("shakedown")
	if shk_v is Dictionary:
		return clampi(int((shk_v as Dictionary).get("hud_tier", 5)), 0, 5)
	return 5


func _layout_cic_panels() -> void:
	var vp := get_viewport().get_visible_rect().size
	if vp.x <= 1.0 or vp.y <= 1.0:
		vp = Vector2(1280.0, 760.0)
	var declutter := str(_view.instruments.declutter_mode) if (_view != null and _view.instruments != null) else "FULL"
	var active_drawer_sz := Vector2(720.0, 424.0)
	if _comms != null and _comms.visible:
		active_drawer_sz = _comms.get_combined_minimum_size()
	elif _engineering != null and _engineering.visible:
		active_drawer_sz = _engineering.get_combined_minimum_size()
	elif _ops != null and _ops.visible:
		active_drawer_sz = _ops.get_combined_minimum_size()
	elif _command != null and _command.visible:
		active_drawer_sz = _command.get_combined_minimum_size()
	var tactical_open := _tactical != null and _tactical.visible
	if tactical_open:
		active_drawer_sz = Vector2(742.0, 478.0)
	var right_drawer_open := tactical_open or (_ops != null and _ops.visible) or (_engineering != null and _engineering.visible) or (_command != null and _command.visible) or (_comms != null and _comms.visible)
	if _view != null:
		_view.right_drawer_open = right_drawer_open
	var tier := _shakedown_hud_tier()
	var cic_right_vis: bool = (_cic_panels_enabled and tier >= 4) or right_drawer_open
	var dock_w := _cic_dock.get_combined_minimum_size().x if _cic_dock != null else 540.0
	var layout := LayoutRails.compute_layout(vp, {
		"declutter_mode": declutter,
		"helm_nav_size": _helm_nav.get_combined_minimum_size() if _helm_nav != null else Vector2(226.0, 396.0),
		"helm_plot_size": _helm_plot.get_combined_minimum_size() if _helm_plot != null else Vector2(296.0, 422.0),
		"right_drawer_size": active_drawer_sz,
		"shipos_size": _shipos.get_combined_minimum_size() if _shipos != null else Vector2(560.0, 300.0),
		"dock_scope_size": _dock_scope.custom_minimum_size if _dock_scope != null else Vector2(214.0, 214.0),
		"lobby_size": _lobby.get_combined_minimum_size() if _lobby != null else Vector2(656.0, 384.0),
		"calibration_size": _calibration.get_combined_minimum_size() if _calibration != null else Vector2(520.0, 290.0),
		"replay_size": _replay_theatre.custom_minimum_size if _replay_theatre != null else Vector2(780.0, 96.0),
		"cic_dock_width": maxf(460.0, dock_w),
		"cic_right_visible": cic_right_vis,
	})
	_last_layout = layout
	if _helm_nav != null:
		var nav_r: Rect2 = layout["helm_nav"]
		_helm_nav.position = nav_r.position
		_helm_nav.size = nav_r.size
	if _helm_plot != null:
		var plot_r: Rect2 = layout["helm_plot"]
		_helm_plot.position = plot_r.position
		_helm_plot.size = plot_r.size
	if _dock_scope != null:
		_dock_scope.position = (layout["dock_scope"] as Rect2).position
	if _orientation_pip != null:
		var pip_r: Rect2 = layout["orientation_pip"]
		_orientation_pip.position = pip_r.position
		_orientation_pip.size = pip_r.size
	if _cic_holotable != null:
		var holo_r: Rect2 = layout["cic_fullscreen"]
		_cic_holotable.position = holo_r.position
		_cic_holotable.size = holo_r.size
	if _shipos != null:
		var shipos_r: Rect2 = layout["shipos"]
		_shipos.position = shipos_r.position
		_shipos.size = shipos_r.size
	if _station == "helm":
		if _tactical != null:
			var tac_layout := LayoutRails.compute_layout(vp, {"declutter_mode": declutter, "right_drawer_size": Vector2(742.0, 478.0), "cic_dock_width": maxf(460.0, dock_w)})
			var tac_rect: Rect2 = tac_layout["right_drawer"]
			_tactical.position = tac_rect.position
			_tactical.size = tac_rect.size
		for dp in [_ops, _engineering, _command, _comms]:
			if dp != null:
				var dsz := (dp as Control).get_combined_minimum_size()
				var dlay := LayoutRails.compute_layout(vp, {"declutter_mode": declutter, "right_drawer_size": dsz, "cic_dock_width": maxf(460.0, dock_w)})
				var dr_rect: Rect2 = dlay["right_drawer"]
				(dp as Control).position = dr_rect.position
				(dp as Control).size = dr_rect.size
	if _lobby != null:
		_lobby.position = (layout["lobby"] as Rect2).position
	if _calibration != null:
		_calibration.position = (layout["calibration"] as Rect2).position
	if _replay_theatre != null:
		_replay_theatre.position = (layout["replay_theatre"] as Rect2).position
	if _cic_dock != null:
		_cic_dock.position = (layout["cic_dock"] as Rect2).position
	if _shakedown_bar != null:
		var ssz := _shakedown_bar.get_combined_minimum_size()
		var shk_y := 164.0
		if _view != null and _view.instruments != null and _view.instruments.has_method("shakedown_strip_bottom_y"):
			shk_y = maxf(164.0, float(_view.instruments.shakedown_strip_bottom_y(vp.x)) + 4.0)
		_shakedown_bar.position = Vector2((vp.x - ssz.x) * 0.5, shk_y)


func _animate_drawer(panel: Control, show_panel: bool, slide_dx: float = 24.0) -> void:
	if panel == null:
		return
	if DisplayServer.get_name() == "headless":
		panel.visible = show_panel
		panel.modulate.a = 1.0
		return
	if show_panel:
		var target_x := panel.position.x
		panel.visible = true
		panel.position.x = target_x + slide_dx
		panel.modulate.a = 0.0
		var tw := create_tween().set_parallel(true)
		tw.tween_property(panel, "position:x", target_x, 0.14).set_trans(Tween.TRANS_CUBIC).set_ease(Tween.EASE_OUT)
		tw.tween_property(panel, "modulate:a", 1.0, 0.14).set_trans(Tween.TRANS_CUBIC).set_ease(Tween.EASE_OUT)
	else:
		panel.visible = false
		panel.modulate.a = 1.0


func _toggle_station_panel(which: String) -> void:
	var target: Control = null
	match which:
		"ops":
			target = _ops
		"engineering":
			target = _engineering
		"command":
			target = _command
		"tactical":
			if _station == "tactical" or _buffer.latest.has("tactical"):
				target = _tactical
		"comms":
			target = _comms
	if target == null:
		return
	var next_vis := not target.visible
	for other in [_ops, _engineering, _command, _comms, _tactical]:
		if other != null and other != target and next_vis:
			other.visible = false
	_layout_cic_panels()
	if _station != "helm":
		_layout_companion_panels()
	_animate_drawer(target, next_vis, 26.0)
	_sync_cic_panels()
	if target == _tactical and next_vis:
		_pilot.clear_demand()
		_tactical.update_state(_buffer.latest, _link.online and not _stale)
		_tactical.focus_open.call_deferred()
	elif target == _tactical:
		var opener := _dock_btns.get("tac") as Button
		if opener != null and opener.is_visible_in_tree():
			opener.grab_focus()


func _restore_tactical_after_lobby() -> void:
	if _return_lobby_to_tactical:
		_return_lobby_to_tactical = false
		if _buffer.latest.has("tactical") and not _tactical.visible:
			_toggle_station_panel("tactical")
	_sync_cic_panels()


func _lesson_notice(message: String) -> void:
	_lesson_feedback = message
	_feedback_gate = str(_buffer.latest.get("shakedown", {}).get("gate_id", ""))
	_lesson_feedback_until_us = Time.get_ticks_usec() + 3_000_000


func _training_prompt(now: int, selected: String) -> Dictionary:
	if not _buffer.latest.get("shakedown") is Dictionary:
		return {}
	if _feedback_gate != _buffer.latest.shakedown.get("gate_id", ""):
		_lesson_feedback_until_us = 0
	return TrainingGuidance.prompt(_buffer.latest, {
		"source": "HOTAS" if _pilot.device_active else "KEYBOARD",
		"fresh": _link.online and not _stale and not _buffer.stale(now),
		"neutral": _pilot.can_recover(), "focused": _focused, "cut_pending": _wait_for_cut,
		"selected": selected, "shipos": _shipos.visible, "engineering": _engineering.visible, "ops": _ops.visible,
	})


func _sync_cic_panels(lesson: Dictionary = {}) -> void:
	if _helm_nav == null or _helm_plot == null or _cic_dock == null:
		return
	var hud_online: bool = true if _buffer.latest.is_empty() else bool(_buffer.latest.get("hud_bus_online", true))
	var declutter_mode: String = str(_view.instruments.get("declutter_mode")) if (_view != null and _view.instruments != null) else "FULL"
	var declutter_min: bool = declutter_mode == "MINIMAL"
	var lobby_open := _lobby != null and _lobby.visible
	var holo_open := _cic_holotable != null and _cic_holotable.visible
	var right_drawer_open := (_tactical != null and _tactical.visible) or (_ops != null and _ops.visible) or (_engineering != null and _engineering.visible) or (_command != null and _command.visible) or (_comms != null and _comms.visible)
	if _view != null:
		_view.right_drawer_open = right_drawer_open
	var tier := _shakedown_hud_tier()
	if tier != _last_hud_tier:
		_last_hud_tier = tier
		_layout_cic_panels()
	var in_pu := _in_persistent_mode()
	var show_wings: bool = (not in_pu) and _cic_panels_enabled and _station == "helm" and hud_online and not declutter_min and not lobby_open and not holo_open
	if lesson.is_empty() and not in_pu and _buffer.latest.get("shakedown") is Dictionary:
		lesson = _training_prompt(Time.get_ticks_usec(), _active_target(""))
	var shipos_covers_nav := _shipos != null and _shipos.visible and _shipos.get_global_rect().intersects(_helm_nav.get_global_rect())
	_helm_nav.visible = show_wings and tier >= 1 and not shipos_covers_nav and not _buffer.latest.is_empty()
	_helm_plot.visible = show_wings and tier >= 4 and not right_drawer_open and not _buffer.latest.is_empty()
	if _dock_scope != null:
		var shipos_open := _shipos != null and _shipos.visible
		var show_scope: bool = (in_pu or _station == "helm") and tier >= 4 and hud_online and not declutter_min and not right_drawer_open and not shipos_open and not holo_open and not _buffer.latest.is_empty() and bool(_dock_scope.should_show(_buffer.latest))
		if not in_pu and _buffer.latest.get("shakedown") is Dictionary:
			show_scope = show_scope and _buffer.latest.shakedown.get("gate_id") == "M0.11"
			# A geometrically valid latch can still be unavailable after a cut or a seat change.
			if lesson.get("blocked", false) and _buffer.latest.get("dock_metrics") is Dictionary and _buffer.latest.dock_metrics.get("corridor_ok", false):
				show_scope = false
		_dock_scope.visible = show_scope
		if show_scope:
			_dock_scope.update_scope(_buffer.latest, (_pu_client.is_online_fresh() if in_pu else (_link.online and not _stale)))
	if _orientation_pip != null:
		var shipos_open2 := _shipos != null and _shipos.visible
		if not _buffer.latest.is_empty():
			_orientation_pip.update_state(_buffer.latest)
		var show_pip: bool = (in_pu or _station == "helm") and tier >= 2 and not lobby_open and not shipos_open2 and not _buffer.latest.is_empty() and bool(_orientation_pip.should_be_visible(declutter_mode, holo_open, hud_online))
		_orientation_pip.visible = show_pip
	_cic_dock.visible = (in_pu or _station == "helm") and hud_online and not holo_open and not _buffer.latest.is_empty()
	var insp_open: bool = _instrument_inspector != null and bool(_instrument_inspector.active)
	if _shakedown_bar != null:
		var shk_v: Variant = _buffer.latest.get("shakedown")
		var shk_mode := str((shk_v as Dictionary).get("mode", "CADET")).to_upper() if shk_v is Dictionary else "CADET"
		var show_shk := (_station == "helm") and hud_online and not lobby_open and not holo_open and not _buffer.latest.is_empty() and not bool(_buffer.latest.get("finished", false)) and (shk_v is Dictionary) and (shk_mode != "VETERAN")
		_shakedown_bar.visible = show_shk and not right_drawer_open and not _shipos.visible and not insp_open
		if show_shk:
			var shk_d: Dictionary = shk_v
			if _shakedown_cal_btn != null:
				_shakedown_cal_btn.visible = (str(shk_d.get("gate_id", "")) == "M0.2")
			if _shakedown_mode_btn != null:
				_shakedown_mode_btn.text = "Mode · %s" % ReadoutLabels.text(shk_mode)
			if _shakedown_mute_btn != null and _contextual_guide != null:
				_shakedown_mute_btn.text = "Show tips" if _contextual_guide.hints_muted else "Hide tips"
				_shakedown_mute_btn.add_theme_color_override("font_color", Color("a0a9bc") if _contextual_guide.hints_muted else Color("62f5a8"))
			var vp_w := get_viewport().get_visible_rect().size.x
			var ssz := _shakedown_bar.get_combined_minimum_size()
			var shk_y := 164.0
			if _view != null and _view.instruments != null and _view.instruments.has_method("shakedown_strip_bottom_y"):
				shk_y = maxf(164.0, float(_view.instruments.shakedown_strip_bottom_y(vp_w)) + 4.0)
			_shakedown_bar.position = Vector2((vp_w - ssz.x) * 0.5, shk_y)
	var local_ctx := {
		"source": "HOTAS" if _pilot.device_active else "KEYBOARD",
		"mapping": _pilot.mapping_label(),
		"lesson": lesson, "declutter": declutter_mode,
		"markers": _view.instruments.lesson_markers, "fresh": _link.online and not _stale,
		"nav_visible": _helm_nav.visible, "plot_visible": _helm_plot.visible,
		"pip_visible": _orientation_pip.visible, "scope_visible": _dock_scope.visible,
	}
	if _contextual_guide != null:
		var show_guide: bool = (_station == "helm") and not declutter_min and not right_drawer_open and not _shipos.visible and bool(_contextual_guide.should_show(_buffer.latest, hud_online, holo_open, lobby_open, insp_open))
		_contextual_guide.update_guide(_buffer.latest, local_ctx, _last_layout, show_guide)
	if _instrument_inspector != null and insp_open:
		_instrument_inspector.update_state(_buffer.latest, local_ctx, _last_layout)
	var hail_waiting: bool = not _buffer.latest.is_empty() and _buffer.latest.get("active_hail", null) != null
	var bcls: String = str(_buffer.latest.get("bridge_class", "MEDIUM_DECK")).to_upper()
	var sh_closed: bool = bool(_buffer.latest.get("bridge_shutter_closed", false))
	var wall_m: String = str(_buffer.latest.get("cam_wall_mode", "FWD_OPTICAL")).to_upper()
	var opt_st: String = str(_buffer.latest.get("optics_status", "NOMINAL")).to_upper()
	var dock_changed: bool = false
	if in_pu:
		var pu_keep := ["menu", "cic", "holo", "pip", "eng", "ops", "cmd", "comms", "lobby", "shipos", "hotas", "cam", "mission", "hud"]
		for tag_k in _dock_btns.keys():
			var db: Button = _dock_btns[tag_k]
			var want_vis: bool = str(tag_k) in pu_keep
			if db.visible != want_vis:
				db.visible = want_vis
				dock_changed = true
		if _dock_btns.has("cic") and (_dock_btns["cic"] as Button).text != "ORB [M]":
			(_dock_btns["cic"] as Button).text = "ORB [M]"
			(_dock_btns["cic"] as Button).tooltip_text = "Open Persistent Orbital / Sol Map [M]"
			dock_changed = true
	else:
		if _dock_btns.has("cic") and (_dock_btns["cic"] as Button).text != "NAV":
			(_dock_btns["cic"] as Button).text = "NAV"
			(_dock_btns["cic"] as Button).tooltip_text = "Navigation panels [F11]"
			dock_changed = true
		for tag_k in ["menu", "cic", "holo", "pip", "eng", "ops", "cmd", "comms", "lobby", "shipos", "hotas", "cam", "mission", "hud", "inspect"]:
			if _dock_btns.has(tag_k) and not (_dock_btns[tag_k] as Button).visible:
				(_dock_btns[tag_k] as Button).visible = true
				dock_changed = true
		if _dock_btns.has("tac"):
			var tb: Button = _dock_btns["tac"]
			var want_tac := _buffer.latest.has("tactical")
			if tb.visible != want_tac:
				tb.visible = want_tac
				dock_changed = true
		if _dock_btns.has("shutter"):
			var sb: Button = _dock_btns["shutter"]
			var want_sb: bool = (bcls == "MEDIUM_DECK")
			if sb.visible != want_sb:
				sb.visible = want_sb
				dock_changed = true
		if _dock_btns.has("wall"):
			var wb: Button = _dock_btns["wall"]
			var want_wb: bool = (bcls == "LARGE_CIC") or (bcls == "MEDIUM_DECK" and sh_closed)
			if wb.visible != want_wb:
				wb.visible = want_wb
				dock_changed = true
	if dock_changed and _cic_dock != null:
		_cic_dock.reset_size()
		call_deferred("_layout_cic_panels")
	for tag in _dock_btns:
		var b: Button = _dock_btns[tag]
		var active := false
		if tag == "cic":
			active = _cic_panels_enabled
		elif tag == "holo":
			active = holo_open
		elif tag == "pip" and _orientation_pip != null:
			active = _orientation_pip.display_mode != "HIDDEN"
		elif tag == "eng" and _engineering != null:
			active = _engineering.visible
		elif tag == "ops" and _ops != null:
			active = _ops.visible
		elif tag == "cmd" and _command != null:
			active = _command.visible
		elif tag == "tac" and _tactical != null:
			active = _tactical.visible
		elif tag == "comms" and _comms != null:
			active = _comms.visible
		elif tag == "lobby" and _lobby != null:
			active = _lobby.visible
		elif tag == "shipos" and _shipos != null:
			active = _shipos.visible
		elif tag == "hotas" and _calibration != null:
			active = _calibration.visible
		elif tag == "shutter":
			active = sh_closed
		elif tag == "wall":
			active = (wall_m != "FWD_OPTICAL")
		elif tag == "mission":
			active = _mission_card_open
		elif tag == "cam" and _view != null:
			var ci: Dictionary = _view.camera_facing_info(_buffer.display_pose(Time.get_ticks_usec()), _buffer.latest)
			var next_cam_txt := "CAM: %s" % str(ci.get("short", "BRIDGE"))
			if b.text != next_cam_txt:
				b.text = next_cam_txt
				dock_changed = true
			active = (_view.camera_mode != "HELM_COCKPIT") and not bool(ci.get("is_rear_facing", false))
			if bool(ci.get("is_rear_facing", false)):
				b.add_theme_color_override("font_color", Color("ff6b5c"))
				continue
		elif tag == "inspect" and _instrument_inspector != null:
			active = _instrument_inspector.active
		var bcol := Color("62f5a8") if active else (Color("fd826b") if (tag == "wall" and opt_st in ["OFFLINE", "DESTROYED"]) else (Color("ffb275") if ((tag == "comms" and hail_waiting) or (tag == "wall" and opt_st == "DEGRADED")) else Color("a0a9bc")))
		b.add_theme_color_override("font_color", bcol)
	if not _buffer.latest.is_empty():
		var tgt := _active_target("")
		if _helm_nav.visible:
			_helm_nav.update_state(_buffer.latest, tgt)
		if _helm_plot.visible:
			_helm_plot.update_state(_buffer.latest, tgt)
		if holo_open and (not in_pu or _pu_context == "TACTICAL"):
			var trks_d: Variant = _buffer.latest.get("tracks")
			var cic_tgt := _selected_target_id if (not _selected_target_id.is_empty() and trks_d is Dictionary and (trks_d as Dictionary).has(_selected_target_id)) else tgt
			_cic_holotable.update_state(_buffer.latest, cic_tgt, _stale, (_pu_client.is_online_fresh() if in_pu else _link.online))
	elif holo_open and not in_pu:
		_cic_holotable.update_state({}, "", _stale, _link.online)


func _handle_dock_action(tag: String) -> void:
	match tag:
		"menu":
			if _pause_menu != null:
				_pause_menu.visible = not _pause_menu.visible
				if _pause_menu.visible:
					_pilot.clear_demand()
		"cic":
			if _in_persistent_mode():
				set_pu_context("ORBITAL")
				return
			_cic_panels_enabled = not _cic_panels_enabled
			if _shakedown_hud_tier() < 1:
				_lesson_notice("Navigation opens in lesson 2. Choose Qualified for all instruments.")
			_layout_cic_panels()
			_sync_cic_panels()
		"holo":
			if _in_persistent_mode():
				set_pu_context("TACTICAL")
				return
			_toggle_holotable()
		"pip":
			if _orientation_pip != null:
				if _shakedown_hud_tier() < 2:
					_lesson_notice("The nose and travel inset opens in lesson 4.")
				var pm_pip: String = _orientation_pip.cycle_display_mode()
				_layout_cic_panels()
				_sync_cic_panels()
				_notify("ORIENTATION GHOST PiP: %s" % pm_pip, 1_200_000)
		"eng":
			if (_in_persistent_mode() or _link.version >= 2) and _engineering != null:
				_toggle_station_panel("engineering")
		"ops":
			if (_in_persistent_mode() or _link.version >= 2) and _ops != null:
				_toggle_station_panel("ops")
		"cmd":
			if (_in_persistent_mode() or _link.version >= 2) and _command != null:
				_toggle_station_panel("command")
		"tac":
			_toggle_station_panel("tactical")
		"comms":
			if (_in_persistent_mode() or _link.version >= 2) and _comms != null:
				_toggle_station_panel("comms")
		"lobby":
			if _lobby != null:
				_lobby.visible = not _lobby.visible
				if not _lobby.visible:
					_restore_tactical_after_lobby()
				else:
					if _in_persistent_mode() and _pu_client != null:
						_pu_client.fetch_squadron()
						_pu_client.fetch_ship_grants()
					_sync_cic_panels()
		"shipos":
			if _shipos != null:
				_shipos.toggle_open()
		"hotas":
			if _calibration != null:
				_calibration.visible = not _calibration.visible
		"shutter":
			_toggle_bridge_shutter()
		"wall":
			_cycle_cam_wall_mode()
		"cam":
			_cycle_camera_view()
		"mission":
			_mission_card_open = not _mission_card_open
			_sync_cic_panels()
		"hud":
			if _view != null and _view.instruments != null:
				var modes := ["TACTICAL", "FULL", "MINIMAL"] if str(_buffer.latest.get("fixture", "")) in ["tutorial_01", "shakedown_00"] else ["FULL", "TACTICAL", "MINIMAL"]
				var idx := (modes.find(_view.instruments.declutter_mode) + 1) % modes.size()
				_view.instruments.declutter_mode = modes[idx]
				_sync_cic_panels()
				_notify("HUD: %s" % modes[idx], 1_000_000)
		"inspect":
			if _instrument_inspector != null:
				var on_i: bool = _instrument_inspector.toggle_active()
				_sync_cic_panels()
				_notify("INSTRUMENT INSPECTOR [?]: %s" % ("ACTIVE" if on_i else "CLOSED"), 1_200_000)


func _toggle_bridge_shutter() -> void:
	if _buffer.latest.is_empty():
		return
	var bcls: String = str(_buffer.latest.get("bridge_class", "MEDIUM_DECK")).to_upper()
	if bcls == "LARGE_CIC":
		_notify("ARMORED CIC IS ALREADY 100% WINDOWLESS", 1_600_000)
		return
	if bcls != "MEDIUM_DECK":
		_notify("NO ARMOR SHUTTERS ON DIRECT CANOPY HULL", 1_600_000)
		return
	var next_closed: bool = not bool(_buffer.latest.get("bridge_shutter_closed", false))
	_send("engineering", {"action": "bridge_shutter", "params": {"closed": next_closed}}, _key_id)
	_notify("BLAST SHUTTERS: %s" % ("CLOSING" if next_closed else "OPENING"), 1_500_000)


func _cycle_cam_wall_mode() -> void:
	if _buffer.latest.is_empty():
		return
	var bcls: String = str(_buffer.latest.get("bridge_class", "MEDIUM_DECK")).to_upper()
	if bcls == "SMALL_CANOPY":
		_notify("NO SYNTHETIC CAM WALL ON DIRECT CANOPY HULL", 1_600_000)
		return
	var order := ["FWD_OPTICAL", "AFT_RETRO", "DOCK_CAM", "SYNTHETIC_WIRE"]
	var cur := str(_buffer.latest.get("cam_wall_mode", "FWD_OPTICAL")).to_upper()
	var idx: int = (order.find(cur) + 1) % order.size()
	var next_m: String = order[idx]
	_send("engineering", {"action": "cam_wall_mode", "params": {"mode": next_m}}, _key_id)
	_camera_toast_until_us = Time.get_ticks_usec() + 2_500_000
	_notify("CAM WALL: %s" % next_m.replace("_", " "), 1_800_000)


func _cycle_camera_view() -> void:
	if _view == null:
		return
	var cams := ["HELM_COCKPIT", "CONSOLE_LOOK", "ORBIT_EXTERIOR", "TARGET_TRACK"]
	var cidx := (cams.find(_view.camera_mode) + 1) % cams.size()
	_view.camera_mode = cams[cidx]
	_view.freelook_yaw = 0.0
	_view.freelook_pitch = 0.0
	_camera_toast_until_us = Time.get_ticks_usec() + 2_500_000
	var ci: Dictionary = _view.camera_facing_info(_buffer.display_pose(Time.get_ticks_usec()), _buffer.latest)
	_notify("CAMERA · %s" % str(ci.get("label", cams[cidx])), 1_800_000)
	_sync_cic_panels()


func _build_pu_mission_overlay() -> Dictionary:
	var raw: Dictionary = _pu_client.latest_raw_state if _pu_client != null else {}
	var sid := str(raw.get("ship_id", _pu_client.ship_id if _pu_client != null else "hesper_01"))
	var plan_v: Variant = raw.get("active_plan")
	var plan: Dictionary = plan_v if plan_v is Dictionary else {}
	var fid := str(raw.get("fidelity", _buffer.latest.get("dock_state", "ACTIVE"))).to_upper()
	var dst_st := str(plan.get("dest_station_id", plan.get("destination_station_id", "")))
	var dst_berth := str(plan.get("dest_berth_id", plan.get("destination_berth_id", "")))
	var phase := str(plan.get("phase", "")).to_upper()
	var fuel_kg := float(_buffer.latest.get("main_fuel_kg", 0.0))
	var fuel_cap := maxf(1.0, float(_buffer.latest.get("main_fuel_cap_kg", 100.0)))
	var temp_k := float(_buffer.latest.get("drive_temp_k", 300.0))
	var warns: Array = []
	if fuel_kg / fuel_cap < 0.25:
		warns.append("LOW_FUEL")
	if temp_k >= float(_buffer.latest.get("t_warn_k", 1100.0)):
		warns.append("HIGH_TEMP")
	var active_ctr := {}
	if _pu_client != null:
		for ct in _pu_client.latest_contracts:
			if ct is Dictionary and str(ct.get("assigned_ship_id", "")) == sid and str(ct.get("status", "")).to_upper() in ["RESERVED", "ACCEPTED", "IN_PROGRESS"]:
				active_ctr = ct
				break
	var step := "Free Flight · Open Orbital Map [M] to plot a route"
	var wins: Array = ["Use [M] Orbital Map to plan transfers, accept contracts, and dock"]
	if not active_ctr.is_empty():
		var c_dst := ReadoutLabels.text(str(active_ctr.get("destination_station_id", "")))
		var c_comm := ReadoutLabels.text(str(active_ctr.get("commodity_id", "cargo")))
		step = "Contract: Deliver %s to %s" % [c_comm, c_dst]
		wins = ["Deliver %s to %s (%s)" % [c_comm, c_dst, str(active_ctr.get("title", "Contract"))]]
	elif not dst_st.is_empty() and str(plan.get("status", "")).to_upper() in ["EXECUTING", "HOLDING", "APPROVED"]:
		var bt_v: Variant = plan.get("brachistochrone_telemetry")
		var bt: Dictionary = bt_v if bt_v is Dictionary else {}
		if not bt.is_empty():
			var b_ph := str(bt.get("burn_phase", phase)).to_upper()
			var b_g := float(bt.get("accel_g", plan.get("accel_g", 0.3)))
			var flip_txt := ""
			if bt.get("flip_in_s") != null and not bool(bt.get("flip_passed", false)):
				var fs := maxf(0.0, float(bt.get("flip_in_s", 0.0)))
				flip_txt = " · FLIP IN %02d:%02d" % [int(fs / 60.0), int(fmod(fs, 60.0))] if fs < 7200.0 else (" · FLIP IN %.1fh" % (fs / 3600.0))
			elif b_ph == "FLIP":
				flip_txt = " · 180° FLIP TURNAROUND"
			elif b_ph == "BRAKE":
				flip_txt = " · DECEL BURN"
			step = "Epstein %.1fG %s -> %s%s" % [b_g, b_ph, ReadoutLabels.text(dst_st), flip_txt]
		else:
			step = "Voyage -> %s (%s)" % [ReadoutLabels.text(dst_st), ReadoutLabels.text(phase if not phase.is_empty() else "TRANSIT")]
		wins = ["Complete transfer to %s%s" % [ReadoutLabels.text(dst_st), (" · " + ReadoutLabels.text(dst_berth)) if not dst_berth.is_empty() else ""]]
	elif fid == "DOCKED" or str(_buffer.latest.get("dock_state", "")) == "HARD_LATCH":
		var st_n := ReadoutLabels.text(str(raw.get("docked_station_id", _buffer.latest.get("pu_reference_station_name", "depot"))))
		step = "Docked at %s · [U] Undock or [M] Orbital" % st_n
	var sit := "PU %s · Fuel %d%% (%.0f kg) · %.0f K" % [ReadoutLabels.text(sid), int(round(100.0 * fuel_kg / fuel_cap)), fuel_kg, temp_k]
	var brief := {
		"mission_id": "persistent_universe",
		"title": "Persistent Universe · %s" % ReadoutLabels.text(sid),
		"summary": "Live persistent Solar System career. Ships keep moving when you disconnect.",
		"role_hint": "Helm / Captain · [M] Orbital Map · [\\] 3D CIC · [C] Camera · [Alt+M] Toggle Brief",
		"win_conditions": wins,
		"loss_conditions": ["Ship hull destroyed or stranded without propellant outside depot"],
		"key_landmarks": [],
	}
	var status := {"step": step, "sit": sit}
	if not warns.is_empty():
		status["warn"] = warns
	return {"brief": brief, "status": status}


func _layout_companion_panels() -> void:
	if _station not in ["engineering", "ops", "command", "tactical"]:
		return
	var vp := get_viewport().get_visible_rect().size
	if vp.x <= 1.0 or vp.y <= 1.0:
		vp = Vector2(1280.0, 760.0)
	var declutter := str(_view.instruments.declutter_mode) if (_view != null and _view.instruments != null) else "FULL"
	var layout := LayoutRails.compute_layout(vp, {"declutter_mode": declutter})
	var rail_top := maxf(88.0, float(layout["rail_top"]))
	var rail_bottom := float(layout["rail_bottom"])
	if _station == "tactical" and vp.y < 900.0:
		var compact_dash_y := vp.y - LayoutRails.dashboard_height_for(vp, "TACTICAL") - 26.0
		rail_bottom = compact_dash_y - 8.0
	var avail_h := maxf(240.0, rail_bottom - rail_top)
	if _tactical != null:
		var min_h := _tactical.get_combined_minimum_size().y
		var target_h := clampf(maxf(min_h, avail_h), 250.0, minf(620.0, avail_h))
		var tac_size := Vector2(clampf(vp.x - 36.0, 560.0, 960.0), target_h)
		_tactical.size = tac_size
		var actual_h := maxf(tac_size.y, _tactical.get_combined_minimum_size().y)
		var tac_y := clampf(rail_top + maxf(0.0, (avail_h - actual_h) * 0.5), 84.0, maxf(84.0, rail_bottom - actual_h))
		_tactical.position = Vector2(maxf(18.0, (vp.x - tac_size.x) * 0.5), tac_y)
	if _station == "tactical":
		return
	var panel: Control = _engineering if _station == "engineering" else (_ops if _station == "ops" else _command)
	if panel == null:
		return
	var psz := panel.get_combined_minimum_size()
	var clamped_h := minf(psz.y, avail_h)
	panel.position = Vector2(maxf(18.0, (vp.x - psz.x) * 0.5), rail_top + maxf(0.0, (avail_h - clamped_h) * 0.5))


func _leave(exit_code: int) -> void:
	_stop_embedded_server()
	if _link.online:
		if _link.version >= 2:
			for seat in _buffer.latest.get("held_seats", []):
				_send("release", {"seat": seat})
		elif _is_pilot():
			_send("release")
	_link.disconnect_link()
	get_tree().quit(exit_code)


func _apply_ui_settings(cfg: Dictionary) -> void:
	var pmode := str(cfg.get("palette_mode", "DEFAULT"))
	var fscale := float(cfg.get("ui_font_scale", 1.0))
	var shared_theme := ExpanseTheme.build_theme(pmode, fscale)
	if _tactical != null:
		_tactical.set_presentation(pmode, fscale)
	for ctrl in [
		_shipos, _engineering, _ops, _command, _comms, _lobby,
		_helm_nav, _helm_plot, _orientation_pip, _cic_holotable,
		_calibration, _replay_theatre, _cic_dock, _shakedown_bar, _main_menu, _pause_menu,
	]:
		if ctrl != null:
			(ctrl as Control).theme = shared_theme
			if ctrl.has_method("apply_ui_scale"):
				ctrl.apply_ui_scale(fscale, pmode)
	if _view != null:
		_view.freelook_sensitivity = clampf(float(cfg.get("freelook_sensitivity", 0.0045)), 0.001, 0.015)
		if _view.has_method("apply_graphics_tier"):
			_view.apply_graphics_tier(str(cfg.get("graphics_tier", "high")))
		if _view.instruments != null:
			_view.instruments.set_ui_scale(fscale)
			_view.instruments.onboarding_tips = bool(cfg.get("onboarding_tips", true))
		_propagate_palette(pmode)
		if _view.sound_engine != null and _view.sound_engine.has_method("set_bus_volume_linear"):
			var vols: Variant = cfg.get("bus_volumes")
			if vols is Dictionary:
				for bname in (vols as Dictionary):
					_view.sound_engine.set_bus_volume_linear(str(bname), float(vols[bname]))
			if _view.sound_engine.has_method("set_instructor_audio_mode"):
				_view.sound_engine.set_instructor_audio_mode(str(cfg.get("instructor_audio_mode", "VOICE+TEXT")))
	if _contextual_guide != null:
		_contextual_guide.set_ui_scale(fscale)
	if _instrument_inspector != null:
		_instrument_inspector.set_ui_scale(fscale)
	if _cic_holotable != null and _cic_holotable.has_method("set_ui_scale"):
		_cic_holotable.set_ui_scale(fscale)
	if _helm_plot != null and _helm_plot.plot_3d != null and _helm_plot.plot_3d.has_method("set_ui_scale"):
		_helm_plot.plot_3d.set_ui_scale(fscale)
	if _ops != null and _ops._map != null and _ops._map.has_method("set_ui_scale"):
		_ops._map.set_ui_scale(fscale)
	if _command != null and _command._fleet_map != null and _command._fleet_map.has_method("set_ui_scale"):
		_command._fleet_map.set_ui_scale(fscale)
	if _helm_nav != null:
		_layout_cic_panels()
		_sync_cic_panels()


func _toggle_holotable() -> void:
	if _cic_holotable == null:
		return
	var next_vis := not _cic_holotable.visible
	if next_vis and _shakedown_hud_tier() < 4:
		_lesson_notice("The 3D map opens in lesson 8. Choose Qualified to use it now.")
		return
	if next_vis:
		for other in [_ops, _engineering, _command, _comms, _shipos, _tactical]:
			if other != null:
				other.visible = false
		# Clear held flight keys locally without issuing a ship command or changing seats
		_pilot._down.clear()
		_freelook_dragging = false
		_cic_holotable.visible = true
		if _view != null and _view.has_method("set_cic_obscured"):
			_view.set_cic_obscured(true)
		_layout_cic_panels()
		_sync_cic_panels()
		_notify("CIC COMMAND VIEW OPEN [\\ or Esc TO RETURN]", 1_400_000)
	else:
		_cic_holotable.visible = false
		if _cic_holotable.holotable != null and _cic_holotable.holotable.has_method("clear_held_keys"):
			_cic_holotable.holotable.clear_held_keys()
		_on_cic_closed()
		_notify("RETURNED TO %s [\\ FOR CIC]" % ("WATCH CONSOLE" if _station == "tactical" else "COCKPIT"), 1_200_000)


func _on_cic_closed() -> void:
	if _pu_client != null and _pu_client.active and not _link.online:
		_exit_persistent_to_menu()
		return
	if _view != null and _view.has_method("set_cic_obscured"):
		_view.set_cic_obscured(false)
	if _station == "tactical" and _tactical != null:
		_tactical.visible = true
		_layout_companion_panels()
		if not _buffer.latest.is_empty():
			_tactical.update_state(_buffer.latest, _link.online and not _stale)
	_layout_cic_panels()
	_sync_cic_panels()


func _in_persistent_mode() -> bool:
	return _pu_client != null and _pu_client.active and not _link.online


func set_pu_context(ctx: String) -> void:
	if not _in_persistent_mode():
		return
	var target := ctx.to_upper()
	if target not in ["BRIDGE", "ORBITAL", "TACTICAL"]:
		target = "ORBITAL"
	_pu_context = target
	if target == "BRIDGE":
		if _pu_client != null:
			_pu_client.set_bridge_active(true)
		if _cic_holotable != null:
			if _cic_holotable.holotable != null and _cic_holotable.holotable.has_method("clear_held_keys"):
				_cic_holotable.holotable.clear_held_keys()
			_cic_holotable.visible = false
		if _view != null and _view.has_method("set_cic_obscured"):
			_view.set_cic_obscured(false)
		_layout_cic_panels()
		_sync_cic_panels()
		_notify("3D PERSISTENT BRIDGE · ENTER CLAIM/ARM · M ORBITAL · \\ CIC", 2_000_000)
	else:
		_pilot._down.clear()
		_freelook_dragging = false
		if _pu_client != null:
			_pu_client.set_bridge_active(target == "TACTICAL")
		if _cic_holotable != null:
			_cic_holotable.visible = true
			_cic_holotable.set_orbital_view_enabled(target == "ORBITAL")
		if _view != null and _view.has_method("set_cic_obscured"):
			_view.set_cic_obscured(true)
		_layout_cic_panels()
		_sync_cic_panels()


func _on_pu_flight_snapshot(fsnap: Dictionary) -> void:
	if not _in_persistent_mode() or fsnap.is_empty():
		return
	var prev := _buffer.latest
	if not _buffer.accept(fsnap, Time.get_ticks_usec()):
		return
	_stale = false
	var srv_sel := str(fsnap.get("selected_target_id", ""))
	if not srv_sel.is_empty():
		var ref_sid := str(fsnap.get("pu_reference_station_id", ""))
		var ref_bid := str(fsnap.get("berth_id", "")) if fsnap.get("berth_id") != null else ""
		_selected_target_id = ref_bid if (srv_sel == ref_sid and not ref_bid.is_empty()) else srv_sel
	if not bool(fsnap.get("armed", false)) or str(fsnap.get("role", "")) != "pilot":
		_wait_for_cut = false
	if prev.get("role") != fsnap.get("role") or (bool(prev.get("armed", false)) and not bool(fsnap.get("armed", false))):
		_pilot.clear_demand()
		_last_demand = {}
	if not prev.is_empty():
		if not bool(prev.get("armed", false)) and bool(fsnap.get("armed", false)) and str(fsnap.get("role", "")) == "pilot":
			_view.tone("armed")
		if bool(prev.get("armed", false)) and not bool(fsnap.get("armed", false)):
			_view.tone("cut")
		if str(prev.get("dock_state", "FREE")) != "HARD_LATCH" and str(fsnap.get("dock_state", "FREE")) == "HARD_LATCH":
			_view.tone("latch")
	var fx_v: Variant = fsnap.get("combat_fx_events")
	if fx_v is Array and _view != null:
		var seen_tick := int(_pu_last_fx_tick)
		var max_t := seen_tick
		for fx_i in (fx_v as Array):
			if not (fx_i is Dictionary):
				continue
			var fxt := int((fx_i as Dictionary).get("tick", 0))
			var fxr := str((fx_i as Dictionary).get("reason", ""))
			if fxt <= seen_tick or fxr.is_empty():
				continue
			if fxt > max_t:
				max_t = fxt
			if _view.sound_engine != null and _view.sound_engine.has_method("trigger_fx"):
				_view.sound_engine.trigger_fx(fxr)
			if _view.instruments != null and _view.instruments.has_method("trigger_hit_marker"):
				if fxr == "target_neutralized":
					_view.instruments.trigger_hit_marker("kill", "TARGET DESTROYED")
				elif fxr == "target_subsystem_hit":
					_view.instruments.trigger_hit_marker("hit", "IMPACT")
		_pu_last_fx_tick = max_t


func _on_pu_command_ack(cmd_type: String, res: Dictionary) -> void:
	if not _in_persistent_mode() or cmd_type == "input":
		return
	var ok_c := str(res.get("status", "")) == "accepted"
	var rsn := str(res.get("reason", "")).replace("_", " ").to_upper()
	if ok_c:
		match cmd_type:
			"claim":
				var c_seat := str(res.get("seat", "helm")).to_upper()
				_notify("PU %s CLAIMED%s" % [c_seat, " · ENTER TO ARM" if c_seat == "HELM" else ""], 1_800_000)
			"arm":
				_pu_last_input_us = 0
				_last_demand = {}
				_refresh(Time.get_ticks_usec())
				_notify("PU HELM ARMED · 1× LIVE CONTROL", 1_800_000)
			"cut":
				_wait_for_cut = false
				_notify("PU HARD CUT LATCHED", 1_800_000)
			"undock":
				_notify("UNDOCKED · CLEAR STATION COLLAR", 2_000_000)
			"dock":
				_notify("DOCKED HARD LATCH", 2_200_000)
			"release":
				_notify("PU %s RELEASED" % str(res.get("seat", "helm")).to_upper(), 1_600_000)
			"engineering":
				_notify("PU ENG: %s" % rsn, 1_800_000)
			"ops":
				_notify("PU OPS: %s" % rsn, 1_800_000)
			"command":
				_notify("PU CMD: %s" % rsn, 1_800_000)
			"watch_officer":
				_notify("PU WATCH: %s" % rsn, 1_800_000)
			"resupply_ship":
				var x_val = res.get("transferred", "")
				var x_u := str(res.get("unit", ""))
				var x_tgt := ReadoutLabels.text(str(res.get("target_ship_id", "")))
				_notify("PU UMBILICAL: +%s %s -> %s" % [str(x_val), x_u, x_tgt], 2_200_000)
			"tether":
				_notify("PU TOW TETHER: %s" % rsn, 2_000_000)
			"shipos":
				if _shipos != null:
					var lines_v: Variant = res.get("lines", [])
					if lines_v is Array and not (lines_v as Array).is_empty():
						for ln in (lines_v as Array):
							_shipos.append_line(str(ln), "8de4dd")
					else:
						_shipos.append_line("OK: %s" % rsn, "62f5a8")
			"chat":
				var msg_d: Variant = res.get("message")
				if _shipos != null and msg_d is Dictionary:
					var cid_m := int((msg_d as Dictionary).get("id", 0))
					if cid_m > _shipos._last_chat_id:
						_shipos._last_chat_id = cid_m
						_shipos.append_line("[%s] %s" % [str((msg_d as Dictionary).get("seat", "crew")).to_upper(), str((msg_d as Dictionary).get("text", ""))], "b3a1de")
			"assist":
				var m_lbl := str(res.get("mode", "ASSIST")).replace("_", " ").to_upper()
				_notify("PU ASSIST · %s ENGAGED · X ABORT" % m_lbl, 2_000_000)
			"abort_assist":
				_notify("PU ASSIST ABORTED · MANUAL", 1_800_000)
			"select_target":
				var st_tid := str(res.get("target_id", ""))
				_notify("PU TARGET · %s" % (ReadoutLabels.text(st_tid) if not st_tid.is_empty() else "AUTO"), 1_500_000)
	else:
		_notify("%s DENIED · %s" % [cmd_type.to_upper(), rsn if not rsn.is_empty() else "REJECTED"], 2_600_000)


func _enter_persistent_universe(cfg: Dictionary) -> void:
	if _mobile_hud != null:
		_mobile_hud.clear_flight_touch()
	_stop_embedded_server()  # Stops only temporary scenario host; NEVER touches detached persistent server!
	if _link.online:
		_link.disconnect_link()
	_pilot.clear_demand()
	_pilot._down.clear()
	_last_demand = {}
	_buffer.clear()
	_displayed = {}
	_seen_link = false
	_stale = false
	_wait_for_cut = false
	_pu_context = "ORBITAL"
	_pu_last_input_us = 0
	if _view != null:
		if _view.has_method("stop_all_audio"):
			_view.stop_all_audio()
		if _view.has_method("set_cic_obscured"):
			_view.set_cic_obscured(true)
	for pnl in [_engineering, _ops, _command, _tactical, _comms, _lobby, _shipos, _calibration, _helm_nav, _helm_plot, _dock_scope, _cic_dock, _shakedown_bar, _contextual_guide, _replay_theatre]:
		if pnl != null:
			(pnl as Control).visible = false
	if _main_menu != null:
		_main_menu.visible = false
	if _pause_menu != null:
		_pause_menu.visible = false
	if _cic_holotable != null:
		_cic_holotable.visible = true
		_cic_holotable.set_persistent_mode(true)
		_cic_holotable.update_persistent_header("PERSISTENT UNIVERSE · CONNECTING", "CERES ORBITAL SECTOR")
		_layout_cic_panels()
	if _mobile_hud != null:
		_mobile_hud.update_orbital_state({})
	if _pu_client != null:
		_pu_client.connect_to_server(
			str(cfg.get("server_url", "http://127.0.0.1:8770")),
			str(cfg.get("account_token", "")),
			str(cfg.get("ship_id", "hesper_01")),
			str(cfg.get("admin_token", ""))
		)
	if _mobile_mode:
		set_pu_context("BRIDGE")
		if _view != null:
			_view.camera_mode = "ORBIT_EXTERIOR"
		if _cic_dock != null:
			_cic_dock.visible = false
		if _mobile_hud != null:
			_mobile_hud.set_active(true, false)


func _notification(what: int) -> void:
	if _mobile_hud == null:
		return
	if what == NOTIFICATION_APPLICATION_PAUSED:
		_set_focus(false)
	elif what == NOTIFICATION_APPLICATION_RESUMED:
		_set_focus(get_window().has_focus())
	elif what == NOTIFICATION_WM_GO_BACK_REQUEST:
		_mobile_hud.cancel_interaction()
		var focus := get_viewport().gui_get_focus_owner()
		if focus is LineEdit or focus is TextEdit:
			focus.release_focus()
		elif _pause_menu.visible:
			_pause_menu.hide()
		elif not _mobile_hud.close_page():
			_pause_menu.show()


func _exit_persistent_to_menu() -> void:
	if _mobile_hud != null:
		_mobile_hud.clear_flight_touch()
		_mobile_hud.show_connect_screen(true)
	if _pause_menu != null:
		_pause_menu.visible = false
	_pilot.clear_demand()
	_pilot._down.clear()
	_last_demand = {}
	_pu_context = "ORBITAL"
	_buffer.clear()
	_displayed = {}
	_wait_for_cut = false
	if _pu_client != null:
		_pu_client.disconnect_from_server()
	for pnl in [_dock_scope, _orientation_pip, _cic_dock, _calibration]:
		if pnl != null:
			(pnl as Control).visible = false
	if _cic_holotable != null:
		if _cic_holotable.holotable != null and _cic_holotable.holotable.has_method("clear_held_keys"):
			_cic_holotable.holotable.clear_held_keys()
		_cic_holotable.set_persistent_mode(false)
		_cic_holotable.set_orbital_view_enabled(false)
		_cic_holotable.visible = false
	if _view != null:
		if _view.has_method("stop_all_audio"):
			_view.stop_all_audio()
		if _view.has_method("set_cic_obscured"):
			_view.set_cic_obscured(false)
	_sync_cic_panels()
	if _mobile_mode:
		if _main_menu != null:
			_main_menu.visible = false
		if _view != null and _view.has_method("set_cic_obscured"):
			_view.set_cic_obscured(false)
		if _mobile_hud != null:
			_mobile_hud.set_active(true, true)
			_mobile_hud.update_snapshot({}, false, "Disconnected — persistent server continues running.")
		return
	if _main_menu != null:
		_main_menu.visible = true
		_main_menu.select_tab("persistent")
		_main_menu.set_launch_status("Disconnected from view — persistent server continues running unattended.", false)


func _propagate_palette(pmode: String) -> void:
	if _view != null and _view.instruments != null:
		_view.instruments.set_palette_mode(pmode)
	if _helm_nav != null and _helm_nav.navball != null and _helm_nav.navball.has_method("set_palette_mode"):
		_helm_nav.navball.set_palette_mode(pmode)
	if _orientation_pip != null and _orientation_pip.has_method("set_palette_mode"):
		_orientation_pip.set_palette_mode(pmode)
	if _cic_holotable != null and _cic_holotable.has_method("set_palette_mode"):
		_cic_holotable.set_palette_mode(pmode)
	if _helm_plot != null and _helm_plot.plot_3d != null and _helm_plot.plot_3d.has_method("set_palette_mode"):
		_helm_plot.plot_3d.set_palette_mode(pmode)
	if _ops != null and _ops._map != null and _ops._map.has_method("set_palette_mode"):
		_ops._map.set_palette_mode(pmode)
	if _command != null and _command._fleet_map != null and _command._fleet_map.has_method("set_palette_mode"):
		_command._fleet_map.set_palette_mode(pmode)
	if _tactical != null:
		_tactical.set_presentation(pmode, _tactical._scale)
	for scaled_ctrl in [_engineering, _ops, _command, _helm_nav, _helm_plot, _comms, _shipos]:
		if scaled_ctrl != null and scaled_ctrl.has_method("apply_ui_scale"):
			scaled_ctrl.apply_ui_scale(float(scaled_ctrl.get("ui_font_scale")), pmode)
	if _engineering != null:
		_engineering.set_thermal_palette(pmode)
	if _contextual_guide != null and _contextual_guide.has_method("set_palette_mode"):
		_contextual_guide.set_palette_mode(pmode)
	if _instrument_inspector != null and _instrument_inspector.has_method("set_palette_mode"):
		_instrument_inspector.set_palette_mode(pmode)


func _build_pause_menu() -> Control:
	var overlay := ColorRect.new()
	overlay.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	overlay.color = Color(0.015, 0.025, 0.048, 0.72)
	overlay.mouse_filter = Control.MOUSE_FILTER_STOP
	overlay.theme = ExpanseTheme.build_theme()

	var center := CenterContainer.new()
	center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	overlay.add_child(center)

	var card := PanelContainer.new()
	card.custom_minimum_size = Vector2(360, 0)
	var sb := ExpanseTheme.make_panel_style("accent_amber", "DEFAULT", 2, 16, 0.92)
	card.add_theme_stylebox_override("panel", sb)
	center.add_child(card)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 10)
	card.add_child(vbox)

	var title := Label.new()
	title.text = "SYSTEM MENU  //  LIVE SHIP (SIM RUNNING)"
	title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	title.add_theme_font_override("font", ExpanseTheme.display_bold())
	title.add_theme_font_size_override("font_size", 16)
	title.add_theme_color_override("font_color", Color("ffb275"))
	vbox.add_child(title)

	var note := Label.new()
	note.text = "Physics runs authoritatively on the server.\nUse SPACE for Master Cut before stepping away."
	note.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	note.add_theme_font_size_override("font_size", 11)
	note.add_theme_color_override("font_color", Color("a0a9bc"))
	vbox.add_child(note)

	for spec in [
		["RESUME SORTIE  [ESC]", Color("62f5a8"), func() -> void: _pause_menu.visible = false],
		["RESTART MISSION  [F5]", Color("8de4dd"), func() -> void: _restart_current_sortie()],
		["RETURN TO MAIN MENU", Color("ffb275"), func() -> void: _return_to_main_menu()],
		["QUIT TO DESKTOP", Color("fd826b"), func() -> void: _leave(0)],
	]:
		var btn := Button.new()
		btn.text = str(spec[0])
		btn.focus_mode = Control.FOCUS_NONE
		btn.custom_minimum_size = Vector2(0, 36)
		btn.add_theme_font_size_override("font_size", 12)
		btn.add_theme_color_override("font_color", spec[1] as Color)
		btn.pressed.connect(spec[2] as Callable)
		vbox.add_child(btn)

	return overlay


func _restart_current_sortie() -> void:
	if _pause_menu != null:
		_pause_menu.visible = false
	if not _last_launch_cfg.is_empty():
		_link.disconnect_link()
		_buffer.clear()
		_displayed = {}
		_seen_link = false
		_stale = false
		_start_embedded_server(_last_launch_cfg)
		return
	_leave(42)


func _return_to_main_menu() -> void:
	if _pu_client != null and _pu_client.active and not _link.online:
		_exit_persistent_to_menu()
		return
	if _pause_menu != null:
		_pause_menu.visible = false
	_pilot.clear_demand()
	_last_demand = {}
	if _link.online:
		if _link.version >= 2:
			for seat in _buffer.latest.get("held_seats", []):
				_send("release", {"seat": seat})
		elif _is_pilot():
			_send("release")
	_link.disconnect_link()
	_stop_embedded_server()
	_buffer.clear()
	_displayed = {}
	_seen_link = false
	_stale = false
	_return_lobby_to_tactical = false
	_wait_for_cut = false
	for pnl in [_engineering, _ops, _command, _tactical, _comms, _lobby, _shipos, _calibration, _helm_nav, _helm_plot, _dock_scope, _cic_dock, _cic_holotable, _shakedown_bar, _contextual_guide, _replay_theatre]:
		if pnl != null:
			(pnl as Control).visible = false
	if _view != null:
		if _view.has_method("stop_all_audio"):
			_view.stop_all_audio()
		if _view.has_method("set_cic_obscured"):
			_view.set_cic_obscured(false)
	if _instrument_inspector != null:
		_instrument_inspector.set_active(false)
	if _main_menu != null:
		_main_menu.set_launching(false)
		_main_menu.set_launch_status("", false)
		_main_menu.close_subpanels()
		_main_menu.visible = true


func _handle_key_script_menu_action(act: Dictionary) -> void:
	var op := str(act.get("op", ""))
	if op == "select_tab" and _main_menu != null:
		_main_menu.select_tab(str(act.get("tab", "campaign")))
	elif op == "select_scenario" and _main_menu != null:
		_main_menu.select_scenario(str(act.get("scenario", "campaign_m01")))
	elif op == "launch" and _main_menu != null:
		_main_menu.trigger_launch()
	elif op == "return_to_menu":
		_return_to_main_menu()
	elif op == "restart":
		_restart_current_sortie()


func _start_embedded_server(cfg: Dictionary) -> void:
	if OS.has_feature("mobile"):
		var m_msg := "Local Python server launch is desktop-only — connect to a remote ZeroTier PU server."
		_notify(m_msg, 3_500_000)
		if _main_menu != null:
			_main_menu.set_launching(false)
			_main_menu.set_launch_status(m_msg, true)
		return
	_stop_embedded_server()
	_last_launch_cfg = cfg.duplicate(true)
	var stamp := "%d_%d" % [Time.get_ticks_msec(), OS.get_process_id()]
	var rf := ProjectSettings.globalize_path("user://embedded_ready_%s.json" % stamp)
	var ef := ProjectSettings.globalize_path("user://embedded_err_%s.log" % stamp)
	for p in [rf, ef]:
		if FileAccess.file_exists(p):
			DirAccess.remove_absolute(p)
	_embedded_ready_path = rf
	_embedded_err_path = ef
	_embedded_launch_started_us = Time.get_ticks_usec()
	var repo_root := ProjectSettings.globalize_path("res://").trim_suffix("/").trim_suffix("\\").get_base_dir()
	var server_args := PackedStringArray([
		"--port", "0",
		"--wire-v3",
		"--scenario", str(cfg.get("scenario", "campaign_m01")),
		"--difficulty", str(cfg.get("difficulty", "spacer")),
		"--seed", str(int(cfg.get("seed", 330))),
		"--ready-file", rf,
		"--parent-pid", str(OS.get_process_id()),
	])
	var hull_s := str(cfg.get("hull", "")).strip_edges()
	if not hull_s.is_empty():
		server_args.push_back("--hull")
		server_args.push_back(hull_s)
	var loadout_s := str(cfg.get("loadout", "")).strip_edges()
	if not loadout_s.is_empty():
		server_args.push_back("--loadout")
		server_args.push_back(loadout_s)
	var attr_pack_s := str(cfg.get("attribute_pack", "")).strip_edges()
	if not attr_pack_s.is_empty() and attr_pack_s != "stock_canonical":
		server_args.push_back("--attribute-pack")
		server_args.push_back(attr_pack_s)
	if bool(cfg.get("crew", false)):
		server_args.push_back("--crew")
	var py_code := "import os, runpy, sys; os.chdir(sys.argv[1]); sys.path.insert(0, os.getcwd()); sys.stderr = open(sys.argv[2], 'w', encoding='utf-8', buffering=1); sys.argv = ['flight_lab.server'] + sys.argv[3:]; runpy.run_module('flight_lab.server', run_name='__main__')"
	var py_args := PackedStringArray(["-c", py_code, repo_root, ef])
	py_args.append_array(server_args)
	_embedded_server_pid = OS.create_process("python3", py_args)
	if _embedded_server_pid <= 0:
		var msg := "Failed to launch Python flight server process (is python3 in PATH?)"
		_notify(msg, 4_000_000)
		if _main_menu != null:
			_main_menu.set_launching(false)
			_main_menu.set_launch_status(msg, true)


func _poll_embedded_server() -> void:
	if _embedded_ready_path.is_empty():
		return
	if FileAccess.file_exists(_embedded_ready_path):
		var f := FileAccess.open(_embedded_ready_path, FileAccess.READ)
		if f == null:
			return
		var raw := f.get_as_text()
		f.close()
		if raw.strip_edges().is_empty():
			return
		var dec: Variant = JSON.parse_string(raw)
		DirAccess.remove_absolute(_embedded_ready_path)
		_embedded_ready_path = ""
		if dec is Dictionary and (dec as Dictionary).has("port"):
			var d: Dictionary = dec
			_station = "tactical" if str(_last_launch_cfg.get("scenario", "")) in ["tactical_lesson_01", "tactical_weapons_01"] else "helm"
			_seen_link = false
			_stale = false
			_buffer.clear()
			_displayed = {}
			if _main_menu != null:
				_main_menu.set_launching(false)
				_main_menu.set_launch_status("", false)
				_main_menu.visible = false
			if _pause_menu != null:
				_pause_menu.visible = false
			_link.connect_to(str(d.get("host", "127.0.0.1")), int(d["port"]))
			_layout_cic_panels()
		return
	var proc_dead := _embedded_server_pid > 0 and not OS.is_process_running(_embedded_server_pid)
	var timed_out := _embedded_launch_started_us > 0 and (Time.get_ticks_usec() - _embedded_launch_started_us) > 10_000_000
	if proc_dead or timed_out:
		var err_txt := "Timed out waiting for local flight server." if timed_out else "Embedded flight server exited unexpectedly."
		if not _embedded_err_path.is_empty() and FileAccess.file_exists(_embedded_err_path):
			var ef := FileAccess.open(_embedded_err_path, FileAccess.READ)
			if ef != null:
				var body := ef.get_as_text().strip_edges()
				ef.close()
				if not body.is_empty():
					var lines := body.split("\n")
					err_txt = "SERVER ERROR: " + str(lines[lines.size() - 1]).strip_edges()
		_stop_embedded_server()
		_notify(err_txt, 5_000_000)
		if _main_menu != null:
			_main_menu.set_launching(false)
			_main_menu.set_launch_status(err_txt, true)


func _stop_embedded_server() -> void:
	if _embedded_server_pid > 0:
		if OS.is_process_running(_embedded_server_pid):
			OS.kill(_embedded_server_pid)
		_embedded_server_pid = -1
	if not _embedded_ready_path.is_empty() and FileAccess.file_exists(_embedded_ready_path):
		DirAccess.remove_absolute(_embedded_ready_path)
	_embedded_ready_path = ""
	if not _embedded_err_path.is_empty() and FileAccess.file_exists(_embedded_err_path):
		DirAccess.remove_absolute(_embedded_err_path)
	_embedded_err_path = ""
	_embedded_launch_started_us = 0


func _set_selected_target(tid: String) -> void:
	_selected_target_id = tid
	if _view != null:
		_view.selected_target_id = tid
		if _view.instruments != null:
			_view.instruments.selected_target_id = tid
	if _ops != null:
		_ops.set_selected_target(tid)


func _available_targets() -> Array:
	var out: Array = []
	var tracks: Dictionary = _buffer.latest.get("tracks", {})
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if not tr.get("lost", false):
			out.push_back(str(tid))
	var bid := str(_buffer.latest.get("beacon_id", ""))
	if not bid.is_empty() and not (bid in out):
		out.push_back(bid)
	return out


func _active_target(fallback: String = "") -> String:
	var avail := _available_targets()
	if not _selected_target_id.is_empty() and (_selected_target_id in avail or avail.is_empty()):
		return _selected_target_id
	if _ops != null and not _ops._selected_target.is_empty():
		return _ops._selected_target
	if not fallback.is_empty() and (fallback in avail or avail.is_empty()):
		return fallback
	if not avail.is_empty():
		return str(avail[0])
	return fallback


func _is_pointer_over_ui(pos: Vector2) -> bool:
	if _mobile_mode and _mobile_hud != null and _mobile_hud.is_point_over_mobile_ui(pos):
		return true
	if get_viewport() != null and get_viewport().gui_get_hovered_control() != null:
		return true
	for ctrl in [
		_cic_dock, _cut_guard, _helm_nav, _helm_plot, _dock_scope, _orientation_pip,
		_shakedown_bar, _ops, _engineering, _command, _tactical, _comms, _lobby,
		_shipos, _calibration, _cic_holotable, _contextual_guide, _instrument_inspector,
		_pause_menu, _main_menu, _replay_theatre,
	]:
		if ctrl != null and (ctrl as Control).visible and (ctrl as Control).get_global_rect().has_point(pos):
			return true
	return false


func _dispatch_combat_action(act: Dictionary) -> bool:
	if not bool(act.get("handled", false)):
		return false
	var toast := str(act.get("toast", ""))
	if bool(act.get("denied", false)):
		if not toast.is_empty():
			_notify(toast, 1_400_000)
		return true
	var kind := str(act.get("kind", ""))
	if kind == "wire":
		if bool(act.get("auto_claim_ops", false)):
			_key_id += 1
			_send("claim", {"seat": "ops"}, _key_id)
		_key_id += 1
		_send(str(act.get("request", "")), act.get("demand", {}), _key_id)
	elif kind == "salvo_size":
		var cnt := int(act.get("salvo_count", _combat_hotkeys.salvo_count))
		if _ops != null:
			_ops.set_salvo_count(cnt)
	elif kind == "cut":
		_key_id += 1
		_suspend("HOTAS Hard Cut", _key_id)
	if not toast.is_empty():
		_notify(toast, 1_200_000)
	return true


func _cycle_pu_local_target(step: int = 1) -> String:
	var candidates: Array = []
	var bv_v: Variant = _pu_client.latest_raw_state.get("bridge_view") if _pu_client != null else null
	if bv_v is Dictionary:
		var bv: Dictionary = bv_v
		var loc_sts: Variant = bv.get("local_stations", [])
		if loc_sts is Array:
			for s_item in (loc_sts as Array):
				if s_item is Dictionary:
					var sid := str((s_item as Dictionary).get("station_id", ""))
					if not sid.is_empty() and not (sid in candidates):
						candidates.push_back(sid)
		var near_sh: Variant = bv.get("nearby_ships", [])
		if near_sh is Array:
			for sh_item in (near_sh as Array):
				if sh_item is Dictionary:
					var shid := str((sh_item as Dictionary).get("ship_id", ""))
					if not shid.is_empty() and not (shid in candidates):
						candidates.push_back(shid)
	if candidates.is_empty():
		return _selected_target_id
	var cur := str(_buffer.latest.get("selected_target_id", ""))
	if cur.is_empty():
		cur = _selected_target_id
	var cur_idx := candidates.find(cur)
	var idx := posmod((cur_idx if cur_idx >= 0 else -1) + step, candidates.size())
	var chosen := str(candidates[idx])
	_set_selected_target(chosen)
	if _pu_client != null:
		_pu_client.select_target(chosen)
	return chosen


func _cycle_target(step: int = 1) -> String:
	var avail := _available_targets()
	if avail.is_empty():
		return _selected_target_id
	var cur_idx := avail.find(_selected_target_id)
	var idx := posmod((cur_idx if cur_idx >= 0 else 0) + step, avail.size())
	_set_selected_target(str(avail[idx]))
	return _selected_target_id


func _step_cruise(delta_dir: int) -> void:
	var rates := [1, 4, 8]
	var cur := int(_buffer.latest.get("cruise_rate", 1))
	var idx := rates.find(cur)
	if idx < 0:
		idx = 0
	var next_idx := clampi(idx + delta_dir, 0, rates.size() - 1)
	if next_idx != idx:
		_send("cruise_skip", {"rate": rates[next_idx]}, _key_id)


func _cycle_ship() -> void:
	var fids: Array = _buffer.latest.get("fleet_ids", [])
	if fids.size() <= 1:
		return
	var cur := str(_buffer.latest.get("ship_id", ""))
	var idx := (fids.find(cur) + 1) % fids.size()
	_send("select_ship", {"ship_id": str(fids[idx])}, _key_id)


func _command_line() -> Dictionary:
	var result := {}
	var raw_args := OS.get_cmdline_user_args()
	var is_mobile_host := OS.has_feature("mobile")
	var known_keys := ["port", "host", "station", "ship", "token", "lobby", "trace", "fps", "device-profile", "key-script", "menu", "menu-tab", "replay", "palette", "pu-url", "pu-token", "pu-admin-token", "pu-ship", "pu-context", "mobile-ui", "uat"]
	var args := PackedStringArray()
	var idx := 0
	while idx < raw_args.size():
		var tok := raw_args[idx]
		if tok in ["--mobile-ui", "--uat"] and (idx + 1 >= raw_args.size() or raw_args[idx + 1].begins_with("--")):
			args.push_back(tok)
			args.push_back("1")
			idx += 1
		elif is_mobile_host and tok.begins_with("--") and not (tok.trim_prefix("--") in known_keys):
			idx += 1
			if idx < raw_args.size() and not raw_args[idx].begins_with("--"):
				idx += 1
		else:
			args.push_back(tok)
			idx += 1
	if args.size() % 2 != 0:
		if is_mobile_host:
			return result
		return {"error": "Expected option and value pairs after --"}
	for i in range(0, args.size(), 2):
		var key := args[i].trim_prefix("--")
		var value := args[i + 1]
		if key not in known_keys:
			if is_mobile_host:
				continue
			return {"error": "Unknown Helm option %s" % args[i]}
		if key == "port" and (not value.is_valid_int() or int(value) not in range(1, 65536)):
			return {"error": "Helm port must be between 1 and 65535"}
		if key == "fps" and (not value.is_valid_int() or int(value) <= 0):
			return {"error": "Helm FPS must be positive"}
		result[key] = value
	return result
