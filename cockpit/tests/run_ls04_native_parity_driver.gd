extends SceneTree
## LS-04 Headless Godot Live HTTP Parity Driver (invoked by tests/test_ls04_native_godot_creator_parity.py).
## Drives the REAL Native Godot `CreationSuiteWorkspace` + `CreatorApiClient` against a live Python
## CreatorStudioServer / PersistentApiGateway over HTTP for bidirectional Web <-> Godot verification.

const WorkspaceScript = preload("res://menu/creation_suite_workspace.gd")


func _init() -> void:
	call_deferred("_run")


func _write_out(path: String, doc: Dictionary) -> void:
	if path.is_empty():
		return
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f != null:
		f.store_string(JSON.stringify(doc, "  "))
		f.close()


func _fail(out_path: String, msg: String, extra: Dictionary = {}) -> void:
	var payload := {"ok": false, "error": msg}
	for k in extra:
		payload[k] = extra[k]
	_write_out(out_path, payload)
	push_error("LS04_DRIVER_FAIL: " + msg)
	quit(1)


func _run() -> void:
	var action := OS.get_environment("LS04_ACTION").strip_edges()
	var url := OS.get_environment("LS04_URL").strip_edges()
	var tok := OS.get_environment("LS04_TOKEN").strip_edges()
	var admin_tok := OS.get_environment("LS04_ADMIN_TOKEN").strip_edges()
	var scen_id := OS.get_environment("LS04_SCENARIO_ID").strip_edges()
	var camp_id := OS.get_environment("LS04_CAMPAIGN_ID").strip_edges()
	var pack_id := OS.get_environment("LS04_PACK_ID").strip_edges()
	var pack_path := OS.get_environment("LS04_PACK_PATH").strip_edges()
	var bad_pack_path := OS.get_environment("LS04_BAD_PACK_PATH").strip_edges()
	var out_path := OS.get_environment("LS04_OUT_JSON").strip_edges()

	var ws := WorkspaceScript.new()
	root.add_child(ws)
	await process_frame

	ws.configure_endpoint(url, tok, "", not tok.is_empty())
	var cat_res: Dictionary = await ws.connect_and_refresh(false)
	if not cat_res.get("ok", false):
		_fail(out_path, "catalogue_connect_failed:" + str(cat_res.get("error", "")))
		return

	if action == "web_to_godot_edit_and_pack":
		# 1. Reopen Web-authored Freight Contract scenario in Native Godot MissionTab
		ws.switch_suite("cs02")
		var mtab: Control = ws.mission_tab
		var m_load: Dictionary = await mtab.load_scenario_by_id(scen_id, false)
		if not m_load.get("ok", false):
			_fail(out_path, "godot_load_web_scenario_failed:" + str(m_load.get("error", "")))
			return
		# Edit freight contract reward & cargo label + scenario title in native Godot UI
		mtab.switch_subtab("contracts")
		mtab._title_edit.text = "Ceres Ice Freight Run (Godot Edited)"
		mtab._ctr_reward_edit.text = "1350"
		mtab._ctr_cargo_edit.text = "Refined Ice Core · 480 kg · Godot Verified"
		mtab._sync_contract_from_ui()
		var m_val: Dictionary = await mtab.validate_current(false)
		if not m_val.get("ok", false) or not bool((m_val.get("data", {}) as Dictionary).get("valid", false)):
			_fail(out_path, "godot_validate_edited_mission_failed", {"val": m_val})
			return
		var m_save: Dictionary = await mtab.save_current()
		if not m_save.get("ok", false):
			_fail(out_path, "godot_save_edited_mission_failed", {"save": m_save})
			return
		var m_dry: Dictionary = await mtab.dry_run_current()
		if not m_dry.get("ok", false):
			_fail(out_path, "godot_dry_run_mission_failed", {"dry": m_dry})
			return

		# 2. Reopen Web-authored Campaign in Native Godot StoryCampaignTab, edit, validate, walkthrough & save
		ws.switch_suite("cs03")
		var stab: Control = ws.story_tab
		var c_load: Dictionary = await stab.load_campaign_by_id(camp_id)
		if not c_load.get("ok", false):
			_fail(out_path, "godot_load_web_campaign_failed:" + str(c_load.get("error", "")))
			return
		stab._camp_title_edit.text = "Belt Freight Arc (Godot Edited)"
		stab._node_brief_edit.text = "Edited in Native Godot Creation Suite before pack export."
		stab._sync_node_from_ui()
		var c_val: Dictionary = await stab.validate_current()
		if not c_val.get("ok", false) or not bool((c_val.get("data", {}) as Dictionary).get("valid", false)):
			_fail(out_path, "godot_validate_edited_campaign_failed", {"val": c_val})
			return
		var c_save: Dictionary = await stab.save_campaign()
		if not c_save.get("ok", false):
			_fail(out_path, "godot_save_edited_campaign_failed", {"save": c_save})
			return
		var s_dry: Dictionary = await stab.simulate_story_walkthrough()
		if not s_dry.get("ok", false):
			_fail(out_path, "godot_story_walkthrough_failed", {"dry": s_dry})
			return

		# 3. Reload catalogue & export .ssv3pack containing both scenario & campaign
		await ws.connect_and_refresh(false)
		ws.switch_suite("cs08")
		var ptab: Control = ws.proving_packs_tab
		ptab._pk_id_edit.text = pack_id
		ptab._pk_ver_edit.text = "1.0.0"
		ptab._pk_title_edit.text = "Web to Godot Parity Pack"
		ptab._pk_author_edit.text = "NativeGodot"
		var pk_res: Dictionary = await ptab.build_and_export_pack({"scenarios": [scen_id], "campaigns": [camp_id]}, pack_path)
		if not pk_res.get("ok", false):
			_fail(out_path, "godot_pack_export_failed", {"pack": pk_res})
			return

		_write_out(out_path, {
			"ok": true,
			"scenario": mtab.current_doc,
			"campaign": stab.campaign_doc,
			"mission_dry_run": m_dry.get("data", {}),
			"story_walkthrough": s_dry.get("data", {}),
			"pack_build": pk_res.get("data", {}),
		})
		ws.queue_free()
		quit(0)
		return

	if action == "godot_author_freight_and_campaign":
		# Direction B Step 1: Author freight contract + small campaign natively in Godot!
		ws.switch_suite("cs02")
		var mtab: Control = ws.mission_tab
		var p_res: Dictionary = await mtab.load_preset("freight_contract")
		if not p_res.get("ok", false):
			_fail(out_path, "godot_load_freight_preset_failed", {"res": p_res})
			return
		mtab._id_edit.text = scen_id
		mtab._title_edit.text = "Godot Native Freight Haul"
		mtab.switch_subtab("contracts")
		mtab._ctr_id_edit.text = "godot_ice_haul_01"
		mtab._ctr_title_edit.text = "Deliver Ice Core to Tycho South Collar"
		mtab._ctr_customer_edit.text = "Tycho Dock Authority"
		mtab._ctr_cargo_edit.text = "Cryo Ice Core (480 kg)"
		mtab._ctr_reward_edit.text = "1100"
		mtab._ctr_deadline_edit.text = "4200"
		mtab._sync_contract_from_ui()
		var m_val: Dictionary = await mtab.validate_current(false)
		if not m_val.get("ok", false) or not bool((m_val.get("data", {}) as Dictionary).get("valid", false)):
			_fail(out_path, "godot_author_mission_validate_failed", {"val": m_val})
			return
		var m_save: Dictionary = await mtab.save_current()
		if not m_save.get("ok", false):
			_fail(out_path, "godot_author_mission_save_failed", {"save": m_save})
			return
		var m_dry: Dictionary = await mtab.dry_run_current()
		if not m_dry.get("ok", false):
			_fail(out_path, "godot_author_mission_dry_run_failed", {"dry": m_dry})
			return

		# Author small 2-mission campaign referencing scen_id
		ws.switch_suite("cs03")
		var stab: Control = ws.story_tab
		stab.apply_campaign_doc({
			"campaign_id": camp_id,
			"title": "Godot Native Freight Arc",
			"description": "Authored natively in Godot Creation Suite.",
			"entry_node_id": "m1_godot_haul",
			"missions": [
				{
					"node_id": "m1_godot_haul",
					"scenario_id": scen_id,
					"act": 1,
					"mission_num": 1,
					"title": "Cryo Ice Haul",
					"default_hull": "heavy_tug",
					"brief": "Deliver cryo ice core on time.",
					"default_next_node_id": "m2_belt_watch",
					"next_mission_rules": [],
				},
				{
					"node_id": "m2_belt_watch",
					"scenario_id": "encounter_01",
					"act": 1,
					"mission_num": 2,
					"title": "Return Escort",
					"default_hull": "corvette_escort",
					"brief": "Clear the return corridor.",
					"default_next_node_id": null,
					"next_mission_rules": [],
				},
			],
		}, true)
		var c_val: Dictionary = await stab.validate_current()
		if not c_val.get("ok", false) or not bool((c_val.get("data", {}) as Dictionary).get("valid", false)):
			_fail(out_path, "godot_author_campaign_validate_failed", {"val": c_val})
			return
		var c_save: Dictionary = await stab.save_campaign()
		if not c_save.get("ok", false):
			_fail(out_path, "godot_author_campaign_save_failed", {"save": c_save})
			return

		_write_out(out_path, {
			"ok": true,
			"scenario": mtab.current_doc,
			"campaign": stab.campaign_doc,
			"mission_dry_run": m_dry.get("data", {}),
		})
		ws.queue_free()
		quit(0)
		return

	if action == "godot_import_pack_and_reopen":
		# Direction B Step 3: Import Web-exported .ssv3pack into clean server & reopen in Native Godot!
		ws.switch_suite("cs08")
		var ptab: Control = ws.proving_packs_tab
		var imp_res: Dictionary = await ptab.import_pack_from_path(pack_path)
		if not imp_res.get("ok", false):
			_fail(out_path, "godot_import_pack_failed", {"imp": imp_res})
			return
		await ws.connect_and_refresh(false)
		ws.switch_suite("cs02")
		var m_load: Dictionary = await ws.mission_tab.load_scenario_by_id(scen_id, false)
		if not m_load.get("ok", false):
			_fail(out_path, "godot_reopen_scenario_after_import_failed", {"load": m_load})
			return
		ws.switch_suite("cs03")
		var c_load: Dictionary = await ws.story_tab.load_campaign_by_id(camp_id)
		if not c_load.get("ok", false):
			_fail(out_path, "godot_reopen_campaign_after_import_failed", {"load": c_load})
			return
		_write_out(out_path, {
			"ok": true,
			"import": imp_res.get("data", {}),
			"scenario": ws.mission_tab.current_doc,
			"campaign": ws.story_tab.campaign_doc,
		})
		ws.queue_free()
		quit(0)
		return

	if action == "godot_negative_and_rbac_checks":
		# 1. Invalid freight contract (negative reward & missing berth) rejected by Python validator
		ws.switch_suite("cs02")
		var mtab: Control = ws.mission_tab
		mtab.apply_doc({
			"scenario_id": "custom_bad_freight",
			"title": "Bad Freight",
			"seed": 1,
			"enabled_seats": ["helm", "engineering", "ops"],
			"ship": {"id": "s1", "hull_id": "heavy_tug", "physics_model": "expanse_v1", "position_m": [0, 0, 0], "velocity_mps": [0, 0, 0]},
			"contacts": [{"id": "b1", "kind": "berth", "position_m": [500, 0, 0], "velocity_mps": [0, 0, 0]}],
			"berth": {"id": "b1", "position_m": [500, 0, 0], "velocity_mps": [0, 0, 0]},
			"contracts": [{"id": "bad_ctr", "kind": "haul_salvage", "title": "Bad", "target_id": "missing_pod", "dest_berth": "missing_berth", "reward_credits": -50, "deadline_s": 3600}],
			"objective": {"type": "sector_sandbox", "berth_id": "b1"},
		}, false)
		var bad_m_val: Dictionary = await mtab.validate_current(false)

		# 2. Cyclic campaign DAG rejected by Python linter
		ws.switch_suite("cs03")
		var stab: Control = ws.story_tab
		stab.apply_campaign_doc({
			"campaign_id": "custom_cycle_camp",
			"title": "Cyclic Arc",
			"entry_node_id": "n1",
			"missions": [
				{"node_id": "n1", "scenario_id": "encounter_01", "act": 1, "mission_num": 1, "title": "N1", "default_next_node_id": "n2", "next_mission_rules": []},
				{"node_id": "n2", "scenario_id": "encounter_01", "act": 1, "mission_num": 2, "title": "N2", "default_next_node_id": "n1", "next_mission_rules": []},
			],
		}, false)
		var bad_c_val: Dictionary = await stab.validate_current()

		# 3. Non-admin CAPTAIN token blocked with 403 on Live Director state & spawn AND creator save
		ws.switch_suite("cs04")
		var dtab: Control = ws.director_tab
		var unauth_state: Dictionary = await dtab.refresh_state(true)
		var unauth_spawn: Dictionary = await dtab.spawn_entity(true)
		var unauth_save: Dictionary = await mtab.save_current()

		# 4. Switch to ADMIN token -> Live Director succeeds (200) and tampered .ssv3pack is quarantined (400 quarantined=true)
		ws.configure_endpoint(url, admin_tok, "", true)
		var admin_state: Dictionary = await dtab.refresh_state(true)
		var admin_hail: Dictionary = await dtab.dispatch_hail_or_contract(true)
		ws.switch_suite("cs08")
		var bad_pk: Dictionary = await ws.proving_packs_tab.import_pack_from_path(bad_pack_path)

		_write_out(out_path, {
			"ok": true,
			"bad_mission_valid": bool((bad_m_val.get("data", {}) as Dictionary).get("valid", true)),
			"bad_mission_error": str((bad_m_val.get("data", {}) as Dictionary).get("error", "")),
			"bad_campaign_valid": bool((bad_c_val.get("data", {}) as Dictionary).get("valid", true)),
			"bad_campaign_error": str((bad_c_val.get("data", {}) as Dictionary).get("error", "")),
			"unauth_director_state_status": int(unauth_state.get("status", 0)),
			"unauth_director_state_error": str(unauth_state.get("error", "")),
			"unauth_director_spawn_status": int(unauth_spawn.get("status", 0)),
			"unauth_director_spawn_error": str(unauth_spawn.get("error", "")),
			"unauth_creator_save_status": int(unauth_save.get("status", 0)),
			"admin_director_state_status": int(admin_state.get("status", 0)),
			"admin_director_hail_status": int(admin_hail.get("status", 0)),
			"bad_pack_status": int(bad_pk.get("status", 0)),
			"bad_pack_quarantined": bool((bad_pk.get("data", {}) as Dictionary).get("quarantined", false)),
			"bad_pack_error": str((bad_pk.get("data", {}) as Dictionary).get("error", "")),
		})
		ws.queue_free()
		quit(0)
		return

	_fail(out_path, "unknown_ls04_action:" + action)
