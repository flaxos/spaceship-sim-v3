extends PanelContainer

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
var _reactor_cap := 1.0
var _held := false
var _overdrive := false


func _ready() -> void:
	visible = false
	custom_minimum_size = Vector2(540, 360)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.028, 0.043, 0.078, 0.96)
	style.border_color = Color("8de4dd")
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
	_status_lbl.text = "ENGINEERING STATION // STANDBY"
	_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_status_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	top.add_child(_status_lbl)

	_claim_btn = Button.new()
	_claim_btn.text = "CLAIM ENG"
	_claim_btn.pressed.connect(func() -> void: seat_toggle_requested.emit("engineering", not _held))
	top.add_child(_claim_btn)

	_helm_lbl = Label.new()
	_helm_lbl.text = "HELM: —"
	_helm_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	vbox.add_child(_helm_lbl)

	var reactor_row := HBoxContainer.new()
	reactor_row.add_theme_constant_override("separation", 6)
	vbox.add_child(reactor_row)
	_reactor_lbl = Label.new()
	_reactor_lbl.text = "REACTOR 100%"
	_reactor_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	reactor_row.add_child(_reactor_lbl)
	for pair in [["-10%", -0.1], ["+10%", 0.1], ["100%", 1.0]]:
		var btn := Button.new()
		btn.text = pair[0]
		var delta: float = pair[1]
		btn.pressed.connect(func() -> void:
			var target := 1.0 if delta == 1.0 else clampf(_reactor_cap + delta, 0.0, 1.0)
			engineering_requested.emit("reactor_cap", {"fraction": snappedf(target, 0.05)})
		)
		reactor_row.add_child(btn)

	var cool_row := HBoxContainer.new()
	cool_row.add_theme_constant_override("separation", 6)
	vbox.add_child(cool_row)
	_temp_lbl = Label.new()
	_temp_lbl.text = "TEMP 300 K · BALANCED"
	_temp_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	cool_row.add_child(_temp_lbl)
	for mode_pair in [["BALANCED", "BALANCED"], ["DRIVE PRI", "DRIVE_PRIORITY"], ["PURGE", "COOL_PURGE"]]:
		var btn := Button.new()
		btn.text = mode_pair[0]
		var mode: String = mode_pair[1]
		btn.pressed.connect(func() -> void: engineering_requested.emit("radiator_mode", {"mode": mode}))
		cool_row.add_child(btn)
	for dep_pair in [["RAD EXT", true], ["RAD RET", false]]:
		var rbtn := Button.new()
		rbtn.text = dep_pair[0]
		var dep: bool = dep_pair[1]
		rbtn.pressed.connect(func() -> void: engineering_requested.emit("radiator_deploy", {"deployed": dep}))
		cool_row.add_child(rbtn)

	var bus_row := HBoxContainer.new()
	bus_row.add_theme_constant_override("separation", 6)
	vbox.add_child(bus_row)
	var bus_lbl := Label.new()
	bus_lbl.text = "BUS SPLIT:"
	bus_row.add_child(bus_lbl)
	for preset in [
		["DRIVE+", {"drive": 0.72, "rcs": 0.12, "coolant": 0.12, "sensors": 0.04, "pd": 0.0}],
		["COOL+", {"drive": 0.50, "rcs": 0.12, "coolant": 0.34, "sensors": 0.04, "pd": 0.0}],
		["COMBAT", {"drive": 0.50, "rcs": 0.14, "coolant": 0.14, "sensors": 0.10, "pd": 0.12}],
	]:
		var btn := Button.new()
		btn.text = preset[0]
		var split: Dictionary = preset[1]
		btn.pressed.connect(func() -> void: engineering_requested.emit("bus_split", split))
		bus_row.add_child(btn)

	_banks_lbl = Label.new()
	_banks_lbl.text = "BANK A: NOMINAL  |  BANK B: NOMINAL"
	_banks_lbl.add_theme_color_override("font_color", Color("ffb275"))
	vbox.add_child(_banks_lbl)

	var bank_row := HBoxContainer.new()
	bank_row.add_theme_constant_override("separation", 6)
	vbox.add_child(bank_row)
	for act_pair in [
		["ISO A", "a", "isolate"], ["RST A", "a", "restore"],
		["ISO B", "b", "isolate"], ["RST B", "b", "restore"],
	]:
		var btn := Button.new()
		btn.text = act_pair[0]
		var bid: String = act_pair[1]
		var bstate: String = act_pair[2]
		btn.pressed.connect(func() -> void: engineering_requested.emit("bank_state", {"bank": bid, "state": bstate}))
		bank_row.add_child(btn)

	var brk_row := HBoxContainer.new()
	brk_row.add_theme_constant_override("separation", 6)
	vbox.add_child(brk_row)
	_overdrive_btn = Button.new()
	_overdrive_btn.text = "OVERDRIVE: OFF"
	_overdrive_btn.pressed.connect(func() -> void: engineering_requested.emit("overdrive", {"enabled": not _overdrive}))
	brk_row.add_child(_overdrive_btn)
	for brk in [
		["RST DRIVE", "drive", "reset"],
		["TRIP HUD", "hud", "trip"],
		["RST HUD", "hud", "reset"],
	]:
		var btn := Button.new()
		btn.text = brk[0]
		var tgt: String = brk[1]
		var st: String = brk[2]
		btn.pressed.connect(func() -> void: engineering_requested.emit("breaker", {"target": tgt, "state": st}))
		brk_row.add_child(btn)

	_standby_lbl = Label.new()
	_standby_lbl.text = "STANDBY: MANUAL"
	_standby_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	vbox.add_child(_standby_lbl)

	var sby_row := HBoxContainer.new()
	sby_row.add_theme_constant_override("separation", 6)
	vbox.add_child(sby_row)
	for sp in [
		["MANUAL", "MANUAL"],
		["THERMAL SAFE", "THERMAL_SAFE"],
		["COMBAT PWR", "COMBAT_POWER"],
		["SILENT SOAK", "SILENT_SOAK"],
		["SAFE LIMP", "SAFE_LIMP"],
	]:
		var btn := Button.new()
		btn.text = sp[0]
		var pol_id: String = sp[1]
		btn.pressed.connect(func() -> void: standby_requested.emit(pol_id))
		sby_row.add_child(btn)

	_dock_svc_lbl = Label.new()
	_dock_svc_lbl.text = "BERTH SERVICES: FREE (LATCH AT BERTH TO SERVICE)"
	_dock_svc_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	vbox.add_child(_dock_svc_lbl)

	var svc_row := HBoxContainer.new()
	svc_row.add_theme_constant_override("separation", 6)
	vbox.add_child(svc_row)
	for svc_pair in [["REFUEL", "refuel"], ["COOLANT", "coolant"], ["REPAIR", "repair"], ["REARM", "rearm"]]:
		var sbtn := Button.new()
		sbtn.text = svc_pair[0]
		var svc_act: String = svc_pair[1]
		sbtn.pressed.connect(func() -> void: service_requested.emit(svc_act))
		svc_row.add_child(sbtn)

	_patch_lbl = Label.new()
	_patch_lbl.text = "FIELD PATCH: READY (DAMAGED UP TO 75% · DESTROYED REQUIRES DOCK)"
	_patch_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
	vbox.add_child(_patch_lbl)

	var patch_row := HBoxContainer.new()
	patch_row.add_theme_constant_override("separation", 4)
	vbox.add_child(patch_row)
	for p_pair in [["DA", "drive_a"], ["DB", "drive_b"], ["RC", "reactor"], ["RD", "radiators"], ["SN", "sensors"], ["PD", "pd_turret"], ["CS", "rcs_quad"]]:
		var pbtn := Button.new()
		pbtn.text = "PT %s" % p_pair[0]
		var pkey: String = p_pair[1]
		pbtn.pressed.connect(func() -> void: engineering_requested.emit("field_patch", {"target": pkey}))
		patch_row.add_child(pbtn)


func update_state(snapshot: Dictionary) -> void:
	if snapshot.is_empty() or snapshot.get("v", 1) < 2:
		return
	var held_seats: Array = snapshot.get("held_seats", [])
	_held = "engineering" in held_seats
	var owners: Dictionary = snapshot.get("seat_owners", {})
	var eng_owner: Variant = owners.get("engineering")
	_claim_btn.text = "RELEASE ENG" if _held else "CLAIM ENG"
	_status_lbl.text = "ENGINEERING // %s" % ("HELD BY YOU" if _held else "OCCUPIED" if eng_owner != null else "OPEN (ENTER/CLICK)")
	_helm_lbl.text = "HELM REQ %.0f%%  AVAIL %.0f%%  DELIV %.0f%%  RNG %.1f m  DOCK %s" % [
		snapshot.get("requested", 0.0) * 100.0,
		snapshot.get("available", 0.0) * 100.0,
		snapshot.get("delivered", 0.0) * 100.0,
		snapshot.get("range_m", 0.0),
		str(snapshot.get("dock_state", "FREE")),
	]
	_reactor_cap = float(snapshot.get("reactor_cap", 1.0))
	_reactor_lbl.text = "REACTOR %.0f%% (%.1f MW) · DRIVE BUS %.1f MW" % [
		_reactor_cap * 100.0,
		snapshot.get("reactor_mw", 10.0),
		snapshot.get("bus_drive_mw", 0.0),
	]
	var rad_tag := "EXT" if snapshot.get("radiator_deployed", true) else "RET SINK %.0fK" % float(snapshot.get("heatsink_temp_k", 295.0))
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
	if _standby_lbl != null:
		_standby_lbl.text = "STANDBY: %s (%s)" % [
			str(snapshot.get("eng_policy", "MANUAL")),
			str(snapshot.get("eng_policy_note", "")),
		]
	if _dock_svc_lbl != null:
		var dst := str(snapshot.get("dock_state", "FREE"))
		var svc_v: Variant = snapshot.get("active_service")
		if svc_v is Dictionary:
			_dock_svc_lbl.text = "BERTH SERVICE: %s (%dt REMAINING)" % [str(svc_v.get("kind", "")).to_upper(), int(svc_v.get("ticks_left", 0))]
		elif dst == "HARD_LATCH":
			_dock_svc_lbl.text = "BERTH SERVICES READY AT %s:" % str(snapshot.get("berth_id", "BERTH")).to_upper()
		else:
			_dock_svc_lbl.text = "BERTH SERVICES (%s · LATCH TO SERVICE):" % dst
	if _patch_lbl != null:
		var patch_v: Variant = snapshot.get("active_patch")
		if patch_v is Dictionary:
			_patch_lbl.text = "FIELD PATCH: %s (%dt REMAINING)" % [str(patch_v.get("target", "")).to_upper(), int(patch_v.get("ticks_left", 0))]
			_patch_lbl.add_theme_color_override("font_color", Color("ffb275"))
		else:
			var dmg_list := PackedStringArray()
			var subs_v: Variant = snapshot.get("subsystems")
			if subs_v is Dictionary:
				for sk in subs_v:
					var sdict: Dictionary = subs_v[sk]
					var st := str(sdict.get("status", "NOMINAL"))
					if st in ["DEGRADED", "OFFLINE"] or (st == "NOMINAL" and float(sdict.get("health", 1.0)) < 0.749):
						dmg_list.push_back(str(sk).to_upper())
			if not dmg_list.is_empty():
				_patch_lbl.text = "FIELD PATCH READY (%s · CAP 75%%)" % ", ".join(dmg_list)
				_patch_lbl.add_theme_color_override("font_color", Color("8de4dd"))
			else:
				_patch_lbl.text = "FIELD PATCH: NOMINAL (DESTROYED REQUIRES DOCK)"
				_patch_lbl.add_theme_color_override("font_color", Color("a0a9bc"))
