extends Control

const Frame = preload("res://frame.gd")

const ZOOM_STEPS := [0.0, 5_000.0, 25_000.0, 100_000.0, 250_000.0]
const VIEW_MODES := ["ISO", "TOP", "SIDE"]

signal target_picked(target_id: String)
signal coord_picked(sim_pos: Vector3)

var zoom_idx := 0
var view_idx := 0
var selected_target_id := ""

var _viewport_box: SubViewportContainer
var _viewport: SubViewport
var _cam: Camera3D
var _root3d: Node3D
var _ship_arrow: MeshInstance3D
var _dynamic_root: Node3D
var _hud_lbl: Label
var _last_sig := ""
var _last_snapshot: Dictionary = {}
var _last_ship_pos_sim := Vector3.ZERO
var _last_scale_w := 0.001
var _pickable_pts: Dictionary = {}
var _cam_yaw := 0.606
var _cam_pitch := 0.614
var _custom_cam := false
var _dragging := false
var _drag_dist := 0.0


func _ready() -> void:
	custom_minimum_size = Vector2(316, 178)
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
	_viewport.size = Vector2i(316, 178)
	_viewport_box.add_child(_viewport)

	var env_node := WorldEnvironment.new()
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.013, 0.022, 0.044)
	env_node.environment = env
	_viewport.add_child(env_node)

	_cam = Camera3D.new()
	_viewport.add_child(_cam)
	_apply_camera_view()

	_root3d = Node3D.new()
	_viewport.add_child(_root3d)

	for r in [1.1, 2.2, 3.3]:
		var ring := TorusMesh.new()
		ring.inner_radius = r - 0.022
		ring.outer_radius = r
		ring.rings = 40
		ring.ring_segments = 4
		_add_unshaded(_root3d, ring, Vector3.ZERO, Color(0.22, 0.36, 0.56, 0.65))

	_add_unshaded_box(_root3d, Vector3(6.6, 0.015, 0.018), Vector3.ZERO, Color(0.20, 0.32, 0.50, 0.55))
	_add_unshaded_box(_root3d, Vector3(0.020, 0.015, 6.6), Vector3.ZERO, Color(0.20, 0.32, 0.50, 0.55))

	var cone := CylinderMesh.new()
	cone.top_radius = 0.0
	cone.bottom_radius = 0.14
	cone.height = 0.34
	_ship_arrow = MeshInstance3D.new()
	_ship_arrow.mesh = cone
	var smat := StandardMaterial3D.new()
	smat.albedo_color = Color("8de4dd")
	smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_ship_arrow.material_override = smat
	_root3d.add_child(_ship_arrow)

	_dynamic_root = Node3D.new()
	_root3d.add_child(_dynamic_root)

	_hud_lbl = Label.new()
	_hud_lbl.position = Vector2(7, 5)
	_hud_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_hud_lbl.add_theme_font_size_override("font_size", 10)
	_hud_lbl.add_theme_color_override("font_color", Color("ffb275"))
	_hud_lbl.text = "FLEET THEATER · AUTO · ISO"
	add_child(_hud_lbl)


func cycle_zoom() -> float:
	zoom_idx = (zoom_idx + 1) % ZOOM_STEPS.size()
	_last_sig = ""
	if not _last_snapshot.is_empty():
		update_map(_last_snapshot, selected_target_id)
	return ZOOM_STEPS[zoom_idx]


func cycle_view() -> String:
	view_idx = (view_idx + 1) % VIEW_MODES.size()
	_custom_cam = false
	_last_sig = ""
	_apply_camera_view()
	if not _last_snapshot.is_empty():
		update_map(_last_snapshot, selected_target_id)
	return VIEW_MODES[view_idx]


func pick_at(local_pos: Vector2) -> Dictionary:
	if _cam == null or _viewport == null:
		return {}
	var vp_sz := Vector2(_viewport.size)
	var vp_pos := local_pos
	if size.x > 1.0 and size.y > 1.0:
		vp_pos = Vector2(local_pos.x * vp_sz.x / size.x, local_pos.y * vp_sz.y / size.y)
	if not _pickable_pts.is_empty():
		var best_id := ""
		var best_d := 22.0
		for tid in _pickable_pts:
			var p3: Vector3 = _pickable_pts[tid]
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
	sim_pt = Vector3(snappedf(sim_pt.x, 25.0), snappedf(sim_pt.y, 25.0), snappedf(sim_pt.z, 25.0))
	coord_picked.emit(sim_pt)
	return {"kind": "coord", "position_m": [sim_pt.x, sim_pt.y, sim_pt.z]}


func _gui_input(event: InputEvent) -> void:
	if event is InputEventMouseButton:
		var mb := event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_LEFT:
			if mb.pressed:
				_dragging = true
				_drag_dist = 0.0
			else:
				var was_click := _dragging and _drag_dist < 5.0
				_dragging = false
				if was_click:
					pick_at(mb.position)
			accept_event()
		elif mb.pressed and (mb.button_index == MOUSE_BUTTON_WHEEL_UP or mb.button_index == MOUSE_BUTTON_WHEEL_DOWN):
			var delta := -1 if mb.button_index == MOUSE_BUTTON_WHEEL_UP else 1
			zoom_idx = posmod(zoom_idx + delta, ZOOM_STEPS.size())
			_last_sig = ""
			if not _last_snapshot.is_empty():
				update_map(_last_snapshot, selected_target_id)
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
		_refresh_hud_label(_last_snapshot)
		accept_event()


func _apply_camera_view() -> void:
	if _cam == null:
		return
	if _custom_cam:
		var cp := cos(_cam_pitch)
		var eye := Vector3(sin(_cam_yaw) * cp, sin(_cam_pitch), cos(_cam_yaw) * cp) * 6.4
		_cam.look_at_from_position(eye, Vector3.ZERO, Vector3.UP)
		return
	var mode: String = VIEW_MODES[view_idx]
	if mode == "TOP":
		_cam.look_at_from_position(Vector3(0.0, 6.8, 0.02), Vector3.ZERO, Vector3.FORWARD)
	elif mode == "SIDE":
		_cam.look_at_from_position(Vector3(6.6, 0.65, 0.0), Vector3.ZERO, Vector3.UP)
	else:
		_cam.look_at_from_position(Vector3(3.4, 4.2, 4.9), Vector3.ZERO, Vector3.UP)


func update_map(snapshot: Dictionary, sel_target: String = "") -> void:
	if snapshot.is_empty() or _dynamic_root == null:
		return
	if not sel_target.is_empty():
		selected_target_id = sel_target
	_last_snapshot = snapshot

	var ord_v: Variant = snapshot.get("c2_orders", [])
	var ally_v: Variant = snapshot.get("datalink_allies", {})
	var jam_v: Variant = snapshot.get("jamming_zones", [])
	var ord_cnt: int = (ord_v as Array).size() if ord_v is Array else 0
	var ally_cnt: int = (ally_v as Dictionary).size() if ally_v is Dictionary else 0
	var jam_cnt: int = (jam_v as Array).size() if jam_v is Array else 0
	var sig := "%s/%s/%s/%d/%d/%d/%d/%d/%s/%s" % [
		str(snapshot.get("epoch", "")), str(snapshot.get("ship_id", "")),
		str(snapshot.get("revision", -1)), zoom_idx, view_idx, int(_custom_cam),
		ord_cnt, ally_cnt + jam_cnt, selected_target_id, str(snapshot.get("tick", 0)),
	]
	if sig == _last_sig:
		return
	_last_sig = sig

	var pos_arr: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
	_last_ship_pos_sim = Vector3(float(pos_arr[0]), float(pos_arr[1]), float(pos_arr[2])) if pos_arr.size() == 3 else Vector3.ZERO
	var sp := Frame.to_godot(_last_ship_pos_sim)

	var q_arr: Array = snapshot.get("q", [1.0, 0.0, 0.0, 0.0])
	if q_arr.size() == 4:
		var q_g := Frame.orientation_to_godot(Frame.wire_orientation(q_arr)).normalized()
		_ship_arrow.quaternion = q_g * Quaternion(Vector3.RIGHT, -PI / 2.0)

	for child in _dynamic_root.get_children():
		child.queue_free()
	_pickable_pts.clear()

	var max_range := _resolve_range(snapshot, sp)
	var scale_w := 3.2 / max_range
	_last_scale_w = scale_w
	_last_snapshot["_fmap_range"] = max_range

	var node_map: Dictionary = {str(snapshot.get("ship_id", "")): Vector3.ZERO}

	# Gravity bodies
	var grav_v: Variant = snapshot.get("gravity_sources", [])
	if grav_v is Array:
		for g in grav_v:
			if g is Dictionary and float(g.get("mu", 0.0)) > 0.0 and g.get("position_m") is Array:
				var gpa: Array = g.position_m
				if gpa.size() == 3:
					var gp := (Frame.to_godot(Vector3(float(gpa[0]), float(gpa[1]), float(gpa[2]))) - sp) * scale_w
					if gp.length() <= 3.6:
						var r_vis := clampf(float(g.get("radius_m", 100.0)) * scale_w, 0.14, 1.8)
						var sm := SphereMesh.new()
						sm.radius = r_vis
						sm.height = r_vis * 2.0
						sm.radial_segments = 14
						sm.rings = 7
						_add_unshaded(_dynamic_root, sm, gp, Color(0.45, 0.58, 0.78, 0.65))
						var eq := TorusMesh.new()
						eq.inner_radius = r_vis * 1.06
						eq.outer_radius = r_vis * 1.12
						eq.rings = 22
						eq.ring_segments = 4
						_add_unshaded(_dynamic_root, eq, gp, Color("8de4dd"))

	# Tracks (hostiles, beacons/relays, passive IR bearings)
	var tracks_v: Variant = snapshot.get("tracks", {})
	var tracks: Dictionary = tracks_v if tracks_v is Dictionary else {}
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if bool(tr.get("bearing_only", false)) and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3:
			var bu: Array = tr.bearing_unit
			var b_dir := Frame.to_godot(Vector3(float(bu[0]), float(bu[1]), float(bu[2]))).normalized()
			var rcol := Color("fd826b") if (tr.get("hostile", false) or str(tr.get("emission_band", "")) == "TORCH") else Color("ffb275")
			_draw_segment(_dynamic_root, Vector3.ZERO, b_dir * 3.35, Color(rcol.r, rcol.g, rcol.b, 0.55), 0.022)
			continue
		if tr.get("lost", false) or not (tr.get("position_m") is Array):
			continue
		var tp: Array = tr.position_m
		if tp.size() != 3:
			continue
		var rp := (Frame.to_godot(Vector3(float(tp[0]), float(tp[1]), float(tp[2]))) - sp) * scale_w
		var clamped := rp.normalized() * 3.45 if rp.length() > 3.45 else rp
		node_map[str(tid)] = clamped
		_pickable_pts[str(tid)] = clamped
		var is_sel := (str(tid) == selected_target_id)
		var is_hostile := bool(tr.get("hostile", false))
		var pip_col := Color("f2ecdf") if is_sel else (Color("fd826b") if is_hostile else Color("ffb275"))
		_add_unshaded_box(_dynamic_root, Vector3.ONE * (0.20 if is_sel else 0.14), clamped, pip_col)

	# Allied datalink network (cyan optical laser, amber radio relay hop, grey occluded)
	if ally_v is Dictionary:
		for aid in ally_v:
			var ainfo: Variant = ally_v[aid]
			if not (ainfo is Dictionary):
				continue
			var lm := str(ainfo.get("link_mode", "OCCLUDED"))
			var ap_v: Variant = ainfo.get("position_m")
			if ap_v is Array and (ap_v as Array).size() == 3:
				var ap_a: Array = ap_v
				var ap_g := (Frame.to_godot(Vector3(float(ap_a[0]), float(ap_a[1]), float(ap_a[2]))) - sp) * scale_w
				var ap_c := ap_g.normalized() * 3.45 if ap_g.length() > 3.45 else ap_g
				node_map[str(aid)] = ap_c
				_pickable_pts[str(aid)] = ap_c
				var acol := Color("62f5a8") if lm == "OPTICAL_LASER" else Color("ffb275")
				_add_unshaded_box(_dynamic_root, Vector3.ONE * 0.18, ap_c, acol)
				if lm == "OPTICAL_LASER":
					_draw_segment(_dynamic_root, Vector3.ZERO, ap_c, Color(0.49, 0.91, 1.0, 0.80), 0.032)
				elif lm == "RADIO_RELAY":
					var rel_v: Variant = ainfo.get("relay_id")
					var rel_id := "" if rel_v == null else str(rel_v)
					if node_map.has(rel_id):
						var rel_p: Vector3 = node_map[rel_id]
						_draw_segment(_dynamic_root, Vector3.ZERO, rel_p, Color(1.0, 0.70, 0.46, 0.80), 0.030)
						_draw_segment(_dynamic_root, rel_p, ap_c, Color(1.0, 0.70, 0.46, 0.80), 0.030)
					else:
						_draw_segment(_dynamic_root, Vector3.ZERO, ap_c, Color(1.0, 0.70, 0.46, 0.55), 0.025)
			else:
				# Occluded ally marker at rim
				_add_unshaded_box(_dynamic_root, Vector3.ONE * 0.11, Vector3(3.25, 0.25, 0.0), Color("8892a6"))

	# Jamming bubbles (violet)
	if jam_v is Array:
		for j in jam_v:
			if j is Dictionary and j.get("position_m") is Array:
				var jp_a: Array = j.position_m
				if jp_a.size() == 3:
					var jp := (Frame.to_godot(Vector3(float(jp_a[0]), float(jp_a[1]), float(jp_a[2]))) - sp) * scale_w
					if jp.length() <= 3.6:
						var jr := clampf(float(j.get("radius_m", 6000.0)) * scale_w, 0.25, 1.6)
						var jring := TorusMesh.new()
						jring.inner_radius = maxf(0.18, jr - 0.025)
						jring.outer_radius = jr
						jring.rings = 32
						jring.ring_segments = 4
						_add_unshaded(_dynamic_root, jring, jp, Color(0.70, 0.48, 0.96, 0.75))

	# Active C2 squadron routes / holding ellipses / flank arcs / TOT countdown markers (gold)
	if ord_v is Array:
		for o in ord_v:
			if not (o is Dictionary):
				continue
			var ost := str(o.get("status", ""))
			if ost in ["OVERRIDDEN", "CANCELLED"]:
				continue
			var tgt_s := str(o.get("target_ship", ""))
			var p_from: Vector3 = node_map.get(tgt_s, Vector3.ZERO)
			var op_v: Variant = o.get("position_m")
			if op_v is Array and (op_v as Array).size() == 3:
				var op_a: Array = op_v
				var p_to := (Frame.to_godot(Vector3(float(op_a[0]), float(op_a[1]), float(op_a[2]))) - sp) * scale_w
				if p_to.length() > 3.45:
					p_to = p_to.normalized() * 3.45
				var ocol := Color("ffd166") if ost in ["PROPOSED", "ACCEPTED", "QUEUED"] else Color(1.0, 0.82, 0.40, 0.55)
				_draw_segment(_dynamic_root, p_from, p_to, ocol, 0.036)
				_add_unshaded_box(_dynamic_root, Vector3.ONE * 0.16, p_to, ocol, Vector3(0.7, 0.7, 0.0))
				if str(o.get("kind", "")) == "HOLD_ELLIPSE":
					var hring := TorusMesh.new()
					hring.inner_radius = 0.22
					hring.outer_radius = 0.25
					hring.rings = 22
					hring.ring_segments = 4
					_add_unshaded(_dynamic_root, hring, p_to, ocol)

	_refresh_hud_label(snapshot)


func _resolve_range(snapshot: Dictionary, sp: Vector3) -> float:
	if zoom_idx > 0:
		return ZOOM_STEPS[zoom_idx]
	var max_d := 2500.0
	var ally_v: Variant = snapshot.get("datalink_allies", {})
	if ally_v is Dictionary:
		for aid in ally_v:
			var ainfo: Variant = ally_v[aid]
			if ainfo is Dictionary and ainfo.get("position_m") is Array and (ainfo.position_m as Array).size() == 3:
				var ap: Array = ainfo.position_m
				var da := (Frame.to_godot(Vector3(float(ap[0]), float(ap[1]), float(ap[2]))) - sp).length() * 1.25
				max_d = maxf(max_d, da)
	var tracks_v: Variant = snapshot.get("tracks", {})
	if tracks_v is Dictionary:
		for tid in tracks_v:
			var tr: Dictionary = tracks_v[tid]
			if not tr.get("lost", false) and tr.get("position_m") is Array and (tr.position_m as Array).size() == 3:
				var tp: Array = tr.position_m
				var dt := (Frame.to_godot(Vector3(float(tp[0]), float(tp[1]), float(tp[2]))) - sp).length() * 1.2
				if dt <= 250_000.0:
					max_d = maxf(max_d, dt)
	return clampf(max_d, 2500.0, 250_000.0)


func _refresh_hud_label(snapshot: Dictionary) -> void:
	if _hud_lbl == null:
		return
	var r_m := float(snapshot.get("_fmap_range", 5000.0))
	var scale_s := ("AUTO %.1fkm" % [r_m / 1000.0]) if zoom_idx == 0 else ("%.0fkm" % [r_m / 1000.0])
	var vtag: String = "ORB" if _custom_cam else str(VIEW_MODES[view_idx])
	var cur_tick := int(snapshot.get("tick", 0))
	var tot_txt := ""
	var ord_v: Variant = snapshot.get("c2_orders", [])
	if ord_v is Array:
		var best_rem := -1.0
		for o in ord_v:
			if o is Dictionary and str(o.get("kind", "")) == "TOT_SALVO" and str(o.get("status", "")) in ["ACCEPTED", "PROPOSED", "QUEUED"]:
				var tt_v: Variant = o.get("tot_tick")
				if tt_v != null:
					var rem_s := maxf(0.0, float(int(tt_v) - cur_tick) / 60.0)
					if best_rem < 0.0 or rem_s < best_rem:
						best_rem = rem_s
		if best_rem >= 0.0:
			tot_txt = " · TOT T-%.1fs" % best_rem
	_hud_lbl.text = "THEATER %s · %s%s" % [scale_s, vtag, tot_txt]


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
