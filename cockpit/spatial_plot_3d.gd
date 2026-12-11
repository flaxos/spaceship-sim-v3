extends Control

const Frame = preload("res://frame.gd")

const ZOOM_STEPS := [0.0, 1_000.0, 5_000.0, 25_000.0, 100_000.0, 250_000.0]
const VIEW_MODES := ["ISO", "TOP", "SIDE"]

signal target_picked(target_id: String)
signal coord_picked(sim_pos: Vector3, add_waypoint: bool)

var zoom_idx := 0
var view_idx := 0
var selected_target_id := ""

var _viewport_box: SubViewportContainer
var _viewport: SubViewport
var _cam: Camera3D
var _root3d: Node3D
var _ship_arrow: MeshInstance3D
var _vel_arrow: Node3D
var _vel_shaft: MeshInstance3D
var _dynamic_root: Node3D
var _hud_lbl: Label
var _last_sig := ""
var _last_snapshot: Dictionary = {}
var _last_ship_pos_sim := Vector3.ZERO
var _last_scale_w := 0.004
var _pickable_targets: Dictionary = {}
var _cam_yaw := 0.606
var _cam_pitch := 0.614
var _custom_cam := false
var _dragging := false
var _press_pos := Vector2.ZERO
var _drag_dist := 0.0
var _visible_cnt := 0


func _ready() -> void:
	custom_minimum_size = Vector2(276, 178)
	focus_mode = Control.FOCUS_NONE
	mouse_filter = Control.MOUSE_FILTER_STOP
	_viewport_box = SubViewportContainer.new()
	_viewport_box.stretch = true
	_viewport_box.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_viewport_box.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(_viewport_box)

	_viewport = SubViewport.new()
	_viewport.own_world_3d = true
	_viewport.transparent_bg = false
	_viewport.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	_viewport.size = Vector2i(276, 178)
	_viewport_box.add_child(_viewport)

	var env_node := WorldEnvironment.new()
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.014, 0.024, 0.048)
	env_node.environment = env
	_viewport.add_child(env_node)

	_cam = Camera3D.new()
	_viewport.add_child(_cam)
	_apply_camera_view()

	_root3d = Node3D.new()
	_viewport.add_child(_root3d)

	# Concentric CIC holotable range rings
	for r in [1.1, 2.2, 3.3]:
		var ring := TorusMesh.new()
		ring.inner_radius = r - 0.022
		ring.outer_radius = r
		ring.rings = 40
		ring.ring_segments = 4
		_add_unshaded(_root3d, ring, Vector3.ZERO, Color(0.22, 0.36, 0.56, 0.68))

	# Crosshairs on ecliptic plane (+000° North/+X -> -Z in Godot highlighted teal)
	_add_unshaded_box(_root3d, Vector3(6.6, 0.015, 0.018), Vector3.ZERO, Color(0.20, 0.32, 0.50, 0.60))
	_add_unshaded_box(_root3d, Vector3(0.022, 0.015, 3.3), Vector3(0.0, 0.0, -1.65), Color("62f5a8"))
	_add_unshaded_box(_root3d, Vector3(0.018, 0.015, 3.3), Vector3(0.0, 0.0, 1.65), Color(0.20, 0.32, 0.50, 0.60))

	# Own ship vector cone
	var cone := CylinderMesh.new()
	cone.top_radius = 0.0
	cone.bottom_radius = 0.14
	cone.height = 0.36
	_ship_arrow = MeshInstance3D.new()
	_ship_arrow.mesh = cone
	var smat := StandardMaterial3D.new()
	smat.albedo_color = Color("8de4dd")
	smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_ship_arrow.material_override = smat
	_root3d.add_child(_ship_arrow)

	# Live ship velocity vector indicator
	_vel_arrow = Node3D.new()
	_root3d.add_child(_vel_arrow)
	_vel_shaft = _add_unshaded_box(_vel_arrow, Vector3(0.035, 0.035, 1.0), Vector3(0.0, 0.0, -0.5), Color("7ce8ff"))

	_dynamic_root = Node3D.new()
	_root3d.add_child(_dynamic_root)

	_hud_lbl = Label.new()
	_hud_lbl.position = Vector2(7, 5)
	_hud_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_hud_lbl.add_theme_font_size_override("font_size", 10)
	_hud_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_hud_lbl.text = "SPATIAL PLOT · AUTO · ISO"
	add_child(_hud_lbl)


func cycle_zoom() -> float:
	zoom_idx = (zoom_idx + 1) % ZOOM_STEPS.size()
	_last_sig = ""
	return ZOOM_STEPS[zoom_idx]


func cycle_view() -> String:
	view_idx = (view_idx + 1) % VIEW_MODES.size()
	_custom_cam = false
	_last_sig = ""
	_apply_camera_view()
	return VIEW_MODES[view_idx]


func pick_at(local_pos: Vector2, as_waypoint: bool = false) -> Dictionary:
	if _cam == null or _viewport == null:
		return {}
	var vp_sz := Vector2(_viewport.size)
	var vp_pos := local_pos
	if size.x > 1.0 and size.y > 1.0:
		vp_pos = Vector2(local_pos.x * vp_sz.x / size.x, local_pos.y * vp_sz.y / size.y)
	if not as_waypoint and not _pickable_targets.is_empty():
		var best_id := ""
		var best_d := 22.0
		for tid in _pickable_targets:
			var p3: Vector3 = _pickable_targets[tid]
			if _cam.is_position_behind(p3):
				continue
			var d := _cam.unproject_position(p3).distance_to(vp_pos)
			if d < best_d:
				best_d = d
				best_id = str(tid)
		if not best_id.is_empty():
			selected_target_id = best_id
			target_picked.emit(best_id)
			return {"kind": "target", "target_id": best_id}
	var orig := _cam.project_ray_origin(vp_pos)
	var rdir := _cam.project_ray_normal(vp_pos)
	if absf(rdir.y) <= 1e-4:
		return {}
	var t := -orig.y / rdir.y
	if t <= 0.0:
		return {}
	var hit := orig + rdir * t
	if hit.length() > 3.45:
		hit = hit.normalized() * 3.45
	var sim_off := Vector3(-hit.z, -hit.x, hit.y) / maxf(1e-6, _last_scale_w)
	var sim_pt := _last_ship_pos_sim + sim_off
	sim_pt = Vector3(snappedf(sim_pt.x, 10.0), snappedf(sim_pt.y, 10.0), snappedf(sim_pt.z, 10.0))
	coord_picked.emit(sim_pt, as_waypoint)
	return {"kind": "coord", "position_m": [sim_pt.x, sim_pt.y, sim_pt.z], "add_waypoint": as_waypoint}


func _gui_input(event: InputEvent) -> void:
	if event is InputEventMouseButton:
		var mb := event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_LEFT:
			if mb.pressed:
				_dragging = true
				_press_pos = mb.position
				_drag_dist = 0.0
			else:
				var was_click := _dragging and _drag_dist < 5.0
				_dragging = false
				if was_click:
					pick_at(mb.position, mb.shift_pressed)
			accept_event()
		elif mb.button_index == MOUSE_BUTTON_RIGHT and mb.pressed:
			pick_at(mb.position, true)
			accept_event()
		elif mb.pressed and (mb.button_index == MOUSE_BUTTON_WHEEL_UP or mb.button_index == MOUSE_BUTTON_WHEEL_DOWN):
			var delta := -1 if mb.button_index == MOUSE_BUTTON_WHEEL_UP else 1
			zoom_idx = posmod(zoom_idx + delta, ZOOM_STEPS.size())
			_last_sig = ""
			if not _last_snapshot.is_empty():
				update_plot(_last_snapshot, selected_target_id)
			accept_event()
	elif event is InputEventMouseMotion and (_dragging or (event.button_mask & MOUSE_BUTTON_MASK_LEFT) != 0):
		var mm := event as InputEventMouseMotion
		_drag_dist += mm.relative.length()
		if _drag_dist < 5.0 and not _custom_cam:
			return
		if not _custom_cam:
			var m: String = VIEW_MODES[view_idx]
			if m == "TOP":
				_cam_yaw = 0.0
				_cam_pitch = 1.48
			elif m == "SIDE":
				_cam_yaw = PI * 0.5
				_cam_pitch = 0.10
			else:
				_cam_yaw = 0.606
				_cam_pitch = 0.614
			_custom_cam = true
		_cam_yaw -= mm.relative.x * 0.012
		_cam_pitch = clampf(_cam_pitch + mm.relative.y * 0.012, -1.35, 1.48)
		_apply_camera_view()
		_refresh_hud_label(float(_last_snapshot.get("_plot_max_range", 750.0)) if not _last_snapshot.is_empty() else 750.0)
		accept_event()


func _apply_camera_view() -> void:
	if _cam == null:
		return
	if _custom_cam:
		var cp := cos(_cam_pitch)
		var eye := Vector3(sin(_cam_yaw) * cp, sin(_cam_pitch), cos(_cam_yaw) * cp) * 6.2
		_cam.look_at_from_position(eye, Vector3.ZERO, Vector3.UP)
		return
	var mode: String = VIEW_MODES[view_idx]
	if mode == "TOP":
		_cam.look_at_from_position(Vector3(0.0, 6.8, 0.02), Vector3.ZERO, Vector3.FORWARD)
	elif mode == "SIDE":
		_cam.look_at_from_position(Vector3(6.6, 0.65, 0.0), Vector3.ZERO, Vector3.UP)
	else:
		_cam.look_at_from_position(Vector3(3.4, 4.2, 4.9), Vector3.ZERO, Vector3.UP)


func _refresh_hud_label(max_range: float) -> void:
	if _hud_lbl == null:
		return
	var scale_str := ("AUTO %.1fkm" % [max_range / 1000.0]) if zoom_idx == 0 else ("%.0fkm" % [max_range / 1000.0])
	var vtag: String = "ORB" if _custom_cam else str(VIEW_MODES[view_idx])
	_hud_lbl.text = "SPATIAL %s · %s · TRK %d" % [scale_str, vtag, _visible_cnt]


func update_plot(snapshot: Dictionary, sel_target: String = "") -> void:
	if snapshot.is_empty() or _dynamic_root == null:
		return
	if not sel_target.is_empty():
		selected_target_id = sel_target
	_last_snapshot = snapshot
	var pc_chk: Variant = snapshot.get("plotted_course")
	var pc_sig := ""
	if pc_chk is Dictionary:
		pc_sig = "%s/%s/%s/%d/%s" % [
			str(pc_chk.get("active", false)),
			str(pc_chk.get("hazard_body", "")),
			str(pc_chk.get("leg_index", 0)),
			(pc_chk.get("via_waypoints_m", []) as Array).size() if pc_chk.get("via_waypoints_m") is Array else 0,
			str(pc_chk.get("range_m", 0.0)),
		]
	var pend_v: Variant = snapshot.get("c2_pending_for_me", [])
	var pend_cnt: int = (pend_v as Array).size() if pend_v is Array else 0
	var ord_v: Variant = snapshot.get("c2_orders", [])
	var ord_cnt: int = (ord_v as Array).size() if ord_v is Array else 0
	var ping_ticks := int(snapshot.get("sensor_ping_ticks", 0))
	var sig := "%s/%s/%s/%s/%d/%d/%s/%d/%d/%d/%d" % [
		str(snapshot.get("epoch", "")),
		str(snapshot.get("sector_id", "")),
		str(snapshot.get("ship_id", "")),
		str(snapshot.get("revision", -1)),
		zoom_idx,
		view_idx,
		str(_custom_cam),
		(snapshot.get("gravity_sources", []) as Array).size() if snapshot.get("gravity_sources") is Array else 0,
		ping_ticks / 6 if ping_ticks > 0 else 0,
		pend_cnt,
		ord_cnt,
	] + "|" + selected_target_id + "|" + pc_sig
	if sig == _last_sig:
		return
	_last_sig = sig

	var pos_arr: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
	_last_ship_pos_sim = Vector3(float(pos_arr[0]), float(pos_arr[1]), float(pos_arr[2])) if pos_arr.size() == 3 else Vector3.ZERO
	var sp := Frame.to_godot(_last_ship_pos_sim)

	# Orient own ship cone
	var q_arr: Array = snapshot.get("q", [1.0, 0.0, 0.0, 0.0])
	if q_arr.size() == 4:
		var q_g := Frame.orientation_to_godot(Frame.wire_orientation(q_arr)).normalized()
		_ship_arrow.quaternion = q_g * Quaternion(Vector3.RIGHT, -PI / 2.0)

	# Velocity stem
	var vel_arr: Array = snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	if vel_arr.size() == 3 and _vel_arrow != null:
		var v_g := Frame.to_godot(Vector3(float(vel_arr[0]), float(vel_arr[1]), float(vel_arr[2])))
		var spd := v_g.length()
		if spd > 0.2:
			_vel_arrow.visible = true
			var dir := v_g / spd
			var q_v := Quaternion(Vector3.FORWARD, dir) if absf(dir.dot(Vector3.FORWARD)) < 0.999 else (Quaternion.IDENTITY if dir.z < 0.0 else Quaternion(Vector3.UP, PI))
			_vel_arrow.quaternion = q_v
			var vis_l := clampf(0.25 + spd * 0.025, 0.25, 1.8)
			_vel_shaft.scale = Vector3(1.0, 1.0, vis_l)
			_vel_shaft.position = Vector3(0.0, 0.0, -vis_l * 0.5)
		else:
			_vel_arrow.visible = false

	# Clear previous dynamic pips
	for child in _dynamic_root.get_children():
		child.queue_free()
	_pickable_targets.clear()

	var max_range := _resolve_range_scale(snapshot, sp)
	var scale_w := 3.2 / max_range
	_last_scale_w = scale_w

	# Beacon pip + vertical stem to plane
	var bp: Variant = snapshot.get("beacon_position_m")
	if bp is Array and bp.size() == 3:
		var b_g := (Frame.to_godot(Vector3(float(bp[0]), float(bp[1]), float(bp[2]))) - sp) * scale_w
		var b_clamped := b_g.normalized() * 3.45 if b_g.length() > 3.45 else b_g
		var bid := str(snapshot.get("beacon_id", ""))
		if not bid.is_empty():
			_pickable_targets[bid] = b_clamped
		_draw_contact_stem(b_g, Color("ffb275"), 0.17)

	# Visible tracks + elevation stems & passive IR BEARING_ONLY directional rays
	var tracks: Dictionary = snapshot.get("tracks", {})
	var visible_cnt := 0
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if bool(tr.get("bearing_only", false)) and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3:
			var bu: Array = tr.bearing_unit
			var b_g := Frame.to_godot(Vector3(float(bu[0]), float(bu[1]), float(bu[2]))).normalized()
			var bcol := Color("fd826b") if (tr.get("hostile", false) or str(tr.get("emission_band", "")) == "TORCH") else Color("ffb275")
			var ray_end := b_g * 3.3
			_draw_segment(_dynamic_root, Vector3.ZERO, ray_end, Color(bcol.r, bcol.g, bcol.b, 0.55), 0.024)
			_add_unshaded_box(_dynamic_root, Vector3.ONE * 0.13, ray_end, bcol, Vector3(0.7, 0.7, 0.0))
			continue
		if tr.get("lost", false) or not (tr.get("position_m") is Array):
			continue
		visible_cnt += 1
		var tp: Array = tr.position_m
		var rp := (Frame.to_godot(Vector3(float(tp[0]), float(tp[1]), float(tp[2]))) - sp) * scale_w
		var rp_clamped := rp.normalized() * 3.45 if rp.length() > 3.45 else rp
		_pickable_targets[str(tid)] = rp_clamped
		var is_sel := (str(tid) == selected_target_id)
		var is_gate := (str(tr.get("kind", "")) == "gate")
		var col := Color("f2ecdf") if is_sel else (Color("fd826b") if tr.get("hostile", false) else (Color("b3a1de") if is_gate else Color("ffb275")))
		_draw_contact_stem(rp, col, 0.22 if is_sel else 0.14)
		if is_gate and rp.length() <= 3.55:
			var gring := TorusMesh.new()
			gring.inner_radius = 0.14
			gring.outer_radius = 0.17
			gring.rings = 18
			gring.ring_segments = 4
			_add_unshaded(_dynamic_root, gring, rp, Color("b3a1de"))

	# Active LIDAR ping sweep ring expanding outward across holotable
	if ping_ticks > 0:
		var prog := 1.0 - clampf(float(ping_ticks) / 180.0, 0.0, 1.0)
		var ping_r := lerpf(0.28, 3.45, prog)
		var p_ring := TorusMesh.new()
		p_ring.inner_radius = maxf(0.18, ping_r - 0.04)
		p_ring.outer_radius = ping_r
		p_ring.rings = 48
		p_ring.ring_segments = 4
		_add_unshaded(_dynamic_root, p_ring, Vector3.ZERO, Color(0.49, 0.91, 1.0, 0.85))

	var pc: Variant = snapshot.get("plotted_course")
	var hazard_body_id := str(pc.get("hazard_body", "")) if (pc is Dictionary and pc.get("hazard_body") != null) else ""

	# Gravity bodies (planetoid spheres + equator rings + moving orbital trajectory rings)
	var gravs: Variant = snapshot.get("gravity_sources", [])
	if gravs is Array:
		var grav_by_id: Dictionary = {}
		for g0 in gravs:
			if g0 is Dictionary and g0.get("id") != null and g0.get("position_m") is Array:
				grav_by_id[str(g0.id)] = g0.position_m
		for g in gravs:
			if g is Dictionary and float(g.get("mu", 0.0)) > 0.0 and float(g.get("radius_m", 0.0)) > 0.0:
				var op_v: Variant = g.get("orbit_parent")
				var or_m := float(g.get("orbit_radius_m", 0.0))
				if op_v != null and or_m > 0.0 and grav_by_id.has(str(op_v)):
					var pp_arr: Array = grav_by_id[str(op_v)]
					if pp_arr.size() == 3:
						var p_g := (Frame.to_godot(Vector3(float(pp_arr[0]), float(pp_arr[1]), float(pp_arr[2]))) - sp) * scale_w
						var orb_vis := or_m * scale_w
						if orb_vis >= 0.22 and orb_vis <= 4.5 and p_g.length() <= 4.5:
							var orbit_ring := TorusMesh.new()
							orbit_ring.inner_radius = maxf(0.05, orb_vis - 0.015)
							orbit_ring.outer_radius = orb_vis + 0.015
							orbit_ring.rings = 48
							orbit_ring.ring_segments = 4
							_add_unshaded(_dynamic_root, orbit_ring, p_g, Color(0.55, 0.88, 0.86, 0.34))
				var gpa: Variant = g.get("position_m")
				if gpa is Array and gpa.size() == 3:
					var gp := (Frame.to_godot(Vector3(float(gpa[0]), float(gpa[1]), float(gpa[2]))) - sp) * scale_w
					if gp.length() <= 3.6:
						var is_haz := (not hazard_body_id.is_empty() and str(g.get("id", "")) == hazard_body_id)
						var r_vis := clampf(float(g.get("radius_m", 100.0)) * scale_w, 0.14, 2.2)
						var sm := SphereMesh.new()
						sm.radius = r_vis
						sm.height = r_vis * 2.0
						sm.radial_segments = 16
						sm.rings = 8
						var scol := Color(0.95, 0.42, 0.34, 0.72) if is_haz else Color(0.45, 0.58, 0.78, 0.65)
						_add_unshaded(_dynamic_root, sm, gp, scol)
						var eq := TorusMesh.new()
						eq.inner_radius = r_vis * 1.06
						eq.outer_radius = r_vis * 1.12
						eq.rings = 24
						eq.ring_segments = 4
						_add_unshaded(_dynamic_root, eq, gp, Color("fd826b") if is_haz else Color("8de4dd"))

	# Plotted course trajectory waypoints, intermediate vias & flip marker
	if pc is Dictionary:
		var vias: Variant = pc.get("via_waypoints_m")
		if vias is Array:
			for vwp in vias:
				if vwp is Array and vwp.size() == 3:
					var vg_p := (Frame.to_godot(Vector3(float(vwp[0]), float(vwp[1]), float(vwp[2]))) - sp) * scale_w
					if vg_p.length() <= 3.55:
						_draw_contact_stem(vg_p, Color("7ce8ff"), 0.16)
		var wps: Variant = pc.get("waypoints_m")
		if wps is Array and wps.size() >= 2:
			var active_c := bool(pc.get("active", false))
			var pts_g: Array[Vector3] = []
			for wp in wps:
				if wp is Array and wp.size() == 3:
					var vg := (Frame.to_godot(Vector3(float(wp[0]), float(wp[1]), float(wp[2]))) - sp) * scale_w
					if vg.length() > 3.5:
						vg = vg.normalized() * 3.5
					pts_g.push_back(vg)
			for i in range(pts_g.size() - 1):
				var leg_col := Color("fd826b") if not hazard_body_id.is_empty() else (Color("62f5a8") if i < 4 else Color("ffb275"))
				if not active_c:
					leg_col = Color(leg_col.r, leg_col.g, leg_col.b, 0.72)
				_draw_segment(_dynamic_root, pts_g[i], pts_g[i + 1], leg_col, 0.048)
			var dest_p := pts_g[pts_g.size() - 1]
			_draw_contact_stem(dest_p, Color("62f5a8"), 0.18)
			var dest_ring := TorusMesh.new()
			dest_ring.inner_radius = 0.18
			dest_ring.outer_radius = 0.22
			dest_ring.rings = 20
			dest_ring.ring_segments = 4
			_add_unshaded(_dynamic_root, dest_ring, dest_p, Color("62f5a8"))
		var fp: Variant = pc.get("flip_point_m")
		if fp is Array and fp.size() == 3 and str(pc.get("arrival_mode", "RENDEZVOUS")) != "FLYBY":
			var fg := (Frame.to_godot(Vector3(float(fp[0]), float(fp[1]), float(fp[2]))) - sp) * scale_w
			if fg.length() <= 3.5:
				_add_unshaded_box(_dynamic_root, Vector3.ONE * 0.18, fg, Color("ffb275"), Vector3(0.7, 0.7, 0.0))

	# Incoming / active Squadron C2 vectors (gold, distinct from green live burn)
	var self_sid := str(snapshot.get("ship_id", ""))
	var c2_items: Array = []
	if pend_v is Array:
		for po in pend_v:
			if po is Dictionary:
				c2_items.push_back(po)
	if ord_v is Array:
		for ao in ord_v:
			if ao is Dictionary and str(ao.get("target_ship", "")) == self_sid and str(ao.get("status", "")) == "ACCEPTED":
				c2_items.push_back(ao)
	for co in c2_items:
		var cp_v: Variant = co.get("position_m")
		if cp_v is Array and (cp_v as Array).size() == 3:
			var cp_a: Array = cp_v
			var cg := (Frame.to_godot(Vector3(float(cp_a[0]), float(cp_a[1]), float(cp_a[2]))) - sp) * scale_w
			var cg_c := cg.normalized() * 3.45 if cg.length() > 3.45 else cg
			var gold := Color("ffd166")
			_draw_segment(_dynamic_root, Vector3.ZERO, cg_c, Color(gold.r, gold.g, gold.b, 0.85), 0.040)
			_draw_contact_stem(cg_c, gold, 0.16)
			_add_unshaded_box(_dynamic_root, Vector3.ONE * 0.20, cg_c, gold, Vector3(0.7, 0.7, 0.0))

	_visible_cnt = visible_cnt
	_last_snapshot["_plot_max_range"] = max_range
	_refresh_hud_label(max_range)


func _resolve_range_scale(snapshot: Dictionary, sp: Vector3) -> float:
	if zoom_idx > 0:
		return ZOOM_STEPS[zoom_idx]
	var max_d := 750.0
	var bp: Variant = snapshot.get("beacon_position_m")
	if bp is Array and bp.size() == 3:
		max_d = maxf(max_d, (Frame.to_godot(Vector3(float(bp[0]), float(bp[1]), float(bp[2]))) - sp).length() * 1.25)
	var pc: Variant = snapshot.get("plotted_course")
	if pc is Dictionary:
		if pc.get("destination_m") is Array and pc.destination_m.size() == 3:
			var d: Array = pc.destination_m
			max_d = maxf(max_d, (Frame.to_godot(Vector3(float(d[0]), float(d[1]), float(d[2]))) - sp).length() * 1.25)
		if pc.get("via_waypoints_m") is Array:
			for vwp in pc.via_waypoints_m:
				if vwp is Array and vwp.size() == 3:
					max_d = maxf(max_d, (Frame.to_godot(Vector3(float(vwp[0]), float(vwp[1]), float(vwp[2]))) - sp).length() * 1.25)
	for tid in snapshot.get("tracks", {}):
		var tr: Dictionary = snapshot.tracks[tid]
		if not tr.get("lost", false) and tr.get("position_m") is Array and tr.position_m.size() == 3:
			var tp: Array = tr.position_m
			var d_t := (Frame.to_godot(Vector3(float(tp[0]), float(tp[1]), float(tp[2]))) - sp).length() * 1.2
			if d_t <= 250_000.0:
				max_d = maxf(max_d, d_t)
	var gravs: Variant = snapshot.get("gravity_sources")
	if gravs is Array:
		for g in gravs:
			if g is Dictionary and float(g.get("mu", 0.0)) > 0.0 and g.get("position_m") is Array and (g.position_m as Array).size() == 3:
				var gp: Array = g.position_m
				var d_g := ((Frame.to_godot(Vector3(float(gp[0]), float(gp[1]), float(gp[2]))) - sp).length() + float(g.get("orbit_radius_m", 0.0))) * 1.15
				if d_g <= 250_000.0:
					max_d = maxf(max_d, d_g)
	return clampf(max_d, 750.0, 250_000.0)


func _draw_contact_stem(mp: Vector3, col: Color, pip_size: float) -> void:
	var clamped := mp.normalized() * 3.45 if mp.length() > 3.45 else mp
	_add_unshaded_box(_dynamic_root, Vector3.ONE * pip_size, clamped, col)
	if absf(clamped.y) > 0.04:
		_add_unshaded_box(_dynamic_root, Vector3(0.02, absf(clamped.y), 0.02),
			Vector3(clamped.x, clamped.y * 0.5, clamped.z), Color(col.r, col.g, col.b, 0.45))
		_add_unshaded_box(_dynamic_root, Vector3(0.11, 0.015, 0.11),
			Vector3(clamped.x, 0.0, clamped.z), Color(col.r, col.g, col.b, 0.55))


func _draw_segment(parent: Node3D, a: Vector3, b: Vector3, col: Color, thickness: float) -> void:
	var diff := b - a
	var length := diff.length()
	if length <= 0.005:
		return
	var dir := diff / length
	var mid := (a + b) * 0.5
	var q_seg := Quaternion.IDENTITY if dir.y > 0.999 else (Quaternion(Vector3.RIGHT, PI) if dir.y < -0.999 else Quaternion(Vector3.UP, dir))
	var mi := MeshInstance3D.new()
	var box := BoxMesh.new()
	box.size = Vector3(thickness, length, thickness)
	mi.mesh = box
	mi.transform = Transform3D(Basis(q_seg), mid)
	var mat := StandardMaterial3D.new()
	mat.albedo_color = col
	if col.a < 0.99:
		mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mi.material_override = mat
	parent.add_child(mi)


func _add_unshaded(parent: Node3D, mesh: Mesh, pos: Vector3, col: Color) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.mesh = mesh
	mi.position = pos
	var mat := StandardMaterial3D.new()
	mat.albedo_color = col
	if col.a < 0.99:
		mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mi.material_override = mat
	parent.add_child(mi)
	return mi


func _add_unshaded_box(parent: Node3D, box_size: Vector3, pos: Vector3, col: Color, rot_euler: Vector3 = Vector3.ZERO) -> MeshInstance3D:
	var b := BoxMesh.new()
	b.size = box_size
	var mi := _add_unshaded(parent, b, pos, col)
	mi.rotation = rot_euler
	return mi
