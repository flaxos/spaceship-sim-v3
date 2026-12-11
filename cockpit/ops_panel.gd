extends PanelContainer

const OpsMap3D = preload("res://ops_map_3d.gd")
const SUBSYS_CYCLE := ["", "drive_a", "reactor", "pd_turret", "sensors", "radiators", "rcs_quad"]

signal seat_toggle_requested(seat: String, claim: bool)
signal ops_requested(action: String, params: Dictionary)
signal target_selected(target_id: String)
signal sector_action_requested(req_type: String, params: Dictionary)

var _status_lbl: Label
var _sensor_lbl: Label
var _policy_lbl: Label
var _tracks_lbl: Label
var _sector_lbl: Label
var _map: Control
var _claim_btn: Button
var _ping_btn: Button
var _sub_btn: Button
var _held := false
var _selected_target := ""
var _target_subsys := ""
var _known_targets: Array = []
var _known_berths: Array = []
var _known_contracts: Array = []
var _cur_berth := ""
var _cur_contract := ""
var _cur_cruise := 1
var _wingmen: Array = []
var _wingman_order := "MANUAL"


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(560, 340)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.028, 0.043, 0.078, 0.96)
	style.border_color = Color("fd826b")
	style.set_border_width_all(2)
	style.set_corner_radius_all(12)
	style.set_content_margin_all(12)
	add_theme_stylebox_override("panel", style)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 8)
	add_child(vbox)

	var top := HBoxContainer.new()
	vbox.add_child(top)
	_status_lbl = Label.new()
	_status_lbl.text = "OPS / TACTICAL // STANDBY  [F7 TO CLOSE]"
	_status_lbl.add_theme_color_override("font_color", Color("fd826b"))
	_status_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	top.add_child(_status_lbl)

	_claim_btn = Button.new()
	_claim_btn.text = "CLAIM OPS"
	_claim_btn.pressed.connect(func() -> void: seat_toggle_requested.emit("ops", not _held))
	top.add_child(_claim_btn)

	var sen_row := HBoxContainer.new()
	sen_row.add_theme_constant_override("separation", 6)
	vbox.add_child(sen_row)
	_sensor_lbl = Label.new()
	_sensor_lbl.text = "SENSORS: PASSIVE (100%)"
	_sensor_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	sen_row.add_child(_sensor_lbl)
	for mode_name in ["PASSIVE", "ACTIVE"]:
		var btn := Button.new()
		btn.text = mode_name
		btn.focus_mode = Control.FOCUS_NONE
		var m: String = mode_name
		btn.pressed.connect(func() -> void: ops_requested.emit("sensor_mode", {"mode": m}))
		sen_row.add_child(btn)
	_ping_btn = Button.new()
	_ping_btn.text = "LIDAR PING"
	_ping_btn.focus_mode = Control.FOCUS_NONE
	_ping_btn.add_theme_color_override("font_color", Color("7ce8ff"))
	_ping_btn.pressed.connect(func() -> void: ops_requested.emit("sensor_ping", {}))
	sen_row.add_child(_ping_btn)
	_sub_btn = Button.new()
	_sub_btn.text = "SUB: AUTO"
	_sub_btn.focus_mode = Control.FOCUS_NONE
	_sub_btn.add_theme_color_override("font_color", Color("ffb275"))
	_sub_btn.pressed.connect(func() -> void: _cycle_target_subsys())
	sen_row.add_child(_sub_btn)

	_policy_lbl = Label.new()
	_policy_lbl.text = "POLICY: TRACK_ONLY"
	_policy_lbl.add_theme_color_override("font_color", Color("ffb275"))
	vbox.add_child(_policy_lbl)

	var pol_row := HBoxContainer.new()
	pol_row.add_theme_constant_override("separation", 6)
	vbox.add_child(pol_row)
	for pair in [
		["SILENT", "SILENT_COAST"],
		["TRACK", "TRACK_ONLY"],
		["EVADE", "EVADE_INCOMING"],
		["DEFEND PD", "DEFEND_POINT"],
		["ENGAGE", "ENGAGE_AUTHORIZED"],
	]:
		var btn := Button.new()
		btn.text = pair[0]
		var pname: String = pair[1]
		btn.pressed.connect(func() -> void:
			var params := {"policy": pname}
			if pname == "ENGAGE_AUTHORIZED":
				params["target_id"] = _selected_target
			ops_requested.emit("set_policy", params)
		)
		pol_row.add_child(btn)
	var cm_btn := Button.new()
	cm_btn.text = "LAUNCH CM"
	cm_btn.pressed.connect(func() -> void: ops_requested.emit("launch_countermeasure", {}))
	pol_row.add_child(cm_btn)
	var fire_btn := Button.new()
	fire_btn.text = "FIRE RAIL"
	fire_btn.pressed.connect(func() -> void: ops_requested.emit("fire_forward", {}))
	pol_row.add_child(fire_btn)
	var torp_btn := Button.new()
	torp_btn.text = "FIRE TORP"
	torp_btn.pressed.connect(func() -> void:
		var p := {}
		if not _selected_target.is_empty():
			p["target_id"] = _selected_target
		ops_requested.emit("launch_torpedo", p)
	)
	pol_row.add_child(torp_btn)
	var zoom_btn := Button.new()
	zoom_btn.text = "MAP ZOOM"
	zoom_btn.pressed.connect(func() -> void: cycle_map_zoom())
	pol_row.add_child(zoom_btn)

	_tracks_lbl = Label.new()
	_tracks_lbl.text = "TRACKS: —"
	_tracks_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	vbox.add_child(_tracks_lbl)

	_sector_lbl = Label.new()
	_sector_lbl.text = "TGT: —  |  CRUISE: 1x"
	_sector_lbl.add_theme_color_override("font_color", Color("ffb275"))
	vbox.add_child(_sector_lbl)

	var sec_row := HBoxContainer.new()
	sec_row.add_theme_constant_override("separation", 6)
	vbox.add_child(sec_row)
	var tgt_btn := Button.new()
	tgt_btn.text = "CYCLE TGT"
	tgt_btn.pressed.connect(func() -> void: cycle_target())
	sec_row.add_child(tgt_btn)
	var bth_btn := Button.new()
	bth_btn.text = "BERTH >"
	bth_btn.pressed.connect(func() -> void:
		if not _known_berths.is_empty():
			var bidx := (_known_berths.find(_cur_berth) + 1) % _known_berths.size()
			sector_action_requested.emit("select_berth", {"berth_id": _known_berths[bidx]})
	)
	sec_row.add_child(bth_btn)
	var con_btn := Button.new()
	con_btn.text = "CONTRACT"
	con_btn.pressed.connect(func() -> void:
		if not _known_contracts.is_empty():
			var cidx := (_known_contracts.find(_cur_contract) + 1) % _known_contracts.size()
			sector_action_requested.emit("contract", {"contract_id": _known_contracts[cidx]})
	)
	sec_row.add_child(con_btn)
	for rate_val in [1, 4, 8]:
		var cr_btn := Button.new()
		cr_btn.text = "%dx" % rate_val
		var rv: int = rate_val
		cr_btn.pressed.connect(func() -> void: sector_action_requested.emit("cruise_skip", {"rate": rv}))
		sec_row.add_child(cr_btn)
	var save_btn := Button.new()
	save_btn.text = "SAVE"
	save_btn.pressed.connect(func() -> void: sector_action_requested.emit("sector_save", {}))
	sec_row.add_child(save_btn)

	var wng_esc_btn := Button.new()
	wng_esc_btn.text = "WNG ESC"
	wng_esc_btn.pressed.connect(func() -> void:
		if not _wingmen.is_empty():
			ops_requested.emit("fleet_order", {"ship_id": _wingmen[0], "order": "ESCORT"})
	)
	sec_row.add_child(wng_esc_btn)

	var wng_man_btn := Button.new()
	wng_man_btn.text = "WNG MAN"
	wng_man_btn.pressed.connect(func() -> void:
		if not _wingmen.is_empty():
			ops_requested.emit("fleet_order", {"ship_id": _wingmen[0], "order": "MANUAL"})
	)
	sec_row.add_child(wng_man_btn)

	_map = OpsMap3D.new()
	vbox.add_child(_map)


func set_selected_target(tid: String) -> void:
	_selected_target = tid


func cycle_target() -> String:
	if _known_targets.is_empty():
		return _selected_target
	var idx := (_known_targets.find(_selected_target) + 1) % _known_targets.size()
	_selected_target = str(_known_targets[idx])
	target_selected.emit(_selected_target)
	return _selected_target


func cycle_map_zoom() -> void:
	if _map != null:
		_map.cycle_zoom()


func _cycle_target_subsys() -> void:
	var idx := (SUBSYS_CYCLE.find(_target_subsys) + 1) % SUBSYS_CYCLE.size()
	_target_subsys = str(SUBSYS_CYCLE[idx])
	ops_requested.emit("target_subsystem", {"subsystem": "auto" if _target_subsys.is_empty() else _target_subsys})


func update_state(snapshot: Dictionary) -> void:
	if snapshot.is_empty() or snapshot.get("v", 1) < 2:
		return
	var held_seats: Array = snapshot.get("held_seats", [])
	_held = "ops" in held_seats
	var owners: Dictionary = snapshot.get("seat_owners", {})
	var ops_owner: Variant = owners.get("ops")
	_claim_btn.text = "RELEASE OPS" if _held else "CLAIM OPS"
	_status_lbl.text = "OPS // %s" % ("HELD BY YOU" if _held else "OCCUPIED" if ops_owner != null else "OPEN")
	_sensor_lbl.text = "SENSORS: %s (HLTH %.0f%%  BUS %.2f MW)" % [
		str(snapshot.get("sensor_mode", "PASSIVE")),
		float(snapshot.get("sensor_health", 1.0)) * 100.0,
		float(snapshot.get("bus_sensors_mw", 0.0)),
	]
	if _ping_btn != null:
		var pt := int(snapshot.get("sensor_ping_ticks", 0))
		var cd := int(snapshot.get("sensor_ping_cooldown_ticks", 0))
		_ping_btn.text = "PING SWEEP" if pt > 0 else ("PING %ds" % int(ceili(float(cd) / 60.0)) if cd > 0 else "LIDAR PING")
	if snapshot.has("target_subsystem"):
		var ts: Variant = snapshot.get("target_subsystem")
		_target_subsys = str(ts) if ts != null else ""
	if _sub_btn != null:
		_sub_btn.text = "SUB: %s" % (_target_subsys.to_upper() if not _target_subsys.is_empty() else "AUTO")
	var bore_s := "BORE —"
	if snapshot.get("boresight_err_deg") != null:
		bore_s = "BORE %.1f° (%s)" % [float(snapshot.get("boresight_err_deg", 0.0)), "LOCK" if snapshot.get("boresight_aligned", false) else "RCS ALIGN"]
	_policy_lbl.text = "POLICY: %s (%s) · RAIL(%d, %.0f°GMB) %s · TRP %d · PD %.1fMJ · CM %d · IR %.1fkW" % [
		str(snapshot.get("policy", "TRACK_ONLY")),
		str(snapshot.get("policy_status", "")),
		int(snapshot.get("railgun_ammo", 0)),
		float(snapshot.get("weapon_gimbal_deg", 0.0)),
		bore_s,
		int(snapshot.get("torpedo_ammo", 0)),
		float(snapshot.get("pd_capacitor_mj", 0.0)),
		int(snapshot.get("cm_ammo", 0)),
		float(snapshot.get("ir_signature_kw", 0.0)),
	]
	var tracks: Dictionary = snapshot.get("tracks", {})
	var lines := PackedStringArray()
	var targets: Array = []
	var berths: Array = []
	var first_hostile := ""
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		var s_tid := str(tid)
		if not tr.get("lost", false):
			targets.push_back(s_tid)
			if tr.get("hostile", false) and first_hostile.is_empty():
				first_hostile = s_tid
		if str(tr.get("kind", "")) == "berth":
			berths.push_back(s_tid)
		var is_occ := bool(tr.get("occluded", false))
		var is_brg := bool(tr.get("bearing_only", false)) and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3
		var qual_s := "OCCLUDED" if is_occ else ("BRG" if is_brg else str(tr.get("lock_quality", "")))
		var rng := "OCC" if is_occ else ""
		if is_brg:
			var bu: Array = tr.bearing_unit
			var bdeg := int(round(fposmod(rad_to_deg(atan2(-float(bu[1]), float(bu[0]))), 360.0))) % 360
			rng = "%03d° (%s)" % [bdeg, str(tr.get("emission_band", "IR"))]
		elif not is_occ:
			rng = "LOST" if tr.get("lost", false) or tr.get("range_m") == null else "%.0fm (±%.0fm)" % [float(tr.range_m), float(tr.get("uncertainty_m", 0.0))]
		var sub_tag := ""
		if tr.get("subsystems") is Dictionary:
			var subs: Dictionary = tr.subsystems
			sub_tag = " R:%s D:%s" % [subs.get("reactor", {}).get("status", "-").left(3), subs.get("drive_a", {}).get("status", "-").left(3)]
		lines.push_back("%s%s [%s] %s%s" % ["*" if s_tid == _selected_target else "", tid, qual_s, rng, sub_tag])
	_known_targets = targets
	_known_berths = berths
	if (_selected_target.is_empty() or not (_selected_target in _known_targets)) and not _known_targets.is_empty():
		_selected_target = first_hostile if not first_hostile.is_empty() else str(_known_targets[0])
	_known_contracts.clear()
	var cons: Variant = snapshot.get("contracts")
	if cons is Dictionary:
		for cid in cons:
			_known_contracts.push_back(str(cid))
	elif cons is Array:
		for item in cons:
			if item is Dictionary and item.has("id"):
				_known_contracts.push_back(str(item.id))
	_cur_berth = str(snapshot.get("berth_id", "")) if snapshot.get("berth_id") != null else ""
	_cur_contract = str(snapshot.get("active_contract_id", "")) if snapshot.get("active_contract_id") != null else ""
	_cur_cruise = int(snapshot.get("cruise_rate", 1))
	_wingmen.clear()
	var my_id := str(snapshot.get("ship_id", ""))
	var fids: Variant = snapshot.get("fleet_ids")
	if fids is Array:
		for fid in fids:
			var sfid := str(fid)
			if sfid != my_id:
				var ftr: Dictionary = tracks.get(sfid, {})
				if not bool(ftr.get("hostile", false)):
					_wingmen.push_back(sfid)
	_wingman_order = str(snapshot.get("fleet_order", "MANUAL"))
	if _sector_lbl != null:
		var wng_tag := "  |  WNG: %s" % _wingmen[0].to_upper() if not _wingmen.is_empty() else ""
		_sector_lbl.text = "TGT: %s  |  BERTH: %s  |  CON: %s  |  CRUISE %dx%s" % [
			_selected_target if not _selected_target.is_empty() else "—",
			_cur_berth if not _cur_berth.is_empty() else "—",
			_cur_contract if not _cur_contract.is_empty() else "—",
			_cur_cruise,
			wng_tag,
		]
	_tracks_lbl.text = "TRACKS: " + ("  |  ".join(lines) if not lines.is_empty() else "NONE")
	if _map != null:
		_map.update_map(snapshot, _selected_target)
