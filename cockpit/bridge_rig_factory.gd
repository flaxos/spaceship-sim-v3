extends Node3D

# Sprint 50 (ADR-054): Three-Class Cockpit & Bridge Architectural Rig Factory
# - SMALL_CANOPY (kestrel_recon): Direct armored glass canopy struts, overhead skylight arch, HUD combiner brow
# - MEDIUM_DECK (corvette_escort, morrigan_patrol, lab_courier): Multi-position flight deck + animated Titanium Battle-Short Shutters
# - LARGE_CIC (bastion_gunship, heavy_tug): 100% Windowless Armored Internal CIC with sealed ribbed bulkhead,
#   curved 5-panel Panoramic Synthetic Camera Wall housing, recessed holotable glow trim & guarded switchbanks.

var active_bridge_class: String = "MEDIUM_DECK"
var shutter_closed: bool = false
var shutter_progress: float = 0.0
var optics_status: String = "NOMINAL"

var small_rig: Node3D
var medium_rig: Node3D
var large_cic_rig: Node3D

var _armor_dark: StandardMaterial3D
var _armor_mid: StandardMaterial3D
var _bezel_metal: StandardMaterial3D
var _baffle_mat: StandardMaterial3D
var _shutter_mat: StandardMaterial3D
var _combiner_mat: StandardMaterial3D
var _shutter_led_mat: StandardMaterial3D
var _cic_sync_led_mat: StandardMaterial3D
var _cic_holo_rim_mat: StandardMaterial3D
var _switch_red_mat: StandardMaterial3D
var _switch_amber_mat: StandardMaterial3D
var _console_cyan_mat: StandardMaterial3D

var _shutter_top_plate: Node3D
var _shutter_left_plate: Node3D
var _shutter_right_plate: Node3D
var _shutter_top_open_y: float = 0.67
var _shutter_top_closed_y: float = 0.455
var _shutter_side_open_x: float = 1.24
var _shutter_side_closed_x: float = 0.94


func _init() -> void:
	name = "BridgeRigFactory"
	_init_materials()
	_build_small_canopy()
	_build_medium_deck()
	_build_large_cic()
	set_bridge_class("MEDIUM_DECK")


static func bridge_class_for_snapshot(snapshot: Dictionary) -> String:
	var explicit := str(snapshot.get("bridge_class", "")).to_upper()
	if explicit in ["SMALL_CANOPY", "MEDIUM_DECK", "LARGE_CIC"]:
		return explicit
	var hid := str(snapshot.get("hull_id", "lab_courier")).to_lower()
	if hid == "kestrel_recon":
		return "SMALL_CANOPY"
	if hid in ["bastion_gunship", "heavy_tug"]:
		return "LARGE_CIC"
	var role := str(snapshot.get("role_class", "")).to_lower()
	if role == "recon":
		return "SMALL_CANOPY"
	if role in ["gunship", "tug"]:
		return "LARGE_CIC"
	return "MEDIUM_DECK"


func set_bridge_class(bcls: String) -> void:
	var upper := bcls.to_upper()
	if upper not in ["SMALL_CANOPY", "MEDIUM_DECK", "LARGE_CIC"]:
		upper = "MEDIUM_DECK"
	active_bridge_class = upper
	if small_rig != null:
		small_rig.visible = (upper == "SMALL_CANOPY")
	if medium_rig != null:
		medium_rig.visible = (upper == "MEDIUM_DECK")
	if large_cic_rig != null:
		large_cic_rig.visible = (upper == "LARGE_CIC")


func update_rig(delta: float, snapshot: Dictionary, canopy_nodes: Array = [], canopy_glass_mat: ShaderMaterial = null) -> void:
	var target_cls := bridge_class_for_snapshot(snapshot)
	if target_cls != active_bridge_class:
		set_bridge_class(target_cls)

	var opt_st := str(snapshot.get("optics_status", "NOMINAL")).to_upper()
	optics_status = opt_st
	var want_shutter: bool = (active_bridge_class == "MEDIUM_DECK") and bool(snapshot.get("bridge_shutter_closed", false))
	shutter_closed = want_shutter
	var target_prog: float = 1.0 if want_shutter else 0.0
	if DisplayServer.get_name() == "headless" or delta <= 0.0:
		shutter_progress = target_prog
	else:
		shutter_progress = move_toward(shutter_progress, target_prog, clampf(delta * 2.8, 0.01, 1.0))

	# Slide Medium Deck Titanium Battle-Short Armor Shutters smoothly over upper/flank slits
	if _shutter_top_plate != null:
		_shutter_top_plate.position.y = lerpf(_shutter_top_open_y, _shutter_top_closed_y, shutter_progress)
	if _shutter_left_plate != null:
		_shutter_left_plate.position.x = -lerpf(_shutter_side_open_x, _shutter_side_closed_x, shutter_progress)
	if _shutter_right_plate != null:
		_shutter_right_plate.position.x = lerpf(_shutter_side_open_x, _shutter_side_closed_x, shutter_progress)

	# Hide ALL external canopy glass on LARGE_CIC (0% glass windowless interior!) or fully shuttered MEDIUM_DECK
	var show_glass: bool = (active_bridge_class == "SMALL_CANOPY") or (active_bridge_class == "MEDIUM_DECK" and shutter_progress < 0.85)
	for cn in canopy_nodes:
		if cn is Node3D:
			(cn as Node3D).visible = show_glass

	# Drive Small Canopy subtle frost/wear feedback when hull/optics take wear
	if canopy_glass_mat != null and active_bridge_class == "SMALL_CANOPY":
		var opt_h := 1.0
		var subs: Variant = snapshot.get("subsystems")
		if subs is Dictionary and (subs as Dictionary).get("optics_cam") is Dictionary:
			opt_h = clampf(float(((subs as Dictionary)["optics_cam"] as Dictionary).get("health", 1.0)), 0.0, 1.0)
		var wear := clampf(1.0 - opt_h, 0.0, 1.0)
		canopy_glass_mat.set_shader_parameter("edge_alpha", 0.14 + wear * 0.14)
		canopy_glass_mat.set_shader_parameter("center_alpha", wear * 0.03)

	# Update backlit status LEDs on Medium Shutters & Large CIC Wall Sync Bezel
	var alert_c := str(snapshot.get("alert_condition", "GREEN")).to_upper()
	var hud_online: bool = bool(snapshot.get("hud_bus_online", true))
	if _shutter_led_mat != null:
		var s_col := Color("d97724") if shutter_progress > 0.1 else Color("2b5663")
		if alert_c == "RED":
			s_col = Color("d93829")
		_shutter_led_mat.albedo_color = s_col
		_shutter_led_mat.emission = s_col
		_shutter_led_mat.emission_energy_multiplier = (0.58 if shutter_progress > 0.1 else 0.25) if hud_online else 0.04

	if _cic_sync_led_mat != null:
		var c_col := Color("4af2a1")
		if opt_st in ["OFFLINE", "DESTROYED"]:
			c_col = Color("ff4c44")
		elif opt_st == "DEGRADED":
			c_col = Color("ffb275")
		elif str(snapshot.get("cam_wall_mode", "FWD_OPTICAL")).to_upper() == "AFT_RETRO":
			c_col = Color("7ce8ff")
		_cic_sync_led_mat.albedo_color = c_col
		_cic_sync_led_mat.emission = c_col
		_cic_sync_led_mat.emission_energy_multiplier = 1.8 if hud_online else 0.08

	if _cic_holo_rim_mat != null:
		var h_col := Color("ff5c42") if alert_c == "RED" else Color("62e8ff")
		_cic_holo_rim_mat.albedo_color = h_col
		_cic_holo_rim_mat.emission = h_col
		_cic_holo_rim_mat.emission_energy_multiplier = 1.45 if hud_online else 0.06


func _init_materials() -> void:
	_armor_dark = _make_pbr(Color("0e141e"), 0.46, 0.68)
	_armor_mid = _make_pbr(Color("182233"), 0.52, 0.60)
	_bezel_metal = _make_pbr(Color("222e42"), 0.56, 0.54)
	_baffle_mat = _make_pbr(Color("121722"), 0.22, 0.84)
	_shutter_mat = _make_pbr(Color("1b2433"), 0.48, 0.66)
	_combiner_mat = StandardMaterial3D.new()
	_combiner_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_combiner_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_combiner_mat.albedo_color = Color(0.42, 0.88, 0.96, 0.14)
	_shutter_led_mat = _make_emissive(Color("3a6e7c"), 0.5)
	_cic_sync_led_mat = _make_emissive(Color("4af2a1"), 1.6)
	_cic_holo_rim_mat = _make_emissive(Color("62e8ff"), 1.4)
	_switch_red_mat = _make_emissive(Color("e6392e"), 1.1)
	_switch_amber_mat = _make_emissive(Color("ffb275"), 0.95)
	_console_cyan_mat = _make_emissive(Color("5fd4e8"), 1.1)


func _make_pbr(col: Color, metallic: float, roughness: float) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.albedo_color = col
	m.metallic = metallic
	m.roughness = roughness
	return m


func _make_emissive(col: Color, energy: float) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.albedo_color = col
	m.metallic = 0.25
	m.roughness = 0.32
	m.emission_enabled = true
	m.emission = col
	m.emission_energy_multiplier = energy
	return m


func _box(parent: Node3D, sz: Vector3, pos: Vector3, mat: Material, rot: Vector3 = Vector3.ZERO) -> MeshInstance3D:
	var mesh := BoxMesh.new()
	mesh.size = sz
	var mi := MeshInstance3D.new()
	mi.mesh = mesh
	mi.position = pos
	mi.rotation = rot
	mi.material_override = mat
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	parent.add_child(mi)
	return mi


func _build_small_canopy() -> void:
	# SMALL_CANOPY (kestrel_recon): Tight armored scout/fighter multi-pane canopy struts + HUD combiner mount
	small_rig = Node3D.new()
	small_rig.name = "SmallCanopyRig"
	add_child(small_rig)

	# Steeply raked twin fighter canopy A-pillars framing direct exterior view (wide open center |X| < 0.80)
	for sx in [-1.0, 1.0]:
		_box(small_rig, Vector3(0.055, 1.16, 0.085), Vector3(sx * 0.89, 0.11, -0.96), _armor_mid, Vector3(0.14, -sx * 0.22, sx * 0.19))
		# Inner chamfered anodized titanium trim rib
		_box(small_rig, Vector3(0.022, 1.12, 0.045), Vector3(sx * 0.855, 0.11, -0.94), _bezel_metal, Vector3(0.14, -sx * 0.22, sx * 0.19))
		# Close-in fighter side console coaming + cyan edge rail
		_box(small_rig, Vector3(0.14, 0.075, 0.68), Vector3(sx * 0.78, -0.37, -0.68), _armor_dark, Vector3(0.08, -sx * 0.16, -sx * 0.18))
		_box(small_rig, Vector3(0.014, 0.012, 0.42), Vector3(sx * 0.72, -0.33, -0.72), _console_cyan_mat, Vector3(0.08, -sx * 0.16, 0.0))

	# Overhead fighter canopy skylight arch bow (leaves skylight view visible above brow!)
	_box(small_rig, Vector3(1.56, 0.045, 0.095), Vector3(0.0, 0.615, -0.95), _armor_mid, Vector3(-0.24, 0.0, 0.0))
	_box(small_rig, Vector3(1.48, 0.018, 0.036), Vector3(0.0, 0.595, -0.92), _bezel_metal, Vector3(-0.24, 0.0, 0.0))

	# Compact forward holographic HUD Combiner mount brackets on glare shield (never blocks center reticle)
	_box(small_rig, Vector3(0.46, 0.028, 0.055), Vector3(0.0, -0.315, -0.92), _bezel_metal)
	for sx in [-1.0, 1.0]:
		_box(small_rig, Vector3(0.016, 0.14, 0.024), Vector3(sx * 0.225, -0.245, -0.92), _bezel_metal, Vector3(-0.14, 0.0, sx * 0.06))
	# Subtle edge-lit combiner lower bezel accent
	_box(small_rig, Vector3(0.42, 0.008, 0.012), Vector3(0.0, -0.30, -0.905), _console_cyan_mat)


func _build_medium_deck() -> void:
	# MEDIUM_DECK (corvette_escort, morrigan_patrol, lab_courier): Stepped flight deck + animated Battle-Short Shutters
	medium_rig = Node3D.new()
	medium_rig.name = "MediumDeckRig"
	add_child(medium_rig)

	# Wide reinforced multi-position bridge structural viewport mullions & shoulder stanchions
	for sx in [-1.0, 1.0]:
		_box(medium_rig, Vector3(0.09, 1.18, 0.11), Vector3(sx * 1.06, 0.10, -0.99), _armor_mid, Vector3(0.08, -sx * 0.18, sx * 0.11))
		# Outer bridge crew flanking console shoulder cowls (suggesting multi-position Ops/Eng deck wings)
		_box(medium_rig, Vector3(0.24, 0.12, 0.58), Vector3(sx * 0.96, -0.36, -0.74), _armor_dark, Vector3(0.22, -sx * 0.28, 0.0))
		_box(medium_rig, Vector3(0.16, 0.014, 0.014), Vector3(sx * 0.92, -0.295, -0.82), _console_cyan_mat, Vector3(0.0, -sx * 0.28, 0.0))

	# Upper reinforced armor eyebrow rail housing the retracted Battle-Short Titanium Shutters
	_box(medium_rig, Vector3(2.26, 0.075, 0.14), Vector3(0.0, 0.625, -1.01), _armor_dark, Vector3(-0.14, 0.0, 0.0))
	_box(medium_rig, Vector3(2.14, 0.014, 0.025), Vector3(0.0, 0.59, -0.965), _shutter_led_mat)

	# Animated Sliding Titanium Battle-Short Armor Shutters (retracted cleanly above/beside viewport until closed)
	_shutter_top_plate = Node3D.new()
	_shutter_top_plate.name = "ShutterTopPlate"
	_shutter_top_plate.position = Vector3(0.0, _shutter_top_open_y, -0.985)
	medium_rig.add_child(_shutter_top_plate)
	_box(_shutter_top_plate, Vector3(2.12, 0.18, 0.042), Vector3.ZERO, _shutter_mat)
	# Ribbed armor corrugations + amber lockdown warning edge bar
	for rx in [-0.72, -0.36, 0.0, 0.36, 0.72]:
		_box(_shutter_top_plate, Vector3(0.04, 0.16, 0.056), Vector3(rx, 0.0, 0.008), _armor_dark)
	_box(_shutter_top_plate, Vector3(2.06, 0.014, 0.048), Vector3(0.0, -0.088, 0.006), _shutter_led_mat)

	_shutter_left_plate = Node3D.new()
	_shutter_left_plate.name = "ShutterLeftPlate"
	_shutter_left_plate.position = Vector3(-_shutter_side_open_x, 0.08, -0.985)
	medium_rig.add_child(_shutter_left_plate)
	_box(_shutter_left_plate, Vector3(0.24, 0.96, 0.045), Vector3.ZERO, _shutter_mat)
	_box(_shutter_left_plate, Vector3(0.014, 0.88, 0.052), Vector3(0.118, 0.0, 0.008), _shutter_led_mat)

	_shutter_right_plate = Node3D.new()
	_shutter_right_plate.name = "ShutterRightPlate"
	_shutter_right_plate.position = Vector3(_shutter_side_open_x, 0.08, -0.985)
	medium_rig.add_child(_shutter_right_plate)
	_box(_shutter_right_plate, Vector3(0.24, 0.96, 0.045), Vector3.ZERO, _shutter_mat)
	_box(_shutter_right_plate, Vector3(0.014, 0.88, 0.052), Vector3(-0.118, 0.0, 0.008), _shutter_led_mat)


func _build_large_cic() -> void:
	# LARGE_CIC (bastion_gunship, heavy_tug): 100% WINDOWLESS ARMORED INTERNAL CIC
	# Zero external glass. Sealed overhead battleship steel ceiling, heavy ribbed flank bulkheads,
	# curved 5-panel Panoramic Synthetic External Camera Wall frame, guarded switchbanks & holotable deck rim.
	large_cic_rig = Node3D.new()
	large_cic_rig.name = "LargeCicRig"
	add_child(large_cic_rig)

	# 1. Sealed Armored Overhead Bulkhead Ceiling + Acoustic Baffle Ribs (0% overhead glass!)
	_box(large_cic_rig, Vector3(2.68, 0.22, 0.92), Vector3(0.0, 0.59, -0.76), _armor_dark)
	for bi in range(4):
		var bz: float = -1.04 + float(bi) * 0.17
		_box(large_cic_rig, Vector3(2.48, 0.068, 0.062), Vector3(0.0, 0.495, bz), _armor_mid)
	for rx in [-0.72, -0.24, 0.24, 0.72]:
		_box(large_cic_rig, Vector3(0.19, 0.032, 0.58), Vector3(rx, 0.515, -0.74), _baffle_mat)

	# 2. Heavy Solid Structural Steel Flank Bulkheads (0% side glass!)
	for sx in [-1.0, 1.0]:
		_box(large_cic_rig, Vector3(0.32, 1.52, 1.02), Vector3(sx * 1.09, 0.04, -0.76), _armor_dark, Vector3(0.0, -sx * 0.14, 0.0))
		# Vertical armored structural steel ribs framing the panoramic wall sides
		_box(large_cic_rig, Vector3(0.12, 1.24, 0.15), Vector3(sx * 0.94, 0.08, -0.98), _armor_mid, Vector3(0.0, -sx * 0.24, 0.0))
		# Recessed bulkhead console status bay strips (tactical CIC side walls)
		for row_y in [-0.08, 0.08, 0.24]:
			_box(large_cic_rig, Vector3(0.025, 0.055, 0.24), Vector3(sx * 0.94, row_y, -0.74), _baffle_mat)
			_box(large_cic_rig, Vector3(0.012, 0.010, 0.18), Vector3(sx * 0.928, row_y + 0.018, -0.74), _console_cyan_mat)

	# 3. Curved 5-Panel Panoramic Ultra-HD Synthetic Camera Wall Bezel Housing
	# Frames central aperture cleanly (|X| <= 0.89, Y in [-0.27, +0.43]) so center sightline is 100% crisp
	_box(large_cic_rig, Vector3(2.04, 0.082, 0.105), Vector3(0.0, 0.455, -1.005), _bezel_metal)
	_box(large_cic_rig, Vector3(2.04, 0.068, 0.105), Vector3(0.0, -0.305, -0.995), _bezel_metal)
	# Subtle top/bottom stitched-panel seam notch markers (suggesting 5 curved OLED wall panels without blocking center)
	for mx in [-0.54, -0.18, 0.18, 0.54]:
		_box(large_cic_rig, Vector3(0.024, 0.048, 0.045), Vector3(mx, 0.418, -0.985), _armor_dark)
		_box(large_cic_rig, Vector3(0.024, 0.040, 0.045), Vector3(mx, -0.275, -0.975), _armor_dark)
	# Glowing optics/camera sync status bars at top bezel corners
	for sx in [-1.0, 1.0]:
		_box(large_cic_rig, Vector3(0.24, 0.016, 0.024), Vector3(sx * 0.68, 0.422, -0.962), _cic_sync_led_mat)

	# 4. Physical Guarded Console Switchbanks + Recessed Holotable Deck Rim along lower console brow
	_box(large_cic_rig, Vector3(1.88, 0.090, 0.16), Vector3(0.0, -0.345, -0.91), _armor_dark, Vector3(0.24, 0.0, 0.0))
	# Red guarded flip-cover switches (Master-Cut / Reactor Scram) on left brow & Amber Arming/EMCON switches on right
	for si in range(3):
		var lx: float = -0.68 + float(si) * 0.062
		_box(large_cic_rig, Vector3(0.036, 0.026, 0.036), Vector3(lx, -0.304, -0.88), _switch_red_mat if si < 2 else _switch_amber_mat, Vector3(0.24, 0.0, 0.0))
		var rx: float = 0.56 + float(si) * 0.062
		_box(large_cic_rig, Vector3(0.036, 0.026, 0.036), Vector3(rx, -0.304, -0.88), _switch_amber_mat if si < 2 else _console_cyan_mat, Vector3(0.24, 0.0, 0.0))
	# Recessed glowing cyan central holotable deck-well trim strip
	_box(large_cic_rig, Vector3(0.56, 0.014, 0.028), Vector3(0.0, -0.312, -0.865), _cic_holo_rim_mat)
