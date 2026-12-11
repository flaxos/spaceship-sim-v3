extends Control

const ZOOM_STEPS := [5_000.0, 25_000.0, 100_000.0]

var zoom_idx := 1
var selected_target_id := ""
var _viewport_box: SubViewportContainer
var _viewport: SubViewport
var _cam: Camera3D
var _root3d: Node3D
var _ir_halo: MeshInstance3D
var _ship_arrow: MeshInstance3D
var _tracks_root: Node3D
var _hud_lbl: Label


func _ready() -> void:
	custom_minimum_size = Vector2(496, 154)
	_viewport_box = SubViewportContainer.new()
	_viewport_box.stretch = true
	_viewport_box.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(_viewport_box)

	_viewport = SubViewport.new()
	_viewport.own_world_3d = true
	_viewport.transparent_bg = false
	_viewport.render_target_update_mode = SubViewport.UPDATE_WHEN_VISIBLE
	_viewport.size = Vector2i(496, 154)
	_viewport_box.add_child(_viewport)

	var env_node := WorldEnvironment.new()
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.015, 0.025, 0.05)
	env_node.environment = env
	_viewport.add_child(env_node)

	_cam = Camera3D.new()
	_cam.position = Vector3(0.0, 4.4, 5.2)
	_cam.look_at_from_position(Vector3(0.0, 4.4, 5.2), Vector3.ZERO, Vector3.UP)
	_viewport.add_child(_cam)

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
	_hud_lbl.position = Vector2(8, 6)
	_hud_lbl.add_theme_font_size_override("font_size", 11)
	_hud_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_hud_lbl.text = "3D HOLOMAP · SCALE 25 km"
	add_child(_hud_lbl)


func cycle_zoom() -> float:
	zoom_idx = (zoom_idx + 1) % ZOOM_STEPS.size()
	return ZOOM_STEPS[zoom_idx]


func update_map(snapshot: Dictionary, sel_target: String = "") -> void:
	if snapshot.is_empty() or _tracks_root == null:
		return
	if not sel_target.is_empty():
		selected_target_id = sel_target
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

	var ship_p: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
	var sp := Vector3(-float(ship_p[1]), float(ship_p[2]), -float(ship_p[0]))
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
		if tr.get("lost", false):
			continue
		active_count += 1
		var tp: Array = tr.get("position_m", ship_p)
		var rp := Vector3(-float(tp[1]), float(tp[2]), -float(tp[0])) - sp
		var mp := rp * scale_world
		if mp.length() > 3.5:
			mp = mp.normalized() * 3.5

		var is_sel := str(tid) == selected_target_id
		var pip := MeshInstance3D.new()
		var box := BoxMesh.new()
		box.size = Vector3.ONE * (0.26 if is_sel else 0.16)
		pip.mesh = box
		pip.position = mp
		var pmat := StandardMaterial3D.new()
		pmat.albedo_color = Color("f2ecdf") if is_sel else (Color("fd826b") if tr.get("hostile", false) else Color("ffb275"))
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

	for g in snapshot.get("gravity_sources", []):
		if g is Dictionary and g.get("position_m") is Array:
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
	_hud_lbl.text = "3D HOLOMAP · SCALE %.0f km · IR %.1f kW · LOCKED %d%s%s%s  [Z ZOOM]" % [
		max_range / 1000.0, ir_kw, active_count, brg_s, p_s, cr_s,
	]
