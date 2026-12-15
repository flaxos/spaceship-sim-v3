extends Control

const ZOOM_STEPS := [5_000.0, 25_000.0, 100_000.0]
const VIEW_MODES := ["ISO", "TOP", "SIDE"]

signal contact_picked(target_id: String)

var zoom_idx := 1
var view_idx := 0
var selected_target_id := ""
var _viewport_box: SubViewportContainer
var _viewport: SubViewport
var _cam: Camera3D
var _root3d: Node3D
var _ir_halo: MeshInstance3D
var _ship_arrow: MeshInstance3D
var _tracks_root: Node3D
var _hud_lbl: Label
var _last_snapshot: Dictionary = {}
var _track_pts3d: Dictionary = {}
var _cam_yaw := 0.606
var _cam_pitch := 0.614
var _custom_cam := false
var _dragging := false
var _press_pos := Vector2.ZERO
var _drag_dist := 0.0
var _last_sig := ""


func _ready() -> void:
	custom_minimum_size = Vector2(308, 178)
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
	_viewport.size = Vector2i(308, 178)
	_viewport_box.add_child(_viewport)

	var env_node := WorldEnvironment.new()
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.015, 0.025, 0.05)
	env_node.environment = env
	_viewport.add_child(env_node)

	_cam = Camera3D.new()
	_viewport.add_child(_cam)
	_apply_camera_view()

	_root3d = Node3D.new()
	_viewport.add_child(_root3d)

	# Concentric holomap range rings (1.0, 2.2, 3.4 units)
	for r in [1.0, 2.2, 3.4]:
		var ring := TorusMesh.new()
		ring.inner_radius = r - 0.025
		ring.outer_radius = r
		ring.rings = 32
		ring.ring_segments = 4
		var mi := MeshInstance3D.new()
		mi.mesh = ring
		var rmat := StandardMaterial3D.new()
		rmat.albedo_color = Color(0.24, 0.38, 0.56, 0.7)
		rmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		mi.material_override = rmat
		_root3d.add_child(mi)

	var ship_cone := CylinderMesh.new()
	ship_cone.top_radius = 0.0
	ship_cone.bottom_radius = 0.14
	ship_cone.height = 0.36
	_ship_arrow = MeshInstance3D.new()
	_ship_arrow.mesh = ship_cone
	_ship_arrow.rotation.x = -PI / 2.0
	var smat := StandardMaterial3D.new()
	smat.albedo_color = Color("8de4dd")
	smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_ship_arrow.material_override = smat
	_root3d.add_child(_ship_arrow)

	var halo_mesh := SphereMesh.new()
	halo_mesh.radius = 1.0
	halo_mesh.height = 2.0
	_ir_halo = MeshInstance3D.new()
	_ir_halo.mesh = halo_mesh
	var hmat := StandardMaterial3D.new()
	hmat.albedo_color = Color(1.0, 0.68, 0.42, 0.16)
	hmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	hmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_ir_halo.material_override = hmat
	_root3d.add_child(_ir_halo)

	_tracks_root = Node3D.new()
	_root3d.add_child(_tracks_root)

	_hud_lbl = Label.new()
	_hud_lbl.position = Vector2(7, 5)
	_hud_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_hud_lbl.add_theme_font_size_override("font_size", 10)
	_hud_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_hud_lbl.text = "3D HOLOMAP · 25 km · ISO"
	add_child(_hud_lbl)


func cycle_zoom() -> float:
	zoom_idx = (zoom_idx + 1) % ZOOM_STEPS.size()
	_last_sig = ""
	if not _last_snapshot.is_empty():
		update_map(_last_snapshot, selected_target_id)
	elif _hud_lbl != null:
		_hud_lbl.text = "3D HOLOMAP · %.0f km · %s" % [ZOOM_STEPS[zoom_idx] / 1000.0, VIEW_MODES[view_idx]]
	return ZOOM_STEPS[zoom_idx]


func cycle_view() -> String:
	view_idx = (view_idx + 1) % VIEW_MODES.size()
	_custom_cam = false
	_last_sig = ""
	_apply_camera_view()
	if not _last_snapshot.is_empty():
		update_map(_last_snapshot, selected_target_id)
	return VIEW_MODES[view_idx]


func pick_at(local_pos: Vector2) -> String:
	if _cam == null or _viewport == null or _track_pts3d.is_empty():
		return ""
	var vp_sz := Vector2(_viewport.size)
	var vp_pos := local_pos
	if size.x > 1.0 and size.y > 1.0:
		vp_pos = Vector2(local_pos.x * vp_sz.x / size.x, local_pos.y * vp_sz.y / size.y)
	var best_id := ""
	var best_dist := 22.0
	for tid in _track_pts3d:
		var p3: Vector3 = _track_pts3d[tid]
		if _cam.is_position_behind(p3):
			continue
		var proj := _cam.unproject_position(p3)
		var d := proj.distance_to(vp_pos)
		if d < best_dist:
			best_dist = d
			best_id = str(tid)
	if not best_id.is_empty():
		selected_target_id = best_id
		contact_picked.emit(best_id)
	return best_id


func _gui_input(event: InputEvent) -> void:
	if event is InputEventMouseButton:
		var mb := event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_LEFT:
			if mb.pressed:
				_dragging = true
				_press_pos = mb.position
				_drag_dist = 0.0
			else:
				var was_click := _dragging and _drag_dist < 6.0
				_dragging = false
				if was_click:
					pick_at(mb.position)
			accept_event()
		elif mb.pressed and (mb.button_index == MOUSE_BUTTON_WHEEL_UP or mb.button_index == MOUSE_BUTTON_WHEEL_DOWN):
			var delta := -1 if mb.button_index == MOUSE_BUTTON_WHEEL_UP else 1
			zoom_idx = posmod(zoom_idx + delta, ZOOM_STEPS.size())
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
		if not _last_snapshot.is_empty():
			update_map(_last_snapshot, selected_target_id)
		accept_event()


func _apply_camera_view() -> void:
	if _cam == null:
		return
	if _custom_cam:
		var cp := cos(_cam_pitch)
		var eye := Vector3(sin(_cam_yaw) * cp, sin(_cam_pitch), cos(_cam_yaw) * cp) * 6.8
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
	if snapshot.is_empty() or _tracks_root == null:
		return
	_last_snapshot = snapshot
	if not sel_target.is_empty():
		selected_target_id = sel_target
	var rev_v := int(snapshot.get("revision", -1))
	var sig := "%d|%d|%d|%d|%s|%d" % [rev_v, zoom_idx, view_idx, 1 if _custom_cam else 0, selected_target_id, snapshot.hash()]
	if sig == _last_sig:
		return
	_last_sig = sig
	var max_range: float = ZOOM_STEPS[zoom_idx]
	var scale_world := 3.4 / max_range
	var q_arr: Array = snapshot.get("q", [1.0, 0.0, 0.0, 0.0])
	if q_arr.size() == 4:
		var q_g := Quaternion(-float(q_arr[2]), float(q_arr[3]), -float(q_arr[1]), float(q_arr[0])).normalized()
		_ship_arrow.quaternion = q_g * Quaternion(Vector3.RIGHT, -PI / 2.0)

	var ir_kw := float(snapshot.get("ir_signature_kw", 1.0))
	var ir_rad := clampf(0.16 + ir_kw * 0.015, 0.16, 1.35)
	_ir_halo.scale = Vector3.ONE * ir_rad

	for child in _tracks_root.get_children():
		child.queue_free()
	_track_pts3d.clear()

	var ship_p: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
	var sp := Vector3(-float(ship_p[1]), float(ship_p[2]), -float(ship_p[0])) if ship_p.size() == 3 else Vector3.ZERO
	var tracks: Dictionary = snapshot.get("tracks", {})
	var active_count := 0
	var brg_count := 0
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if bool(tr.get("bearing_only", false)) and tr.get("bearing_unit") is Array and (tr.bearing_unit as Array).size() == 3:
			brg_count += 1
			var bu: Array = tr.bearing_unit
			var b_dir := Vector3(-float(bu[1]), float(bu[2]), -float(bu[0])).normalized()
			var r_end := b_dir * 3.45
			var ray := MeshInstance3D.new()
			var rb := BoxMesh.new()
			rb.size = Vector3(0.025, 3.45, 0.025)
			ray.mesh = rb
			var r_q := Quaternion.IDENTITY if b_dir.y > 0.999 else (Quaternion(Vector3.RIGHT, PI) if b_dir.y < -0.999 else Quaternion(Vector3.UP, b_dir))
			ray.transform = Transform3D(Basis(r_q), r_end * 0.5)
			var rmat := StandardMaterial3D.new()
			var rcol := Color("fd826b") if (tr.get("hostile", false) or str(tr.get("emission_band", "")) == "TORCH") else Color("ffb275")
			rmat.albedo_color = Color(rcol.r, rcol.g, rcol.b, 0.65)
			rmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
			rmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
			ray.material_override = rmat
			_tracks_root.add_child(ray)
			var tip := MeshInstance3D.new()
			var tb := BoxMesh.new()
			tb.size = Vector3.ONE * 0.14
			tip.mesh = tb
			tip.position = r_end
			var tmat := StandardMaterial3D.new()
			tmat.albedo_color = rcol
			tmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
			tip.material_override = tmat
			_tracks_root.add_child(tip)
			continue
		if tr.get("lost", false) or not (tr.get("position_m") is Array):
			continue
		active_count += 1
		var tp: Array = tr.position_m
		var rp := Vector3(-float(tp[1]), float(tp[2]), -float(tp[0])) - sp
		var mp := rp * scale_world
		if mp.length() > 3.5:
			mp = mp.normalized() * 3.5
		_track_pts3d[str(tid)] = mp

		var is_sel := str(tid) == selected_target_id
		var is_gate := (str(tr.get("kind", "")) == "gate")
		var pip := MeshInstance3D.new()
		var box := BoxMesh.new()
		box.size = Vector3.ONE * (0.26 if is_sel else 0.16)
		pip.mesh = box
		pip.position = mp
		var pmat := StandardMaterial3D.new()
		pmat.albedo_color = Color("f2ecdf") if is_sel else (Color("fd826b") if tr.get("hostile", false) else (Color("b3a1de") if is_gate else Color("ffb275")))
		pmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		pip.material_override = pmat
		_tracks_root.add_child(pip)

		var unc_m := float(tr.get("uncertainty_m", 0.0))
		if unc_m > 1.0:
			var unc := MeshInstance3D.new()
			var sm := SphereMesh.new()
			sm.radius = clampf(unc_m * scale_world, 0.10, 1.4)
			sm.height = sm.radius * 2.0
			unc.mesh = sm
			unc.position = mp
			var umat := StandardMaterial3D.new()
			umat.albedo_color = Color(0.99, 0.51, 0.42, 0.22)
			umat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
			umat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
			unc.material_override = umat
			_tracks_root.add_child(unc)

	for p_pos in snapshot.get("projectiles", []):
		if p_pos is Array and p_pos.size() == 3:
			var pg := (Vector3(-float(p_pos[1]), float(p_pos[2]), -float(p_pos[0])) - sp) * scale_world
			if pg.length() > 3.5:
				pg = pg.normalized() * 3.5
			var pp_pip := MeshInstance3D.new()
			var pb := BoxMesh.new()
			pb.size = Vector3(0.06, 0.06, 0.24)
			pp_pip.mesh = pb
			pp_pip.position = pg
			var pmat2 := StandardMaterial3D.new()
			pmat2.albedo_color = Color("8de4dd")
			pmat2.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
			pp_pip.material_override = pmat2
			_tracks_root.add_child(pp_pip)

	for s_pos in snapshot.get("salvos", []):
		if s_pos is Array and s_pos.size() == 3:
			var sg := (Vector3(-float(s_pos[1]), float(s_pos[2]), -float(s_pos[0])) - sp) * scale_world
			if sg.length() > 3.5:
				sg = sg.normalized() * 3.5
			var sm_pip := MeshInstance3D.new()
			var sb := SphereMesh.new()
			sb.radius = 0.08
			sb.height = 0.16
			sm_pip.mesh = sb
			sm_pip.position = sg
			var smat := StandardMaterial3D.new()
			smat.albedo_color = Color(1.0, 0.2, 0.2)
			smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
			sm_pip.material_override = smat
			_tracks_root.add_child(sm_pip)

	var gravs_arr: Array = snapshot.get("gravity_sources", [])
	var grav_parents: Dictionary = {}
	for g0 in gravs_arr:
		if g0 is Dictionary and g0.get("id") != null and g0.get("position_m") is Array:
			grav_parents[str(g0.id)] = g0.position_m
	for g in gravs_arr:
		if g is Dictionary and g.get("position_m") is Array:
			var op_v: Variant = g.get("orbit_parent")
			var or_m := float(g.get("orbit_radius_m", 0.0))
			if op_v != null and or_m > 0.0 and grav_parents.has(str(op_v)):
				var pp_a: Array = grav_parents[str(op_v)]
				var p_center := (Vector3(-float(pp_a[1]), float(pp_a[2]), -float(pp_a[0])) - sp) * scale_world
				var orb_r := or_m * scale_world
				if orb_r >= 0.22 and orb_r <= 4.5 and p_center.length() <= 4.5:
					var om := MeshInstance3D.new()
					var otor := TorusMesh.new()
					otor.inner_radius = maxf(0.05, orb_r - 0.015)
					otor.outer_radius = orb_r + 0.015
					otor.rings = 48
					otor.ring_segments = 4
					om.mesh = otor
					om.position = p_center
					var omat := StandardMaterial3D.new()
					omat.albedo_color = Color(0.55, 0.88, 0.86, 0.34)
					omat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
					omat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
					om.material_override = omat
					_tracks_root.add_child(om)
			var gp_a: Array = g.position_m
			var gg := (Vector3(-float(gp_a[1]), float(gp_a[2]), -float(gp_a[0])) - sp) * scale_world
			if gg.length() <= 4.0:
				var gw := MeshInstance3D.new()
				var gs := SphereMesh.new()
				gs.radius = clampf(float(g.get("radius_m", 1000.0)) * scale_world, 0.12, 0.45)
				gs.height = gs.radius * 2.0
				gw.mesh = gs
				gw.position = gg
				var gmat := StandardMaterial3D.new()
				gmat.albedo_color = Color(0.7, 0.63, 0.87, 0.45)
				gmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
				gmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
				gw.material_override = gmat
				_tracks_root.add_child(gw)

	var ping_ticks := int(snapshot.get("sensor_ping_ticks", 0))
	if ping_ticks > 0:
		var p_prog := 1.0 - clampf(float(ping_ticks) / 180.0, 0.0, 1.0)
		var p_rad := lerpf(0.28, 3.45, p_prog)
		var pring := MeshInstance3D.new()
		var ptor := TorusMesh.new()
		ptor.inner_radius = maxf(0.18, p_rad - 0.04)
		ptor.outer_radius = p_rad
		ptor.rings = 48
		ptor.ring_segments = 4
		pring.mesh = ptor
		var pmat3 := StandardMaterial3D.new()
		pmat3.albedo_color = Color(0.49, 0.91, 1.0, 0.85)
		pmat3.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		pmat3.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		pring.material_override = pmat3
		_tracks_root.add_child(pring)

	var cr_s := " · %dx" % int(snapshot.get("cruise_rate", 1)) if int(snapshot.get("cruise_rate", 1)) > 1 else ""
	var p_s := " · PING" if ping_ticks > 0 else ""
	var brg_s := " · BRG %d" % brg_count if brg_count > 0 else ""
	var vtag := " · ORB" if _custom_cam else (" · %s" % VIEW_MODES[view_idx])
	_hud_lbl.text = "HOLOMAP · %.0fkm · IR %.1fkW · LOCKED %d%s%s%s%s [Z]" % [
		max_range / 1000.0, ir_kw, active_count, brg_s, p_s, cr_s, vtag,
	]
