extends PanelContainer
## Sprint 47 (ADR-051): 30 Hz Picture-in-Picture (PiP) External Orientation Ghost.
## Displays a hull-class-accurate holographic 3D own-ship in a fixed inertial frame with
## crisp Nose, Travel Velocity, and Epstein Thrust vectors so 180-degree tail-first
## flip-and-burn manoeuvres are instantaneously legible at a glance.

const Frame = preload("res://frame.gd")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")

const UPDATE_INTERVAL_USEC := 33_333  # ~30 Hz GPU pacing

var palette_mode := "DEFAULT"
var display_mode := "PINNED"  # "PINNED" | "AUTO" | "HIDDEN"

var _vp_container: SubViewportContainer
var _viewport: SubViewport
var _cam: Camera3D
var _root3d: Node3D
var _grid_mesh: MeshInstance3D
var _ship_pivot: Node3D
var _ship_wire: MeshInstance3D
var _ship_core: MeshInstance3D
var _plume_mesh: MeshInstance3D
var _plume_mat: StandardMaterial3D
var _vec_mesh: MeshInstance3D
var _overlay: Control
var _title_lbl: Label
var _badge_lbl: Label
var _mono: Font

var _hull_id := ""
var _last_vp_update_usec := 0
var _last_snapshot: Dictionary = {}
var _label_tips: Array[Dictionary] = []
var _flying_aft := false
var _retro_locked := false
var _high_drift := false
var _border_state := "NORMAL"


class _PipOverlay extends Control:
	var owner_pip: Control

	func _draw() -> void:
		if owner_pip != null and owner_pip.has_method("_draw_overlay_labels"):
			owner_pip._draw_overlay_labels(self)


func _ready() -> void:
	custom_minimum_size = Vector2(196, 116)
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	theme = ExpanseTheme.build_theme()
	_mono = ExpanseTheme.mono_font()
	_apply_border_style("NORMAL")

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 2)
	vbox.mouse_filter = Control.MOUSE_FILTER_IGNORE
	add_child(vbox)

	var hdr := HBoxContainer.new()
	hdr.add_theme_constant_override("separation", 4)
	hdr.mouse_filter = Control.MOUSE_FILTER_IGNORE
	vbox.add_child(hdr)

	_title_lbl = Label.new()
	_title_lbl.text = "ORIENTATION GHOST"
	_title_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_title_lbl.clip_text = true
	_title_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_title_lbl.add_theme_font_size_override("font_size", 9)
	_title_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	hdr.add_child(_title_lbl)

	_badge_lbl = Label.new()
	_badge_lbl.text = "INERTIAL"
	_badge_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_badge_lbl.add_theme_font_size_override("font_size", 9)
	_badge_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	hdr.add_child(_badge_lbl)

	var vp_wrap := Control.new()
	vp_wrap.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	vp_wrap.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vp_wrap.mouse_filter = Control.MOUSE_FILTER_IGNORE
	vbox.add_child(vp_wrap)

	_vp_container = SubViewportContainer.new()
	_vp_container.stretch = true
	_vp_container.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_vp_container.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	vp_wrap.add_child(_vp_container)

	_viewport = SubViewport.new()
	_viewport.own_world_3d = true
	_viewport.transparent_bg = false
	_viewport.render_target_update_mode = SubViewport.UPDATE_ONCE
	_viewport.size = Vector2i(240, 150)
	_vp_container.add_child(_viewport)

	var env_node := WorldEnvironment.new()
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.014, 0.024, 0.048, 1.0)
	env_node.environment = env
	_viewport.add_child(env_node)

	_cam = Camera3D.new()
	_cam.fov = 34.0
	_cam.near = 0.05
	_cam.far = 40.0
	_viewport.add_child(_cam)
	_cam.look_at_from_position(Vector3(2.35, 1.48, 2.60), Vector3.ZERO, Vector3.UP)

	_root3d = Node3D.new()
	_viewport.add_child(_root3d)

	_grid_mesh = MeshInstance3D.new()
	_root3d.add_child(_grid_mesh)
	_rebuild_inertial_grid()

	_ship_pivot = Node3D.new()
	_root3d.add_child(_ship_pivot)

	_ship_core = MeshInstance3D.new()
	_ship_pivot.add_child(_ship_core)
	_ship_wire = MeshInstance3D.new()
	_ship_pivot.add_child(_ship_wire)

	# Epstein drive braking/boost plume cone attached to ship aft bell (+Z in Godot body frame)
	var pcone := CylinderMesh.new()
	pcone.top_radius = 0.16
	pcone.bottom_radius = 0.025
	pcone.height = 1.0
	pcone.radial_segments = 16
	_plume_mesh = MeshInstance3D.new()
	_plume_mesh.mesh = pcone
	_plume_mesh.rotation.x = PI * 0.5
	_plume_mat = StandardMaterial3D.new()
	_plume_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_plume_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_plume_mat.albedo_color = ExpanseTokens.symbol_color(palette_mode, "thrust", 0.96)
	_plume_mesh.material_override = _plume_mat
	_plume_mesh.visible = false
	_ship_pivot.add_child(_plume_mesh)

	_vec_mesh = MeshInstance3D.new()
	_root3d.add_child(_vec_mesh)

	_rebuild_hull_mesh("corvette_escort")

	_overlay = _PipOverlay.new()
	_overlay.owner_pip = self
	_overlay.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_overlay.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	vp_wrap.add_child(_overlay)


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	if _title_lbl != null:
		_title_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_cyan"))
	if _plume_mat != null:
		_plume_mat.albedo_color = ExpanseTokens.symbol_color(palette_mode, "thrust", 0.88)
	_rebuild_inertial_grid()
	if not _hull_id.is_empty():
		var hid := _hull_id
		_hull_id = ""
		_rebuild_hull_mesh(hid)
	_apply_border_style(_border_state, true)
	if not _last_snapshot.is_empty():
		update_state(_last_snapshot, true)


func cycle_display_mode() -> String:
	var modes := ["PINNED", "AUTO", "HIDDEN"]
	var idx := (modes.find(display_mode) + 1) % modes.size()
	display_mode = modes[idx]
	return display_mode


func should_be_visible(declutter_mode: String, holotable_open: bool, hud_online: bool) -> bool:
	if not hud_online or holotable_open or declutter_mode == "MINIMAL" or display_mode == "HIDDEN":
		return false
	if display_mode == "PINNED":
		return true
	# AUTO mode surfaces PiP whenever nose separates meaningfully from travel or flying tail-first
	return _flying_aft or _high_drift


func update_state(snapshot: Dictionary, force_render: bool = false) -> void:
	_last_snapshot = snapshot
	if _ship_pivot == null or _viewport == null:
		return

	var hid := str(snapshot.get("hull_id", "corvette_escort"))
	if hid != _hull_id:
		_rebuild_hull_mesh(hid)

	# Sync own-ship 3D quaternion in inertial Godot sector frame
	var q_arr: Variant = snapshot.get("q", [1.0, 0.0, 0.0, 0.0])
	var q_g := Quaternion.IDENTITY
	if q_arr is Array and (q_arr as Array).size() == 4:
		q_g = Frame.orientation_to_godot(Frame.wire_orientation(q_arr as Array)).normalized()
	_ship_pivot.quaternion = q_g

	# Velocity vector (prefer target-relative when moving relative to primary beacon, matching nav_guidance)
	var sv_arr: Variant = snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	var bv_arr: Variant = snapshot.get("beacon_velocity_mps", [0.0, 0.0, 0.0])
	var sv := Vector3(float(sv_arr[0]), float(sv_arr[1]), float(sv_arr[2])) if (sv_arr is Array and (sv_arr as Array).size() == 3) else Vector3.ZERO
	var bv := Vector3(float(bv_arr[0]), float(bv_arr[1]), float(bv_arr[2])) if (bv_arr is Array and (bv_arr as Array).size() == 3) else Vector3.ZERO
	var v_rel := sv - bv
	var v_sim := v_rel if v_rel.length_squared() >= 0.25 else sv
	var spd := v_sim.length()
	var v_g := Frame.to_godot(v_sim)

	var ng_v: Variant = snapshot.get("nav_guidance")
	var ng: Dictionary = ng_v if ng_v is Dictionary else {}
	_flying_aft = bool(ng.get("flying_aft", false))
	_retro_locked = bool(ng.get("retro_locked", false))
	var pro_err := float(ng.get("prograde_err_deg", 0.0))
	_high_drift = (spd >= 1.5 and pro_err >= 45.0)
	var deliv := clampf(float(snapshot.get("delivered", 0.0)), 0.0, 1.0)
	var decel_live := float(ng.get("decel_live_mps2", 0.0))

	# Update exhaust plume attached to aft bell (+Z body axis)
	if deliv >= 0.02:
		_plume_mesh.visible = true
		var p_len := lerpf(0.32, 1.05, deliv)
		_plume_mesh.scale = Vector3(lerpf(0.75, 1.25, deliv), p_len, lerpf(0.75, 1.25, deliv))
		_plume_mesh.position = Vector3(0.0, 0.0, 0.72 + p_len * 0.5)
	else:
		_plume_mesh.visible = false

	# Update header badge & border accent state
	var training: bool = snapshot.get("fixture") in ["shakedown_00", "tutorial_01"]
	_title_lbl.text = "Nose & travel" if training else "ORIENTATION GHOST"
	var next_border := "NORMAL"
	if _retro_locked:
		_badge_lbl.text = "Facing back" if training else "RET LOCK"
		_badge_lbl.add_theme_color_override("font_color", ExpanseTokens.symbol_color(palette_mode, "retro_lock"))
		next_border = "LOCK"
	elif _flying_aft:
		_badge_lbl.text = "TAIL-FIRST"
		_badge_lbl.add_theme_color_override("font_color", ExpanseTokens.symbol_color(palette_mode, "retrograde"))
		next_border = "AFT"
	elif _high_drift:
		_badge_lbl.text = ("%.0f° apart" if training else "DRIFT %02.0f°") % pro_err
		_badge_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "accent_amber"))
		next_border = "DRIFT"
	elif spd >= 0.5:
		_badge_lbl.text = ("%.0f° apart" % pro_err) if training else "PROGRADE"
		_badge_lbl.add_theme_color_override("font_color", ExpanseTokens.symbol_color(palette_mode, "prograde"))
	else:
		_badge_lbl.text = "Low speed" if training else "INERTIAL"
		_badge_lbl.add_theme_color_override("font_color", ExpanseTokens.color(palette_mode, "muted"))
	_apply_border_style(next_border)

	# Gate 3D vector ImmediateMesh rebuild + SubViewport update cleanly at 30 Hz
	if not force_render and not is_visible_in_tree() and DisplayServer.get_name() != "headless":
		return
	var now_us := Time.get_ticks_usec()
	if not force_render and (now_us - _last_vp_update_usec) < UPDATE_INTERVAL_USEC:
		return
	_last_vp_update_usec = now_us

	# Rebuild 3D vector arrows (NOSE, TRAVEL, THRUST) and record 3D tips for crisp 2D MSDF labels
	_label_tips.clear()
	var im := ImmediateMesh.new()
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.vertex_color_use_as_albedo = true
	im.surface_begin(Mesh.PRIMITIVE_LINES, mat)

	var nose_dir := (q_g * Vector3.FORWARD).normalized()
	var nose_start := nose_dir * 0.78
	var nose_tip := nose_dir * 1.48
	var col_nose := ExpanseTokens.symbol_color(palette_mode, "nose")
	_im_arrow(im, nose_start, nose_tip, col_nose, 0.12)
	_label_tips.push_back({"pos3": nose_tip, "text": "NOSE", "color": col_nose})

	if spd >= 0.5:
		var vel_dir := v_g.normalized()
		var vel_len := clampf(0.95 + log(1.0 + spd) * 0.16, 1.0, 1.72)
		var vel_tip := vel_dir * vel_len
		var col_pro := ExpanseTokens.symbol_color(palette_mode, "prograde")
		_im_arrow(im, vel_dir * 0.18, vel_tip, col_pro, 0.15)
		_label_tips.push_back({"pos3": vel_tip, "text": "TRAVEL" if training else "TRV %.0fm/s" % spd, "color": col_pro})

	if deliv >= 0.02:
		var aft_dir := (q_g * Vector3.BACK).normalized()
		var plume_tip := aft_dir * (0.76 + lerpf(0.32, 1.05, deliv))
		var col_thr := ExpanseTokens.symbol_color(palette_mode, "thrust")
		var thr_txt := "BRK -%.1fm/s²" % decel_live if (_flying_aft and decel_live > 0.05) else "THR %.0f%%" % [deliv * 100.0]
		_label_tips.push_back({"pos3": plume_tip, "text": thr_txt, "color": col_thr})

	im.surface_end()
	_vec_mesh.mesh = im

	_viewport.render_target_update_mode = SubViewport.UPDATE_ONCE
	if _overlay != null:
		_overlay.queue_redraw()


func _draw_overlay_labels(ctrl: Control) -> void:
	if _mono == null or _cam == null or _viewport == null:
		return
	var sz := ctrl.size
	if sz.x < 20.0 or sz.y < 20.0:
		return
	var vp_sz := Vector2(_viewport.size)
	if vp_sz.x < 1.0 or vp_sz.y < 1.0:
		return
	var sx := sz.x / vp_sz.x
	var sy := sz.y / vp_sz.y
	var used_y: Array[float] = []
	for item in _label_tips:
		var p3: Vector3 = item["pos3"]
		if _cam.is_position_behind(p3):
			continue
		var p2 := _cam.unproject_position(p3)
		var pt := Vector2(p2.x * sx, p2.y * sy)
		var txt := str(item["text"])
		var col: Color = item["color"]
		var tw := _mono.get_string_size(txt, HORIZONTAL_ALIGNMENT_LEFT, -1, 9).x
		var lx := clampf(pt.x - tw * 0.5, 4.0, maxf(4.0, sz.x - tw - 4.0))
		var ly := clampf(pt.y - 4.0, 11.0, maxf(11.0, sz.y - 4.0))
		for prev_y in used_y:
			if absf(ly - prev_y) < 11.0:
				ly = clampf(ly + 11.5, 11.0, maxf(11.0, sz.y - 4.0))
		used_y.push_back(ly)
		ctrl.draw_rect(Rect2(lx - 2.0, ly - 9.0, tw + 4.0, 11.0), Color(0.02, 0.04, 0.08, 0.78), true)
		ctrl.draw_string(_mono, Vector2(lx, ly), txt, HORIZONTAL_ALIGNMENT_LEFT, -1, 9, col)


func _apply_border_style(state: String, force: bool = false) -> void:
	if not force and state == _border_state:
		return
	_border_state = state
	var accent := "border_muted"
	var bw := 1
	if state == "LOCK":
		accent = "accent_green"
		bw = 2
	elif state == "AFT":
		accent = "danger"
		bw = 2
	elif state == "DRIFT":
		accent = "accent_amber"
		bw = 1
	ExpanseTheme.apply_glass_panel(self, accent, palette_mode, 5, bw)


func _rebuild_inertial_grid() -> void:
	if _grid_mesh == null:
		return
	var im := ImmediateMesh.new()
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.vertex_color_use_as_albedo = true
	mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	im.surface_begin(Mesh.PRIMITIVE_LINES, mat)

	var grid_col := ExpanseTokens.color(palette_mode, "border_muted", 0.42)
	var north_col := ExpanseTokens.color(palette_mode, "accent_amber", 0.70)
	var y := -0.58
	# Concentric reference rings
	for rad in [0.65, 1.25]:
		var segs := 36
		for i in range(segs):
			var a0 := (float(i) / float(segs)) * TAU
			var a1 := (float(i + 1) / float(segs)) * TAU
			im.surface_set_color(grid_col)
			im.surface_add_vertex(Vector3(cos(a0) * rad, y, sin(a0) * rad))
			im.surface_add_vertex(Vector3(cos(a1) * rad, y, sin(a1) * rad))
	# Cardinal crosshairs (-Z = 000° north highlighted amber)
	im.surface_set_color(north_col)
	im.surface_add_vertex(Vector3(0.0, y, 0.0))
	im.surface_add_vertex(Vector3(0.0, y, -1.38))
	im.surface_set_color(grid_col)
	im.surface_add_vertex(Vector3(0.0, y, 0.0))
	im.surface_add_vertex(Vector3(0.0, y, 1.30))
	im.surface_add_vertex(Vector3(-1.30, y, 0.0))
	im.surface_add_vertex(Vector3(1.30, y, 0.0))

	im.surface_end()
	_grid_mesh.mesh = im


func _rebuild_hull_mesh(hull_id: String) -> void:
	_hull_id = hull_id
	if _ship_wire == null or _ship_core == null:
		return
	var wire_col := ExpanseTokens.color(palette_mode, "accent_teal", 0.92)
	var core_col := ExpanseTokens.color(palette_mode, "accent_cyan", 0.22)

	# Build crisp class-specific holographic silhouette (-Z = bow/nose, +Z = stern/drive bell)
	var w_scale := 1.0
	var h_scale := 1.0
	var l_scale := 1.0
	if hull_id == "kestrel_recon":
		w_scale = 0.78
		h_scale = 0.65
		l_scale = 1.05
	elif hull_id == "heavy_tug":
		w_scale = 1.30
		h_scale = 1.05
		l_scale = 0.92
	elif hull_id == "bastion_gunship":
		w_scale = 1.25
		h_scale = 1.15
		l_scale = 1.15

	# Subtle translucent solid fuselage core
	var body := BoxMesh.new()
	body.size = Vector3(0.36 * w_scale, 0.24 * h_scale, 1.08 * l_scale)
	_ship_core.mesh = body
	var cmat := StandardMaterial3D.new()
	cmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	cmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	cmat.albedo_color = core_col
	_ship_core.material_override = cmat

	# Crisp unshaded wireframe spacecraft outline (tapered bow, bridge keel, engine bell, side fins)
	var im := ImmediateMesh.new()
	var wmat := StandardMaterial3D.new()
	wmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	wmat.vertex_color_use_as_albedo = true
	im.surface_begin(Mesh.PRIMITIVE_LINES, wmat)

	var sx := 0.22 * w_scale
	var sy := 0.15 * h_scale
	var z_bow := -0.76 * l_scale
	var z_mid := -0.18 * l_scale
	var z_aft := 0.56 * l_scale
	var z_bell := 0.72 * l_scale

	var bow := Vector3(0.0, 0.0, z_bow)
	var mid_ring: Array[Vector3] = [
		Vector3(-sx, sy, z_mid), Vector3(sx, sy, z_mid),
		Vector3(sx, -sy, z_mid), Vector3(-sx, -sy, z_mid),
	]
	var aft_ring: Array[Vector3] = [
		Vector3(-sx * 1.18, sy * 1.12, z_aft), Vector3(sx * 1.18, sy * 1.12, z_aft),
		Vector3(sx * 1.18, -sy * 1.12, z_aft), Vector3(-sx * 1.18, -sy * 1.12, z_aft),
	]
	for i in range(4):
		var ni := (i + 1) % 4
		_im_seg(im, bow, mid_ring[i], wire_col)
		_im_seg(im, mid_ring[i], mid_ring[ni], wire_col)
		_im_seg(im, mid_ring[i], aft_ring[i], wire_col)
		_im_seg(im, aft_ring[i], aft_ring[ni], wire_col)

	# Dorsal spine / bridge crest + lateral thruster fins (make roll & pitch orientation unmistakable!)
	var crest_col := ExpanseTokens.symbol_color(palette_mode, "nose")
	_im_seg(im, Vector3(0.0, sy * 1.1, z_mid), Vector3(0.0, sy * 2.15, z_mid + 0.14), crest_col)
	_im_seg(im, Vector3(0.0, sy * 2.15, z_mid + 0.14), Vector3(0.0, sy * 1.12, z_aft), crest_col)
	for side_x in [-1.0, 1.0]:
		var f0 := Vector3(side_x * sx * 1.1, 0.0, z_mid + 0.18)
		var f1 := Vector3(side_x * sx * 2.35, -sy * 0.2, z_aft - 0.05)
		var f2 := Vector3(side_x * sx * 1.18, 0.0, z_aft)
		_im_seg(im, f0, f1, wire_col)
		_im_seg(im, f1, f2, wire_col)

	# Octagonal Epstein drive nozzle bell at stern (+Z)
	var bell_col := ExpanseTokens.symbol_color(palette_mode, "thrust")
	var bell_r := 0.15 * w_scale
	for bi in range(8):
		var a0 := (float(bi) / 8.0) * TAU
		var a1 := (float(bi + 1) / 8.0) * TAU
		var b0 := Vector3(cos(a0) * bell_r, sin(a0) * bell_r, z_bell)
		var b1 := Vector3(cos(a1) * bell_r, sin(a1) * bell_r, z_bell)
		var r0 := Vector3(cos(a0) * bell_r * 0.65, sin(a0) * bell_r * 0.65, z_aft)
		_im_seg(im, b0, b1, bell_col)
		_im_seg(im, r0, b0, bell_col)

	im.surface_end()
	_ship_wire.mesh = im


static func _im_seg(im: ImmediateMesh, a: Vector3, b: Vector3, col: Color) -> void:
	im.surface_set_color(col)
	im.surface_add_vertex(a)
	im.surface_add_vertex(b)


static func _im_arrow(im: ImmediateMesh, a: Vector3, b: Vector3, col: Color, head_len: float) -> void:
	_im_seg(im, a, b, col)
	var d := b - a
	var l := d.length()
	if l < 0.01:
		return
	var dir := d / l
	var up_ref := Vector3.UP if absf(dir.dot(Vector3.UP)) < 0.92 else Vector3.RIGHT
	var side := dir.cross(up_ref).normalized()
	var up := side.cross(dir).normalized()
	var base := b - dir * minf(head_len, l * 0.45)
	var r := head_len * 0.42
	for off in [side * r, -side * r, up * r, -up * r]:
		_im_seg(im, b, base + off, col)
