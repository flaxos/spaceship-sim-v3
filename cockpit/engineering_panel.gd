extends PanelContainer

const EngMeters = preload("res://eng_meters.gd")

signal seat_toggle_requested(seat: String, claim: bool)
signal engineering_requested(action: String, params: Dictionary)
signal standby_requested(policy: String)
signal service_requested(action: String)

var _status_lbl: Label
var _helm_lbl: Label
var _reactor_lbl: Label
var _temp_lbl: Label
var _banks_lbl: Label
var _standby_lbl: Label
var _dock_svc_lbl: Label
var _patch_lbl: Label
var _claim_btn: Button
var _overdrive_btn: Button
var _meters: Control
var _sub_btns: Dictionary = {}
var _sby_btns: Dictionary = {}
var _reactor_cap := 1.0
var _held := false
var _overdrive := false


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(700, 424)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.028, 0.043, 0.078, 0.96)
	style.border_color = Color("8de4dd")
	style.set_border_width_all(2)
	style.set_corner_radius_all(12)
	style.set_content_margin_all(8)
	add_theme_stylebox_override("panel", style)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 5)
	add_child(vbox)

	# Top bar
	var top := HBoxContainer.new()
	top.add_theme_constant_override("separation", 6)
	vbox.add_child(top)
	_status_lbl = Label.new()
	_status_lbl.text = "ENGINEERING CIC // STANDBY [F6]"
	_status_lbl.add_theme_font_size_override("font_size", 11)
	_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_status_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_status_lbl.clip_text = true
	top.add_child(_status_lbl)
	_claim_btn = _btn("CLAIM ENG", Color("f2ecdf"))
	_claim_btn.pressed.connect(func() -> void: seat_toggle_requested.emit("engineering", not _held))
	top.add_child(_claim_btn)

	# Two-column Rocinante Engineering CIC body
	var cols := HBoxContainer.new()
	cols.add_theme_constant_override("separation", 8)
	cols.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_child(cols)

	# Left column: Visual Gauges + Reactor/Thermal/Bus/Breaker controls
	var left_col := VBoxContainer.new()
	left_col.custom_minimum_size = Vector2(332, 0)
	left_col.add_theme_constant_override("separation", 4)
	cols.add_child(left_col)

	_meters = EngMeters.new()
	left_col.add_child(_meters)

	var reactor_row := HBoxContainer.new()
	reactor_row.add_theme_constant_override("separation", 3)
	left_col.add_child(reactor_row)
	_reactor_lbl = Label.new()
	_reactor_lbl.text = "REACTOR 100%"
	_reactor_lbl.add_theme_font_size_override("font_size", 10)
	_reactor_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_reactor_lbl.clip_text = true
	reactor_row.add_child(_reactor_lbl)
	for pair in [["-10%", -0.1], ["+10%", 0.1], ["100%", 1.0]]:
		var btn := _btn(pair[0], Color("8de4dd"))
		var delta: float = pair[1]
		btn.pressed.connect(func() -> void:
			var target := 1.0 if delta == 1.0 else clampf(_reactor_cap + delta, 0.0, 1.0)
			engineering_requested.emit("reactor_cap", {"fraction": snappedf(target, 0.05)})
		)
		reactor_row.add_child(btn)
	_overdrive_btn = _btn("OVR OFF", Color("ffb275"))
	_overdrive_btn.pressed.connect(func() -> void: engineering_requested.emit("overdrive", {"enabled": not _overdrive}))
	reactor_row.add_child(_overdrive_btn)

	_temp_lbl = Label.new()
	_temp_lbl.text = "TEMP 300 K · BALANCED"
	_temp_lbl.add_theme_font_size_override("font_size", 10)
	_temp_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_temp_lbl.clip_text = true
	left_col.add_child(_temp_lbl)

	var cool_row := HBoxContainer.new()
	cool_row.add_theme_constant_override("separation", 3)
	left_col.add_child(cool_row)
	for mode_pair in [["BAL", "BALANCED"], ["DRV+", "DRIVE_PRIORITY"], ["PURGE", "COOL_PURGE"]]:
		var btn := _btn(mode_pair[0], Color("7ce8ff"))
		btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var mode: String = mode_pair[1]
		btn.pressed.connect(func() -> void: engineering_requested.emit("radiator_mode", {"mode": mode}))
		cool_row.add_child(btn)
	for dep_pair in [["RAD EXT", true], ["RAD RET", false]]:
		var rbtn := _btn(dep_pair[0], Color("ffb275"))
		var dep: bool = dep_pair[1]
		rbtn.pressed.connect(func() -> void: engineering_requested.emit("radiator_deploy", {"deployed": dep}))
		cool_row.add_child(rbtn)

	var bus_row := HBoxContainer.new()
	bus_row.add_theme_constant_override("separation", 3)
	left_col.add_child(bus_row)
	var bus_lbl := Label.new()
	bus_lbl.text = "BUS:"
	bus_lbl.add_theme_font_size_override("font_size", 10)
	bus_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	bus_row.add_child(bus_lbl)
	for preset in [
		["DRIVE+", {"drive": 0.72, "rcs": 0.12, "coolant": 0.12, "sensors": 0.04, "pd": 0.0}],
		["COOL+", {"drive": 0.50, "rcs": 0.12, "coolant": 0.34, "sensors": 0.04, "pd": 0.0}],
		["COMBAT", {"drive": 0.50, "rcs": 0.14, "coolant": 0.14, "sensors": 0.10, "pd": 0.12}],
	]:
		var bbtn := _btn(preset[0], Color("8de4dd"))
		bbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var split: Dictionary = preset[1]
		bbtn.pressed.connect(func() -> void: engineering_requested.emit("bus_split", split))
		bus_row.add_child(bbtn)

	var brk_row := HBoxContainer.new()
	brk_row.add_theme_constant_override("separation", 3)
	left_col.add_child(brk_row)
	for act_pair in [
		["ISO A", "a", "isolate"], ["RST A", "a", "restore"],
		["ISO B", "b", "isolate"], ["RST B", "b", "restore"],
	]:
		var abtn := _btn(act_pair[0], Color("ffb275"))
		var bid: String = act_pair[1]
		var bstate: String = act_pair[2]
		abtn.pressed.connect(func() -> void: engineering_requested.emit("bank_state", {"bank": bid, "state": bstate}))
		brk_row.add_child(abtn)
	for brk in [
		["RST DRV", "drive", "reset"],
		["TRP HUD", "hud", "trip"],
		["RST HUD", "hud", "reset"],
	]:
		var rbb := _btn(brk[0], Color("fd826b") if brk[2] == "trip" else Color("62f5a8"))
		var tgt: String = brk[1]
		var st: String = brk[2]
		rbb.pressed.connect(func() -> void: engineering_requested.emit("breaker", {"target": tgt, "state": st}))
		brk_row.add_child(rbb)

	# Right column: Helm Demand + Interactive Hull Schematic + Standby + Berth Services
	var right_col := VBoxContainer.new()
	right_col.custom_minimum_size = Vector2(340, 0)
	right_col.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_col.size_flags_vertical = Control.SIZE_EXPAND_FILL
	right_col.add_theme_constant_override("separation", 4)
	cols.add_child(right_col)

	_helm_lbl = Label.new()
	_helm_lbl.text = "HELM: —"
	_helm_lbl.add_theme_font_size_override("font_size", 10)
	_helm_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	_helm_lbl.clip_text = true
	right_col.add_child(_helm_lbl)

	_banks_lbl = Label.new()
	_banks_lbl.text = "BANK A: NOMINAL  |  BANK B: NOMINAL"
	_banks_lbl.add_theme_font_size_override("font_size", 10)
	_banks_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_banks_lbl.clip_text = true
	right_col.add_child(_banks_lbl)

	var schem_hdr := Label.new()
	schem_hdr.text = "HULL SUBSYSTEM SCHEMATIC (CLICK NODE TO PATCH)"
	schem_hdr.add_theme_font_size_override("font_size", 10)
	schem_hdr.add_theme_color_override("font_color", Color("8de4dd"))
	right_col.add_child(schem_hdr)

	var schem_box := VBoxContainer.new()
	schem_box.add_theme_constant_override("separation", 4)
	right_col.add_child(schem_box)
	for tier in [
		[["SN", "sensors", "SENSORS"], ["CS", "rcs_quad", "RCS"]],
		[["PD", "pd_turret", "PD TUR"], ["RC", "reactor", "REACTOR"], ["RD", "radiators", "RAD"]],
		[["DA", "drive_a", "DRIVE A"], ["DB", "drive_b", "DRIVE B"]],
	]:
		var trow := HBoxContainer.new()
		trow.add_theme_constant_override("separation", 4)
		schem_box.add_child(trow)
		for node in tier:
			var nbtn := _btn("%s 100%%" % node[2], Color("8de4dd"))
			nbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
			nbtn.custom_minimum_size = Vector2(0, 28)
			var skey: String = node[1]
			nbtn.set_meta("title", node[2])
			nbtn.set_meta("code", node[0])
			nbtn.pressed.connect(func() -> void: engineering_requested.emit("field_patch", {"target": skey}))
			trow.add_child(nbtn)
			_sub_btns[skey] = nbtn

	_standby_lbl = Label.new()
	_standby_lbl.text = "STANDBY: MANUAL"
	_standby_lbl.add_theme_font_size_override("font_size", 10)
	_standby_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_standby_lbl.clip_text = true
	right_col.add_child(_standby_lbl)

	var sby_row := HBoxContainer.new()
	sby_row.add_theme_constant_override("separation", 3)
	right_col.add_child(sby_row)
	for sp in [
		["MAN", "MANUAL"],
		["THERM", "THERMAL_SAFE"],
		["COMBAT", "COMBAT_POWER"],
		["SOAK", "SILENT_SOAK"],
		["LIMP", "SAFE_LIMP"],
	]:
		var sbtn := _btn(sp[0], Color("f2ecdf"))
		sbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var pol_id: String = sp[1]
		sbtn.pressed.connect(func() -> void: standby_requested.emit(pol_id))
		sby_row.add_child(sbtn)
		_sby_btns[pol_id] = sbtn

	_dock_svc_lbl = Label.new()
	_dock_svc_lbl.text = "BERTH SERVICES: FREE"
	_dock_svc_lbl.add_theme_font_size_override("font_size", 10)
	_dock_svc_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	_dock_svc_lbl.clip_text = true
	right_col.add_child(_dock_svc_lbl)

	var svc_row := HBoxContainer.new()
	svc_row.add_theme_constant_override("separation", 4)
	right_col.add_child(svc_row)
	for svc_pair in [["REFUEL", "refuel"], ["COOLANT", "coolant"], ["REPAIR", "repair"], ["REARM", "rearm"]]:
		var svbtn := _btn(svc_pair[0], Color("62f5a8"))
		svbtn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		var svc_act: String = svc_pair[1]
		svbtn.pressed.connect(func() -> void: service_requested.emit(svc_act))
		svc_row.add_child(svbtn)

	_patch_lbl = Label.new()
	_patch_lbl.text = "FIELD PATCH: READY (CAP 75%)"
	_patch_lbl.add_theme_font_size_override("font_size", 10)
	_patch_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	_patch_lbl.clip_text = true
	right_col.add_child(_patch_lbl)


func _btn(caption: String, col: Color = Color("f2ecdf")) -> Button:
	var b := Button.new()
	b.text = caption
	b.focus_mode = Control.FOCUS_NONE
	b.add_theme_font_size_override("font_size", 10)
	b.add_theme_color_override("font_color", col)
	return b


func update_state(snapshot: Dictionary) -> void:
	if snapshot.is_empty() or snapshot.get("v", 1) < 2:
		return
	if _meters != null:
		_meters.update_meters(snapshot)
	var held_seats: Array = snapshot.get("held_seats", [])
	_held = "engineering" in held_seats
	var owners: Dictionary = snapshot.get("seat_owners", {})
	var eng_owner: Variant = owners.get("engineering")
	_claim_btn.text = "RELEASE ENG" if _held else "CLAIM ENG"
	_status_lbl.text = "ENGINEERING CIC // %s" % ("HELD BY YOU" if _held else "OCCUPIED" if eng_owner != null else "OPEN [F6]")
	_helm_lbl.text = "HELM REQ %.0f%%  AVAIL %.0f%%  DELIV %.0f%%  RNG %.1fm  %s" % [
		snapshot.get("requested", 0.0) * 100.0,
		snapshot.get("available", 0.0) * 100.0,
		snapshot.get("delivered", 0.0) * 100.0,
		snapshot.get("range_m", 0.0),
		str(snapshot.get("dock_state", "FREE")),
	]
	_reactor_cap = float(snapshot.get("reactor_cap", 1.0))
	_reactor_lbl.text = "REACTOR %.0f%% (%.1fMW)" % [
		_reactor_cap * 100.0,
		snapshot.get("reactor_mw", 10.0),
	]
	var rad_tag := "EXT" if snapshot.get("radiator_deployed", true) else "RET %.0fK" % float(snapshot.get("heatsink_temp_k", 295.0))
	_temp_lbl.text = "TEMP %.0f K (LIM %.0f%%) · %s · %s · IR %.1fkW" % [
		snapshot.get("drive_temp_k", 300.0),
		snapshot.get("thermal_limit", 1.0) * 100.0,
		str(snapshot.get("radiator_mode", "BALANCED")),
		rad_tag,
		float(snapshot.get("ir_signature_kw", 0.0)),
	]
	var banks: Dictionary = snapshot.get("banks", {})
	var ba: String = banks.get("a", {}).get("status", "NOMINAL")
	var bb: String = banks.get("b", {}).get("status", "NOMINAL")
	_banks_lbl.text = "BANK A: %s  |  BANK B: %s  |  HUD: %s" % [
		ba, bb, "ONLINE" if snapshot.get("hud_bus_online", true) else "TRIPPED"
	]
	_overdrive = bool(snapshot.get("overdrive", false))
	_overdrive_btn.text = "OVERDRIVE: ON" if _overdrive else "OVERDRIVE: OFF"
	_overdrive_btn.add_theme_color_override("font_color", Color("fd826b") if _overdrive else Color("ffb275"))

	var cur_pol := str(snapshot.get("eng_policy", "MANUAL"))
	if _standby_lbl != null:
		_standby_lbl.text = "STANDBY: %s (%s)" % [
			cur_pol,
			str(snapshot.get("eng_policy_note", "")),
		]
	for pol_id in _sby_btns:
		var sb: Button = _sby_btns[pol_id]
		sb.add_theme_color_override("font_color", Color("62f5a8") if pol_id == cur_pol else Color("f2ecdf"))

	if _dock_svc_lbl != null:
		var dst := str(snapshot.get("dock_state", "FREE"))
		var svc_v: Variant = snapshot.get("active_service")
		if svc_v is Dictionary:
			_dock_svc_lbl.text = "BERTH SERVICE: %s (%dt REMAINING)" % [str(svc_v.get("kind", "")).to_upper(), int(svc_v.get("ticks_left", 0))]
		elif dst == "HARD_LATCH":
			_dock_svc_lbl.text = "BERTH SERVICES READY AT %s:" % str(snapshot.get("berth_id", "BERTH")).to_upper()
		else:
			_dock_svc_lbl.text = "BERTH SERVICES (%s · LATCH TO SERVICE):" % dst

	var patch_v: Variant = snapshot.get("active_patch")
	var patching_tgt := str(patch_v.get("target", "")) if patch_v is Dictionary else ""
	var subs_v: Variant = snapshot.get("subsystems")
	for skey in _sub_btns:
		var nbtn: Button = _sub_btns[skey]
		var title := str(nbtn.get_meta("title", skey))
		var hlth := 1.0
		var st := "NOMINAL"
		if subs_v is Dictionary and subs_v.has(skey):
			var sd: Dictionary = subs_v[skey]
			hlth = float(sd.get("health", 1.0))
			st = str(sd.get("status", "NOMINAL"))
		var tag := "PATCH" if patching_tgt == skey else ("DST" if st == "DESTROYED" else ("OFF" if st == "OFFLINE" else ("DEG" if st == "DEGRADED" else "OK")))
		nbtn.text = "%s %.0f%% %s" % [title, hlth * 100.0, tag]
		var col := Color("7ce8ff") if patching_tgt == skey else (Color("fd826b") if st in ["OFFLINE", "DESTROYED"] else (Color("ffb275") if st == "DEGRADED" else Color("8de4dd")))
		nbtn.add_theme_color_override("font_color", col)

	if _patch_lbl != null:
		if patch_v is Dictionary:
			_patch_lbl.text = "FIELD PATCH: %s (%dt REMAINING)" % [str(patch_v.get("target", "")).to_upper(), int(patch_v.get("ticks_left", 0))]
			_patch_lbl.add_theme_color_override("font_color", Color("ffb275"))
		else:
			var dmg_list := PackedStringArray()
			if subs_v is Dictionary:
				for sk in subs_v:
					var sdict: Dictionary = subs_v[sk]
					var st2 := str(sdict.get("status", "NOMINAL"))
					if st2 in ["DEGRADED", "OFFLINE"] or (st2 == "NOMINAL" and float(sdict.get("health", 1.0)) < 0.749):
						dmg_list.push_back(str(sk).to_upper())
			if not dmg_list.is_empty():
				_patch_lbl.text = "FIELD PATCH READY (%s · CAP 75%%)" % ", ".join(dmg_list)
				_patch_lbl.add_theme_color_override("font_color", Color("8de4dd"))
			else:
				_patch_lbl.text = "FIELD PATCH: NOMINAL (DESTROYED REQUIRES DOCK)"
				_patch_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
