extends SceneTree
## LS-01 · Readable Bridge & Trade Panels (ADR-104) Native Godot Verification Suite:
## 1. Larger 1.0x ExpanseTheme defaults, OptionButton focus StyleBox, and SettingsPanel [0.9, 1.0, 1.15, 1.3, 1.45] scales.
## 2. Live font scale (1.0x -> 1.45x) and HIGH_CONTRAST palette propagation across all bridge drawers & wings.
## 3. Zero cut-off / zero dashboard overflow across 1280x760 and 1920x1080 at both 1.0x and 1.45x.
## 4. EngineeringPanel lead Situation/Next Action strip ([ACTUAL] vs [EST.]) & expandable detail disclosure.
## 5. OrbitalTransferPanel & CicHolotableOverlay:
##    - Pilot Summary strip (Situation, Next Action, Next Burn [ACTUAL/EST.], Required Berth, Cargo Deadline).
##    - Full-Panel Workspace Modes (SPLIT | PLANNER | MARKET).
##    - Unified 6-Part Freight Contract Card (including hold-limit warning, SET ROUTE, long-text wrapping, and keyboard focus).

const HelmScene = preload("res://helm.tscn")
const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const SettingsPanel = preload("res://menu/settings_panel.gd")
const LayoutRails = preload("res://theme/layout_rails.gd")

var _passed := 0
var _failed := 0


func _init() -> void:
	call_deferred("_run")


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] " + msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] " + msg)


func _run() -> void:
	# 1. Verify larger 1.0x theme defaults, OptionButton focus ring, and SettingsPanel intermediate scales
	var th_1x := ExpanseTheme.build_theme("DEFAULT", 1.0)
	var th_145 := ExpanseTheme.build_theme("HIGH_CONTRAST", 1.45)
	_check(th_1x.get_font_size("font_size", "Label") >= 13, "1.0x Label base font size >= 13px")
	_check(th_1x.get_font_size("font_size", "Button") >= 12, "1.0x Button base font size >= 12px")
	_check(th_145.get_font_size("font_size", "Label") >= 18, "1.45x Label font size scales to >= 18px")
	_check(th_145.get_font_size("font_size", "Button") >= 17, "1.45x Button font size scales to >= 17px")
	var opt_focus := th_145.get_stylebox("focus", "OptionButton") as StyleBoxFlat
	_check(opt_focus != null and opt_focus.border_width_left >= 2, "OptionButton defines >=2px focus ring in HIGH_CONTRAST")
	_check(SettingsPanel.SCALES == [0.9, 1.0, 1.15, 1.3, 1.45], "SettingsPanel exposes 0.9x..1.45x scale steps")

	# 2. Instantiate full Helm scene and verify scale/palette propagation + zero drawer overflow at 1280x760 & 1920x1080
	root.size = Vector2i(1280, 760)
	await process_frame
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	helm.set_process(false)
	await process_frame
	await process_frame

	var busy_snap := {
		"v": 3, "epoch": "ls01-bridge", "session": "s1", "revision": 10, "tick": 180,
		"fixture": "encounter_01", "hull_id": "corvette_escort", "loadout_id": "standard",
		"role": "pilot", "owner": "s1", "held_seats": ["helm", "engineering", "ops", "command"],
		"seat_owners": {"helm": "s1", "engineering": "s1", "ops": "s1", "command": "s1"},
		"armed": true, "neutral_ready": true, "hud_bus_online": true,
		"drive_temp_k": 685.0, "drive_temp_rate_ks": 4.2, "t_warn_k": 650.0,
		"reactor_cap": 1.0, "reactor_mw": 10.0, "thermal_limit": 0.92,
		"main_fuel_kg": 420.0, "rcs_fuel_kg": 90.0,
		"threats": [{"id": "salvo_01", "kind": "torpedo", "range_m": 1800.0, "tti_s": 4.5, "pdc_state": "ENGAGING", "pdc_prob": 0.82}],
		"tracks": {
			"corsair_01": {"kind": "hostile", "hostile": true, "position_m": [2200.0, 0.0, 0.0], "velocity_mps": [-12.0, 0.0, 0.0], "range_m": 2200.0, "lock_quality": "LOCKED", "lost": false},
		},
		"plotted_course": {"active": false, "target_id": "corsair_01", "arrival_mode": "RENDEZVOUS", "range_m": 2200.0, "dv_mps": 42.0, "peak_g": 0.8, "flip_range_m": 1100.0, "eta_s": 68.0},
	}
	helm._buffer.latest = busy_snap
	helm._engineering.update_state(busy_snap, true)
	helm._ops.update_state(busy_snap)
	helm._command.update_state(busy_snap)
	helm._helm_nav.update_state(busy_snap, "corsair_01")
	helm._helm_plot.update_state(busy_snap, "corsair_01")
	helm._comms.update_state(busy_snap)
	helm._shipos.update_state(busy_snap)

	# Check Engineering progressive disclosure & [ACTUAL]/[EST.] labels
	_check(not helm._engineering._sparklines.visible and not helm._engineering._patch_lbl.visible,
		"EngineeringPanel hides secondary sparklines/patch telemetry by default")
	_check("[ACTUAL]" in helm._engineering._temp_lbl.text and "[EST.]" in helm._engineering._temp_lbl.text,
		"EngineeringPanel distinguishes [ACTUAL] temperature from [EST.] thermal rate")
	_check("CAUTION" in helm._engineering._next_action_lbl.text and "NEXT:" in helm._engineering._next_action_lbl.text,
		"EngineeringPanel leads with current situation, caution state, and next action")
	helm._engineering._detail_toggle_btn.pressed.emit()
	_check(helm._engineering._sparklines.visible and helm._engineering._patch_lbl.visible,
		"EngineeringPanel detail disclosure expands secondary telemetry on demand")
	helm._engineering._detail_toggle_btn.pressed.emit()

	_check("[EST.]" in helm._ops._policy_lbl.text, "OpsPanel marks TTI as [EST.]")
	_check("[EST.]" in helm._helm_plot._plan_lbl.text, "HelmPlotPanel marks staged ETA as [EST.]")

	# Measure 1.0x vs 1.45x font size growth & verify bounds at 1280x760 and 1920x1080
	helm._main_menu.settings_panel.set_palette("HIGH_CONTRAST")
	helm._main_menu.settings_panel.set_ui_scale(1.0)
	await process_frame
	var eng_sz_1x := (helm._engineering._status_lbl as Label).get_theme_font_size("font_size")
	var ops_sz_1x := (helm._ops._status_lbl as Label).get_theme_font_size("font_size")
	var cmd_sz_1x := (helm._command._status_lbl as Label).get_theme_font_size("font_size")

	for vp_i in [Vector2i(1280, 760), Vector2i(1920, 1080)]:
		root.size = vp_i
		await process_frame
		var vp := Vector2(vp_i)
		var dash_h := LayoutRails.dashboard_height_for(vp, "FULL")
		var dash_y := vp.y - dash_h - 26.0
		for sc_v in [1.0, 1.45]:
			helm._main_menu.settings_panel.set_ui_scale(sc_v)
			helm._apply_sortie_presentation()
			helm._layout_cic_panels()
			helm._sync_cic_panels()
			await process_frame
			var tag := "%dx%d@%.2fx" % [vp_i.x, vp_i.y, sc_v]

			if absf(sc_v - 1.45) < 0.01 and vp_i.x == 1280:
				_check((helm._engineering._status_lbl as Label).get_theme_font_size("font_size") > eng_sz_1x,
					"EngineeringPanel font size scales up at 1.45x")
				_check((helm._ops._status_lbl as Label).get_theme_font_size("font_size") > ops_sz_1x,
					"OpsPanel font size scales up at 1.45x")
				_check((helm._command._status_lbl as Label).get_theme_font_size("font_size") > cmd_sz_1x,
					"CommandPanel font size scales up at 1.45x")

			for wing in [["HelmNav", helm._helm_nav], ["HelmPlot", helm._helm_plot], ["ShipOS", helm._shipos]]:
				var wc: Control = wing[1]
				var wr := Rect2(wc.position, wc.size)
				_check(wr.position.x >= 0.0 and wr.end.x <= vp.x + 1.0 and wr.end.y <= dash_y + 1.0,
					"%s %s fits inside viewport and clears bottom dashboard (%s, dash_y=%.1f)" % [tag, str(wing[0]), str(wr), dash_y])

			for drawer in [["Engineering", helm._engineering], ["Ops", helm._ops], ["Command", helm._command], ["Comms", helm._comms]]:
				var dc: Control = drawer[1]
				dc.visible = true
				helm._layout_cic_panels()
				await process_frame
				var dr := dc.get_global_rect()
				_check(dr.position.x >= 0.0 and dr.end.x <= vp.x + 1.0 and dr.end.y <= dash_y + 1.0,
					"%s %s drawer fits inside viewport and clears dashboard (%s, dash_y=%.1f)" % [tag, str(drawer[0]), str(dr), dash_y])
				dc.visible = false

	# 3. Verify OrbitalTransferPanel & CicHolotableOverlay: Pilot Summary, Full-Panel Modes, 6-Part Contract Card & Focus
	root.size = Vector2i(1280, 760)
	helm._main_menu.settings_panel.set_ui_scale(1.45)
	helm._cic_holotable.visible = true
	helm._cic_holotable.set_persistent_mode(true)
	helm._layout_cic_panels()
	await process_frame
	await process_frame

	var op: Control = helm._cic_holotable.orbital_panel
	_check(op.visible, "OrbitalTransferPanel visible in persistent orbital mode")

	var pu_snap := {
		"connected": true,
		"ship_id": "hesper_01",
		"ship_visible": true,
		"frame_id": "BCI:ceres",
		"fidelity": "DOCKED",
		"docked_station_id": "ceres_low_depot",
		"docked_berth_id": "berth_alpha",
		"sim_time_s": 600.0,
		"rate_num": 1,
		"rate_den": 1,
		"paused": false,
		"main_fuel_kg": 610.0,
		"rcs_fuel_kg": 120.0,
		"temp_k": 305.0,
		"wallet_cr": 8450.0,
		"cargo_mass_kg": 1750.0,
		"cargo_cap_kg": 2000.0,
		"free_hold_kg": 250.0,
		"pilot_summary": {
			"situation": "Docked at Ceres Low Depot (Berth Alpha)",
			"attention_level": "WARN",
			"attention": "Cargo hold 88% full",
			"next_action": "Deliver or unload cargo before loading oversized contract.",
			"next_burn": {"has_burn": false, "is_estimate": true, "label": "Est. 48.5 m/s transfer burn (~18.2 kg fuel)"},
			"required_berth": {"station_id": "ceres_high_depot", "berth_id": "berth_beta", "role": "DELIVERY", "label": "Ceres High Depot · Berth Beta (Delivery)"},
			"cargo_deadline": {"has_active_contract": true, "remaining_s": 86400.0, "label": "Machine Parts due in 1.0d [ON TIME]"},
		},
		"contracts": [
			{
				"contract_id": "ctr_oversized_long_01",
				"title": "Priority Deep-Space Machine Parts Resupply for Ceres High Orbital Ring Collar Maintenance Shift Alpha-Seven",
				"source_station_id": "ceres_low_depot",
				"dest_station_id": "ceres_high_depot",
				"commodity_id": "machine_parts_kg",
				"quantity_kg": 450.0,
				"loaded_kg": 0.0,
				"delivered_kg": 0.0,
				"reward_cr": 3400.0,
				"deadline_ns": "604800000000000",
				"status": "OFFERED",
				"assigned_ship_id": null,
				"card": {
					"cargo": {"commodity_id": "machine_parts_kg", "commodity_name": "Machine Parts", "quantity_kg": 450.0, "unit": "kg", "loaded_kg": 0.0, "delivered_kg": 0.0},
					"job_reason": "Ceres High Depot fabrication bay below target reserve for scheduled collar maintenance.",
					"route": {
						"source_station_id": "ceres_low_depot", "source_station_name": "Ceres Low Depot",
						"source_berth_id": "berth_alpha", "source_berth_name": "Berth Alpha",
						"dest_station_id": "ceres_high_depot", "dest_station_name": "Ceres High Depot",
						"dest_berth_id": "berth_beta", "dest_berth_name": "Berth Beta",
					},
					"delivery_window": {"remaining_s": 604200.0, "deadline_sim_days": 7.0, "window_status": "ON_TIME"},
					"financials": {
						"gross_reward_cr": 3400.0, "gross_is_actual": true,
						"estimated_fuel_kg": 18.2, "estimated_total_cost_cr": 27.30,
						"estimated_net_pay_cr": 3372.70, "costs_are_estimates": true,
					},
					"limits": {
						"fits_ship_hold": false, "ship_free_hold_kg": 250.0,
						"partial_policy_label": "Full lot required",
						"berth_requirement": "Hard latch required at designated station collar",
						"limit_warnings": ["Requires 450 kg free hold (only 250 kg available)"],
					},
				},
			}
		],
		"catalogue": {
			"loaded": true,
			"version": "pu-sol-ceres-v1",
			"hash": "ls01_test",
			"bodies": {"ceres": {"body_id": "ceres", "name": "Ceres", "parent_id": "sol", "radius_m": 473000.0, "gm_m3_s2": 6.26284e10}},
			"stations": {
				"ceres_low_depot": {"station_id": "ceres_low_depot", "name": "Ceres Low Depot", "parent_body_id": "ceres", "public_visible": true, "elements": {"a_m": 700000.0, "e": 0.0, "m0_rad": 0.0}, "ports": [{"berth_id": "berth_alpha"}]},
				"ceres_high_depot": {"station_id": "ceres_high_depot", "name": "Ceres High Depot", "parent_body_id": "ceres", "public_visible": true, "elements": {"a_m": 3000000.0, "e": 0.0, "m0_rad": 0.7}, "ports": [{"berth_id": "berth_alpha"}, {"berth_id": "berth_beta"}]},
			},
		},
	}
	op.set_orbital_snapshot(pu_snap)
	await process_frame
	await process_frame

	# Verify Pilot Summary Bar cues visible immediately without opening secondary detail
	_check("Docked at Ceres Low Depot" in op._pilot_sit_lbl.text, "Pilot summary displays current situation")
	_check("NEXT:" in op._pilot_next_lbl.text, "Pilot summary displays next action")
	_check("[EST.]" in op._cue_burn_lbl.text and "48.5 m/s" in op._cue_burn_lbl.text, "Pilot summary displays Next Burn with [EST.] tag")
	_check("Berth Beta" in op._cue_berth_lbl.text, "Pilot summary displays Required Berth")
	_check("Machine Parts due" in op._cue_deadline_lbl.text, "Pilot summary displays Cargo Deadline")

	# Verify secondary orbital/logistics detail is progressively disclosed (collapsed by default)
	_check(not op.is_details_expanded() and not op._secondary_detail_box.visible, "Orbital secondary detail collapsed by default")
	op._detail_toggle_btn.pressed.emit()
	_check(op.is_details_expanded() and op._secondary_detail_box.visible, "Orbital secondary detail expands on toggle")
	op._detail_toggle_btn.pressed.emit()

	# Verify Unified 6-Part Contract Card & hold limit warning
	_check(op._contract_card_rows.size() == 6, "Unified Contract Card has 6 structured rows")
	_check("Machine Parts" in op._contract_card_rows[0].text and "450 kg" in op._contract_card_rows[0].text, "Card row 1 shows cargo & quantity")
	_check("fabrication bay" in op._contract_card_rows[1].text, "Card row 2 shows plain in-universe job reason")
	_check("Ceres Low Depot (Berth Alpha) -> Ceres High Depot (Berth Beta)" in op._contract_card_rows[2].text, "Card row 3 shows source/dest stations & berths")
	_check("Due T+7.0d" in op._contract_card_rows[3].text, "Card row 4 shows delivery window")
	_check("3400.00 Cr [ACTUAL]" in op._contract_card_rows[4].text and "3372.70 Cr [EST.]" in op._contract_card_rows[4].text,
		"Card row 5 separates [ACTUAL] gross reward from [EST.] costs and net pay")
	_check("HOLD LIMIT EXCEEDED" in op._contract_card_rows[5].text and "Requires 450 kg free hold" in op._contract_card_rows[5].text,
		"Card row 6 highlights ship hold limit warning clearly")

	# Verify Full-Panel Workspace Modes via CicHolotableOverlay ribbon & OrbitalTransferPanel buttons
	helm._cic_holotable._orb_market_btn.pressed.emit()
	await process_frame
	_check(op.get_workspace_view_mode() == "MARKET" and not op._left_col.visible and not op._planner_group.visible and op._market_group.visible,
		"FULL MARKET & FREIGHT hides map/planner and gives market/contracts full width")

	# Click SET ROUTE while in MARKET mode -> copies pickup station/berth and returns to SPLIT so pilot can plot
	op._plot_ctr_route_btn.pressed.emit()
	await process_frame
	_check(op.selected_station_id() == "ceres_low_depot" and op.selected_berth_id() == "berth_alpha" and op.get_workspace_view_mode() == "SPLIT",
		"SET ROUTE copies contract pickup station/berth into planner and switches out of MARKET-only view")

	helm._cic_holotable._orb_planner_btn.pressed.emit()
	await process_frame
	_check(op.get_workspace_view_mode() == "PLANNER" and op._left_col.visible and op._planner_group.visible and not op._market_group.visible,
		"FULL ROUTE PLANNER hides market clutter and dedicates workspace to map + route planner")

	op._mode_split_btn.pressed.emit()
	await process_frame
	_check(op.get_workspace_view_mode() == "SPLIT" and op._left_col.visible and op._planner_group.visible and op._market_group.visible,
		"SPLIT BRIDGE restores full two-column workspace")

	# Verify 1280x760 @ 1.45x combined minimum size & keyboard focus support
	var min_sz := op.get_combined_minimum_size()
	_check(min_sz.x <= 1280.0 and min_sz.y <= 760.0,
		"OrbitalTransferPanel min size (%.0fx%.0f) fits within 1280x760 at 1.45x scale with long contract text" % [min_sz.x, min_sz.y])
	op._mode_planner_btn.grab_focus()
	await process_frame
	_check(op._mode_planner_btn.has_focus(), "OrbitalTransferPanel buttons accept keyboard focus cleanly")
	op._contract_opt.grab_focus()
	await process_frame
	_check(op._contract_opt.has_focus(), "OrbitalTransferPanel OptionButton accepts keyboard focus cleanly")

	helm.queue_free()
	await process_frame
	print("LS-01 Godot UI checks: %d passed, %d failed" % [_passed, _failed])
	quit(0 if (_failed == 0 and _passed > 0) else 1)
