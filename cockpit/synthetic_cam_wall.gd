extends Control

# Sprint 50 (ADR-054): Panoramic Synthetic External Camera Wall, Optical Degradation Fallback & 24 Hz AFT RETRO-CAM.
# Mounted behind primary HUD Instruments (CanvasLayer 0) so synthetic wireframe mode covers external view cleanly
# while leaving all HUD instrumentation razor-sharp, interactive, and 100% flyable/dockable even with OPTICS OFFLINE.

const SyntheticWallShader = preload("res://shaders/synthetic_wall.gdshader")
const BridgeRigFactory = preload("res://bridge_rig_factory.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ScaleRegistry = preload("res://scale_registry.gd")
const ReadoutLabels = preload("res://readout_labels.gd")

const AFT_UPDATE_INTERVAL_USEC: int = 41_667 # ~24 Hz max SubViewport pacing
const AFT_VP_SIZE := Vector2i(512, 288)
const ZOOM_VP_SIZE := Vector2i(360, 220)

const PANEL_BG := Color(0.035, 0.055, 0.09, 0.88)
const TEAL := Color("7ce8ff")
const EMERALD := Color("4af2a1")
const AMBER := Color("ffb275")
const CORAL := Color("ff5c4a")
const INK := Color("f2ecdf")
const MUTED := Color("9aa6bc")

var wall_active: bool = false
var synthetic_active: bool = false
var aft_cam_visible: bool = false
var aft_cam_auto: bool = false
var effective_mode: String = "FWD_OPTICAL"
var optics_status: String = "NOMINAL"
var bridge_class: String = "MEDIUM_DECK"
var shutter_closed: bool = false
var aft_cam_updates: int = 0
var last_pip_rect: Rect2 = Rect2()
var optical_zoom_level: int = 1  # 1 = OFF, 4 = 4x, 12 = 12x (ADR-075)
var optical_zoom_active: bool = false
var optical_zoom_target_id: String = ""
var optical_zoom_rect: Rect2 = Rect2()
var optical_zoom_updates: int = 0

var _shader_rect: ColorRect
var _shader_mat: ShaderMaterial
var _aft_vp: SubViewport
var _aft_camera: Camera3D
var _last_aft_update_usec: int = 0
var _zoom_vp: SubViewport
var _zoom_camera: Camera3D
var _last_zoom_update_usec: int = 0
var _selected_target_id: String = ""
var _time_sec: float = 0.0
var _main_camera: Camera3D
var _pose: Dictionary = {}
var _snapshot: Dictionary = {}
var _right_drawer_open: bool = false
var _font: Font


func _ready() -> void:
	name = "SyntheticCamWall"
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_font = ExpanseTheme.mono_font()
	_shader_rect = ColorRect.new()
	_shader_rect.name = "WallShaderBackdrop"
	_shader_rect.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_shader_rect.show_behind_parent = true
	_shader_rect.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	if SyntheticWallShader != null:
		_shader_mat = ShaderMaterial.new()
		_shader_mat.shader = SyntheticWallShader
		_shader_rect.material = _shader_mat
	else:
		_shader_rect.color = Color(0.02, 0.04, 0.08, 0.0)
	add_child(_shader_rect)
	visible = false


func _ensure_aft_viewport() -> void:
	if _aft_vp != null:
		return
	_aft_vp = SubViewport.new()
	_aft_vp.name = "AftRetroCamViewport"
	_aft_vp.size = AFT_VP_SIZE
	_aft_vp.own_world_3d = false
	_aft_vp.transparent_bg = false
	_aft_vp.msaa_3d = Viewport.MSAA_DISABLED
	_aft_vp.use_taa = false
	_aft_vp.positional_shadow_atlas_size = 0
	_aft_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED
	add_child(_aft_vp)

	_aft_camera = Camera3D.new()
	_aft_camera.name = "AftRetroCamera"
	_aft_camera.fov = 72.0
	_aft_camera.near = ScaleRegistry.EXTERIOR_CAMERA_NEAR_M
	_aft_camera.far = ScaleRegistry.EXTERIOR_CAMERA_FAR_M
	_aft_vp.add_child(_aft_camera)
	_aft_camera.current = true


func _ensure_zoom_viewport() -> void:
	if _zoom_vp != null:
		return
	_zoom_vp = SubViewport.new()
	_zoom_vp.name = "OpticalZoomViewport"
	_zoom_vp.size = ZOOM_VP_SIZE
	_zoom_vp.own_world_3d = false
	_zoom_vp.transparent_bg = false
	_zoom_vp.msaa_3d = Viewport.MSAA_DISABLED
	_zoom_vp.use_taa = false
	_zoom_vp.positional_shadow_atlas_size = 0
	_zoom_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED
	add_child(_zoom_vp)

	_zoom_camera = Camera3D.new()
	_zoom_camera.name = "OpticalZoomCamera"
	_zoom_camera.fov = 16.5
	_zoom_camera.near = ScaleRegistry.EXTERIOR_CAMERA_NEAR_M
	_zoom_camera.far = ScaleRegistry.EXTERIOR_CAMERA_FAR_M
	_zoom_vp.add_child(_zoom_camera)
	_zoom_camera.current = true


func cycle_optical_zoom() -> int:
	if optical_zoom_level <= 1:
		optical_zoom_level = 4
	elif optical_zoom_level == 4:
		optical_zoom_level = 12
	else:
		optical_zoom_level = 1
	queue_redraw()
	return optical_zoom_level


func set_optical_zoom(mag: int) -> void:
	optical_zoom_level = mag if mag in [1, 4, 12] else 1
	queue_redraw()


func _pick_zoom_target(snapshot: Dictionary) -> Dictionary:
	var tracks_v: Variant = snapshot.get("tracks")
	if not (tracks_v is Dictionary):
		return {}
	var tracks: Dictionary = tracks_v
	var cands: Array[String] = []
	var fc_v: Variant = snapshot.get("fire_control")
	if fc_v is Dictionary:
		var fcd: Dictionary = fc_v
		var fcs := str(fcd.get("state", "IDLE")).to_upper()
		var fct := str(fcd.get("target_id", ""))
		if fcs in ["ACQUIRING", "LOCKED"] and not fct.is_empty():
			cands.push_back(fct)
	if not _selected_target_id.is_empty():
		cands.push_back(_selected_target_id)
	if snapshot.get("boresight_target_id") != null:
		cands.push_back(str(snapshot.get("boresight_target_id")))
	for cid in cands:
		if tracks.has(cid) and tracks[cid] is Dictionary:
			var tr: Dictionary = tracks[cid]
			if not bool(tr.get("lost", false)) and tr.get("position_m") is Array and (tr.position_m as Array).size() == 3:
				return {"id": cid, "track": tr}
	# Fallback to nearest non-lost hostile, else nearest non-lost track
	var best_h_id := ""
	var best_h_r := 1e12
	var best_any_id := ""
	var best_any_r := 1e12
	for cid in tracks:
		if not (tracks[cid] is Dictionary):
			continue
		var tr2: Dictionary = tracks[cid]
		if bool(tr2.get("lost", false)) or not (tr2.get("position_m") is Array) or (tr2.position_m as Array).size() != 3:
			continue
		var rng := float(tr2.get("range_m", 1e9))
		if bool(tr2.get("hostile", false)) and rng < best_h_r:
			best_h_r = rng
			best_h_id = str(cid)
		if rng < best_any_r:
			best_any_r = rng
			best_any_id = str(cid)
	var pick := best_h_id if not best_h_id.is_empty() else best_any_id
	if not pick.is_empty():
		return {"id": pick, "track": tracks[pick]}
	return {}


func update_wall(pose: Dictionary, snapshot: Dictionary, main_camera: Camera3D, camera_mode: String,
		delta: float = 0.016, right_drawer_open: bool = false, selected_target_id: String = "") -> void:
	_time_sec += maxf(0.0, delta)
	_pose = pose
	_snapshot = snapshot
	_main_camera = main_camera
	_right_drawer_open = right_drawer_open
	_selected_target_id = selected_target_id

	if snapshot.is_empty() or camera_mode not in ["HELM_COCKPIT", "CONSOLE_LOOK"]:
		wall_active = false
		synthetic_active = false
		aft_cam_visible = false
		aft_cam_auto = false
		optical_zoom_active = false
		optical_zoom_target_id = ""
		visible = false
		if _aft_vp != null:
			_aft_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED
		if _zoom_vp != null:
			_zoom_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED
		return

	bridge_class = BridgeRigFactory.bridge_class_for_snapshot(snapshot)
	shutter_closed = bool(snapshot.get("bridge_shutter_closed", false))
	optics_status = str(snapshot.get("optics_status", "NOMINAL")).to_upper()
	effective_mode = str(snapshot.get("cam_wall_mode", "FWD_OPTICAL")).to_upper()
	if optics_status in ["OFFLINE", "DESTROYED"]:
		effective_mode = "SYNTHETIC_WIRE"

	var hud_online: bool = bool(snapshot.get("hud_bus_online", true))
	# Panoramic Synthetic Camera Wall activates on LARGE_CIC (windowless) OR shuttered MEDIUM_DECK
	wall_active = (bridge_class == "LARGE_CIC") or (bridge_class == "MEDIUM_DECK" and shutter_closed)
	synthetic_active = wall_active and (effective_mode == "SYNTHETIC_WIRE" or optics_status in ["OFFLINE", "DESTROYED"])

	var ng_v: Variant = snapshot.get("nav_guidance")
	var flying_aft: bool = false
	var spd_mps: float = 0.0
	if ng_v is Dictionary:
		var ng: Dictionary = ng_v
		flying_aft = bool(ng.get("flying_aft", false))
		spd_mps = float(ng.get("speed_mps", 0.0))

	# Show AFT RETRO-CAM / DOCK CAM inset when explicitly selected OR auto-surfaced during LARGE_CIC tail-first braking!
	var explicit_pip: bool = wall_active and (effective_mode in ["AFT_RETRO", "DOCK_CAM"])
	var auto_aft: bool = (bridge_class == "LARGE_CIC") and flying_aft and spd_mps >= 2.0 and not synthetic_active
	aft_cam_auto = auto_aft and not explicit_pip
	aft_cam_visible = hud_online and (explicit_pip or auto_aft)

	# Sprint 81 (ADR-075): 4x / 12x Optical Target Zoom works on ALL 3 bridge classes when HUD online
	optical_zoom_active = hud_online and optical_zoom_level > 1 and not _right_drawer_open
	if _shader_rect != null:
		_shader_rect.visible = wall_active
	visible = wall_active or optical_zoom_active
	if not visible:
		if _aft_vp != null:
			_aft_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED
		if _zoom_vp != null:
			_zoom_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED
		return

	if wall_active and _shader_mat != null:
		var deg_val: float = 0.0
		if optics_status in ["OFFLINE", "DESTROYED"]:
			deg_val = 1.0
		elif optics_status == "DEGRADED":
			deg_val = 0.62
		var alert_r: float = 1.0 if str(snapshot.get("alert_condition", "GREEN")).to_upper() == "RED" else 0.0
		_shader_mat.set_shader_parameter("time_sec", _time_sec)
		_shader_mat.set_shader_parameter("degradation", deg_val)
		_shader_mat.set_shader_parameter("synthetic_mode", 1.0 if synthetic_active else 0.0)
		_shader_mat.set_shader_parameter("alert_red", alert_r)

	var main_vp := get_viewport()
	var now_u: int = Time.get_ticks_usec()

	# Drive lazy-allocated 24 Hz AFT RETRO-CAM / DOCK CAM SubViewport sharing live World3D
	if aft_cam_visible and not synthetic_active and not pose.is_empty():
		_ensure_aft_viewport()
		if main_vp != null and main_vp.world_3d != null and _aft_vp.world_3d != main_vp.world_3d:
			_aft_vp.world_3d = main_vp.world_3d
		var ori: Quaternion = pose.orientation
		var up_vec: Vector3 = (ori * Vector3.UP).normalized()
		if effective_mode == "DOCK_CAM":
			var d_pos: Vector3 = ori * Vector3(0.0, 0.55, -2.5)
			var d_look: Vector3 = d_pos + (ori * Vector3.FORWARD) * 200.0
			_aft_camera.fov = 44.0
			_aft_camera.look_at_from_position(d_pos, d_look, up_vec)
		else:
			var a_pos: Vector3 = ori * Vector3(0.0, 0.24, 3.0)
			var a_look: Vector3 = a_pos + (ori * Vector3.BACK) * 200.0
			_aft_camera.fov = 72.0
			_aft_camera.look_at_from_position(a_pos, a_look, up_vec)
		if _last_aft_update_usec == 0 or (now_u - _last_aft_update_usec) >= AFT_UPDATE_INTERVAL_USEC:
			_last_aft_update_usec = now_u
			_aft_vp.render_target_update_mode = SubViewport.UPDATE_ONCE
			aft_cam_updates += 1
	elif _aft_vp != null:
		_aft_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED

	# Drive lazy-allocated 24 Hz 4x / 12x Optical Target Zoom telephoto camera slewed onto target
	if optical_zoom_active and not pose.is_empty():
		var zpick := _pick_zoom_target(snapshot)
		optical_zoom_target_id = str(zpick.get("id", ""))
		if optics_status not in ["OFFLINE", "DESTROYED"]:
			_ensure_zoom_viewport()
			if main_vp != null and main_vp.world_3d != null and _zoom_vp.world_3d != main_vp.world_3d:
				_zoom_vp.world_3d = main_vp.world_3d
			_zoom_camera.fov = 5.5 if optical_zoom_level >= 12 else 16.5
			var ori_z: Quaternion = pose.orientation
			var up_z: Vector3 = (ori_z * Vector3.UP).normalized()
			var own_spec := ScaleRegistry.hull_spec(str(snapshot.get("hull_id", "lab_courier")))
			# Place telephoto optical mast cleanly ahead of own 1:1 hull nose so own prow never occludes zoom feed
			var z_origin := ori_z * Vector3(0.0, float(own_spec.height_m) * 0.22, -float(own_spec.length_m) * 0.65)
			var look_rel := z_origin + (ori_z * Vector3.FORWARD) * 1000.0
			if zpick.has("track"):
				var tr_z: Dictionary = zpick["track"]
				var t_g := _sim_to_godot(_to_vec3(tr_z.get("position_m")))
				var rel_z := t_g - (pose.position as Vector3)
				if (rel_z - z_origin).length_squared() > 4.0:
					look_rel = rel_z
			var look_dir := (look_rel - z_origin).normalized()
			if absf(look_dir.dot(up_z)) > 0.98:
				up_z = (ori_z * Vector3.RIGHT).normalized()
			_zoom_camera.look_at_from_position(z_origin, look_rel, up_z)
			if _last_zoom_update_usec == 0 or (now_u - _last_zoom_update_usec) >= AFT_UPDATE_INTERVAL_USEC:
				_last_zoom_update_usec = now_u
				_zoom_vp.render_target_update_mode = SubViewport.UPDATE_ONCE
				optical_zoom_updates += 1
		elif _zoom_vp != null:
			_zoom_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED
	else:
		optical_zoom_target_id = ""
		if _zoom_vp != null:
			_zoom_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED

	queue_redraw()


func _draw() -> void:
	if (not wall_active and not optical_zoom_active) or _snapshot.is_empty():
		last_pip_rect = Rect2()
		optical_zoom_rect = Rect2()
		return
	var vp := size
	if vp.x < 100.0 or vp.y < 100.0:
		return
	var hud_online: bool = bool(_snapshot.get("hud_bus_online", true))

	if wall_active:
		# 1. Synthetic 3D Wireframe Vision projection (rendered behind HUD when optics offline or SYNTHETIC_WIRE)
		if synthetic_active and hud_online and _main_camera != null and not _pose.is_empty():
			_draw_synthetic_wireframe_world(vp)
		# 2. Compact panoramic wall class & feed status pill
		if hud_online:
			_draw_wall_badge(vp)
		# 3. Starboard/Port AFT RETRO-CAM / DOCK CAM 24 Hz PiP inset
		if aft_cam_visible and hud_online and not _right_drawer_open:
			_draw_aft_cam_inset(vp)
		else:
			last_pip_rect = Rect2()
	else:
		last_pip_rect = Rect2()

	# 4. Sprint 81 (ADR-075): 4x / 12x Optical Target Zoom telephoto PIP
	if optical_zoom_active and hud_online and not _right_drawer_open:
		_draw_optical_zoom_inset(vp)
	else:
		optical_zoom_rect = Rect2()


func _draw_wall_badge(vp: Vector2) -> void:
	var tag_col := EMERALD
	var label_txt := ""
	if bridge_class == "LARGE_CIC":
		if optics_status in ["OFFLINE", "DESTROYED"]:
			tag_col = CORAL
			label_txt = "ARMORED CIC · OPTICS %s · SYNTHETIC WIREFRAME FALLBACK · REPAIR VIA [F6] OR 'patch optics_cam'" % optics_status
		elif optics_status == "DEGRADED":
			tag_col = AMBER
			label_txt = "ARMORED CIC · OPTICS DEGRADED · SENSOR FUSION · %s [ALT+C]" % _mode_short(effective_mode)
		elif effective_mode == "SYNTHETIC_WIRE":
			tag_col = TEAL
			label_txt = "ARMORED CIC · SYNTHETIC WIREFRAME MODE · PRESS [ALT+C] FOR OPTICAL FEED"
		else:
			tag_col = TEAL if effective_mode != "FWD_OPTICAL" else EMERALD
			label_txt = "WINDOWLESS ARMORED CIC · PANORAMIC WALL: %s [ALT+C]" % _mode_short(effective_mode)
	else:
		if optics_status in ["OFFLINE", "DESTROYED"]:
			tag_col = CORAL
			label_txt = "BLAST SHUTTERS CLOSED · OPTICS %s · SYNTHETIC WIREFRAME FALLBACK" % optics_status
		else:
			tag_col = AMBER
			label_txt = "BLAST ARMOR SHUTTERS CLOSED · SYNTH OLED: %s [ALT+B / ALT+C]" % _mode_short(effective_mode)

	# Draw subtle OLED panoramic wall corner framing ticks on LARGE_CIC or shuttered MEDIUM_DECK
	var frame_col := Color(tag_col.r, tag_col.g, tag_col.b, 0.36)
	var m_top: float = 114.0
	var m_bot: float = vp.y - 224.0
	var m_l: float = 310.0 if vp.x >= 1200.0 else 28.0
	var m_r: float = vp.x - (360.0 if vp.x >= 1200.0 else 28.0)
	var tick_len: float = 18.0
	draw_line(Vector2(m_l, m_top), Vector2(m_l + tick_len, m_top), frame_col, 1.5, true)
	draw_line(Vector2(m_l, m_top), Vector2(m_l, m_top + tick_len), frame_col, 1.5, true)
	draw_line(Vector2(m_r, m_top), Vector2(m_r - tick_len, m_top), frame_col, 1.5, true)
	draw_line(Vector2(m_r, m_top), Vector2(m_r, m_top + tick_len), frame_col, 1.5, true)
	draw_line(Vector2(m_l, m_bot), Vector2(m_l + tick_len, m_bot), frame_col, 1.5, true)
	draw_line(Vector2(m_l, m_bot), Vector2(m_l, m_bot - tick_len), frame_col, 1.5, true)
	draw_line(Vector2(m_r, m_bot), Vector2(m_r - tick_len, m_bot), frame_col, 1.5, true)
	draw_line(Vector2(m_r, m_bot), Vector2(m_r, m_bot - tick_len), frame_col, 1.5, true)

	# Centered status pill cleanly positioned right above bottom dashboard (100% overlap-free in all modes!)
	var text_w: float = _font.get_string_size(label_txt, HORIZONTAL_ALIGNMENT_LEFT, -1, 11).x
	var bw: float = minf(vp.x - 160.0, text_w + 30.0)
	var bx: float = (vp.x - bw) * 0.5
	var by: float = vp.y - 246.0
	var rect := Rect2(bx, by, bw, 24.0)
	draw_rect(rect, Color(0.03, 0.05, 0.09, 0.92), true)
	draw_rect(rect, Color(tag_col.r, tag_col.g, tag_col.b, 0.85), false, 1.4)
	draw_circle(Vector2(bx + 11.0, by + 12.0), 3.6, tag_col)
	draw_string(_font, Vector2(bx + 21.0, by + 16.0), label_txt, HORIZONTAL_ALIGNMENT_LEFT, bw - 26.0, 11, tag_col)


func _draw_synthetic_wireframe_world(vp: Vector2) -> void:
	# 1. Inertial 3D equatorial horizon ring + cardinal meridian lines projected through primary camera
	var ring_col := Color(0.32, 0.88, 1.0, 0.62)
	var segs: int = 36
	var radius_m: float = 240.0
	var prev_pt := Vector2.ZERO
	var prev_ok: bool = false
	for i in range(segs + 1):
		var ang: float = TAU * float(i % segs) / float(segs)
		var wpt := Vector3(cos(ang) * radius_m, 0.0, sin(ang) * radius_m)
		var behind: bool = _main_camera.is_position_behind(wpt)
		if not behind:
			var spt := _main_camera.unproject_position(wpt)
			if prev_ok and spt.distance_to(prev_pt) < vp.x * 0.65:
				draw_line(prev_pt, spt, ring_col, 1.6, true)
			prev_pt = spt
			prev_ok = true
		else:
			prev_ok = false

	# Subtle +25 / -25 deg elevation wireframe rings
	for elev_deg in [-25.0, 25.0]:
		var er := deg_to_rad(elev_deg)
		var r_xz := cos(er) * radius_m
		var ry := sin(er) * radius_m
		var e_col := Color(0.24, 0.72, 0.88, 0.34)
		prev_ok = false
		for i in range(25):
			var ang2: float = TAU * float(i % 24) / 24.0
			var wpt2 := Vector3(cos(ang2) * r_xz, ry, sin(ang2) * r_xz)
			if not _main_camera.is_position_behind(wpt2):
				var spt2 := _main_camera.unproject_position(wpt2)
				if prev_ok and spt2.distance_to(prev_pt) < vp.x * 0.65:
					draw_line(prev_pt, spt2, e_col, 1.2, true)
				prev_pt = spt2
				prev_ok = true
			else:
				prev_ok = false

	# 2. Wireframe 3D Docking Berth Corridor Tunnel (4 receding emerald rings along approach axis)
	var ship_pos := _to_vec3(_snapshot.get("position_m", [0.0, 0.0, 0.0]))
	var ship_g := _sim_to_godot(ship_pos)
	var berth_raw: Variant = _snapshot.get("berth_position_m")
	if berth_raw is Array and (berth_raw as Array).size() == 3:
		var bp_g := _sim_to_godot(_to_vec3(berth_raw)) - ship_g
		var b_fwd := Vector3(0.0, 0.0, 1.0)
		var b_tr: Dictionary = (_snapshot.get("tracks", {}) as Dictionary).get(str(_snapshot.get("berth_id", "")), {}) if _snapshot.get("tracks") is Dictionary else {}
		if b_tr.get("forward_world") is Array and (b_tr.get("forward_world") as Array).size() == 3:
			b_fwd = _sim_to_godot(_to_vec3(b_tr.get("forward_world"))).normalized()
		var b_up := Vector3.UP if absf(b_fwd.dot(Vector3.UP)) < 0.95 else Vector3.RIGHT
		var b_right := b_fwd.cross(b_up).normalized()
		b_up = b_right.cross(b_fwd).normalized()
		for ri in range(4):
			var d_off: float = float(ri) * 18.0
			var r_gate: float = 4.5 + float(ri) * 2.2
			var center_g := bp_g + b_fwd * d_off
			var g_col := Color(0.28, 0.96, 0.64, clampf(0.76 - float(ri) * 0.14, 0.25, 0.80))
			_draw_wire_ring_3d(center_g, b_right, b_up, r_gate, 12, g_col)

	# 3. Wireframe 3D Beacon & Contact Octahedrons + Velocity Tails
	var tracks_v: Variant = _snapshot.get("tracks")
	if tracks_v is Dictionary:
		var tracks: Dictionary = tracks_v
		for cid in tracks:
			var tr_v: Variant = tracks[cid]
			if not (tr_v is Dictionary):
				continue
			var tr: Dictionary = tr_v
			if bool(tr.get("lost", false)) or not (tr.get("position_m") is Array):
				continue
			var rel_g := _sim_to_godot(_to_vec3(tr["position_m"]) - ship_pos)
			var dist_m: float = rel_g.length()
			if dist_m < 1.0:
				continue
			# Clamp projection distance to 1800m while preserving true bearing so far targets stay sharp
			var proj_pos := rel_g if dist_m <= 1800.0 else rel_g.normalized() * 1800.0
			if _main_camera.is_position_behind(proj_pos):
				continue
			var spt_c := _main_camera.unproject_position(proj_pos)
			if spt_c.x < 16.0 or spt_c.x > vp.x - 16.0 or spt_c.y < 16.0 or spt_c.y > vp.y - 16.0:
				continue
			var is_hostile: bool = bool(tr.get("hostile", false))
			var kind_s := str(tr.get("kind", "contact"))
			var c_col := CORAL if is_hostile else (EMERALD if kind_s == "berth" else TEAL)
			var box_r: float = clampf(16.0 - log(maxf(10.0, dist_m)) * 1.4, 7.0, 18.0)
			# Crisp wireframe diamond + inner cross
			var pts := PackedVector2Array([
				spt_c + Vector2(0.0, -box_r),
				spt_c + Vector2(box_r, 0.0),
				spt_c + Vector2(0.0, box_r),
				spt_c + Vector2(-box_r, 0.0),
				spt_c + Vector2(0.0, -box_r),
			])
			draw_polyline(pts, c_col, 1.4, true)
			draw_line(spt_c + Vector2(-box_r * 0.45, 0.0), spt_c + Vector2(box_r * 0.45, 0.0), c_col, 1.0, true)
			draw_line(spt_c + Vector2(0.0, -box_r * 0.45), spt_c + Vector2(0.0, box_r * 0.45), c_col, 1.0, true)
			var rng_str := "%.1fkm" % (dist_m / 1000.0) if dist_m >= 1000.0 else "%.0fm" % dist_m
			draw_string(_font, spt_c + Vector2(box_r + 5.0, 4.0), "%s · %s" % [str(cid).to_upper(), rng_str], HORIZONTAL_ALIGNMENT_LEFT, 160.0, 9, c_col)


func _draw_wire_ring_3d(center: Vector3, axis_a: Vector3, axis_b: Vector3, radius: float, segs: int, col: Color) -> void:
	var prev := Vector2.ZERO
	var ok := false
	for i in range(segs + 1):
		var a := TAU * float(i % segs) / float(segs)
		var p3 := center + (axis_a * cos(a) + axis_b * sin(a)) * radius
		if _main_camera.is_position_behind(p3):
			ok = false
			continue
		var p2 := _main_camera.unproject_position(p3)
		if ok and p2.distance_to(prev) < 600.0:
			draw_line(prev, p2, col, 1.35, true)
		prev = p2
		ok = true


func _draw_aft_cam_inset(vp: Vector2) -> void:
	# Place cleanly in the 100% open lower-port bay right below OrientationGhostPiP and left of center reticle
	# (zero overlap with HelmNav on far left, HelmPlot on far right, center reticle, or bottom dashboard!)
	var compact: bool = vp.y < 840.0
	var pw: float = 236.0 if compact else 284.0
	var ph: float = 126.0 if compact else 168.0
	var px: float = 316.0 if vp.x >= 1200.0 else 28.0
	var py: float = vp.y - 252.0 - ph
	var outer := Rect2(px, py, pw, ph)
	last_pip_rect = outer

	var accent := AMBER if aft_cam_auto else (EMERALD if effective_mode == "DOCK_CAM" else TEAL)
	draw_rect(outer, Color(0.03, 0.05, 0.08, 0.94), true)
	draw_rect(outer, accent, false, 1.6)

	var feed_rect := Rect2(px + 4.0, py + 22.0, pw - 8.0, ph - 42.0)
	if not synthetic_active and _aft_vp != null:
		var tex := _aft_vp.get_texture()
		if tex != null:
			draw_texture_rect(tex, feed_rect, false)
		else:
			draw_rect(feed_rect, Color(0.02, 0.04, 0.07, 1.0), true)
	else:
		draw_rect(feed_rect, Color(0.02, 0.04, 0.08, 1.0), true)

	# Subtle OLED reticle & boresight crosshair inside feed
	var fc := feed_rect.get_center()
	var rc := Color(accent.r, accent.g, accent.b, 0.65)
	draw_line(fc + Vector2(-18.0, 0.0), fc + Vector2(-5.0, 0.0), rc, 1.2, true)
	draw_line(fc + Vector2(5.0, 0.0), fc + Vector2(18.0, 0.0), rc, 1.2, true)
	draw_line(fc + Vector2(0.0, -14.0), fc + Vector2(0.0, -4.0), rc, 1.2, true)
	draw_line(fc + Vector2(0.0, 4.0), fc + Vector2(0.0, 14.0), rc, 1.2, true)
	draw_arc(fc, 11.0, 0.0, TAU, 24, Color(rc.r, rc.g, rc.b, 0.42), 1.0, true)

	# Top bezel header
	var hdr := "DOCK COLLAR CAM · 24Hz" if effective_mode == "DOCK_CAM" else (
		"AFT RETRO-CAM [AUTO · TAIL-FIRST]" if aft_cam_auto else "AFT RETRO-CAM · 24Hz [-NOSE]"
	)
	draw_rect(Rect2(px + 2.0, py + 2.0, pw - 4.0, 18.0), Color(0.05, 0.08, 0.13, 0.96), true)
	draw_circle(Vector2(px + 10.0, py + 11.0), 3.0, accent)
	draw_string(_font, Vector2(px + 18.0, py + 15.0), hdr, HORIZONTAL_ALIGNMENT_LEFT, pw - 24.0, 9, accent)

	# Bottom telemetry strip
	var ng: Dictionary = _snapshot.get("nav_guidance", {}) if _snapshot.get("nav_guidance") is Dictionary else {}
	var spd := float(ng.get("speed_mps", 0.0))
	var stop_m := float(ng.get("stop_distance_m", 0.0))
	var ftr := "SPD %.1fm/s · STOP %.0fm · [ALT+C]" % [spd, stop_m]
	draw_rect(Rect2(px + 2.0, py + ph - 18.0, pw - 4.0, 16.0), Color(0.04, 0.06, 0.10, 0.96), true)
	draw_string(_font, Vector2(px + 8.0, py + ph - 5.0), ftr, HORIZONTAL_ALIGNMENT_LEFT, pw - 14.0, 9, INK)


func _draw_optical_zoom_inset(vp: Vector2) -> void:
	# Sprint 81 (ADR-075): 4x / 12x Optical Target Zoom telephoto PIP
	# Positioned in the open starboard Target Intel column cleanly below TGT SUBS and
	# strictly clear of Braking Ladder, OrientationGhostPiP, center reticle, CIC Holotable & Weapons Hotbar!
	var compact: bool = vp.y < 840.0
	var pw: float = 214.0 if compact else 284.0
	var ph: float = 122.0 if compact else 164.0
	var px: float = (vp.x - 324.0 - pw) if vp.x >= 1200.0 else (vp.x - 28.0 - pw)
	var clear_bottom: float = 304.0 if compact else 436.0
	var py: float = maxf(306.0 if compact else 320.0, vp.y - clear_bottom - ph)
	var outer := Rect2(px, py, pw, ph)
	optical_zoom_rect = outer

	var is_offline := optics_status in ["OFFLINE", "DESTROYED"]
	var accent := CORAL if is_offline else (AMBER if optical_zoom_level >= 12 else TEAL)
	draw_rect(outer, Color(0.025, 0.042, 0.072, 0.94), true)
	draw_rect(outer, accent, false, 1.6)

	var feed_rect := Rect2(px + 4.0, py + 20.0, pw - 8.0, ph - 38.0)
	if not is_offline and _zoom_vp != null:
		var tex := _zoom_vp.get_texture()
		if tex != null:
			draw_texture_rect(tex, feed_rect, false)
		else:
			draw_rect(feed_rect, Color(0.02, 0.035, 0.06, 1.0), true)
	else:
		draw_rect(feed_rect, Color(0.04, 0.02, 0.025, 1.0), true)
		draw_string(_font, feed_rect.get_center() + Vector2(-58.0, 4.0), "OPTICS %s" % optics_status, HORIZONTAL_ALIGNMENT_LEFT, 140.0, 10, CORAL)

	# Precision telephoto mil-dot rangefinder reticle & corner brackets
	var fc := feed_rect.get_center()
	var rc := Color(accent.r, accent.g, accent.b, 0.72)
	draw_line(fc + Vector2(-26.0, 0.0), fc + Vector2(-8.0, 0.0), rc, 1.1, true)
	draw_line(fc + Vector2(8.0, 0.0), fc + Vector2(26.0, 0.0), rc, 1.1, true)
	draw_line(fc + Vector2(0.0, -18.0), fc + Vector2(0.0, -6.0), rc, 1.1, true)
	draw_line(fc + Vector2(0.0, 6.0), fc + Vector2(0.0, 18.0), rc, 1.1, true)
	for tick_x in [-18.0, -12.0, 12.0, 18.0]:
		draw_line(fc + Vector2(tick_x, -2.5), fc + Vector2(tick_x, 2.5), rc, 1.0, true)
	draw_arc(fc, 15.0, 0.0, TAU, 28, Color(rc.r, rc.g, rc.b, 0.40), 1.0, true)

	# Header & Fog-of-War safe target telemetry footer
	var tgt_name := ReadoutLabels.contact_name(optical_zoom_target_id) if not optical_zoom_target_id.is_empty() else "FORWARD BORESIGHT"
	var hdr := "OPTICAL %d× · %s" % [optical_zoom_level, tgt_name]
	draw_rect(Rect2(px + 2.0, py + 2.0, pw - 4.0, 17.0), Color(0.045, 0.072, 0.12, 0.96), true)
	draw_circle(Vector2(px + 9.0, py + 10.5), 2.8, accent)
	draw_string(_font, Vector2(px + 16.0, py + 14.0), hdr, HORIZONTAL_ALIGNMENT_LEFT, pw - 22.0, 9, accent)

	var ftr := "NO TRACK · [ALT+Z]"
	var tracks_v: Variant = _snapshot.get("tracks")
	if not optical_zoom_target_id.is_empty() and tracks_v is Dictionary and (tracks_v as Dictionary).get(optical_zoom_target_id) is Dictionary:
		var tr: Dictionary = (tracks_v as Dictionary)[optical_zoom_target_id]
		var rng_m := float(tr.get("range_m", 0.0))
		var rng_s := "%.2fkm" % (rng_m / 1000.0) if rng_m >= 1000.0 else "%.0fm" % rng_m
		var hid_v: Variant = tr.get("hull_id", null)
		var hid_s := str(hid_v) if hid_v != null else ""
		if not hid_s.is_empty() and hid_s != "<null>":
			var hlen := float(ScaleRegistry.hull_spec(hid_s).length_m)
			var short_h := _short_hull_tag(hid_s)
			ftr = "%s · %s (%.0fm) · [ALT+Z]" % [rng_s, short_h, hlen]
		else:
			ftr = "%s · %s · [ALT+Z]" % [rng_s, str(tr.get("lock_quality", "COARSE")).to_upper()]
	draw_rect(Rect2(px + 2.0, py + ph - 17.0, pw - 4.0, 15.0), Color(0.035, 0.055, 0.095, 0.96), true)
	draw_string(_font, Vector2(px + 7.0, py + ph - 4.5), ftr, HORIZONTAL_ALIGNMENT_LEFT, pw - 12.0, 9, INK)


static func _short_hull_tag(hid: String) -> String:
	match hid.to_lower():
		"corvette_escort": return "MERIDIAN"
		"morrigan_patrol": return "VANGUARD"
		"kestrel_recon": return "KESTREL"
		"lab_courier": return "HESPER"
		"heavy_tug": return "TUG"
		"bastion_gunship": return "BASTION"
		_: return hid.to_upper().left(10)


static func _mode_short(mode: String) -> String:
	match mode.to_upper():
		"FWD_OPTICAL":
			return "FWD OPTICAL"
		"AFT_RETRO":
			return "AFT RETRO-CAM"
		"DOCK_CAM":
			return "DOCK CAM"
		"SYNTHETIC_WIRE":
			return "SYNTHETIC WIRE"
		_:
			return mode.to_upper()


static func _to_vec3(arr: Variant) -> Vector3:
	if arr is Array and (arr as Array).size() == 3:
		var a: Array = arr
		return Vector3(float(a[0]), float(a[1]), float(a[2]))
	return Vector3.ZERO


static func _sim_to_godot(v: Vector3) -> Vector3:
	return Vector3(-v.y, v.z, -v.x)
