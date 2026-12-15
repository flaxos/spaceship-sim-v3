extends RefCounted
## Sprint 41 (ADR-045): Pure Responsive Flex Dock-Rail Layout Solver.
## Computes non-overlapping HUD, CIC rail, drawer, and modal placements across
## 1280x760, 1920x1080, 2560x1440, and 3840x2160 viewports while keeping center occlusion <= 40%.


static func dashboard_height_for(vp: Vector2, declutter_mode: String = "FULL") -> float:
	if declutter_mode == "MINIMAL":
		return 44.0
	if declutter_mode == "TACTICAL":
		return 74.0
	# Sleek adaptive bottom telemetry band keeping center viewport wide open (<= 40% total HUD occlusion)
	return clampf(vp.y * 0.245, 186.0, 200.0)


static func compute_layout(vp: Vector2, opts: Dictionary = {}) -> Dictionary:
	var w := maxf(vp.x, 960.0)
	var h := maxf(vp.y, 640.0)
	var declutter := str(opts.get("declutter_mode", "FULL"))
	var margin := 18.0 if w < 1600.0 else 24.0
	var gap := 10.0

	var dash_h := dashboard_height_for(Vector2(w, h), declutter)
	var footer_h := 26.0
	var dash_y := h - dash_h - footer_h
	var header_bottom := 94.0

	var helm_nav_sz: Vector2 = opts.get("helm_nav_size", Vector2(226.0, 396.0))
	var helm_plot_sz: Vector2 = opts.get("helm_plot_size", Vector2(296.0, 422.0))
	var drawer_sz: Vector2 = opts.get("right_drawer_size", Vector2(720.0, 424.0))
	var shipos_sz: Vector2 = opts.get("shipos_size", Vector2(560.0, 300.0))
	var dock_scope_sz: Vector2 = opts.get("dock_scope_size", Vector2(214.0, 214.0))
	var lobby_sz: Vector2 = opts.get("lobby_size", Vector2(656.0, 384.0))
	var calib_sz: Vector2 = opts.get("calibration_size", Vector2(520.0, 290.0))
	var replay_sz: Vector2 = opts.get("replay_size", Vector2(780.0, 96.0))
	var dock_w := float(opts.get("cic_dock_width", 520.0))

	# Top bar zones: left plaque (28..212), centered compass tape (228w), right status pill
	var header_left := Rect2(margin, 18.0, 184.0, 60.0)
	var compass_cx := clampf(w * 0.44, header_left.end.x + 130.0, w - 360.0)
	var compass_rect := Rect2(compass_cx - 114.0, 20.0, 228.0, 42.0)
	var dock_x := clampf(compass_cx - dock_w * 0.5, header_left.end.x + gap, maxf(header_left.end.x + gap, w - dock_w - margin))
	var cic_dock := Rect2(dock_x, 64.0, minf(dock_w, w - header_left.end.x - margin * 2.0), 26.0)
	var header_right := Rect2(maxf(compass_rect.end.x + gap, w - 320.0), 20.0, 296.0, 34.0)

	# Vertical safe rail corridor between header/dock and bottom dashboard
	var rail_top := maxf(header_bottom, cic_dock.end.y + 8.0)
	var rail_bottom := dash_y - 10.0
	var rail_h := maxf(240.0, rail_bottom - rail_top)

	# Left rail: HelmNavPanel
	var nav_h := minf(helm_nav_sz.y, rail_h)
	var helm_nav := Rect2(margin, rail_top, helm_nav_sz.x, nav_h)

	# Right rail: HelmPlotPanel (when no right CIC drawer open)
	var plot_h := minf(helm_plot_sz.y, rail_h)
	var plot_x := maxf(helm_nav.end.x + gap, w - helm_plot_sz.x - margin)
	var helm_plot := Rect2(plot_x, rail_top, helm_plot_sz.x, plot_h)

	# Active right CIC drawer (Engineering / Ops / Command / Comms): guaranteed zero collision with HelmNavPanel
	var max_drawer_w := maxf(360.0, w - helm_nav.end.x - margin - gap * 2.0)
	var dw := minf(drawer_sz.x, max_drawer_w)
	var dh := minf(drawer_sz.y, rail_h)
	var right_drawer := Rect2(w - dw - margin, rail_top, dw, dh)

	# ShipOS drawer: placed on left rail cleanly clear of right drawer (hides HelmNav or shifts right of HelmNav on ultra-wide)
	var sw := minf(shipos_sz.x, w - margin * 2.0)
	var sh := minf(shipos_sz.y, rail_h)
	var shipos_x := margin
	if w >= 1760.0:
		# Wide displays fit HelmNav + ShipOS side-by-side without overlapping right rail!
		var candidate_x := helm_nav.end.x + gap
		if candidate_x + sw + gap <= helm_plot.position.x:
			shipos_x = candidate_x
	var shipos := Rect2(shipos_x, rail_top, sw, sh)

	# Center-lower Docking Scope (fits strictly between left rail and right rail, above dashboard)
	var scope_cx := (helm_nav.end.x + helm_plot.position.x) * 0.5
	var scope_y := clampf(rail_bottom - dock_scope_sz.y - 6.0, rail_top, maxf(rail_top, rail_bottom - dock_scope_sz.y))
	var dock_scope := Rect2(scope_cx - dock_scope_sz.x * 0.5, scope_y, dock_scope_sz.x, dock_scope_sz.y)

	# Replay Theatre bar: centered cleanly above dashboard
	var rw := minf(replay_sz.x, w - margin * 2.0)
	var replay := Rect2((w - rw) * 0.5, maxf(rail_top, dash_y - replay_sz.y - 16.0), rw, replay_sz.y)

	# Centered modals (Lobby / Calibration)
	var lw := minf(lobby_sz.x, w - margin * 2.0)
	var lh := minf(lobby_sz.y, rail_h)
	var lobby := Rect2((w - lw) * 0.5, rail_top + maxf(0.0, (rail_h - lh) * 0.45), lw, lh)

	var cw := minf(calib_sz.x, w - margin * 2.0)
	var ch := minf(calib_sz.y, rail_h)
	var calibration := Rect2((w - cw) * 0.5, rail_top + maxf(0.0, (rail_h - ch) * 0.45), cw, ch)

	var dashboard := Rect2(margin, dash_y, w - margin * 2.0, dash_h)

	# Sprint 47 (ADR-051): Adaptive PiP External Orientation Ghost & Fullscreen 3D CIC Holotable
	var right_rail_vis := bool(opts.get("cic_right_visible", true))
	var orientation_pip: Rect2
	if not right_rail_vis:
		var pw := 236.0 if w >= 1600.0 else 216.0
		var ph := 162.0 if w >= 1600.0 else 144.0
		orientation_pip = Rect2(w - pw - margin, rail_top, pw, ph)
	else:
		var pw := 228.0 if w >= 1600.0 else 196.0
		var ph := 148.0 if w >= 1600.0 else 116.0
		var px := helm_nav.end.x + gap
		var py := rail_top + 34.0
		orientation_pip = Rect2(px, py, pw, ph)

	var holotable_fullscreen := Rect2(margin, rail_top, w - margin * 2.0, maxf(240.0, rail_bottom - rail_top))
	var cic_fullscreen := Rect2(0.0, 0.0, w, h)

	return {
		"viewport": Vector2(w, h),
		"header_left": header_left,
		"compass_tape": compass_rect,
		"cic_dock": cic_dock,
		"header_right": header_right,
		"helm_nav": helm_nav,
		"helm_plot": helm_plot,
		"right_drawer": right_drawer,
		"shipos": shipos,
		"dock_scope": dock_scope,
		"orientation_pip": orientation_pip,
		"holotable_fullscreen": holotable_fullscreen,
		"cic_fullscreen": cic_fullscreen,
		"replay_theatre": replay,
		"lobby": lobby,
		"calibration": calibration,
		"dashboard": dashboard,
		"rail_top": rail_top,
		"rail_bottom": rail_bottom,
		"dashboard_y": dash_y,
		"dashboard_h": dash_h,
	}


static func has_any_overlap(rects: Array[Rect2], eps: float = 1.0) -> bool:
	for i in range(rects.size()):
		var a := rects[i].grow(-eps)
		if a.size.x <= 0.0 or a.size.y <= 0.0:
			continue
		for j in range(i + 1, rects.size()):
			var b := rects[j].grow(-eps)
			if b.size.x <= 0.0 or b.size.y <= 0.0:
				continue
			if a.intersects(b):
				return true
	return false


static func center_occlusion_ratio(vp: Vector2, panels: Array[Rect2]) -> float:
	# Measure occlusion over the central 56% x 56% flight sightline zone (where space/combat happens)
	var cw := vp.x * 0.56
	var ch := vp.y * 0.56
	var center_zone := Rect2((vp.x - cw) * 0.5, (vp.y - ch) * 0.5, cw, ch)
	var total_area := maxf(1.0, center_zone.get_area())
	var occ_area := 0.0
	for p in panels:
		if p.intersects(center_zone):
			occ_area += p.intersection(center_zone).get_area()
	return clampf(occ_area / total_area, 0.0, 1.0)


static func alert_origin(vp: Vector2, shakedown: bool, inset: Rect2 = Rect2()) -> Vector2:
	var origin := Vector2(258.0 if vp.x >= 1100.0 else 28.0, 228.0 if shakedown else 136.0)
	if inset.has_area() and Rect2(origin, Vector2(310.0, 48.0)).intersects(inset):
		origin.y = inset.end.y + 8.0
	return origin
