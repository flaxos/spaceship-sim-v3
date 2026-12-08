extends PanelContainer

const OpsMap3D = preload("res://ops_map_3d.gd")

signal seat_toggle_requested(seat: String, claim: bool)
signal ops_requested(action: String, params: Dictionary)

var _status_lbl: Label
var _sensor_lbl: Label
var _policy_lbl: Label
var _tracks_lbl: Label
var _map: Control
var _claim_btn: Button
var _held := false
var _selected_target := "corsair_01"


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(520, 290)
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
		var m: String = mode_name
		btn.pressed.connect(func() -> void: ops_requested.emit("sensor_mode", {"mode": m}))
		sen_row.add_child(btn)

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
	var zoom_btn := Button.new()
	zoom_btn.text = "MAP ZOOM"
	zoom_btn.pressed.connect(func() -> void: cycle_map_zoom())
	pol_row.add_child(zoom_btn)

	_tracks_lbl = Label.new()
	_tracks_lbl.text = "TRACKS: —"
	_tracks_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	vbox.add_child(_tracks_lbl)

	_map = OpsMap3D.new()
	vbox.add_child(_map)


func cycle_map_zoom() -> void:
	if _map != null:
		_map.cycle_zoom()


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
	var bore_s := "BORE —"
	if snapshot.get("boresight_err_deg") != null:
		bore_s = "BORE %.1f° (%s)" % [float(snapshot.get("boresight_err_deg", 0.0)), "LOCK" if snapshot.get("boresight_aligned", false) else "RCS ALIGN"]
	_policy_lbl.text = "POLICY: %s (%s) · RAIL(%d, %.0f°GMB) %s · PD %.1fMJ · CM %d · IR %.1fkW" % [
		str(snapshot.get("policy", "TRACK_ONLY")),
		str(snapshot.get("policy_status", "")),
		int(snapshot.get("railgun_ammo", 0)),
		float(snapshot.get("weapon_gimbal_deg", 0.0)),
		bore_s,
		float(snapshot.get("pd_capacitor_mj", 0.0)),
		int(snapshot.get("cm_ammo", 0)),
		float(snapshot.get("ir_signature_kw", 0.0)),
	]
	var tracks: Dictionary = snapshot.get("tracks", {})
	var lines := PackedStringArray()
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if tr.get("hostile", false):
			_selected_target = str(tid)
		var rng := "LOST" if tr.get("lost", false) or tr.get("range_m") == null else "%.0fm (±%.0fm)" % [float(tr.range_m), float(tr.get("uncertainty_m", 0.0))]
		var sub_tag := ""
		if tr.get("subsystems") is Dictionary:
			var subs: Dictionary = tr.subsystems
			sub_tag = " R:%s D:%s" % [subs.get("reactor", {}).get("status", "-").left(3), subs.get("drive_a", {}).get("status", "-").left(3)]
		lines.push_back("%s [%s] %s%s" % [tid, str(tr.get("lock_quality", "")), rng, sub_tag])
	_tracks_lbl.text = "TRACKS: " + ("  |  ".join(lines) if not lines.is_empty() else "NONE")
	if _map != null:
		_map.update_map(snapshot)
