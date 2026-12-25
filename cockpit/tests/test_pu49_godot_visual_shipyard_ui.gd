extends SceneTree
## PU-49 Headless Godot UI Test: Visual Shipyard, Drive Refit & Sol Range Calculator (ADR-146)

const HelmScene := preload("res://helm.tscn")

var _passed := 0
var _failed := 0


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
		print("[PASS] " + msg)
	else:
		_failed += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] " + msg)


func _init() -> void:
	call_deferred("_run")


func _run() -> void:
	root.size = Vector2i(1280, 760)
	await process_frame
	var helm := HelmScene.instantiate()
	root.add_child(helm)
	helm.set_process(false)
	await process_frame
	await process_frame

	helm._main_menu.settings_panel.set_palette("HIGH_CONTRAST")
	helm._main_menu.settings_panel.set_ui_scale(1.45)
	helm._cic_holotable.visible = true
	helm._cic_holotable.set_persistent_mode(true)
	helm._layout_cic_panels()
	await process_frame
	await process_frame

	var op: Control = helm._cic_holotable.orbital_panel
	_check(op != null and op.visible, "OrbitalTransferPanel visible in persistent mode")

	var refit_emitted: Array[String] = []
	var buy_emitted: Array[String] = []
	op.drive_refit_requested.connect(func(dp: String) -> void: refit_emitted.push_back(dp))
	op.purchase_ship_requested.connect(func(hid: String, dp: String) -> void: buy_emitted.push_back("%s:%s" % [hid, dp]))

	var tbtn: Button = op.find_child("PuShipyardToggleBtn", true, false) as Button
	var vbox: Control = op.find_child("PuShipyardVisualBox", true, false) as Control
	var rlbl: Label = op.find_child("PuRangeReadoutLabel", true, false) as Label
	var dopt: OptionButton = op.find_child("PuRangeDrivePreviewSelect", true, false) as OptionButton
	var rbtn: Button = op.find_child("PuRangeRefitBtn", true, false) as Button
	var rgrid: Control = op.find_child("PuRangeCalcGrid", true, false) as Control
	var sgrid: Control = op.find_child("PuShipyardCardsGrid", true, false) as Control

	_check(tbtn != null and vbox != null and not vbox.visible, "Shipyard Visual Box collapsed by default")

	var snap := {
		"connected": true,
		"ship_id": "hesper_01",
		"ship_visible": true,
		"docked_station_id": "ceres_low_depot",
		"drydock": {
			"ok": true,
			"ship_id": "hesper_01",
			"hull_id": "lab_courier",
			"loadout_id": "standard",
			"docked_station_id": "ceres_low_depot",
			"station_faction_name": "Ceres Combine",
			"station_standing": {"points": 15, "tier": "TRUSTED", "discount_pct": 5},
			"open_berths": 2,
			"quote_revision": 7,
			"loadouts": [
				{"loadout_id": "standard", "title": "Standard Baseline Fit", "equipped": true, "eligible": false, "refusal_reason": "already_equipped", "cost_cr": 0.0},
			],
			"range_calculator": {
				"current_drive_profile": "epstein_torch",
				"main_fuel_kg": 2400.0,
				"main_fuel_cap_kg": 2800.0,
				"current_dv_km_s": 1280.0,
				"full_tank_dv_km_s": 1440.0,
				"reachability": {
					"local_orbit": {"label": "Local Orbit", "reachable": true, "note": "~1% tank needed"},
					"mars": {"label": "Mars", "reachable": true, "note": "~2% tank needed"},
					"saturn": {"label": "Saturn Rings", "reachable": true, "note": "~5% tank needed"},
				},
				"drive_profiles": [
					{
						"profile_id": "epstein_torch",
						"name": "Epstein Torch",
						"equipped": true,
						"cost_cr": 0.0,
						"current_dv_km_s": 1280.0,
						"full_tank_dv_km_s": 1440.0,
						"reachability": {
							"local_orbit": {"label": "Local Orbit", "reachable": true, "note": "~1% tank needed"},
							"mars": {"label": "Mars", "reachable": true, "note": "~2% tank needed"},
							"saturn": {"label": "Saturn Rings", "reachable": true, "note": "~5% tank needed"},
						},
					},
					{
						"profile_id": "ceres_courier_ntr",
						"name": "Dawn Courier NTR",
						"equipped": false,
						"cost_cr": 250.0,
						"current_dv_km_s": 4.2,
						"full_tank_dv_km_s": 5.0,
						"reachability": {
							"local_orbit": {"label": "Local Orbit", "reachable": true, "note": "~48% tank needed"},
							"mars": {"label": "Mars", "reachable": false, "note": "Need 16 km/s dv"},
							"saturn": {"label": "Saturn Rings", "reachable": false, "note": "Need 60 km/s dv"},
						},
					},
				],
			},
			"shipyard_hulls": [
				{
					"hull_id": "heavy_tug",
					"name": "Heavy Tug",
					"recommended_role": "Heavy Salvage & Bulk Hauler",
					"cargo_cap_kg": 4000.0,
					"fuel_cap_kg": 2400.0,
					"dry_mass_kg": 5200.0,
					"weapons_summary": "30mm CIWS + Tow Winch",
					"cost_cr": 2280.0,
					"eligible": true,
					"refusal_reason": null,
				},
				{
					"hull_id": "bastion_gunship",
					"name": "Bastion Gunship",
					"recommended_role": "Heavy Patrol Gunship",
					"cargo_cap_kg": 900.0,
					"fuel_cap_kg": 2600.0,
					"dry_mass_kg": 6100.0,
					"weapons_summary": "12deg Railgun + Torpedo Bay",
					"cost_cr": 3990.0,
					"eligible": false,
					"refusal_reason": "reputation_required",
				},
			],
		},
	}
	op.set_orbital_snapshot(snap)
	await process_frame

	tbtn.pressed.emit()
	await process_frame
	_check(vbox.visible and "[-]" in tbtn.text, "Shipyard Visual Box opens cleanly")
	_check("1280.0 km/s" in rlbl.text and "2400/2800" in rlbl.text, "Range readout shows current tank dv: " + rlbl.text)
	_check(rbtn.disabled and rbtn.text == "DRIVE INSTALLED", "Refit button disabled when equipped drive selected")
	_check(rgrid.get_child_count() == 3, "Reachability chips rendered for all 3 destinations: %d" % rgrid.get_child_count())
	_check(sgrid.get_child_count() == 2, "Visual shipyard rendered 2 hull cards: %d" % sgrid.get_child_count())

	# Switch drive preview to ceres_courier_ntr -> Saturn becomes MULTI-HOP & Refit enabled!
	dopt.select(1)
	dopt.item_selected.emit(1)
	await process_frame
	_check("4.2 km/s" in rlbl.text and "5.0 km/s" in rlbl.text, "Selecting NTR updates range preview: " + rlbl.text)
	_check(not rbtn.disabled and "250 Cr" in rbtn.text, "Selecting alternate drive enables REFIT DRIVE (250 Cr): " + rbtn.text)
	var sat_chip := rgrid.find_child("PuRangeChip_saturn", true, false)
	var sat_lbls: Array = sat_chip.find_children("*", "Label", true, false) if sat_chip != null else []
	_check(sat_chip != null and not sat_lbls.is_empty() and "MULTI-HOP" in (sat_lbls[0] as Label).text, "NTR preview flags Saturn as MULTI-HOP")

	rbtn.pressed.emit()
	_check(refit_emitted == ["ceres_courier_ntr"], "PuRangeRefitBtn emits drive_refit_requested cleanly")

	# Purchase eligible Heavy Tug vs locked Bastion Gunship
	var buy_tug: Button = op.find_child("VisualBuyHullBtn_heavy_tug", true, false) as Button
	var buy_bas: Button = op.find_child("VisualBuyHullBtn_bastion_gunship", true, false) as Button
	_check(buy_tug != null and not buy_tug.disabled and "HEAVY TUG" in buy_tug.text, "Eligible hull has active BUY button")
	_check(buy_bas != null and buy_bas.disabled and "LOCKED" in buy_bas.text, "Locked hull disabled with LOCKED reason")
	buy_tug.pressed.emit()
	_check(buy_emitted == ["heavy_tug:ceres_courier_ntr"], "Visual buy button emits hull + selected drive: " + str(buy_emitted))

	# Undocked disables refit button
	var snap_undock := snap.duplicate(true)
	snap_undock["docked_station_id"] = ""
	snap_undock["drydock"]["docked_station_id"] = null
	op.set_orbital_snapshot(snap_undock)
	await process_frame
	_check(rbtn.disabled, "Refit button disabled when undocked")

	var min_sz: Vector2 = op.get_combined_minimum_size()
	_check(min_sz.x <= 1280.0 and min_sz.y <= 760.0, "Open Visual Shipyard fits 1280x760 @ 1.45x: %s" % [str(min_sz)])

	print("PU-49 Godot UI: %d/%d checks passed (%d failed)" % [_passed, _passed + _failed, _failed])
	quit(0 if _failed == 0 else 1)
