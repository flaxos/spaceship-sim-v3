extends Node3D

const Instruments = preload("res://instruments.gd")
const EngineeringPanel = preload("res://engineering_panel.gd")
const OpsPanel = preload("res://ops_panel.gd")
const ShipOSPanel = preload("res://shipos_panel.gd")

var instruments: Control
var camera_mode := "HELM_COCKPIT"
var selected_target_id := ""
var _camera: Camera3D
var _beacon: Node3D
var _berth: Node3D
var _ship_rig: Node3D
var _drive_plume: MeshInstance3D
var _rad_port: MeshInstance3D
var _rad_stbd: MeshInstance3D
var _rad_mat: StandardMaterial3D
var _plume_mat: StandardMaterial3D
var _rcs_jets: Dictionary = {}
var _hull_corvette: Node3D
var _hull_tug: Node3D
var _hull_courier: Node3D
var _hull_kestrel: Node3D
var _hull_morrigan: Node3D
var _hull_bastion: Node3D
var _hull_dmg_mat: StandardMaterial3D
var _tether_beam: MeshInstance3D
var _tether_mat: StandardMaterial3D
var _gravity_nodes: Array[Dictionary] = []
var _cockpit_rig: Node3D
var _throttle_lever: Node3D
var _stick_yoke: Node3D
var _throttle_bar_mat: StandardMaterial3D
var _eng_screen_panel: Control
var _ops_screen_panel: Control
var _shipos_screen_panel: Control
var _eng_screen_mat: StandardMaterial3D
var _ops_screen_mat: StandardMaterial3D
var _contact_marker: MeshInstance3D
var _track_rigs: Array[Node3D] = []
var _track_mats: Array[StandardMaterial3D] = []
var _proj_meshes: Array[MeshInstance3D] = []
var _salvo_meshes: Array[MeshInstance3D] = []
var _cm_meshes: Array[MeshInstance3D] = []
var _stars: MeshInstance3D
var _player: AudioStreamPlayer
var _drive_player: AudioStreamPlayer
var _tones: Dictionary = {}
var _jitter_phase := 0.0
var _fx_beam: MeshInstance3D
var _fx_mat: StandardMaterial3D
var _fx_ticks := 0


func _ready() -> void:
	var environment_node := WorldEnvironment.new()
	var night := Environment.new()
	night.background_mode = Environment.BG_COLOR
	night.background_color = Color("060b17")
	environment_node.environment = night
	add_child(environment_node)

	_camera = Camera3D.new()
	_camera.fov = 67.0
	_camera.near = 0.08
	_camera.far = 36_000.0
	add_child(_camera)
	_camera.make_current()
	_make_stars()
	_make_beacon()
	_make_berth()
	_make_gravity_and_tether()
	_make_ship_and_contact()
	_make_cockpit_rig()

	var canvas := CanvasLayer.new()
	add_child(canvas)
	instruments = Instruments.new()
	instruments.camera = _camera
	instruments.mouse_filter = Control.MOUSE_FILTER_IGNORE
	canvas.add_child(instruments)
	instruments.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_player = AudioStreamPlayer.new()
	add_child(_player)
	_drive_player = AudioStreamPlayer.new()
	_drive_player.stream = _drive_loop()
	_drive_player.volume_db = -60.0
	add_child(_drive_player)


func show_flight(pose: Dictionary, snapshot: Dictionary, local: Dictionary) -> void:
	if not pose.is_empty():
		var delivered: float = float(snapshot.get("delivered", 0.0))
		var jitter := Vector3.ZERO
		if delivered > 0.01 and DisplayServer.get_name() != "headless":
			_jitter_phase += 0.37
			jitter = Vector3(sin(_jitter_phase * 2.1), cos(_jitter_phase * 1.7), 0.0) * (0.005 * delivered)
		# Camera modes only alter client presentation; Python remains authoritative.
		if camera_mode == "ORBIT_EXTERIOR":
			_camera.quaternion = pose.orientation
			_camera.position = pose.orientation * Vector3(3.8, 2.3, 9.2) + jitter
			if _ship_rig != null:
				_ship_rig.quaternion = pose.orientation
				_ship_rig.position = jitter
				_ship_rig.visible = true
			if _cockpit_rig != null:
				_cockpit_rig.visible = false
		elif camera_mode == "TARGET_TRACK":
			var look_dir: Vector3 = (pose.beacon - pose.position).normalized()
			if look_dir.length_squared() > 0.001:
				_camera.look_at_from_position(Vector3.ZERO + jitter, look_dir * 10.0, Vector3.UP)
			else:
				_camera.quaternion = pose.orientation
				_camera.position = jitter
			if _ship_rig != null:
				_ship_rig.visible = false
			if _cockpit_rig != null:
				_cockpit_rig.visible = false
		elif camera_mode == "CONSOLE_LOOK":
			_camera.quaternion = (pose.orientation * Quaternion(Vector3.RIGHT, -0.34)).normalized()
			_camera.position = pose.orientation * Vector3(0.0, -0.18, 0.05) + jitter
			if _ship_rig != null:
				_ship_rig.visible = false
			if _cockpit_rig != null:
				_cockpit_rig.quaternion = pose.orientation
				_cockpit_rig.position = jitter
				_cockpit_rig.visible = true
		else:
			_camera.quaternion = pose.orientation
			_camera.position = jitter
			if _ship_rig != null:
				_ship_rig.visible = false
			if _cockpit_rig != null:
				_cockpit_rig.quaternion = pose.orientation
				_cockpit_rig.position = jitter
				_cockpit_rig.visible = true

		_update_ship_visuals(snapshot, local)

		# A camera-relative origin keeps distant flight geometry precise. Only snapshots move it.
		_beacon.position = pose.beacon - pose.position
		_beacon.visible = true
		if _berth != null:
			var berth_raw: Variant = snapshot.get("berth_position_m")
			if berth_raw is Array and berth_raw.size() == 3:
				var berth_g := Vector3(-float(berth_raw[1]), float(berth_raw[2]), -float(berth_raw[0]))
				_berth.position = berth_g - pose.position
				var b_tr: Dictionary = snapshot.get("tracks", {}).get(str(snapshot.get("berth_id", "")), {})
				var b_fw: Variant = b_tr.get("forward_world")
				if b_fw is Array and b_fw.size() == 3:
					var fg := Vector3(-float(b_fw[1]), float(b_fw[2]), -float(b_fw[0]))
					if fg.length_squared() > 0.001:
						var b_uw: Variant = b_tr.get("up_world")
						var ug := Vector3(-float(b_uw[1]), float(b_uw[2]), -float(b_uw[0])) if (b_uw is Array and b_uw.size() == 3) else Vector3.UP
						if absf(fg.normalized().dot(ug.normalized())) > 0.98:
							ug = Vector3.RIGHT
						_berth.look_at_from_position(_berth.position, _berth.position + fg, ug)
				_berth.visible = true
			else:
				_berth.visible = false
		_update_gravity_bodies(pose, snapshot)
		_update_tether_beam(pose, snapshot)
		_update_contact_marker(pose, snapshot)
		_update_projectiles(pose, snapshot)
	if _fx_ticks > 0:
		_fx_ticks -= 1
	if _fx_beam != null:
		_fx_beam.visible = _fx_ticks > 0
	_update_drive_audio(snapshot)
	update_monitors(snapshot)
	instruments.update_flight(pose, snapshot, local)


func update_monitors(snapshot: Dictionary) -> void:
	if snapshot.is_empty():
		return
	var hud_online: bool = snapshot.get("hud_bus_online", true)
	if _eng_screen_mat != null:
		_eng_screen_mat.albedo_color = Color.WHITE if hud_online else Color(0.09, 0.09, 0.12)
	if _ops_screen_mat != null:
		_ops_screen_mat.albedo_color = Color.WHITE if hud_online else Color(0.09, 0.09, 0.12)
	if _eng_screen_panel != null:
		_eng_screen_panel.update_state(snapshot)
	if _ops_screen_panel != null:
		_ops_screen_panel.update_state(snapshot)
	if _shipos_screen_panel != null:
		_shipos_screen_panel.update_state(snapshot)


func trigger_fx(reason: String) -> void:
	if _fx_beam == null or _fx_mat == null:
		return
	match reason:
		"railgun_fired":
			_fx_mat.albedo_color = Color("fff1b9")
			_fx_ticks = 6
		"torpedo_launched":
			_fx_mat.albedo_color = Color("ffb275")
			_fx_ticks = 10
		"pd_intercept", "escort_pd_intercept", "npc_pd_intercept":
			_fx_mat.albedo_color = Color("8de4dd")
			_fx_ticks = 8
		"pdc_strafe":
			_fx_mat.albedo_color = Color("ffb275")
			_fx_ticks = 5
		"sector_jumped":
			_fx_mat.albedo_color = Color("b3a1de")
			_fx_ticks = 14
		_:
			return
	_fx_beam.visible = true


func _update_ship_visuals(snapshot: Dictionary, local: Dictionary) -> void:
	var delivered := float(snapshot.get("delivered", 0.0))
	var overdrive := bool(snapshot.get("overdrive", false))
	var temp_k := float(snapshot.get("drive_temp_k", 300.0))
	var rad_dep := bool(snapshot.get("radiator_deployed", true))
	var heat_t := clampf((temp_k - 300.0) / 550.0, 0.0, 1.0)

	if _throttle_lever != null:
		var demand: Dictionary = local.get("demand", {})
		var req := float(demand.get("throttle", snapshot.get("requested", 0.0)))
		_throttle_lever.rotation.x = lerpf(0.38, -0.46, clampf(req, 0.0, 1.0))
	if _throttle_bar_mat != null:
		_throttle_bar_mat.albedo_color = Color("333b53").lerp(Color("ffb275"), delivered)
	if _stick_yoke != null:
		var demand2: Dictionary = local.get("demand", {})
		var rate: Array = demand2.get("rate", [0.0, 0.0, 0.0])
		if rate.size() == 3:
			_stick_yoke.rotation = Vector3(-float(rate[1]) * 0.25, 0.0, -float(rate[0]) * 0.25)

	if _drive_plume != null:
		_drive_plume.visible = delivered > 0.01
		_drive_plume.scale = Vector3(1.0, 0.3 + delivered * 2.4, 1.0)
		_drive_plume.position = Vector3(0.0, 0.0, 2.2 + delivered * 1.1)
		if _plume_mat != null:
			_plume_mat.albedo_color = Color("d8f8ff") if overdrive else Color("ffb275")

	if _rad_port != null and _rad_stbd != null:
		var ext := 1.45 if rad_dep else 0.56
		_rad_port.position = Vector3(-ext, 0.0, 0.5)
		_rad_stbd.position = Vector3(ext, 0.0, 0.5)
		_rad_port.scale = Vector3(1.0 if rad_dep else 0.22, 1.0, 1.0)
		_rad_stbd.scale = Vector3(1.0 if rad_dep else 0.22, 1.0, 1.0)
		if _rad_mat != null:
			_rad_mat.albedo_color = Color("2a3448").lerp(Color("fd826b"), heat_t)

	var hid := str(snapshot.get("hull_id", "lab_courier"))
	if _hull_corvette != null:
		_hull_corvette.visible = (hid == "corvette_escort")
	if _hull_tug != null:
		_hull_tug.visible = (hid == "heavy_tug")
	if _hull_kestrel != null:
		_hull_kestrel.visible = (hid == "kestrel_recon")
	if _hull_morrigan != null:
		_hull_morrigan.visible = (hid == "morrigan_patrol")
	if _hull_bastion != null:
		_hull_bastion.visible = (hid == "bastion_gunship")
	if _hull_courier != null:
		_hull_courier.visible = (hid not in ["corvette_escort", "heavy_tug", "kestrel_recon", "morrigan_patrol", "bastion_gunship"])
	if _hull_dmg_mat != null:
		var subs: Variant = snapshot.get("subsystems", {})
		var dmg_col := Color("7e8ca8")
		if subs is Dictionary:
			var worst := 0
			for sk in ["drive_a", "drive_b", "reactor", "pd_turret"]:
				var st := str(subs.get(sk, {}).get("status", "NOMINAL"))
				if st in ["OFFLINE", "DESTROYED"]:
					worst = maxi(worst, 2)
				elif st == "DEGRADED":
					worst = maxi(worst, 1)
			dmg_col = Color("fd826b") if worst >= 2 else (Color("ffb275") if worst == 1 else Color("7e8ca8"))
		_hull_dmg_mat.albedo_color = dmg_col

	if not _rcs_jets.is_empty():
		var rcs: Array = snapshot.get("rcs_delivered_n", [0.0, 0.0, 0.0])
		var omega: Array = snapshot.get("omega_body_rad_s", snapshot.get("rate_rad_s", [0.0, 0.0, 0.0]))
		var fx := float(rcs[0]) if rcs.size() >= 1 else 0.0
		var fy := float(rcs[1]) if rcs.size() >= 2 else 0.0
		var fz := float(rcs[2]) if rcs.size() >= 3 else 0.0
		var ox := float(omega[0]) if omega.size() >= 1 else 0.0
		var oy := float(omega[1]) if omega.size() >= 2 else 0.0
		var oz := float(omega[2]) if omega.size() >= 3 else 0.0
		_rcs_jets["fore"].visible = fx < -0.5 or absf(oy) > 0.03 or absf(oz) > 0.03
		_rcs_jets["aft"].visible = fx > 0.5
		_rcs_jets["stbd"].visible = fy > 0.5 or oz < -0.03
		_rcs_jets["port"].visible = fy < -0.5 or oz > 0.03
		_rcs_jets["ventral"].visible = fz > 0.5 or oy < -0.03 or absf(ox) > 0.03
		_rcs_jets["dorsal"].visible = fz < -0.5 or oy > 0.03 or absf(ox) > 0.03


func _update_gravity_bodies(pose: Dictionary, snapshot: Dictionary) -> void:
	var gravs: Array = snapshot.get("gravity_sources", [])
	var max_d := 22_000.0
	var idx := 0
	for g in gravs:
		if not (g is Dictionary) or idx >= _gravity_nodes.size():
			continue
		var mu := float(g.get("mu", 0.0))
		if mu <= 0.0:
			continue
		var gp_arr: Array = g.get("position_m", [0.0, 0.0, 0.0])
		if gp_arr.size() != 3:
			continue
		var gp_g := Vector3(-float(gp_arr[1]), float(gp_arr[2]), -float(gp_arr[0]))
		var rel: Vector3 = gp_g - pose.position
		var dist := maxf(rel.length(), 1.0)
		var vis_scale := minf(1.0, max_d / dist)
		var pos := rel * vis_scale
		var vis_r := maxf(1.5, float(g.get("radius_m", 1500.0)) * vis_scale)
		var vis_soi := maxf(vis_r * 1.5, float(g.get("soi_radius_m", 32_000.0)) * vis_scale)
		var node: Dictionary = _gravity_nodes[idx]
		node.root.position = pos
		node.body.scale = Vector3.ONE * vis_r
		node.ring.scale = Vector3(vis_soi, 1.0, vis_soi)
		node.root.visible = true
		idx += 1
	for j in range(idx, _gravity_nodes.size()):
		_gravity_nodes[j].root.visible = false


func _update_tether_beam(pose: Dictionary, snapshot: Dictionary) -> void:
	if _tether_beam == null:
		return
	_tether_beam.visible = false
	if str(snapshot.get("tether_state", "FREE")) != "ATTACHED":
		return
	var tid := str(snapshot.get("tether_target", ""))
	var tracks: Dictionary = snapshot.get("tracks", {})
	if not tracks.has(tid) or tracks[tid].get("lost", false):
		return
	var tp_arr: Variant = tracks[tid].get("position_m")
	if not (tp_arr is Array and tp_arr.size() == 3):
		return
	var tp_g := Vector3(-float(tp_arr[1]), float(tp_arr[2]), -float(tp_arr[0]))
	var rel: Vector3 = tp_g - pose.position
	var length := rel.length()
	if length <= 0.4 or length > 500.0:
		return
	var mid := rel * 0.5
	var dir := rel / length
	var q_tether := Quaternion.IDENTITY if dir.y > 0.999 else (Quaternion(Vector3.RIGHT, PI) if dir.y < -0.999 else Quaternion(Vector3.UP, dir))
	_tether_beam.transform = Transform3D(Basis(q_tether).scaled(Vector3(1.0, length, 1.0)), mid)
	var ratio := clampf(float(snapshot.get("tether_tension_n", 0.0)) / maxf(1.0, float(snapshot.get("tether_max_n", 450.0))), 0.0, 1.0)
	if _tether_mat != null:
		_tether_mat.albedo_color = Color("8de4dd").lerp(Color("fd826b"), ratio)
	_tether_beam.visible = true


func _update_contact_marker(pose: Dictionary, snapshot: Dictionary) -> void:
	var tracks: Dictionary = snapshot.get("tracks", {})
	var idx := 0
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if tr.get("kind") in ["ship", "hostile", "salvage", "gate"] and not tr.get("lost", false):
			if idx < _track_rigs.size():
				var rig := _track_rigs[idx]
				var p_raw: Array = tr.position_m
				var p_g := Vector3(-float(p_raw[1]), float(p_raw[2]), -float(p_raw[0]))
				rig.position = p_g - pose.position
				rig.scale = Vector3.ONE * (1.25 if str(tid) == selected_target_id else 1.0)
				var fw: Variant = tr.get("forward_world")
				if fw is Array and fw.size() == 3:
					var fg := Vector3(-float(fw[1]), float(fw[2]), -float(fw[0]))
					if fg.length_squared() > 0.001:
						var uw: Variant = tr.get("up_world")
						var ug := Vector3(-float(uw[1]), float(uw[2]), -float(uw[0])) if (uw is Array and uw.size() == 3) else Vector3.UP
						if absf(fg.normalized().dot(ug.normalized())) > 0.98:
							ug = Vector3.RIGHT
						rig.look_at_from_position(rig.position, rig.position + fg, ug)
				var tkind := str(tr.get("kind", "ship"))
				_track_mats[idx].albedo_color = Color("fd826b") if tr.get("hostile", false) else (Color("b3a1de") if tkind == "gate" else (Color("ffb275") if tkind == "salvage" else Color("8de4dd")))
				rig.visible = true
				idx += 1
	for j in range(idx, _track_rigs.size()):
		_track_rigs[j].visible = false
	if _contact_marker != null:
		_contact_marker.visible = false


func _update_projectiles(pose: Dictionary, snapshot: Dictionary) -> void:
	var projs: Array = snapshot.get("projectiles", [])
	var kinds: Array = snapshot.get("projectile_kinds", [])
	for i in range(_proj_meshes.size()):
		var mi := _proj_meshes[i]
		if i < projs.size() and projs[i] is Array and projs[i].size() == 3:
			var pr: Array = projs[i]
			var p_g := Vector3(-float(pr[1]), float(pr[2]), -float(pr[0]))
			mi.position = p_g - pose.position
			var pkind := str(kinds[i]) if i < kinds.size() else "slug"
			mi.scale = Vector3(0.45, 0.45, 1.35) if pkind in ["pdc_tracer", "pdc_round"] else Vector3.ONE
			mi.visible = true
		else:
			mi.visible = false
	var salvos: Array = snapshot.get("salvos", [])
	for i in range(_salvo_meshes.size()):
		var sm := _salvo_meshes[i]
		if i < salvos.size() and salvos[i] is Array and salvos[i].size() == 3:
			var sr: Array = salvos[i]
			var s_g := Vector3(-float(sr[1]), float(sr[2]), -float(sr[0]))
			sm.position = s_g - pose.position
			sm.visible = true
		else:
			sm.visible = false
	var cms: Array = snapshot.get("countermeasures", [])
	for i in range(_cm_meshes.size()):
		var cm_m := _cm_meshes[i]
		if i < cms.size() and cms[i] is Array and cms[i].size() == 3:
			var cr: Array = cms[i]
			var c_g := Vector3(-float(cr[1]), float(cr[2]), -float(cr[0]))
			cm_m.position = c_g - pose.position
			cm_m.visible = true
		else:
			cm_m.visible = false


func _update_drive_audio(snapshot: Dictionary) -> void:
	if DisplayServer.get_name() == "headless" or _drive_player == null:
		return
	var delivered: float = float(snapshot.get("delivered", 0.0))
	if delivered > 0.01:
		if not _drive_player.playing:
			_drive_player.play()
		_drive_player.volume_db = lerpf(-26.0, -8.0, delivered)
		_drive_player.pitch_scale = 1.22 if "thermal_derate" in snapshot.get("reasons", []) else lerpf(0.85, 1.15, delivered)
	elif _drive_player.playing:
		_drive_player.stop()


func tone(action: String) -> void:
	if DisplayServer.get_name() == "headless":
		return
	if not _tones.has(action):
		match action:
			"armed": _tones[action] = _chime([440.0, 660.0])
			"cut": _tones[action] = _chime([330.0, 220.0])
			"finished": _tones[action] = _chime([440.0, 587.0, 784.0])
			"latch": _tones[action] = _chime([220.0, 330.0, 440.0])
			"alarm": _tones[action] = _chime([620.0, 440.0, 620.0])
			"rcs": _tones[action] = _chime([190.0])
			_: return
	_player.stream = _tones[action]
	_player.play()


func _make_stars() -> void:
	var random := RandomNumberGenerator.new()
	random.seed = 563_392
	var points := PackedVector3Array()
	var colors := PackedColorArray()
	for i in range(2800):
		var z := random.randf_range(-1.0, 1.0)
		var azimuth := random.randf_range(0.0, TAU)
		var radius := sqrt(1.0 - z * z)
		points.push_back(Vector3(radius * cos(azimuth), z, radius * sin(azimuth)) * 12_000.0)
		var tint := Color("7d98c6").lerp(Color("f3e6d6"), random.randf())
		var brightness := pow(random.randf(), 2.2) * 0.62 + 0.17
		colors.push_back(Color(tint.r * brightness, tint.g * brightness, tint.b * brightness))
	var data := []
	data.resize(Mesh.ARRAY_MAX)
	data[Mesh.ARRAY_VERTEX] = points
	data[Mesh.ARRAY_COLOR] = colors
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_POINTS, data)
	var material := StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.vertex_color_use_as_albedo = true
	material.use_point_size = true
	material.point_size = 1.6
	_stars = MeshInstance3D.new()
	_stars.mesh = mesh
	_stars.material_override = material
	add_child(_stars)


func _unshaded_box(parent: Node3D, size: Vector3, pos: Vector3, color: Color, rot_euler: Vector3 = Vector3.ZERO) -> MeshInstance3D:
	var m := MeshInstance3D.new()
	var b := BoxMesh.new()
	b.size = size
	m.mesh = b
	m.position = pos
	m.rotation = rot_euler
	var mat := StandardMaterial3D.new()
	mat.albedo_color = color
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	m.material_override = mat
	parent.add_child(m)
	return m


func _make_cockpit_rig() -> void:
	_cockpit_rig = Node3D.new()
	add_child(_cockpit_rig)
	var frame_col := Color("161e2e")
	var trim_col := Color("334461")
	# Sleek MCRN CIC lower console bridge frame & sensor bulkhead (clear of flanking panels & center wall)
	_unshaded_box(_cockpit_rig, Vector3(0.025, 0.90, 0.03), Vector3(-1.12, 0.16, -1.05), frame_col, Vector3(0.0, 0.0, -0.10))
	_unshaded_box(_cockpit_rig, Vector3(0.025, 0.90, 0.03), Vector3(1.12, 0.16, -1.05), frame_col, Vector3(0.0, 0.0, 0.10))
	_unshaded_box(_cockpit_rig, Vector3(2.28, 0.025, 0.04), Vector3(0.0, 0.66, -1.05), frame_col)
	_unshaded_box(_cockpit_rig, Vector3(2.04, 0.04, 0.07), Vector3(0.0, -0.35, -1.02), trim_col)
	# Lower console cowl desk
	_unshaded_box(_cockpit_rig, Vector3(1.92, 0.15, 0.56), Vector3(0.0, -0.54, -0.78), Color("0f1522"), Vector3(0.32, 0.0, 0.0))

	# 3 SubViewport physical monitor panels mounted on console deck
	_shipos_screen_panel = ShipOSPanel.new()
	var sp_res := _mount_viewport_screen(_cockpit_rig, _shipos_screen_panel, Vector2i(560, 300),
		Vector2(0.38, 0.21), Vector3(-0.48, -0.43, -0.78), Vector3(-0.55, 0.24, 0.0))
	_engineering_screen_setup(_cockpit_rig)
	_ops_screen_setup(_cockpit_rig)
	var _unused_sp := sp_res

	# Animated throttle quadrant & stick yoke
	_throttle_lever = Node3D.new()
	_throttle_lever.position = Vector3(-0.22, -0.46, -0.56)
	_cockpit_rig.add_child(_throttle_lever)
	_unshaded_box(_throttle_lever, Vector3(0.03, 0.14, 0.03), Vector3(0.0, 0.07, 0.0), trim_col)
	var tbar := _unshaded_box(_throttle_lever, Vector3(0.08, 0.03, 0.04), Vector3(0.0, 0.14, 0.0), Color("333b53"))
	_throttle_bar_mat = tbar.material_override

	_stick_yoke = Node3D.new()
	_stick_yoke.position = Vector3(0.22, -0.48, -0.56)
	_cockpit_rig.add_child(_stick_yoke)
	_unshaded_box(_stick_yoke, Vector3(0.03, 0.15, 0.03), Vector3(0.0, 0.075, 0.0), trim_col)
	_unshaded_box(_stick_yoke, Vector3(0.05, 0.04, 0.05), Vector3(0.0, 0.15, 0.0), Color("8de4dd"))


func _engineering_screen_setup(parent: Node3D) -> void:
	_eng_screen_panel = EngineeringPanel.new()
	_eng_screen_mat = _mount_viewport_screen(parent, _eng_screen_panel, Vector2i(700, 424),
		Vector2(0.36, 0.22), Vector3(0.0, -0.46, -0.82), Vector3(-0.58, 0.0, 0.0))


func _ops_screen_setup(parent: Node3D) -> void:
	_ops_screen_panel = OpsPanel.new()
	_ops_screen_mat = _mount_viewport_screen(parent, _ops_screen_panel, Vector2i(720, 424),
		Vector2(0.38, 0.24), Vector3(0.48, -0.43, -0.78), Vector3(-0.55, -0.24, 0.0))


func _mount_viewport_screen(parent: Node3D, panel: Control, px_size: Vector2i, quad_size: Vector2,
		pos: Vector3, rot: Vector3) -> StandardMaterial3D:
	var vp := SubViewport.new()
	vp.size = px_size
	vp.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	vp.add_child(panel)
	panel.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	parent.add_child(vp)
	panel.visible = true
	panel.set_deferred("visible", true)

	var bezel := _unshaded_box(parent, Vector3(quad_size.x + 0.02, quad_size.y + 0.02, 0.02), pos, Color("202b40"), rot)
	var quad := QuadMesh.new()
	quad.size = quad_size
	var screen := MeshInstance3D.new()
	screen.mesh = quad
	screen.position = Vector3(0.0, 0.0, 0.012)
	var smat := StandardMaterial3D.new()
	smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	smat.albedo_texture = vp.get_texture()
	screen.material_override = smat
	bezel.add_child(screen)
	return smat


func _make_gravity_and_tether() -> void:
	var body_mesh := SphereMesh.new()
	body_mesh.radius = 1.0
	body_mesh.height = 2.0
	body_mesh.radial_segments = 24
	body_mesh.rings = 12
	var body_mat := StandardMaterial3D.new()
	body_mat.albedo_color = Color("6b6257")
	body_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED

	var ring_mesh := TorusMesh.new()
	ring_mesh.inner_radius = 0.996
	ring_mesh.outer_radius = 1.004
	ring_mesh.rings = 48
	ring_mesh.ring_segments = 6
	var ring_mat := StandardMaterial3D.new()
	ring_mat.albedo_color = Color(0.55, 0.88, 0.86, 0.45)
	ring_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	ring_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED

	for _i in range(6):
		var groot := Node3D.new()
		groot.visible = false
		add_child(groot)
		var binst := MeshInstance3D.new()
		binst.mesh = body_mesh
		binst.material_override = body_mat
		groot.add_child(binst)
		var rinst := MeshInstance3D.new()
		rinst.mesh = ring_mesh
		rinst.material_override = ring_mat
		groot.add_child(rinst)
		_gravity_nodes.push_back({"root": groot, "body": binst, "ring": rinst})

	var cyl := CylinderMesh.new()
	cyl.top_radius = 0.08
	cyl.bottom_radius = 0.08
	cyl.height = 1.0
	_tether_mat = StandardMaterial3D.new()
	_tether_mat.albedo_color = Color("8de4dd")
	_tether_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_tether_beam = MeshInstance3D.new()
	_tether_beam.mesh = cyl
	_tether_beam.material_override = _tether_mat
	_tether_beam.visible = false
	add_child(_tether_beam)


func _make_ship_and_contact() -> void:
	_ship_rig = Node3D.new()
	_ship_rig.visible = false
	add_child(_ship_rig)
	_hull_dmg_mat = StandardMaterial3D.new()
	_hull_dmg_mat.albedo_color = Color("7e8ca8")
	_hull_dmg_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	var core_box := BoxMesh.new()
	core_box.size = Vector3(1.1, 0.9, 3.2)
	var core_mi := MeshInstance3D.new()
	core_mi.mesh = core_box
	core_mi.material_override = _hull_dmg_mat
	_ship_rig.add_child(core_mi)
	_unshaded_box(_ship_rig, Vector3(0.9, 0.85, 0.65), Vector3(0.0, 0.0, 1.85), Color("333b53"))

	_hull_courier = Node3D.new()
	_ship_rig.add_child(_hull_courier)
	_unshaded_box(_hull_courier, Vector3(0.7, 0.55, 1.1), Vector3(0.0, 0.0, -2.05), Color("b3a1de"))
	_unshaded_box(_hull_courier, Vector3(0.12, 0.12, 2.2), Vector3(0.0, 0.36, -1.45), Color("8de4dd"))

	_hull_corvette = Node3D.new()
	_hull_corvette.visible = false
	_ship_rig.add_child(_hull_corvette)
	_unshaded_box(_hull_corvette, Vector3(0.85, 0.65, 1.4), Vector3(0.0, 0.0, -2.2), Color("fd826b"))
	# Fixed hull-mounted spinal railgun (0 deg gimbal, bolted dead-ahead along fuselage nose)
	_unshaded_box(_hull_corvette, Vector3(0.16, 0.16, 2.9), Vector3(0.0, 0.42, -1.85), Color("8de4dd"))
	_unshaded_box(_hull_corvette, Vector3(1.85, 0.18, 1.1), Vector3(0.0, -0.1, 0.9), Color("334461"))

	_hull_tug = Node3D.new()
	_hull_tug.visible = false
	_ship_rig.add_child(_hull_tug)
	_unshaded_box(_hull_tug, Vector3(2.5, 0.7, 1.6), Vector3(0.0, 0.0, -1.6), Color("ffb275"))
	_unshaded_box(_hull_tug, Vector3(0.35, 0.35, 2.8), Vector3(-1.1, 0.0, -0.6), Color("7e8ca8"))
	_unshaded_box(_hull_tug, Vector3(0.35, 0.35, 2.8), Vector3(1.1, 0.0, -0.6), Color("7e8ca8"))

	_hull_kestrel = Node3D.new()
	_hull_kestrel.visible = false
	_ship_rig.add_child(_hull_kestrel)
	_unshaded_box(_hull_kestrel, Vector3(0.55, 0.42, 1.35), Vector3(0.0, 0.0, -2.15), Color("8de4dd"))
	_unshaded_box(_hull_kestrel, Vector3(1.65, 0.10, 1.25), Vector3(0.0, 0.0, -0.45), Color("b3a1de"))
	_unshaded_box(_hull_kestrel, Vector3(0.10, 0.45, 0.65), Vector3(0.0, 0.55, -0.95), Color("7ce8ff"))

	_hull_morrigan = Node3D.new()
	_hull_morrigan.visible = false
	_ship_rig.add_child(_hull_morrigan)
	_unshaded_box(_hull_morrigan, Vector3(0.68, 0.48, 1.45), Vector3(0.0, 0.0, -2.15), Color("62f5a8"))
	_unshaded_box(_hull_morrigan, Vector3(2.15, 0.14, 0.85), Vector3(0.0, -0.05, 0.65), Color("334461"))
	_unshaded_box(_hull_morrigan, Vector3(0.14, 0.14, 2.4), Vector3(0.0, 0.38, -1.65), Color("ffb275"))

	_hull_bastion = Node3D.new()
	_hull_bastion.visible = false
	_ship_rig.add_child(_hull_bastion)
	_unshaded_box(_hull_bastion, Vector3(1.55, 1.15, 1.85), Vector3(0.0, 0.0, -2.35), Color("fd826b"))
	_unshaded_box(_hull_bastion, Vector3(0.20, 0.20, 3.4), Vector3(-0.34, 0.48, -1.95), Color("8de4dd"))
	_unshaded_box(_hull_bastion, Vector3(0.20, 0.20, 3.4), Vector3(0.34, 0.48, -1.95), Color("8de4dd"))
	_unshaded_box(_hull_bastion, Vector3(2.85, 0.35, 2.2), Vector3(0.0, 0.0, 0.35), Color("334461"))

	var rmesh := BoxMesh.new()
	rmesh.size = Vector3(1.2, 0.06, 1.8)
	_rad_mat = StandardMaterial3D.new()
	_rad_mat.albedo_color = Color("2a3448")
	_rad_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_rad_port = MeshInstance3D.new()
	_rad_port.mesh = rmesh
	_rad_port.material_override = _rad_mat
	_rad_port.position = Vector3(-1.45, 0.0, 0.5)
	_ship_rig.add_child(_rad_port)

	_rad_stbd = MeshInstance3D.new()
	_rad_stbd.mesh = rmesh
	_rad_stbd.material_override = _rad_mat
	_rad_stbd.position = Vector3(1.45, 0.0, 0.5)
	_ship_rig.add_child(_rad_stbd)

	var pcone := CylinderMesh.new()
	pcone.top_radius = 0.36
	pcone.bottom_radius = 0.02
	pcone.height = 1.8
	_plume_mat = StandardMaterial3D.new()
	_plume_mat.albedo_color = Color("ffb275")
	_plume_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_drive_plume = MeshInstance3D.new()
	_drive_plume.mesh = pcone
	_drive_plume.rotation.x = PI / 2.0
	_drive_plume.material_override = _plume_mat
	_drive_plume.visible = false
	_ship_rig.add_child(_drive_plume)

	_rcs_jets["fore"] = _unshaded_box(_ship_rig, Vector3(0.14, 0.14, 0.65), Vector3(0.0, 0.0, -2.65), Color("8de4dd"))
	_rcs_jets["aft"] = _unshaded_box(_ship_rig, Vector3(0.14, 0.14, 0.65), Vector3(0.0, 0.3, 2.2), Color("8de4dd"))
	_rcs_jets["port"] = _unshaded_box(_ship_rig, Vector3(0.7, 0.14, 0.14), Vector3(-1.05, 0.0, -1.2), Color("8de4dd"))
	_rcs_jets["stbd"] = _unshaded_box(_ship_rig, Vector3(0.7, 0.14, 0.14), Vector3(1.05, 0.0, -1.2), Color("8de4dd"))
	_rcs_jets["dorsal"] = _unshaded_box(_ship_rig, Vector3(0.14, 0.7, 0.14), Vector3(0.0, 0.85, -1.2), Color("8de4dd"))
	_rcs_jets["ventral"] = _unshaded_box(_ship_rig, Vector3(0.14, 0.7, 0.14), Vector3(0.0, -0.85, -1.2), Color("8de4dd"))
	for j in _rcs_jets.values():
		j.visible = false

	var fx_mesh := CylinderMesh.new()
	fx_mesh.top_radius = 0.08
	fx_mesh.bottom_radius = 0.24
	fx_mesh.height = 18.0
	_fx_mat = StandardMaterial3D.new()
	_fx_mat.albedo_color = Color("fff1b9")
	_fx_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_fx_beam = MeshInstance3D.new()
	_fx_beam.mesh = fx_mesh
	_fx_beam.rotation.x = PI / 2.0
	_fx_beam.position = Vector3(0.0, -0.35, -10.5)
	_fx_beam.material_override = _fx_mat
	_fx_beam.visible = false
	if _camera != null:
		_camera.add_child(_fx_beam)
	else:
		add_child(_fx_beam)

	var target := BoxMesh.new()
	target.size = Vector3(3.2, 2.2, 6.0)
	_contact_marker = MeshInstance3D.new()
	_contact_marker.mesh = target
	_contact_marker.visible = false
	var cmat := StandardMaterial3D.new()
	cmat.albedo_color = Color("fd826b")
	cmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_contact_marker.material_override = cmat
	add_child(_contact_marker)

	var p_mat := StandardMaterial3D.new()
	p_mat.albedo_color = Color("8de4dd")
	p_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	for _i in range(8):
		var psph := SphereMesh.new()
		psph.radius = 0.55
		psph.height = 1.1
		var pmi := MeshInstance3D.new()
		pmi.mesh = psph
		pmi.material_override = p_mat
		pmi.visible = false
		add_child(pmi)
		_proj_meshes.push_back(pmi)

	var sv_mat := StandardMaterial3D.new()
	sv_mat.albedo_color = Color("ffb275")
	sv_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	for _i in range(8):
		var sb := SphereMesh.new()
		sb.radius = 0.75
		sb.height = 1.5
		var smi := MeshInstance3D.new()
		smi.mesh = sb
		smi.material_override = sv_mat
		smi.visible = false
		add_child(smi)
		_salvo_meshes.push_back(smi)

	var cm_mat := StandardMaterial3D.new()
	cm_mat.albedo_color = Color("fff1b9")
	cm_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	for _i in range(8):
		var cmb := SphereMesh.new()
		cmb.radius = 0.9
		cmb.height = 1.8
		var cmi := MeshInstance3D.new()
		cmi.mesh = cmb
		cmi.material_override = cm_mat
		cmi.visible = false
		add_child(cmi)
		_cm_meshes.push_back(cmi)

	for _i in range(8):
		var trig := Node3D.new()
		trig.visible = false
		add_child(trig)
		var hmat := StandardMaterial3D.new()
		hmat.albedo_color = Color("fd826b")
		hmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		var body_mesh := BoxMesh.new()
		body_mesh.size = Vector3(1.8, 1.4, 5.2)
		var bmi := MeshInstance3D.new()
		bmi.mesh = body_mesh
		bmi.material_override = hmat
		trig.add_child(bmi)
		var nose_mesh := BoxMesh.new()
		nose_mesh.size = Vector3(0.7, 0.7, 2.2)
		var nmi := MeshInstance3D.new()
		nmi.mesh = nose_mesh
		nmi.position = Vector3(0.0, 0.0, -3.2)
		nmi.material_override = hmat
		trig.add_child(nmi)
		_track_rigs.push_back(trig)
		_track_mats.push_back(hmat)


func _make_berth() -> void:
	_berth = Node3D.new()
	_berth.visible = false
	add_child(_berth)
	var collar := TorusMesh.new()
	collar.inner_radius = 1.6
	collar.outer_radius = 2.0
	collar.rings = 32
	collar.ring_segments = 8
	var inst := MeshInstance3D.new()
	inst.mesh = collar
	inst.rotation.x = PI / 2.0
	var mat := StandardMaterial3D.new()
	mat.albedo_color = Color("8de4dd")
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	inst.material_override = mat
	_berth.add_child(inst)
	var gate_mat := StandardMaterial3D.new()
	gate_mat.albedo_color = Color("ffb275")
	gate_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	for gx in [-2.2, 2.2]:
		var rail := BoxMesh.new()
		rail.size = Vector3(0.22, 0.22, 4.0)
		var rmi := MeshInstance3D.new()
		rmi.mesh = rail
		rmi.position = Vector3(gx, 0.0, -1.8)
		rmi.material_override = gate_mat
		_berth.add_child(rmi)


func _make_beacon() -> void:
	_beacon = Node3D.new()
	_beacon.visible = false
	add_child(_beacon)
	var core := SphereMesh.new()
	core.radius = 1.25
	core.height = 2.5
	core.radial_segments = 16
	core.rings = 8
	_add_beacon_mesh(core, Color("fff1b9"))
	var ring := TorusMesh.new()
	ring.inner_radius = 4.7
	ring.outer_radius = 5.0
	ring.rings = 48
	ring.ring_segments = 8
	_add_beacon_mesh(ring, Color("ffaf70"))
	_add_beacon_mesh(ring, Color("ffaf70")).rotation.x = PI / 2.0
	_add_beacon_mesh(ring, Color("ffaf70")).rotation.z = PI / 2.0


func _add_beacon_mesh(mesh: PrimitiveMesh, color: Color) -> MeshInstance3D:
	var instance := MeshInstance3D.new()
	instance.mesh = mesh
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	instance.material_override = material
	_beacon.add_child(instance)
	return instance


func _chime(frequencies: Array) -> AudioStreamWAV:
	const SAMPLE_RATE := 22_050
	const SAMPLES_PER_NOTE := 1700
	var data := PackedByteArray()
	data.resize(frequencies.size() * SAMPLES_PER_NOTE * 2)
	for note in range(frequencies.size()):
		for sample in range(SAMPLES_PER_NOTE):
			var envelope := sin(PI * sample / SAMPLES_PER_NOTE)
			var value := sin(TAU * frequencies[note] * sample / SAMPLE_RATE) * envelope * 2600.0
			data.encode_s16((note * SAMPLES_PER_NOTE + sample) * 2, int(value))
	var sound := AudioStreamWAV.new()
	sound.format = AudioStreamWAV.FORMAT_16_BITS
	sound.mix_rate = SAMPLE_RATE
	sound.data = data
	return sound


func _drive_loop() -> AudioStreamWAV:
	const SAMPLE_RATE := 22_050
	const COUNT := 4410
	var data := PackedByteArray()
	data.resize(COUNT * 2)
	for i in range(COUNT):
		var t := float(i) / SAMPLE_RATE
		var val := (sin(TAU * 68.0 * t) * 0.65 + sin(TAU * 136.0 * t) * 0.35) * 2400.0
		data.encode_s16(i * 2, int(val))
	var loop := AudioStreamWAV.new()
	loop.format = AudioStreamWAV.FORMAT_16_BITS
	loop.mix_rate = SAMPLE_RATE
	loop.loop_mode = AudioStreamWAV.LOOP_FORWARD
	loop.loop_end = COUNT
	loop.data = data
	return loop
