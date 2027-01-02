extends PanelContainer
## PU-07/PU-08: Catalogue-Driven Orbital Transfer Planner, Persistent View & Return-After-Absence Summary Panel.
## Embedded inside the existing CIC / Cockpit workspace (NO second cockpit).
## Driven completely by paged /api/v2/catalogue/bodies data, authoritative server poses,
## per-station docking berths (ports), and live /api/v2/stations/{id}/services finite stock records.

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const ExpanseTokens = preload("res://theme/expanse_tokens.gd")
const ShiposMessages = preload("res://shipos_messages.gd")

signal plan_compute_requested(dest_station_id: String)
signal destination_selected(dest_station_id: String, dest_berth_id: String)
signal candidate_selected(plan_id: String)
signal plan_approve_requested(plan_id: String, candidate_hash: String)
signal plan_action_requested(action: String)
signal station_service_requested(service: String)
signal career_refuel_requested(amount_kg: float)
signal crew_ops_action_requested(payload: Dictionary)
signal company_action_requested(payload: Dictionary)
signal passenger_action_requested(payload: Dictionary)
signal fleet_ops_action_requested(payload: Dictionary)
signal clock_rate_requested(rate: int)
signal career_profile_requested(profile_id: String)
signal recovery_preview_requested(mode: String)
signal recovery_commit_requested
signal open_web_requested
signal return_to_menu_requested
signal resync_tokens_requested
signal standing_orders_changed(orders: Dictionary)
signal helm_seat_toggled(claim: bool)
signal comms_send_requested(target_id: String, body: String)
signal contract_accept_requested(contract_id: String)
signal contract_cancel_requested(contract_id: String)
signal standing_enroll_requested(series_id: String)
signal bounty_accept_requested(bounty_id: String)
signal bounty_cancel_requested(bounty_id: String)
signal commission_replacement_requested(station_id: String)
signal trade_action_requested(action: String, payload: Dictionary)
signal fly_bridge_requested
signal ship_switch_requested(ship_id: String)
signal advance_milestone_requested(milestone: String)
signal drive_refit_requested(drive_profile: String)
signal loadout_refit_requested(loadout_id: String)
signal purchase_ship_requested(hull_id: String, drive_profile: String)
signal hangar_transfer_requested(action: String, commodity_id: String, amount_kg: float)
signal refinery_start_requested(recipe_id: String, batches: int)
signal refinery_cancel_requested(job_id: String)
signal charter_action_requested(payload: Dictionary)
signal wallet_transfer_requested(to_account_id: String, amount_cr: float, memo: String)
signal rendezvous_requested(target_id: String, advance: bool)
signal ambient_events_action_requested(payload: Dictionary)
signal crisis_trigger_requested(kind: String)
signal workspace_view_changed(mode: String)
signal mobile_deck_requested(deck: String)
signal mobile_feedback(msg: String, is_error: bool)

var _mobile_decks: Dictionary = {}
var _mobile_scroll: ScrollContainer
var _mobile_map_info: Label
var _mobile_station_select: OptionButton
var _mobile_station_ids: Array[String] = []
var _mobile_link_status := "OFFLINE"
var _mobile_map_selection := ""
var _mobile_vitals: Label
signal pu_audio_toggled(enabled: bool)
signal pu_audio_cue_requested(cue_kind: String)
signal story_arc_start_requested(arc_id: String)
signal story_arc_choice_requested(arc_id: String, choice_id: String)
signal story_arc_claim_requested(arc_id: String, choice_id: String)
signal career_opener_action_requested(action: String)
signal payoff_ack_requested(card_id: String)
signal uat_feedback_requested()
signal uat_checklist_requested()
signal hail_reply_requested(hail_id: String, choice_id: String)
signal black_box_decode_requested(box_id: String)

var palette_mode := "DEFAULT"
var ui_font_scale := 1.0
var _workspace_view_mode := "SPLIT"
var _details_expanded := false
var _state: Dictionary = {}
var _candidates: Array = []
var _selected_idx := 0
var _dest_station_id := ""
var _dest_berth_id := ""
var _dest_ids: Array[String] = []
var _berth_ids: Array[String] = []
var _ship_ids: Array[String] = []
var _ship_list_sig := ""
var _dest_list_sig := ""
var _last_auto_dock_id := ""
var _reserve_choices := [20.0, 30.0, 40.0, 80.0, 120.0]
var _arrival_mode := "DOCK"
var _arrival_modes: Array[String] = ["DOCK", "RENDEZVOUS", "ORBIT", "FLYBY"]
var _map_view_mode := "AUTO"
var _map_views: Array[String] = ["AUTO", "LOCAL", "SYSTEM", "SOL"]
var _moon_filter_mode := "MAJOR"
var _moon_filters: Array[String] = ["MAJOR", "NAMED", "ALL"]
var _system_planet_id := ""
var _inspected_moon_id := ""
var _last_drawn_moons: Array[Dictionary] = []
var _map_zoom := 1.0
var _map_pan_px := Vector2.ZERO
var _map_hit_targets: Array[Dictionary] = []
var _map_hover_id := ""
var _map_hover_label := ""
var _last_drawn_contacts: Array[Dictionary] = []
const MAP_MIN_ZOOM := 0.5
const MAP_MAX_ZOOM := 12.0

var _absence_banner: PanelContainer
var _absence_title: Label
var _absence_body: Label
var _auth_bar: PanelContainer
var _auth_bar_sb: StyleBoxFlat
var _auth_bar_lbl: Label
var _resync_btn: Button
var _recovery_bar: PanelContainer
var _rec_lbl: Label
var _pf_btn: Button
var _pa_btn: Button
var _commit_rec_btn: Button
var _map_canvas: Control
var _phase_lbl: Label
var _phase_bar: ProgressBar
var _status_lbl: Label
var _events_lbl: Label
var _feedback_lbl: Label
var _hdr_lbl: Label
var _dest_lbl: Label
var _dest_select: OptionButton
var _berth_lbl: Label
var _berth_select: OptionButton
var _ship_select: OptionButton
var _cross_body_lbl: Label
var _plot_btn: Button
var _cand_box: VBoxContainer
var _cand_btns: Array[Button] = []
var _cand_plan_ids: Array[String] = []
var _approve_btn: Button
var _hold_btn: Button
var _resume_btn: Button
var _abort_btn: Button
var _take_helm_btn: Button
var _fly_bridge_btn: Button
var _skip_flip_btn: Button
var _skip_approach_btn: Button
var _refuel_btn: Button
var _refuel_full_btn: Button
var _rcs_btn: Button
var _repair_btn: Button
var _rearm_btn: Button
var _commission_btn: Button
var _drive_refit_opt: OptionButton
var _refit_drive_btn: Button
var _drive_profile_ids: Array[String] = ["epstein_torch", "fusion_torch", "ceres_courier_ntr"]
var _last_synced_drive := ""
var _drydock_standing_lbl: Label
var _crew_maint_lbl: Label
var _crew_practice_opt: OptionButton
var _crew_sub_opt: OptionButton
var _crew_inspect_btn: Button
var _crew_prov_btn: Button
var _crew_overhaul_btn: Button
var _crew_order_act_btn: Button
var _crew_order_cancel_btn: Button
var _crew_roster_row: HFlowContainer
var _crew_member_opt: OptionButton
var _crew_member_act_btn: Button
var _crew_roster_sig := ""
var _crew_roster_actions: Array[Dictionary] = []
var _active_maint_order_id := ""
var _active_maint_order_status := ""
var _company_ops_row: HFlowContainer
var _co_name_edit: LineEdit
var _co_cap_edit: LineEdit
var _co_found_btn: Button
var _co_assign_btn: Button
var _co_route_src_opt: OptionButton
var _co_route_dst_opt: OptionButton
var _co_route_comm_opt: OptionButton
var _co_route_kg_edit: LineEdit
var _co_route_start_btn: Button
var _co_route_toggle_btn: Button
var _active_company_id := ""
var _active_company_route_id := ""
var _active_company_route_status := ""
var _pax_ops_row: HFlowContainer
var _pax_manifest_opt: OptionButton
var _pax_primary_btn: Button
var _pax_divert_btn: Button
var _pax_cancel_btn: Button
var _pax_sig := ""
var _pax_items: Array[Dictionary] = []
var _mission_pax_manifest_id := ""
var _mission_pax_dest_sid := ""
var _mission_pax_revision := 0
var _loadout_refit_opt: OptionButton
var _refit_loadout_btn: Button
var _buy_hull_opt: OptionButton
var _buy_ship_btn: Button
var _drydock_loadout_ids: Array[String] = []
var _drydock_hull_ids: Array[String] = []
var _drydock_sig := ""
var _hangar_lbl: Label
var _hangar_comm_opt: OptionButton
var _hangar_qty_edit: LineEdit
var _hangar_deposit_btn: Button
var _hangar_withdraw_btn: Button
var _hangar_pump_btn: Button
var _refinery_recipe_opt: OptionButton
var _refinery_batches_opt: OptionButton
var _refinery_start_btn: Button
var _refinery_cancel_btn: Button
var _refinery_recipe_ids: Array[String] = []
var _active_refinery_job_id := ""
var _hangar_sig := ""
var _career_lbl: Label
var _wallet_transfer_row: HFlowContainer
var _wallet_to_edit: LineEdit
var _wallet_amt_edit: LineEdit
var _wallet_memo_edit: LineEdit
var _wallet_send_btn: Button
var _receipts_lbl: Label
var _company_lbl: Label
var _pax_lbl: Label
var _passenger_watch: VBoxContainer
var _passenger_watch_text: Label
var _watch_buttons: Dictionary = {}
var _watch_manifest := ""
var _watch_quiet_mode := false
var _watch_ready_booking_id := ""
var _watch_cancel_booking_id := ""
var _watch_next_practice := "CONSERVATIVE"
var _watch_rest_crew_id := ""
var _watch_last_action_sig := ""
var _fleet_ops_lbl: Label
var _fleet_ops_row: HFlowContainer
var _fleet_ops_opt: OptionButton
var _fleet_ops_primary_btn: Button
var _fleet_ops_nav_btn: Button
var _refuel_he3_btn: Button
var _tender_refuel_btn: Button
var _tender_offload_btn: Button
var _rad_decon_btn: Button
var _fleet_ops_items: Array[Dictionary] = []
var _fleet_ops_sig := ""
var _charter_mode_opt: OptionButton
var _charter_dest_opt: OptionButton
var _charter_comm_opt: OptionButton
var _charter_start_btn: Button
var _charter_stop_btn: Button
var _has_active_charter := false
var _ambient_events_lbl: Label
var _ambient_toggle_btn: Button
var _ambient_cadence_opt: OptionButton
var _ambient_enabled := true
var _ambient_events_trigger_btn: Button
var _sector_crisis_lbl: Label
var _crisis_kind_opt: OptionButton
var _rescue_fly_btn: Button
var _rescue_target_id := ""
var _sector_crisis_trigger_btn: Button
var _comms_deck_box: PanelContainer
var _comms_deck_title_lbl: Label
var _comms_deck_hail_lbl: Label
var _comms_choice_row: HFlowContainer
var _comms_choice_btns: Array[Button] = []
var _comms_active_hail_id := ""
var _comms_active_choice_ids: Array[String] = []
var _comms_decode_btn: Button
var _comms_decode_box_id := ""
var _comms_history_lbl: Label
var _mobile_absence_lbl: Label
var _mobile_journey_row: HFlowContainer
var _mobile_journey_lbl: Label
var _mobile_journey_btn: Button
var _mobile_journey_action_kind := ""
var _mobile_journey_action_id := ""
var _max_temp_btn: Button
var _max_temp_choices: Array[float] = [650.0, 750.0, 850.0, 950.0, 1050.0]
var _spot_qty_edit: LineEdit
var _sol_arbitrage_lbl: Label
var _dock_lbl: Label
var _clock_lbl: Label
var _rate_btns: Dictionary = {}
var _web_btn: Button
var _menu_btn: Button
var _feedback_btn: Button
var _uat_checklist_btn: Button
var _offline_auto_btn: Button
var _reserve_btn: Button
var _helm_seat_btn: Button
var _map_view_btn: Button
var _moon_filter_btn: Button
var _moon_info_lbl: Label
var _map_zoom_out_btn: Button
var _map_zoom_in_btn: Button
var _map_recenter_btn: Button
var _arrival_mode_lbl: Label
var _arrival_mode_opt: OptionButton
var _cand_meta_lbl: Label
var _comms_lbl: Label
var _hail_input: LineEdit
var _hail_btn: Button
var _cargo_lbl: Label
var _logistics_lbl: Label
var _contract_opt: OptionButton
var _contract_ids: Array[String] = []
var _contracts_sig := ""
var _accept_ctr_btn: Button
var _load_ctr_btn: Button
var _deliver_ctr_btn: Button
var _cancel_ctr_btn: Button
var _comm_opt: OptionButton
var _comm_ids: Array[String] = [
	"water_ice_kg",
	"potable_water_kg",
	"filtration_spares_kg",
	"machine_parts_kg",
	"rations_kg",
	"volatiles_kg",
	"hab_upgrades_lot",
	"o2_kg",
	"medical_kg",
	"refined_ore_kg",
]
var _buy_spot_btn: Button
var _sell_spot_btn: Button
var _stop_xfer_btn: Button
var _market_detail_lbl: Label
var _station_projects_lbl: Label
var _mobile_trade_projects_lbl: Label
var _hub_bulletin_lbl: Label
var _mobile_hub_bulletin_lbl: Label
var _standing_opt: OptionButton
var _standing_ids: Array[String] = []
var _standing_sig := ""
var _enroll_standing_btn: Button
var _bounty_opt: OptionButton
var _bounty_ids: Array[String] = []
var _bounties_sig := ""
var _accept_bounty_btn: Button
var _cancel_bounty_btn: Button
var _contract_pay_detail_lbl: Label
var _contract_return_row: HBoxContainer
var _contract_return_lbl: Label
var _select_return_btn: Button
var _return_load_cid := ""
var _pilot_summary_bar: PanelContainer
var _pilot_summary_sb: StyleBoxFlat
var _pilot_attn_pill: Label
var _pilot_sit_lbl: Label
var _pilot_next_lbl: Label
var _cue_burn_lbl: Label
var _cue_berth_lbl: Label
var _cue_deadline_lbl: Label
var _mode_split_btn: Button
var _mode_planner_btn: Button
var _mode_market_btn: Button
var _left_col: VBoxContainer
var _right_scroll: ScrollContainer
var _planner_group: VBoxContainer
var _market_group: VBoxContainer
var _detail_toggle_btn: Button
var _secondary_detail_box: VBoxContainer
var _plot_ctr_route_btn: Button
var _contract_card_panel: PanelContainer
var _contract_card_rows: Array[Label] = []
# PU-41 Godot Cockpit Parity: Simple/Advanced Mode, Active Mission Card, Local-First Jobs & Spot Drawer
var _ui_mode: String = "simple"
var _ui_simple_btn: Button
var _ui_advanced_btn: Button
var _advanced_nodes: Array[Control] = []
var _contract_scope: String = "local"
var _freight_coaching: OptionButton
var _freight_coaching_manual: bool = false
var _career_profile_opt: OptionButton
var _career_profile_ids: Array[String] = ["RELAXED", "STANDARD", "DEMANDING"]
var _ctr_scope_local_btn: Button
var _ctr_scope_all_btn: Button
var _ctr_scope_note_lbl: Label
var _ceres_career_label: Label
var _ceres_career_actions: HFlowContainer
var _ceres_career_signature := ""
var _mission_card_panel: PanelContainer
var _mission_card_sb: StyleBoxFlat
var _mission_badge_lbl: Label
var _mission_cost_lbl: Label
var _mission_title_lbl: Label
var _mission_warn_lbl: Label
var _mission_steps_box: VBoxContainer
var _mission_step_lbls: Array[Label] = []
var _mission_primary_btn: Button
var _mission_cancel_btn: Button
var _mission_return_row: HFlowContainer
var _mission_return_lbl: Label
var _mission_return_btn: Button
var _mission_return_contract_id: String = ""
var _mission_action: String = "browse_jobs"
var _mission_contract_id: String = ""
var _mission_phase_b_target_id: String = ""
var _mission_phase_b_payload: Dictionary = {}
var _spot_toggle_btn: Button
var _spot_trade_box: VBoxContainer
# PU-47 Godot Parity: Burn Timeline, Cargo/Refinery Progress Bars & Audio Bridge Cues
var _sound_toggle_btn: Button
var _pu_audio_enabled: bool = true
var _audio_seeded: bool = false
var _audio_ship_id: String = ""
var _audio_last_dock: String = ""
var _audio_last_plan: String = ""
var _audio_last_xfer_cnt: int = 0
var _audio_last_hail: String = ""
var _audio_last_attn: String = "OK"
var _burn_timeline_card: PanelContainer
var _burn_seg_accel: Label
var _burn_seg_flip: Label
var _burn_seg_brake: Label
var _burn_eta_lbl: Label
var _cargo_progress_wrap: VBoxContainer
var _cargo_progress_lbl: Label
var _cargo_progress_bar: ProgressBar
var _refinery_progress_wrap: VBoxContainer
var _refinery_progress_lbl: Label
var _refinery_progress_bar: ProgressBar
var _fleet_summary_lbl: Label
var _fleet_toggle_btn: Button
var _fleet_overview_box: VBoxContainer
var _fleet_readout_lbl: Label
var _fleet_cards_grid: VBoxContainer
var _fleet_cards_sig: String = ""
# PU-49 Godot Parity: Visual Shipyard & Interplanetary Range Calculator
var _shipyard_toggle_btn: Button
var _shipyard_visual_box: VBoxContainer
var _range_readout_lbl: Label
var _range_drive_opt: OptionButton
var _range_refit_btn: Button
var _range_calc_grid: HFlowContainer
var _shipyard_cards_grid: VBoxContainer
var _range_profile_ids: Array[String] = []
var _range_drive_sig: String = ""
var _visual_shipyard_sig: String = ""
var _story_arc_lbl: Label
var _career_opener_row: HBoxContainer
var _career_opener_lbl: Label
var _career_opener_action_btn: Button
var _career_opener_skip_btn: Button
var _radio_ticker_lbl: Label
var _stealth_port_lbl: Label
var _payoff_row: HBoxContainer
var _payoff_lbl: Label
var _payoff_dismiss_btn: Button
var _active_payoff_card_id: String = ""
# PU-50 Godot Parity: Interactive Faction Story Arcs & Fire Solution HUD
var _fire_sol_banner_lbl: Label
var _story_arcs_toggle_btn: Button
var _story_arcs_box: VBoxContainer
var _story_arcs_readout_lbl: Label
var _story_arc_cards_grid: VBoxContainer
var _story_arc_choice_by_id: Dictionary = {}
var _story_arc_srv_choice_by_id: Dictionary = {}
var _story_arcs_sig: String = ""
var _mission_story_arc_id: String = ""
var _mission_story_choice_id: String = ""


static func _frame_primary_body(frame_id: String) -> String:
	var parts := frame_id.split(":")
	if parts.size() >= 2 and not parts[1].is_empty():
		return parts[1]
	return "ceres"


static func _humanize_token(raw: String) -> String:
	var s := raw.strip_edges()
	if s.is_empty():
		return ""
	var low := s.to_lower()
	if low.ends_with("_kg"):
		s = s.substr(0, s.length() - 3)
		low = s.to_lower()
	for pref in ["wallet_player_", "wallet_", "acct_", "acc_"]:
		if low.begins_with(pref) and s.length() > pref.length():
			s = s.substr(pref.length())
			low = s.to_lower()
			break
	match low:
		"coast_numeric", "coast_analytic":
			return "Coasting"
		"powered":
			return "Powered Burn"
		"intra_soi":
			return "Local Orbit"
		"interplanetary":
			return "Interplanetary"
		"burn_1":
			return "Departure Burn"
		"burn_2":
			return "Insertion Burn"
		"final_approach":
			return "Final Approach"
		"in_progress":
			return "In Progress"
		"loss_replacement":
			return "Loss Replacement"
		"sol_icrf":
			return "Sol Inertial"
	var parts := s.replace("-", "_").split("_", false)
	var out: Array[String] = []
	for p in parts:
		var ps := str(p)
		var pl := ps.to_lower()
		if pl in ["rcs", "pdc", "o2", "npc", "au", "l4", "l5", "sol", "hq", "soi"]:
			out.push_back(ps.to_upper())
		elif ps.is_valid_int():
			out.push_back(ps)
		else:
			out.push_back(ps.substr(0, 1).to_upper() + ps.substr(1).to_lower())
	return " ".join(out) if not out.is_empty() else s


func _pretty_station(station_id: String) -> String:
	var sid := station_id.strip_edges()
	if sid.is_empty():
		return ""
	var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	var stations: Dictionary = cat.get("stations", {}) if cat.get("stations") is Dictionary else {}
	if stations.has(sid) and stations[sid] is Dictionary:
		var nm := str((stations[sid] as Dictionary).get("name", ""))
		if not nm.is_empty():
			return nm
	return _humanize_token(sid)


func _pretty_frame_plain(frame_id: String) -> String:
	var f := frame_id.strip_edges()
	if f.is_empty():
		return "Local Orbit"
	if f.to_upper() == "SOL_ICRF":
		return "Deep Sol Transit"
	if f.begins_with("BCI:"):
		var bid := f.substr(4)
		var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
		var bodies: Dictionary = cat.get("bodies", {}) if cat.get("bodies") is Dictionary else {}
		var bname := str((bodies.get(bid, {}) as Dictionary).get("name", _humanize_token(bid))) if bodies.get(bid) is Dictionary else _humanize_token(bid)
		return "%s Local Orbit" % bname
	return _humanize_token(f)


func _pretty_frame(frame_id: String) -> String:
	var f := frame_id.strip_edges()
	if f.is_empty():
		return "Local Orbit"
	if f.to_upper() == "SOL_ICRF":
		return "Sol Inertial"
	if f.begins_with("BCI:"):
		var bid := f.substr(4)
		var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
		var bodies: Dictionary = cat.get("bodies", {}) if cat.get("bodies") is Dictionary else {}
		var bname := str((bodies.get(bid, {}) as Dictionary).get("name", _humanize_token(bid))) if bodies.get(bid) is Dictionary else _humanize_token(bid)
		return "%s Orbit (BCI:%s)" % [bname, bid]
	return _humanize_token(f)


static func _fmt_duration(sec_raw: float) -> String:
	var s := maxf(0.0, sec_raw)
	if s >= 172800.0:
		return "%.1fd" % (s / 86400.0)
	if s >= 3600.0:
		var h := int(s / 3600.0)
		var m := int(fmod(s, 3600.0) / 60.0)
		return "%dh %02dm" % [h, m]
	if s >= 60.0:
		var m2 := int(s / 60.0)
		var sc := int(round(fmod(s, 60.0)))
		if sc >= 60:
			m2 += 1
			sc = 0
		return "%dm %02ds" % [m2, sc]
	return "%ds" % int(round(s))


static func _fmt_eta_with_rate(eta_sim_s: float, eff_rate: float, is_paused: bool, plan_status: String) -> String:
	var sim_txt := _fmt_duration(eta_sim_s)
	if plan_status == "HOLDING":
		return " · ETA Held (%s sim)" % sim_txt
	if is_paused or eff_rate <= 0.0:
		return " · ETA Paused (%s sim)" % sim_txt
	if absf(eff_rate - 1.0) < 0.01:
		return " · ETA %s" % sim_txt
	var wall_txt := _fmt_duration(eta_sim_s / eff_rate)
	return " · ETA %s real (%s sim @ %dx)" % [wall_txt, sim_txt, int(round(eff_rate))]


static func _kepler_solve(mean_anom: float, ecc: float) -> float:
	var m := fposmod(mean_anom, TAU)
	if m > PI:
		m -= TAU
	if ecc < 1e-12 or absf(m) < 1e-12:
		return m
	var E := m + ecc * sin(m) + 0.5 * ecc * ecc * sin(2.0 * m)
	for _i in range(16):
		var f := E - ecc * sin(E) - m
		var fp := 1.0 - ecc * cos(E)
		var step := f / maxf(1e-9, fp)
		E -= step
		if absf(step) < 1e-10:
			break
	return E


static func _station_orbit_pos_2d(st: Dictionary, mu: float, sim_s: float) -> Vector2:
	var el: Dictionary = st.get("elements", {})
	var a_m := float(el.get("a_m", 0.0))
	if a_m <= 0.0 or mu <= 0.0:
		return Vector2.ZERO
	var ecc := clampf(float(el.get("e", 0.0)), 0.0, 0.99)
	var inc := float(el.get("i_rad", 0.0))
	var raan := float(el.get("raan_rad", 0.0))
	var argp := float(el.get("argp_rad", 0.0))
	var m0 := float(el.get("m0_rad", 0.0))
	var ep_s := float(str(el.get("epoch_ns", "0"))) / 1e9
	var n := sqrt(mu / pow(a_m, 3.0))
	var m := m0 + n * (sim_s - ep_s)
	var E := _kepler_solve(m, ecc)
	var x_p := a_m * (cos(E) - ecc)
	var y_p := a_m * sqrt(maxf(0.0, 1.0 - ecc * ecc)) * sin(E)
	var cO := cos(raan)
	var sO := sin(raan)
	var co := cos(argp)
	var so := sin(argp)
	var ci := cos(inc)
	var p1 := cO * co - sO * so * ci
	var p2 := sO * co + cO * so * ci
	var q1 := -cO * so - sO * co * ci
	var q2 := -sO * so + cO * co * ci
	return Vector2(p1 * x_p + q1 * y_p, p2 * x_p + q2 * y_p)


static func _body_sol_pos_2d(body_id: String, bodies: Dictionary, sim_s: float) -> Vector2:
	var pos := Vector2.ZERO
	var cur := body_id
	var guard := 0
	while cur != "" and cur != "sol" and bodies.has(cur) and guard < 8:
		guard += 1
		var bd: Dictionary = bodies[cur]
		var pid := str(bd.get("parent_id", ""))
		if pid.is_empty():
			break
		var pmu := float((bodies.get(pid, {}) as Dictionary).get("gm_m3_s2", 0.0))
		if pmu > 0.0:
			pos += _station_orbit_pos_2d(bd, pmu, sim_s)
		cur = pid
	return pos


static func _sol_map_px(r_sol_m: Vector2, center: Vector2, radius_px: float, max_au: float = 42.0) -> Vector2:
	var au_m := 149_597_870_700.0
	var mag := r_sol_m.length()
	if mag <= 1e-3:
		return center
	var r_au := mag / au_m
	var frac := pow(clampf(r_au, 0.0, max_au) / max_au, 0.42)
	return center + Vector2(r_sol_m.x, -r_sol_m.y).normalized() * (frac * radius_px)


static func _sys_map_px(r_m: Vector2, center: Vector2, radius_px: float, max_r_m: float) -> Vector2:
	var mag := r_m.length()
	if mag <= 1e-3 or max_r_m <= 1e-3:
		return center
	var frac := pow(clampf(mag, 0.0, max_r_m) / max_r_m, 0.36)
	return center + Vector2(r_m.x, -r_m.y).normalized() * (frac * radius_px)


static func _planet_root_for(bodies: Dictionary, body_id: String) -> String:
	var cur := body_id
	var guard := 0
	while cur != "" and bodies.has(cur) and guard < 8:
		guard += 1
		var pid := str((bodies[cur] as Dictionary).get("parent_id", ""))
		if pid.is_empty() or pid == "sol":
			return cur
		cur = pid
	return cur


static func _moons_under_planet(bodies: Dictionary, planet_id: String) -> Array[Dictionary]:
	var out: Array[Dictionary] = []
	if planet_id.is_empty():
		return out
	for bid in bodies.keys():
		var bd: Dictionary = bodies[bid]
		if str(bd.get("kind", "")).to_upper() == "MOON" and str(bd.get("parent_id", "")) == planet_id:
			out.push_back(bd)
	out.sort_custom(func(a: Dictionary, b: Dictionary) -> bool:
		var ea: Dictionary = a.get("elements", {}) if a.get("elements") is Dictionary else {}
		var eb: Dictionary = b.get("elements", {}) if b.get("elements") is Dictionary else {}
		return float(ea.get("a_m", 0.0)) < float(eb.get("a_m", 0.0))
	)
	return out


static func _moon_matches_filter(bd: Dictionary, filter_mode: String, active_bid: String, dest_bid: String, has_station: bool) -> bool:
	var bid := str(bd.get("body_id", ""))
	if bid == active_bid or bid == dest_bid or has_station:
		return true
	var mf := filter_mode.to_upper()
	var mc := str(bd.get("moon_class", "MAJOR")).to_upper()
	if mf == "ALL":
		return true
	if mf == "NAMED":
		return mc != "PROVISIONAL"
	return mc == "MAJOR"


static func _station_track_pts_2d(st: Dictionary, center: Vector2, px_per_m: float) -> PackedVector2Array:
	var pts := PackedVector2Array()
	var el: Dictionary = st.get("elements", {})
	var a_m := float(el.get("a_m", 0.0))
	if a_m <= 0.0:
		return pts
	var ecc := clampf(float(el.get("e", 0.0)), 0.0, 0.99)
	var inc := float(el.get("i_rad", 0.0))
	var raan := float(el.get("raan_rad", 0.0))
	var argp := float(el.get("argp_rad", 0.0))
	var cO := cos(raan)
	var sO := sin(raan)
	var co := cos(argp)
	var so := sin(argp)
	var ci := cos(inc)
	var p1 := cO * co - sO * so * ci
	var p2 := sO * co + cO * so * ci
	var q1 := -cO * so - sO * co * ci
	var q2 := -sO * so + cO * co * ci
	var sq := sqrt(maxf(0.0, 1.0 - ecc * ecc))
	var steps := 72
	for k in range(steps + 1):
		var E := (float(k) / float(steps)) * TAU
		var x_p := a_m * (cos(E) - ecc)
		var y_p := a_m * sq * sin(E)
		var rx := p1 * x_p + q1 * y_p
		var ry := p2 * x_p + q2 * y_p
		pts.append(center + Vector2(rx, -ry) * px_per_m)
	return pts


class CeresOrbitCanvas extends Control:
	var owner_panel: Control
	var mobile := false
	var _dragging := false
	var _drag_button := 0
	var _drag_moved := false
	var _drag_start := Vector2.ZERO
	var _touches: Dictionary = {}
	var _touch_start := Vector2.ZERO
	var _touch_moved := false

	func _ready() -> void:
		clip_contents = true
		mouse_filter = Control.MOUSE_FILTER_STOP
		mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND

	func _gui_input(event: InputEvent) -> void:
		if owner_panel == null:
			return
		if mobile and event is InputEventMouse and event.device == InputEvent.DEVICE_ID_EMULATION:
			accept_event()
			return
		if event is InputEventMouseButton:
			var mb := event as InputEventMouseButton
			if mb.button_index == MOUSE_BUTTON_WHEEL_UP and mb.pressed:
				owner_panel.zoom_map(1.22, mb.position, size)
				accept_event()
				return
			if mb.button_index == MOUSE_BUTTON_WHEEL_DOWN and mb.pressed:
				owner_panel.zoom_map(1.0 / 1.22, mb.position, size)
				accept_event()
				return
			if mb.button_index in [MOUSE_BUTTON_LEFT, MOUSE_BUTTON_MIDDLE, MOUSE_BUTTON_RIGHT]:
				if mb.pressed:
					if mb.double_click and mb.button_index == MOUSE_BUTTON_LEFT:
						var hit_dc: Dictionary = owner_panel._hit_test_map(mb.position)
						if hit_dc.is_empty():
							owner_panel.recenter_map()
						else:
							owner_panel.select_map_target(hit_dc)
						_dragging = false
						_drag_moved = false
						accept_event()
						return
					_dragging = true
					_drag_button = mb.button_index
					_drag_moved = false
					_drag_start = mb.position
					accept_event()
				else:
					var was_left := (_drag_button == MOUSE_BUTTON_LEFT)
					var moved := _drag_moved
					_dragging = false
					_drag_moved = false
					if was_left and not moved:
						owner_panel.click_map_at(mb.position)
					accept_event()
		elif event is InputEventMouseMotion:
			var mm := event as InputEventMouseMotion
			if _dragging:
				if not _drag_moved and mm.position.distance_to(_drag_start) > 5.0:
					_drag_moved = true
				if _drag_moved:
					owner_panel.pan_map(mm.relative)
				accept_event()
			else:
				owner_panel._update_map_hover(mm.position)

	func handle_touch(event: InputEvent) -> bool:
		if not event is InputEventScreenTouch and not event is InputEventScreenDrag:
			return false
		var local: Vector2 = get_global_transform_with_canvas().affine_inverse() * event.position
		if event is InputEventScreenTouch:
			if event.pressed and not event.canceled:
				if not Rect2(Vector2.ZERO, size).has_point(local) or _touches.size() >= 2:
					return false
				if _touches.is_empty():
					_touch_start = local
					_touch_moved = false
				else:
					_touch_moved = true
				_touches[event.index] = local
				return true
			if not _touches.has(event.index):
				return false
			_touches.erase(event.index)
			if event.canceled:
				_touch_moved = true
			elif not _touch_moved and _touches.is_empty() and Rect2(Vector2.ZERO, size).has_point(local):
				owner_panel.click_map_at(local)
			return true
		if not _touches.has(event.index):
			return false
		var previous: Vector2 = _touches[event.index]
		_touches[event.index] = local
		if _touches.size() == 2:
			var other: Vector2 = _touches.values()[1 - _touches.keys().find(event.index)]
			var old_span := previous.distance_to(other)
			if old_span > 1.0:
				owner_panel.pan_map((local - previous) * 0.5)
				owner_panel.zoom_map(local.distance_to(other) / old_span, (local + other) * 0.5, size)
		elif _touch_moved or local.distance_to(_touch_start) > 6.0:
			owner_panel.pan_map(local - (previous if _touch_moved else _touch_start))
			_touch_moved = true
		return true

	func _own_ship_hit(state: Dictionary, point: Vector2) -> Dictionary:
		var ship_id := str(state.get("ship_id", ""))
		return {
			"kind": "ship", "id": "ship:" + ship_id, "ship_id": ship_id,
			"pos": point, "radius": 22.0, "label": owner_panel._humanize_token(ship_id) + " · Your ship",
		}


	func _font_size(desktop_size: int) -> int:
		return maxi(13, desktop_size) if mobile else desktop_size

	func _draw() -> void:
		if owner_panel == null:
			return
		var sz := size
		if sz.x < 40.0 or sz.y < 40.0:
			return
		draw_rect(Rect2(Vector2.ZERO, sz), Color(0.015, 0.028, 0.052, 0.98), true)
		var zoom: float = clampf(float(owner_panel.get("_map_zoom")), 0.5, 12.0)
		var pan_px: Vector2 = owner_panel.get("_map_pan_px")
		var cx := sz.x * 0.5 + pan_px.x
		var cy := sz.y * 0.5 + pan_px.y
		var center := Vector2(cx, cy)
		var font := ExpanseTheme.mono_bold()
		var hit_list: Array[Dictionary] = []
		var hover_id := str(owner_panel.get("_map_hover_id"))

		var st: Dictionary = owner_panel.get("_state")
		var cat: Dictionary = st.get("catalogue", {}) if st.get("catalogue") is Dictionary else {}
		var bodies: Dictionary = cat.get("bodies", {}) if cat.get("bodies") is Dictionary else {}
		var stations: Dictionary = cat.get("stations", {}) if cat.get("stations") is Dictionary else {}
		var poses: Dictionary = st.get("station_poses", {}) if st.get("station_poses") is Dictionary else {}
		var pbody_id: String = owner_panel._frame_primary_body(str(st.get("frame_id", "BCI:ceres")))
		var pbody: Dictionary = bodies.get(pbody_id, {}) if bodies.get(pbody_id) is Dictionary else {}
		var body_r_m := float(pbody.get("radius_m", 0.0))
		var body_gm := float(pbody.get("gm_m3_s2", 0.0))
		var body_name := str(pbody.get("name", pbody_id)).to_upper()
		var sim_s := float(st.get("sim_time_s", 0.0))
		var samples: Array = st.get("trajectory_samples", [])
		var traj_frame := str((samples[0] as Dictionary).get("frame_id", "")) if (not samples.is_empty() and samples[0] is Dictionary) else ""
		var view_mode := str(owner_panel.get("_map_view_mode"))
		var selected_sid := str(owner_panel.get("_dest_station_id"))
		var dest_st_dict: Dictionary = stations.get(selected_sid, {}) if stations.get(selected_sid) is Dictionary else {}
		var dest_body_id := str(dest_st_dict.get("parent_body_id", pbody_id))
		var src_root_p: String = owner_panel._planet_root_for(bodies, pbody_id)
		var dst_root_p: String = owner_panel._planet_root_for(bodies, dest_body_id)
		var same_planet_diff_moon := (not src_root_p.is_empty()) and src_root_p != "sol" and src_root_p == dst_root_p and pbody_id != dest_body_id
		var cross_sol := (not dest_body_id.is_empty()) and dest_body_id != pbody_id and traj_frame == "SOL_ICRF"
		var draw_sol := (view_mode == "SOL") or (view_mode == "AUTO" and (pbody_id == "sol" or cross_sol or traj_frame == "SOL_ICRF"))
		var draw_sys := (not draw_sol) and ((view_mode == "SYSTEM") or (view_mode == "AUTO" and (same_planet_diff_moon or (traj_frame == ("BCI:" + src_root_p) and pbody_id != src_root_p))))

		if draw_sol and not bodies.is_empty():
			var radius_px := minf(sz.x, sz.y) * 0.43 * zoom
			var au_m := 149_597_870_700.0
			for ring_au in [1.0, 5.2, 10.0, 30.0]:
				var rr := pow(clampf(float(ring_au) / 42.0, 0.0, 1.0), 0.42) * radius_px
				draw_arc(center, rr, 0.0, TAU, 72, Color(0.26, 0.50, 0.68, 0.22), 1.0, true)
				draw_string(font, center + Vector2(4, -rr + 10), "%.0fAU" % ring_au if ring_au >= 2.0 else "1AU", HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(9), Color(0.48, 0.72, 0.86, 0.55))
			draw_circle(center, 6.0, Color(1.0, 0.84, 0.28))
			draw_string(font, center + Vector2(8, 4), "SOL", HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), Color(1.0, 0.88, 0.45))

			for bid in bodies.keys():
				var bd: Dictionary = bodies[bid]
				if str(bd.get("parent_id", "")) != "sol":
					continue
				var bid_s := str(bid)
				var bpos: Vector2 = owner_panel._body_sol_pos_2d(bid_s, bodies, sim_s)
				var bp: Vector2 = owner_panel._sol_map_px(bpos, center, radius_px)
				var orb_r: float = (bpos.length() / au_m)
				var ring_px: float = pow(clampf(orb_r / 42.0, 0.0, 1.0), 0.42) * radius_px
				draw_arc(center, ring_px, 0.0, TAU, 64, Color(0.40, 0.75, 0.90, 0.16), 1.0, true)
				var is_dest_b: bool = bid_s == dest_body_id or owner_panel._body_ancestors_has(bodies, dest_body_id, bid_s)
				var is_src_b: bool = bid_s == pbody_id or owner_panel._body_ancestors_has(bodies, pbody_id, bid_s)
				var is_hov_b: bool = hover_id == ("body:" + bid_s)
				var pcol := Color(0.38, 0.96, 0.66) if is_src_b else (Color(1.0, 0.74, 0.30) if is_dest_b else Color(0.65, 0.82, 0.96))
				var dot_r := 5.5 if (is_dest_b or is_src_b or is_hov_b) else 3.4
				draw_circle(bp, dot_r, pcol)
				if is_dest_b or is_hov_b:
					draw_arc(bp, dot_r + 5.0, 0.0, TAU, 24, Color(1.0, 0.84, 0.40, 0.95) if is_dest_b else Color(0.49, 0.91, 1.0, 0.85), 1.6, true)
				var b_st_ids: Array[String] = owner_panel._stations_under_body(bid_s)
				if not b_st_ids.is_empty():
					hit_list.push_back({
						"kind": "body",
						"id": "body:" + bid_s,
						"body_id": bid_s,
						"station_ids": b_st_ids,
						"pos": bp,
						"radius": 14.0,
						"label": "%s (%d STATIONS)" % [str(bd.get("name", bid_s)).to_upper(), b_st_ids.size()],
					})
				if is_dest_b or is_src_b or is_hov_b or zoom >= 1.6 or bid_s in ["mercury", "venus", "earth", "mars", "ceres", "jupiter", "saturn", "uranus", "neptune", "pluto"]:
					var blbl := str(bd.get("name", bid_s)).to_upper()
					if zoom >= 2.2 and not b_st_ids.is_empty():
						blbl = "%s [%d]" % [blbl, b_st_ids.size()]
					draw_string(font, bp + Vector2(7, 3), blbl, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(9), pcol)

			if samples.size() > 1:
				var spts := PackedVector2Array()
				var flip_pt_sol := Vector2.ZERO
				var has_flip_sol := false
				for i in range(samples.size()):
					var sp_d: Dictionary = samples[i] as Dictionary
					var rv: Array = sp_d.get("r_m", [0.0, 0.0, 0.0])
					var pt_px: Vector2 = owner_panel._sol_map_px(Vector2(float(rv[0]), float(rv[1])), center, radius_px)
					spts.append(pt_px)
					var ph_s := str(sp_d.get("phase", "")).to_upper()
					if not has_flip_sol and (ph_s == "FLIP" or ph_s == "BRAKE"):
						flip_pt_sol = pt_px
						has_flip_sol = true
				var has_phases_sol := (samples[0] is Dictionary) and not str((samples[0] as Dictionary).get("phase", "")).is_empty()
				if has_phases_sol:
					for i in range(spts.size() - 1):
						var ph_seg := str((samples[i] as Dictionary).get("phase", "")).to_upper()
						var seg_col := Color(0.30, 0.90, 1.0, 0.95) if ph_seg == "ACCEL" else (Color(1.0, 0.56, 0.30, 0.95) if ph_seg == "BRAKE" else Color(0.55, 0.80, 0.90, 0.72))
						draw_line(spts[i], spts[i + 1], seg_col, 2.5, true)
				else:
					draw_polyline(spts, Color(0.38, 0.96, 0.66, 0.92), 2.3, true)
				draw_circle(spts[0], 4.5, Color(0.38, 0.96, 0.66))
				draw_circle(spts[spts.size() - 1], 4.5, Color(1.0, 0.74, 0.30))
				if has_flip_sol:
					var d_sz := 6.0
					var d_poly := PackedVector2Array([
						flip_pt_sol + Vector2(0, -d_sz),
						flip_pt_sol + Vector2(d_sz, 0),
						flip_pt_sol + Vector2(0, d_sz),
						flip_pt_sol + Vector2(-d_sz, 0),
					])
					draw_colored_polygon(d_poly, Color(1.0, 0.76, 0.24, 0.98))
					draw_string(font, flip_pt_sol + Vector2(8, -5), "◆ FLIP", HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), Color(1.0, 0.82, 0.32))

			var ship_r_arr: Array = st.get("position_m", [])
			if bool(st.get("ship_visible", true)) and ship_r_arr.size() >= 2:
				var ship_sol: Vector2 = owner_panel._body_sol_pos_2d(pbody_id, bodies, sim_s) + Vector2(float(ship_r_arr[0]), float(ship_r_arr[1]))
				var spx: Vector2 = owner_panel._sol_map_px(ship_sol, center, radius_px)
				draw_circle(spx, 5.0, Color(1.0, 1.0, 1.0))
				draw_arc(spx, 8.5, 0.0, TAU, 20, Color(0.30, 0.88, 1.0, 0.95), 1.6, true)
				draw_string(font, spx + Vector2(10, -6), owner_panel._humanize_token(str(st.get("ship_id", "hesper_01"))).to_upper(), HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(11), Color(0.95, 0.98, 1.0))
				if mobile:
					hit_list.push_back(_own_ship_hit(st, spx))
			owner_panel._set_map_hit_targets(hit_list)
			var sol_hint := ("Sol · %.1fx · Tap to inspect · Drag to pan · Pinch to zoom" if mobile else "2D SOL · %.1fx · CLICK PLANET SELECT · DRAG PAN · WHEEL ZOOM · DBL-CLICK RECENTER") % zoom
			var hov_lbl_s := str(owner_panel.get("_map_hover_label"))
			if not hov_lbl_s.is_empty():
				sol_hint = "CLICK TO SELECT: %s · %.1fx" % [hov_lbl_s, zoom]
			draw_string(font, Vector2(10, sz.y - 8), sol_hint, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(9), Color(0.56, 0.82, 0.92, 0.85))
			return

		if draw_sys and not bodies.is_empty():
			var moon_filter := str(owner_panel.get("_moon_filter_mode"))
			var sys_pid := str(owner_panel.get("_system_planet_id"))
			if sys_pid.is_empty() or not bodies.has(sys_pid) or owner_panel._moons_under_planet(bodies, sys_pid).is_empty():
				if not owner_panel._moons_under_planet(bodies, dst_root_p).is_empty():
					sys_pid = dst_root_p
				elif not owner_panel._moons_under_planet(bodies, src_root_p).is_empty():
					sys_pid = src_root_p
				elif not owner_panel._moons_under_planet(bodies, "saturn").is_empty():
					sys_pid = "saturn"
				else:
					sys_pid = pbody_id
			var p_spec: Dictionary = bodies.get(sys_pid, pbody) if bodies.get(sys_pid) is Dictionary else pbody
			var p_gm := float(p_spec.get("gm_m3_s2", 0.0))
			var p_rad := float(p_spec.get("radius_m", 0.0))
			var p_name := str(p_spec.get("name", sys_pid)).to_upper()
			var all_moons: Array[Dictionary] = owner_panel._moons_under_planet(bodies, sys_pid)
			var shown_moons: Array[Dictionary] = []
			var max_r_m := maxf(p_rad * 4.0, 1.0e8)
			for m_d in all_moons:
				var mbid := str(m_d.get("body_id", ""))
				var m_sts: Array[String] = owner_panel._stations_under_body(mbid)
				if owner_panel._moon_matches_filter(m_d, moon_filter, pbody_id, dest_body_id, not m_sts.is_empty()):
					shown_moons.push_back(m_d)
					var mel: Dictionary = m_d.get("elements", {}) if m_d.get("elements") is Dictionary else {}
					max_r_m = maxf(max_r_m, float(mel.get("a_m", 0.0)) * (1.0 + float(mel.get("e", 0.0))) * 1.08)
			var rad_px := minf(sz.x, sz.y) * 0.43 * zoom
			for rf in [0.05, 0.25, 0.60, 1.0]:
				var rr := pow(float(rf), 0.36) * rad_px
				draw_arc(center, rr, 0.0, TAU, 64, Color(0.28, 0.56, 0.72, 0.18), 1.0, true)
				var dm := max_r_m * float(rf)
				var rlbl := ("%.1fM km" % (dm / 1.0e9)) if dm >= 1.0e9 else ("%.0fk km" % (dm / 1.0e6))
				draw_string(font, center + Vector2(4, -rr + 10), rlbl, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(9), Color(0.48, 0.72, 0.86, 0.52))
			draw_circle(center, 7.5, Color(0.28, 0.41, 0.54))
			draw_arc(center, 7.5, 0.0, TAU, 28, Color(0.55, 0.89, 0.87, 0.85), 1.6, true)
			draw_string(font, center + Vector2(10, 4), p_name, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), Color(0.94, 0.96, 1.0))

			var insp_mid := str(owner_panel.get("_inspected_moon_id"))
			var drawn_moons_arr: Array[Dictionary] = []
			for m_d in shown_moons:
				var mbid := str(m_d.get("body_id", ""))
				var m_pos: Vector2 = owner_panel._station_orbit_pos_2d(m_d, p_gm, sim_s)
				var mp: Vector2 = owner_panel._sys_map_px(m_pos, center, rad_px, max_r_m)
				var m_sts: Array[String] = owner_panel._stations_under_body(mbid)
				var mcls := str(m_d.get("moon_class", "MAJOR")).to_upper()
				var is_maj := (mcls == "MAJOR") or (not m_sts.is_empty())
				var is_prov := (mcls == "PROVISIONAL")
				var mel_i: Dictionary = m_d.get("elements", {}) if m_d.get("elements") is Dictionary else {}
				var is_retro := float(mel_i.get("i_rad", 0.0)) > (PI * 0.5)
				var is_src_m := mbid == pbody_id
				var is_dst_m := mbid == dest_body_id
				var is_insp_m := mbid == insp_mid
				var is_hov_m := hover_id == ("moon:" + mbid)
				if is_maj or is_src_m or is_dst_m or is_insp_m or is_hov_m:
					var ring_px := pow(clampf(m_pos.length(), 0.0, max_r_m) / max_r_m, 0.36) * rad_px
					var rcol := Color(1.0, 0.74, 0.30, 0.42) if is_dst_m else (Color(0.38, 0.96, 0.66, 0.45) if is_src_m else Color(0.42, 0.76, 0.90, 0.22))
					draw_arc(center, ring_px, 0.0, TAU, 56, rcol, 1.5 if (is_src_m or is_dst_m or is_insp_m) else 1.0, true)
				var mcol := Color(0.38, 0.96, 0.66) if is_src_m else (Color(1.0, 0.74, 0.30) if is_dst_m else (Color(0.84, 0.62, 1.0) if is_prov else (Color(1.0, 0.56, 0.44) if is_retro else (Color(0.55, 0.89, 0.87) if is_maj else Color(0.45, 0.60, 0.74)))))
				var dot_r := 5.0 if (is_src_m or is_dst_m or is_insp_m or is_hov_m) else (3.6 if is_maj else 2.2)
				if is_prov or is_retro:
					draw_arc(mp, dot_r, 0.0, TAU, 16, mcol, 1.6 if (is_insp_m or is_hov_m) else 1.1, true)
				else:
					draw_circle(mp, dot_r, mcol)
				if is_dst_m or is_insp_m or is_hov_m:
					draw_arc(mp, dot_r + 4.5, 0.0, TAU, 20, Color(1.0, 0.84, 0.40, 0.92) if is_dst_m else Color(0.49, 0.91, 1.0, 0.90), 1.5, true)
				if is_maj or is_src_m or is_dst_m or is_insp_m or is_hov_m or (zoom >= 2.2 and not is_prov) or zoom >= 3.4:
					var mlbl := str(m_d.get("name", mbid)).to_upper()
					if not m_sts.is_empty():
						mlbl += " [%d]" % m_sts.size()
					draw_string(font, mp + Vector2(dot_r + 4.0, 3.0), mlbl, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(9), mcol)
				drawn_moons_arr.push_back({
					"body_id": mbid,
					"parent_id": sys_pid,
					"moon_class": mcls,
					"pos_m": m_pos,
					"screen_pos": mp,
				})
				hit_list.push_back({
					"kind": "moon",
					"id": "moon:" + mbid,
					"body_id": mbid,
					"station_ids": m_sts,
					"pos": mp,
					"radius": 14.0 if is_maj else 10.0,
					"label": "%s (%s)" % [str(m_d.get("name", mbid)).to_upper(), str(m_d.get("designation", mcls))],
				})

			if samples.size() > 1 and traj_frame == ("BCI:" + sys_pid):
				var spts_sys := PackedVector2Array()
				var flip_sys := Vector2.ZERO
				var has_flip_sys := false
				for i in range(samples.size()):
					var sp_d: Dictionary = samples[i] as Dictionary
					var rv: Array = sp_d.get("r_m", [0.0, 0.0, 0.0])
					var pt_px: Vector2 = owner_panel._sys_map_px(Vector2(float(rv[0]), float(rv[1])), center, rad_px, max_r_m)
					spts_sys.append(pt_px)
					var ph_s := str(sp_d.get("phase", "")).to_upper()
					if not has_flip_sys and (ph_s == "FLIP" or ph_s == "BRAKE"):
						flip_sys = pt_px
						has_flip_sys = true
				draw_polyline(spts_sys, Color(0.30, 0.90, 1.0, 0.92), 2.3, true)
				if has_flip_sys:
					draw_circle(flip_sys, 5.5, Color(1.0, 0.76, 0.24))
					draw_string(font, flip_sys + Vector2(8, -5), "◆ FLIP", HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), Color(1.0, 0.82, 0.32))

			var ship_r_sys: Array = st.get("position_m", [])
			if bool(st.get("ship_visible", true)) and ship_r_sys.size() >= 2 and (pbody_id == sys_pid or owner_panel._body_ancestors_has(bodies, pbody_id, sys_pid)):
				var s_rel := Vector2(float(ship_r_sys[0]), float(ship_r_sys[1]))
				if pbody_id != sys_pid and bodies.has(pbody_id):
					s_rel += owner_panel._station_orbit_pos_2d(bodies[pbody_id] as Dictionary, p_gm, sim_s)
				var spx_s: Vector2 = owner_panel._sys_map_px(s_rel, center, rad_px, max_r_m)
				draw_circle(spx_s, 5.0, Color(1.0, 1.0, 1.0))
				draw_arc(spx_s, 8.5, 0.0, TAU, 20, Color(0.30, 0.88, 1.0, 0.95), 1.6, true)
				if mobile:
					hit_list.push_back(_own_ship_hit(st, spx_s))

			owner_panel._set_drawn_moons(drawn_moons_arr)
			owner_panel._set_map_hit_targets(hit_list)
			var sys_hint := "2D %s SYSTEM · %d/%d MOONS (%s) · %.1fx · CLICK MOON INSPECT/SELECT" % [p_name, shown_moons.size(), all_moons.size(), moon_filter, zoom]
			draw_string(font, Vector2(10, sz.y - 8), sys_hint, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(9), Color(0.56, 0.82, 0.92, 0.88))
			return

		# Collect all server-known stations orbiting the ship's active primary body
		var local_stations: Array[Dictionary] = []
		var extent_m := maxf(body_r_m * 1.8, 1.0)
		for sid in stations.keys():
			var s_dict: Dictionary = stations[sid]
			if str(s_dict.get("parent_body_id", "")) == pbody_id:
				local_stations.push_back(s_dict)
				var el: Dictionary = s_dict.get("elements", {})
				var a_m := float(el.get("a_m", 0.0))
				var e_val := float(el.get("e", 0.0))
				extent_m = maxf(extent_m, a_m * (1.0 + e_val))

		var ship_r: Array = st.get("position_m", [])
		var ship_r_mag := Vector2(float(ship_r[0]), float(ship_r[1])).length() if ship_r.size() >= 2 else 0.0
		if ship_r_mag > 0.0:
			extent_m = maxf(extent_m, ship_r_mag)
		if extent_m <= 10.0:
			extent_m = 1_120_000.0
		var px_per_m: float = ((minf(sz.x, sz.y) * 0.41) / (extent_m * 1.10)) * zoom

		# Subtle polar crosshair
		var grid_col := Color(0.28, 0.56, 0.72, 0.14)
		var max_r_px := extent_m * px_per_m * 1.06
		draw_line(center - Vector2(max_r_px, 0), center + Vector2(max_r_px, 0), grid_col, 1.0)
		draw_line(center - Vector2(0, max_r_px), center + Vector2(0, max_r_px), grid_col, 1.0)

		var track_palette := [
			Color(0.38, 0.96, 0.66),
			Color(1.0, 0.74, 0.30),
			Color(0.45, 0.85, 1.0),
			Color(0.86, 0.62, 1.0),
		]

		# Dynamic orbital tracks for every local station in paged server catalogue
		for idx in range(local_stations.size()):
			var s_dict := local_stations[idx]
			var sid := str(s_dict.get("station_id", ""))
			var col: Color = track_palette[idx % track_palette.size()]
			var is_sel := sid == selected_sid
			var tpts: PackedVector2Array = owner_panel._station_track_pts_2d(s_dict, center, px_per_m)
			if tpts.size() > 2:
				draw_polyline(
					tpts,
					Color(col.r, col.g, col.b, 0.72 if is_sel else 0.30),
					2.2 if is_sel else 1.3,
					true
				)

		# Central primary body rendered from catalogue physical constants
		if body_r_m > 0.0:
			var r_body_px := maxf(8.0, body_r_m * px_per_m)
			draw_circle(center, r_body_px, Color(0.22, 0.27, 0.35, 1.0))
			draw_circle(center + Vector2(-r_body_px * 0.22, -r_body_px * 0.20), r_body_px * 0.55, Color(0.30, 0.36, 0.45, 0.35))
			draw_arc(center, r_body_px, 0.0, TAU, 72, Color(0.68, 0.80, 0.92, 0.68), 1.8, true)
			draw_string(font, center + Vector2(-34, -2), body_name, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(12), Color(0.92, 0.96, 1.0))
			draw_string(font, center + Vector2(-38, 13), "%.1f km" % (body_r_m / 1000.0), HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(11), Color(0.66, 0.78, 0.90))
		elif local_stations.is_empty():
			draw_string(font, center + Vector2(-78, 4), "LOADING CATALOGUE...", HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(12), Color(0.55, 0.82, 0.90))

		# Draw stations using server authoritative poses when available, else Kepler from paged catalogue
		var berth_ranks := {"SMALL": 1, "MEDIUM": 2, "LARGE": 3, "CAPITAL": 4}
		var berth_short := {"SMALL": "SML", "MEDIUM": "MED", "LARGE": "LRG", "CAPITAL": "CAP"}
		var fo_d_map: Dictionary = st.get("fleet_ops", {}) if st.get("fleet_ops") is Dictionary else {}
		var pb_d_map: Dictionary = st.get("phase_b_summary", {}) if st.get("phase_b_summary") is Dictionary else {}
		var hull_b_cls := str(fo_d_map.get("hull_berth_size", pb_d_map.get("hull_berth_size", "MEDIUM"))).to_upper()
		var hull_b_rank := int(berth_ranks.get(hull_b_cls, 2))
		var st_berth_cls_map: Dictionary = {}
		if pb_d_map.get("station_berth_classes") is Dictionary:
			st_berth_cls_map = (pb_d_map.get("station_berth_classes") as Dictionary).duplicate()
		for sbv in Array(fo_d_map.get("station_berths", [])):
			if sbv is Dictionary:
				var sb_sid := str((sbv as Dictionary).get("station_id", ""))
				if not sb_sid.is_empty():
					st_berth_cls_map[sb_sid] = str((sbv as Dictionary).get("max_berth_size", "LARGE")).to_upper()
		var tender_ready_sid := str((fo_d_map.get("tender_ready_station", {}) as Dictionary).get("station_id", "")) if fo_d_map.get("tender_ready_station") is Dictionary else ""

		for idx in range(local_stations.size()):
			var s_dict := local_stations[idx]
			var sid := str(s_dict.get("station_id", ""))
			var col: Color = track_palette[idx % track_palette.size()]
			var is_sel := sid == selected_sid
			var is_hov := hover_id == ("station:" + sid)
			var pos_2d := Vector2.ZERO
			var has_pose := false
			if poses.has(sid) and poses[sid] is Dictionary:
				var p_arr: Array = (poses[sid] as Dictionary).get("position_m", [])
				if p_arr.size() >= 2:
					pos_2d = Vector2(float(p_arr[0]), float(p_arr[1]))
					has_pose = true
			if not has_pose:
				pos_2d = owner_panel._station_orbit_pos_2d(s_dict, body_gm, sim_s)
			var p := center + Vector2(pos_2d.x, -pos_2d.y) * px_per_m
			var st_b_cls := str(st_berth_cls_map.get(sid, "")).to_upper()
			var st_b_rank := int(berth_ranks.get(st_b_cls, 4))
			var needs_tender := (not st_b_cls.is_empty()) and (hull_b_rank > st_b_rank)
			if needs_tender or (not tender_ready_sid.is_empty() and tender_ready_sid == sid):
				var tr_px := maxf(15.0, 2500.0 * px_per_m)
				draw_arc(p, tr_px, 0.0, TAU, 28, Color(1.0, 0.72, 0.30, 0.70) if needs_tender else Color(0.38, 0.96, 0.66, 0.65), 1.4, true)
			var st_col := Color(1.0, 0.72, 0.30) if needs_tender else col
			var half_b := 6.5 if (is_sel or is_hov) else 5.0
			draw_rect(Rect2(p - Vector2(half_b, half_b), Vector2(half_b * 2.0, half_b * 2.0)), st_col, true)
			draw_arc(p, 12.0 if (is_sel or is_hov) else 8.5, 0.0, TAU, 20, Color(st_col.r, st_col.g, st_col.b, 0.95 if (is_sel or is_hov) else 0.45), 1.9 if (is_sel or is_hov) else 1.2, true)
			var sname := str(s_dict.get("name", sid)).to_upper()
			var disp_sname := ("%s [%s]" % [sname, str(berth_short.get(st_b_cls, st_b_cls))]) if not st_b_cls.is_empty() else sname
			draw_string(font, p + Vector2(11, 4), disp_sname, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(11), st_col)
			hit_list.push_back({
				"kind": "station",
				"id": "station:" + sid,
				"station_id": sid,
				"pos": p,
				"radius": 15.0,
				"label": sname,
			})

		# Track J: Slingshot Race Gates, Convoy Escort 15 km Umbrella & Active Science Survey Markers
		var ar_map: Dictionary = fo_d_map.get("active_race", {}) if fo_d_map.get("active_race") is Dictionary else {}
		var race_gates: Array = Array(ar_map.get("gates", pb_d_map.get("active_race_gates", [])))
		var race_body := str(ar_map.get("body_id", pb_d_map.get("active_race_body_id", ""))).to_lower()
		var race_next_i := int(ar_map.get("next_gate_index", pb_d_map.get("active_race_next_gate_idx", 0)))
		if not race_gates.is_empty() and (race_body.is_empty() or race_body == pbody_id):
			var gate_pts := PackedVector2Array()
			for g_idx in range(race_gates.size()):
				var gv: Variant = race_gates[g_idx]
				if gv is Dictionary:
					var gpos: Array = Array((gv as Dictionary).get("position_bci_m", [0.0, 0.0, 0.0]))
					if gpos.size() >= 2:
						gate_pts.append(center + Vector2(float(gpos[0]), -float(gpos[1])) * px_per_m)
			if gate_pts.size() >= 2:
				draw_polyline(gate_pts, Color(1.0, 0.82, 0.36, 0.55), 1.6, true)
			for g_idx in range(race_gates.size()):
				var gv2: Variant = race_gates[g_idx]
				if gv2 is Dictionary and g_idx < gate_pts.size():
					var gp := gate_pts[g_idx]
					var gr := clampf(float((gv2 as Dictionary).get("radius_m", 1800.0)) * px_per_m, 7.5, 22.0)
					var is_next_g := (g_idx == race_next_i)
					var is_done_g := (g_idx < race_next_i)
					var gcol := Color(1.0, 0.84, 0.30, 0.96) if is_next_g else (Color(0.38, 0.96, 0.66, 0.85) if is_done_g else Color(1.0, 0.82, 0.36, 0.65))
					draw_arc(gp, gr, 0.0, TAU, 24, gcol, 2.3 if is_next_g else 1.5, true)
					if is_next_g:
						draw_arc(gp, gr + 5.0, 0.0, TAU, 24, Color(1.0, 0.84, 0.30, 0.42), 1.2, true)
					draw_string(font, gp + Vector2(gr + 5.0, 3.0), "G%d%s" % [g_idx + 1, " NEXT" if is_next_g else ""], HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), gcol)

		var esc_body := str(pb_d_map.get("active_escort_body_id", "")).to_lower()
		var esc_cpos_v: Variant = pb_d_map.get("active_escort_convoy_pos_m")
		if esc_cpos_v is Array and (esc_cpos_v as Array).size() >= 2 and (esc_body.is_empty() or esc_body == pbody_id):
			var ec_arr: Array = esc_cpos_v
			var ep := center + Vector2(float(ec_arr[0]), -float(ec_arr[1])) * px_per_m
			var er := maxf(16.0, 15000.0 * px_per_m)
			draw_circle(ep, er, Color(0.38, 0.96, 0.66, 0.08))
			draw_arc(ep, er, 0.0, TAU, 36, Color(0.38, 0.96, 0.66, 0.72), 1.6, true)
			draw_string(font, ep + Vector2(er + 4.0, -4.0), "ESCORT 15KM", HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), Color(0.38, 0.96, 0.66))

		var sv_body := str(pb_d_map.get("active_survey_body_id", "")).to_lower()
		var sv_pos_v: Variant = pb_d_map.get("active_survey_pos_m")
		if sv_pos_v is Array and (sv_pos_v as Array).size() >= 2 and (sv_body.is_empty() or sv_body == pbody_id):
			var sv_arr: Array = sv_pos_v
			var svp := center + Vector2(float(sv_arr[0]), -float(sv_arr[1])) * px_per_m
			var sv_poly := PackedVector2Array([svp + Vector2(0, -7), svp + Vector2(7, 0), svp + Vector2(0, 7), svp + Vector2(-7, 0), svp + Vector2(0, -7)])
			draw_polyline(sv_poly, Color(0.83, 0.62, 1.0, 0.95), 1.8, true)
			draw_string(font, svp + Vector2(10.0, 4.0), "SURVEY", HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), Color(0.83, 0.62, 1.0))

		# Draw transfer trajectory samples, Brachistochrone phases & burn/flip nodes if present in active local frame
		if samples.size() > 1 and (traj_frame.is_empty() or traj_frame == ("BCI:" + pbody_id)):
			var pts := PackedVector2Array()
			var flip_pt_loc := Vector2.ZERO
			var has_flip_loc := false
			for i in range(samples.size()):
				var sp_d: Dictionary = samples[i] as Dictionary
				var rv: Array = sp_d.get("r_m", [0.0, 0.0, 0.0])
				var pt_px := center + Vector2(float(rv[0]), -float(rv[1])) * px_per_m
				pts.append(pt_px)
				var ph_l := str(sp_d.get("phase", "")).to_upper()
				if not has_flip_loc and (ph_l == "FLIP" or ph_l == "BRAKE"):
					flip_pt_loc = pt_px
					has_flip_loc = true
			var has_phases_loc := (samples[0] is Dictionary) and not str((samples[0] as Dictionary).get("phase", "")).is_empty()
			if has_phases_loc:
				for i in range(pts.size() - 1):
					var ph_seg := str((samples[i] as Dictionary).get("phase", "")).to_upper()
					var seg_col := Color(0.30, 0.90, 1.0, 0.95) if ph_seg == "ACCEL" else (Color(1.0, 0.56, 0.30, 0.95) if ph_seg == "BRAKE" else Color(0.55, 0.80, 0.90, 0.72))
					draw_line(pts[i], pts[i + 1], seg_col, 2.6, true)
			else:
				draw_polyline(pts, Color(0.38, 0.96, 0.66, 0.92), 2.4, true)
			var b1 := pts[0]
			var b2 := pts[pts.size() - 1]
			draw_circle(b1, 5.0, Color(0.30, 0.90, 1.0, 0.95) if has_phases_loc else Color(0.38, 0.96, 0.66, 0.95))
			draw_string(font, b1 + Vector2(8, -6), "ACCEL" if has_phases_loc else "B1", HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), Color(0.30, 0.90, 1.0) if has_phases_loc else Color(0.38, 0.96, 0.66))
			draw_circle(b2, 5.0, Color(1.0, 0.74, 0.30, 0.95))
			draw_string(font, b2 + Vector2(8, -6), "ARRIVE" if has_phases_loc else "B2", HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), Color(1.0, 0.74, 0.30))
			if has_flip_loc:
				var fd_sz := 6.5
				var fd_poly := PackedVector2Array([
					flip_pt_loc + Vector2(0, -fd_sz),
					flip_pt_loc + Vector2(fd_sz, 0),
					flip_pt_loc + Vector2(0, fd_sz),
					flip_pt_loc + Vector2(-fd_sz, 0),
				])
				draw_colored_polygon(fd_poly, Color(1.0, 0.76, 0.24, 0.98))
				draw_string(font, flip_pt_loc + Vector2(9, -6), "◆ FLIP", HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), Color(1.0, 0.82, 0.32))

		# Draw player ship position, current altitude ring & velocity arrow (only when ship is visible)
		if bool(st.get("ship_visible", true)) and ship_r.size() >= 2:
			var ship_v: Array = st.get("velocity_mps", [0.0, 0.0, 0.0])
			if ship_r_mag > body_r_m:
				draw_arc(center, ship_r_mag * px_per_m, 0.0, TAU, 80, Color(0.30, 0.88, 1.0, 0.16), 1.0, true)
			var sp_pos := center + Vector2(float(ship_r[0]), -float(ship_r[1])) * px_per_m
			if ship_v.size() >= 2:
				var v_vec := Vector2(float(ship_v[0]), -float(ship_v[1]))
				if v_vec.length() > 1e-3:
					draw_line(sp_pos, sp_pos + v_vec.normalized() * 30.0, Color(0.30, 0.88, 1.0), 2.2, true)
			draw_circle(sp_pos, 5.5, Color(1.0, 1.0, 1.0))
			draw_arc(sp_pos, 9.0, 0.0, TAU, 24, Color(0.30, 0.88, 1.0, 0.95), 1.7, true)
			draw_string(font, sp_pos + Vector2(12, -8), owner_panel._humanize_token(str(st.get("ship_id", "hesper_01"))).to_upper(), HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(12), Color(0.95, 0.98, 1.0))
			if mobile:
				hit_list.push_back(_own_ship_hit(st, sp_pos))

		# Draw permitted contacts from authoritative bridge_view (strict A21 FoW preserved by server)
		var drawn_contacts: Array[Dictionary] = []
		var bv_v: Variant = st.get("bridge_view", {})
		var bv: Dictionary = bv_v if bv_v is Dictionary else {}
		var near_ships_v: Variant = bv.get("nearby_ships", [])
		var near_ships: Array = near_ships_v if near_ships_v is Array else []
		var oor_ships_v: Variant = bv.get("fleet_contacts_out_of_range", [])
		var oor_ships: Array = oor_ships_v if oor_ships_v is Array else []
		var trunc_n := int(bv.get("nearby_ships_truncated", 0))
		var rng_km := float(bv.get("nearby_ships_range_m", 100_000.0)) / 1000.0

		if bool(st.get("ship_visible", true)) and ship_r.size() >= 2:
			var ship_xy := Vector2(float(ship_r[0]), float(ship_r[1]))
			for ns_item in near_ships:
				if not (ns_item is Dictionary):
					continue
				var nsd: Dictionary = ns_item
				var nsid := str(nsd.get("ship_id", ""))
				var rel_v: Variant = nsd.get("rel_position_m")
				if nsid.is_empty() or not (rel_v is Array) or (rel_v as Array).size() < 2:
					continue
				var rel_a: Array = rel_v
				var n_pos_m := Vector2(ship_xy.x + float(rel_a[0]), ship_xy.y + float(rel_a[1]))
				var np := center + Vector2(n_pos_m.x, -n_pos_m.y) * px_per_m
				var is_occ := bool(nsd.get("occluded", false))
				var ncol := Color(1.0, 0.74, 0.30) if is_occ else Color(0.38, 0.96, 0.66)
				var dsz := 5.5
				var dpoly := PackedVector2Array([
					np + Vector2(0, -dsz),
					np + Vector2(dsz, 0),
					np + Vector2(0, dsz),
					np + Vector2(-dsz, 0),
				])
				draw_colored_polygon(dpoly, ncol)
				if is_occ:
					draw_arc(np, 9.5, 0.0, TAU, 20, Color(1.0, 0.74, 0.30, 0.85), 1.4, true)
				var nm: String = str(owner_panel._humanize_token(nsid)).to_upper()
				var lbl: String = "%s [OCC]" % nm if is_occ else nm
				draw_string(font, np + Vector2(12, 16), lbl, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), ncol)
				drawn_contacts.push_back({
					"ship_id": nsid,
					"label": lbl,
					"visibility": "OCCLUDED" if is_occ else "CLEAR",
					"occluded": is_occ,
					"occluded_by": str(nsd.get("occluded_by", "")) if nsd.get("occluded_by") != null else "",
					"range_m": float(nsd.get("range_m", 0.0)),
					"pos": np,
				})
				hit_list.push_back({
					"kind": "ship",
					"id": "ship:" + nsid,
					"ship_id": nsid,
					"pos": np,
					"radius": 14.0,
					"label": "%s (%.0fm%s)" % [nm, float(nsd.get("range_m", 0.0)), " · OCCLUDED" if is_occ else ""],
				})

		for oor_item in oor_ships:
			if not (oor_item is Dictionary):
				continue
			var fsd: Dictionary = oor_item
			var fsid := str(fsd.get("ship_id", ""))
			var fpos_v: Variant = fsd.get("position_m")
			if fsid.is_empty() or not (fpos_v is Array) or (fpos_v as Array).size() < 2:
				continue
			var fpos_a: Array = fpos_v
			var fp := center + Vector2(float(fpos_a[0]), -float(fpos_a[1])) * px_per_m
			var fcol := Color(0.55, 0.89, 0.87, 0.90)
			var fsz := 5.0
			var fpoly := PackedVector2Array([
				fp + Vector2(0, -fsz),
				fp + Vector2(fsz, 0),
				fp + Vector2(0, fsz),
				fp + Vector2(-fsz, 0),
				fp + Vector2(0, -fsz),
			])
			draw_polyline(fpoly, fcol, 1.6, true)
			var fnm: String = str(owner_panel._humanize_token(fsid)).to_upper()
			var flbl: String = "%s (>%.0fkm)" % [fnm, rng_km]
			draw_string(font, fp + Vector2(11, 16), flbl, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(10), fcol)
			drawn_contacts.push_back({
				"ship_id": fsid,
				"label": flbl,
				"visibility": "OUT_OF_RANGE",
				"occluded": false,
				"range_m": float(fsd.get("range_m", 0.0)),
				"pos": fp,
			})
			hit_list.push_back({
				"kind": "ship",
				"id": "ship:" + fsid,
				"ship_id": fsid,
				"pos": fp,
				"radius": 14.0,
				"label": "%s (%.1fkm · OUT OF RANGE)" % [fnm, float(fsd.get("range_m", 0.0)) / 1000.0],
			})

		owner_panel._set_drawn_contacts(drawn_contacts)
		owner_panel._set_map_hit_targets(hit_list)
		var contact_tag := ""
		if not near_ships.is_empty() or not oor_ships.is_empty() or trunc_n > 0:
			contact_tag = " · SHIPS %d NEAR" % near_ships.size()
			if not oor_ships.is_empty():
				contact_tag += " / %d >%.0fkm" % [oor_ships.size(), rng_km]
			if trunc_n > 0:
				contact_tag += " / TRUNC +%d" % trunc_n
		var loc_hint := "2D LOCAL · %.1fx%s · CLICK STATION SELECT · DRAG PAN · WHEEL ZOOM" % [zoom, contact_tag]
		var hov_lbl := str(owner_panel.get("_map_hover_label"))
		if not hov_lbl.is_empty():
			loc_hint = "CLICK TO SELECT: %s · %.1fx" % [hov_lbl, zoom]
		draw_string(font, Vector2(10, sz.y - 8), loc_hint, HORIZONTAL_ALIGNMENT_LEFT, -1, _font_size(9), Color(1.0, 0.78, 0.36, 0.92) if trunc_n > 0 else Color(0.56, 0.82, 0.92, 0.85))


func _ready() -> void:
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	var bg := StyleBoxFlat.new()
	bg.bg_color = Color(0.014, 0.024, 0.046, 0.98)
	bg.border_color = Color(0.24, 0.45, 0.64, 0.72)
	bg.set_border_width_all(1)
	bg.set_content_margin_all(10)
	add_theme_stylebox_override("panel", bg)

	var outer_scroll := ScrollContainer.new()
	outer_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	outer_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	outer_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	add_child(outer_scroll)

	var root_v := VBoxContainer.new()
	root_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	root_v.size_flags_vertical = Control.SIZE_EXPAND_FILL
	root_v.add_theme_constant_override("separation", 8)
	outer_scroll.add_child(root_v)

	# 1. Return-After-Absence Bridge Summary Banner + Live Clock & Menu Controls
	_absence_banner = PanelContainer.new()
	var ab_sb := StyleBoxFlat.new()
	ab_sb.bg_color = Color(0.04, 0.14, 0.20, 0.94)
	ab_sb.border_color = Color(0.38, 0.96, 0.66, 0.75)
	ab_sb.set_border_width_all(1)
	ab_sb.set_content_margin_all(8)
	_absence_banner.add_theme_stylebox_override("panel", ab_sb)
	root_v.add_child(_absence_banner)

	var ab_row := HBoxContainer.new()
	ab_row.add_theme_constant_override("separation", 10)
	_absence_banner.add_child(ab_row)

	var ab_v := VBoxContainer.new()
	ab_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	ab_v.add_theme_constant_override("separation", 2)
	ab_row.add_child(ab_v)
	_absence_title = Label.new()
	_absence_title.text = "WHILE YOU WERE AWAY · PERSISTENT SECTOR"
	_absence_title.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_absence_title.add_theme_color_override("font_color", Color("62f5a8"))
	ab_v.add_child(_absence_title)
	_absence_body = Label.new()
	_absence_body.text = "Connecting to server catalogue & ship state..."
	_absence_body.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_absence_body.add_theme_color_override("font_color", Color("eef4ff"))
	ab_v.add_child(_absence_body)

	var top_actions := HFlowContainer.new()
	top_actions.add_theme_constant_override("h_separation", 5)
	top_actions.add_theme_constant_override("v_separation", 5)
	top_actions.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	top_actions.size_flags_stretch_ratio = 0.9
	top_actions.alignment = FlowContainer.ALIGNMENT_END
	ab_row.add_child(top_actions)
	_clock_lbl = Label.new()
	_clock_lbl.text = "T+0m · 1x"
	_clock_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_clock_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	top_actions.add_child(_clock_lbl)
	_ship_select = OptionButton.new()
	_ship_select.name = "PuActiveShipSelect"
	_ship_select.focus_mode = Control.FOCUS_ALL
	_ship_select.custom_minimum_size = Vector2(180, 0)
	_ship_select.tooltip_text = "Switch between controllable player ships in this Persistent Universe"
	_ship_select.item_selected.connect(func(idx: int) -> void:
		if idx >= 0 and idx < _ship_ids.size():
			var chosen := _ship_ids[idx]
			if not chosen.is_empty() and chosen != str(_state.get("ship_id", "")):
				ship_switch_requested.emit(chosen)
	)
	top_actions.add_child(_ship_select)
	for r in [0, 1, 4, 8, 16, 64, 256]:
		var rv := int(r)
		var rb := Button.new()
		rb.text = "PAUSE" if rv == 0 else "%dx" % rv
		rb.focus_mode = Control.FOCUS_ALL
		rb.pressed.connect(func() -> void: clock_rate_requested.emit(rv))
		top_actions.add_child(rb)
		_rate_btns[rv] = rb
	_career_profile_opt = OptionButton.new()
	_career_profile_opt.name = "PuCareerProfileSelect"
	_career_profile_opt.add_item("Profile: Relaxed")
	_career_profile_opt.add_item("Profile: Standard")
	_career_profile_opt.add_item("Profile: Demanding")
	_career_profile_opt.select(1)
	_career_profile_opt.tooltip_text = "Universe career pacing profile (Admin controls windows & cooldowns; physics unchanged)"
	_career_profile_opt.item_selected.connect(func(idx: int) -> void:
		if idx >= 0 and idx < _career_profile_ids.size():
			_freight_coaching_manual = false
			career_profile_requested.emit(_career_profile_ids[idx])
	)
	top_actions.add_child(_career_profile_opt)
	_web_btn = Button.new()
	_web_btn.text = ShiposMessages.msg("ui.web_ui", "Web UI")
	_web_btn.focus_mode = Control.FOCUS_ALL
	_web_btn.tooltip_text = "Open this Persistent Universe ship in your browser (/universe)"
	_web_btn.pressed.connect(func() -> void: open_web_requested.emit())
	top_actions.add_child(_web_btn)
	_uat_checklist_btn = Button.new()
	_uat_checklist_btn.name = "PuUatChecklistBtn"
	_uat_checklist_btn.text = "UAT"
	_uat_checklist_btn.focus_mode = Control.FOCUS_ALL
	_uat_checklist_btn.tooltip_text = "Toggle Guided UAT Checklist Drawer (Alt+F11)"
	_uat_checklist_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_uat_checklist_btn.pressed.connect(func() -> void: uat_checklist_requested.emit())
	top_actions.add_child(_uat_checklist_btn)
	_feedback_btn = Button.new()
	_feedback_btn.name = "PuFeedbackBtn"
	_feedback_btn.text = "Report bug"
	_feedback_btn.focus_mode = Control.FOCUS_ALL
	_feedback_btn.tooltip_text = "Click any UI element to pin UAT feedback (Alt+F12 / Ctrl+Shift+F)"
	_feedback_btn.add_theme_color_override("font_color", Color("ffd166"))
	_feedback_btn.pressed.connect(func() -> void: uat_feedback_requested.emit())
	top_actions.add_child(_feedback_btn)
	_menu_btn = Button.new()
	_menu_btn.text = ShiposMessages.msg("ui.main_menu", "Main menu")
	_menu_btn.focus_mode = Control.FOCUS_ALL
	_menu_btn.tooltip_text = "Return to Main Menu (leaves persistent server running unattended)"
	_menu_btn.add_theme_color_override("font_color", Color("ffb84d"))
	_menu_btn.pressed.connect(func() -> void: return_to_menu_requested.emit())
	top_actions.add_child(_menu_btn)

	_ui_simple_btn = Button.new()
	_ui_simple_btn.name = "PuUiModeSimpleBtn"
	_ui_simple_btn.text = ShiposMessages.msg("ui.simple", "Simple")
	_ui_simple_btn.toggle_mode = true
	_ui_simple_btn.button_pressed = true
	_ui_simple_btn.focus_mode = Control.FOCUS_ALL
	_ui_simple_btn.pressed.connect(func() -> void: set_ui_mode("simple"))
	top_actions.add_child(_ui_simple_btn)

	_ui_advanced_btn = Button.new()
	_ui_advanced_btn.name = "PuUiModeAdvancedBtn"
	_ui_advanced_btn.text = ShiposMessages.msg("ui.advanced", "Advanced")
	_ui_advanced_btn.toggle_mode = true
	_ui_advanced_btn.button_pressed = false
	_ui_advanced_btn.focus_mode = Control.FOCUS_ALL
	_ui_advanced_btn.pressed.connect(func() -> void: set_ui_mode("advanced"))
	top_actions.add_child(_ui_advanced_btn)

	_sound_toggle_btn = Button.new()
	_sound_toggle_btn.name = "PuSoundToggleBtn"
	_sound_toggle_btn.text = ShiposMessages.msg("ui.sound_on", "Sound: On")
	_sound_toggle_btn.toggle_mode = true
	_sound_toggle_btn.button_pressed = true
	_sound_toggle_btn.focus_mode = Control.FOCUS_ALL
	_sound_toggle_btn.tooltip_text = "Toggle subtle Persistent Universe bridge transition audio cues"
	_sound_toggle_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_sound_toggle_btn.pressed.connect(func() -> void:
		set_pu_audio_enabled(not _pu_audio_enabled)
		if _pu_audio_enabled:
			pu_audio_cue_requested.emit("cargo")
	)
	top_actions.add_child(_sound_toggle_btn)

	# 1.5 LS-01 Pilot Situation, Next Action, Burn/Berth/Deadline Cues & Full-Panel Mode Switcher
	_pilot_summary_bar = PanelContainer.new()
	_pilot_summary_sb = StyleBoxFlat.new()
	_pilot_summary_sb.bg_color = Color(0.03, 0.08, 0.14, 0.95)
	_pilot_summary_sb.border_color = Color(0.38, 0.96, 0.66, 0.80)
	_pilot_summary_sb.set_border_width_all(1)
	_pilot_summary_sb.border_width_left = 4
	_pilot_summary_sb.set_content_margin_all(7)
	_pilot_summary_bar.add_theme_stylebox_override("panel", _pilot_summary_sb)
	root_v.add_child(_pilot_summary_bar)

	var ps_v := VBoxContainer.new()
	ps_v.add_theme_constant_override("separation", 4)
	_pilot_summary_bar.add_child(ps_v)

	var ps_top := HFlowContainer.new()
	ps_top.add_theme_constant_override("h_separation", 8)
	ps_top.add_theme_constant_override("v_separation", 4)
	ps_v.add_child(ps_top)

	_pilot_attn_pill = Label.new()
	_pilot_attn_pill.text = "[NOMINAL]"
	_pilot_attn_pill.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_pilot_attn_pill.add_theme_color_override("font_color", Color("62f5a8"))
	ps_top.add_child(_pilot_attn_pill)

	_pilot_sit_lbl = Label.new()
	_pilot_sit_lbl.text = "Awaiting Persistent Universe ship telemetry..."
	_pilot_sit_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_pilot_sit_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_pilot_sit_lbl.add_theme_font_override("font", ExpanseTheme.display_bold())
	_pilot_sit_lbl.add_theme_color_override("font_color", Color("eef4ff"))
	ps_top.add_child(_pilot_sit_lbl)

	var mode_btns_box := HFlowContainer.new()
	mode_btns_box.add_theme_constant_override("h_separation", 5)
	mode_btns_box.add_theme_constant_override("v_separation", 4)
	ps_top.add_child(mode_btns_box)

	_mode_split_btn = Button.new()
	_mode_split_btn.text = "SPLIT BRIDGE"
	_mode_split_btn.pressed.connect(func() -> void: set_workspace_view_mode("SPLIT"))
	mode_btns_box.add_child(_mode_split_btn)

	_mode_planner_btn = Button.new()
	_mode_planner_btn.text = "FULL ROUTE PLANNER"
	_mode_planner_btn.pressed.connect(func() -> void: set_workspace_view_mode("PLANNER"))
	mode_btns_box.add_child(_mode_planner_btn)

	_mode_market_btn = Button.new()
	_mode_market_btn.text = "FULL MARKET & FREIGHT"
	_mode_market_btn.pressed.connect(func() -> void: set_workspace_view_mode("MARKET"))
	mode_btns_box.add_child(_mode_market_btn)

	_pilot_next_lbl = Label.new()
	_pilot_next_lbl.text = "NEXT: Select destination or accept a freight contract to plan transfer."
	_pilot_next_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_pilot_next_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	ps_v.add_child(_pilot_next_lbl)

	var cues_row := HFlowContainer.new()
	cues_row.add_theme_constant_override("h_separation", 14)
	cues_row.add_theme_constant_override("v_separation", 4)
	ps_v.add_child(cues_row)

	_cue_burn_lbl = Label.new()
	_cue_burn_lbl.text = "NEXT BURN: No burn scheduled [ACTUAL]"
	_cue_burn_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_cue_burn_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_cue_burn_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_cue_burn_lbl.add_theme_color_override("font_color", Color("d6ecff"))
	cues_row.add_child(_cue_burn_lbl)

	_cue_berth_lbl = Label.new()
	_cue_berth_lbl.text = "REQUIRED BERTH: Select destination station & berth"
	_cue_berth_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_cue_berth_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_cue_berth_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_cue_berth_lbl.add_theme_color_override("font_color", Color("ffb84d"))
	cues_row.add_child(_cue_berth_lbl)

	_cue_deadline_lbl = Label.new()
	_cue_deadline_lbl.text = "CARGO DEADLINE: No active cargo deadline"
	_cue_deadline_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_cue_deadline_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_cue_deadline_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_cue_deadline_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	cues_row.add_child(_cue_deadline_lbl)

	_fire_sol_banner_lbl = Label.new()
	_fire_sol_banner_lbl.name = "PuFireSolutionBanner"
	_fire_sol_banner_lbl.visible = false
	_fire_sol_banner_lbl.text = "FIRE SOLUTION · Tracking..."
	_fire_sol_banner_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_fire_sol_banner_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_fire_sol_banner_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	ps_v.add_child(_fire_sol_banner_lbl)

	# 1.6 PU-41 Pinned Active Mission Card (always visible, plain English)
	_mission_card_panel = PanelContainer.new()
	_mission_card_panel.name = "PuActiveMissionCard"
	_mission_card_sb = StyleBoxFlat.new()
	_mission_card_sb.bg_color = Color(0.03, 0.09, 0.15, 0.96)
	_mission_card_sb.border_color = Color(0.45, 0.85, 0.88, 0.72)
	_mission_card_sb.set_border_width_all(1)
	_mission_card_sb.border_width_left = 4
	_mission_card_sb.set_content_margin_all(8)
	_mission_card_panel.add_theme_stylebox_override("panel", _mission_card_sb)
	root_v.add_child(_mission_card_panel)

	var mc_v := VBoxContainer.new()
	mc_v.add_theme_constant_override("separation", 4)
	_mission_card_panel.add_child(mc_v)

	var mc_head := HFlowContainer.new()
	mc_head.add_theme_constant_override("h_separation", 10)
	mc_head.add_theme_constant_override("v_separation", 4)
	mc_v.add_child(mc_head)

	_mission_badge_lbl = Label.new()
	_mission_badge_lbl.name = "PuMissionBadge"
	_mission_badge_lbl.text = "NO ACTIVE MISSION"
	_mission_badge_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_mission_badge_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	mc_head.add_child(_mission_badge_lbl)

	_mission_cost_lbl = Label.new()
	_mission_cost_lbl.name = "PuMissionCostLbl"
	_mission_cost_lbl.text = "CARGO PROVIDED ($0 — DO NOT BUY)"
	_mission_cost_lbl.visible = false
	_mission_cost_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_mission_cost_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	mc_head.add_child(_mission_cost_lbl)

	_mission_title_lbl = Label.new()
	_mission_title_lbl.name = "PuMissionTitle"
	_mission_title_lbl.text = "Pick a local freight job below (cargo is free — never buy contract cargo), or open Spot Market to buy/sell with your own credits."
	_mission_title_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_mission_title_lbl.add_theme_color_override("font_color", Color("eef4ff"))
	mc_v.add_child(_mission_title_lbl)

	_ceres_career_label = Label.new()
	_ceres_career_label.name = "PuCeresCareerMessage"
	_ceres_career_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_ceres_career_label.visible = false
	mc_v.add_child(_ceres_career_label)

	_ceres_career_actions = HFlowContainer.new()
	_ceres_career_actions.name = "PuCeresCareerActions"
	mc_v.add_child(_ceres_career_actions)

	_mission_warn_lbl = Label.new()
	_mission_warn_lbl.name = "PuMissionRemoteWarn"
	_mission_warn_lbl.visible = false
	_mission_warn_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_mission_warn_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_mission_warn_lbl.add_theme_color_override("font_color", Color("ffb84d"))
	mc_v.add_child(_mission_warn_lbl)

	_mission_steps_box = VBoxContainer.new()
	_mission_steps_box.name = "PuMissionSteps"
	_mission_steps_box.visible = false
	_mission_steps_box.add_theme_constant_override("separation", 2)
	mc_v.add_child(_mission_steps_box)
	_mission_step_lbls.clear()
	for si in range(4):
		var sl := Label.new()
		sl.name = "PuMissionStep%d" % (si + 1)
		sl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		sl.add_theme_font_override("font", ExpanseTheme.mono_font())
		sl.add_theme_color_override("font_color", Color("9ab6d1"))
		_mission_steps_box.add_child(sl)
		_mission_step_lbls.push_back(sl)

	var mc_btns := HFlowContainer.new()
	mc_btns.add_theme_constant_override("h_separation", 8)
	mc_btns.add_theme_constant_override("v_separation", 4)
	mc_v.add_child(mc_btns)

	_mission_primary_btn = Button.new()
	_mission_primary_btn.name = "PuMissionPrimaryBtn"
	_mission_primary_btn.text = "BROWSE LOCAL JOBS"
	_mission_primary_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_mission_primary_btn.pressed.connect(_on_mission_primary_pressed)
	mc_btns.add_child(_mission_primary_btn)

	_mission_cancel_btn = Button.new()
	_mission_cancel_btn.name = "PuMissionCancelBtn"
	_mission_cancel_btn.text = "CANCEL JOB"
	_mission_cancel_btn.visible = false
	_mission_cancel_btn.add_theme_color_override("font_color", Color("ff6e5a"))
	_mission_cancel_btn.pressed.connect(func() -> void:
		if not _mission_contract_id.is_empty():
			contract_cancel_requested.emit(_mission_contract_id)
	)
	mc_btns.add_child(_mission_cancel_btn)

	_mission_return_row = HFlowContainer.new()
	_mission_return_row.name = "PuMissionReturnRow"
	_mission_return_row.visible = false
	_mission_return_row.add_theme_constant_override("h_separation", 8)
	_mission_return_row.add_theme_constant_override("v_separation", 4)
	mc_v.add_child(_mission_return_row)

	_mission_return_lbl = Label.new()
	_mission_return_lbl.name = "PuMissionReturnLabel"
	_mission_return_lbl.text = ""
	_mission_return_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_mission_return_lbl.add_theme_color_override("font_color", Color("9ff5c8"))
	_mission_return_row.add_child(_mission_return_lbl)

	_mission_return_btn = Button.new()
	_mission_return_btn.name = "PuMissionReturnBtn"
	_mission_return_btn.text = "ACCEPT RETURN LOAD"
	_mission_return_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_mission_return_btn.pressed.connect(func() -> void:
		if not _mission_return_contract_id.is_empty():
			contract_accept_requested.emit(_mission_return_contract_id)
	)
	_mission_return_row.add_child(_mission_return_btn)

	# 1A. Visible 401 Auth Recovery / Stale-Server Warning Bar (hidden unless needed)
	_auth_bar = PanelContainer.new()
	_auth_bar.visible = false
	_auth_bar_sb = StyleBoxFlat.new()
	_auth_bar_sb.bg_color = Color(0.24, 0.06, 0.06, 0.96)
	_auth_bar_sb.border_color = Color(1.0, 0.42, 0.36, 0.95)
	_auth_bar_sb.set_border_width_all(1)
	_auth_bar_sb.set_content_margin_all(7)
	_auth_bar.add_theme_stylebox_override("panel", _auth_bar_sb)
	root_v.add_child(_auth_bar)
	var auth_r := HFlowContainer.new()
	auth_r.add_theme_constant_override("h_separation", 8)
	auth_r.add_theme_constant_override("v_separation", 6)
	_auth_bar.add_child(auth_r)
	_auth_bar_lbl = Label.new()
	_auth_bar_lbl.text = "Authentication failed (401)"
	_auth_bar_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_auth_bar_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_auth_bar_lbl.add_theme_color_override("font_color", Color("ffd0cc"))
	auth_r.add_child(_auth_bar_lbl)
	_resync_btn = Button.new()
	_resync_btn.text = "RE-SYNC LOCAL TOKENS"
	_resync_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_resync_btn.pressed.connect(func() -> void: resync_tokens_requested.emit())
	auth_r.add_child(_resync_btn)

	# 1B. Staged Outage Recovery Bar (only visible for Host Admin when server reports RECOVERY_REQUIRED!)
	_recovery_bar = PanelContainer.new()
	_recovery_bar.visible = false
	var rec_sb := StyleBoxFlat.new()
	rec_sb.bg_color = Color(0.22, 0.08, 0.04, 0.95)
	rec_sb.border_color = Color(1.0, 0.52, 0.30, 0.90)
	rec_sb.set_border_width_all(1)
	rec_sb.set_content_margin_all(6)
	_recovery_bar.add_theme_stylebox_override("panel", rec_sb)
	root_v.add_child(_recovery_bar)
	var rec_v := VBoxContainer.new()
	rec_v.add_theme_constant_override("separation", 6)
	_recovery_bar.add_child(rec_v)
	_rec_lbl = Label.new()
	_rec_lbl.text = "SERVER OUTAGE RECOVERY REQUIRED — Preview Freeze or Advance, then Commit:"
	_rec_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_rec_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_rec_lbl.add_theme_color_override("font_color", Color("ffd2a6"))
	rec_v.add_child(_rec_lbl)
	var rec_r := HFlowContainer.new()
	rec_r.add_theme_constant_override("h_separation", 8)
	rec_r.add_theme_constant_override("v_separation", 6)
	rec_v.add_child(rec_r)
	_pf_btn = Button.new()
	_pf_btn.text = "PREVIEW FREEZE"
	_pf_btn.pressed.connect(func() -> void: recovery_preview_requested.emit("FREEZE"))
	rec_r.add_child(_pf_btn)
	_pa_btn = Button.new()
	_pa_btn.text = "PREVIEW ADVANCE 60s"
	_pa_btn.pressed.connect(func() -> void: recovery_preview_requested.emit("ADVANCE"))
	rec_r.add_child(_pa_btn)
	_commit_rec_btn = Button.new()
	_commit_rec_btn.text = "COMMIT RECOVERY"
	_commit_rec_btn.disabled = true
	_commit_rec_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_commit_rec_btn.pressed.connect(func() -> void: recovery_commit_requested.emit())
	rec_r.add_child(_commit_rec_btn)

	# 2. Split: Left Orbital Map + Transfer Progress + Telemetry + Events | Right Planner & Controls
	var split := HBoxContainer.new()
	split.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	split.size_flags_vertical = Control.SIZE_EXPAND_FILL
	split.add_theme_constant_override("separation", 10)
	root_v.add_child(split)

	var left_v := VBoxContainer.new()
	_left_col = left_v
	left_v.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	left_v.size_flags_vertical = Control.SIZE_EXPAND_FILL
	left_v.size_flags_stretch_ratio = 1.30
	left_v.add_theme_constant_override("separation", 5)
	split.add_child(left_v)

	var canvas := CeresOrbitCanvas.new()
	canvas.owner_panel = self
	canvas.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	canvas.size_flags_vertical = Control.SIZE_EXPAND_FILL
	canvas.custom_minimum_size = Vector2(320, 176)
	_map_canvas = canvas
	left_v.add_child(_map_canvas)

	var phase_row := HBoxContainer.new()
	phase_row.add_theme_constant_override("separation", 8)
	left_v.add_child(phase_row)
	_phase_lbl = Label.new()
	_phase_lbl.text = "VOYAGE PHASE: IDLE"
	_phase_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_phase_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	phase_row.add_child(_phase_lbl)
	_phase_bar = ProgressBar.new()
	_phase_bar.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_phase_bar.min_value = 0.0
	_phase_bar.max_value = 100.0
	_phase_bar.value = 0.0
	_phase_bar.show_percentage = false
	_phase_bar.custom_minimum_size = Vector2(100, 12)
	phase_row.add_child(_phase_bar)

	_burn_timeline_card = PanelContainer.new()
	_burn_timeline_card.name = "PuBurnTimelineCard"
	_burn_timeline_card.visible = false
	var bt_sb := StyleBoxFlat.new()
	bt_sb.bg_color = Color(0.025, 0.06, 0.11, 0.94)
	bt_sb.border_color = Color(0.32, 0.72, 0.88, 0.55)
	bt_sb.set_border_width_all(1)
	bt_sb.set_content_margin_all(6)
	_burn_timeline_card.add_theme_stylebox_override("panel", bt_sb)
	left_v.add_child(_burn_timeline_card)

	var bt_v := VBoxContainer.new()
	bt_v.add_theme_constant_override("separation", 4)
	_burn_timeline_card.add_child(bt_v)

	var bt_segs := HFlowContainer.new()
	bt_segs.add_theme_constant_override("h_separation", 10)
	bt_segs.add_theme_constant_override("v_separation", 2)
	bt_v.add_child(bt_segs)

	_burn_seg_accel = Label.new()
	_burn_seg_accel.name = "PuBurnSegAccel"
	_burn_seg_accel.text = "1. ACCEL BURN"
	_burn_seg_accel.add_theme_font_override("font", ExpanseTheme.mono_bold())
	bt_segs.add_child(_burn_seg_accel)

	_burn_seg_flip = Label.new()
	_burn_seg_flip.name = "PuBurnSegFlip"
	_burn_seg_flip.text = "2. 180° FLIP"
	_burn_seg_flip.add_theme_font_override("font", ExpanseTheme.mono_bold())
	bt_segs.add_child(_burn_seg_flip)

	_burn_seg_brake = Label.new()
	_burn_seg_brake.name = "PuBurnSegBrake"
	_burn_seg_brake.text = "3. BRAKE & DOCK"
	_burn_seg_brake.add_theme_font_override("font", ExpanseTheme.mono_bold())
	bt_segs.add_child(_burn_seg_brake)

	_burn_eta_lbl = Label.new()
	_burn_eta_lbl.name = "PuBurnEtaReadout"
	_burn_eta_lbl.text = "Drive --G · Sim ETA -- · Real-world wait --"
	_burn_eta_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_burn_eta_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_burn_eta_lbl.add_theme_color_override("font_color", Color("d6ecff"))
	bt_v.add_child(_burn_eta_lbl)

	var map_ctrl_row := HFlowContainer.new()
	map_ctrl_row.add_theme_constant_override("h_separation", 5)
	map_ctrl_row.add_theme_constant_override("v_separation", 4)
	left_v.add_child(map_ctrl_row)

	_map_view_btn = Button.new()
	_map_view_btn.text = "MAP: AUTO"
	_map_view_btn.tooltip_text = "Toggle Orbital Map scale: AUTO | LOCAL | PLANET SYSTEM | SOL SYSTEM"
	_map_view_btn.pressed.connect(func() -> void:
		var idx := (_map_views.find(_map_view_mode) + 1) % _map_views.size()
		set_map_view_mode(_map_views[idx])
	)
	map_ctrl_row.add_child(_map_view_btn)
	_moon_filter_btn = Button.new()
	_moon_filter_btn.text = "MOONS: MAJOR"
	_moon_filter_btn.tooltip_text = "Filter displayed moons in Planet System view: MAJOR | NAMED | ALL (+Provisional)"
	_moon_filter_btn.pressed.connect(func() -> void:
		var idx := (_moon_filters.find(_moon_filter_mode) + 1) % _moon_filters.size()
		set_moon_filter(_moon_filters[idx])
	)
	map_ctrl_row.add_child(_moon_filter_btn)
	_map_zoom_out_btn = Button.new()
	_map_zoom_out_btn.text = "-"
	_map_zoom_out_btn.tooltip_text = "Zoom out 2D orbital map"
	_map_zoom_out_btn.pressed.connect(func() -> void: zoom_map(1.0 / 1.35))
	map_ctrl_row.add_child(_map_zoom_out_btn)
	_map_zoom_in_btn = Button.new()
	_map_zoom_in_btn.text = "+"
	_map_zoom_in_btn.tooltip_text = "Zoom in 2D orbital map"
	_map_zoom_in_btn.pressed.connect(func() -> void: zoom_map(1.35))
	map_ctrl_row.add_child(_map_zoom_in_btn)
	_map_recenter_btn = Button.new()
	_map_recenter_btn.text = "RECENTER"
	_map_recenter_btn.tooltip_text = "Reset 2D orbital map pan and zoom to 1.0x"
	_map_recenter_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_map_recenter_btn.pressed.connect(func() -> void: recenter_map())
	map_ctrl_row.add_child(_map_recenter_btn)

	_moon_info_lbl = Label.new()
	_moon_info_lbl.visible = false
	_moon_info_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_moon_info_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_moon_info_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	left_v.add_child(_moon_info_lbl)

	_detail_toggle_btn = Button.new()
	_detail_toggle_btn.text = "▸ ORBITAL TELEMETRY, VOYAGE LOG & SOL LOGISTICS DETAIL"
	_detail_toggle_btn.alignment = HORIZONTAL_ALIGNMENT_LEFT
	_detail_toggle_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_detail_toggle_btn.pressed.connect(func() -> void:
		set_details_expanded(not _details_expanded)
	)
	left_v.add_child(_detail_toggle_btn)

	_secondary_detail_box = VBoxContainer.new()
	_secondary_detail_box.visible = false
	_secondary_detail_box.add_theme_constant_override("separation", 4)
	left_v.add_child(_secondary_detail_box)

	_status_lbl = Label.new()
	_status_lbl.text = "FRAME: Sol Inertial · MODE: Idle · Awaiting server telemetry"
	_status_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_status_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_status_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_secondary_detail_box.add_child(_status_lbl)

	_events_lbl = Label.new()
	_events_lbl.text = "VOYAGE LOG: Compute a transfer plan and click APPROVE AUTONOMOUS PLAN to depart."
	_events_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_events_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_events_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	_secondary_detail_box.add_child(_events_lbl)

	# Right: Destination + Profile picker + explicit approval + controls + station service + standing orders
	var right_scroll := ScrollContainer.new()
	_right_scroll = right_scroll
	right_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	right_scroll.size_flags_stretch_ratio = 1.0
	right_scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	split.add_child(right_scroll)

	var right_outer := VBoxContainer.new()
	right_outer.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_outer.add_theme_constant_override("separation", 8)
	right_scroll.add_child(right_outer)

	_planner_group = VBoxContainer.new()
	_planner_group.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_planner_group.add_theme_constant_override("separation", 6)
	right_outer.add_child(_planner_group)
	var right_v := _planner_group

	_hdr_lbl = Label.new()
	_hdr_lbl.text = "STRATEGIC TRANSFER PROFILES"
	_hdr_lbl.add_theme_font_override("font", ExpanseTheme.display_bold())
	_hdr_lbl.add_theme_color_override("font_color", Color("ffb84d"))
	right_v.add_child(_hdr_lbl)

	var dest_row := HBoxContainer.new()
	dest_row.add_theme_constant_override("separation", 6)
	right_v.add_child(dest_row)
	_dest_lbl = Label.new()
	_dest_lbl.text = "DEST:"
	_dest_lbl.add_theme_color_override("font_color", Color("b8d7ee"))
	dest_row.add_child(_dest_lbl)
	_dest_select = OptionButton.new()
	_dest_select.name = "DestStationSelect"
	_dest_select.clip_text = true
	_dest_select.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_dest_select.size_flags_stretch_ratio = 1.4
	_dest_select.item_selected.connect(func(idx: int) -> void:
		if idx >= 0 and idx < _dest_ids.size():
			_select_station_and_berth(_dest_ids[idx], "")
	)
	dest_row.add_child(_dest_select)

	var berth_row := HBoxContainer.new()
	berth_row.add_theme_constant_override("separation", 6)
	right_v.add_child(berth_row)
	_berth_lbl = Label.new()
	_berth_lbl.text = "BERTH:"
	_berth_lbl.add_theme_color_override("font_color", Color("b8d7ee"))
	berth_row.add_child(_berth_lbl)
	_berth_select = OptionButton.new()
	_berth_select.name = "DestBerthSelect"
	_berth_select.clip_text = true
	_berth_select.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_berth_select.item_selected.connect(func(idx: int) -> void:
		if idx >= 0 and idx < _berth_ids.size():
			_dest_berth_id = _berth_ids[idx]
			destination_selected.emit(_dest_station_id, _dest_berth_id)
			if _map_canvas != null:
				_map_canvas.queue_redraw()
	)
	berth_row.add_child(_berth_select)

	var mode_row := HBoxContainer.new()
	mode_row.add_theme_constant_override("separation", 6)
	right_v.add_child(mode_row)
	_arrival_mode_lbl = Label.new()
	_arrival_mode_lbl.text = "MODE:"
	_arrival_mode_lbl.add_theme_color_override("font_color", Color("b8d7ee"))
	mode_row.add_child(_arrival_mode_lbl)
	_arrival_mode_opt = OptionButton.new()
	_arrival_mode_opt.name = "ArrivalModeSelect"
	_arrival_mode_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	for am in _arrival_modes:
		_arrival_mode_opt.add_item(am)
	_arrival_mode_opt.item_selected.connect(func(idx: int) -> void:
		if idx >= 0 and idx < _arrival_modes.size():
			_arrival_mode = _arrival_modes[idx]
			_refresh_cross_body_gate()
	)
	mode_row.add_child(_arrival_mode_opt)

	_cross_body_lbl = Label.new()
	_cross_body_lbl.visible = false
	_cross_body_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_cross_body_lbl.add_theme_color_override("font_color", Color("ffb84d"))
	right_v.add_child(_cross_body_lbl)

	_plot_btn = Button.new()
	_plot_btn.text = ShiposMessages.msg("nav.calculate_route", "Calculate route")
	_plot_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_plot_btn.pressed.connect(func() -> void: plan_compute_requested.emit(_dest_station_id))
	right_v.add_child(_plot_btn)

	_cand_box = VBoxContainer.new()
	_cand_box.add_theme_constant_override("separation", 5)
	right_v.add_child(_cand_box)

	_cand_meta_lbl = Label.new()
	_cand_meta_lbl.text = ""
	_cand_meta_lbl.visible = false
	_cand_meta_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_cand_meta_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	right_v.add_child(_cand_meta_lbl)

	_approve_btn = Button.new()
	_approve_btn.text = ShiposMessages.msg("nav.approve_plan", "Approve flight plan")
	_approve_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_approve_btn.pressed.connect(func() -> void:
		if _selected_idx >= 0 and _selected_idx < _candidates.size():
			var c: Dictionary = _candidates[_selected_idx]
			plan_approve_requested.emit(str(c.get("plan_id", "")), str(c.get("candidate_hash", "")))
	)
	right_v.add_child(_approve_btn)

	var act_row := HFlowContainer.new()
	act_row.add_theme_constant_override("h_separation", 6)
	act_row.add_theme_constant_override("v_separation", 6)
	right_v.add_child(act_row)

	_hold_btn = Button.new()
	_hold_btn.text = ShiposMessages.msg("nav.pause_plan", "Pause flight plan")
	_hold_btn.pressed.connect(func() -> void: plan_action_requested.emit("hold"))
	act_row.add_child(_hold_btn)

	_resume_btn = Button.new()
	_resume_btn.text = ShiposMessages.msg("nav.resume_plan", "Resume flight plan")
	_resume_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_resume_btn.pressed.connect(func() -> void: plan_action_requested.emit("resume"))
	act_row.add_child(_resume_btn)

	_take_helm_btn = Button.new()
	_take_helm_btn.text = ShiposMessages.msg("helm.cut_thrust", "Cut thrust")
	_take_helm_btn.add_theme_color_override("font_color", Color("ff8066"))
	_take_helm_btn.pressed.connect(func() -> void: plan_action_requested.emit("cut"))
	act_row.add_child(_take_helm_btn)

	_abort_btn = Button.new()
	_abort_btn.text = ShiposMessages.msg("nav.abort_plan", "Abort flight plan")
	_abort_btn.pressed.connect(func() -> void: plan_action_requested.emit("abort"))
	act_row.add_child(_abort_btn)

	_fly_bridge_btn = Button.new()
	_fly_bridge_btn.text = "FLY 3D BRIDGE [F1]"
	_fly_bridge_btn.tooltip_text = "Switch from orbital map to live 3D bridge cockpit & manual helm flight"
	_fly_bridge_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_fly_bridge_btn.pressed.connect(func() -> void: fly_bridge_requested.emit())
	act_row.add_child(_fly_bridge_btn)

	_skip_flip_btn = Button.new()
	_skip_flip_btn.name = "SkipToFlipBtn"
	_skip_flip_btn.text = "SKIP TO FLIP"
	_skip_flip_btn.tooltip_text = "Deterministically advance shared universe to the Flip-and-Burn turnaround (stops early on encounter/alert)"
	_skip_flip_btn.add_theme_color_override("font_color", Color("ffb84d"))
	_skip_flip_btn.disabled = true
	_skip_flip_btn.pressed.connect(func() -> void: advance_milestone_requested.emit("NEXT_FLIP"))
	act_row.add_child(_skip_flip_btn)

	_skip_approach_btn = Button.new()
	_skip_approach_btn.name = "SkipToApproachBtn"
	_skip_approach_btn.text = "SKIP TO APPROACH"
	_skip_approach_btn.tooltip_text = "Deterministically advance shared universe to 25 km destination approach (zero teleportation; halts on hazards)"
	_skip_approach_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_skip_approach_btn.disabled = true
	_skip_approach_btn.pressed.connect(func() -> void: advance_milestone_requested.emit("APPROACH_25KM"))
	act_row.add_child(_skip_approach_btn)

	_market_group = VBoxContainer.new()
	_market_group.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_market_group.add_theme_constant_override("separation", 6)
	right_outer.add_child(_market_group)

	_dock_lbl = Label.new()
	_dock_lbl.text = "STATION SERVICES: Awaiting station selection & catalogue data"
	_dock_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_dock_lbl.add_theme_color_override("font_color", Color("b8d7ee"))
	_market_group.add_child(_dock_lbl)
	_station_projects_lbl = Label.new()
	_station_projects_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_station_projects_lbl.hide()
	_market_group.add_child(_station_projects_lbl)

	_hub_bulletin_lbl = Label.new()
	_hub_bulletin_lbl.name = "PuHubBulletinLabel"
	_hub_bulletin_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_hub_bulletin_lbl.add_theme_color_override("font_color", Color("dcefff"))
	_hub_bulletin_lbl.hide()
	_market_group.add_child(_hub_bulletin_lbl)

	var svc_row := HFlowContainer.new()
	svc_row.add_theme_constant_override("h_separation", 6)
	svc_row.add_theme_constant_override("v_separation", 6)
	_market_group.add_child(svc_row)

	_refuel_btn = Button.new()
	_refuel_btn.text = ShiposMessages.msg("svc.refuel_main", "Refuel main (+150 kg)")
	_refuel_btn.pressed.connect(func() -> void: station_service_requested.emit("refuel_main"))
	svc_row.add_child(_refuel_btn)

	_refuel_full_btn = Button.new()
	_refuel_full_btn.name = "RefuelFullBtn"
	_refuel_full_btn.text = ShiposMessages.msg("svc.fill_main_tank", "Fill main tank")
	_refuel_full_btn.tooltip_text = "Top up main propellant tank to 100% capacity from docked station stock"
	_refuel_full_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_refuel_full_btn.pressed.connect(func() -> void: station_service_requested.emit("refuel_main_full"))
	svc_row.add_child(_refuel_full_btn)

	_rcs_btn = Button.new()
	_rcs_btn.text = ShiposMessages.msg("svc.refuel_rcs", "Refuel RCS (+30 kg)")
	_rcs_btn.pressed.connect(func() -> void: station_service_requested.emit("refuel_rcs"))
	svc_row.add_child(_rcs_btn)

	_repair_btn = Button.new()
	_repair_btn.text = ShiposMessages.msg("svc.repair_hull", "Repair hull")
	_repair_btn.tooltip_text = "Repair hull integrity, damaged subsystems, and O2 leaks from docked station repair units"
	_repair_btn.pressed.connect(func() -> void: station_service_requested.emit("repair_hull"))
	svc_row.add_child(_repair_btn)

	_rearm_btn = Button.new()
	_rearm_btn.name = "RearmWeaponsBtn"
	_rearm_btn.text = ShiposMessages.msg("svc.rearm_weapons", "Rearm weapons")
	_rearm_btn.tooltip_text = "Replenish railgun slugs, torpedoes, countermeasure flares, and 40mm PDC rounds from station stock"
	_rearm_btn.add_theme_color_override("font_color", Color("ffb84d"))
	_rearm_btn.pressed.connect(func() -> void: station_service_requested.emit("rearm_weapons"))
	svc_row.add_child(_rearm_btn)

	_commission_btn = Button.new()
	_commission_btn.name = "CommissionReplacementBtn"
	_commission_btn.text = "COMMISSION MK2 (1,500 Cr)"
	_commission_btn.tooltip_text = "Commission a replacement docked hull after permanent destruction (leaves old wreck salvageable)"
	_commission_btn.add_theme_color_override("font_color", Color("fd826b"))
	_commission_btn.visible = false
	_commission_btn.disabled = true
	_commission_btn.pressed.connect(func() -> void: commission_replacement_requested.emit(selected_station_id()))
	svc_row.add_child(_commission_btn)

	var refit_row := HBoxContainer.new()
	refit_row.add_theme_constant_override("separation", 6)
	_market_group.add_child(refit_row)

	_drive_refit_opt = OptionButton.new()
	_drive_refit_opt.name = "DriveRefitSelect"
	_drive_refit_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_drive_refit_opt.add_item("%s (0.3–2.5 g · 300 ks)" % ShiposMessages.msg("lore.longburn_drive", "Longburn drive"))
	_drive_refit_opt.add_item("D-He3 Torch (22 ks)")
	_drive_refit_opt.add_item("Dawn NTR (900 s)")
	refit_row.add_child(_drive_refit_opt)

	_refit_drive_btn = Button.new()
	_refit_drive_btn.name = "DriveRefitBtn"
	_refit_drive_btn.text = ShiposMessages.msg("svc.refit_drive", "Refit drive (250 Cr)")
	_refit_drive_btn.tooltip_text = "Swap main propulsion drive while docked at a station (250 Cr bay refit fee)"
	_refit_drive_btn.add_theme_color_override("font_color", Color("ffb84d"))
	_refit_drive_btn.disabled = true
	_refit_drive_btn.pressed.connect(func() -> void:
		var idx := _drive_refit_opt.selected
		if idx >= 0 and idx < _drive_profile_ids.size():
			drive_refit_requested.emit(_drive_profile_ids[idx])
	)
	refit_row.add_child(_refit_drive_btn)

	_drydock_standing_lbl = Label.new()
	_drydock_standing_lbl.name = "DrydockStandingLabel"
	_drydock_standing_lbl.text = "DRYDOCK 3.0 & STANDING · Dock at a station to refit loadouts or buy new hulls."
	_drydock_standing_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_drydock_standing_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_market_group.add_child(_drydock_standing_lbl)

	_crew_maint_lbl = Label.new()
	_crew_maint_lbl.name = "CrewMaintenanceLabel"
	_crew_maint_lbl.text = "CREW & MAINTENANCE · Balanced practice · Provisions nominal · No active overhauls"
	_crew_maint_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_crew_maint_lbl.add_theme_color_override("font_color", Color("b8d7ee"))
	_market_group.add_child(_crew_maint_lbl)

	var cm_row := HFlowContainer.new()
	cm_row.add_theme_constant_override("h_separation", 6)
	cm_row.add_theme_constant_override("v_separation", 4)
	_crew_practice_opt = OptionButton.new()
	_crew_practice_opt.add_item("Practice: Conservative", 0)
	_crew_practice_opt.set_item_metadata(0, "CONSERVATIVE")
	_crew_practice_opt.add_item("Practice: Balanced", 1)
	_crew_practice_opt.set_item_metadata(1, "BALANCED")
	_crew_practice_opt.add_item("Practice: Overdrive", 2)
	_crew_practice_opt.set_item_metadata(2, "OVERDRIVE")
	_crew_practice_opt.select(1)
	_crew_practice_opt.item_selected.connect(func(idx: int) -> void:
		var pr := str(_crew_practice_opt.get_item_metadata(idx))
		crew_ops_action_requested.emit({"action": "set_practice", "practice": pr})
	)
	cm_row.add_child(_crew_practice_opt)
	_crew_inspect_btn = Button.new()
	_crew_inspect_btn.text = "INSPECT"
	_crew_inspect_btn.pressed.connect(func() -> void: crew_ops_action_requested.emit({"action": "inspect"}))
	cm_row.add_child(_crew_inspect_btn)
	_crew_prov_btn = Button.new()
	_crew_prov_btn.text = "PROVISIONS"
	_crew_prov_btn.pressed.connect(func() -> void: crew_ops_action_requested.emit({"action": "resupply_provisions"}))
	cm_row.add_child(_crew_prov_btn)
	_crew_sub_opt = OptionButton.new()
	_crew_sub_opt.name = "CrewOverhaulSubsystemSelect"
	_crew_sub_opt.add_item("Drive", 0)
	_crew_sub_opt.set_item_metadata(0, "drive")
	_crew_sub_opt.add_item("Reactor", 1)
	_crew_sub_opt.set_item_metadata(1, "reactor")
	_crew_sub_opt.add_item("RCS", 2)
	_crew_sub_opt.set_item_metadata(2, "rcs")
	_crew_sub_opt.add_item("Life Support", 3)
	_crew_sub_opt.set_item_metadata(3, "life_support")
	_crew_sub_opt.add_item("Hull Overhaul", 4)
	_crew_sub_opt.set_item_metadata(4, "hull_overhaul")
	_crew_sub_opt.select(0)
	cm_row.add_child(_crew_sub_opt)
	_crew_overhaul_btn = Button.new()
	_crew_overhaul_btn.text = "OVERHAUL"
	_crew_overhaul_btn.pressed.connect(func() -> void:
		var sidx := _crew_sub_opt.selected if _crew_sub_opt != null else 0
		var sub_id := str(_crew_sub_opt.get_item_metadata(sidx)) if (_crew_sub_opt != null and sidx >= 0) else "drive"
		crew_ops_action_requested.emit({"action": "start_maintenance", "subsystem": sub_id})
	)
	cm_row.add_child(_crew_overhaul_btn)
	_crew_order_act_btn = Button.new()
	_crew_order_act_btn.name = "CrewOrderActionBtn"
	_crew_order_act_btn.text = "CANCEL WORK"
	_crew_order_act_btn.visible = false
	_crew_order_act_btn.pressed.connect(func() -> void:
		if _active_maint_order_id.is_empty():
			return
		var act_m := "resume_maintenance" if _active_maint_order_status == "PAUSED" else "cancel_maintenance"
		crew_ops_action_requested.emit({"action": act_m, "order_id": _active_maint_order_id})
	)
	cm_row.add_child(_crew_order_act_btn)
	_crew_order_cancel_btn = Button.new()
	_crew_order_cancel_btn.name = "CrewOrderCancelPausedBtn"
	_crew_order_cancel_btn.text = "CANCEL PAUSED"
	_crew_order_cancel_btn.visible = false
	_crew_order_cancel_btn.add_theme_color_override("font_color", Color("ff8066"))
	_crew_order_cancel_btn.pressed.connect(func() -> void:
		if _active_maint_order_id.is_empty():
			return
		crew_ops_action_requested.emit({"action": "cancel_maintenance", "order_id": _active_maint_order_id})
	)
	cm_row.add_child(_crew_order_cancel_btn)
	_market_group.add_child(cm_row)

	_crew_roster_row = HFlowContainer.new()
	_crew_roster_row.name = "CrewRosterActionRow"
	_crew_roster_row.add_theme_constant_override("h_separation", 6)
	_crew_roster_row.add_theme_constant_override("v_separation", 4)
	_crew_member_opt = OptionButton.new()
	_crew_member_opt.name = "CrewMemberActionSelect"
	_crew_member_opt.custom_minimum_size = Vector2(220, 32)
	_crew_member_opt.clip_text = true
	_crew_member_opt.item_selected.connect(func(_idx: int) -> void: _sync_crew_member_btn())
	_crew_roster_row.add_child(_crew_member_opt)
	_crew_member_act_btn = Button.new()
	_crew_member_act_btn.name = "CrewMemberActionBtn"
	_crew_member_act_btn.text = "CREW ACTION"
	_crew_member_act_btn.disabled = true
	_crew_member_act_btn.pressed.connect(func() -> void:
		var idx := _crew_member_opt.selected if _crew_member_opt != null else -1
		if idx >= 0 and idx < _crew_roster_actions.size():
			crew_ops_action_requested.emit(_crew_roster_actions[idx].get("payload", {}))
	)
	_crew_roster_row.add_child(_crew_member_act_btn)
	_market_group.add_child(_crew_roster_row)

	var loadout_row := HBoxContainer.new()
	loadout_row.add_theme_constant_override("separation", 6)
	_market_group.add_child(loadout_row)

	_loadout_refit_opt = OptionButton.new()
	_loadout_refit_opt.name = "LoadoutRefitSelect"
	_loadout_refit_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_loadout_refit_opt.clip_text = true
	loadout_row.add_child(_loadout_refit_opt)

	_refit_loadout_btn = Button.new()
	_refit_loadout_btn.name = "LoadoutRefitBtn"
	_refit_loadout_btn.text = "REFIT LOADOUT"
	_refit_loadout_btn.tooltip_text = "Install selected Drydock 3.0 loadout preset while docked (credits + station parts)"
	_refit_loadout_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_refit_loadout_btn.disabled = true
	_refit_loadout_btn.pressed.connect(func() -> void:
		var lidx := _loadout_refit_opt.selected
		if lidx >= 0 and lidx < _drydock_loadout_ids.size():
			loadout_refit_requested.emit(_drydock_loadout_ids[lidx])
	)
	loadout_row.add_child(_refit_loadout_btn)

	var buy_row := HFlowContainer.new()
	buy_row.add_theme_constant_override("h_separation", 6)
	buy_row.add_theme_constant_override("v_separation", 4)
	_market_group.add_child(buy_row)

	_buy_hull_opt = OptionButton.new()
	_buy_hull_opt.name = "ShipyardHullSelect"
	_buy_hull_opt.custom_minimum_size = Vector2(210, 32)
	_buy_hull_opt.clip_text = true
	buy_row.add_child(_buy_hull_opt)

	_buy_ship_btn = Button.new()
	_buy_ship_btn.name = "ShipyardBuyBtn"
	_buy_ship_btn.text = "BUY SHIP"
	_buy_ship_btn.tooltip_text = "Purchase a new hull into an open berth at the docked shipyard"
	_buy_ship_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_buy_ship_btn.disabled = true
	_buy_ship_btn.pressed.connect(func() -> void:
		var hidx := _buy_hull_opt.selected
		if hidx >= 0 and hidx < _drydock_hull_ids.size():
			var drv_idx := _drive_refit_opt.selected if _drive_refit_opt != null else 0
			var drv_use := _drive_profile_ids[drv_idx] if (drv_idx >= 0 and drv_idx < _drive_profile_ids.size()) else "epstein_torch"
			purchase_ship_requested.emit(_drydock_hull_ids[hidx], drv_use)
	)
	buy_row.add_child(_buy_ship_btn)

	_shipyard_toggle_btn = Button.new()
	_shipyard_toggle_btn.name = "PuShipyardToggleBtn"
	_shipyard_toggle_btn.text = "SHIPYARD, UPGRADES & RANGE CALCULATOR [+]"
	_shipyard_toggle_btn.toggle_mode = true
	_shipyard_toggle_btn.button_pressed = false
	_shipyard_toggle_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_shipyard_toggle_btn.pressed.connect(func() -> void:
		if _shipyard_visual_box != null:
			var open := not _shipyard_visual_box.visible
			_shipyard_visual_box.visible = open
			_shipyard_toggle_btn.button_pressed = open
			_shipyard_toggle_btn.text = "SHIPYARD, UPGRADES & RANGE CALCULATOR [%s]" % ("-" if open else "+")
	)
	_market_group.add_child(_shipyard_toggle_btn)

	_shipyard_visual_box = VBoxContainer.new()
	_shipyard_visual_box.name = "PuShipyardVisualBox"
	_shipyard_visual_box.visible = false
	_shipyard_visual_box.add_theme_constant_override("separation", 6)
	_market_group.add_child(_shipyard_visual_box)

	_range_readout_lbl = Label.new()
	_range_readout_lbl.name = "PuRangeReadoutLabel"
	_range_readout_lbl.text = "Sign in and select a ship to calculate Sol range & compare hulls."
	_range_readout_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_range_readout_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_range_readout_lbl.add_theme_color_override("font_color", Color("d6ecff"))
	_shipyard_visual_box.add_child(_range_readout_lbl)

	var rng_row := HFlowContainer.new()
	rng_row.add_theme_constant_override("h_separation", 6)
	rng_row.add_theme_constant_override("v_separation", 4)
	_shipyard_visual_box.add_child(rng_row)

	_range_drive_opt = OptionButton.new()
	_range_drive_opt.name = "PuRangeDrivePreviewSelect"
	_range_drive_opt.clip_text = true
	_range_drive_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_range_drive_opt.custom_minimum_size = Vector2(200, 0)
	_range_drive_opt.item_selected.connect(func(_i: int) -> void:
		_visual_shipyard_sig = ""
		_refresh_visual_shipyard_and_range(_state.get("drydock", {}) if _state.get("drydock") is Dictionary else {})
	)
	rng_row.add_child(_range_drive_opt)

	_range_refit_btn = Button.new()
	_range_refit_btn.name = "PuRangeRefitBtn"
	_range_refit_btn.text = "REFIT DRIVE"
	_range_refit_btn.disabled = true
	_range_refit_btn.add_theme_color_override("font_color", Color("ffb84d"))
	_range_refit_btn.pressed.connect(func() -> void:
		var idx := _range_drive_opt.selected if _range_drive_opt != null else -1
		if idx >= 0 and idx < _range_profile_ids.size():
			drive_refit_requested.emit(_range_profile_ids[idx])
	)
	rng_row.add_child(_range_refit_btn)

	_range_calc_grid = HFlowContainer.new()
	_range_calc_grid.name = "PuRangeCalcGrid"
	_range_calc_grid.add_theme_constant_override("h_separation", 6)
	_range_calc_grid.add_theme_constant_override("v_separation", 6)
	_shipyard_visual_box.add_child(_range_calc_grid)

	_shipyard_cards_grid = VBoxContainer.new()
	_shipyard_cards_grid.name = "PuShipyardCardsGrid"
	_shipyard_cards_grid.add_theme_constant_override("separation", 6)
	_shipyard_visual_box.add_child(_shipyard_cards_grid)

	_hangar_lbl = Label.new()
	_hangar_lbl.name = "HangarRefineryLabel"
	_hangar_lbl.text = "STATION HANGAR & REFINERY · Locker: 0/5000 kg · Refinery: Idle"
	_hangar_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_hangar_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_market_group.add_child(_hangar_lbl)

	_refinery_progress_wrap = VBoxContainer.new()
	_refinery_progress_wrap.name = "PuRefineryProgressWrap"
	_refinery_progress_wrap.visible = false
	_refinery_progress_wrap.add_theme_constant_override("separation", 2)
	_market_group.add_child(_refinery_progress_wrap)

	_refinery_progress_lbl = Label.new()
	_refinery_progress_lbl.name = "PuRefineryProgressLabel"
	_refinery_progress_lbl.text = "Refining batch..."
	_refinery_progress_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_refinery_progress_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_refinery_progress_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	_refinery_progress_wrap.add_child(_refinery_progress_lbl)

	_refinery_progress_bar = ProgressBar.new()
	_refinery_progress_bar.name = "PuRefineryProgressBar"
	_refinery_progress_bar.min_value = 0.0
	_refinery_progress_bar.max_value = 100.0
	_refinery_progress_bar.value = 0.0
	_refinery_progress_bar.show_percentage = false
	_refinery_progress_bar.custom_minimum_size = Vector2(0, 10)
	_refinery_progress_wrap.add_child(_refinery_progress_bar)

	var hangar_row := HFlowContainer.new()
	hangar_row.add_theme_constant_override("h_separation", 6)
	hangar_row.add_theme_constant_override("v_separation", 4)
	_market_group.add_child(hangar_row)

	_hangar_comm_opt = OptionButton.new()
	_hangar_comm_opt.name = "HangarCommoditySelect"
	_hangar_comm_opt.custom_minimum_size = Vector2(150, 32)
	_hangar_comm_opt.clip_text = true
	for h_cid in ["water_ice_kg", "refined_ore_kg", "volatiles_kg", "main_fuel_kg", "rcs_fuel_kg", "o2_kg", "potable_water_kg", "repair_units", "machine_parts_kg", "filtration_spares_kg"]:
		_hangar_comm_opt.add_item(_humanize_token(h_cid))
	hangar_row.add_child(_hangar_comm_opt)

	_hangar_qty_edit = LineEdit.new()
	_hangar_qty_edit.name = "HangarQtyInput"
	_hangar_qty_edit.text = "100"
	_hangar_qty_edit.placeholder_text = "kg"
	_hangar_qty_edit.custom_minimum_size = Vector2(72, 32)
	hangar_row.add_child(_hangar_qty_edit)

	_hangar_deposit_btn = Button.new()
	_hangar_deposit_btn.name = "HangarDepositBtn"
	_hangar_deposit_btn.text = "STASH"
	_hangar_deposit_btn.disabled = true
	_hangar_deposit_btn.pressed.connect(func() -> void:
		var hcids := ["water_ice_kg", "refined_ore_kg", "volatiles_kg", "main_fuel_kg", "rcs_fuel_kg", "o2_kg", "potable_water_kg", "repair_units", "machine_parts_kg", "filtration_spares_kg"]
		var hi := _hangar_comm_opt.selected
		if hi >= 0 and hi < hcids.size():
			hangar_transfer_requested.emit("deposit", hcids[hi], _selected_hangar_qty_kg())
	)
	hangar_row.add_child(_hangar_deposit_btn)

	_hangar_withdraw_btn = Button.new()
	_hangar_withdraw_btn.name = "HangarWithdrawBtn"
	_hangar_withdraw_btn.text = "PULL"
	_hangar_withdraw_btn.disabled = true
	_hangar_withdraw_btn.pressed.connect(func() -> void:
		var hcids := ["water_ice_kg", "refined_ore_kg", "volatiles_kg", "main_fuel_kg", "rcs_fuel_kg", "o2_kg", "potable_water_kg", "repair_units", "machine_parts_kg", "filtration_spares_kg"]
		var hi := _hangar_comm_opt.selected
		if hi >= 0 and hi < hcids.size():
			hangar_transfer_requested.emit("withdraw", hcids[hi], _selected_hangar_qty_kg())
	)
	hangar_row.add_child(_hangar_withdraw_btn)

	_hangar_pump_btn = Button.new()
	_hangar_pump_btn.name = "HangarPumpBtn"
	_hangar_pump_btn.text = "PUMP TANK"
	_hangar_pump_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_hangar_pump_btn.disabled = true
	_hangar_pump_btn.pressed.connect(func() -> void:
		var hcids := ["water_ice_kg", "refined_ore_kg", "volatiles_kg", "main_fuel_kg", "rcs_fuel_kg", "o2_kg", "potable_water_kg", "repair_units", "machine_parts_kg", "filtration_spares_kg"]
		var hi := _hangar_comm_opt.selected
		if hi >= 0 and hi < hcids.size():
			hangar_transfer_requested.emit("pump", hcids[hi], _selected_hangar_qty_kg())
	)
	hangar_row.add_child(_hangar_pump_btn)

	var ref_row := HFlowContainer.new()
	ref_row.add_theme_constant_override("h_separation", 6)
	ref_row.add_theme_constant_override("v_separation", 4)
	_market_group.add_child(ref_row)

	_refinery_recipe_opt = OptionButton.new()
	_refinery_recipe_opt.name = "RefineryRecipeSelect"
	_refinery_recipe_opt.custom_minimum_size = Vector2(190, 32)
	_refinery_recipe_opt.clip_text = true
	ref_row.add_child(_refinery_recipe_opt)

	_refinery_batches_opt = OptionButton.new()
	_refinery_batches_opt.name = "RefineryBatchSelect"
	_refinery_batches_opt.custom_minimum_size = Vector2(72, 32)
	for b_cnt in [1, 2, 4, 8]:
		_refinery_batches_opt.add_item("x%d" % b_cnt, b_cnt)
	_refinery_batches_opt.select(0)
	_refinery_batches_opt.item_selected.connect(func(idx: int) -> void:
		if _refinery_start_btn != null:
			_refinery_start_btn.text = "REFINE x%d" % _refinery_batches_opt.get_item_id(idx)
	)
	ref_row.add_child(_refinery_batches_opt)

	_refinery_start_btn = Button.new()
	_refinery_start_btn.name = "RefineryStartBtn"
	_refinery_start_btn.text = "REFINE x1"
	_refinery_start_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_refinery_start_btn.disabled = true
	_refinery_start_btn.pressed.connect(func() -> void:
		var ri := _refinery_recipe_opt.selected
		var bi := _refinery_batches_opt.selected if _refinery_batches_opt != null else 0
		var batches := _refinery_batches_opt.get_item_id(bi) if (_refinery_batches_opt != null and bi >= 0) else 1
		if ri >= 0 and ri < _refinery_recipe_ids.size():
			refinery_start_requested.emit(_refinery_recipe_ids[ri], maxi(1, batches))
	)
	ref_row.add_child(_refinery_start_btn)

	_refinery_cancel_btn = Button.new()
	_refinery_cancel_btn.name = "RefineryCancelBtn"
	_refinery_cancel_btn.text = "CANCEL JOB"
	_refinery_cancel_btn.add_theme_color_override("font_color", Color("ff8066"))
	_refinery_cancel_btn.disabled = true
	_refinery_cancel_btn.pressed.connect(func() -> void:
		if not _active_refinery_job_id.is_empty():
			refinery_cancel_requested.emit(_active_refinery_job_id)
	)
	ref_row.add_child(_refinery_cancel_btn)

	_career_lbl = Label.new()
	_career_lbl.name = "CareerLogbookLabel"
	_career_lbl.text = "CAREER & FLEET CHARTERS · Rank: CADET COURIER · Charter: Idle"
	_career_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_career_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_market_group.add_child(_career_lbl)

	_wallet_transfer_row = HFlowContainer.new()
	_wallet_transfer_row.name = "PuWalletTransferRow"
	_wallet_transfer_row.add_theme_constant_override("h_separation", 6)
	_wallet_transfer_row.add_theme_constant_override("v_separation", 4)
	_wallet_to_edit = LineEdit.new()
	_wallet_to_edit.name = "PuWalletToInput"
	_wallet_to_edit.placeholder_text = "Recipient ID (acc_pilot2)"
	_wallet_to_edit.custom_minimum_size = Vector2(165, 32)
	_wallet_transfer_row.add_child(_wallet_to_edit)
	_wallet_amt_edit = LineEdit.new()
	_wallet_amt_edit.name = "PuWalletAmtInput"
	_wallet_amt_edit.placeholder_text = "Credits"
	_wallet_amt_edit.text = "250"
	_wallet_amt_edit.custom_minimum_size = Vector2(84, 32)
	_wallet_transfer_row.add_child(_wallet_amt_edit)
	_wallet_memo_edit = LineEdit.new()
	_wallet_memo_edit.name = "PuWalletMemoInput"
	_wallet_memo_edit.placeholder_text = "Crew payout memo"
	_wallet_memo_edit.custom_minimum_size = Vector2(140, 32)
	_wallet_transfer_row.add_child(_wallet_memo_edit)
	_wallet_send_btn = Button.new()
	_wallet_send_btn.name = "PuWalletSendBtn"
	_wallet_send_btn.text = "SEND CREDITS"
	_wallet_send_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_wallet_send_btn.pressed.connect(func() -> void:
		var dst := _wallet_to_edit.text.strip_edges() if _wallet_to_edit != null else ""
		var raw_cr := _wallet_amt_edit.text.strip_edges() if _wallet_amt_edit != null else "0"
		var cr_val := float(raw_cr) if raw_cr.is_valid_float() or raw_cr.is_valid_int() else 0.0
		var memo_s := _wallet_memo_edit.text.strip_edges() if _wallet_memo_edit != null else ""
		if dst.is_empty() or cr_val <= 0.0:
			set_feedback("Enter a recipient account ID and credit amount > 0.", true)
			return
		wallet_transfer_requested.emit(dst, cr_val, memo_s)
	)
	_wallet_transfer_row.add_child(_wallet_send_btn)
	_market_group.add_child(_wallet_transfer_row)

	_receipts_lbl = Label.new()
	_receipts_lbl.name = "PuCareerReceiptsLabel"
	_receipts_lbl.text = "RECENT RECEIPTS · None recorded yet"
	_receipts_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_receipts_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_receipts_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	_market_group.add_child(_receipts_lbl)

	_company_lbl = Label.new()
	_company_lbl.name = "PuCompanySummaryLabel"
	_company_lbl.text = "COMPANY · Independent Captain (found a transport line in Fleet Logistics)"
	_company_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_company_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	_market_group.add_child(_company_lbl)

	_company_ops_row = HFlowContainer.new()
	_company_ops_row.name = "PuCompanyOpsRow"
	_company_ops_row.add_theme_constant_override("h_separation", 6)
	_company_ops_row.add_theme_constant_override("v_separation", 4)
	_co_name_edit = LineEdit.new()
	_co_name_edit.name = "PuCompanyNameInput"
	_co_name_edit.placeholder_text = "Ceres Belt Lines"
	_co_name_edit.custom_minimum_size = Vector2(170, 32)
	_company_ops_row.add_child(_co_name_edit)
	_co_cap_edit = LineEdit.new()
	_co_cap_edit.name = "PuCompanyCapitalInput"
	_co_cap_edit.text = "2500"
	_co_cap_edit.placeholder_text = "Capital Cr"
	_co_cap_edit.custom_minimum_size = Vector2(92, 32)
	_co_cap_edit.text_changed.connect(func(_t: String) -> void:
		if _co_found_btn != null:
			_co_found_btn.text = "FOUND COMPANY (%.0f Cr)" % _selected_company_capital_cr()
	)
	_company_ops_row.add_child(_co_cap_edit)
	_co_found_btn = Button.new()
	_co_found_btn.name = "PuCompanyFoundBtn"
	_co_found_btn.text = "FOUND COMPANY (2500 Cr)"
	_co_found_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_co_found_btn.pressed.connect(func() -> void:
		var nm := _co_name_edit.text.strip_edges() if _co_name_edit != null else ""
		if nm.is_empty():
			nm = "Ceres Belt Lines"
		var cur_sid := str(_state.get("ship_id", ""))
		var s_arr: Array = [cur_sid] if not cur_sid.is_empty() else []
		company_action_requested.emit({"action": "create", "name": nm, "initial_capital_cr": _selected_company_capital_cr(), "ship_ids": s_arr})
	)
	_company_ops_row.add_child(_co_found_btn)
	_co_assign_btn = Button.new()
	_co_assign_btn.name = "PuCompanyAssignShipBtn"
	_co_assign_btn.text = "ASSIGN SHIP"
	_co_assign_btn.visible = false
	_co_assign_btn.pressed.connect(func() -> void:
		var cur_sid := str(_state.get("ship_id", ""))
		if not _active_company_id.is_empty() and not cur_sid.is_empty():
			company_action_requested.emit({"company_id": _active_company_id, "action": "assign_ship", "ship_id": cur_sid})
	)
	_company_ops_row.add_child(_co_assign_btn)
	_co_route_src_opt = OptionButton.new()
	_co_route_src_opt.name = "PuCompanyRouteSrcSelect"
	_co_route_src_opt.add_item("From: Docked / Auto", 0)
	_co_route_src_opt.set_item_metadata(0, "")
	_co_route_src_opt.add_item("From: Ceres Low Depot", 1)
	_co_route_src_opt.set_item_metadata(1, "ceres_low_depot")
	_co_route_src_opt.add_item("From: Ceres High Depot", 2)
	_co_route_src_opt.set_item_metadata(2, "ceres_high_depot")
	_co_route_src_opt.add_item("From: Tycho Station", 3)
	_co_route_src_opt.set_item_metadata(3, "tycho_station")
	_co_route_src_opt.add_item("From: Hygiea Shipyard", 4)
	_co_route_src_opt.set_item_metadata(4, "hygiea_shipyard")
	_co_route_src_opt.visible = false
	_company_ops_row.add_child(_co_route_src_opt)
	_co_route_dst_opt = OptionButton.new()
	_co_route_dst_opt.name = "PuCompanyRouteDestSelect"
	_co_route_dst_opt.add_item("To: Ceres High Depot", 0)
	_co_route_dst_opt.set_item_metadata(0, "ceres_high_depot")
	_co_route_dst_opt.add_item("To: Ceres Low Depot", 1)
	_co_route_dst_opt.set_item_metadata(1, "ceres_low_depot")
	_co_route_dst_opt.add_item("To: Tycho Station", 2)
	_co_route_dst_opt.set_item_metadata(2, "tycho_station")
	_co_route_dst_opt.add_item("To: Hygiea Shipyard", 3)
	_co_route_dst_opt.set_item_metadata(3, "hygiea_shipyard")
	_co_route_dst_opt.visible = false
	_company_ops_row.add_child(_co_route_dst_opt)
	_co_route_comm_opt = OptionButton.new()
	_co_route_comm_opt.name = "PuCompanyRouteCommSelect"
	_co_route_comm_opt.add_item("Water Ice", 0)
	_co_route_comm_opt.set_item_metadata(0, "water_ice_kg")
	_co_route_comm_opt.add_item("Propellant", 1)
	_co_route_comm_opt.set_item_metadata(1, "main_fuel_kg")
	_co_route_comm_opt.add_item("Refined Ore", 2)
	_co_route_comm_opt.set_item_metadata(2, "refined_ore_kg")
	_co_route_comm_opt.add_item("Drive Spares", 3)
	_co_route_comm_opt.set_item_metadata(3, "machine_parts_kg")
	_co_route_comm_opt.visible = false
	_company_ops_row.add_child(_co_route_comm_opt)
	_co_route_kg_edit = LineEdit.new()
	_co_route_kg_edit.name = "PuCompanyRouteKgInput"
	_co_route_kg_edit.text = "150"
	_co_route_kg_edit.placeholder_text = "kg"
	_co_route_kg_edit.custom_minimum_size = Vector2(74, 32)
	_co_route_kg_edit.visible = false
	_company_ops_row.add_child(_co_route_kg_edit)
	_co_route_start_btn = Button.new()
	_co_route_start_btn.name = "PuCompanyRouteStartBtn"
	_co_route_start_btn.text = "START ROUTE"
	_co_route_start_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_co_route_start_btn.visible = false
	_co_route_start_btn.pressed.connect(func() -> void:
		if _active_company_id.is_empty():
			return
		var dst_i := _co_route_dst_opt.selected if _co_route_dst_opt != null else 0
		var dst_s := str(_co_route_dst_opt.get_item_metadata(dst_i)) if dst_i >= 0 else "ceres_high_depot"
		var src_pick := ""
		if _co_route_src_opt != null and _co_route_src_opt.selected >= 0:
			src_pick = str(_co_route_src_opt.get_item_metadata(_co_route_src_opt.selected))
		var dock_s := str(_state.get("docked_station_id", ""))
		var src_s := src_pick if (not src_pick.is_empty() and src_pick != dst_s) else (dock_s if (not dock_s.is_empty() and dock_s != dst_s) else ("ceres_low_depot" if dst_s != "ceres_low_depot" else "ceres_high_depot"))
		var c_i := _co_route_comm_opt.selected if _co_route_comm_opt != null else 0
		var c_id := str(_co_route_comm_opt.get_item_metadata(c_i)) if c_i >= 0 else "water_ice_kg"
		var cos_arr: Array = Array(_state.get("companies", []))
		var sids: Array = []
		if not cos_arr.is_empty() and cos_arr[0] is Dictionary:
			sids = Array((cos_arr[0] as Dictionary).get("ship_ids", []))
		if sids.is_empty() and not str(_state.get("ship_id", "")).is_empty():
			sids = [str(_state.get("ship_id", ""))]
		var kg_raw := _co_route_kg_edit.text.strip_edges() if _co_route_kg_edit != null else "150"
		var route_kg := clampf(float(kg_raw) if (kg_raw.is_valid_float() or kg_raw.is_valid_int()) else 150.0, 20.0, 20000.0)
		company_action_requested.emit({
			"company_id": _active_company_id,
			"action": "create_route",
			"source_station_id": src_s,
			"dest_station_id": dst_s,
			"commodity_id": c_id,
			"amount_kg": route_kg,
			"target_runs": 4,
			"ship_ids": sids,
		})
	)
	_company_ops_row.add_child(_co_route_start_btn)
	_co_route_toggle_btn = Button.new()
	_co_route_toggle_btn.name = "PuCompanyRouteToggleBtn"
	_co_route_toggle_btn.text = "PAUSE ROUTE"
	_co_route_toggle_btn.visible = false
	_co_route_toggle_btn.pressed.connect(func() -> void:
		if _active_company_id.is_empty() or _active_company_route_id.is_empty():
			return
		var act_r := "resume_route" if _active_company_route_status == "PAUSED" else "pause_route"
		company_action_requested.emit({"company_id": _active_company_id, "action": act_r, "route_id": _active_company_route_id})
	)
	_company_ops_row.add_child(_co_route_toggle_btn)
	_market_group.add_child(_company_ops_row)

	_fleet_summary_lbl = Label.new()
	_fleet_summary_lbl.name = "PuFleetSummaryLabel"
	_fleet_summary_lbl.text = "MY FLEET · Connecting..."
	_fleet_summary_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_fleet_summary_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_market_group.add_child(_fleet_summary_lbl)

	_fleet_toggle_btn = Button.new()
	_fleet_toggle_btn.name = "PuFleetOverviewToggleBtn"
	_fleet_toggle_btn.text = "MY FLEET OVERVIEW (0 ships) [+]"
	_fleet_toggle_btn.toggle_mode = true
	_fleet_toggle_btn.button_pressed = false
	_fleet_toggle_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_fleet_toggle_btn.pressed.connect(func() -> void:
		if _fleet_overview_box != null:
			var open := not _fleet_overview_box.visible
			_fleet_overview_box.visible = open
			_fleet_toggle_btn.button_pressed = open
			_sync_fleet_toggle_label(_fleet_cards_grid.get_child_count() if _fleet_cards_grid != null else 0, open)
	)
	_market_group.add_child(_fleet_toggle_btn)

	_fleet_overview_box = VBoxContainer.new()
	_fleet_overview_box.name = "PuFleetOverviewBox"
	_fleet_overview_box.visible = false
	_fleet_overview_box.add_theme_constant_override("separation", 6)
	_market_group.add_child(_fleet_overview_box)

	_fleet_readout_lbl = Label.new()
	_fleet_readout_lbl.name = "PuFleetReadoutLabel"
	_fleet_readout_lbl.text = "Sign in to view controllable ships, fuel reserves, active jobs & charters."
	_fleet_readout_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_fleet_readout_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_fleet_readout_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	_fleet_overview_box.add_child(_fleet_readout_lbl)

	_fleet_cards_grid = VBoxContainer.new()
	_fleet_cards_grid.name = "PuFleetCardsGrid"
	_fleet_cards_grid.add_theme_constant_override("separation", 6)
	_fleet_overview_box.add_child(_fleet_cards_grid)

	_career_opener_row = HBoxContainer.new()
	_career_opener_row.name = "PuCareerOpenerRow"
	_career_opener_row.visible = false
	_career_opener_row.add_theme_constant_override("separation", 6)
	_market_group.add_child(_career_opener_row)

	_career_opener_lbl = Label.new()
	_career_opener_lbl.name = "PuCareerOpenerLabel"
	_career_opener_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_career_opener_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_career_opener_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	_career_opener_row.add_child(_career_opener_lbl)

	_career_opener_action_btn = Button.new()
	_career_opener_action_btn.name = "PuCareerOpenerClaimBtn"
	_career_opener_action_btn.text = "CLAIM +500 Cr"
	_career_opener_action_btn.visible = false
	_career_opener_action_btn.pressed.connect(func() -> void:
		career_opener_action_requested.emit("claim_bonus")
	)
	_career_opener_row.add_child(_career_opener_action_btn)

	_career_opener_skip_btn = Button.new()
	_career_opener_skip_btn.name = "PuCareerOpenerSkipBtn"
	_career_opener_skip_btn.text = "SKIP"
	_career_opener_skip_btn.pressed.connect(func() -> void:
		career_opener_action_requested.emit("dismiss")
	)
	_career_opener_row.add_child(_career_opener_skip_btn)

	_radio_ticker_lbl = Label.new()
	_radio_ticker_lbl.name = "PuRadioTickerLabel"
	_radio_ticker_lbl.text = "BRIDGE RADIO: Standing by on local traffic band."
	_radio_ticker_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_radio_ticker_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_radio_ticker_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	_market_group.add_child(_radio_ticker_lbl)

	_stealth_port_lbl = Label.new()
	_stealth_port_lbl.name = "PuStealthPortLabel"
	_stealth_port_lbl.text = "SIGNATURE: — · PORT: CLEAR"
	_stealth_port_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_stealth_port_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_stealth_port_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_market_group.add_child(_stealth_port_lbl)

	_payoff_row = HBoxContainer.new()
	_payoff_row.name = "PuPayoffRow"
	_payoff_row.visible = false
	_payoff_row.add_theme_constant_override("separation", 6)
	_market_group.add_child(_payoff_row)

	_payoff_lbl = Label.new()
	_payoff_lbl.name = "PuPayoffLabel"
	_payoff_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_payoff_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_payoff_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	_payoff_row.add_child(_payoff_lbl)

	_payoff_dismiss_btn = Button.new()
	_payoff_dismiss_btn.name = "PuPayoffDismissBtn"
	_payoff_dismiss_btn.text = "DISMISS"
	_payoff_dismiss_btn.pressed.connect(func() -> void:
		if not _active_payoff_card_id.is_empty():
			payoff_ack_requested.emit(_active_payoff_card_id)
		_active_payoff_card_id = ""
		if _payoff_row != null:
			_payoff_row.visible = false
	)
	_payoff_row.add_child(_payoff_dismiss_btn)

	_story_arc_lbl = Label.new()
	_story_arc_lbl.name = "PuStoryArcLabel"
	_story_arc_lbl.text = "FACTION STORY ARCS · 3 Career Arcs Available"
	_story_arc_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_story_arc_lbl.add_theme_color_override("font_color", Color("ffd166"))
	_market_group.add_child(_story_arc_lbl)

	_story_arcs_toggle_btn = Button.new()
	_story_arcs_toggle_btn.name = "PuStoryArcsToggleBtn"
	_story_arcs_toggle_btn.text = "FACTION STORY ARCS (0 arcs) [+]"
	_story_arcs_toggle_btn.toggle_mode = true
	_story_arcs_toggle_btn.button_pressed = false
	_story_arcs_toggle_btn.add_theme_color_override("font_color", Color("ffd166"))
	_story_arcs_toggle_btn.pressed.connect(func() -> void:
		if _story_arcs_box != null:
			var open := not _story_arcs_box.visible
			_story_arcs_box.visible = open
			_story_arcs_toggle_btn.button_pressed = open
			_sync_story_arcs_toggle_label(_story_arc_cards_grid.get_child_count() if _story_arc_cards_grid != null else 0, open)
	)
	_market_group.add_child(_story_arcs_toggle_btn)

	_story_arcs_box = VBoxContainer.new()
	_story_arcs_box.name = "PuStoryArcsBox"
	_story_arcs_box.visible = false
	_story_arcs_box.add_theme_constant_override("separation", 6)
	_market_group.add_child(_story_arcs_box)

	_story_arcs_readout_lbl = Label.new()
	_story_arcs_readout_lbl.name = "PuStoryArcsReadoutLabel"
	_story_arcs_readout_lbl.text = "Sign in to view multi-chapter faction story arcs, choices & payouts."
	_story_arcs_readout_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_story_arcs_readout_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_story_arcs_readout_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	_story_arcs_box.add_child(_story_arcs_readout_lbl)

	_story_arc_cards_grid = VBoxContainer.new()
	_story_arc_cards_grid.name = "PuStoryArcCardsGrid"
	_story_arc_cards_grid.add_theme_constant_override("separation", 6)
	_story_arcs_box.add_child(_story_arc_cards_grid)

	var ch_row := HFlowContainer.new()
	ch_row.name = "PuCharterRow"
	ch_row.add_theme_constant_override("h_separation", 6)
	ch_row.add_theme_constant_override("v_separation", 4)
	_market_group.add_child(ch_row)

	_charter_mode_opt = OptionButton.new()
	_charter_mode_opt.name = "CharterModeSelect"
	_charter_mode_opt.custom_minimum_size = Vector2(210, 32)
	_charter_mode_opt.clip_text = true
	_charter_mode_opt.add_item("HANGAR SHUTTLE (Auto-Haul Locker)")
	_charter_mode_opt.add_item("SPOT TRADE (Auto-Buy/Sell Route)")
	_charter_mode_opt.add_item("BELT MINING (Auto-Mine -> Hangar)")
	ch_row.add_child(_charter_mode_opt)

	_charter_dest_opt = OptionButton.new()
	_charter_dest_opt.name = "CharterDestSelect"
	_charter_dest_opt.custom_minimum_size = Vector2(160, 32)
	_charter_dest_opt.clip_text = true
	_charter_dest_opt.add_item("Dest: Orbital Selection", 0)
	_charter_dest_opt.set_item_metadata(0, "")
	for st_pair in [
		["Ceres High Depot", "ceres_high_depot"],
		["Ceres Low Depot", "ceres_low_depot"],
		["Tycho Station", "tycho_station"],
		["Hygiea Shipyard", "hygiea_shipyard"],
		["Titan Orbital", "titan_orbital"],
		["Enceladus Plume", "enceladus_plume"],
		["Ganymede Station", "ganymede_station"],
	]:
		var idx_cd := _charter_dest_opt.item_count
		_charter_dest_opt.add_item(str(st_pair[0]), idx_cd)
		_charter_dest_opt.set_item_metadata(idx_cd, str(st_pair[1]))
	ch_row.add_child(_charter_dest_opt)

	_charter_comm_opt = OptionButton.new()
	_charter_comm_opt.name = "CharterCommSelect"
	_charter_comm_opt.custom_minimum_size = Vector2(140, 32)
	_charter_comm_opt.clip_text = true
	for cm_pair in [
		["Water Ice", "water_ice_kg"],
		["Refined Ore", "refined_ore_kg"],
		["Volatiles", "volatiles_kg"],
		["Propellant", "main_fuel_kg"],
		["RCS Fuel", "rcs_fuel_kg"],
		["Oxygen", "o2_kg"],
		["Potable Water", "potable_water_kg"],
		["Repair Units", "repair_units"],
		["Drive Spares", "machine_parts_kg"],
		["Filtration Spares", "filtration_spares_kg"],
	]:
		var idx_cc := _charter_comm_opt.item_count
		_charter_comm_opt.add_item(str(cm_pair[0]), idx_cc)
		_charter_comm_opt.set_item_metadata(idx_cc, str(cm_pair[1]))
	ch_row.add_child(_charter_comm_opt)

	var charter_kg := SpinBox.new()
	charter_kg.name = "CharterAmountKg"
	charter_kg.max_value = 100000.0
	charter_kg.allow_greater = true
	charter_kg.suffix = "kg"
	charter_kg.tooltip_text = "Cargo per run. Zero uses the ship’s hold capacity."
	ch_row.add_child(charter_kg)

	var charter_runs := SpinBox.new()
	charter_runs.name = "CharterRuns"
	charter_runs.min_value = 1
	charter_runs.max_value = 20
	charter_runs.value = 5
	charter_runs.suffix = "runs"
	ch_row.add_child(charter_runs)

	_charter_start_btn = Button.new()
	_charter_start_btn.name = "CharterStartBtn"
	_charter_start_btn.text = "START CHARTER"
	_charter_start_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_charter_start_btn.pressed.connect(func() -> void:
		var m_str := "HANGAR_SHUTTLE"
		if _charter_mode_opt.selected == 1:
			m_str = "SPOT_TRADE"
		elif _charter_mode_opt.selected == 2:
			m_str = "BELT_MINING"
		var cid_use := "water_ice_kg"
		if _charter_comm_opt != null and _charter_comm_opt.selected >= 0:
			cid_use = str(_charter_comm_opt.get_item_metadata(_charter_comm_opt.selected))
		var dst_pick := ""
		if _charter_dest_opt != null and _charter_dest_opt.selected >= 0:
			dst_pick = str(_charter_dest_opt.get_item_metadata(_charter_dest_opt.selected))
		var dst_use := dst_pick if not dst_pick.is_empty() else (_dest_station_id if not _dest_station_id.is_empty() else "ceres_high_depot")
		var request := {
			"action": "start",
			"mode": m_str,
			"dest_station_id": dst_use,
			"commodity_id": cid_use,
			"max_runs": int(charter_runs.value),
		}
		if charter_kg.value > 0.0:
			request["amount_kg"] = charter_kg.value
		charter_action_requested.emit(request)
	)
	ch_row.add_child(_charter_start_btn)

	_charter_stop_btn = Button.new()
	_charter_stop_btn.name = "CharterStopBtn"
	_charter_stop_btn.text = "STOP CHARTER"
	_charter_stop_btn.add_theme_color_override("font_color", Color("ff8066"))
	_charter_stop_btn.disabled = true
	_charter_stop_btn.pressed.connect(func() -> void:
		charter_action_requested.emit({"action": "cancel"})
	)
	ch_row.add_child(_charter_stop_btn)

	_comms_deck_box = PanelContainer.new()
	_comms_deck_box.name = "PuCommsDeckBox"
	var cd_sb := StyleBoxFlat.new()
	cd_sb.bg_color = Color(0.025, 0.06, 0.11, 0.95)
	cd_sb.border_color = Color(0.45, 0.85, 0.88, 0.72)
	cd_sb.set_border_width_all(1)
	cd_sb.border_width_left = 4
	cd_sb.set_content_margin_all(8)
	_comms_deck_box.add_theme_stylebox_override("panel", cd_sb)
	_market_group.add_child(_comms_deck_box)

	var cd_v := VBoxContainer.new()
	cd_v.add_theme_constant_override("separation", 5)
	_comms_deck_box.add_child(cd_v)

	_comms_deck_title_lbl = Label.new()
	_comms_deck_title_lbl.name = "PuCommsDeckTitle"
	_comms_deck_title_lbl.text = "COMMS & ENCOUNTERS · Guard channel open"
	_comms_deck_title_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_comms_deck_title_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_comms_deck_title_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	cd_v.add_child(_comms_deck_title_lbl)

	_comms_deck_hail_lbl = Label.new()
	_comms_deck_hail_lbl.name = "PuCommsDeckHailLabel"
	_comms_deck_hail_lbl.text = "No active hail or encounter pending."
	_comms_deck_hail_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_comms_deck_hail_lbl.add_theme_color_override("font_color", Color("eef4ff"))
	cd_v.add_child(_comms_deck_hail_lbl)

	_comms_choice_row = HFlowContainer.new()
	_comms_choice_row.name = "PuCommsChoicesRow"
	_comms_choice_row.add_theme_constant_override("h_separation", 6)
	_comms_choice_row.add_theme_constant_override("v_separation", 6)
	cd_v.add_child(_comms_choice_row)
	_comms_choice_btns.clear()
	for ci in range(6):
		var c_idx := ci
		var cb := Button.new()
		cb.name = "PuHailChoiceBtn_%d" % ci
		cb.visible = false
		cb.alignment = HORIZONTAL_ALIGNMENT_LEFT
		cb.add_theme_color_override("font_color", Color("62f5a8"))
		cb.pressed.connect(func() -> void:
			if not _comms_active_hail_id.is_empty() and c_idx >= 0 and c_idx < _comms_active_choice_ids.size():
				hail_reply_requested.emit(_comms_active_hail_id, _comms_active_choice_ids[c_idx])
		)
		_comms_choice_row.add_child(cb)
		_comms_choice_btns.push_back(cb)

	_comms_decode_btn = Button.new()
	_comms_decode_btn.name = "PuBlackBoxDecodeBtn"
	_comms_decode_btn.text = "DECODE BLACK BOX"
	_comms_decode_btn.visible = false
	_comms_decode_btn.add_theme_color_override("font_color", Color("ffd166"))
	_comms_decode_btn.pressed.connect(func() -> void:
		if not _comms_decode_box_id.is_empty():
			black_box_decode_requested.emit(_comms_decode_box_id)
	)
	cd_v.add_child(_comms_decode_btn)

	_comms_history_lbl = Label.new()
	_comms_history_lbl.name = "PuCommsHistoryLabel"
	_comms_history_lbl.text = "Recent log: channel quiet."
	_comms_history_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_comms_history_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	cd_v.add_child(_comms_history_lbl)

	var ev_box := VBoxContainer.new()
	ev_box.add_theme_constant_override("separation", 4)
	_market_group.add_child(ev_box)

	_ambient_events_lbl = Label.new()
	_ambient_events_lbl.name = "AmbientEventsLabel"
	_ambient_events_lbl.text = "SOL EVENTS · ACTIVE · Waiting for next dispatch"
	_ambient_events_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_ambient_events_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	ev_box.add_child(_ambient_events_lbl)

	var ev_row := HFlowContainer.new()
	ev_row.add_theme_constant_override("h_separation", 6)
	ev_row.add_theme_constant_override("v_separation", 4)
	ev_box.add_child(ev_row)

	_ambient_toggle_btn = Button.new()
	_ambient_toggle_btn.name = "ToggleAmbientEventsBtn"
	_ambient_toggle_btn.text = "PAUSE EVENTS"
	_ambient_toggle_btn.add_theme_color_override("font_color", Color("ffb275"))
	_ambient_toggle_btn.pressed.connect(func() -> void:
		ambient_events_action_requested.emit({"enabled": not _ambient_enabled})
	)
	ev_row.add_child(_ambient_toggle_btn)

	_ambient_cadence_opt = OptionButton.new()
	_ambient_cadence_opt.name = "AmbientCadenceSelect"
	_ambient_cadence_opt.add_item("Cadence: 5m", 300)
	_ambient_cadence_opt.add_item("Cadence: 15m", 900)
	_ambient_cadence_opt.add_item("Cadence: 30m", 1800)
	_ambient_cadence_opt.add_item("Cadence: 60m", 3600)
	_ambient_cadence_opt.add_item("Cadence: 2h", 7200)
	_ambient_cadence_opt.select(1)
	_ambient_cadence_opt.item_selected.connect(func(idx: int) -> void:
		ambient_events_action_requested.emit({"cadence_s": float(_ambient_cadence_opt.get_item_id(idx))})
	)
	ev_row.add_child(_ambient_cadence_opt)

	_ambient_events_trigger_btn = Button.new()
	_ambient_events_trigger_btn.name = "TriggerAmbientEventBtn"
	_ambient_events_trigger_btn.text = "TRIGGER EVENT"
	_ambient_events_trigger_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_ambient_events_trigger_btn.pressed.connect(func() -> void:
		ambient_events_action_requested.emit({"trigger_now": true})
	)
	ev_row.add_child(_ambient_events_trigger_btn)

	var cr_box := VBoxContainer.new()
	cr_box.add_theme_constant_override("separation", 4)
	_market_group.add_child(cr_box)

	_sector_crisis_lbl = Label.new()
	_sector_crisis_lbl.name = "SectorCrisisLabel"
	_sector_crisis_lbl.text = "SOL CRISES · 0 ACTIVE · Monitoring regional goals"
	_sector_crisis_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_sector_crisis_lbl.add_theme_color_override("font_color", Color("ffb275"))
	cr_box.add_child(_sector_crisis_lbl)

	var cr_row := HFlowContainer.new()
	cr_row.add_theme_constant_override("h_separation", 6)
	cr_row.add_theme_constant_override("v_separation", 4)
	cr_box.add_child(cr_row)

	_rescue_fly_btn = Button.new()
	_rescue_fly_btn.text = "FLY TO RESCUE"
	_rescue_fly_btn.hide()
	_rescue_fly_btn.pressed.connect(func() -> void:
		if not _rescue_target_id.is_empty():
			rendezvous_requested.emit(_rescue_target_id, true)
	)
	cr_row.add_child(_rescue_fly_btn)

	_crisis_kind_opt = OptionButton.new()
	_crisis_kind_opt.name = "CrisisKindSelect"
	for ck_pair in [
		["Crisis: Auto", ""],
		["Station Shortage", "STATION_SHORTAGE_CRISIS"],
		["Belt Mineral Rush", "BELT_MINERAL_RUSH"],
		["Rescue Expedition", "SOL_RESCUE_EXPEDITION"],
		["Pirate Blockade", "PIRATE_BLOCKADE"],
	]:
		var idx_ck := _crisis_kind_opt.item_count
		_crisis_kind_opt.add_item(str(ck_pair[0]), idx_ck)
		_crisis_kind_opt.set_item_metadata(idx_ck, str(ck_pair[1]))
	cr_row.add_child(_crisis_kind_opt)

	_sector_crisis_trigger_btn = Button.new()
	_sector_crisis_trigger_btn.name = "TriggerCrisisBtn"
	_sector_crisis_trigger_btn.text = "LAUNCH EVENT"
	_sector_crisis_trigger_btn.add_theme_color_override("font_color", Color("ffd166"))
	_sector_crisis_trigger_btn.pressed.connect(func() -> void:
		var ck := ""
		if _crisis_kind_opt != null and _crisis_kind_opt.selected >= 0:
			ck = str(_crisis_kind_opt.get_item_metadata(_crisis_kind_opt.selected))
		crisis_trigger_requested.emit(ck)
	)
	cr_row.add_child(_sector_crisis_trigger_btn)

	_sol_arbitrage_lbl = Label.new()
	_sol_arbitrage_lbl.name = "SolArbitrageLabel"
	_sol_arbitrage_lbl.text = "PROFITABLE TRADE ROUTES · Syncing station prices..."
	_sol_arbitrage_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_sol_arbitrage_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_market_group.add_child(_sol_arbitrage_lbl)

	_cargo_lbl = Label.new()
	_cargo_lbl.text = "FREIGHT JOBS — CARGO PROVIDED ($0 COST) · Wallet: -- Cr · Hold: 0 / 2000 kg"
	_cargo_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_cargo_lbl.add_theme_color_override("font_color", Color("d6ecff"))
	_market_group.add_child(_cargo_lbl)

	_pax_lbl = Label.new()
	_pax_lbl.name = "PuPassengerSummaryLabel"
	_pax_lbl.text = "PASSENGERS · 0/4 Berths · Idle"
	_pax_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_pax_lbl.add_theme_color_override("font_color", Color("9ff5c8"))
	_market_group.add_child(_pax_lbl)

	_passenger_watch = VBoxContainer.new()
	_passenger_watch.name = "PuPassengerWatch"
	_passenger_watch.hide()
	_market_group.add_child(_passenger_watch)
	_passenger_watch_text = Label.new()
	_passenger_watch_text.name = "PuPassengerWatchText"
	_passenger_watch_text.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_passenger_watch_text.add_theme_color_override("font_color", Color("d6ecff"))
	_passenger_watch.add_child(_passenger_watch_text)
	var watch_actions := HFlowContainer.new()
	_passenger_watch.add_child(watch_actions)
	for item in [
		["watch_open", "START WATCH BRIEF"],
		["watch_serve_meal", "SERVE THE MEAL"],
		["watch_keep_stores", "KEEP STORES"],
		["watch_book_refuel", "BOOK REFUEL"],
		["watch_book_provisions", "BOOK PROVISIONS"],
		["watch_book_inspection", "BOOK INSPECTION"],
		["watch_fulfill_booking", "CONFIRM SERVICE"],
		["watch_cancel_booking", "CANCEL BOOKING"],
		["watch_set_practice", "EASE DRIVE WEAR"],
		["watch_rest_crew", "REST CREW"],
		["watch_set_quiet_mode", "QUIET MODE: OFF"],
		["watch_dismiss", "DISMISS BRIEF"],
	]:
		var action: String = item[0]
		var button := Button.new()
		button.name = action
		button.text = item[1]
		button.custom_minimum_size.y = 44
		button.pressed.connect(func() -> void:
			match action:
				"watch_book_refuel":
					passenger_action_requested.emit({"action": "watch_book_service", "manifest_id": _watch_manifest, "service_kind": "refuel_main"})
				"watch_book_provisions":
					passenger_action_requested.emit({"action": "watch_book_service", "manifest_id": _watch_manifest, "service_kind": "resupply_provisions"})
				"watch_book_inspection":
					passenger_action_requested.emit({"action": "watch_book_service", "manifest_id": _watch_manifest, "service_kind": "dockyard_inspection"})
				"watch_fulfill_booking":
					if not _watch_ready_booking_id.is_empty():
						passenger_action_requested.emit({"action": "watch_fulfill_booking", "manifest_id": _watch_manifest, "booking_id": _watch_ready_booking_id})
				"watch_cancel_booking":
					if not _watch_cancel_booking_id.is_empty():
						passenger_action_requested.emit({"action": "watch_cancel_booking", "manifest_id": _watch_manifest, "booking_id": _watch_cancel_booking_id})
				"watch_set_practice":
					passenger_action_requested.emit({"action": "watch_set_practice", "manifest_id": _watch_manifest, "practice": _watch_next_practice})
				"watch_rest_crew":
					passenger_action_requested.emit({"action": "watch_rest_crew", "manifest_id": _watch_manifest, "crew_id": _watch_rest_crew_id})
				"watch_set_quiet_mode":
					passenger_action_requested.emit({"action": "watch_set_quiet_mode", "manifest_id": _watch_manifest, "quiet_mode": not _watch_quiet_mode})
				_:
					passenger_action_requested.emit({"action": action, "manifest_id": _watch_manifest})
		)
		watch_actions.add_child(button)
		_watch_buttons[action] = button

	_pax_ops_row = HFlowContainer.new()
	_pax_ops_row.name = "PuPassengerOpsRow"
	_pax_ops_row.add_theme_constant_override("h_separation", 6)
	_pax_ops_row.add_theme_constant_override("v_separation", 4)
	_pax_manifest_opt = OptionButton.new()
	_pax_manifest_opt.name = "PuPassengerManifestSelect"
	_pax_manifest_opt.custom_minimum_size = Vector2(220, 32)
	_pax_manifest_opt.clip_text = true
	_pax_manifest_opt.item_selected.connect(func(_idx: int) -> void: _sync_pax_action_buttons())
	_pax_ops_row.add_child(_pax_manifest_opt)
	_pax_primary_btn = Button.new()
	_pax_primary_btn.name = "PuPassengerPrimaryBtn"
	_pax_primary_btn.text = "ACCEPT PAX"
	_pax_primary_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_pax_primary_btn.disabled = true
	_pax_primary_btn.pressed.connect(func() -> void:
		var idx := _pax_manifest_opt.selected if _pax_manifest_opt != null else -1
		if idx >= 0 and idx < _pax_items.size():
			var it: Dictionary = _pax_items[idx]
			var act_p := str(it.get("primary_action", ""))
			if not act_p.is_empty():
				passenger_action_requested.emit({
					"action": act_p,
					"manifest_id": str(it.get("manifest_id", "")),
					"expected_revision": int(it.get("revision", 1)),
				})
	)
	_pax_ops_row.add_child(_pax_primary_btn)
	_pax_divert_btn = Button.new()
	_pax_divert_btn.name = "PuPassengerDivertBtn"
	_pax_divert_btn.text = "DIVERT HERE"
	_pax_divert_btn.visible = false
	_pax_divert_btn.pressed.connect(func() -> void:
		var idx := _pax_manifest_opt.selected if _pax_manifest_opt != null else -1
		if idx >= 0 and idx < _pax_items.size():
			var it: Dictionary = _pax_items[idx]
			passenger_action_requested.emit({
				"action": "divert",
				"manifest_id": str(it.get("manifest_id", "")),
				"expected_revision": int(it.get("revision", 1)),
			})
	)
	_pax_ops_row.add_child(_pax_divert_btn)
	_fleet_ops_lbl = Label.new()
	_fleet_ops_lbl.name = "PuFleetOpsSummaryLabel"
	_fleet_ops_lbl.text = "FLEET ROLES · Berth Medium · He-3 12.0 kg · Rad 0 mSv · Crew Ready"
	_fleet_ops_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_fleet_ops_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_market_group.add_child(_fleet_ops_lbl)

	_fleet_ops_row = HFlowContainer.new()
	_fleet_ops_row.name = "PuFleetOpsRow"
	_fleet_ops_row.add_theme_constant_override("h_separation", 6)
	_fleet_ops_row.add_theme_constant_override("v_separation", 4)
	_fleet_ops_opt = OptionButton.new()
	_fleet_ops_opt.name = "PuFleetOpsSelect"
	_fleet_ops_opt.custom_minimum_size = Vector2(210, 32)
	_fleet_ops_opt.clip_text = true
	_fleet_ops_opt.item_selected.connect(func(_idx: int) -> void: _sync_fleet_ops_buttons())
	_fleet_ops_row.add_child(_fleet_ops_opt)
	_fleet_ops_primary_btn = Button.new()
	_fleet_ops_primary_btn.name = "PuFleetOpsPrimaryBtn"
	_fleet_ops_primary_btn.text = "RUN ROLE OP"
	_fleet_ops_primary_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_fleet_ops_primary_btn.disabled = true
	_fleet_ops_primary_btn.pressed.connect(func() -> void:
		var idx := _fleet_ops_opt.selected if _fleet_ops_opt != null else -1
		if idx >= 0 and idx < _fleet_ops_items.size():
			var pay: Variant = _fleet_ops_items[idx].get("payload", {})
			if pay is Dictionary and not (pay as Dictionary).is_empty():
				fleet_ops_action_requested.emit(pay)
	)
	_fleet_ops_row.add_child(_fleet_ops_primary_btn)
	_fleet_ops_nav_btn = Button.new()
	_fleet_ops_nav_btn.name = "PuFleetOpsNavBtn"
	_fleet_ops_nav_btn.text = "FLY TO TARGET"
	_fleet_ops_nav_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_fleet_ops_nav_btn.disabled = true
	_fleet_ops_nav_btn.pressed.connect(func() -> void:
		var idx := _fleet_ops_opt.selected if _fleet_ops_opt != null else -1
		if idx >= 0 and idx < _fleet_ops_items.size():
			var nav_tid := str(_fleet_ops_items[idx].get("nav_target_id", ""))
			if not nav_tid.is_empty():
				rendezvous_requested.emit(nav_tid, true)
	)
	_fleet_ops_row.add_child(_fleet_ops_nav_btn)
	_refuel_he3_btn = Button.new()
	_refuel_he3_btn.name = "PuRefuelHe3Btn"
	_refuel_he3_btn.text = "REFUEL HE-3"
	_refuel_he3_btn.pressed.connect(func() -> void:
		fleet_ops_action_requested.emit({"action": "refuel_fusion_pellets", "amount_kg": 4.0})
	)
	_fleet_ops_row.add_child(_refuel_he3_btn)
	_tender_refuel_btn = Button.new()
	_tender_refuel_btn.name = "PuTenderRefuelBtn"
	_tender_refuel_btn.text = "TENDER REFUEL"
	_tender_refuel_btn.disabled = true
	_tender_refuel_btn.pressed.connect(func() -> void:
		var fo_d: Dictionary = _state.get("fleet_ops", {}) if _state.get("fleet_ops") is Dictionary else {}
		var ts_d: Dictionary = fo_d.get("tender_ready_station", {}) if fo_d.get("tender_ready_station") is Dictionary else {}
		fleet_ops_action_requested.emit({"action": "tender_service", "service": "refuel_main", "station_id": str(ts_d.get("station_id", "")), "amount_kg": 250.0})
	)
	_fleet_ops_row.add_child(_tender_refuel_btn)
	_tender_offload_btn = Button.new()
	_tender_offload_btn.name = "PuTenderOffloadBtn"
	_tender_offload_btn.text = "TENDER OFFLOAD"
	_tender_offload_btn.disabled = true
	_tender_offload_btn.pressed.connect(func() -> void:
		var fo_d: Dictionary = _state.get("fleet_ops", {}) if _state.get("fleet_ops") is Dictionary else {}
		var ts_d: Dictionary = fo_d.get("tender_ready_station", {}) if fo_d.get("tender_ready_station") is Dictionary else {}
		fleet_ops_action_requested.emit({"action": "tender_service", "service": "offload_cargo", "station_id": str(ts_d.get("station_id", ""))})
	)
	_fleet_ops_row.add_child(_tender_offload_btn)
	_rad_decon_btn = Button.new()
	_rad_decon_btn.name = "PuRadDeconBtn"
	_rad_decon_btn.text = "RAD TREATMENT"
	_rad_decon_btn.add_theme_color_override("font_color", Color("ffb84d"))
	_rad_decon_btn.disabled = true
	_rad_decon_btn.pressed.connect(func() -> void:
		fleet_ops_action_requested.emit({"action": "decontaminate_crew"})
	)
	_fleet_ops_row.add_child(_rad_decon_btn)
	_market_group.add_child(_fleet_ops_row)
	_pax_cancel_btn = Button.new()
	_pax_cancel_btn.name = "PuPassengerCancelBtn"
	_pax_cancel_btn.text = "CANCEL PAX"
	_pax_cancel_btn.visible = false
	_pax_cancel_btn.pressed.connect(func() -> void:
		var idx := _pax_manifest_opt.selected if _pax_manifest_opt != null else -1
		if idx >= 0 and idx < _pax_items.size():
			var it: Dictionary = _pax_items[idx]
			passenger_action_requested.emit({
				"action": "cancel",
				"manifest_id": str(it.get("manifest_id", "")),
				"expected_revision": int(it.get("revision", 1)),
			})
	)
	_pax_ops_row.add_child(_pax_cancel_btn)
	_market_group.add_child(_pax_ops_row)

	_cargo_progress_wrap = VBoxContainer.new()
	_cargo_progress_wrap.name = "PuCargoTransferWrap"
	_cargo_progress_wrap.visible = false
	_cargo_progress_wrap.add_theme_constant_override("separation", 2)
	_market_group.add_child(_cargo_progress_wrap)

	_cargo_progress_lbl = Label.new()
	_cargo_progress_lbl.name = "PuCargoTransferLabel"
	_cargo_progress_lbl.text = "Transferring cargo..."
	_cargo_progress_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_cargo_progress_lbl.add_theme_font_override("font", ExpanseTheme.mono_font())
	_cargo_progress_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_cargo_progress_wrap.add_child(_cargo_progress_lbl)

	_cargo_progress_bar = ProgressBar.new()
	_cargo_progress_bar.name = "PuCargoTransferBar"
	_cargo_progress_bar.min_value = 0.0
	_cargo_progress_bar.max_value = 100.0
	_cargo_progress_bar.value = 0.0
	_cargo_progress_bar.show_percentage = false
	_cargo_progress_bar.custom_minimum_size = Vector2(0, 10)
	_cargo_progress_wrap.add_child(_cargo_progress_bar)

	_logistics_lbl = Label.new()
	_logistics_lbl.text = "SOL TRAFFIC: syncing..."
	_logistics_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_logistics_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	_secondary_detail_box.add_child(_logistics_lbl)

	var scope_row := HFlowContainer.new()
	scope_row.name = "PuContractScopeBar"
	scope_row.add_theme_constant_override("h_separation", 6)
	scope_row.add_theme_constant_override("v_separation", 4)
	_market_group.add_child(scope_row)

	_ctr_scope_local_btn = Button.new()
	_ctr_scope_local_btn.name = "PuContractScopeLocalBtn"
	_ctr_scope_local_btn.text = "LOCAL JOBS"
	_ctr_scope_local_btn.toggle_mode = true
	_ctr_scope_local_btn.button_pressed = true
	_ctr_scope_local_btn.pressed.connect(func() -> void: set_contract_scope("local"))
	scope_row.add_child(_ctr_scope_local_btn)

	_ctr_scope_all_btn = Button.new()
	_ctr_scope_all_btn.name = "PuContractScopeAllBtn"
	_ctr_scope_all_btn.text = "ALL SOL"
	_ctr_scope_all_btn.toggle_mode = true
	_ctr_scope_all_btn.button_pressed = false
	_ctr_scope_all_btn.pressed.connect(func() -> void: set_contract_scope("all"))
	scope_row.add_child(_ctr_scope_all_btn)

	_freight_coaching = OptionButton.new()
	_freight_coaching.name = "PuFreightCoaching"
	_freight_coaching.add_item("Conservative coaching")
	_freight_coaching.add_item("Demanding coaching")
	_freight_coaching.add_item("Coaching off")
	_freight_coaching.select(0)
	_freight_coaching.item_selected.connect(func(_choice: int) -> void:
		_freight_coaching_manual = true
		_refresh_trade_controls()
	)
	scope_row.add_child(_freight_coaching)

	_ctr_scope_note_lbl = Label.new()
	_ctr_scope_note_lbl.text = "Showing local jobs"
	_ctr_scope_note_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	scope_row.add_child(_ctr_scope_note_lbl)

	_contract_opt = OptionButton.new()
	_contract_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_contract_opt.clip_text = true
	_contract_opt.custom_minimum_size = Vector2(180, 0)
	_contract_opt.item_selected.connect(func(_i: int) -> void: _refresh_trade_controls())
	_market_group.add_child(_contract_opt)

	var ctr_row := HFlowContainer.new()
	ctr_row.add_theme_constant_override("h_separation", 6)
	ctr_row.add_theme_constant_override("v_separation", 6)
	_market_group.add_child(ctr_row)

	_accept_ctr_btn = Button.new()
	_accept_ctr_btn.text = "ACCEPT CTR"
	_accept_ctr_btn.pressed.connect(func() -> void:
		var cid := selected_contract_id()
		if not cid.is_empty():
			contract_accept_requested.emit(cid)
	)
	ctr_row.add_child(_accept_ctr_btn)

	_load_ctr_btn = Button.new()
	_load_ctr_btn.text = "LOAD CARGO"
	_load_ctr_btn.pressed.connect(func() -> void:
		var cid := selected_contract_id()
		if not cid.is_empty():
			trade_action_requested.emit("load_contract", {"contract_id": cid})
	)
	ctr_row.add_child(_load_ctr_btn)

	_deliver_ctr_btn = Button.new()
	_deliver_ctr_btn.text = "DELIVER"
	_deliver_ctr_btn.pressed.connect(func() -> void:
		var cid := selected_contract_id()
		if not cid.is_empty():
			trade_action_requested.emit("deliver_contract", {"contract_id": cid})
	)
	ctr_row.add_child(_deliver_ctr_btn)

	_plot_ctr_route_btn = Button.new()
	_plot_ctr_route_btn.text = "SET ROUTE"
	_plot_ctr_route_btn.tooltip_text = "Copy contract pickup or delivery station & berth into Strategic Transfer Planner"
	_plot_ctr_route_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_plot_ctr_route_btn.pressed.connect(_apply_selected_contract_route)
	ctr_row.add_child(_plot_ctr_route_btn)

	_cancel_ctr_btn = Button.new()
	_cancel_ctr_btn.text = "CANCEL CTR"
	_cancel_ctr_btn.pressed.connect(func() -> void:
		var cid := selected_contract_id()
		if not cid.is_empty():
			contract_cancel_requested.emit(cid)
	)
	ctr_row.add_child(_cancel_ctr_btn)

	# LS-01 Unified 6-Part Freight Contract Card
	_contract_card_panel = PanelContainer.new()
	var cc_sb := StyleBoxFlat.new()
	cc_sb.bg_color = Color(0.024, 0.048, 0.088, 0.94)
	cc_sb.border_color = Color(0.32, 0.72, 0.88, 0.75)
	cc_sb.set_border_width_all(1)
	cc_sb.set_content_margin_all(8)
	_contract_card_panel.add_theme_stylebox_override("panel", cc_sb)
	_market_group.add_child(_contract_card_panel)

	var cc_v := VBoxContainer.new()
	cc_v.add_theme_constant_override("separation", 3)
	_contract_card_panel.add_child(cc_v)
	for _ri in range(6):
		var rl := Label.new()
		rl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		rl.add_theme_color_override("font_color", Color("eef4ff"))
		cc_v.add_child(rl)
		_contract_card_rows.push_back(rl)
	_contract_card_rows[0].text = "1. CARGO & QTY: No freight contract selected."

	_contract_pay_detail_lbl = Label.new()
	_contract_pay_detail_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_contract_pay_detail_lbl.add_theme_color_override("font_color", Color("9ab6d1"))
	_contract_pay_detail_lbl.visible = false
	cc_v.add_child(_contract_pay_detail_lbl)

	_contract_return_row = HBoxContainer.new()
	_contract_return_row.add_theme_constant_override("separation", 6)
	_contract_return_row.visible = false
	cc_v.add_child(_contract_return_row)

	_contract_return_lbl = Label.new()
	_contract_return_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_contract_return_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_contract_return_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	_contract_return_row.add_child(_contract_return_lbl)

	_select_return_btn = Button.new()
	_select_return_btn.text = "SELECT RETURN LOAD"
	_select_return_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_select_return_btn.pressed.connect(func() -> void:
		if not _return_load_cid.is_empty():
			select_contract(_return_load_cid)
			set_feedback("Selected matching return load: %s" % _return_load_cid, false)
	)
	_contract_return_row.add_child(_select_return_btn)

	# LS-02 Recurring Standing Contracts Row
	var std_row := HBoxContainer.new()
	std_row.add_theme_constant_override("separation", 6)
	_market_group.add_child(std_row)

	_standing_opt = OptionButton.new()
	_standing_opt.clip_text = true
	_standing_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_standing_opt.custom_minimum_size = Vector2(180, 0)
	_standing_opt.item_selected.connect(func(_i: int) -> void: _refresh_trade_controls())
	std_row.add_child(_standing_opt)

	_enroll_standing_btn = Button.new()
	_enroll_standing_btn.text = "ENROLL STANDING"
	_enroll_standing_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_enroll_standing_btn.disabled = true
	_enroll_standing_btn.pressed.connect(func() -> void:
		var sid := selected_standing_series_id()
		if not sid.is_empty():
			standing_enroll_requested.emit(sid)
	)
	std_row.add_child(_enroll_standing_btn)

	# PU-22/23 Escrowed Pirate Bounty Board
	var bty_row := HFlowContainer.new()
	bty_row.add_theme_constant_override("h_separation", 6)
	bty_row.add_theme_constant_override("v_separation", 6)
	_market_group.add_child(bty_row)

	_bounty_opt = OptionButton.new()
	_bounty_opt.name = "PirateBountyOpt"
	_bounty_opt.clip_text = true
	_bounty_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_bounty_opt.custom_minimum_size = Vector2(180, 0)
	_bounty_opt.item_selected.connect(func(_i: int) -> void: _refresh_trade_controls())
	bty_row.add_child(_bounty_opt)

	_accept_bounty_btn = Button.new()
	_accept_bounty_btn.name = "AcceptBountyBtn"
	_accept_bounty_btn.text = "ACCEPT BOUNTY"
	_accept_bounty_btn.add_theme_color_override("font_color", Color("ffb84d"))
	_accept_bounty_btn.disabled = true
	_accept_bounty_btn.pressed.connect(func() -> void:
		var bid := selected_bounty_id()
		if not bid.is_empty():
			bounty_accept_requested.emit(bid)
	)
	bty_row.add_child(_accept_bounty_btn)

	_cancel_bounty_btn = Button.new()
	_cancel_bounty_btn.name = "CancelBountyBtn"
	_cancel_bounty_btn.text = "CANCEL BTY"
	_cancel_bounty_btn.disabled = true
	_cancel_bounty_btn.pressed.connect(func() -> void:
		var bid := selected_bounty_id()
		if not bid.is_empty():
			bounty_cancel_requested.emit(bid)
	)
	bty_row.add_child(_cancel_bounty_btn)

	_spot_toggle_btn = Button.new()
	_spot_toggle_btn.name = "PuSpotTradeToggleBtn"
	_spot_toggle_btn.text = "SPOT MARKET — Buy & Sell With Your Credits [+]"
	_spot_toggle_btn.toggle_mode = true
	_spot_toggle_btn.button_pressed = false
	_spot_toggle_btn.add_theme_color_override("font_color", Color("ffb84d"))
	_market_group.add_child(_spot_toggle_btn)

	_spot_trade_box = VBoxContainer.new()
	_spot_trade_box.name = "PuSpotTradeBox"
	_spot_trade_box.visible = false
	_spot_trade_box.add_theme_constant_override("separation", 4)
	_market_group.add_child(_spot_trade_box)
	_spot_toggle_btn.pressed.connect(func() -> void:
		var open := not _spot_trade_box.visible
		_spot_trade_box.visible = open
		_spot_toggle_btn.button_pressed = open
		_spot_toggle_btn.text = "SPOT MARKET — Buy & Sell With Your Credits [%s]" % ("-" if open else "+")
	)

	var spot_hint := Label.new()
	spot_hint.text = "Buy and sell commodities using your own credits (separate from free freight jobs)."
	spot_hint.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	spot_hint.add_theme_color_override("font_color", Color("9ab6d1"))
	_spot_trade_box.add_child(spot_hint)

	var mkt_row := HFlowContainer.new()
	mkt_row.add_theme_constant_override("h_separation", 6)
	mkt_row.add_theme_constant_override("v_separation", 6)
	_spot_trade_box.add_child(mkt_row)

	_comm_opt = OptionButton.new()
	_comm_opt.clip_text = true
	_comm_opt.custom_minimum_size = Vector2(150, 0)
	for cm_id in _comm_ids:
		_comm_opt.add_item(_humanize_token(cm_id))
	_comm_opt.item_selected.connect(func(_i: int) -> void: _refresh_trade_controls())
	mkt_row.add_child(_comm_opt)

	_spot_qty_edit = LineEdit.new()
	_spot_qty_edit.name = "PuSpotQtyInput"
	_spot_qty_edit.text = "50"
	_spot_qty_edit.placeholder_text = "kg"
	_spot_qty_edit.custom_minimum_size = Vector2(72, 32)
	_spot_qty_edit.text_changed.connect(func(_t: String) -> void:
		var kg_s := _selected_spot_qty_kg()
		if _buy_spot_btn != null:
			_buy_spot_btn.text = "BUY %.0f kg" % kg_s
		if _sell_spot_btn != null:
			_sell_spot_btn.text = "SELL %.0f kg" % kg_s
	)
	mkt_row.add_child(_spot_qty_edit)

	_buy_spot_btn = Button.new()
	_buy_spot_btn.text = "BUY 50 kg"
	_buy_spot_btn.pressed.connect(func() -> void:
		trade_action_requested.emit("buy", {"commodity_id": selected_commodity_id(), "amount_kg": _selected_spot_qty_kg()})
	)
	mkt_row.add_child(_buy_spot_btn)

	_sell_spot_btn = Button.new()
	_sell_spot_btn.text = "SELL 50 kg"
	_sell_spot_btn.pressed.connect(func() -> void:
		trade_action_requested.emit("sell", {"commodity_id": selected_commodity_id(), "amount_kg": _selected_spot_qty_kg()})
	)
	mkt_row.add_child(_sell_spot_btn)

	_stop_xfer_btn = Button.new()
	_stop_xfer_btn.text = "STOP XFER"
	_stop_xfer_btn.pressed.connect(func() -> void:
		trade_action_requested.emit("cancel_transfer", {})
	)
	mkt_row.add_child(_stop_xfer_btn)

	_market_detail_lbl = Label.new()
	_market_detail_lbl.text = "SPOT MARKET (MERCHANT SPECULATION — YOUR CAPITAL): Select or dock at a station for grades & price drivers."
	_market_detail_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_market_detail_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	_spot_trade_box.add_child(_market_detail_lbl)

	# Standing orders & Helm seat authority strip
	var so_row := HFlowContainer.new()
	so_row.name = "PuStandingOrdersRow"
	so_row.add_theme_constant_override("h_separation", 6)
	so_row.add_theme_constant_override("v_separation", 6)
	right_v.add_child(so_row)
	_advanced_nodes.push_back(so_row)
	_advanced_nodes.push_back(_logistics_lbl)
	_advanced_nodes.push_back(_wallet_transfer_row)
	_advanced_nodes.push_back(_receipts_lbl)
	set_ui_mode("simple")

	_offline_auto_btn = Button.new()
	_offline_auto_btn.text = "AUTO-DOCK: ON"
	_offline_auto_btn.pressed.connect(func() -> void:
		var cur_so: Dictionary = _state.get("standing_orders", {})
		var cur_on := bool(cur_so.get("auto_dock_authorized", true))
		standing_orders_changed.emit({"auto_dock_authorized": not cur_on})
	)
	so_row.add_child(_offline_auto_btn)

	_reserve_btn = Button.new()
	_reserve_btn.text = "FUEL RESERVE: 30 kg"
	_reserve_btn.pressed.connect(func() -> void:
		var cur_so: Dictionary = _state.get("standing_orders", {})
		var cur_val := float(cur_so.get("min_fuel_reserve_kg", 30.0))
		var next_val := 30.0
		for rv in _reserve_choices:
			if rv > cur_val + 0.5:
				next_val = rv
				break
		if cur_val >= _reserve_choices[_reserve_choices.size() - 1] - 0.5:
			next_val = _reserve_choices[0]
		standing_orders_changed.emit({"min_fuel_reserve_kg": next_val})
	)
	so_row.add_child(_reserve_btn)

	_max_temp_btn = Button.new()
	_max_temp_btn.name = "PuStandingMaxTempBtn"
	_max_temp_btn.text = "MAX TEMP: 850 K"
	_max_temp_btn.pressed.connect(func() -> void:
		var cur_so: Dictionary = _state.get("standing_orders", {})
		var cur_t := float(cur_so.get("max_temp_k", 850.0))
		var next_t := _max_temp_choices[0]
		for tv in _max_temp_choices:
			if tv > cur_t + 1.0:
				next_t = tv
				break
		standing_orders_changed.emit({"max_temp_k": next_t})
	)
	so_row.add_child(_max_temp_btn)

	_helm_seat_btn = Button.new()
	_helm_seat_btn.text = "CLAIM HELM"
	_helm_seat_btn.pressed.connect(func() -> void:
		var seats: Dictionary = _state.get("seat_owners", {})
		var helm_owner := str(seats.get("helm", "") if seats.get("helm") != null else "")
		helm_seat_toggled.emit(not _owns_helm_seat(helm_owner))
	)
	so_row.add_child(_helm_seat_btn)

	_comms_lbl = Label.new()
	_comms_lbl.text = "COMMS RELAY (c): Idle"
	_comms_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_comms_lbl.add_theme_color_override("font_color", Color("8de4dd"))
	right_v.add_child(_comms_lbl)

	var comms_row := HBoxContainer.new()
	comms_row.add_theme_constant_override("separation", 6)
	right_v.add_child(comms_row)
	_hail_input = LineEdit.new()
	_hail_input.placeholder_text = "Light-delay hail message..."
	_hail_input.text = "STATUS HAIL"
	_hail_input.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	comms_row.add_child(_hail_input)
	_hail_btn = Button.new()
	_hail_btn.text = "HAIL TARGET"
	_hail_btn.add_theme_color_override("font_color", Color("8de4dd"))
	_hail_btn.pressed.connect(func() -> void:
		var msg_txt := _hail_input.text.strip_edges() if _hail_input != null else "STATUS HAIL"
		if msg_txt.is_empty():
			msg_txt = "STATUS HAIL"
		if not _dest_station_id.is_empty():
			comms_send_requested.emit(_dest_station_id, msg_txt)
	)
	comms_row.add_child(_hail_btn)

	_feedback_lbl = Label.new()
	_feedback_lbl.text = ""
	_feedback_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_feedback_lbl.add_theme_font_override("font", ExpanseTheme.mono_bold())
	_feedback_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	right_outer.add_child(_feedback_lbl)

	set_workspace_view_mode(_workspace_view_mode)
	apply_scale(ui_font_scale)
	_mobile_scroll = outer_scroll


func enable_mobile_decks() -> void:
	# Move the existing controls together with their state and signal connections.
	var stack := VBoxContainer.new()
	stack.mouse_filter = Control.MOUSE_FILTER_PASS
	add_child(stack)
	var map_page := VBoxContainer.new()
	map_page.size_flags_vertical = Control.SIZE_EXPAND_FILL
	stack.add_child(map_page)
	_mobile_decks["ORBITAL"] = map_page
	var map_tools := _map_view_btn.get_parent()
	map_tools.reparent(map_page, false)
	var route_button := Button.new()
	route_button.name = "MobilePlanRouteButton"
	route_button.text = "Plan route"
	route_button.pressed.connect(func() -> void: mobile_deck_requested.emit("VOYAGE"))
	map_tools.add_child(route_button)
	_mobile_station_select = OptionButton.new()
	_mobile_station_select.name = "MobileOrbitalStationSelect"
	_mobile_station_select.clip_text = true
	_mobile_station_select.custom_minimum_size.x = 136.0
	_mobile_station_select.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_mobile_station_select.item_selected.connect(func(index: int) -> void:
		if index >= 0 and index < _mobile_station_ids.size():
			_mobile_map_selection = ""
			_select_station_and_berth(_mobile_station_ids[index], "")
	)
	map_tools.add_child(_mobile_station_select)
	_mobile_map_info = Label.new()
	_mobile_map_info.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	map_page.add_child(_mobile_map_info)
	_map_canvas.reparent(map_page, false)
	_map_canvas.mobile = true
	_map_canvas.custom_minimum_size = Vector2(0.0, 120.0)
	_map_canvas.visibility_changed.connect(func() -> void: _map_canvas._touches.clear())
	_moon_info_lbl.reparent(map_page, false)
	_moon_info_lbl.max_lines_visible = 2
	_map_canvas.resized.connect(_map_canvas.queue_redraw)

	var pages := VBoxContainer.new()
	pages.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	pages.add_theme_constant_override("separation", 6)
	var desktop_layout := _mobile_scroll.get_child(0)
	_mobile_scroll.remove_child(desktop_layout)
	_mobile_scroll.reparent(stack, false)
	_mobile_scroll.add_child(pages)
	_mobile_scroll.scroll_deadzone = 8

	var time_controls := HFlowContainer.new()
	time_controls.add_theme_constant_override("h_separation", 5)
	time_controls.add_theme_constant_override("v_separation", 5)
	for rate in _rate_btns:
		_rate_btns[rate].reparent(time_controls, false)
	_clock_lbl.reparent(time_controls, false)

	# Keep each page ordered around the usual dock-to-dock workflow.
	_mobile_absence_lbl = Label.new()
	_mobile_absence_lbl.name = "PuMobileAbsenceLabel"
	_mobile_absence_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_mobile_absence_lbl.add_theme_color_override("font_color", Color("9ff5c8"))
	_mobile_absence_lbl.hide()
	_add_mobile_deck(pages, "VOYAGE", [
		_pilot_sit_lbl, _pilot_next_lbl, _phase_lbl.get_parent(), _burn_timeline_card,
		_planner_group, _mobile_absence_lbl, _offline_auto_btn.get_parent(), _comms_lbl, _hail_btn.get_parent(),
		time_controls, _cue_berth_lbl, _cue_deadline_lbl, _cue_burn_lbl,
		_detail_toggle_btn, _secondary_detail_box,
	])
	_mobile_trade_projects_lbl = Label.new()
	_mobile_trade_projects_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_mobile_trade_projects_lbl.hide()
	_mobile_hub_bulletin_lbl = Label.new()
	_mobile_hub_bulletin_lbl.name = "PuMobileHubBulletinLabel"
	_mobile_hub_bulletin_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_mobile_hub_bulletin_lbl.add_theme_color_override("font_color", Color("dcefff"))
	_mobile_hub_bulletin_lbl.hide()
	_mobile_journey_row = HFlowContainer.new()
	_mobile_journey_row.name = "PuMobileJourneyBanner"
	_mobile_journey_row.add_theme_constant_override("h_separation", 6)
	_mobile_journey_row.add_theme_constant_override("v_separation", 4)
	_mobile_journey_row.hide()
	_mobile_journey_lbl = Label.new()
	_mobile_journey_lbl.name = "PuMobileJourneyLabel"
	_mobile_journey_lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_mobile_journey_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_mobile_journey_lbl.add_theme_color_override("font_color", Color("ffd166"))
	_mobile_journey_row.add_child(_mobile_journey_lbl)
	_mobile_journey_btn = Button.new()
	_mobile_journey_btn.name = "PuMobileJourneyActionBtn"
	_mobile_journey_btn.text = "OPEN DISPATCH"
	_mobile_journey_btn.add_theme_color_override("font_color", Color("62f5a8"))
	_mobile_journey_btn.pressed.connect(func() -> void:
		if _mobile_journey_action_kind == "start_story" and not _mobile_journey_action_id.is_empty():
			story_arc_start_requested.emit(_mobile_journey_action_id)
		elif _mobile_journey_action_kind == "open_deck" and not _mobile_journey_action_id.is_empty():
			mobile_deck_requested.emit(_mobile_journey_action_id)
	)
	_mobile_journey_row.add_child(_mobile_journey_btn)
	_add_mobile_deck(pages, "TRADE", [
		_mobile_trade_projects_lbl, _mobile_hub_bulletin_lbl, _mission_card_panel, _mobile_journey_row, _cargo_lbl, _pax_lbl, _passenger_watch, _pax_ops_row, _cargo_progress_wrap, _ctr_scope_local_btn.get_parent(),
		_contract_opt, _accept_ctr_btn.get_parent(), _contract_card_panel, _standing_opt.get_parent(),
		_spot_toggle_btn, _spot_trade_box, _sol_arbitrage_lbl, _bounty_opt.get_parent(),
	])
	_mobile_vitals = Label.new()
	_mobile_vitals.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_add_mobile_deck(pages, "SERVICE", [
		_mobile_vitals, _dock_lbl, _station_projects_lbl, _refuel_btn.get_parent(), _drive_refit_opt.get_parent(),
		_loadout_refit_opt.get_parent(), _buy_hull_opt.get_parent(), _shipyard_toggle_btn, _shipyard_visual_box,
		_crew_maint_lbl, _crew_practice_opt.get_parent(), _crew_roster_row,
		_fleet_ops_lbl, _fleet_ops_row,
		_drydock_standing_lbl, _hangar_lbl, _refinery_progress_wrap,
		_hangar_comm_opt.get_parent(), _refinery_recipe_opt.get_parent(),
	])
	_add_mobile_deck(pages, "CAREER", [
		_career_lbl, _wallet_transfer_row, _receipts_lbl, _company_lbl, _company_ops_row, _career_opener_row, _payoff_row, _ship_select, _fleet_summary_lbl,
		_fleet_toggle_btn, _fleet_overview_box, _story_arc_lbl, _story_arcs_toggle_btn,
		_story_arcs_box, _charter_mode_opt.get_parent(),
	])
	_add_mobile_deck(pages, "CRISES", [_comms_deck_box, _radio_ticker_lbl, _ambient_events_lbl.get_parent(), _sector_crisis_lbl.get_parent()])
	# These controls still have live references in snapshot handlers.
	stack.add_child(desktop_layout)
	desktop_layout.hide()
	_rearm_btn.hide()
	_fly_bridge_btn.pressed.connect(func() -> void: mobile_deck_requested.emit(""))
	set_ui_mode("advanced")
	apply_scale(ui_font_scale)
	_make_mobile_targets(stack)
	select_mobile_deck("ORBITAL")


func _add_mobile_deck(parent: VBoxContainer, deck: String, controls: Array) -> void:
	var page := VBoxContainer.new()
	page.add_theme_constant_override("separation", 8)
	parent.add_child(page)
	_mobile_decks[deck] = page
	for control in controls:
		if control.get_parent() != null:
			control.reparent(page, false)
		else:
			page.add_child(control)


func _make_mobile_targets(parent: Node) -> void:
	for child in parent.get_children():
		if child is BaseButton or child is LineEdit:
			_style_mobile_input(child)
			if child is OptionButton:
				child.get_popup().add_theme_constant_override("v_separation", 24)
				child.get_popup().add_theme_font_size_override("font_size", 16)
		elif child is Label:
			child.add_theme_font_size_override("font_size", maxi(14, child.get_theme_font_size("font_size")))
		_make_mobile_targets(child)


func _style_mobile_input(control: Control) -> void:
	control.custom_minimum_size = control.custom_minimum_size.max(Vector2(44, 44))
	control.add_theme_font_size_override("font_size", maxi(14, control.get_theme_font_size("font_size")))
	if control is BaseButton:
		control.mouse_filter = Control.MOUSE_FILTER_PASS
		(control as BaseButton).action_mode = BaseButton.ACTION_MODE_BUTTON_RELEASE


func select_mobile_deck(deck: String) -> void:
	for name_key in _mobile_decks:
		_mobile_decks[name_key].visible = name_key == deck
	_mobile_scroll.visible = deck != "ORBITAL"
	_mobile_scroll.set_deferred("scroll_vertical", 0)
	if deck == "ORBITAL":
		_map_canvas.queue_redraw()


func set_mobile_link_status(status: String) -> void:
	if status != _mobile_link_status:
		_mobile_link_status = status
		_update_mobile_map_info()


func cancel_mobile_map_touch() -> void:
	_map_canvas._touches.clear()


func handle_mobile_map_touch(event: InputEvent) -> bool:
	return _map_canvas.is_visible_in_tree() and _map_canvas.handle_touch(event)


func _update_mobile_map_info() -> void:
	if _mobile_map_info == null:
		return
	if _mobile_station_ids != _dest_ids:
		_mobile_station_ids.assign(_dest_ids)
		_mobile_station_select.clear()
		for sid in _mobile_station_ids:
			_mobile_station_select.add_item(_pretty_station(sid))
	_mobile_station_select.disabled = _mobile_station_ids.is_empty() or _mobile_link_status.to_upper() != "LIVE"
	var index := _mobile_station_ids.find(_dest_station_id)
	if _mobile_station_select.selected != index:
		_mobile_station_select.select(index)
	var catalogue: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	if catalogue.is_empty():
		var waiting := "Sign in again on Connection settings" if _mobile_link_status.to_upper() == "SIGN IN" else "Waiting for orbital data · " + _mobile_link_status
		_mobile_map_info.text = waiting
		return
	var plan: Dictionary = _state.get("active_plan", {}) if _state.get("active_plan") is Dictionary else {}
	var route := "No active route" if plan.is_empty() else "%s · %s" % [
		_pretty_station(str(plan.get("dest_station_id", ""))), _humanize_token(str(plan.get("status", "")))]
	var selection := _mobile_map_selection
	if selection.is_empty():
		selection = _pretty_station(_dest_station_id) if not _dest_station_id.is_empty() else "Choose a station"
	_mobile_map_info.text = "%s · T+%s · %s · %s · %s" % [
		_mobile_link_status, _fmt_duration(float(_state.get("sim_time_s", 0.0))),
		_pretty_frame_plain(str(_state.get("frame_id", ""))), selection, route]


static func _body_ancestors_has(bodies: Dictionary, bid: String, candidate_anc: String) -> bool:
	var cur := bid
	var guard := 0
	while cur != "" and bodies.has(cur) and guard < 8:
		if cur == candidate_anc:
			return true
		cur = str((bodies[cur] as Dictionary).get("parent_id", ""))
		guard += 1
	return false


func selected_arrival_mode() -> String:
	return _arrival_mode


func set_arrival_mode(mode: String) -> void:
	var up := mode.strip_edges().to_upper()
	var idx := _arrival_modes.find(up)
	if idx >= 0:
		_arrival_mode = up
		if _arrival_mode_opt != null:
			_arrival_mode_opt.select(idx)
		_refresh_cross_body_gate()


func set_map_view_mode(mode: String) -> void:
	var up := mode.strip_edges().to_upper()
	if up in _map_views:
		_map_view_mode = up
		_map_zoom = 1.0
		_map_pan_px = Vector2.ZERO
		if _map_view_btn != null:
			_map_view_btn.text = "MAP: " + _map_view_mode
		_refresh_moon_info_label()
		if _map_canvas != null:
			_map_canvas.queue_redraw()


func get_map_view_mode() -> String:
	return _map_view_mode


func set_moon_filter(mode: String) -> void:
	var up := mode.strip_edges().to_upper()
	if up in _moon_filters:
		_moon_filter_mode = up
		if _moon_filter_btn != null:
			_moon_filter_btn.text = "MOONS: " + ("ALL (+PROV)" if up == "ALL" else up)
		_refresh_moon_info_label()
		if _map_canvas != null:
			_map_canvas.queue_redraw()


func get_moon_filter() -> String:
	return _moon_filter_mode


func set_system_planet(body_id: String) -> void:
	_system_planet_id = body_id.strip_edges().to_lower()
	_refresh_moon_info_label()
	if _map_canvas != null:
		_map_canvas.queue_redraw()


func get_system_planet() -> String:
	return _system_planet_id


func _set_drawn_moons(moons: Array[Dictionary]) -> void:
	_last_drawn_moons = moons


func drawn_moons() -> Array[Dictionary]:
	return _last_drawn_moons.duplicate(true)


func body_parent_pos_2d(body_id: String) -> Vector2:
	var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	var bodies: Dictionary = cat.get("bodies", {}) if cat.get("bodies") is Dictionary else {}
	if not bodies.has(body_id):
		return Vector2.ZERO
	var bd: Dictionary = bodies[body_id]
	var pid := str(bd.get("parent_id", ""))
	if pid.is_empty() or not bodies.has(pid):
		return Vector2.ZERO
	var pmu := float((bodies[pid] as Dictionary).get("gm_m3_s2", 0.0))
	return _station_orbit_pos_2d(bd, pmu, float(_state.get("sim_time_s", 0.0)))


func inspect_moon(body_id: String) -> String:
	_inspected_moon_id = body_id.strip_edges().to_lower()
	_refresh_moon_info_label()
	if _map_canvas != null:
		_map_canvas.queue_redraw()
	return inspected_moon_text()


func inspected_moon_text() -> String:
	return _moon_info_lbl.text if _moon_info_lbl != null else ""


func _refresh_moon_info_label() -> void:
	if _moon_info_lbl == null:
		return
	var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	var bodies: Dictionary = cat.get("bodies", {}) if cat.get("bodies") is Dictionary else {}
	if not _inspected_moon_id.is_empty() and bodies.has(_inspected_moon_id):
		var bd: Dictionary = bodies[_inspected_moon_id]
		var pid := str(bd.get("parent_id", ""))
		var pmu := float((bodies.get(pid, {}) as Dictionary).get("gm_m3_s2", 0.0)) if bodies.get(pid) is Dictionary else 0.0
		var el: Dictionary = bd.get("elements", {}) if bd.get("elements") is Dictionary else {}
		var a_m := float(el.get("a_m", 0.0))
		var ecc := float(el.get("e", 0.0))
		var inc_deg := rad_to_deg(float(el.get("i_rad", 0.0)))
		var period_d := (TAU * sqrt(pow(a_m, 3.0) / pmu) / 86400.0) if (pmu > 0.0 and a_m > 0.0) else 0.0
		var r_now := _station_orbit_pos_2d(bd, pmu, float(_state.get("sim_time_s", 0.0))).length() / 1000.0
		var desig := str(bd.get("designation", ""))
		var desig_tag := (" (%s)" % desig) if not desig.is_empty() else ""
		var mcls := _humanize_token(str(bd.get("moon_class", "MAJOR"))).to_upper()
		var prov := str(bd.get("provenance", bd.get("citation", "JPL/IAU")))
		var unc := _humanize_token(str(bd.get("uncertainty", "WELL_DETERMINED"))).to_upper()
		_moon_info_lbl.visible = true
		_moon_info_lbl.text = "MOON %s%s · %s · R %.1f km · r %.0f km (e=%.3f, i=%.1f°) · T %.2f d · Source: %s · Data: %s" % [
			str(bd.get("name", _inspected_moon_id)),
			desig_tag,
			mcls,
			float(bd.get("radius_m", 0.0)) / 1000.0,
			r_now,
			ecc,
			inc_deg,
			period_d,
			prov,
			unc,
		]
	elif _map_view_mode == "SYSTEM":
		var pid_s := _system_planet_id if not _system_planet_id.is_empty() else _planet_root_for(bodies, _frame_primary_body(str(_state.get("frame_id", "BCI:ceres"))))
		var all_m := _moons_under_planet(bodies, pid_s)
		_moon_info_lbl.visible = true
		_moon_info_lbl.text = "%s SYSTEM · %d natural moons (%s filter) · Click a moon to inspect provenance & orbital elements" % [
			_humanize_token(pid_s).to_upper(),
			all_m.size(),
			_moon_filter_mode,
		]
	else:
		_moon_info_lbl.visible = false
		_moon_info_lbl.text = ""


func set_workspace_view_mode(mode: String) -> void:
	var m := mode.strip_edges().to_upper()
	if m not in ["SPLIT", "PLANNER", "MARKET"]:
		m = "SPLIT"
	_workspace_view_mode = m
	if _left_col != null:
		_left_col.visible = (m != "MARKET")
		_left_col.size_flags_stretch_ratio = 1.45 if m == "PLANNER" else 1.30
	if _planner_group != null:
		_planner_group.visible = (m != "MARKET")
	if _market_group != null:
		_market_group.visible = (m != "PLANNER")
	for pair in [[_mode_split_btn, "SPLIT"], [_mode_planner_btn, "PLANNER"], [_mode_market_btn, "MARKET"]]:
		var b: Button = pair[0]
		if b != null:
			b.add_theme_color_override("font_color", Color("62f5a8") if m == str(pair[1]) else Color("c8d3e6"))
	if _map_canvas != null and _left_col != null and _left_col.visible:
		_map_canvas.queue_redraw()
	workspace_view_changed.emit(_workspace_view_mode)


func get_workspace_view_mode() -> String:
	return _workspace_view_mode


func set_details_expanded(expanded: bool) -> void:
	_details_expanded = expanded
	if _secondary_detail_box != null:
		_secondary_detail_box.visible = expanded
	if _detail_toggle_btn != null:
		var arrow := "▾ " if expanded else "▸ "
		_detail_toggle_btn.text = arrow + "ORBITAL TELEMETRY, VOYAGE LOG & SOL LOGISTICS DETAIL"


func is_details_expanded() -> bool:
	return _details_expanded


func _apply_selected_contract_route() -> void:
	var sel_cid := selected_contract_id()
	if sel_cid.is_empty():
		return
	var ctrs: Array = Array(_state.get("contracts", []))
	var sel_ctr: Dictionary = {}
	for c_var in ctrs:
		if c_var is Dictionary and str((c_var as Dictionary).get("contract_id", "")) == sel_cid:
			sel_ctr = c_var
			break
	if sel_ctr.is_empty():
		return
	var card: Dictionary = sel_ctr.get("card", {}) if sel_ctr.get("card") is Dictionary else {}
	var rt: Dictionary = card.get("route", {}) if card.get("route") is Dictionary else {}
	var my_ship := str(_state.get("ship_id", ""))
	var assigned_ship := str(sel_ctr.get("assigned_ship_id", "") if sel_ctr.get("assigned_ship_id") != null else "")
	var is_mine := assigned_ship == my_ship and str(sel_ctr.get("status", "")) in ["RESERVED", "ACCEPTED", "IN_PROGRESS"]
	var loaded_kg := float(sel_ctr.get("loaded_kg", 0.0))
	var target_sid := str(sel_ctr.get("dest_station_id", "")) if (is_mine and loaded_kg > 0.0) else str(sel_ctr.get("source_station_id", ""))
	var target_bid := str(rt.get("dest_berth_id", "")) if (is_mine and loaded_kg > 0.0) else str(rt.get("source_berth_id", ""))
	if not target_sid.is_empty():
		_select_station_and_berth(target_sid, target_bid)
		if not _mobile_decks.is_empty():
			mobile_deck_requested.emit("VOYAGE")
		elif _workspace_view_mode == "MARKET":
			set_workspace_view_mode("SPLIT")
		set_feedback("Route set to %s (%s) — click COMPUTE TRANSFER PLANS." % [_pretty_station(target_sid), _humanize_token(_dest_berth_id)], false)


func get_map_zoom() -> float:
	return _map_zoom


func get_map_pan() -> Vector2:
	return _map_pan_px


func map_hit_targets() -> Array[Dictionary]:
	return _map_hit_targets.duplicate(true)


func _set_map_hit_targets(targets: Array[Dictionary]) -> void:
	_map_hit_targets = targets


func _set_drawn_contacts(contacts: Array[Dictionary]) -> void:
	_last_drawn_contacts = contacts


func drawn_contacts() -> Array[Dictionary]:
	return _last_drawn_contacts.duplicate(true)


func _stations_under_body(root_body_id: String) -> Array[String]:
	var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	var bodies: Dictionary = cat.get("bodies", {}) if cat.get("bodies") is Dictionary else {}
	var stations: Dictionary = cat.get("stations", {}) if cat.get("stations") is Dictionary else {}
	var direct: Array[String] = []
	var moons: Array[String] = []
	for sid_v in stations.keys():
		var sid := str(sid_v)
		var st_d: Dictionary = stations[sid]
		if not bool(st_d.get("public_visible", true)):
			continue
		var pb := str(st_d.get("parent_body_id", ""))
		if pb == root_body_id:
			direct.push_back(sid)
		elif _body_ancestors_has(bodies, pb, root_body_id):
			moons.push_back(sid)
	direct.sort()
	moons.sort()
	direct.append_array(moons)
	return direct


func zoom_map(factor: float, anchor_pos: Vector2 = Vector2(-1.0, -1.0), canvas_sz: Vector2 = Vector2.ZERO) -> void:
	var old_z := _map_zoom
	var new_z := clampf(old_z * factor, MAP_MIN_ZOOM, MAP_MAX_ZOOM)
	if absf(new_z - old_z) < 1e-4:
		return
	var sz := canvas_sz if canvas_sz.x > 1.0 else (_map_canvas.size if _map_canvas != null else Vector2.ZERO)
	if anchor_pos.x >= 0.0 and sz.x > 1.0:
		var c := sz * 0.5
		var rel_from_origin := anchor_pos - (c + _map_pan_px)
		var ratio := new_z / maxf(1e-4, old_z)
		_map_pan_px = anchor_pos - c - rel_from_origin * ratio
	else:
		_map_pan_px *= (new_z / maxf(1e-4, old_z))
	_map_zoom = new_z
	if _map_canvas != null:
		_map_canvas.queue_redraw()


func pan_map(delta_px: Vector2) -> void:
	_map_pan_px += delta_px
	if _map_canvas != null:
		_map_canvas.queue_redraw()


func recenter_map() -> void:
	_map_zoom = 1.0
	_map_pan_px = Vector2.ZERO
	if _map_canvas != null:
		_map_canvas.queue_redraw()
	set_feedback("2D orbital map recentered (1.0x).", false)


func _hit_test_map(pos: Vector2) -> Dictionary:
	var best: Dictionary = {}
	var best_d := INF
	for t in _map_hit_targets:
		var tp: Vector2 = t.get("pos", Vector2.ZERO)
		var rad := maxf(18.0 if _mobile_decks.is_empty() else 22.0, float(t.get("radius", 14.0)))
		var d := pos.distance_to(tp)
		if d <= rad and d < best_d:
			best_d = d
			best = t
	return best


func _update_map_hover(pos: Vector2) -> void:
	var hit := _hit_test_map(pos)
	var nid := str(hit.get("id", ""))
	var nlbl := str(hit.get("label", ""))
	if nid != _map_hover_id or nlbl != _map_hover_label:
		_map_hover_id = nid
		_map_hover_label = nlbl
		if _map_canvas != null:
			_map_canvas.queue_redraw()


func click_map_at(pos: Vector2) -> String:
	var hit := _hit_test_map(pos)
	if hit.is_empty():
		return ""
	return select_map_target(hit)


func select_map_target(hit: Dictionary) -> String:
	var kind := str(hit.get("kind", ""))
	if not _mobile_decks.is_empty():
		_mobile_map_selection = str(hit.get("label", ""))
		_update_mobile_map_info()
		if kind == "ship":
			return str(hit.get("ship_id", ""))
	if kind == "station":
		var sid := str(hit.get("station_id", ""))
		if not sid.is_empty():
			_select_station_and_berth(sid, "")
			set_feedback("Map selected destination: %s" % str(hit.get("label", sid)), false)
			return sid
	elif kind == "moon":
		var mbid := str(hit.get("body_id", ""))
		if not mbid.is_empty():
			inspect_moon(mbid)
			var m_st_ids: Array = Array(hit.get("station_ids", []))
			if not m_st_ids.is_empty():
				var cur_mi := m_st_ids.find(_dest_station_id)
				var pick_mi := (cur_mi + 1) % m_st_ids.size() if cur_mi >= 0 else 0
				var picked_m := str(m_st_ids[pick_mi])
				_select_station_and_berth(picked_m, "")
				set_feedback("Map selected moon %s -> %s" % [_humanize_token(mbid), _pretty_station(picked_m)], false)
				return picked_m
			set_feedback(_moon_info_lbl.text if _moon_info_lbl != null else ("Inspected moon: " + mbid), false)
			return mbid
	elif kind == "body":
		var bid_sel := str(hit.get("body_id", ""))
		if not bid_sel.is_empty():
			_system_planet_id = bid_sel
		var st_ids: Array = Array(hit.get("station_ids", []))
		if not st_ids.is_empty():
			var cur_i := st_ids.find(_dest_station_id)
			var pick_i := (cur_i + 1) % st_ids.size() if cur_i >= 0 else 0
			var picked := str(st_ids[pick_i])
			_select_station_and_berth(picked, "")
			var body_lbl := _humanize_token(str(hit.get("body_id", "")))
			var st_disp := _pretty_station(picked)
			if st_ids.size() > 1:
				set_feedback("Map selected %s -> %s (%d/%d — click again to cycle)" % [body_lbl, st_disp, pick_i + 1, st_ids.size()], false)
			else:
				set_feedback("Map selected %s -> %s" % [body_lbl, st_disp], false)
			return picked
	return ""


func select_destination(station_id: String, berth_id: String = "") -> void:
	_select_station_and_berth(station_id, berth_id)


func selected_station_id() -> String:
	return _dest_station_id


func selected_berth_id() -> String:
	return _dest_berth_id


func selected_contract_id() -> String:
	if _contract_opt == null or _contract_opt.selected < 0 or _contract_opt.selected >= _contract_ids.size():
		return ""
	return _contract_ids[_contract_opt.selected]


func selected_commodity_id() -> String:
	if _comm_opt == null or _comm_opt.selected < 0 or _comm_opt.selected >= _comm_ids.size():
		return "water_ice_kg"
	return _comm_ids[_comm_opt.selected]


func set_ui_mode(mode: String) -> void:
	_ui_mode = "advanced" if mode.to_lower() == "advanced" else "simple"
	var is_adv := _ui_mode == "advanced"
	if _ui_simple_btn != null:
		_ui_simple_btn.button_pressed = not is_adv
	if _ui_advanced_btn != null:
		_ui_advanced_btn.button_pressed = is_adv
	for ctrl in _advanced_nodes:
		if ctrl != null and is_instance_valid(ctrl):
			ctrl.visible = is_adv


func get_ui_mode() -> String:
	return _ui_mode


func set_pu_audio_enabled(enabled: bool) -> void:
	_pu_audio_enabled = enabled
	if _sound_toggle_btn != null:
		_sound_toggle_btn.button_pressed = enabled
		_sound_toggle_btn.text = ShiposMessages.msg("ui.sound_on", "Sound: On") if enabled else ShiposMessages.msg("ui.sound_off", "Sound: Off")
		_sound_toggle_btn.add_theme_color_override("font_color", Color("8de4dd") if enabled else Color("9ab6d1"))
	pu_audio_toggled.emit(enabled)


func is_pu_audio_enabled() -> bool:
	return _pu_audio_enabled


func set_contract_scope(scope: String) -> void:
	_contract_scope = "all" if scope.to_lower() == "all" else "local"
	if _ctr_scope_local_btn != null:
		_ctr_scope_local_btn.button_pressed = (_contract_scope == "local")
	if _ctr_scope_all_btn != null:
		_ctr_scope_all_btn.button_pressed = (_contract_scope == "all")
	_contracts_sig = ""
	_refresh_trade_controls()


func _station_parent_body(station_id: String) -> String:
	var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	var st_col: Variant = cat.get("stations", {})
	if st_col is Dictionary:
		var st_v: Variant = (st_col as Dictionary).get(station_id, {})
		if st_v is Dictionary:
			return str((st_v as Dictionary).get("parent_body_id", "")).to_lower()
	elif st_col is Array:
		for item in (st_col as Array):
			if item is Dictionary and str((item as Dictionary).get("station_id", "")) == station_id:
				return str((item as Dictionary).get("parent_body_id", "")).to_lower()
	return ""


func _is_contract_mine(cd: Dictionary, my_ship: String) -> bool:
	if my_ship.is_empty():
		return false
	var st := str(cd.get("status", "")).to_upper()
	return str(cd.get("assigned_ship_id", "")) == my_ship and st in ["RESERVED", "ACCEPTED", "IN_PROGRESS"]


func _on_mission_primary_pressed() -> void:
	if _mission_action == "load" and not _mission_contract_id.is_empty():
		trade_action_requested.emit("load_contract", {"contract_id": _mission_contract_id})
	elif _mission_action == "deliver" and not _mission_contract_id.is_empty():
		trade_action_requested.emit("deliver_contract", {"contract_id": _mission_contract_id})
	elif _mission_action in ["plot_pickup", "plot_dropoff"] and not _mission_contract_id.is_empty():
		select_contract(_mission_contract_id)
		_apply_selected_contract_route()
	elif _mission_action == "claim_story" and not _mission_story_arc_id.is_empty():
		story_arc_claim_requested.emit(_mission_story_arc_id, _mission_story_choice_id)
	elif _mission_action == "pax_board" and not _mission_pax_manifest_id.is_empty():
		passenger_action_requested.emit({"action": "board", "manifest_id": _mission_pax_manifest_id, "expected_revision": _mission_pax_revision})
	elif _mission_action == "pax_disembark" and not _mission_pax_manifest_id.is_empty():
		passenger_action_requested.emit({"action": "disembark", "manifest_id": _mission_pax_manifest_id, "expected_revision": _mission_pax_revision})
	elif _mission_action == "pax_plot" and not _mission_pax_dest_sid.is_empty():
		_select_station_and_berth(_mission_pax_dest_sid, "")
		if not _mobile_decks.is_empty():
			mobile_deck_requested.emit("VOYAGE")
		plan_compute_requested.emit(_mission_pax_dest_sid)
	elif _mission_action == "phase_b_rendezvous" and not _mission_phase_b_target_id.is_empty():
		rendezvous_requested.emit(_mission_phase_b_target_id, true)
	elif _mission_action == "phase_b_action" and not _mission_phase_b_payload.is_empty():
		fleet_ops_action_requested.emit(_mission_phase_b_payload)
	elif _mission_action == "open_story":
		if not _mobile_decks.is_empty():
			mobile_deck_requested.emit("CAREER")
		else:
			set_workspace_view_mode("MARKET")
		if _story_arcs_box != null:
			_story_arcs_box.visible = true
		if _story_arcs_toggle_btn != null:
			_story_arcs_toggle_btn.button_pressed = true
			_sync_story_arcs_toggle_label(_story_arc_cards_grid.get_child_count() if _story_arc_cards_grid != null else 0, true)
	else:
		set_contract_scope("local")
		if _mobile_decks.is_empty():
			set_workspace_view_mode("MARKET")


func _selected_hangar_qty_kg() -> float:
	var raw := _hangar_qty_edit.text.strip_edges() if _hangar_qty_edit != null else "100"
	var val := float(raw) if raw.is_valid_float() or raw.is_valid_int() else 100.0
	return clampf(val, 10.0, 5000.0)


func _refresh_mission_return_offer(my_ship: String, dock_st: String, has_active_ctr: bool, ctrs: Array) -> void:
	if _mission_return_row == null:
		return
	_mission_return_contract_id = ""
	if dock_st.is_empty() or has_active_ctr:
		_mission_return_row.visible = false
		return
	var now_ns := int(_state.get("sim_time_ns", int(float(_state.get("sim_time_s", 0.0)) * 1000000000.0)))
	var direct_ids: Dictionary = {}
	for cv in ctrs:
		if not (cv is Dictionary):
			continue
		var c: Dictionary = cv
		if str(c.get("assigned_ship_id", "")) != my_ship or str(c.get("status", "")) != "COMPLETED" or str(c.get("dest_station_id", "")) != dock_st:
			continue
		var card_d: Dictionary = c.get("card", {}) if c.get("card") is Dictionary else {}
		for ov in Array(card_d.get("return_loads", [])):
			if ov is Dictionary and bool((ov as Dictionary).get("direct_backhaul", false)):
				direct_ids[str((ov as Dictionary).get("contract_id", ""))] = true
	var offer: Dictionary = {}
	for cv2 in ctrs:
		if not (cv2 is Dictionary):
			continue
		var c2: Dictionary = cv2
		var cid2 := str(c2.get("contract_id", ""))
		if direct_ids.has(cid2) and str(c2.get("status", "")) == "OFFERED" and (now_ns <= 0 or int(c2.get("deadline_ns", 0)) > now_ns):
			offer = c2
			break
	if offer.is_empty():
		_mission_return_row.visible = false
		return
	_mission_return_contract_id = str(offer.get("contract_id", ""))
	var card2: Dictionary = offer.get("card", {}) if offer.get("card") is Dictionary else {}
	var crg2: Dictionary = card2.get("cargo", {}) if card2.get("cargo") is Dictionary else {}
	var mass_kg := float(crg2.get("quantity_kg", offer.get("mass_kg", offer.get("quantity_kg", 0.0))))
	var cargo_nm := str(crg2.get("commodity_name", _humanize_token(str(offer.get("commodity_id", "cargo")))))
	var rew_cr := float(offer.get("reward_cr", 0.0))
	_mission_return_lbl.text = "Return load to %s · %.0f kg %s · +%.0f Cr gross" % [
		_pretty_station(str(offer.get("dest_station_id", ""))), mass_kg, cargo_nm, rew_cr
	]
	_mission_return_row.visible = true


func _refresh_ceres_career() -> void:
	var opener: Dictionary = _state.get("career_opener", {})
	var my_ship := str(_state.get("ship_id", ""))
	var guide: Dictionary = opener.get("career_guide", {}) if str(opener.get("ship_id", "")) == my_ship and not bool(opener.get("dismissed", false)) else {}
	var message := str(guide.get("message", ""))
	_ceres_career_label.text = message
	_ceres_career_label.visible = not message.is_empty()
	var offers: Array = guide.get("offers", [])
	var signature := JSON.stringify([my_ship, offers])
	if signature == _ceres_career_signature:
		return
	_ceres_career_signature = signature
	for child in _ceres_career_actions.get_children():
		_ceres_career_actions.remove_child(child)
		child.queue_free()
	for value in offers:
		var offer: Dictionary = value
		var button := Button.new()
		button.text = str(offer.get("label", ""))
		button.custom_minimum_size.y = 44.0
		button.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
		button.pressed.connect(func() -> void:
			if signature != _ceres_career_signature:
				return
			var item_id := str(offer.get("id", ""))
			match str(offer.get("kind", "")):
				"freight":
					contract_accept_requested.emit(item_id)
				"passengers":
					passenger_action_requested.emit({"action": "accept", "manifest_id": item_id, "expected_revision": int(offer.get("revision", 0))})
				"refuel":
					career_refuel_requested.emit(float(offer.get("amount_kg", 0.0)))
				"return_freight":
					trade_action_requested.emit("return_closed_freight", {"contract_id": item_id})
				"services":
					if not _mobile_decks.is_empty():
						mobile_deck_requested.emit("SERVICE")
					else:
						set_workspace_view_mode("MARKET")
						_loadout_refit_opt.grab_focus()
		)
		_ceres_career_actions.add_child(button)


func _refresh_active_mission_card() -> void:
	if _mission_card_panel == null:
		return
	_refresh_ceres_career()
	_mission_title_lbl.show()
	var ap: Dictionary = _state.get("active_plan", {})
	var dock_st := str(_state.get("docked_station_id", ""))
	var ship_body := _frame_primary_body(str(_state.get("frame_id", "BCI:ceres"))).to_lower()
	var my_ship := str(_state.get("ship_id", ""))
	var ctrs: Array = Array(_state.get("contracts", []))
	var active_ctr: Dictionary = {}
	for c_var in ctrs:
		if c_var is Dictionary and _is_contract_mine(c_var, my_ship):
			active_ctr = c_var
			break
	_refresh_mission_return_offer(my_ship, dock_st, not active_ctr.is_empty(), ctrs)
	if active_ctr.is_empty():
		_mission_contract_id = ""
		_mission_pax_manifest_id = ""
		_mission_pax_dest_sid = ""
		_mission_pax_revision = 0
		var px_v: Variant = _state.get("passengers", {})
		var px_acts: Array = Array((px_v as Dictionary).get("active_manifests", [])) if px_v is Dictionary else []
		if not px_acts.is_empty() and px_acts[0] is Dictionary:
			var pm: Dictionary = px_acts[0]
			var p_st := str(pm.get("status", "")).to_upper()
			var p_orig := str(pm.get("current_station_id", pm.get("origin_station_id", "")))
			var p_dst := str(pm.get("dest_station_id", ""))
			var p_cnt := int(pm.get("pax_count", 0))
			var p_fare := float(pm.get("fare_cr", 0.0))
			var p_mid := str(pm.get("manifest_id", ""))
			var p_rev := int(pm.get("revision", 1))
			_mission_pax_manifest_id = p_mid
			_mission_pax_revision = p_rev
			_mission_story_arc_id = ""
			_mission_story_choice_id = ""
			_mission_card_sb.border_color = Color(0.38, 0.96, 0.66, 0.85)
			_mission_badge_lbl.text = "ACTIVE MISSION · PASSENGER ROTATION"
			_mission_badge_lbl.add_theme_color_override("font_color", Color("62f5a8"))
			_mission_cost_lbl.visible = true
			_mission_cost_lbl.text = "%d PASSENGERS · +%.0f Cr" % [p_cnt, p_fare]
			_mission_cost_lbl.add_theme_color_override("font_color", Color("9ff5c8"))
			_mission_warn_lbl.visible = false
			_mission_steps_box.visible = false
			_mission_cancel_btn.visible = false
			_mission_title_lbl.text = "%s: %s → %s [%s]" % [str(pm.get("title", "Passenger Service")), _pretty_station(p_orig), _pretty_station(p_dst), p_st]
			_mission_primary_btn.disabled = false
			if p_st == "ACCEPTED" and dock_st == p_orig:
				_mission_action = "pax_board"
				_mission_primary_btn.text = "BOARD %d PASSENGERS" % p_cnt
			elif p_st == "ACCEPTED":
				_mission_action = "pax_plot"
				_mission_pax_dest_sid = p_orig
				_mission_primary_btn.text = "PLOT COURSE TO BOARDING"
			elif p_st == "BOARDED" and dock_st == p_dst:
				_mission_action = "pax_disembark"
				_mission_primary_btn.text = "DISEMBARK (+%.0f Cr)" % p_fare
			elif str(ap.get("dest_station_id", "")) == p_dst and str(ap.get("status", "")) in ["APPROVED", "QUEUED", "EXECUTING", "HOLDING"]:
				_mission_action = ""
				_mission_primary_btn.text = "EN ROUTE TO DESTINATION"
				_mission_primary_btn.disabled = true
			else:
				_mission_action = "pax_plot"
				_mission_pax_dest_sid = p_dst
				_mission_primary_btn.text = "PLOT COURSE TO %s" % _pretty_station(p_dst).to_upper()
			return
		# Track J: Active Phase-B Role Ops (Slingshot Race, Science Survey, Convoy Escort)
		_mission_phase_b_target_id = ""
		_mission_phase_b_payload = {}
		var fo_card: Dictionary = _state.get("fleet_ops", {}) if _state.get("fleet_ops") is Dictionary else {}
		var pb_card: Dictionary = _state.get("phase_b_summary", {}) if _state.get("phase_b_summary") is Dictionary else {}
		var ar_c: Dictionary = fo_card.get("active_race", {}) if fo_card.get("active_race") is Dictionary else {}
		var ng_tid := str(ar_c.get("next_gate_target_id", pb_card.get("active_race_next_gate_target_id", "")))
		if not ng_tid.is_empty():
			var g_idx := int(ar_c.get("next_gate_index", pb_card.get("active_race_next_gate_idx", 0)))
			var g_tot := maxi(1, int(ar_c.get("gate_count", pb_card.get("active_race_gate_count", 3))))
			var g_lbl := str(ar_c.get("next_gate_label", pb_card.get("active_race_next_gate_label", "Next Gate")))
			var r_title := str(ar_c.get("circuit_title", pb_card.get("active_race_title", "Slingshot Circuit")))
			_mission_phase_b_target_id = ng_tid
			_mission_action = "phase_b_rendezvous"
			_mission_card_sb.border_color = Color(1.0, 0.84, 0.30, 0.90)
			_mission_badge_lbl.text = "ACTIVE MISSION · SLINGSHOT RACE"
			_mission_badge_lbl.add_theme_color_override("font_color", Color("ffd166"))
			_mission_cost_lbl.visible = true
			_mission_cost_lbl.text = "GATE %d/%d · %s" % [g_idx + 1, g_tot, g_lbl]
			_mission_cost_lbl.add_theme_color_override("font_color", Color("ffd166"))
			_mission_warn_lbl.visible = false
			_mission_steps_box.visible = false
			_mission_cancel_btn.visible = false
			_mission_title_lbl.text = "%s — Fly through %s" % [r_title, g_lbl]
			_mission_primary_btn.text = "FLY TO NEXT GATE"
			_mission_primary_btn.disabled = false
			return
		var sv_id_c := str(pb_card.get("active_survey_id", ""))
		var sv_st_c := str(pb_card.get("active_survey_status", "")).to_upper()
		if not sv_id_c.is_empty():
			var sv_title := str(pb_card.get("active_survey", "Science Survey"))
			var sv_spon := str(pb_card.get("active_survey_sponsor_station_id", ""))
			var sv_cr := float(pb_card.get("active_survey_bounty_cr", 0.0))
			_mission_card_sb.border_color = Color(0.83, 0.62, 1.0, 0.88)
			_mission_badge_lbl.text = "ACTIVE MISSION · SCIENCE SURVEY"
			_mission_badge_lbl.add_theme_color_override("font_color", Color("d49eff"))
			_mission_cost_lbl.visible = true
			_mission_cost_lbl.text = "%s · +%.0f Cr" % [sv_st_c, sv_cr]
			_mission_cost_lbl.add_theme_color_override("font_color", Color("d49eff"))
			_mission_warn_lbl.visible = false
			_mission_steps_box.visible = false
			_mission_cancel_btn.visible = false
			_mission_title_lbl.text = "%s · Sponsor %s" % [sv_title, _pretty_station(sv_spon)]
			_mission_primary_btn.disabled = false
			if sv_st_c == "ACTIVE":
				_mission_action = "phase_b_rendezvous"
				_mission_phase_b_target_id = str(pb_card.get("active_survey_target_id", "survey:" + sv_id_c))
				_mission_primary_btn.text = "FLY TO SURVEY SITE"
			elif not dock_st.is_empty() and dock_st == sv_spon:
				_mission_action = "phase_b_action"
				_mission_phase_b_payload = {"action": "deliver_sample", "survey_id": sv_id_c}
				_mission_primary_btn.text = "DELIVER SAMPLE (+%.0f Cr)" % sv_cr
			else:
				_mission_action = "phase_b_action"
				_mission_phase_b_payload = {"action": "transmit_data", "survey_id": sv_id_c}
				_mission_primary_btn.text = "TRANSMIT DATA (+%.0f Cr)" % (sv_cr * 0.65)
			return
		var esc_id_c := str(pb_card.get("active_escort_id", ""))
		if not esc_id_c.is_empty():
			var esc_title := str(pb_card.get("active_escort", "Convoy Escort"))
			var esc_dst := str(pb_card.get("active_escort_dest_station_id", ""))
			var esc_cr := float(pb_card.get("active_escort_reward_cr", 0.0))
			_mission_action = "phase_b_rendezvous"
			_mission_phase_b_target_id = str(pb_card.get("active_escort_target_id", "escort:" + esc_id_c))
			_mission_card_sb.border_color = Color(0.38, 0.96, 0.66, 0.88)
			_mission_badge_lbl.text = "ACTIVE MISSION · CONVOY ESCORT"
			_mission_badge_lbl.add_theme_color_override("font_color", Color("62f5a8"))
			_mission_cost_lbl.visible = true
			_mission_cost_lbl.text = "15 KM FORMATION · +%.0f Cr" % esc_cr
			_mission_cost_lbl.add_theme_color_override("font_color", Color("62f5a8"))
			_mission_warn_lbl.visible = false
			_mission_steps_box.visible = false
			_mission_cancel_btn.visible = false
			_mission_title_lbl.text = "%s -> %s" % [esc_title, _pretty_station(esc_dst)]
			_mission_primary_btn.text = "FLY TO CONVOY"
			_mission_primary_btn.disabled = false
			return
		var sa_v: Variant = _state.get("story_arcs", {})
		var act_v: Variant = (sa_v as Dictionary).get("active_arc", {}) if sa_v is Dictionary else {}
		if act_v is Dictionary and not (act_v as Dictionary).is_empty():
			var act_d: Dictionary = act_v
			var ch_v: Variant = act_d.get("current_chapter", {})
			if ch_v is Dictionary and not (ch_v as Dictionary).is_empty():
				var ch_d: Dictionary = ch_v
				var arc_id := str(act_d.get("arc_id", ""))
				var met := bool(ch_d.get("objective_met", false))
				var ch_idx := int(act_d.get("chapter_index", 0))
				var ch_tot := maxi(1, int(act_d.get("total_chapters", 3)))
				var ch_opts: Array = Array(ch_d.get("choices", []))
				var sel_c := _resolve_story_arc_choice(act_d, ch_opts)
				_mission_story_arc_id = arc_id
				_mission_story_choice_id = sel_c
				_mission_action = "claim_story" if met else "open_story"
				_mission_card_sb.border_color = Color(0.38, 0.96, 0.66, 0.85) if met else Color(1.0, 0.82, 0.40, 0.85)
				_mission_badge_lbl.text = "STORY ARC · %s (%d/%d)" % [str(act_d.get("faction_name", "Faction")).to_upper(), ch_idx + 1, ch_tot]
				_mission_badge_lbl.add_theme_color_override("font_color", Color("62f5a8") if met else Color("ffd166"))
				_mission_cost_lbl.visible = true
				_mission_cost_lbl.text = "OBJECTIVE READY TO CLAIM" if met else "STORY OBJECTIVE"
				_mission_cost_lbl.add_theme_color_override("font_color", Color("62f5a8") if met else Color("ffd166"))
				_mission_warn_lbl.visible = false
				_mission_steps_box.visible = false
				_mission_cancel_btn.visible = false
				_mission_title_lbl.text = "%s — %s: %s" % [str(act_d.get("title", "")), str(ch_d.get("title", "")), str(ch_d.get("objective_hint", ""))]
				_mission_primary_btn.text = "CLAIM CHAPTER REWARD" if met else "OPEN STORY ARCS"
				_mission_primary_btn.disabled = false
				return
		_mission_story_arc_id = ""
		_mission_story_choice_id = ""
		_mission_action = "browse_jobs"
		_mission_card_sb.border_color = Color(0.45, 0.85, 0.88, 0.72)
		_mission_badge_lbl.text = "NO ACTIVE MISSION"
		_mission_badge_lbl.add_theme_color_override("font_color", Color("8de4dd"))
		_mission_cost_lbl.visible = false
		_mission_cost_lbl.text = "CARGO PROVIDED ($0 — DO NOT BUY)"
		_mission_cost_lbl.add_theme_color_override("font_color", Color("62f5a8"))
		_mission_warn_lbl.visible = false
		_mission_steps_box.visible = false
		_mission_cancel_btn.visible = false
		_mission_title_lbl.text = "Choose local work, or open Spot Market to buy and sell with your own credits."
		_mission_title_lbl.visible = not _ceres_career_label.visible
		_mission_primary_btn.text = "BROWSE LOCAL JOBS"
		_mission_primary_btn.disabled = false
		return
	_mission_story_arc_id = ""
	_mission_story_choice_id = ""

	var cid := str(active_ctr.get("contract_id", ""))
	_mission_contract_id = cid
	var card: Dictionary = active_ctr.get("card", {}) if active_ctr.get("card") is Dictionary else {}
	var crg: Dictionary = card.get("cargo", {}) if card.get("cargo") is Dictionary else {}
	var src_sid := str(active_ctr.get("source_station_id", ""))
	var dst_sid := str(active_ctr.get("dest_station_id", ""))
	var src_nm := _pretty_station(src_sid)
	var dst_nm := _pretty_station(dst_sid)
	var comm_nm := str(crg.get("commodity_name", _humanize_token(str(active_ctr.get("commodity_id", "cargo")))))
	var qty_kg := float(crg.get("quantity_kg", active_ctr.get("mass_kg", active_ctr.get("quantity_kg", 0.0))))
	var loaded_kg := float(active_ctr.get("loaded_kg", crg.get("loaded_kg", 0.0)))
	var reward_cr := float(active_ctr.get("reward_cr", 0.0))
	var loaded := loaded_kg >= qty_kg - 0.001
	var at_pickup := (not dock_st.is_empty() and dock_st == src_sid)
	var at_dropoff := (not dock_st.is_empty() and dock_st == dst_sid)
	var next_sid := dst_sid if loaded else src_sid
	var next_body := _station_parent_body(next_sid)
	var is_remote := (not next_body.is_empty() and not ship_body.is_empty() and next_body != ship_body)

	_mission_card_sb.border_color = Color(1.0, 0.72, 0.30, 0.90) if is_remote else Color(0.38, 0.96, 0.66, 0.85)
	_mission_badge_lbl.text = "ACTIVE MISSION · FREIGHT CONTRACT"
	_mission_badge_lbl.add_theme_color_override("font_color", Color("ffb84d") if is_remote else Color("62f5a8"))
	_mission_cost_lbl.visible = true
	_mission_cost_lbl.text = "CARGO PROVIDED ($0 — DO NOT BUY)"
	_mission_cost_lbl.add_theme_color_override("font_color", Color("62f5a8"))
	_mission_title_lbl.text = "Haul %.0f kg %s: %s → %s · +%.0f Cr" % [qty_kg, comm_nm, src_nm, dst_nm, reward_cr]
	if is_remote:
		_mission_warn_lbl.visible = true
		_mission_warn_lbl.text = "Different system: Next stop (%s) is in %s — you are at %s. Cancel to pick a local %s job." % [
			_pretty_station(next_sid), next_body.to_upper(), ship_body.to_upper(), ship_body.to_upper()
		]
	else:
		_mission_warn_lbl.visible = false
	_mission_steps_box.visible = true
	if _mission_step_lbls.size() == 4:
		var s2_done := loaded or at_pickup
		var s3_done := loaded
		_mission_step_lbls[0].text = "[DONE] 1. Job accepted"
		_mission_step_lbls[1].text = "%s 2. Dock at %s" % ["[DONE]" if s2_done else "[NEXT]", src_nm]
		_mission_step_lbls[2].text = "%s 3. Load %.0f kg %s ($0)" % ["[DONE]" if s3_done else ("[NEXT]" if at_pickup else "[    ]"), qty_kg, comm_nm]
		_mission_step_lbls[3].text = "%s 4. Deliver at %s (+%.0f Cr)" % ["[NEXT]" if loaded else "[    ]", dst_nm, reward_cr]
	_mission_cancel_btn.visible = true
	_mission_primary_btn.disabled = false
	if not loaded and at_pickup:
		_mission_action = "load"
		_mission_primary_btn.text = "LOAD %.0f KG CARGO" % qty_kg
	elif not loaded:
		_mission_action = "plot_pickup"
		_mission_primary_btn.text = "PLOT COURSE TO PICKUP"
	elif at_dropoff:
		_mission_action = "deliver"
		_mission_primary_btn.text = "DELIVER CARGO (+%.0f Cr)" % reward_cr
	elif str(ap.get("dest_station_id", "")) == dst_sid and str(ap.get("status", "")) in ["APPROVED", "QUEUED", "EXECUTING", "HOLDING"]:
		_mission_action = ""
		_mission_primary_btn.text = "EN ROUTE TO DROPOFF"
		_mission_primary_btn.disabled = true
	else:
		_mission_action = "plot_dropoff"
		_mission_primary_btn.text = "PLOT COURSE TO DROPOFF"


func select_contract(contract_id: String) -> void:
	var idx := _contract_ids.find(contract_id)
	if idx < 0 and _contract_scope == "local":
		set_contract_scope("all")
		idx = _contract_ids.find(contract_id)
	if idx >= 0 and _contract_opt != null:
		_contract_opt.select(idx)
		_refresh_trade_controls()


func contract_option_ids() -> Array[String]:
	return _contract_ids.duplicate()


func selected_standing_series_id() -> String:
	if _standing_opt == null or _standing_opt.selected < 0 or _standing_opt.selected >= _standing_ids.size():
		return ""
	return _standing_ids[_standing_opt.selected]


func standing_series_ids() -> Array[String]:
	return _standing_ids.duplicate()


func selected_bounty_id() -> String:
	if _bounty_opt == null or _bounty_opt.selected < 0 or _bounty_opt.selected >= _bounty_ids.size():
		return ""
	return _bounty_ids[_bounty_opt.selected]


func bounty_ids() -> Array[String]:
	return _bounty_ids.duplicate()


func contract_card_text() -> String:
	var parts: Array[String] = []
	for rl in _contract_card_rows:
		if rl != null and rl.visible:
			parts.push_back(rl.text)
	if _contract_pay_detail_lbl != null and _contract_pay_detail_lbl.visible:
		parts.push_back(_contract_pay_detail_lbl.text)
	if _contract_return_lbl != null and _contract_return_row != null and _contract_return_row.visible:
		parts.push_back(_contract_return_lbl.text)
	return "\n".join(parts)


func market_detail_text() -> String:
	return _market_detail_lbl.text if _market_detail_lbl != null else ""


func destination_option_ids() -> Array[String]:
	return _dest_ids.duplicate()


func berth_option_ids() -> Array[String]:
	return _berth_ids.duplicate()


func controllable_ship_ids() -> Array[String]:
	return _ship_ids.duplicate()


func _sync_ship_selector() -> void:
	if _ship_select == null:
		return
	var cur_sid := str(_state.get("ship_id", ""))
	var raw_ships: Variant = _state.get("available_ships", [])
	var rows: Array = []
	if raw_ships is Array:
		for item in (raw_ships as Array):
			if item is Dictionary and bool((item as Dictionary).get("controllable", true)):
				rows.push_back(item as Dictionary)
	if _fleet_summary_lbl != null:
		var fleet_parts: Array[String] = []
		for r_f in rows:
			var rfd: Dictionary = r_f
			if bool(rfd.get("is_npc", false)):
				continue
			var r_sid := str(rfd.get("ship_id", ""))
			var loc_s := _pretty_station(str(rfd.get("docked_station_id", ""))) if not str(rfd.get("docked_station_id", "")).is_empty() else "In Orbit"
			var fuel_k := float(rfd.get("main_fuel_kg", 0.0))
			fleet_parts.push_back("%s%s (%s, %.0f kg fuel)" % [
				"*" if r_sid == cur_sid else "",
				str(rfd.get("display_name", _humanize_token(r_sid))),
				loc_s,
				fuel_k,
			])
		_fleet_summary_lbl.text = "MY FLEET (%d): %s" % [fleet_parts.size(), " | ".join(fleet_parts)] if not fleet_parts.is_empty() else "MY FLEET: 1 active ship"
	_sync_fleet_overview_cards(rows, cur_sid)
	if rows.is_empty() and not cur_sid.is_empty() and bool(_state.get("ship_visible", false)):
		rows.push_back({
			"ship_id": cur_sid,
			"display_name": _humanize_token(cur_sid),
			"hull_id": "",
			"fidelity": str(_state.get("fidelity", "ACTIVE")),
			"controllable": true,
		})
	var sig_parts := PackedStringArray()
	for r in rows:
		sig_parts.push_back("%s|%s|%s" % [str(r.get("ship_id", "")), str(r.get("hull_id", "")), str(r.get("fidelity", ""))])
	var new_sig := ";".join(sig_parts)
	if new_sig != _ship_list_sig:
		_ship_list_sig = new_sig
		_ship_ids.clear()
		_ship_select.clear()
		if rows.is_empty():
			_ship_select.add_item("No Controllable Ships")
			_ship_select.disabled = true
			return
		_ship_select.disabled = false
		for r in rows:
			var sid := str(r.get("ship_id", ""))
			var disp := str(r.get("display_name", _humanize_token(sid)))
			var hull := _humanize_token(str(r.get("hull_id", "")))
			var fid := _humanize_token(str(r.get("fidelity", "")))
			var lbl := disp
			if not hull.is_empty():
				lbl += " · " + hull
			if not fid.is_empty():
				lbl += " (%s)" % fid
			_ship_ids.push_back(sid)
			_ship_select.add_item(lbl)
	var sel_i := _ship_ids.find(cur_sid)
	if sel_i >= 0 and _ship_select.selected != sel_i:
		_ship_select.select(sel_i)


func _sync_fleet_toggle_label(ship_count: int, is_open: bool) -> void:
	if _fleet_toggle_btn == null:
		return
	if ship_count > 0:
		_fleet_toggle_btn.text = "MY FLEET OVERVIEW (%d ship%s) [%s]" % [ship_count, "" if ship_count == 1 else "s", "-" if is_open else "+"]
	else:
		_fleet_toggle_btn.text = "MY FLEET OVERVIEW [%s]" % ("-" if is_open else "+")


func _sync_fleet_overview_cards(rows: Array, cur_sid: String) -> void:
	if _fleet_cards_grid == null:
		return
	var player_rows: Array[Dictionary] = []
	for item in rows:
		if item is Dictionary:
			var rfd: Dictionary = item
			if bool(rfd.get("is_npc", false)):
				continue
			player_rows.push_back(rfd)
	var is_open := _fleet_overview_box != null and _fleet_overview_box.visible
	_sync_fleet_toggle_label(player_rows.size(), is_open)
	if _fleet_readout_lbl != null:
		if player_rows.is_empty():
			_fleet_readout_lbl.text = "Sign in to view controllable ships, fuel reserves, active jobs & charters."
		else:
			var active_ch := 0
			var alert_cnt := 0
			for pr in player_rows:
				if str(pr.get("active_charter_status", "") if pr.get("active_charter_status") != null else "") == "ACTIVE":
					active_ch += 1
				var att := str(pr.get("attention_level", "OK") if pr.get("attention_level") != null else "OK").to_upper()
				if att != "OK" and not att.is_empty():
					alert_cnt += 1
			var alert_suffix := (" · %d need attention" % alert_cnt) if alert_cnt > 0 else ""
			_fleet_readout_lbl.text = "%d controllable ship%s · %d charter active%s" % [
				player_rows.size(),
				"" if player_rows.size() == 1 else "s",
				active_ch,
				alert_suffix,
			]
	var sig_p := PackedStringArray([cur_sid, "%.2f" % ui_font_scale])
	for pr in player_rows:
		sig_p.push_back("%s|%s|%s|%s|%s|%s|%s|%s|%s|%s" % [
			str(pr.get("ship_id", "")),
			str(pr.get("hull_id", "") if pr.get("hull_id") != null else ""),
			str(pr.get("docked_station_id", "") if pr.get("docked_station_id") != null else ""),
			str(pr.get("active_plan_status", "") if pr.get("active_plan_status") != null else ""),
			str(pr.get("active_charter_status", "") if pr.get("active_charter_status") != null else ""),
			str(pr.get("active_contract_id", "") if pr.get("active_contract_id") != null else ""),
			str(roundi(float(pr.get("main_fuel_kg", 0.0)))),
			str(roundi(float(pr.get("cargo_mass_kg", 0.0)))),
			str(roundi(float(pr.get("hull_integrity", 1.0)) * 100.0)),
			str(pr.get("attention_level", "OK") if pr.get("attention_level") != null else "OK"),
		])
	var new_csig := ";".join(sig_p)
	if new_csig == _fleet_cards_sig and _fleet_cards_grid.get_child_count() == player_rows.size():
		return
	_fleet_cards_sig = new_csig
	for child in _fleet_cards_grid.get_children():
		_fleet_cards_grid.remove_child(child)
		child.queue_free()
	var hdr_sz := int(round(13.0 * ui_font_scale))
	var sm_sz := int(round(11.0 * ui_font_scale))
	var btn_sz := int(round(12.0 * ui_font_scale))
	for pr in player_rows:
		var sid := str(pr.get("ship_id", ""))
		var is_cur := sid == cur_sid
		var disp := str(pr.get("display_name", _humanize_token(sid)))
		var hull_s := _humanize_token(str(pr.get("hull_id", "") if pr.get("hull_id") != null else "ship"))
		var attn := str(pr.get("attention_level", "OK") if pr.get("attention_level") != null else "OK").to_upper()
		if attn.is_empty():
			attn = "OK"
		var card := PanelContainer.new()
		card.name = "PuFleetCard_%s" % sid
		var csb := StyleBoxFlat.new()
		csb.bg_color = Color(0.03, 0.08, 0.14, 0.94) if is_cur else Color(0.02, 0.05, 0.10, 0.92)
		if is_cur:
			csb.border_color = Color(0.38, 0.96, 0.66, 0.85)
		elif attn == "ALERT":
			csb.border_color = Color(1.0, 0.45, 0.38, 0.88)
		elif attn == "WARN":
			csb.border_color = Color(1.0, 0.72, 0.30, 0.85)
		else:
			csb.border_color = Color(0.32, 0.72, 0.88, 0.45)
		csb.set_border_width_all(1)
		csb.border_width_left = 4
		csb.set_content_margin_all(7)
		card.add_theme_stylebox_override("panel", csb)
		_fleet_cards_grid.add_child(card)

		var cv := VBoxContainer.new()
		cv.add_theme_constant_override("separation", 3)
		card.add_child(cv)

		var top_r := HFlowContainer.new()
		top_r.add_theme_constant_override("h_separation", 8)
		top_r.add_theme_constant_override("v_separation", 2)
		cv.add_child(top_r)

		var title_l := Label.new()
		title_l.text = "%s · %s" % [disp, hull_s if not hull_s.is_empty() else "Ship"]
		title_l.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		title_l.add_theme_font_override("font", ExpanseTheme.mono_bold())
		title_l.add_theme_font_size_override("font_size", hdr_sz)
		title_l.add_theme_color_override("font_color", Color("eef4ff"))
		top_r.add_child(title_l)

		var badge_l := Label.new()
		badge_l.text = "[ACTIVE BRIDGE]" if is_cur else ("[%s]" % attn)
		badge_l.add_theme_font_override("font", ExpanseTheme.mono_bold())
		badge_l.add_theme_font_size_override("font_size", sm_sz)
		var b_col := Color("62f5a8") if is_cur else (Color("ff8066") if attn == "ALERT" else (Color("ffb84d") if attn == "WARN" else Color("8de4dd")))
		badge_l.add_theme_color_override("font_color", b_col)
		top_r.add_child(badge_l)

		var dock_id := str(pr.get("docked_station_id", "") if pr.get("docked_station_id") != null else "")
		var dock_nm := str(pr.get("docked_station_name", "") if pr.get("docked_station_name") != null else "")
		var plan_st := str(pr.get("active_plan_status", "IDLE") if pr.get("active_plan_status") != null else "IDLE").to_upper()
		var plan_dst := str(pr.get("active_plan_dest_name", "") if pr.get("active_plan_dest_name") != null else "")
		var pbody := str(pr.get("primary_body_id", "ceres") if pr.get("primary_body_id") != null else "ceres")
		var loc_txt := ""
		if not dock_id.is_empty():
			loc_txt = "Docked @ %s" % (dock_nm if not dock_nm.is_empty() else _pretty_station(dock_id))
		elif not plan_dst.is_empty() and plan_st != "IDLE":
			loc_txt = "En route -> %s" % plan_dst
		else:
			loc_txt = "Orbiting %s" % _humanize_token(pbody)
		var loc_l := Label.new()
		loc_l.text = loc_txt
		loc_l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		loc_l.add_theme_font_size_override("font_size", sm_sz)
		loc_l.add_theme_color_override("font_color", Color("8de4dd"))
		cv.add_child(loc_l)

		var fuel_kg := float(pr.get("main_fuel_kg", 0.0))
		var fuel_cap := maxf(1.0, float(pr.get("main_fuel_cap_kg", 600.0)))
		var fuel_pct := clampi(int(round((fuel_kg / fuel_cap) * 100.0)), 0, 100)
		var cargo_kg := float(pr.get("cargo_mass_kg", 0.0))
		var cargo_cap := float(pr.get("cargo_cap_kg", 2000.0))
		var hull_pct := clampi(int(round(float(pr.get("hull_integrity", 1.0)) * 100.0)), 0, 100)
		var vit_l := Label.new()
		vit_l.text = "Fuel %.0f/%.0f kg (%d%%) · Cargo %.0f/%.0f kg · Hull %d%%" % [fuel_kg, fuel_cap, fuel_pct, cargo_kg, cargo_cap, hull_pct]
		vit_l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		vit_l.add_theme_font_override("font", ExpanseTheme.mono_font())
		vit_l.add_theme_font_size_override("font_size", sm_sz)
		vit_l.add_theme_color_override("font_color", Color("b8d7ee"))
		cv.add_child(vit_l)

		var ctr_title := str(pr.get("active_contract_title", "") if pr.get("active_contract_title") != null else "")
		var ch_st := str(pr.get("active_charter_status", "") if pr.get("active_charter_status") != null else "").to_upper()
		var ch_md := str(pr.get("active_charter_mode", "") if pr.get("active_charter_mode") != null else "")
		var job_txt := "Idle — no active job"
		if not ctr_title.is_empty():
			job_txt = "Job: %s" % ctr_title
		elif ch_st == "ACTIVE":
			job_txt = "Charter: %s" % _humanize_token(ch_md if not ch_md.is_empty() else "ACTIVE")
		var job_l := Label.new()
		job_l.text = job_txt
		job_l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		job_l.add_theme_font_size_override("font_size", sm_sz)
		job_l.add_theme_color_override("font_color", Color("9ab6d1"))
		cv.add_child(job_l)

		var act_r := HFlowContainer.new()
		act_r.add_theme_constant_override("h_separation", 6)
		act_r.add_theme_constant_override("v_separation", 4)
		cv.add_child(act_r)

		var sw_btn := Button.new()
		sw_btn.name = "TakeBridgeBtn_%s" % sid
		sw_btn.text = "ON BRIDGE" if is_cur else "TAKE BRIDGE"
		sw_btn.disabled = is_cur
		sw_btn.add_theme_font_size_override("font_size", btn_sz)
		sw_btn.add_theme_color_override("font_color", Color("8de4dd") if is_cur else Color("62f5a8"))
		sw_btn.pressed.connect(func() -> void: ship_switch_requested.emit(sid))
		act_r.add_child(sw_btn)

		var ch_btn := Button.new()
		ch_btn.name = "CharterShipBtn_%s" % sid
		ch_btn.text = "CHARTER"
		ch_btn.tooltip_text = "Switch bridge to %s and prepare Fleet Charter assignment below" % disp
		ch_btn.add_theme_font_size_override("font_size", btn_sz)
		ch_btn.add_theme_color_override("font_color", Color("ffb84d"))
		ch_btn.pressed.connect(func() -> void:
			if sid != str(_state.get("ship_id", "")):
				ship_switch_requested.emit(sid)
			if _workspace_view_mode == "PLANNER":
				set_workspace_view_mode("SPLIT")
			if _charter_mode_opt != null:
				_charter_mode_opt.grab_focus()
			set_feedback("Charter controls focused for %s — pick mode & click START CHARTER." % disp, false)
		)
		act_r.add_child(ch_btn)
		if not _mobile_decks.is_empty():
			_make_mobile_targets(card)


func selected_station_pose_m() -> Vector2:
	var poses: Dictionary = _state.get("station_poses", {}) if _state.get("station_poses") is Dictionary else {}
	if not _dest_station_id.is_empty() and poses.has(_dest_station_id) and poses[_dest_station_id] is Dictionary:
		var parr: Array = (poses[_dest_station_id] as Dictionary).get("position_m", [])
		if parr.size() >= 2:
			return Vector2(float(parr[0]), float(parr[1]))
	var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	var stations: Dictionary = cat.get("stations", {}) if cat.get("stations") is Dictionary else {}
	var bodies: Dictionary = cat.get("bodies", {}) if cat.get("bodies") is Dictionary else {}
	var st_d: Dictionary = stations.get(_dest_station_id, {}) if stations.get(_dest_station_id) is Dictionary else {}
	if st_d.is_empty():
		return Vector2.ZERO
	var pbody_id := str(st_d.get("parent_body_id", "ceres"))
	var mu := float((bodies.get(pbody_id, {}) as Dictionary).get("gm_m3_s2", 0.0))
	return _station_orbit_pos_2d(st_d, mu, float(_state.get("sim_time_s", 0.0)))


func _select_station_and_berth(station_id: String, berth_id: String = "") -> void:
	var prev_sid := _dest_station_id
	var prev_bid := _dest_berth_id
	_mobile_map_selection = ""
	_dest_station_id = station_id
	if _dest_select != null:
		var found_i := _dest_ids.find(station_id)
		if found_i >= 0 and _dest_select.selected != found_i:
			_dest_select.select(found_i)
	_rebuild_berth_options(berth_id)
	_refresh_cross_body_gate()
	_refresh_service_label()
	if _dest_station_id != prev_sid or _dest_berth_id != prev_bid:
		destination_selected.emit(_dest_station_id, _dest_berth_id)
	if _map_canvas != null:
		_map_canvas.queue_redraw()
	_update_mobile_map_info()


func _rebuild_berth_options(preferred_berth: String = "") -> void:
	var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	var stations: Dictionary = cat.get("stations", {}) if cat.get("stations") is Dictionary else {}
	var st_dict: Dictionary = stations.get(_dest_station_id, {}) if stations.get(_dest_station_id) is Dictionary else {}
	var ports: Array = Array(st_dict.get("ports", []))
	_berth_ids.clear()
	if _berth_select != null:
		_berth_select.clear()
	for p in ports:
		if p is Dictionary:
			var bid := str((p as Dictionary).get("berth_id", ""))
			if not bid.is_empty():
				_berth_ids.push_back(bid)
				if _berth_select != null:
					_berth_select.add_item(_humanize_token(bid))
	var chosen := preferred_berth.strip_edges()
	if chosen.is_empty() and _dest_berth_id in _berth_ids:
		chosen = _dest_berth_id
	if (chosen.is_empty() or not (chosen in _berth_ids)) and not _berth_ids.is_empty():
		chosen = _berth_ids[0]
	_dest_berth_id = chosen
	if _berth_select != null:
		var idx := _berth_ids.find(chosen)
		if idx >= 0:
			_berth_select.select(idx)
		_berth_select.disabled = _berth_ids.is_empty()


func _refresh_catalogue_selectors(dock_st: String) -> void:
	var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	var stations: Dictionary = cat.get("stations", {}) if cat.get("stations") is Dictionary else {}
	var pbody_id := _frame_primary_body(str(_state.get("frame_id", "BCI:ceres")))

	var local_ids: Array[String] = []
	var remote_ids: Array[String] = []
	for sid in stations.keys():
		var sd: Dictionary = stations[sid]
		if not bool(sd.get("public_visible", true)):
			continue
		if str(sd.get("parent_body_id", "")) == pbody_id:
			local_ids.push_back(str(sid))
		else:
			remote_ids.push_back(str(sid))
	local_ids.sort()
	remote_ids.sort()
	var ordered: Array[String] = []
	ordered.append_array(local_ids)
	ordered.append_array(remote_ids)
	var sig := pbody_id + "|" + ",".join(ordered) + "|" + str(cat.get("hash", ""))
	if sig != _dest_list_sig:
		_dest_list_sig = sig
		_dest_ids = ordered
		if _dest_select != null:
			_dest_select.clear()
			for sid in ordered:
				var sd: Dictionary = stations[sid]
				var sb := str(sd.get("parent_body_id", ""))
				var sname := str(sd.get("name", sid))
				var el: Dictionary = sd.get("elements", {})
				var a_km := float(el.get("a_m", 0.0)) / 1000.0
				var lbl := "%s (%.0f km)" % [sname, a_km]
				if sb != pbody_id:
					lbl = "[%s] %s" % [sb.to_upper(), sname]
				_dest_select.add_item(lbl)

	if ordered.is_empty():
		return
	var reselected := false
	# Preserve explicit selection when still present; auto-pick alternate same-body station on initial load or arrival at the selected station
	if _dest_station_id.is_empty() or not (_dest_station_id in _dest_ids):
		var pick := ""
		for sid in local_ids:
			if sid != dock_st:
				pick = sid
				break
		if pick.is_empty():
			pick = ordered[0]
		_select_station_and_berth(pick, "")
		reselected = true
	elif not dock_st.is_empty() and dock_st != _last_auto_dock_id and _dest_station_id == dock_st:
		for sid in local_ids:
			if sid != dock_st:
				_select_station_and_berth(sid, "")
				reselected = true
				break
	else:
		_rebuild_berth_options(_dest_berth_id)
		_refresh_cross_body_gate()
	if not reselected and not _dest_station_id.is_empty() and str(_state.get("inspected_station_id", "")) != _dest_station_id:
		destination_selected.emit(_dest_station_id, _dest_berth_id)


func _refresh_cross_body_gate() -> void:
	var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	var stations: Dictionary = cat.get("stations", {}) if cat.get("stations") is Dictionary else {}
	var pbody_id := _frame_primary_body(str(_state.get("frame_id", "BCI:ceres")))
	var st_dict: Dictionary = stations.get(_dest_station_id, {}) if stations.get(_dest_station_id) is Dictionary else {}
	var dest_body := str(st_dict.get("parent_body_id", ""))
	var cross_body := (not dest_body.is_empty()) and dest_body != pbody_id
	if _cross_body_lbl != null:
		_cross_body_lbl.visible = cross_body
		if cross_body:
			var cs: Dictionary = _state.get("comms_summary", {}) if _state.get("comms_summary") is Dictionary else {}
			var lt_txt := ""
			if cs.has("one_way_delay_s") and str(cs.get("target_id", "")) == _dest_station_id:
				lt_txt = " · 1-way LT %.1f s" % float(cs.get("one_way_delay_s", 0.0))
			_cross_body_lbl.text = "INTERPLANETARY (%s) · %s -> %s (%s)%s" % [
				_arrival_mode,
				pbody_id.to_upper(),
				str(st_dict.get("name", _dest_station_id)),
				dest_body.to_upper(),
				lt_txt,
			]
	if _plot_btn != null:
		_plot_btn.disabled = _dest_station_id.is_empty()
	if _hail_btn != null:
		_hail_btn.disabled = _dest_station_id.is_empty()


func _refresh_service_label() -> void:
	if _dock_lbl == null:
		return
	var dock_st := str(_state.get("docked_station_id", ""))
	var stk: Dictionary = _state.get("station_stock", {})
	var insp_svc: Dictionary = _state.get("inspected_station_services", {}) if _state.get("inspected_station_services") is Dictionary else {}
	var insp_sid := str(_state.get("inspected_station_id", _dest_station_id))
	var insp_stk: Dictionary = insp_svc.get("stock", {}) if insp_svc.get("stock") is Dictionary else {}
	var service_map: Dictionary = _state.get("station_services_by_id", {})
	var projects: Dictionary = {}
	for service: Dictionary in [insp_svc, service_map.get(dock_st, {})]:
		for project: Dictionary in service.get("station_projects", []):
			projects[project.get("project_id", "")] = "%s — %s" % [project.get("title", ""), project.get("summary", "")]
	var notice := "\n".join(PackedStringArray(projects.values()))
	for label: Label in [_station_projects_lbl, _mobile_trade_projects_lbl]:
		if label != null:
			label.text = notice
			label.visible = not notice.is_empty()
	var focus_svc: Dictionary = service_map.get(dock_st, {}) if (not dock_st.is_empty() and service_map.get(dock_st, {}) is Dictionary) else insp_svc
	var hub_v: Variant = focus_svc.get("hub_bulletin")
	var hub_text := ""
	if hub_v is Dictionary and bool((hub_v as Dictionary).get("ok", false)):
		var hub: Dictionary = hub_v
		var tr_h: Dictionary = hub.get("traffic", {}) if hub.get("traffic") is Dictionary else {}
		var h_lines: PackedStringArray = [
			"PORT HUB · %s (%s) · Traffic: %s (%d docked, %d inbound)" % [
				str(hub.get("station_name", "")),
				str(hub.get("hub_name", "")),
				str(tr_h.get("traffic_level", "QUIET")),
				int(tr_h.get("docked_count", 0)),
				int(tr_h.get("inbound_count", 0)),
			],
			str(hub.get("character_greeting", "")),
		]
		var news_arr: Array = Array(hub.get("news_items", []))
		for ni_i in range(mini(3, news_arr.size())):
			var ni: Variant = news_arr[ni_i]
			if ni is Dictionary:
				var ni_d: Dictionary = ni
				var det := str(ni_d.get("detail", "")).strip_edges()
				var suffix := (" — " + det) if not det.is_empty() else ""
				h_lines.append("[%s] %s%s" % [str(ni_d.get("kind", "NEWS")), str(ni_d.get("headline", "")), suffix])
		hub_text = "\n".join(h_lines)
	for hlabel: Label in [_hub_bulletin_lbl, _mobile_hub_bulletin_lbl]:
		if hlabel != null:
			hlabel.text = hub_text
			hlabel.visible = not hub_text.is_empty()
	if not dock_st.is_empty():
		var msg := ""
		var dock_svc: Dictionary = service_map.get(dock_st, {}) if service_map.get(dock_st, {}) is Dictionary else {}
		var dock_role := str(dock_svc.get("economic_role", ""))
		var dock_ind: Dictionary = dock_svc.get("industry_status", {}) if dock_svc.get("industry_status", {}) is Dictionary else {}
		var halted_arr: Array = Array(dock_ind.get("halted_services", []))
		var blocked_arr: Array = Array(dock_ind.get("blocked_inputs", []))
		var role_tag := (" [%s]" % dock_role) if not dock_role.is_empty() else ""
		var warn_bits: Array[String] = []
		if not halted_arr.is_empty():
			var h_names: Array[String] = []
			for hs in halted_arr:
				h_names.append(_humanize_token(str(hs)))
			warn_bits.append("Halted: %s" % ", ".join(h_names))
		if not blocked_arr.is_empty():
			var b_names: Array[String] = []
			for bi in blocked_arr:
				b_names.append(_humanize_token(str(bi)))
			warn_bits.append("Waiting on: %s" % ", ".join(b_names))
		var warn_tag := (" · %s" % " · ".join(warn_bits)) if not warn_bits.is_empty() else ""
		if not stk.is_empty():
			msg = "DOCKED @ %s%s · Stock: Fuel %.0f kg · RCS %.0f kg · Parts %.0f%s" % [
				_pretty_station(dock_st),
				role_tag,
				float(stk.get("main_fuel_kg", 0.0)),
				float(stk.get("rcs_fuel_kg", 0.0)),
				float(stk.get("repair_units", 0.0)),
				warn_tag,
			]
		else:
			msg = "DOCKED @ %s%s · Finite depot stock ready%s" % [_pretty_station(dock_st), role_tag, warn_tag]
		if not insp_sid.is_empty() and insp_sid != dock_st and not insp_stk.is_empty():
			msg += "  |  Dest: %s (%s) — Fuel %.0f kg · RCS %.0f kg" % [
				_pretty_station(insp_sid),
				_humanize_token(_dest_berth_id),
				float(insp_stk.get("main_fuel_kg", 0.0)),
				float(insp_stk.get("rcs_fuel_kg", 0.0)),
			]
		_dock_lbl.text = msg
	elif not insp_sid.is_empty() and not insp_stk.is_empty():
		_dock_lbl.text = "IN ORBIT · Selected %s (%s): Fuel %.0f kg · RCS %.0f kg · Parts %.0f (dock to transfer)" % [
			_pretty_station(insp_sid),
			_humanize_token(_dest_berth_id),
			float(insp_stk.get("main_fuel_kg", 0.0)),
			float(insp_stk.get("rcs_fuel_kg", 0.0)),
			float(insp_stk.get("repair_units", 0.0)),
		]
	else:
		_dock_lbl.text = "IN ORBIT · Select a destination station/berth from the catalogue; dock to transfer propellant"


func _refresh_trade_controls() -> void:
	if _cargo_lbl == null:
		return
	var dock_st := str(_state.get("docked_station_id", ""))
	var cargo_d: Dictionary = _state.get("cargo", {}) if _state.get("cargo") is Dictionary else {}
	var c_sum: Dictionary = _state.get("cargo_summary", {}) if _state.get("cargo_summary") is Dictionary else {}
	var cargo_kg := float(cargo_d.get("cargo_mass_kg", c_sum.get("cargo_mass_kg", _state.get("cargo_mass_kg", 0.0))))
	var cap_kg := float(cargo_d.get("cargo_cap_kg", c_sum.get("cargo_cap_kg", _state.get("cargo_cap_kg", 2000.0))))
	var wallet_cr := float(cargo_d.get("wallet_cr", c_sum.get("wallet_cr", _state.get("wallet_cr", 0.0))))

	var ctrs: Array = Array(_state.get("contracts", []))
	var ship_body := _frame_primary_body(str(_state.get("frame_id", "BCI:ceres"))).to_lower()
	var my_ship := str(_state.get("ship_id", ""))
	var local_ctrs: Array = []
	for c_var in ctrs:
		if c_var is Dictionary:
			var cd_l: Dictionary = c_var
			var src_b := _station_parent_body(str(cd_l.get("source_station_id", "")))
			var dst_b := _station_parent_body(str(cd_l.get("dest_station_id", "")))
			if _is_contract_mine(cd_l, my_ship) or (src_b.is_empty() and dst_b.is_empty()) or src_b == ship_body or dst_b == ship_body:
				local_ctrs.push_back(cd_l)
	var use_all := (_contract_scope == "all") or local_ctrs.is_empty()
	var vis_ctrs: Array = ctrs if use_all else local_ctrs
	if _ctr_scope_local_btn != null:
		_ctr_scope_local_btn.text = "LOCAL JOBS (%d)" % local_ctrs.size()
		_ctr_scope_local_btn.button_pressed = (_contract_scope == "local")
	if _ctr_scope_all_btn != null:
		_ctr_scope_all_btn.text = "ALL SOL (%d)" % ctrs.size()
		_ctr_scope_all_btn.button_pressed = (_contract_scope == "all")
	if _ctr_scope_note_lbl != null:
		if _contract_scope == "local" and local_ctrs.is_empty() and not ctrs.is_empty():
			_ctr_scope_note_lbl.text = "No %s jobs — showing all Sol" % _humanize_token(ship_body)
		elif _contract_scope == "local":
			_ctr_scope_note_lbl.text = "Showing %s jobs" % _humanize_token(ship_body)
		else:
			_ctr_scope_note_lbl.text = "Showing all Sol jobs"

	var sig_parts: Array[String] = [_contract_scope, ship_body, dock_st]
	for c_var in vis_ctrs:
		if c_var is Dictionary:
			var cd: Dictionary = c_var
			sig_parts.push_back("%s:%s:%s:%s:%s:%s:%s" % [
				cd.get("contract_id", ""), cd.get("status", ""), cd.get("loaded_kg", 0),
				cd.get("delivered_kg", 0), cd.get("deadline_ns", ""),
				cd.get("contract_type", ""), cd.get("standing_run_index", 0),
			])
	var new_sig := "|".join(sig_parts)
	if new_sig != _contracts_sig and _contract_opt != null:
		_contracts_sig = new_sig
		var prev_cid := selected_contract_id()
		_contract_opt.clear()
		_contract_ids.clear()
		for c_var in vis_ctrs:
			if c_var is Dictionary:
				var cd: Dictionary = c_var
				var cid := str(cd.get("contract_id", ""))
				_contract_ids.push_back(cid)
				var ctype := str(cd.get("contract_type", "FREIGHT")).to_upper()
				var mkind := str(cd.get("mission_kind", "CARGO")).to_upper()
				var type_tag := _humanize_token(ctype).to_upper()
				if ctype == "STANDING" and int(cd.get("standing_total_runs", 0)) > 0:
					type_tag = "STANDING %d/%d" % [int(cd.get("standing_run_index", 1)), int(cd.get("standing_total_runs", 3))]
				elif ctype == "FREIGHT" and not mkind.is_empty() and mkind != "CARGO":
					type_tag = _humanize_token(mkind).to_upper()
				var st_s := str(cd.get("status", "OFFERED"))
				var qty_k := float(cd.get("mass_kg", cd.get("quantity_kg", 0.0)))
				var rew_c := float(cd.get("reward_cr", 0.0))
				var deadline_s := float(str(cd.get("deadline_ns", "0"))) / 1e9
				var due := " · Due T+%s" % _fmt_duration(deadline_s) if deadline_s > 0.0 else ""
				_contract_opt.add_item("[%s · %s] %.0f kg · %.0f Cr%s · %s → %s" % [
					type_tag,
					_humanize_token(st_s).to_upper(),
					qty_k,
					rew_c,
					due,
					_pretty_station(str(cd.get("source_station_id", ""))),
					_pretty_station(str(cd.get("dest_station_id", ""))),
				])
		var keep_i := _contract_ids.find(prev_cid)
		if keep_i >= 0:
			_contract_opt.select(keep_i)
		elif not _contract_ids.is_empty():
			_contract_opt.select(0)
	_refresh_active_mission_card()
	if _story_arc_lbl != null:
		var sa_v: Variant = _state.get("story_arcs", {})
		if sa_v is Dictionary and not (sa_v as Dictionary).is_empty():
			var act_v: Variant = (sa_v as Dictionary).get("active_arc", {})
			if act_v is Dictionary and not (act_v as Dictionary).is_empty():
				var ad: Dictionary = act_v
				var ch_v: Variant = ad.get("current_chapter", {})
				var ch_t := str((ch_v as Dictionary).get("title", "")) if ch_v is Dictionary else ""
				_story_arc_lbl.text = "STORY ARC · %s (%s): %s" % [str(ad.get("title", "")), str(ad.get("faction_name", "")), ch_t]
			else:
				_story_arc_lbl.text = "FACTION STORY ARCS · Ready to start (%d arcs)" % Array((sa_v as Dictionary).get("arcs", [])).size()
	if _career_opener_row != null and _career_opener_lbl != null:
		var co_v: Variant = _state.get("career_opener", {})
		if co_v is Dictionary and bool((co_v as Dictionary).get("ok", false)):
			var cod: Dictionary = co_v
			var done_all := bool(cod.get("completed", false))
			var claimed := bool(cod.get("bonus_claimed", false))
			var dismissed := bool(cod.get("dismissed", false))
			_career_opener_row.visible = not dismissed and not (done_all and claimed)
			if _career_opener_row.visible:
				if done_all and not claimed:
					_career_opener_lbl.text = "FIRST-15-MIN OPENER (%d/%d) — Complete! Claim +%.0f Cr bonus." % [
						int(cod.get("completed_count", 0)), int(cod.get("total_steps", 5)), float(cod.get("graduation_reward_cr", 500.0))
					]
					if _career_opener_action_btn != null:
						_career_opener_action_btn.visible = true
				else:
					var cur_v: Variant = cod.get("current_step", {})
					var next_t := str((cur_v as Dictionary).get("title", "Next Beat")) if cur_v is Dictionary else ""
					_career_opener_lbl.text = "FIRST-15-MIN OPENER (%d/%d) — Next: %s" % [
						int(cod.get("completed_count", 0)), int(cod.get("total_steps", 5)), next_t
					]
					if _career_opener_action_btn != null:
						_career_opener_action_btn.visible = false
		else:
			_career_opener_row.visible = false
	if _radio_ticker_lbl != null:
		var at_v: Variant = _state.get("atmosphere", {})
		if at_v is Dictionary and bool((at_v as Dictionary).get("ok", false)):
			var atd: Dictionary = at_v
			var tk := str(atd.get("ticker", ""))
			if not tk.is_empty():
				_radio_ticker_lbl.text = tk
			if _payoff_row != null and _payoff_lbl != null:
				var pf_v: Variant = atd.get("latest_payoff", null)
				if pf_v is Dictionary and not (pf_v as Dictionary).is_empty():
					var pfd: Dictionary = pf_v
					_active_payoff_card_id = str(pfd.get("card_id", ""))
					_payoff_lbl.text = "%s · %s — %s" % [
						str(pfd.get("kind", "PAYDAY")).replace("_", " "),
						str(pfd.get("title", "")),
						str(pfd.get("subtitle", "")),
					]
					_payoff_row.visible = not _active_payoff_card_id.is_empty()
				else:
					_active_payoff_card_id = ""
					_payoff_row.visible = false
	_refresh_story_arcs()

	# Sync LS-02 Standing Contracts dropdown & enroll button
	var std_list: Array = Array(_state.get("standing_contracts", []))
	var s_parts: Array[String] = []
	for sv in std_list:
		if sv is Dictionary:
			var sd: Dictionary = sv
			s_parts.push_back("%s:%s:%s:%s:%s" % [
				sd.get("series_id", ""), sd.get("status", ""), sd.get("completed_runs", 0),
				sd.get("ship_enrolled", false), sd.get("source_stock_ready", true),
			])
	var new_std_sig := "|".join(s_parts)
	if new_std_sig != _standing_sig and _standing_opt != null:
		_standing_sig = new_std_sig
		var prev_sid := selected_standing_series_id()
		_standing_opt.clear()
		_standing_ids.clear()
		for sv in std_list:
			if sv is Dictionary:
				var sd: Dictionary = sv
				var sid_s := str(sd.get("series_id", ""))
				_standing_ids.push_back(sid_s)
				var enr := bool(sd.get("ship_enrolled", false))
				var st_lbl := ("ENROLLED %d/%d" % [int(sd.get("completed_runs", 0)), int(sd.get("total_runs", 3))]) if enr else ("%s (%d runs)" % [_humanize_token(str(sd.get("status", "AVAILABLE"))).to_upper(), int(sd.get("total_runs", 3))])
				_standing_opt.add_item("[STANDING · %s] %s · %.0f kg · %.0f Cr/run" % [
					st_lbl,
					str(sd.get("title", sid_s)),
					float(sd.get("mass_kg", 0.0)),
					float(sd.get("next_run_reward_cr", sd.get("base_reward_cr", 0.0))),
				])
		var keep_s := _standing_ids.find(prev_sid)
		if keep_s >= 0:
			_standing_opt.select(keep_s)
		elif not _standing_ids.is_empty():
			_standing_opt.select(0)
	var sel_std_id := selected_standing_series_id()
	var sel_std: Dictionary = {}
	for sv in std_list:
		if sv is Dictionary and str((sv as Dictionary).get("series_id", "")) == sel_std_id:
			sel_std = sv
			break
	if _enroll_standing_btn != null:
		var can_enr := (not sel_std.is_empty()) and str(sel_std.get("status", "")) == "AVAILABLE" and bool(sel_std.get("source_stock_ready", true)) and bool(sel_std.get("dest_capacity_ready", true))
		_enroll_standing_btn.disabled = not can_enr
		_enroll_standing_btn.text = ("ENROLLED (%d/%d)" % [int(sel_std.get("completed_runs", 0)), int(sel_std.get("total_runs", 3))]) if bool(sel_std.get("ship_enrolled", false)) else "ENROLL STANDING"

	var bty_list: Array = Array(_state.get("bounties", []))
	var bty_sig := ""
	for bv in bty_list:
		if bv is Dictionary:
			var bd: Dictionary = bv
			bty_sig += "%s:%s:%s|" % [str(bd.get("bounty_id", "")), str(bd.get("status", "")), str(bd.get("reward_cr", 0))]
	if _bounty_opt != null and bty_sig != _bounties_sig:
		_bounties_sig = bty_sig
		var prev_bid := selected_bounty_id()
		_bounty_opt.clear()
		_bounty_ids.clear()
		for bv in bty_list:
			if bv is Dictionary:
				var bd: Dictionary = bv
				var bid_s := str(bd.get("bounty_id", ""))
				_bounty_ids.push_back(bid_s)
				_bounty_opt.add_item("[BOUNTY · %s] %s · %.0f Cr" % [
					_humanize_token(str(bd.get("status", "OFFERED"))).to_upper(),
					str(bd.get("title", bid_s)),
					float(bd.get("reward_cr", float(bd.get("reward_minor", 0)) / 100.0)),
				])
		var keep_b := _bounty_ids.find(prev_bid)
		if keep_b >= 0:
			_bounty_opt.select(keep_b)
		elif not _bounty_ids.is_empty():
			_bounty_opt.select(0)
	var sel_bid := selected_bounty_id()
	var sel_bty: Dictionary = {}
	for bv in bty_list:
		if bv is Dictionary and str((bv as Dictionary).get("bounty_id", "")) == sel_bid:
			sel_bty = bv
			break
	if _accept_bounty_btn != null:
		_accept_bounty_btn.disabled = sel_bty.is_empty() or str(sel_bty.get("status", "")) != "OFFERED"
	if _cancel_bounty_btn != null:
		_cancel_bounty_btn.disabled = sel_bty.is_empty() or str(sel_bty.get("status", "")) != "ACTIVE"

	var dd_v: Variant = _state.get("drydock", {})
	var dd: Dictionary = dd_v if dd_v is Dictionary else {}
	if not dd.is_empty() and bool(dd.get("ok", false)):
		var st_f: Dictionary = dd.get("station_standing", {}) if dd.get("station_standing") is Dictionary else {}
		if _drydock_standing_lbl != null:
			_drydock_standing_lbl.text = "DRYDOCK · FIT %s (%s) · %s %d pts (%s, %d%% off) · Open Berths %d" % [
				_humanize_token(str(dd.get("loadout_id", "standard"))).to_upper(),
				_humanize_token(str(dd.get("weapon_mount", "FIXED_FORWARD"))),
				str(dd.get("station_faction_name", "Ceres Combine")),
				int(st_f.get("points", 0)),
				str(st_f.get("tier", "NEUTRAL")),
				int(st_f.get("discount_pct", 0)),
				int(dd.get("open_berths", 0)),
			]
		var dd_lo_arr: Array = Array(dd.get("loadouts", []))
		var dd_hu_arr: Array = Array(dd.get("shipyard_hulls", []))
		var d_sig := "%s|%d|%d|%d" % [str(dd.get("loadout_id", "")), int(dd.get("quote_revision", 0)), dd_lo_arr.size(), dd_hu_arr.size()]
		for lv in dd_lo_arr:
			if lv is Dictionary:
				d_sig += "|%s:%s:%s" % [str((lv as Dictionary).get("loadout_id", "")), str((lv as Dictionary).get("eligible", false)), str((lv as Dictionary).get("refusal_reason", ""))]
		for hv in dd_hu_arr:
			if hv is Dictionary:
				d_sig += "|%s:%s:%s" % [str((hv as Dictionary).get("hull_id", "")), str((hv as Dictionary).get("eligible", false)), str((hv as Dictionary).get("refusal_reason", ""))]
		if d_sig != _drydock_sig:
			_drydock_sig = d_sig
			if _loadout_refit_opt != null:
				var prev_l := _drydock_loadout_ids[_loadout_refit_opt.selected] if (_loadout_refit_opt.selected >= 0 and _loadout_refit_opt.selected < _drydock_loadout_ids.size()) else ""
				_loadout_refit_opt.clear()
				_drydock_loadout_ids.clear()
				for lv in dd_lo_arr:
					if lv is Dictionary:
						var ld: Dictionary = lv
						var lid_s := str(ld.get("loadout_id", ""))
						_drydock_loadout_ids.push_back(lid_s)
						var tag_s := " [EQUIPPED]" if bool(ld.get("equipped", false)) else ("" if bool(ld.get("eligible", false)) else (" [%s]" % _humanize_token(str(ld.get("refusal_reason", "locked"))).to_upper()))
						_loadout_refit_opt.add_item("%s · %.0f Cr%s" % [str(ld.get("title", lid_s)), float(ld.get("cost_cr", 0.0)), tag_s])
				var keep_l := _drydock_loadout_ids.find(prev_l)
				if keep_l >= 0:
					_loadout_refit_opt.select(keep_l)
				elif not _drydock_loadout_ids.is_empty():
					_loadout_refit_opt.select(0)
			if _buy_hull_opt != null:
				var prev_h := _drydock_hull_ids[_buy_hull_opt.selected] if (_buy_hull_opt.selected >= 0 and _buy_hull_opt.selected < _drydock_hull_ids.size()) else ""
				_buy_hull_opt.clear()
				_drydock_hull_ids.clear()
				for hv in dd_hu_arr:
					if hv is Dictionary:
						var hd: Dictionary = hv
						var hid_s := str(hd.get("hull_id", ""))
						_drydock_hull_ids.push_back(hid_s)
						var htag := "" if bool(hd.get("eligible", false)) else (" [%s]" % _humanize_token(str(hd.get("refusal_reason", "locked"))).to_upper())
						_buy_hull_opt.add_item("%s · %.0f Cr%s" % [str(hd.get("name", hid_s)), float(hd.get("cost_cr", 0.0)), htag])
				var keep_h := _drydock_hull_ids.find(prev_h)
				if keep_h >= 0:
					_buy_hull_opt.select(keep_h)
				elif not _drydock_hull_ids.is_empty():
					_buy_hull_opt.select(0)
		_refresh_visual_shipyard_and_range(dd)
	else:
		_refresh_visual_shipyard_and_range({})

	var hg_v: Variant = _state.get("hangar", {})
	if hg_v is Dictionary and bool((hg_v as Dictionary).get("ok", false)):
		var hg: Dictionary = hg_v
		var hg_items: Array = Array(hg.get("items", []))
		var hg_jobs: Array = Array(hg.get("jobs", []))
		var hg_recs: Array = Array(hg.get("recipes", []))
		var item_parts: PackedStringArray = PackedStringArray()
		for it_v in hg_items:
			if it_v is Dictionary:
				var itd: Dictionary = it_v
				item_parts.append("%s %.0fkg" % [_humanize_token(str(itd.get("commodity_id", ""))), float(itd.get("mass_kg", 0.0))])
		_active_refinery_job_id = ""
		var active_txt := "Idle"
		var active_ref_job: Dictionary = {}
		for j_v in hg_jobs:
			if j_v is Dictionary and str((j_v as Dictionary).get("status", "")) == "IN_PROGRESS":
				var jd: Dictionary = j_v
				active_ref_job = jd
				_active_refinery_job_id = str(jd.get("job_id", ""))
				active_txt = "%s x%d (%.0f%% · %.0fs)" % [
					str(jd.get("title", jd.get("recipe_id", ""))),
					int(jd.get("batches", 1)),
					float(jd.get("progress", 0.0)) * 100.0,
					float(jd.get("remaining_s", 0.0)),
				]
				break
		if _refinery_progress_wrap != null and _refinery_progress_lbl != null and _refinery_progress_bar != null:
			if not active_ref_job.is_empty():
				var r_pct := clampi(int(round(float(active_ref_job.get("progress", 0.0)) * 100.0)), 0, 100)
				_refinery_progress_bar.value = float(r_pct)
				_refinery_progress_lbl.text = "Refining %s x%d: %d%% (%.0fs left)" % [
					str(active_ref_job.get("title", active_ref_job.get("recipe_id", ""))),
					maxi(1, int(active_ref_job.get("batches", 1))),
					r_pct,
					maxf(0.0, float(active_ref_job.get("remaining_s", 0.0))),
				]
				_refinery_progress_wrap.visible = true
			else:
				_refinery_progress_wrap.visible = false
		if _hangar_lbl != null:
			var stock_txt := ", ".join(item_parts) if not item_parts.is_empty() else "Empty"
			_hangar_lbl.text = "HANGAR (%s) · %.0f/%.0f kg [%s] · REFINERY: %s" % [
				str(hg.get("station_name", hg.get("station_id", ""))),
				float(hg.get("used_kg", 0.0)),
				float(hg.get("capacity_kg", 5000.0)),
				stock_txt,
				active_txt,
			]
		var h_sig := "%d|%d" % [int(hg.get("revision", 0)), hg_recs.size()]
		for rv in hg_recs:
			if rv is Dictionary:
				h_sig += "|%s:%s" % [str((rv as Dictionary).get("recipe_id", "")), str((rv as Dictionary).get("can_start", false))]
		if h_sig != _hangar_sig and _refinery_recipe_opt != null:
			_hangar_sig = h_sig
			var prev_r := _refinery_recipe_ids[_refinery_recipe_opt.selected] if (_refinery_recipe_opt.selected >= 0 and _refinery_recipe_opt.selected < _refinery_recipe_ids.size()) else ""
			_refinery_recipe_opt.clear()
			_refinery_recipe_ids.clear()
			for rv in hg_recs:
				if rv is Dictionary:
					var rd: Dictionary = rv
					var rid_s := str(rd.get("recipe_id", ""))
					_refinery_recipe_ids.push_back(rid_s)
					var rtag := " [READY]" if bool(rd.get("can_start", false)) else ""
					_refinery_recipe_opt.add_item("%s · %.0f Cr%s" % [str(rd.get("title", rid_s)), float(rd.get("fee_cr", 0.0)), rtag])
			var keep_r := _refinery_recipe_ids.find(prev_r)
			if keep_r >= 0:
				_refinery_recipe_opt.select(keep_r)
			elif not _refinery_recipe_ids.is_empty():
				_refinery_recipe_opt.select(0)

	var car_v: Variant = _state.get("career", {})
	var ch_v: Variant = _state.get("charter", {})
	var ch_obj: Dictionary = {}
	if ch_v is Dictionary and (ch_v as Dictionary).get("charter") is Dictionary:
		ch_obj = (ch_v as Dictionary).get("charter") as Dictionary
	_has_active_charter = not ch_obj.is_empty() and str(ch_obj.get("status", "")) in ["ACTIVE", "PAUSED"]
	if _career_lbl != null:
		var rank_s := "CADET COURIER"
		var score_i := 0
		var net_cr := 0.0
		var mined_kg := 0.0
		if car_v is Dictionary and bool((car_v as Dictionary).get("ok", false)):
			var cd: Dictionary = car_v
			rank_s = str(cd.get("rank", "CADET COURIER"))
			score_i = int(cd.get("career_score", 0))
			net_cr = float(cd.get("net_profit_cr", 0.0))
			var st_d: Dictionary = cd.get("stats", {}) if cd.get("stats") is Dictionary else {}
			mined_kg = float(st_d.get("asteroids_mined_kg", 0.0))
		var ch_txt := "Idle"
		if not ch_obj.is_empty():
			ch_txt = "%s [%s] %s->%s (%d/%d)" % [
				str(ch_obj.get("status", "")),
				str(ch_obj.get("mode", "")),
				str(ch_obj.get("source_station_id", "")),
				str(ch_obj.get("dest_station_id", "")),
				int(ch_obj.get("runs_completed", 0)),
				int(ch_obj.get("max_runs", 5)),
			]
		_career_lbl.text = "CAREER · %s (Score %d · Net %+.0f Cr · Mined %.0fkg) · CHARTER: %s" % [rank_s, score_i, net_cr, mined_kg, ch_txt]

	if _receipts_lbl != null:
		var rec_parts: PackedStringArray = []
		if car_v is Dictionary and bool((car_v as Dictionary).get("ok", false)):
			var cd_r: Dictionary = car_v
			var rlist: Array = Array(cd_r.get("custody_receipts", cd_r.get("recent_receipts", [])))
			var start_i := maxi(0, rlist.size() - 4)
			for ri in range(rlist.size() - 1, start_i - 1, -1):
				if rlist[ri] is Dictionary:
					var rd: Dictionary = rlist[ri]
					var rkind := _humanize_token(str(rd.get("kind", rd.get("receipt_type", "receipt"))))
					var ramt := float(rd.get("amount_cr", rd.get("payout_cr", rd.get("net_cr", 0.0))))
					var rmass := float(rd.get("mass_kg", rd.get("quantity_kg", 0.0)))
					if absf(ramt) > 0.01:
						rec_parts.push_back("%s (%+.0f Cr)" % [rkind, ramt])
					elif rmass > 0.01:
						rec_parts.push_back("%s (%.0f kg)" % [rkind, rmass])
					else:
						rec_parts.push_back(rkind)
		_receipts_lbl.text = ("RECENT RECEIPTS · " + " | ".join(rec_parts)) if not rec_parts.is_empty() else "RECENT RECEIPTS · None recorded yet"

	if _company_lbl != null:
		var cos_v: Variant = _state.get("company_summary", {})
		if cos_v is Dictionary and not (cos_v as Dictionary).is_empty():
			var cosd: Dictionary = cos_v
			var base_co := "COMPANY · %s (%s) · Capital %.0f Cr · Net %+.0f Cr · Fleet %d · Active Routes %d · Alerts %d" % [
				str(cosd.get("name", "Transport Line")),
				str(cosd.get("your_role", "MEMBER")),
				float(cosd.get("working_capital_cr", 0.0)),
				float(cosd.get("net_operating_profit_cr", 0.0)),
				int(cosd.get("fleet_size", 0)),
				int(cosd.get("active_routes", 0)),
				int(cosd.get("alert_count", 0)),
			]
			var cos_list: Array = Array(_state.get("companies", []))
			if not cos_list.is_empty() and cos_list[0] is Dictionary:
				var alerts_arr: Array = Array((cos_list[0] as Dictionary).get("alerts", []))
				if not alerts_arr.is_empty():
					var a_parts: PackedStringArray = []
					for ai in range(mini(2, alerts_arr.size())):
						var av: Variant = alerts_arr[ai]
						if av is Dictionary:
							a_parts.push_back(str((av as Dictionary).get("message", (av as Dictionary).get("title", ""))))
						else:
							a_parts.push_back(str(av))
					if not a_parts.is_empty():
						base_co += "\nAlerts: " + " | ".join(a_parts)
			_company_lbl.text = base_co
		else:
			_company_lbl.text = "COMPANY · Independent Captain (found a transport line to pool fleet capital & routes)"
	_refresh_company_controls()

	if _pax_lbl != null:
		var pxs_v: Variant = _state.get("passenger_summary", {})
		if pxs_v is Dictionary and not (pxs_v as Dictionary).is_empty():
			var pxd: Dictionary = pxs_v
			var b_n := int(pxd.get("boarded_pax", 0))
			var cap_n := int(pxd.get("hab_berths", 4))
			var cls_lbl := str(pxd.get("cabin_class_label", "2nd Class (Standard)"))
			var g_lim := float(pxd.get("comfort_g_limit", 1.1))
			var l_title := str(pxd.get("lead_title", ""))
			var l_st := str(pxd.get("lead_status", "IDLE"))
			var l_dst := str(pxd.get("lead_dest", ""))
			var resc_n := int(pxd.get("diverted_rescues_count", 0))
			var lead_txt := ("%s [%s -> %s]" % [l_title, l_st, _pretty_station(l_dst)]) if not l_title.is_empty() else "No active rotation"
			var resc_txt := (" · %d RESCUE WAITING" % resc_n) if resc_n > 0 else ""
			_pax_lbl.text = "PASSENGERS · %d/%d Berths · %s (<=%.2fG) · %s%s" % [b_n, cap_n, cls_lbl, g_lim, lead_txt, resc_txt]
		else:
			_pax_lbl.text = "PASSENGERS · 0/4 Berths · Scheduled rotations ready"
	_refresh_passenger_controls()
	_refresh_fleet_ops_controls()

	var aev_v: Variant = _state.get("ambient_events", {})
	if _ambient_events_lbl != null:
		if aev_v is Dictionary and bool((aev_v as Dictionary).get("ok", false)):
			var ad: Dictionary = aev_v
			_ambient_enabled = bool(ad.get("enabled", true))
			var a_en := "ACTIVE" if _ambient_enabled else "PAUSED"
			var a_tot := int(ad.get("total_triggered", 0))
			var a_list: Array = Array(ad.get("events", []))
			var ev_titles: PackedStringArray = []
			for ei in range(mini(3, a_list.size())):
				if a_list[ei] is Dictionary:
					ev_titles.push_back(str((a_list[ei] as Dictionary).get("title", "Event")))
			var latest_t := " | ".join(ev_titles) if not ev_titles.is_empty() else "Waiting"
			_ambient_events_lbl.text = "SOL EVENTS · %s (%d) · Recent: %s" % [a_en, a_tot, latest_t]
			if _ambient_toggle_btn != null:
				_ambient_toggle_btn.text = "PAUSE EVENTS" if _ambient_enabled else "RESUME EVENTS"
		else:
			_ambient_events_lbl.text = "SOL EVENTS · ACTIVE · Syncing ambient event director..."

	var cr_v: Variant = _state.get("crises", {})
	if _sector_crisis_lbl != null:
		_rescue_target_id = ""
		if cr_v is Dictionary and bool((cr_v as Dictionary).get("ok", false)):
			var crd: Dictionary = cr_v
			var act_cr: Array = Array(crd.get("active_crises", []))
			if act_cr.size() > 0 and act_cr[0] is Dictionary:
				var c0: Dictionary = act_cr[0]
				var ckind := str(c0.get("kind", "")).to_upper()
				var hint := "Contribute to active goal"
				if ckind == "PIRATE_BLOCKADE":
					hint = "Lock & neutralize blockade raider"
				elif ckind == "SOL_RESCUE_EXPEDITION":
					hint = "Tow to a berth or salvage and decode the recorder at a station"
					_rescue_target_id = str(c0.get("target_entity_id", ""))
				elif ckind == "STATION_SHORTAGE_CRISIS":
					hint = "Deliver needed cargo to affected station"
				elif ckind == "BELT_MINERAL_RUSH":
					hint = "Prospect & extract belt deposit"
				_sector_crisis_lbl.text = "SOL CRISIS · %s (%.0f%% · %.0f Cr) — %s" % [
					str(c0.get("title", "Active Crisis")),
					float(c0.get("progress_pct", 0.0)),
					float(c0.get("reward_cr", 0.0)),
					hint,
				]
			else:
				_sector_crisis_lbl.text = "SOL CRISES · 0 ACTIVE (%d historical)" % Array(crd.get("history", [])).size()
		else:
			_sector_crisis_lbl.text = "SOL CRISES · Monitoring regional goals..."
		_rescue_fly_btn.visible = not _rescue_target_id.is_empty()

	var sm_v: Variant = _state.get("sol_markets", {})
	if _sol_arbitrage_lbl != null:
		if sm_v is Dictionary and bool((sm_v as Dictionary).get("ok", false)):
			var smd: Dictionary = sm_v
			var rts: Array = Array(smd.get("arbitrage_routes", []))
			if rts.size() > 0 and rts[0] is Dictionary:
				var r0: Dictionary = rts[0]
				_sol_arbitrage_lbl.text = "PROFITABLE TRADE ROUTES (%d) · Top: %s %s->%s (+%.0f Cr/100kg)" % [
					rts.size(),
					str(r0.get("commodity_name", r0.get("commodity_id", ""))),
					str(r0.get("source_station_id", "")),
					str(r0.get("dest_station_id", "")),
					float(r0.get("est_100kg_profit_cr", 0.0)),
				]
			else:
				_sol_arbitrage_lbl.text = "PROFITABLE TRADE ROUTES · %d stations scanned" % int(smd.get("stations_scanned", 0))
		else:
			_sol_arbitrage_lbl.text = "PROFITABLE TRADE ROUTES · Syncing station prices..."

	var xfers: Array = Array(cargo_d.get("transfers", c_sum.get("active_transfers", [])))
	var active_xfers := 0
	var first_active_xfer: Dictionary = {}
	var xfer_txt := ""
	for x_var in xfers:
		if x_var is Dictionary and str((x_var as Dictionary).get("status", "ACTIVE")) == "ACTIVE":
			active_xfers += 1
			var xd: Dictionary = x_var
			if first_active_xfer.is_empty():
				first_active_xfer = xd
			xfer_txt = " · XFER %s %.1f/%.1f kg" % [
				_humanize_token(str(xd.get("commodity_id", ""))),
				float(xd.get("moved_minor", 0)) / 1000.0,
				float(xd.get("target_minor", 0)) / 1000.0,
			]
	if _cargo_progress_wrap != null and _cargo_progress_lbl != null and _cargo_progress_bar != null:
		if not first_active_xfer.is_empty():
			var mv_kg := float(first_active_xfer.get("moved_minor", 0)) / 1000.0
			var tg_kg := maxf(0.1, float(first_active_xfer.get("target_minor", 0)) / 1000.0)
			var xp_pct := clampi(int(round((mv_kg / tg_kg) * 100.0)), 0, 100)
			_cargo_progress_bar.value = float(xp_pct)
			_cargo_progress_lbl.text = "%s %s: %.1f / %.1f kg (%d%%)" % [
				_humanize_token(str(first_active_xfer.get("direction", "TRANSFER"))).capitalize(),
				_humanize_token(str(first_active_xfer.get("commodity_id", "cargo"))),
				mv_kg,
				tg_kg,
				xp_pct,
			]
			_cargo_progress_wrap.visible = true
		else:
			_cargo_progress_wrap.visible = false
	_observe_pu_audio_transitions(dock_st, active_xfers)

	var sel_cid := selected_contract_id()
	var sel_ctr: Dictionary = {}
	for c_var in ctrs:
		if c_var is Dictionary and str((c_var as Dictionary).get("contract_id", "")) == sel_cid:
			sel_ctr = c_var
			break
	var ctr_st := str(sel_ctr.get("status", ""))
	var assigned_ship := str(sel_ctr.get("assigned_ship_id", "") if sel_ctr.get("assigned_ship_id") != null else "")
	var is_mine := assigned_ship == my_ship and ctr_st in ["RESERVED", "ACCEPTED", "IN_PROGRESS"]
	var target_kg := float(sel_ctr.get("mass_kg", sel_ctr.get("quantity_kg", 0.0)))
	var loaded_kg := float(sel_ctr.get("loaded_kg", 0.0))

	_cargo_lbl.text = "CARGO & WALLET · %.2f Cr · Hold %.1f / %.0f kg%s" % [wallet_cr, cargo_kg, cap_kg, xfer_txt]
	if _logistics_lbl != null:
		var lg: Dictionary = _state.get("logistics", {}) if _state.get("logistics") is Dictionary else {}
		if bool(lg.get("ok", false)):
			var regs: Array = Array(lg.get("regions", []))
			var rf := "REFUEL OK" if bool(lg.get("refuelling_chains_ok", true)) else "REFUEL GAP"
			_logistics_lbl.text = "SOL LOGISTICS (%d regions · %s): Active NPC %d/%d · Trips %d · Recipes %d · Phantom %d" % [
				regs.size(),
				rf,
				int(lg.get("active_npc_vessels", 0)),
				int(lg.get("total_npc_vessels", 0)),
				int(lg.get("trips_completed", 0)),
				int(lg.get("recipes_completed", 0)),
				int(lg.get("phantom_replenishments", 0)),
			]
		else:
			_logistics_lbl.text = "SOL LOGISTICS: aggregate traffic idle"
	if _accept_ctr_btn != null:
		_accept_ctr_btn.disabled = sel_cid.is_empty() or ctr_st != "OFFERED"
	if _load_ctr_btn != null:
		_load_ctr_btn.disabled = dock_st.is_empty() or not is_mine or dock_st != str(sel_ctr.get("source_station_id", "")) or loaded_kg >= target_kg - 0.001
	if _deliver_ctr_btn != null:
		_deliver_ctr_btn.disabled = dock_st.is_empty() or not is_mine or dock_st != str(sel_ctr.get("dest_station_id", "")) or float(sel_ctr.get("loaded_kg", 0.0)) <= 0.0
	if _cancel_ctr_btn != null:
		_cancel_ctr_btn.disabled = not is_mine
	if _plot_ctr_route_btn != null:
		_plot_ctr_route_btn.disabled = sel_cid.is_empty()
	if _buy_spot_btn != null:
		_buy_spot_btn.disabled = dock_st.is_empty()
	if _sell_spot_btn != null:
		_sell_spot_btn.disabled = dock_st.is_empty() or cargo_kg <= 0.0
	if _stop_xfer_btn != null:
		_stop_xfer_btn.disabled = active_xfers == 0
	if _market_detail_lbl != null:
		var mkt_map: Dictionary = _state.get("market_by_id", {}) if _state.get("market_by_id") is Dictionary else {}
		var mkt_sid := dock_st if not dock_st.is_empty() else _dest_station_id
		var mkt: Dictionary = {}
		if not mkt_sid.is_empty() and mkt_map.has(mkt_sid) and mkt_map[mkt_sid] is Dictionary:
			mkt = mkt_map[mkt_sid]
		elif _state.get("inspected_station_market") is Dictionary:
			mkt = _state.get("inspected_station_market")
		var comms_arr: Array = Array(mkt.get("commodities", []))
		if not comms_arr.is_empty():
			var sel_cm := selected_commodity_id()
			var crow: Dictionary = comms_arr[0] if comms_arr[0] is Dictionary else {}
			for cv in comms_arr:
				if cv is Dictionary and str((cv as Dictionary).get("commodity_id", "")) == sel_cm:
					crow = cv
					break
			var drvs: Array = Array(crow.get("price_drivers", []))
			var d_strs: Array[String] = []
			for dv in drvs:
				d_strs.push_back(str(dv))
			var drv_txt := " · ".join(d_strs) if not d_strs.is_empty() else "Steady reserve"
			var def_tag := " · OPTIONAL DEFERRED" if bool(crow.get("optional_deferred", false)) else ""
			_market_detail_lbl.text = "%s SPOT [%s · %s · %s]: Stock %.0f %s · Buy %.2f / Sell %.2f Cr%s | Why: %s | MERCHANT SPECULATION (YOUR CAPITAL)" % [
				_pretty_station(str(mkt.get("station_id", mkt_sid))),
				str(crow.get("grade", "RAW")),
				str(crow.get("demand_tier", "PRODUCTIVE")),
				_humanize_token(str(crow.get("handling_profile", "BULK_DRY"))),
				float(crow.get("available_units", 0.0)),
				str(crow.get("unit", "kg")),
				float(crow.get("buy_price_minor", 0)) / 100.0,
				float(crow.get("sell_price_minor", 0)) / 100.0,
				def_tag,
				drv_txt,
			]
		else:
			_market_detail_lbl.text = "SPOT MARKET (MERCHANT SPECULATION — YOUR CAPITAL): Select or dock at a station to inspect commodity grades & price drivers."
	_render_contract_card(sel_ctr, cap_kg - cargo_kg)
	_render_pilot_summary(sel_ctr)


func _render_contract_card(sel_ctr: Dictionary, fallback_free_kg: float) -> void:
	if _contract_card_rows.size() < 6:
		return
	if sel_ctr.is_empty():
		_contract_card_rows[0].text = "1. CARGO & QTY: No freight contract selected."
		for idx in range(1, 6):
			_contract_card_rows[idx].visible = false
			_contract_card_rows[idx].text = ""
		if _contract_pay_detail_lbl != null:
			_contract_pay_detail_lbl.visible = false
		if _contract_return_row != null:
			_contract_return_row.visible = false
		_return_load_cid = ""
		return
	for idx in range(6):
		_contract_card_rows[idx].visible = true
	var card: Dictionary = sel_ctr.get("card", {}) if sel_ctr.get("card") is Dictionary else {}
	var crg: Dictionary = card.get("cargo", {}) if card.get("cargo") is Dictionary else {}
	var rt: Dictionary = card.get("route", {}) if card.get("route") is Dictionary else {}
	var dw: Dictionary = card.get("delivery_window", {}) if card.get("delivery_window") is Dictionary else {}
	var fin: Dictionary = card.get("financials", {}) if card.get("financials") is Dictionary else {}
	var lim: Dictionary = card.get("limits", {}) if card.get("limits") is Dictionary else {}
	var ret_loads: Array = Array(card.get("return_loads", []))

	var comm_name := str(crg.get("commodity_name", _humanize_token(str(sel_ctr.get("commodity_id", "cargo")))))
	var comm_grade := str(crg.get("grade", sel_ctr.get("grade", "RAW"))).to_upper()
	var comm_tier := str(crg.get("demand_tier", card.get("demand_tier", sel_ctr.get("demand_tier", "PRODUCTIVE")))).to_upper()
	var comm_hand := _humanize_token(str(crg.get("handling_profile", sel_ctr.get("handling_profile", "BULK_DRY"))))
	var ctype_raw := str(card.get("contract_type", sel_ctr.get("contract_type", "FREIGHT"))).to_upper()
	var ctype_lbl := _humanize_token(ctype_raw).to_upper()
	if ctype_raw == "STANDING" and int(card.get("standing_total_runs", sel_ctr.get("standing_total_runs", 0))) > 0:
		ctype_lbl = "STANDING RUN %d/%d" % [int(card.get("standing_run_index", sel_ctr.get("standing_run_index", 1))), int(card.get("standing_total_runs", sel_ctr.get("standing_total_runs", 3)))]
	var qty_kg := float(crg.get("quantity_kg", sel_ctr.get("mass_kg", sel_ctr.get("quantity_kg", 0.0))))
	var l_kg := float(crg.get("loaded_kg", sel_ctr.get("loaded_kg", 0.0)))
	var d_kg := float(crg.get("delivered_kg", sel_ctr.get("delivered_kg", 0.0)))
	var st_badge := _humanize_token(str(sel_ctr.get("status", "OFFERED"))).to_upper()
	var unit_s := str(crg.get("unit", "kg"))

	var src_name := str(rt.get("source_station_name", _pretty_station(str(sel_ctr.get("source_station_id", "")))))
	var src_berth := str(rt.get("source_berth_name", "Berth Alpha"))
	var dst_name := str(rt.get("dest_station_name", _pretty_station(str(sel_ctr.get("dest_station_id", "")))))
	var dst_berth := str(rt.get("dest_berth_name", "Berth Alpha"))

	var deadline_s := float(str(sel_ctr.get("deadline_ns", "0"))) / 1e9
	var sim_s := float(_state.get("sim_time_s", 0.0))
	var rem_s := float(dw.get("remaining_s", maxf(0.0, deadline_s - sim_s)))
	var due_days := float(dw.get("deadline_sim_days", deadline_s / 86400.0))
	var win_st := _humanize_token(str(dw.get("window_status", "ON_TIME"))).to_upper()

	var gross_cr := float(fin.get("gross_reward_cr", sel_ctr.get("reward_cr", 0.0)))
	var est_cost := float(fin.get("estimated_total_cost_cr", 0.0))
	var est_fuel := float(fin.get("estimated_fuel_kg", 0.0))
	var load_delta := float(fin.get("cargo_mass_fuel_delta_kg", 0.0))
	var est_net := float(fin.get("estimated_net_pay_cr", gross_cr - est_cost))
	var rt_net := float(fin.get("round_trip_est_net_cr", est_net))
	var pay_exp := str(fin.get("pay_explanation", ""))

	var free_kg := float(lim.get("ship_free_hold_kg", maxf(0.0, fallback_free_kg)))
	var rem_lot_kg := maxf(0.0, qty_kg - l_kg - d_kg)
	var fits := bool(lim.get("fits_ship_hold", rem_lot_kg <= free_kg + 1e-6))
	var part_lbl := str(lim.get("partial_policy_label", "Full lot required"))
	var berth_req := str(lim.get("berth_requirement", "Hard latch required"))
	var warns: Array = Array(lim.get("limit_warnings", []))
	var warn_tail := ""
	if not warns.is_empty():
		var w_strs: Array[String] = []
		for w_it in warns:
			w_strs.push_back(str(w_it))
		warn_tail = " · WARN: " + " | ".join(w_strs)

	_contract_card_rows[0].text = "1. CARGO & QTY [%s]: %s (%s · %s · %s) · %.0f %s [%s] · Loaded %.0f / Deliv %.0f kg" % [ctype_lbl, comm_name, comm_grade, comm_tier, comm_hand, qty_kg, unit_s, st_badge, l_kg, d_kg]
	_contract_card_rows[1].text = "2. JOB REASON: %s" % str(card.get("job_reason", sel_ctr.get("title", "Scheduled station resupply")))
	_contract_card_rows[2].text = "3. ROUTE & BERTH: %s (%s) -> %s (%s)" % [src_name, src_berth, dst_name, dst_berth]
	var rate := float(_state.get("rate_num", 1)) / maxf(1.0, float(_state.get("rate_den", 1)))
	var wall_window := "shared clock paused"
	if rate > 0.0 and not bool(_state.get("paused", false)):
		wall_window = "~%s real at current shared rate" % _fmt_duration(rem_s / rate)
	var pace := str(dw.get("route_pace", ""))
	_contract_card_rows[3].text = "4. DELIVERY WINDOW: %sDue T+%.2fd · %s sim remaining (%s) [%s]. %s" % [
		pace + " · " if not pace.is_empty() else "", due_days, _fmt_duration(rem_s), wall_window, win_st, str(dw.get("reason", "")),
	]
	var estimate := float(dw.get("estimated_job_s", 0.0))
	var coach_mode := _freight_coaching.selected if _freight_coaching != null else 0
	if estimate > 0.0 and coach_mode != 2 and rem_s > 0.0:
		var buffer := float(dw.get("conservative_buffer_s", 0.0)) if coach_mode == 0 else 0.0
		_contract_card_rows[3].text += " Loaded leg and queues ~%s sim" % _fmt_duration(estimate)
		if buffer > 0.0:
			_contract_card_rows[3].text += " + %s reserve" % _fmt_duration(buffer)
		_contract_card_rows[3].text += ". Compare your plotted ETA before accepting." if rem_s >= estimate + buffer else ". The estimate exceeds your planning window. Look for a different job or verify a faster plotted route."
	var delta_txt := (" (+%.2f kg load)" % load_delta) if load_delta > 0.01 else ""
	_contract_card_rows[4].text = "5. PAY & COSTS: Gross %.2f Cr [ACTUAL] · Cost ~%.2f Cr (~%.1f kg fuel%s) · Net ~%.2f Cr [EST.] · Cargo provided · Estimate excludes wages and upkeep" % [gross_cr, est_cost, est_fuel, delta_txt, est_net]
	var hold_prefix := "HOLD OK (%.0f kg free)" % free_kg if fits else "HOLD LIMIT EXCEEDED (%.0f kg free)" % free_kg
	_contract_card_rows[5].text = "6. SHIP LIMITS: %s · %s · %s%s" % [hold_prefix, part_lbl, berth_req, warn_tail]
	_contract_card_rows[5].add_theme_color_override("font_color", Color("62f5a8") if fits else Color("ff8066"))

	if _contract_pay_detail_lbl != null:
		_contract_pay_detail_lbl.visible = not pay_exp.is_empty()
		_contract_pay_detail_lbl.text = "WHY THIS PAY: " + pay_exp
	if _contract_return_row != null and _contract_return_lbl != null:
		if not ret_loads.is_empty() and ret_loads[0] is Dictionary:
			var top_ret: Dictionary = ret_loads[0]
			_return_load_cid = str(top_ret.get("contract_id", ""))
			_contract_return_row.visible = true
			_contract_return_lbl.text = "7. RETURN LOAD: %s (%.0f kg -> %s, %.0f Cr) · Round-Trip Net ~%.2f Cr [EST.]" % [
				str(top_ret.get("commodity_name", "Cargo")),
				float(top_ret.get("mass_kg", 0.0)),
				str(top_ret.get("dest_station_name", "")),
				float(top_ret.get("reward_cr", 0.0)),
				rt_net,
			]
			if _select_return_btn != null:
				_select_return_btn.disabled = _return_load_cid.is_empty() or not (_return_load_cid in _contract_ids)
		else:
			_return_load_cid = ""
			_contract_return_row.visible = false


func _render_pilot_summary(sel_ctr: Dictionary) -> void:
	if _pilot_summary_bar == null:
		return
	var ps: Dictionary = _state.get("pilot_summary", {}) if _state.get("pilot_summary") is Dictionary else {}
	var dock_st := str(_state.get("docked_station_id", ""))
	var ap_dict: Dictionary = _state.get("active_plan", {}) if _state.get("active_plan") is Dictionary else {}
	var lvl := str(ps.get("attention_level", "OK")).to_upper()
	if ps.is_empty():
		var fuel_kg := float(_state.get("main_fuel_kg", 600.0))
		var temp_k := float(_state.get("temp_k", 300.0))
		if temp_k >= 850.0 or fuel_kg < 25.0:
			lvl = "ALERT"
		elif temp_k >= 680.0 or fuel_kg < 80.0:
			lvl = "WARN"
	if _pilot_summary_sb != null:
		var bcol := Color("ff6e5a") if lvl == "ALERT" else (Color("ffb84d") if lvl == "WARN" else Color("62f5a8"))
		_pilot_summary_sb.border_color = Color(bcol.r, bcol.g, bcol.b, 0.85)
	if _pilot_attn_pill != null:
		_pilot_attn_pill.text = "[ALERT]" if lvl == "ALERT" else ("[CAUTION]" if lvl == "WARN" else "[NOMINAL]")
		_pilot_attn_pill.add_theme_color_override("font_color", Color("ff8066") if lvl == "ALERT" else (Color("ffb84d") if lvl == "WARN" else Color("62f5a8")))

	var sit_txt := str(ps.get("situation", ""))
	if sit_txt.is_empty():
		if not dock_st.is_empty():
			sit_txt = "Docked at %s (%s)" % [_pretty_station(dock_st), _humanize_token(str(_state.get("docked_berth_id", "berth_alpha")))]
		elif not ap_dict.is_empty():
			sit_txt = "Autonomous transfer %s" % _humanize_token(str(ap_dict.get("status", "EXECUTING")))
		else:
			sit_txt = "In orbit (%s)" % _pretty_frame_plain(str(_state.get("frame_id", "BCI:ceres")))
	if _pilot_sit_lbl != null:
		_pilot_sit_lbl.text = sit_txt

	var attn_txt := str(ps.get("attention", ""))
	var next_txt := str(ps.get("next_action", ""))
	if next_txt.is_empty():
		if not _candidates.is_empty():
			next_txt = "Review candidate transfer profiles and click APPROVE AUTONOMOUS PLAN."
		elif not dock_st.is_empty():
			next_txt = "Load/deliver contract cargo, refuel propellant, or compute transfer plans."
		else:
			next_txt = "Compute transfer plans or switch to FLY 3D BRIDGE [F1] for manual helm."
	if _pilot_next_lbl != null:
		_pilot_next_lbl.text = ("%s · NEXT: %s" % [attn_txt, next_txt]) if not attn_txt.is_empty() else ("NEXT: " + next_txt)

	var nb: Dictionary = ps.get("next_burn", {}) if ps.get("next_burn") is Dictionary else {}
	var burn_lbl := str(nb.get("label", ""))
	var burn_est := bool(nb.get("is_estimate", false))
	if burn_lbl.is_empty():
		if _selected_idx >= 0 and _selected_idx < _candidates.size():
			var sc: Dictionary = _candidates[_selected_idx]
			burn_lbl = "Candidate %s: dV %.1f m/s (~%.1f kg fuel)" % [_humanize_token(str(sc.get("profile_name", "BALANCED"))), float(sc.get("total_dv_mps", 0.0)), float(sc.get("estimated_propellant_kg", 0.0))]
			burn_est = true
		elif not ap_dict.is_empty():
			var ap_prog: Dictionary = ap_dict.get("progress", {}) if ap_dict.get("progress") is Dictionary else {}
			burn_lbl = "Active plan phase: %s" % _humanize_token(str(ap_prog.get("phase", ap_dict.get("status", "EXECUTING"))))
			burn_est = false
		else:
			burn_lbl = "No burn scheduled"
			burn_est = false
	if _cue_burn_lbl != null:
		_cue_burn_lbl.text = "NEXT BURN: %s [%s]" % [burn_lbl, "EST." if burn_est else "ACTUAL"]

	var rb: Dictionary = ps.get("required_berth", {}) if ps.get("required_berth") is Dictionary else {}
	var berth_lbl := str(rb.get("label", ""))
	if (berth_lbl.is_empty() or str(rb.get("role", "")) == "NONE") and not sel_ctr.is_empty():
		var card_r: Dictionary = (sel_ctr.get("card", {}) as Dictionary).get("route", {}) if sel_ctr.get("card") is Dictionary else {}
		var my_ship := str(_state.get("ship_id", ""))
		var is_mine := str(sel_ctr.get("assigned_ship_id", "")) == my_ship and str(sel_ctr.get("status", "")) in ["RESERVED", "ACCEPTED", "IN_PROGRESS"]
		if is_mine and float(sel_ctr.get("loaded_kg", 0.0)) > 0.0:
			berth_lbl = "%s · %s (Delivery)" % [str(card_r.get("dest_station_name", _pretty_station(str(sel_ctr.get("dest_station_id", ""))))), str(card_r.get("dest_berth_name", "Berth Alpha"))]
		else:
			berth_lbl = "%s · %s (Pickup)" % [str(card_r.get("source_station_name", _pretty_station(str(sel_ctr.get("source_station_id", ""))))), str(card_r.get("source_berth_name", "Berth Alpha"))]
	elif berth_lbl.is_empty() and not _dest_station_id.is_empty():
		berth_lbl = "%s · %s" % [_pretty_station(_dest_station_id), _humanize_token(_dest_berth_id if not _dest_berth_id.is_empty() else "berth_alpha")]
	if _cue_berth_lbl != null:
		_cue_berth_lbl.text = "REQUIRED BERTH: %s" % (berth_lbl if not berth_lbl.is_empty() else "Select destination station & berth")

	var cd: Dictionary = ps.get("cargo_deadline", {}) if ps.get("cargo_deadline") is Dictionary else {}
	var dl_lbl := str(cd.get("label", ""))
	if (dl_lbl.is_empty() or not bool(cd.get("has_active_contract", false))) and not sel_ctr.is_empty():
		var dl_s := float(str(sel_ctr.get("deadline_ns", "0"))) / 1e9
		if dl_s > 0.0:
			var rem_dl := maxf(0.0, dl_s - float(_state.get("sim_time_s", 0.0)))
			dl_lbl = "%s due in %s (%s)" % [_humanize_token(str(sel_ctr.get("commodity_id", "Contract"))), _fmt_duration(rem_dl), _humanize_token(str(sel_ctr.get("status", "OFFERED")))]
	if _cue_deadline_lbl != null:
		_cue_deadline_lbl.text = "CARGO DEADLINE: %s" % (dl_lbl if not dl_lbl.is_empty() else "No active cargo deadline")
	_refresh_fire_solution_banner()


func set_feedback(msg: String, is_error: bool = false) -> void:
	if not _mobile_decks.is_empty():
		mobile_feedback.emit(msg, is_error)
	if _feedback_lbl != null:
		_feedback_lbl.text = msg
		_feedback_lbl.add_theme_color_override("font_color", Color("ff8066") if is_error else Color("62f5a8"))


func _owns_helm_seat(helm_owner: String) -> bool:
	if helm_owner.is_empty():
		return false
	var my_acct := str(_state.get("account_id", ""))
	if my_acct.is_empty():
		return false
	return helm_owner == my_acct or helm_owner.begins_with(my_acct + ":")


func set_palette_mode(mode: String) -> void:
	palette_mode = ExpanseTokens.normalize_mode(mode)
	apply_scale(ui_font_scale)


func apply_scale(font_scale: float) -> void:
	ui_font_scale = clampf(font_scale, 0.85, 1.45)
	theme = ExpanseTheme.build_theme(palette_mode, ui_font_scale)
	var base_sz := int(round(13.0 * ui_font_scale))
	var hdr_sz := int(round(15.0 * ui_font_scale))
	var sm_sz := int(round(11.0 * ui_font_scale))
	var btn_sz := int(round(12.0 * ui_font_scale))
	for lbl in [_absence_title, _hdr_lbl, _pilot_sit_lbl]:
		if lbl != null:
			(lbl as Label).add_theme_font_size_override("font_size", hdr_sz)
	for lbl in [_absence_body, _status_lbl, _dock_lbl, _station_projects_lbl, _mobile_trade_projects_lbl, _auth_bar_lbl, _rec_lbl, _feedback_lbl, _dest_lbl, _berth_lbl, _arrival_mode_lbl, _cross_body_lbl, _cand_meta_lbl, _comms_lbl, _cargo_lbl, _logistics_lbl, _pilot_attn_pill, _pilot_next_lbl, _cue_burn_lbl, _cue_berth_lbl, _cue_deadline_lbl, _fire_sol_banner_lbl]:
		if lbl != null:
			(lbl as Label).add_theme_font_size_override("font_size", base_sz)
	for rl in _contract_card_rows:
		if rl != null:
			rl.add_theme_font_size_override("font_size", sm_sz)
	for lbl in [_phase_lbl, _events_lbl, _clock_lbl, _contract_pay_detail_lbl, _contract_return_lbl, _market_detail_lbl, _moon_info_lbl, _burn_eta_lbl, _cargo_progress_lbl, _refinery_progress_lbl, _fleet_readout_lbl, _range_readout_lbl, _story_arcs_readout_lbl]:
		if lbl != null:
			(lbl as Label).add_theme_font_size_override("font_size", sm_sz)
	for opt in [_dest_select, _berth_select, _arrival_mode_opt, _contract_opt, _standing_opt, _bounty_opt, _comm_opt, _drive_refit_opt, _loadout_refit_opt, _buy_hull_opt, _range_drive_opt, _ship_select]:
		if opt != null:
			(opt as OptionButton).add_theme_font_size_override("font_size", btn_sz)
	if _hail_input != null:
		_hail_input.add_theme_font_size_override("font_size", btn_sz)
	var all_btns: Array[Button] = [
		_resync_btn, _pf_btn, _pa_btn, _commit_rec_btn, _web_btn, _uat_checklist_btn, _feedback_btn, _menu_btn,
		_ui_simple_btn, _ui_advanced_btn, _sound_toggle_btn,
		_mode_split_btn, _mode_planner_btn, _mode_market_btn, _detail_toggle_btn,
		_plot_btn, _approve_btn, _hold_btn,
		_resume_btn, _take_helm_btn, _abort_btn, _fly_bridge_btn, _skip_flip_btn, _skip_approach_btn,
		_refuel_btn, _refuel_full_btn, _rcs_btn, _repair_btn, _rearm_btn, _commission_btn, _refit_drive_btn, _refit_loadout_btn, _buy_ship_btn,
		_accept_ctr_btn, _load_ctr_btn, _deliver_ctr_btn, _plot_ctr_route_btn, _cancel_ctr_btn,
		_select_return_btn, _enroll_standing_btn, _accept_bounty_btn, _cancel_bounty_btn,
		_buy_spot_btn, _sell_spot_btn, _stop_xfer_btn, _fleet_toggle_btn, _shipyard_toggle_btn, _range_refit_btn, _story_arcs_toggle_btn,
		_offline_auto_btn, _reserve_btn, _helm_seat_btn,
		_map_view_btn, _moon_filter_btn, _map_zoom_out_btn, _map_zoom_in_btn, _map_recenter_btn, _hail_btn,
	]
	for rb in _rate_btns.values():
		if rb is Button:
			all_btns.push_back(rb as Button)
	for cb in _cand_btns:
		if cb != null:
			all_btns.push_back(cb)
	for b in all_btns:
		if b != null:
			b.add_theme_font_size_override("font_size", btn_sz)
	_fleet_cards_sig = ""
	_visual_shipyard_sig = ""
	_story_arcs_sig = ""
	if not _state.is_empty():
		_sync_ship_selector()
		var dd_s: Variant = _state.get("drydock", {})
		_refresh_visual_shipyard_and_range(dd_s if dd_s is Dictionary else {})
	_refresh_story_arcs()
	if not _mobile_decks.is_empty():
		for page in _mobile_decks.values():
			_make_mobile_targets(page)


func _phase_progress_pct(phase: String, status: String) -> float:
	if status == "COMPLETED":
		return 100.0
	match phase.to_upper():
		"UNDOCK", "ALIGN", "BURN_1", "DEPART":
			return 22.0
		"COAST", "TRANSIT":
			return 55.0
		"INSERT", "BURN_2", "ARRIVE":
			return 80.0
		"RENDEZVOUS", "DOCK", "FINAL_APPROACH":
			return 92.0
		"DOCKED", "COMPLETE", "COMPLETED":
			return 100.0
	return 0.0


func set_orbital_snapshot(snapshot: Dictionary) -> void:
	_state = snapshot.duplicate(true)
	_candidates = Array(_state.get("candidates", []))
	if _selected_idx >= _candidates.size():
		_selected_idx = 0

	var auth_err := str(_state.get("auth_error", ""))
	var outdated_warn := str(_state.get("server_outdated_warning", ""))
	if _auth_bar != null:
		if not auth_err.is_empty():
			_auth_bar.visible = true
			if _auth_bar_sb != null:
				_auth_bar_sb.bg_color = Color(0.24, 0.06, 0.06, 0.96)
				_auth_bar_sb.border_color = Color(1.0, 0.42, 0.36, 0.95)
			if _auth_bar_lbl != null:
				_auth_bar_lbl.text = auth_err
				_auth_bar_lbl.add_theme_color_override("font_color", Color("ffd0cc"))
			if _resync_btn != null:
				_resync_btn.visible = true
		elif not outdated_warn.is_empty():
			_auth_bar.visible = true
			if _auth_bar_sb != null:
				_auth_bar_sb.bg_color = Color(0.24, 0.14, 0.04, 0.96)
				_auth_bar_sb.border_color = Color(1.0, 0.72, 0.30, 0.95)
			if _auth_bar_lbl != null:
				_auth_bar_lbl.text = outdated_warn
				_auth_bar_lbl.add_theme_color_override("font_color", Color("ffe0a8"))
			if _resync_btn != null:
				_resync_btn.visible = false
		else:
			_auth_bar.visible = false

	var lc := str(_state.get("lifecycle", "RUNNING"))
	var is_admin := bool(_state.get("principal_is_admin", false))
	var rec_needed := (lc == "RECOVERY_REQUIRED" or lc == "PREVIEW")
	if _recovery_bar != null:
		_recovery_bar.visible = rec_needed and is_admin
	if _commit_rec_btn != null:
		_commit_rec_btn.disabled = str(_state.get("last_preview_hash", "")).is_empty()

	var sim_s := float(_state.get("sim_time_s", 0.0))
	_sync_ship_selector()
	var mins := int(sim_s / 60.0)
	var secs := int(fmod(sim_s, 60.0))
	var is_paused := bool(_state.get("paused", false))
	var cur_rate := 0 if is_paused else int(_state.get("rate_num", 1))
	var cur_den := maxi(1, int(_state.get("rate_den", 1)))
	var eff_rate := 0.0 if is_paused else (float(cur_rate) / float(cur_den))
	if _clock_lbl != null:
		var rtxt := "PAUSED" if is_paused else "%dx" % cur_rate
		_clock_lbl.text = "T+%dm %02ds · %s" % [mins, secs, rtxt]
	for rv in _rate_btns:
		var rb: Button = _rate_btns[rv]
		rb.add_theme_color_override("font_color", Color("62f5a8") if int(rv) == cur_rate else Color("b8d7ee"))
		if not _mobile_decks.is_empty():
			rb.visible = is_admin
	var cp_v: Variant = _state.get("career_profile", {})
	if cp_v is Dictionary and not (cp_v as Dictionary).is_empty():
		var cp_d: Dictionary = cp_v
		var cp_id := str(cp_d.get("profile_id", "STANDARD")).to_upper()
		if _career_profile_opt != null:
			var cp_idx := _career_profile_ids.find(cp_id)
			if cp_idx >= 0 and _career_profile_opt.selected != cp_idx:
				_career_profile_opt.select(cp_idx)
			_career_profile_opt.disabled = not is_admin
			if not _mobile_decks.is_empty():
				_career_profile_opt.visible = is_admin
		if not _freight_coaching_manual and _freight_coaching != null:
			var def_c := str(cp_d.get("default_coaching", "conservative")).to_lower()
			var want_idx := 1 if def_c == "demanding" else (2 if def_c == "off" else 0)
			if _freight_coaching.selected != want_idx:
				_freight_coaching.select(want_idx)

	var abs_sum: Dictionary = _state.get("absence_summary", {})
	var ap_dict: Dictionary = _state.get("active_plan", {}) if _state.get("active_plan") is Dictionary else {}
	var ap_prog: Dictionary = ap_dict.get("progress", {}) if ap_dict.get("progress") is Dictionary else {}
	var plan_status := str(abs_sum.get("plan_status", ap_dict.get("status", "IDLE"))).to_upper()
	var plan_phase := str(abs_sum.get("plan_phase", ap_prog.get("phase", "IDLE"))).to_upper()
	if not abs_sum.is_empty():
		_absence_title.text = "WHILE YOU WERE AWAY · %s · %s" % [_humanize_token(plan_status).to_upper(), _humanize_token(plan_phase).to_upper()]
		var eta_txt := ""
		if abs_sum.get("eta_s") != null:
			eta_txt = _fmt_eta_with_rate(float(abs_sum.get("eta_s", 0.0)), eff_rate, is_paused, plan_status)
		var rec_note := " · Outage recovery awaiting Host Admin commit" if (rec_needed and not is_admin) else ""
		_absence_body.text = "Elapsed %.0fs · Impulse %.0f N·s · Fuel used %.1f kg · Remaining %.1f kg · Temp %.0f K%s · %s%s" % [
			float(abs_sum.get("elapsed_s", 0.0)),
			float(abs_sum.get("delivered_impulse_n_s", 0.0)),
			float(abs_sum.get("consumed_propellant_kg", 0.0)),
			float(abs_sum.get("main_fuel_kg", 0.0)),
			float(abs_sum.get("temp_k", 300.0)),
			eta_txt,
			("Docked @ " + _pretty_station(str(abs_sum.get("docked_station_id", "")))) if abs_sum.get("docked_station_id") else ("Mode: " + _humanize_token(str(abs_sum.get("fidelity", "ACTIVE")))),
			rec_note,
		]
		var evs: Array = abs_sum.get("events_since", [])
		if not evs.is_empty():
			var lines: Array[String] = []
			var start_i := maxi(0, evs.size() - 3)
			for k in range(evs.size() - 1, start_i - 1, -1):
				var ev: Dictionary = evs[k]
				lines.push_back("[T+%.0fs] %s" % [float(str(ev.get("epoch_ns", "0"))) / 1e9, _humanize_token(str(ev.get("kind", "")))])
			_events_lbl.text = "VOYAGE LOG: " + "  |  ".join(lines)
	elif str(_state.get("principal_role", "")) == "ADMIN" and not bool(_state.get("ship_visible", true)):
		_absence_title.text = "HOST ADMIN CONSOLE · PERSISTENT SECTOR"
		_absence_body.text = "Fog-of-War hides crew ships from Admin accounts. Shared clock & outage recovery controls are live; switch to CAPTAIN or CREW in Main Menu to fly."
	if _mobile_absence_lbl != null:
		if not abs_sum.is_empty():
			_mobile_absence_lbl.text = "%s\n%s" % [_absence_title.text, _absence_body.text]
			_mobile_absence_lbl.visible = true
		else:
			_mobile_absence_lbl.visible = false

	if _phase_lbl != null and _phase_bar != null:
		var bt_v: Variant = ap_dict.get("brachistochrone_telemetry")
		var bt: Dictionary = bt_v if bt_v is Dictionary else {}
		if not bt.is_empty():
			var b_ph := str(bt.get("burn_phase", plan_phase)).to_upper()
			var b_g := float(bt.get("accel_g", ap_dict.get("accel_g", 0.3)))
			var flip_tag := ""
			if bt.get("flip_in_s") != null and not bool(bt.get("flip_passed", false)):
				var fin := maxf(0.0, float(bt.get("flip_in_s", 0.0)))
				flip_tag = " · FLIP IN %s" % _fmt_duration(fin)
			elif b_ph == "FLIP":
				flip_tag = " · 180° FLIP TURNAROUND"
			elif b_ph == "BRAKE":
				flip_tag = " · BRAKING"
			_phase_lbl.text = "EPSTEIN %.1fG %s (%s)%s" % [b_g, b_ph, _humanize_token(plan_status), flip_tag]
		else:
			_phase_lbl.text = "VOYAGE PHASE: %s (%s)" % [_humanize_token(plan_phase), _humanize_token(plan_status)]
		_phase_bar.value = _phase_progress_pct(plan_phase, plan_status)
		_refresh_burn_timeline_card(ap_dict, abs_sum, plan_status, plan_phase, bt, eff_rate, cur_rate, is_paused)

	var frame_str := str(_state.get("frame_id", "BCI:ceres"))
	var pbody_id := _frame_primary_body(frame_str)
	var cat: Dictionary = _state.get("catalogue", {}) if _state.get("catalogue") is Dictionary else {}
	var bodies: Dictionary = cat.get("bodies", {}) if cat.get("bodies") is Dictionary else {}
	var pbody: Dictionary = bodies.get(pbody_id, {}) if bodies.get(pbody_id) is Dictionary else {}
	var body_r_m := float(pbody.get("radius_m", 0.0))
	var body_gm := float(pbody.get("gm_m3_s2", 0.0))

	var r_arr: Array = _state.get("position_m", [0.0, 0.0, 0.0])
	var v_arr: Array = _state.get("velocity_mps", [0.0, 0.0, 0.0])
	var r_m := Vector3(float(r_arr[0]), float(r_arr[1]), float(r_arr[2])).length() if r_arr.size() >= 3 else 0.0
	var r_km := r_m / 1000.0
	var alt_txt := ("ALT %.1f km" % maxf(0.0, (r_m - body_r_m) / 1000.0)) if body_r_m > 0.0 else "ALT --"
	var period_txt := ("T %.0fm" % ((TAU * sqrt(pow(maxf(r_m, body_r_m), 3.0) / body_gm)) / 60.0)) if (body_gm > 0.0 and r_m > 0.0) else "T --"
	var v_mps := Vector3(float(v_arr[0]), float(v_arr[1]), float(v_arr[2])).length() if v_arr.size() >= 3 else 0.0
	_status_lbl.text = "FRAME: %s · MODE: %s · R %.1f km (%s · %s) · V %.1f m/s · FUEL: %.1f/%.0f kg · RCS: %.1f kg · TEMP: %.0f K" % [
		_pretty_frame(frame_str),
		_humanize_token(str(_state.get("fidelity", "ACTIVE"))),
		r_km,
		alt_txt,
		period_txt,
		v_mps,
		float(_state.get("main_fuel_kg", 0.0)),
		float(_state.get("main_fuel_cap_kg", 1200.0)),
		float(_state.get("rcs_fuel_kg", 0.0)),
		float(_state.get("temp_k", 300.0)),
	]
	var dock_st := str(_state.get("docked_station_id", ""))
	_refresh_catalogue_selectors(dock_st)
	if _comms_lbl != null:
		var cs_d: Dictionary = _state.get("comms_summary", {}) if _state.get("comms_summary") is Dictionary else {}
		var cm_d: Dictionary = _state.get("comms", {}) if _state.get("comms") is Dictionary else {}
		var delay_s := float(cm_d.get("one_way_delay_s", cs_d.get("one_way_delay_s", 0.0)))
		var it_cnt := int(cm_d.get("in_transit_count", cs_d.get("in_transit_count", 0)))
		var dl_cnt := int(cm_d.get("delivered_count", cs_d.get("delivered_count", 0)))
		var tgt_name := _pretty_station(str(cm_d.get("target_id", cs_d.get("target_id", _dest_station_id))))
		_comms_lbl.text = "COMMS RELAY (%s): 1-way LT %.2f s · In Transit %d · Delivered %d" % [tgt_name, delay_s, it_cnt, dl_cnt]
	if not dock_st.is_empty():
		_last_auto_dock_id = dock_st
	else:
		_last_auto_dock_id = ""
	_refresh_service_label()
	_refresh_trade_controls()
	_refresh_moon_info_label()
	_refuel_btn.disabled = dock_st.is_empty()
	if _refuel_full_btn != null:
		_refuel_full_btn.disabled = dock_st.is_empty()
	_rcs_btn.disabled = dock_st.is_empty()
	_repair_btn.disabled = dock_st.is_empty()
	if _rearm_btn != null:
		_rearm_btn.disabled = dock_st.is_empty()
	if _commission_btn != null:
		var is_dead := str(_state.get("fidelity", "")).to_upper() == "DESTROYED"
		_commission_btn.visible = is_dead
		_commission_btn.disabled = not is_dead
	if _refit_drive_btn != null:
		_refit_drive_btn.disabled = dock_st.is_empty()
	if _refit_loadout_btn != null:
		_refit_loadout_btn.disabled = dock_st.is_empty() or _drydock_loadout_ids.is_empty()
	if _buy_ship_btn != null:
		_buy_ship_btn.disabled = dock_st.is_empty() or _drydock_hull_ids.is_empty()
	if _hangar_deposit_btn != null:
		_hangar_deposit_btn.disabled = dock_st.is_empty()
	if _hangar_withdraw_btn != null:
		_hangar_withdraw_btn.disabled = dock_st.is_empty()
	if _hangar_pump_btn != null:
		_hangar_pump_btn.disabled = dock_st.is_empty()
	if _refinery_start_btn != null:
		_refinery_start_btn.disabled = dock_st.is_empty() or _refinery_recipe_ids.is_empty()
	if _refinery_cancel_btn != null:
		_refinery_cancel_btn.disabled = _active_refinery_job_id.is_empty()
	if _charter_stop_btn != null:
		_charter_stop_btn.disabled = not _has_active_charter
	if _drive_refit_opt != null:
		var orb_d: Dictionary = _state.get("orbital_state", {}) if _state.get("orbital_state") is Dictionary else {}
		var cur_drv := str(orb_d.get("profile_id", _state.get("drive_profile", "")))
		if not cur_drv.is_empty() and cur_drv != _last_synced_drive:
			var d_idx := _drive_profile_ids.find(cur_drv)
			if d_idx >= 0:
				_drive_refit_opt.select(d_idx)
				_last_synced_drive = cur_drv

	var so: Dictionary = _state.get("standing_orders", {})
	if _offline_auto_btn != null:
		var dock_ok := bool(so.get("auto_dock_authorized", true))
		_offline_auto_btn.text = "AUTO-DOCK: %s" % ("ON" if dock_ok else "OFF")
		_offline_auto_btn.add_theme_color_override("font_color", Color("62f5a8") if dock_ok else Color("ffb84d"))
	if _reserve_btn != null:
		_reserve_btn.text = "FUEL RESERVE: %.0f kg" % float(so.get("min_fuel_reserve_kg", 30.0))
	if _max_temp_btn != null:
		_max_temp_btn.text = "MAX TEMP: %.0f K" % float(so.get("max_temp_k", 850.0))
	if _helm_seat_btn != null:
		var seats: Dictionary = _state.get("seat_owners", {})
		var helm_o := str(seats.get("helm", "") if seats.get("helm") != null else "")
		var mine := _owns_helm_seat(helm_o)
		var helm_disp := _humanize_token(helm_o.split(":")[0]) if not helm_o.is_empty() else ""
		if mine:
			_helm_seat_btn.text = "RELEASE HELM (%s)" % helm_disp
			_helm_seat_btn.add_theme_color_override("font_color", Color("ffb84d"))
		elif not helm_o.is_empty():
			_helm_seat_btn.text = "TAKEOVER HELM (%s)" % helm_disp
			_helm_seat_btn.add_theme_color_override("font_color", Color("ff8066"))
		else:
			_helm_seat_btn.text = "CLAIM HELM"
			_helm_seat_btn.add_theme_color_override("font_color", Color("8de4dd"))

	var has_active := not ap_dict.is_empty() and not (plan_status in ["IDLE", "COMPLETED", "ABORTED"])
	var is_holding := plan_status == "HOLDING" or plan_status == "PAUSED"
	if _hold_btn != null:
		_hold_btn.disabled = not has_active or is_holding
	if _resume_btn != null:
		_resume_btn.disabled = not has_active or not is_holding
	if _take_helm_btn != null:
		_take_helm_btn.disabled = not has_active
	if _abort_btn != null:
		_abort_btn.disabled = not has_active
	if _skip_flip_btn != null:
		var bt_sk: Variant = ap_dict.get("brachistochrone_telemetry")
		var can_flip := has_active and not is_holding and (str(ap_dict.get("transfer_kind", "")) == "BRACHISTOCHRONE" or ap_dict.get("flip_epoch_ns") != null)
		if can_flip and bt_sk is Dictionary and bool((bt_sk as Dictionary).get("flip_passed", false)):
			can_flip = false
		_skip_flip_btn.disabled = not can_flip
	if _skip_approach_btn != null:
		_skip_approach_btn.disabled = not has_active or is_holding

	# Diff candidate selection buttons by plan_id instead of freeing/recreating every poll
	var next_ids: Array[String] = []
	for c in _candidates:
		next_ids.push_back(str((c as Dictionary).get("plan_id", "")))
	var btn_sz := int(round(12.0 * ui_font_scale))
	if next_ids != _cand_plan_ids:
		for child in _cand_box.get_children():
			child.queue_free()
		_cand_btns.clear()
		_cand_plan_ids = next_ids
		for i in range(_candidates.size()):
			var c: Dictionary = _candidates[i]
			var idx := i
			var b := Button.new()
			b.alignment = HORIZONTAL_ALIGNMENT_LEFT
			b.add_theme_font_size_override("font_size", btn_sz)
			var tof_v := float(c.get("tof_s", 0.0))
			var tof_txt := _fmt_duration(tof_v)
			if not is_paused and eff_rate > 1.01:
				tof_txt = "%s (~%s @ %dx)" % [tof_txt, _fmt_duration(tof_v / eff_rate), cur_rate]
			var is_br := str(c.get("transfer_kind", "")) == "BRACHISTOCHRONE"
			var g_tag := (" [%.1fG FLIP]" % float(c.get("accel_g", 0.3))) if is_br else ""
			var dv_val := float(c.get("total_dv_mps", 0.0))
			var dv_txt := ("%.1f km/s" % (dv_val / 1000.0)) if dv_val >= 2000.0 else ("%.1f m/s" % dv_val)
			b.text = "%s%s%s · %s · Δv %s · Fuel %.1f kg" % [
				("▸ " if idx == _selected_idx else "  "),
				_humanize_token(str(c.get("profile_name", "PROFILE"))),
				g_tag,
				tof_txt,
				dv_txt,
				float(c.get("estimated_propellant_kg", 0.0)),
			]
			b.pressed.connect(func() -> void:
				_selected_idx = idx
				candidate_selected.emit(str(c.get("plan_id", "")))
				_refresh_candidate_highlights()
			)
			_cand_box.add_child(b)
			if not _mobile_decks.is_empty():
				_style_mobile_input(b)
			_cand_btns.push_back(b)
	else:
		for i in range(mini(_candidates.size(), _cand_btns.size())):
			var c: Dictionary = _candidates[i]
			var tof_v := float(c.get("tof_s", 0.0))
			var tof_txt := _fmt_duration(tof_v)
			if not is_paused and eff_rate > 1.01:
				tof_txt = "%s (~%s @ %dx)" % [tof_txt, _fmt_duration(tof_v / eff_rate), cur_rate]
			var is_br := str(c.get("transfer_kind", "")) == "BRACHISTOCHRONE"
			var g_tag := (" [%.1fG FLIP]" % float(c.get("accel_g", 0.3))) if is_br else ""
			var dv_val := float(c.get("total_dv_mps", 0.0))
			var dv_txt := ("%.1f km/s" % (dv_val / 1000.0)) if dv_val >= 2000.0 else ("%.1f m/s" % dv_val)
			_cand_btns[i].text = "%s%s%s · %s · Δv %s · Fuel %.1f kg" % [
				("▸ " if i == _selected_idx else "  "),
				_humanize_token(str(c.get("profile_name", "PROFILE"))),
				g_tag,
				tof_txt,
				dv_txt,
				float(c.get("estimated_propellant_kg", 0.0)),
			]
	_approve_btn.disabled = _candidates.is_empty()
	_refresh_candidate_highlights()
	if _map_canvas != null and (_mobile_decks.is_empty() or _map_canvas.is_visible_in_tree()):
		_map_canvas.queue_redraw()
	_update_mobile_map_info()
	if _mobile_vitals != null:
		_mobile_vitals.text = "Awaiting ship telemetry" if not bool(_state.get("ship_visible", false)) else (
			"Main fuel %.0f / %.0f kg  ·  RCS %.1f kg  ·  O₂ %.1f kg  ·  Drive %.0f K  ·  Hull %.0f%%" % [
				float(_state.get("main_fuel_kg", 0.0)), float(_state.get("main_fuel_cap_kg", 0.0)),
				float(_state.get("rcs_fuel_kg", 0.0)), float(_state.get("o2_kg", 0.0)),
				float(_state.get("temp_k", 0.0)), 100.0 * float(_state.get("hull_integrity", 0.0)),
			]
		)
	if _crew_maint_lbl != null:
		var cm_s: Dictionary = _state.get("crew_maintenance_summary", {}) if _state.get("crew_maintenance_summary") is Dictionary else {}
		if not cm_s.is_empty():
			var prac_s := str(cm_s.get("practice", "BALANCED"))
			var ord_arr: Array = Array(cm_s.get("active_orders", []))
			var ord_txt := "No active overhauls"
			if not ord_arr.is_empty() and ord_arr[0] is Dictionary:
				var o0: Dictionary = ord_arr[0]
				ord_txt = "Overhaul %s (%s %.0f%%)" % [_humanize_token(str(o0.get("subsystem", ""))), str(o0.get("status", "")), float(o0.get("progress_pct", 0.0))]
			_crew_maint_lbl.text = "CREW & MAINT · Souls %d · Fatigue %.0f%% · %s · Drive Wear %.0f%% · Water %.0f kg · Rations %.0f kg · %s" % [
				int(cm_s.get("souls_aboard", 1)),
				100.0 * float(cm_s.get("max_fatigue", 0.0)),
				_humanize_token(prac_s),
				100.0 * float(cm_s.get("drive_wear", 0.0)),
				float(cm_s.get("water_kg", 0.0)),
				float(cm_s.get("food_kg", 0.0)),
				ord_txt,
			]
			var docked_now := not str(_state.get("docked_station_id", "")).is_empty()
			if _crew_prov_btn != null:
				_crew_prov_btn.disabled = not docked_now
			if _crew_overhaul_btn != null:
				_crew_overhaul_btn.disabled = not docked_now
	_refresh_crew_roster_controls()
	_refresh_comms_deck_controls()
	_apply_role_gates()


func _selected_spot_qty_kg() -> float:
	var raw := _spot_qty_edit.text.strip_edges() if _spot_qty_edit != null else "50"
	var val := float(raw) if (raw.is_valid_float() or raw.is_valid_int()) else 50.0
	return clampf(val, 1.0, 2000.0)


func _selected_company_capital_cr() -> float:
	var raw := _co_cap_edit.text.strip_edges() if _co_cap_edit != null else "2500"
	var val := float(raw) if (raw.is_valid_float() or raw.is_valid_int()) else 2500.0
	return clampf(val, 250.0, 500000.0)


func _refresh_comms_deck_controls() -> void:
	if _comms_deck_box == null:
		return
	var bv: Dictionary = _state.get("bridge_view", {}) if _state.get("bridge_view") is Dictionary else {}
	var cd_v: Variant = _state.get("comms_deck", bv.get("comms_deck", _state.get("comms", {})))
	var cd: Dictionary = cd_v if cd_v is Dictionary else {}
	var brief := str(cd.get("narrative_briefing", "Guard channel open · Monitoring wideband"))
	var ah_v: Variant = cd.get("active_hail", null)
	if ah_v is Dictionary and not (ah_v as Dictionary).is_empty():
		var ah: Dictionary = ah_v
		_comms_active_hail_id = str(ah.get("id", ah.get("hail_id", "")))
		var sender := str(ah.get("sender", "UNKNOWN"))
		var tleft_v: Variant = ah.get("ticks_left", null)
		var timer_txt := (" (%.0fs)" % (float(tleft_v) / 60.0)) if tleft_v != null else ""
		_comms_deck_title_lbl.text = "INCOMING HAIL · %s%s" % [sender, timer_txt]
		_comms_deck_title_lbl.add_theme_color_override("font_color", Color("ffb275"))
		_comms_deck_hail_lbl.text = str(ah.get("text", ""))
		_comms_active_choice_ids.clear()
		var ch_list: Array = Array(ah.get("choices", [])) if ah.get("choices") is Array else []
		for i in range(_comms_choice_btns.size()):
			var b: Button = _comms_choice_btns[i]
			if i < ch_list.size() and ch_list[i] is Dictionary:
				var c_d: Dictionary = ch_list[i]
				var cid := str(c_d.get("id", ""))
				_comms_active_choice_ids.push_back(cid)
				b.text = "[%d] %s" % [i + 1, str(c_d.get("label", cid))]
				b.visible = true
				if not _mobile_decks.is_empty():
					_style_mobile_input(b)
			else:
				b.visible = false
	else:
		_comms_active_hail_id = ""
		_comms_active_choice_ids.clear()
		_comms_deck_title_lbl.text = "COMMS & ENCOUNTERS · " + brief
		_comms_deck_title_lbl.add_theme_color_override("font_color", Color("8de4dd"))
		_comms_deck_hail_lbl.text = "No active hail or encounter pending."
		for b in _comms_choice_btns:
			b.visible = false

	_comms_decode_box_id = ""
	var can_decode_docked := bool(cd.get("can_decode_docked", not str(_state.get("docked_station_id", "")).is_empty()))
	var boxes_all: Array = Array(cd.get("black_boxes", [])) if cd.get("black_boxes") is Array else []
	for bv0 in boxes_all:
		if bv0 is Dictionary and not bool((bv0 as Dictionary).get("decoded", false)) and bool((bv0 as Dictionary).get("can_decode", true)):
			var bid0 := str((bv0 as Dictionary).get("box_id", (bv0 as Dictionary).get("id", "")))
			if not bid0.is_empty():
				_comms_decode_box_id = bid0
				break
	if _comms_decode_btn != null:
		_comms_decode_btn.visible = can_decode_docked and not _comms_decode_box_id.is_empty()
		if _comms_decode_btn.visible:
			_comms_decode_btn.text = "DECODE BLACK BOX %s (+2 STANDING)" % _comms_decode_box_id
			if not _mobile_decks.is_empty():
				_style_mobile_input(_comms_decode_btn)

	if _comms_history_lbl != null:
		var hist: Array = Array(cd.get("comms_history", [])) if cd.get("comms_history") is Array else []
		if hist.is_empty():
			_comms_history_lbl.text = "Recent log: channel quiet."
		else:
			var h_lines: PackedStringArray = []
			var start_i := maxi(0, hist.size() - 3)
			for hi in range(hist.size() - 1, start_i - 1, -1):
				if hist[hi] is Dictionary:
					var hd: Dictionary = hist[hi]
					var out_n := str(hd.get("outcome_note", ""))
					var ch_v: Variant = hd.get("choice", null)
					var tail := (" — " + out_n) if not out_n.is_empty() else ((" -> " + str(ch_v)) if ch_v != null else " [OPEN]")
					h_lines.push_back("%s: %s%s" % [str(hd.get("sender", "Comms")), str(hd.get("summary", hd.get("text", ""))), tail])
			_comms_history_lbl.text = "Recent log:\n" + "\n".join(h_lines)


func _apply_role_gates() -> void:
	if not bool(_state.get("ship_visible", false)):
		return
	var can_cmd := bool(_state.get("can_command_ship", true))
	var can_helm := bool(_state.get("can_helm_ship", can_cmd))
	var can_trade := bool(_state.get("can_trade_ship", can_cmd))
	if not can_cmd:
		for ctrl in [
			_plot_btn, _approve_btn, _hold_btn, _resume_btn, _take_helm_btn, _abort_btn,
			_skip_flip_btn, _skip_approach_btn, _offline_auto_btn, _reserve_btn, _max_temp_btn,
			_helm_seat_btn, _hail_btn, _accept_ctr_btn, _load_ctr_btn, _deliver_ctr_btn,
			_cancel_ctr_btn, _enroll_standing_btn, _accept_bounty_btn, _cancel_bounty_btn,
			_buy_spot_btn, _sell_spot_btn, _stop_xfer_btn, _refuel_btn, _refuel_full_btn,
			_rcs_btn, _repair_btn, _rearm_btn, _commission_btn, _refit_drive_btn, _refit_loadout_btn,
			_buy_ship_btn, _range_refit_btn, _hangar_deposit_btn, _hangar_withdraw_btn, _hangar_pump_btn,
			_refinery_start_btn, _refinery_cancel_btn, _crew_practice_opt, _crew_inspect_btn, _crew_prov_btn,
			_crew_overhaul_btn, _crew_order_act_btn, _crew_order_cancel_btn, _crew_member_act_btn,
			_pax_primary_btn, _pax_divert_btn, _pax_cancel_btn, _fleet_ops_primary_btn, _fleet_ops_nav_btn,
			_refuel_he3_btn, _tender_refuel_btn, _tender_offload_btn, _rad_decon_btn,
			_charter_start_btn, _charter_stop_btn, _co_found_btn, _co_assign_btn,
			_co_route_start_btn, _co_route_toggle_btn, _ambient_toggle_btn, _ambient_events_trigger_btn,
			_sector_crisis_trigger_btn, _rescue_fly_btn, _comms_decode_btn,
		]:
			if ctrl != null:
				ctrl.disabled = true
		for cb in _comms_choice_btns:
			cb.disabled = true
	else:
		for cb in _comms_choice_btns:
			cb.disabled = false
		if _crew_practice_opt != null:
			_crew_practice_opt.disabled = false
		if not can_helm and _helm_seat_btn != null:
			_helm_seat_btn.disabled = true
		if not can_trade:
			for tc in [_accept_ctr_btn, _load_ctr_btn, _deliver_ctr_btn, _cancel_ctr_btn, _buy_spot_btn, _sell_spot_btn, _pax_primary_btn]:
				if tc != null:
					tc.disabled = true


func _refresh_crew_roster_controls() -> void:
	var docked_now := not str(_state.get("docked_station_id", "")).is_empty()
	var co_v: Variant = _state.get("crew_ops", {})
	var pool_v: Variant = _state.get("crew_pool", {})
	var co_d: Dictionary = co_v if co_v is Dictionary else {}
	var pool_d: Dictionary = pool_v if pool_v is Dictionary else {}
	var wos: Array = Array(co_d.get("work_orders", []))
	_active_maint_order_id = ""
	_active_maint_order_status = ""
	for wv in wos:
		if wv is Dictionary:
			var ws := str((wv as Dictionary).get("status", "")).to_upper()
			if ws == "IN_PROGRESS" or ws == "PAUSED":
				_active_maint_order_id = str((wv as Dictionary).get("order_id", ""))
				_active_maint_order_status = ws
				break
	if _crew_order_act_btn != null:
		_crew_order_act_btn.visible = not _active_maint_order_id.is_empty()
		_crew_order_act_btn.text = "RESUME WORK" if _active_maint_order_status == "PAUSED" else "CANCEL WORK"
		_crew_order_act_btn.disabled = (_active_maint_order_status == "PAUSED" and not docked_now)
	if _crew_order_cancel_btn != null:
		_crew_order_cancel_btn.visible = (not _active_maint_order_id.is_empty() and _active_maint_order_status == "PAUSED")
		_crew_order_cancel_btn.disabled = not _crew_order_cancel_btn.visible

	if _crew_member_opt == null:
		return
	var acts: Array[Dictionary] = []
	var sig_parts: PackedStringArray = []
	for cmv in Array(co_d.get("crew", [])):
		if cmv is Dictionary:
			var cm: Dictionary = cmv
			var cid := str(cm.get("crew_id", ""))
			var nm := str(cm.get("name", "Crew"))
			var role_s := _humanize_token(str(cm.get("role", "")))
			var slot_s := str(cm.get("watch_slot", "ALPHA"))
			var hlth := float(cm.get("health", 1.0))
			var fat := float(cm.get("fatigue", 0.0))
			if hlth < 0.95 or fat > 0.65:
				var lbl := "Treat %s (%s · %.0f%% hp)" % [nm, role_s, hlth * 100.0]
				acts.push_back({"label": lbl, "btn": "TREAT CREW", "payload": {"action": "treat_crew", "crew_id": cid}})
				sig_parts.push_back("T:" + cid)
			var next_slot := "ALPHA" if slot_s == "REST" else "REST"
			var lbl_w := "%s (%s · %s -> %s)" % [nm, role_s, slot_s, next_slot]
			acts.push_back({"label": lbl_w, "btn": "SET WATCH" if next_slot == "ALPHA" else "SEND REST", "payload": {"action": "set_watch", "crew_id": cid, "watch_slot": next_slot}})
			sig_parts.push_back("W:" + cid + ":" + slot_s)
	if docked_now:
		for cnv in Array(pool_d.get("candidates", [])):
			if cnv is Dictionary and bool((cnv as Dictionary).get("available", false)):
				var cn: Dictionary = cnv
				var cnd_id := str(cn.get("candidate_id", ""))
				var lbl_h := "Hire %s (%s · %.0f Cr/d)" % [str(cn.get("name", "")), _humanize_token(str(cn.get("role", ""))), float(cn.get("daily_wage_cr", 0.0))]
				acts.push_back({"label": lbl_h, "btn": "HIRE RELIEF", "payload": {"action": "hire_crew", "candidate_id": cnd_id}})
				sig_parts.push_back("H:" + cnd_id)
	var new_sig := "|".join(sig_parts)
	if new_sig != _crew_roster_sig:
		var prev_idx := _crew_member_opt.selected
		_crew_roster_sig = new_sig
		_crew_roster_actions = acts
		_crew_member_opt.clear()
		if acts.is_empty():
			_crew_member_opt.add_item("Syncing crew roster & relief pool...", 0)
		else:
			for i in range(acts.size()):
				_crew_member_opt.add_item(str(acts[i].get("label", "")), i)
			_crew_member_opt.select(clampi(prev_idx, 0, acts.size() - 1))
	else:
		_crew_roster_actions = acts
	_sync_crew_member_btn()


func _sync_crew_member_btn() -> void:
	if _crew_member_act_btn == null or _crew_member_opt == null:
		return
	var idx := _crew_member_opt.selected
	if idx >= 0 and idx < _crew_roster_actions.size():
		_crew_member_act_btn.text = str(_crew_roster_actions[idx].get("btn", "CREW ACTION"))
		_crew_member_act_btn.disabled = false
	else:
		_crew_member_act_btn.text = "CREW ACTION"
		_crew_member_act_btn.disabled = true


func _refresh_company_controls() -> void:
	if _company_ops_row == null:
		return
	var cos_arr: Array = Array(_state.get("companies", []))
	var cur_sid := str(_state.get("ship_id", ""))
	if cos_arr.is_empty() or not (cos_arr[0] is Dictionary):
		_active_company_id = ""
		_active_company_route_id = ""
		_active_company_route_status = ""
		if _co_name_edit != null:
			_co_name_edit.visible = true
		if _co_cap_edit != null:
			_co_cap_edit.visible = true
		if _co_found_btn != null:
			_co_found_btn.visible = true
		if _co_assign_btn != null:
			_co_assign_btn.visible = false
		if _co_route_src_opt != null:
			_co_route_src_opt.visible = false
		if _co_route_dst_opt != null:
			_co_route_dst_opt.visible = false
		if _co_route_comm_opt != null:
			_co_route_comm_opt.visible = false
		if _co_route_kg_edit != null:
			_co_route_kg_edit.visible = false
		if _co_route_start_btn != null:
			_co_route_start_btn.visible = false
		if _co_route_toggle_btn != null:
			_co_route_toggle_btn.visible = false
		return

	var co: Dictionary = cos_arr[0]
	_active_company_id = str(co.get("company_id", ""))
	var sids: Array = Array(co.get("ship_ids", []))
	var rts: Array = Array(co.get("routes", []))
	_active_company_route_id = ""
	_active_company_route_status = ""
	for rv in rts:
		if rv is Dictionary:
			var rs := str((rv as Dictionary).get("status", "")).to_upper()
			if rs == "ACTIVE" or rs == "PAUSED":
				_active_company_route_id = str((rv as Dictionary).get("route_id", ""))
				_active_company_route_status = rs
				break
	if _co_name_edit != null:
		_co_name_edit.visible = false
	if _co_cap_edit != null:
		_co_cap_edit.visible = false
	if _co_found_btn != null:
		_co_found_btn.visible = false
	if _co_assign_btn != null:
		_co_assign_btn.visible = (not cur_sid.is_empty() and not (cur_sid in sids))
	if _co_route_src_opt != null:
		_co_route_src_opt.visible = not sids.is_empty()
	if _co_route_dst_opt != null:
		_co_route_dst_opt.visible = not sids.is_empty()
	if _co_route_comm_opt != null:
		_co_route_comm_opt.visible = not sids.is_empty()
	if _co_route_kg_edit != null:
		_co_route_kg_edit.visible = not sids.is_empty()
	if _co_route_start_btn != null:
		_co_route_start_btn.visible = not sids.is_empty()
	if _co_route_toggle_btn != null:
		_co_route_toggle_btn.visible = not _active_company_route_id.is_empty()
		_co_route_toggle_btn.text = "RESUME ROUTE" if _active_company_route_status == "PAUSED" else "PAUSE ROUTE"


func _refresh_passenger_watch(px: Dictionary) -> void:
	var brief: Dictionary = px.get("watch_brief") if px.get("watch_brief") is Dictionary else {}
	var candidate: Dictionary = px.get("watch_candidate") if px.get("watch_candidate") is Dictionary else {}
	var can_manage := bool(px.get("can_manage_watch", false))
	var shown := not brief.is_empty() or (can_manage and not candidate.is_empty())
	_passenger_watch.visible = shown
	if not shown:
		_watch_manifest = ""
		_watch_last_action_sig = ""
		return
	var record := candidate if brief.is_empty() else brief
	_watch_manifest = str(record.get("manifest_id", ""))
	_watch_quiet_mode = bool(brief.get("quiet_mode", false))
	var quiet_tag := " · QUIET" if _watch_quiet_mode else ""
	var lines: PackedStringArray = ["WATCH OFFICER BRIEF · %s%s" % [str(record.get("title", "")), quiet_tag]]
	var can_book := {"refuel_main": false, "resupply_provisions": false, "dockyard_inspection": false}
	_watch_ready_booking_id = ""
	_watch_cancel_booking_id = ""
	var has_practice_opt := false
	_watch_rest_crew_id = ""
	if brief.is_empty():
		lines.append("Follow the changes aboard during this voyage.")
	else:
		var rb: Dictionary = brief.get("return_brief") if brief.get("return_brief") is Dictionary else {}
		if not rb.is_empty():
			lines.append("POSITION: %s | %s" % [str(rb.get("current_position", "")), str(rb.get("completed_leg", ""))])
			var exp_list: Array = rb.get("expired_choices", [])
			if not exp_list.is_empty():
				lines.append("CLOSED WHILE AWAY: %s" % "; ".join(PackedStringArray(exp_list)))
		var gn: Dictionary = brief.get("grouped_notices") if brief.get("grouped_notices") is Dictionary else {}
		var act_ids: PackedStringArray = []
		for n_v in Array(gn.get("actionable", [])):
			if n_v is Dictionary:
				act_ids.append(str(n_v.get("id", "")))
				lines.append("[ACTION] %s — %s" % [str(n_v.get("title", "")), str(n_v.get("detail", ""))])
		var act_sig := "%s:%s" % [_watch_manifest, "|".join(act_ids)]
		if not _watch_last_action_sig.is_empty() and not act_ids.is_empty() and act_sig != _watch_last_action_sig:
			if _pu_audio_enabled and not _watch_quiet_mode:
				pu_audio_cue_requested.emit("hail")
		_watch_last_action_sig = act_sig
		for n_v in Array(gn.get("advisory", [])):
			if n_v is Dictionary:
				lines.append("[ADVICE] %s — %s" % [str(n_v.get("title", "")), str(n_v.get("detail", ""))])
		if not _watch_quiet_mode:
			for n_v in Array(gn.get("chatter", [])):
				if n_v is Dictionary:
					lines.append("[NOTE] %s" % str(n_v.get("detail", "")))
		var da: Dictionary = brief.get("destination_advice") if brief.get("destination_advice") is Dictionary else {}
		if not da.is_empty() and str(brief.get("status", "")) == "active":
			lines.append("DESTINATION: %s" % str(da.get("port_condition_summary", "")))
			var booked_kinds: Dictionary = {}
			for bk_v in Array(brief.get("bookings", [])):
				if bk_v is Dictionary:
					var st_b := str(bk_v.get("status", ""))
					if st_b in ["BOOKED", "READY_AT_BERTH"]:
						booked_kinds[str(bk_v.get("service_kind", ""))] = true
						if _watch_cancel_booking_id.is_empty():
							_watch_cancel_booking_id = str(bk_v.get("booking_id", ""))
					if st_b == "READY_AT_BERTH" and _watch_ready_booking_id.is_empty():
						_watch_ready_booking_id = str(bk_v.get("booking_id", ""))
					lines.append("[BOOKING %s] %s @ %s — %s" % [
						st_b.replace("_", " "), str(bk_v.get("label", "")),
						str(bk_v.get("station_name", "")), str(bk_v.get("note", "")),
					])
			for off_v in Array(da.get("service_offers", [])):
				if off_v is Dictionary:
					var sk := str(off_v.get("service_kind", ""))
					if bool(off_v.get("available", false)) and not booked_kinds.has(sk):
						can_book[sk] = true
		for w_v in Array(brief.get("optional_work", [])):
			if w_v is Dictionary:
				var wa := str(w_v.get("action", ""))
				if wa == "watch_set_practice":
					has_practice_opt = true
					_watch_next_practice = str(w_v.get("practice", "CONSERVATIVE"))
				elif wa == "watch_rest_crew":
					_watch_rest_crew_id = str(w_v.get("crew_id", ""))
		for entry: Dictionary in brief.get("entries", []):
			lines.append(str(entry.get("text", "")))
		for line: String in brief.get("lines", []):
			lines.append(line)
		lines.append(str(brief.get("next_step", "")))
	_passenger_watch_text.text = "\n".join(lines)
	var active_brief := can_manage and not brief.is_empty() and str(brief.get("status", "")) == "active"
	_watch_buttons["watch_open"].visible = can_manage and brief.is_empty()
	_watch_buttons["watch_dismiss"].visible = can_manage and not brief.is_empty()
	var meal_pending := can_manage and bool(brief.get("meal_pending", false))
	_watch_buttons["watch_serve_meal"].visible = meal_pending
	_watch_buttons["watch_serve_meal"].disabled = not bool(brief.get("can_serve_meal", false))
	_watch_buttons["watch_keep_stores"].visible = meal_pending
	_watch_buttons["watch_book_refuel"].visible = active_brief and bool(can_book["refuel_main"])
	_watch_buttons["watch_book_provisions"].visible = active_brief and bool(can_book["resupply_provisions"])
	_watch_buttons["watch_book_inspection"].visible = active_brief and bool(can_book["dockyard_inspection"])
	_watch_buttons["watch_fulfill_booking"].visible = can_manage and not _watch_ready_booking_id.is_empty()
	_watch_buttons["watch_cancel_booking"].visible = can_manage and not _watch_cancel_booking_id.is_empty()
	_watch_buttons["watch_set_practice"].visible = active_brief and has_practice_opt
	_watch_buttons["watch_set_practice"].text = "EASE DRIVE WEAR" if _watch_next_practice == "CONSERVATIVE" else "BALANCED PRACTICE"
	_watch_buttons["watch_rest_crew"].visible = active_brief and not _watch_rest_crew_id.is_empty()
	_watch_buttons["watch_set_quiet_mode"].visible = can_manage and not brief.is_empty()
	_watch_buttons["watch_set_quiet_mode"].text = "QUIET MODE: ON" if _watch_quiet_mode else "QUIET MODE: OFF"


func _refresh_passenger_controls() -> void:
	if _pax_manifest_opt == null:
		return
	var px_v: Variant = _state.get("passengers", {})
	var px: Dictionary = px_v if px_v is Dictionary else {}
	_refresh_passenger_watch(px)
	var dock_st := str(_state.get("docked_station_id", ""))
	var free_b := int(px.get("free_berths", 0))
	var cls_rank_map := {"THIRD_CLASS": 1, "SECOND_CLASS": 2, "FIRST_CLASS": 3}
	var ship_cls := str(px.get("cabin_class", "SECOND_CLASS"))
	var ship_cls_rank := int(cls_rank_map.get(ship_cls, 2))
	var items: Array[Dictionary] = []
	var sig_parts: PackedStringArray = []

	for mv in Array(px.get("active_manifests", [])):
		if mv is Dictionary:
			var m: Dictionary = mv
			var mid := str(m.get("manifest_id", ""))
			var st := str(m.get("status", "")).to_upper()
			var orig := str(m.get("current_station_id", m.get("origin_station_id", "")))
			var dst := str(m.get("dest_station_id", ""))
			var p_act := ""
			var p_lbl := "IN TRANSIT"
			if st == "ACCEPTED" and dock_st == orig:
				p_act = "board"
				p_lbl = "BOARD PAX"
			elif st == "BOARDED" and dock_st == dst:
				p_act = "disembark"
				p_lbl = "DISEMBARK (+%.0f Cr)" % float(m.get("fare_cr", 0.0))
			var can_divert := (st == "BOARDED" and not dock_st.is_empty() and dock_st != dst)
			var can_cancel := (st == "ACCEPTED" or (st == "BOARDED" and not dock_st.is_empty()))
			var row_lbl := "[%s] %s (%d pax -> %s)" % [st, str(m.get("title", "")), int(m.get("pax_count", 0)), _pretty_station(dst)]
			items.push_back({
				"manifest_id": mid,
				"revision": int(m.get("revision", 1)),
				"label": row_lbl,
				"primary_action": p_act,
				"primary_label": p_lbl,
				"can_divert": can_divert,
				"can_cancel": can_cancel,
			})
			sig_parts.push_back("A:%s:%s:%s" % [mid, st, dock_st])

	for mv in Array(px.get("diverted_rescues", [])):
		if mv is Dictionary:
			var m: Dictionary = mv
			var mid := str(m.get("manifest_id", ""))
			var dst := str(m.get("dest_station_id", ""))
			var div_st := str(m.get("diverted_station_id", ""))
			var can_r := (dock_st == div_st and free_b >= int(m.get("pax_count", 1)))
			items.push_back({
				"manifest_id": mid,
				"revision": int(m.get("revision", 1)),
				"label": "[RESCUE] %s (%d pax @ %s -> %s)" % [str(m.get("title", "")), int(m.get("pax_count", 0)), _pretty_station(div_st), _pretty_station(dst)],
				"primary_action": "rescue" if can_r else "",
				"primary_label": "RESCUE BOARD" if can_r else "DOCK AT RESCUE BERTH",
				"can_divert": false,
				"can_cancel": false,
			})
			sig_parts.push_back("R:%s:%s" % [mid, str(can_r)])

	for mv in Array(px.get("available_services", [])):
		if mv is Dictionary:
			var m: Dictionary = mv
			var mid := str(m.get("manifest_id", ""))
			var cnt := int(m.get("pax_count", 1))
			var dst := str(m.get("dest_station_id", ""))
			var req_cls := str(m.get("cabin_class", "SECOND_CLASS"))
			var req_rank := int(cls_rank_map.get(req_cls, 2))
			var cls_lbl := str(m.get("cabin_class_label", "2nd Class"))
			var cls_ok := ship_cls_rank >= req_rank
			var berth_ok := free_b >= cnt
			var fits := cls_ok and berth_ok
			var act_lbl := "ACCEPT PAX"
			if not cls_ok:
				act_lbl = "NEED 1ST CLASS" if req_cls == "FIRST_CLASS" else "NEED 2ND CLASS"
			elif not berth_ok:
				act_lbl = "NEED %d BERTHS" % cnt
			items.push_back({
				"manifest_id": mid,
				"revision": int(m.get("revision", 1)),
				"label": "[%s · %s] %s (%d pax -> %s · %.0f Cr gross)" % [cls_lbl, str(m.get("route_pace", "Scheduled")), str(m.get("title", "")), cnt, _pretty_station(dst), float(m.get("fare_cr", 0.0))],
				"primary_action": "accept" if fits else "",
				"primary_label": act_lbl,
				"can_divert": false,
				"can_cancel": false,
			})
			sig_parts.push_back("S:%s:%s:%s" % [mid, str(fits), req_cls])

	var new_sig := "|".join(sig_parts)
	if new_sig != _pax_sig:
		var prev_idx := _pax_manifest_opt.selected
		_pax_sig = new_sig
		_pax_items = items
		_pax_manifest_opt.clear()
		if items.is_empty():
			_pax_manifest_opt.add_item("Dock at a hub to view passenger rotations...", 0)
		else:
			for i in range(items.size()):
				_pax_manifest_opt.add_item(str(items[i].get("label", "")), i)
			_pax_manifest_opt.select(clampi(prev_idx, 0, items.size() - 1))
	else:
		_pax_items = items
	_sync_pax_action_buttons()


func _sync_pax_action_buttons() -> void:
	if _pax_primary_btn == null or _pax_manifest_opt == null:
		return
	var idx := _pax_manifest_opt.selected
	if idx < 0 or idx >= _pax_items.size():
		_pax_primary_btn.text = "ACCEPT PAX"
		_pax_primary_btn.disabled = true
		if _pax_divert_btn != null:
			_pax_divert_btn.visible = false
		if _pax_cancel_btn != null:
			_pax_cancel_btn.visible = false
		return
	var it: Dictionary = _pax_items[idx]
	var act_p := str(it.get("primary_action", ""))
	_pax_primary_btn.text = str(it.get("primary_label", "PASSENGERS"))
	_pax_primary_btn.disabled = act_p.is_empty()
	if _pax_divert_btn != null:
		_pax_divert_btn.visible = bool(it.get("can_divert", false))
	if _pax_cancel_btn != null:
		_pax_cancel_btn.visible = bool(it.get("can_cancel", false))


func _refresh_fleet_ops_controls() -> void:
	var fo_v: Variant = _state.get("fleet_ops", {})
	var fo: Dictionary = fo_v if fo_v is Dictionary else {}
	var pb_v: Variant = _state.get("phase_b_summary", {})
	var pb: Dictionary = pb_v if pb_v is Dictionary else {}
	if _fleet_ops_lbl != null:
		if not fo.is_empty() and bool(fo.get("ok", false)):
			var pr: Dictionary = fo.get("propellant", {}) if fo.get("propellant") is Dictionary else {}
			var env: Dictionary = fo.get("environment", {}) if fo.get("environment") is Dictionary else {}
			var cr: Dictionary = fo.get("crew_readiness", {}) if fo.get("crew_readiness") is Dictionary else {}
			var t_st: Variant = fo.get("tender_ready_station")
			var t_txt := (" · Tender @ %s" % _pretty_station(str((t_st as Dictionary).get("station_id", "")))) if t_st is Dictionary else ""
			var lb_txt := ""
			var lbs_v: Variant = fo.get("leaderboards", {})
			if lbs_v is Dictionary:
				for lb_k in (lbs_v as Dictionary).keys():
					var rows_v: Variant = (lbs_v as Dictionary).get(lb_k)
					if rows_v is Array and not (rows_v as Array).is_empty() and (rows_v as Array)[0] is Dictionary:
						var top_r: Dictionary = (rows_v as Array)[0]
						lb_txt = " · Best %s %.1fs (%s)" % [str(top_r.get("ship_id", "")), float(top_r.get("elapsed_s", 0.0)), str(top_r.get("medal", ""))]
						break
			_fleet_ops_lbl.text = "FLEET ROLES · Berth %s · Lab T%d · Crew %d/%d · He-3 %.1f kg · Rad %.0f mSv · Fatigue %.0f%%%s%s" % [
				_humanize_token(str(fo.get("hull_berth_size", "MEDIUM"))),
				int(fo.get("science_lab_tier", 0)),
				int(cr.get("active_crew", 1)),
				int(cr.get("min_crew", 2)),
				float(pr.get("fusion_pellets_kg", 12.0)),
				float(env.get("radiation_dose_msv", 0.0)),
				100.0 * float(env.get("structural_fatigue", 0.0)),
				t_txt,
				lb_txt,
			]
		elif not pb.is_empty():
			_fleet_ops_lbl.text = "FLEET ROLES · Berth %s · Crew Shortfall %d · He-3 %.1f kg · Rad %.0f mSv" % [
				_humanize_token(str(pb.get("hull_berth_size", "MEDIUM"))),
				int(pb.get("crew_shortfall", 0)),
				float(pb.get("fusion_pellets_kg", 12.0)),
				float(pb.get("radiation_dose_msv", 0.0)),
			]
	var has_tender := fo.get("tender_ready_station") is Dictionary
	if _tender_refuel_btn != null:
		_tender_refuel_btn.disabled = not has_tender
	if _tender_offload_btn != null:
		_tender_offload_btn.disabled = (not has_tender) or float(_state.get("cargo_mass_kg", 0.0)) <= 0.1
	if _rad_decon_btn != null:
		var env_d: Dictionary = fo.get("environment", {}) if fo.get("environment") is Dictionary else {}
		var rad_msv := float(env_d.get("radiation_dose_msv", pb.get("radiation_dose_msv", 0.0)))
		var docked_rad := not str(_state.get("docked_station_id", "")).is_empty()
		_rad_decon_btn.disabled = (not docked_rad) or rad_msv <= 0.05
	if _fleet_ops_opt == null:
		return
	var cur_sid := str(_state.get("ship_id", ""))
	var cur_acct := str(_state.get("account_id", ""))
	var lab_t := int(fo.get("science_lab_tier", 0))
	var items: Array[Dictionary] = []
	var sig_p: PackedStringArray = []
	for svv in Array(fo.get("surveys", [])):
		if svv is Dictionary:
			var sv: Dictionary = svv
			var sid_s := str(sv.get("survey_id", ""))
			var st := str(sv.get("status", "OFFERED")).to_upper()
			var req_t := int(sv.get("required_lab_tier", 0))
			var act_lbl := "ACCEPT SURVEY"
			var pay: Dictionary = {}
			if st == "OFFERED" and lab_t >= req_t:
				pay = {"action": "accept_survey", "survey_id": sid_s}
			elif st == "OFFERED":
				act_lbl = "NEED LAB T%d" % req_t
			elif st == "ACTIVE" and str(sv.get("assigned_ship_id", "")) == cur_sid:
				act_lbl = "COLLECT SAMPLE"
				pay = {"action": "collect_sample", "survey_id": sid_s}
			elif st == "SAMPLED" and str(sv.get("assigned_ship_id", "")) == cur_sid:
				act_lbl = "DELIVER SAMPLE"
				pay = {"action": "deliver_sample", "survey_id": sid_s}
			items.push_back({"label": "[SCI/%s] %s (+%.0f Cr)" % [st, str(sv.get("title", "")), float(sv.get("bounty_cr", 0.0))], "btn": act_lbl, "payload": pay, "nav_target_id": str(sv.get("rendezvous_target_id", "")) if st == "ACTIVE" else ""})
			sig_p.push_back("SV:%s:%s:%d" % [sid_s, st, lab_t])
			if st == "SAMPLED" and str(sv.get("assigned_ship_id", "")) == cur_sid:
				items.push_back({"label": "[SCI/TRANSMIT] %s (65%% · +%.0f Cr)" % [str(sv.get("title", "")), float(sv.get("bounty_cr", 0.0)) * 0.65], "btn": "TRANSMIT DATA (65%)", "payload": {"action": "transmit_data", "survey_id": sid_s}, "nav_target_id": ""})
				sig_p.push_back("SVTX:%s" % sid_s)
	var ar_v: Variant = fo.get("active_race")
	if ar_v is Dictionary and not (ar_v as Dictionary).is_empty():
		var ar: Dictionary = ar_v
		items.push_back({"label": "[RACE ACTIVE] %s · Gate %d" % [str(ar.get("circuit_id", "")), int(ar.get("next_gate_index", 0))], "btn": "ABANDON RACE", "payload": {"action": "abandon_race", "run_id": str(ar.get("run_id", ""))}, "nav_target_id": str(ar.get("next_gate_target_id", ""))})
		sig_p.push_back("AR:%s:%d" % [str(ar.get("run_id", "")), int(ar.get("next_gate_index", 0))])
	else:
		for cv in Array(fo.get("circuits", [])):
			if cv is Dictionary:
				var c: Dictionary = cv
				var cid := str(c.get("circuit_id", ""))
				var fee := float(c.get("entry_fee_cr", 0.0))
				var label := "[RACE] %s · %.0f Cr entry · Gold less fee %.0f Cr before expenses" % [
					str(c.get("title", "")), fee, float(c.get("gold_payout_cr", 0.0)) - fee,
				]
				if int(c.get("purse_cooldown_s", 0)) > 0:
					label += " · %s sim purse cooldown" % _fmt_duration(float(c.get("purse_cooldown_s", 0)))
				items.push_back({"label": label, "btn": "ENTER RACE", "payload": {"action": "enter_race", "circuit_id": cid}, "nav_target_id": ""})
				sig_p.push_back("RC:%s" % cid)
	for evv in Array(fo.get("escorts", [])):
		if evv is Dictionary:
			var e: Dictionary = evv
			var eid := str(e.get("escort_id", ""))
			var st_e := str(e.get("status", "OFFERED")).to_upper()
			var is_party := (not cur_acct.is_empty() and (str(e.get("issuer_account_id", "")) == cur_acct or str(e.get("escort_account_id", "")) == cur_acct)) or str(e.get("convoy_ship_id", "")) == cur_sid
			var pay_e: Dictionary = {}
			var btn_e := st_e
			if st_e == "OFFERED" and str(e.get("convoy_ship_id", "")) != cur_sid:
				pay_e = {"action": "accept_escort", "escort_id": eid}
				btn_e = "ACCEPT ESCORT"
			elif st_e in ["OFFERED", "ACTIVE"] and is_party:
				pay_e = {"action": "cancel_escort", "escort_id": eid}
				btn_e = "CANCEL ESCORT"
			items.push_back({"label": "[ESCORT/%s] %s (+%.0f Cr)" % [st_e, str(e.get("title", "")), float(e.get("reward_cr", 0.0))], "btn": btn_e, "payload": pay_e, "nav_target_id": str(e.get("rendezvous_target_id", "")) if st_e == "ACTIVE" else ""})
			sig_p.push_back("ES:%s:%s:%s" % [eid, st_e, btn_e])
	var escort_dst := _dest_station_id if not _dest_station_id.is_empty() else "ceres_high_depot"
	if not cur_sid.is_empty() and not escort_dst.is_empty():
		items.push_back({"label": "[ESCORT/POST] Request Convoy Escort to %s (300 Cr)" % _pretty_station(escort_dst), "btn": "POST ESCORT (300 Cr)", "payload": {"action": "post_escort", "dest_station_id": escort_dst, "reward_cr": 300.0}, "nav_target_id": ""})
		sig_p.push_back("ESPOST:" + escort_dst)
	var new_sig := "|".join(sig_p)
	if new_sig != _fleet_ops_sig:
		var prev_i := _fleet_ops_opt.selected
		_fleet_ops_sig = new_sig
		_fleet_ops_items = items
		_fleet_ops_opt.clear()
		if items.is_empty():
			_fleet_ops_opt.add_item("Connect to view science, racing & escort ops...", 0)
		else:
			for i in range(items.size()):
				_fleet_ops_opt.add_item(str(items[i].get("label", "")), i)
			_fleet_ops_opt.select(clampi(prev_i, 0, items.size() - 1))
	else:
		_fleet_ops_items = items
	_sync_fleet_ops_buttons()


func _sync_fleet_ops_buttons() -> void:
	if _fleet_ops_primary_btn == null or _fleet_ops_opt == null:
		return
	var idx := _fleet_ops_opt.selected
	if idx < 0 or idx >= _fleet_ops_items.size():
		_fleet_ops_primary_btn.text = "RUN ROLE OP"
		_fleet_ops_primary_btn.disabled = true
		if _fleet_ops_nav_btn != null:
			_fleet_ops_nav_btn.disabled = true
		return
	var it: Dictionary = _fleet_ops_items[idx]
	_fleet_ops_primary_btn.text = str(it.get("btn", "RUN ROLE OP"))
	var pay: Variant = it.get("payload", {})
	_fleet_ops_primary_btn.disabled = not (pay is Dictionary and not (pay as Dictionary).is_empty())
	if _fleet_ops_nav_btn != null:
		var ntid := str(it.get("nav_target_id", ""))
		_fleet_ops_nav_btn.disabled = ntid.is_empty()


func _refresh_candidate_highlights() -> void:
	for i in range(_cand_btns.size()):
		var b := _cand_btns[i]
		var txt := b.text.trim_prefix("▸ ").trim_prefix("  ")
		b.text = ("▸ " if i == _selected_idx else "  ") + txt
		b.add_theme_color_override("font_color", Color("62f5a8") if i == _selected_idx else Color("d8e2f0"))
	if _cand_meta_lbl != null:
		if _selected_idx >= 0 and _selected_idx < _candidates.size():
			var sc: Dictionary = _candidates[_selected_idx]
			var alts: Array = Array(sc.get("alternate_stations", []))
			var alt_names: Array[String] = []
			for a in alts:
				if a is Dictionary:
					alt_names.push_back(_pretty_station(str((a as Dictionary).get("station_id", ""))))
			var bp_str := str(sc.get("burn_profile", ""))
			var br_note := ""
			if str(sc.get("transfer_kind", "")) == "BRACHISTOCHRONE":
				var dep_ns := float(str(sc.get("depart_epoch_ns", "0")))
				var fl_ns := float(str(sc.get("flip_epoch_ns", "0")))
				var fl_dt := maxf(0.0, (fl_ns - dep_ns) / 1e9)
				br_note = " · %.2fG · %s · Flip T+%s" % [float(sc.get("accel_g", 0.3)), bp_str if not bp_str.is_empty() else "ACCEL->FLIP->BRAKE", _fmt_duration(fl_dt)]
			else:
				br_note = " · Revs %d" % int(sc.get("n_revs", 0))
			_cand_meta_lbl.visible = true
			_cand_meta_lbl.text = "ROUTE: %s · %s%s · Frame %s · LT %.1f s%s" % [
				_humanize_token(str(sc.get("transfer_kind", "INTRA_SOI"))),
				_humanize_token(str(sc.get("arrival_mode", "DOCK"))),
				br_note,
				_pretty_frame(str(sc.get("trajectory_frame", ""))),
				float(sc.get("light_delay_s", 0.0)),
				(" · Alternates: " + ", ".join(alt_names)) if not alt_names.is_empty() else "",
			]
		else:
			_cand_meta_lbl.visible = false
			_cand_meta_lbl.text = ""


func _refresh_burn_timeline_card(
	ap_dict: Dictionary,
	abs_sum: Dictionary,
	plan_status: String,
	plan_phase: String,
	bt: Dictionary,
	eff_rate: float,
	cur_rate: int,
	is_paused: bool
) -> void:
	if _burn_timeline_card == null:
		return
	var has_active := not ap_dict.is_empty() and not (plan_status in ["IDLE", "COMPLETED", "ABORTED", "FAILED"])
	_burn_timeline_card.visible = has_active
	if not has_active:
		return
	var ph := str(bt.get("burn_phase", plan_phase if not plan_phase.is_empty() else "ACCEL")).to_upper()
	var flip_done := bool(bt.get("flip_passed", false)) or ph in ["BRAKE", "APPROACH", "DOCKING", "HOLD", "ARRIVED"]
	var s_accel := "done" if (ph == "FLIP" or flip_done) else "active"
	var s_flip := "active" if ph == "FLIP" else ("done" if flip_done else "todo")
	var s_brake := "active" if flip_done else "todo"
	_apply_burn_seg_style(_burn_seg_accel, "1. ACCEL BURN", s_accel)
	_apply_burn_seg_style(_burn_seg_flip, "2. 180° FLIP", s_flip)
	_apply_burn_seg_style(_burn_seg_brake, "3. BRAKE & DOCK", s_brake)
	if _burn_eta_lbl != null:
		var eta_val: Variant = abs_sum.get("eta_s", ap_dict.get("eta_s"))
		var sim_txt := "--"
		var wall_txt := "--"
		if eta_val != null:
			var eta_s := maxf(0.0, float(eta_val))
			sim_txt = _fmt_duration(eta_s)
			if is_paused or eff_rate <= 0.0:
				wall_txt = "PAUSED"
			elif absf(eff_rate - 1.0) < 0.01:
				wall_txt = sim_txt
			else:
				wall_txt = "%s (at %dx)" % [_fmt_duration(eta_s / eff_rate), cur_rate]
		var g_val := float(bt.get("accel_g", ap_dict.get("accel_g", 0.3)))
		var flip_in := ""
		if bt.get("flip_in_s") != null and not flip_done:
			flip_in = " · Flip in %s" % _fmt_duration(maxf(0.0, float(bt.get("flip_in_s", 0.0))))
		_burn_eta_lbl.text = "Drive %.2fG%s · Sim ETA %s · Real-world wait %s" % [g_val, flip_in, sim_txt, wall_txt]


func _apply_burn_seg_style(lbl: Label, base_title: String, state: String) -> void:
	if lbl == null:
		return
	if state == "done":
		lbl.text = "[DONE] " + base_title
		lbl.add_theme_color_override("font_color", Color("62f5a8"))
	elif state == "active":
		lbl.text = "[ACTIVE] " + base_title
		lbl.add_theme_color_override("font_color", Color("8de4dd"))
	else:
		lbl.text = "[NEXT] " + base_title
		lbl.add_theme_color_override("font_color", Color("9ab6d1"))


func _observe_pu_audio_transitions(dock_st: String, xfer_count: int) -> void:
	var cur_ship := str(_state.get("ship_id", ""))
	if cur_ship != _audio_ship_id:
		_audio_ship_id = cur_ship
		_audio_seeded = false
	var ap_d: Dictionary = _state.get("active_plan", {}) if _state.get("active_plan") is Dictionary else {}
	var abs_d: Dictionary = _state.get("absence_summary", {}) if _state.get("absence_summary") is Dictionary else {}
	var plan_st := str(abs_d.get("plan_status", ap_d.get("status", "IDLE"))).to_upper()
	var bv: Dictionary = _state.get("bridge_view", {}) if _state.get("bridge_view") is Dictionary else {}
	var cd: Dictionary = bv.get("comms_deck", {}) if bv.get("comms_deck") is Dictionary else {}
	var ah: Variant = cd.get("active_hail")
	var hail_id := str((ah as Dictionary).get("id", (ah as Dictionary).get("hail_id", ""))) if ah is Dictionary else ""
	var ps: Dictionary = _state.get("pilot_summary", {}) if _state.get("pilot_summary") is Dictionary else {}
	var attn := str(ps.get("attention_level", "OK")).to_upper()
	if not _audio_seeded:
		_audio_seeded = true
		_audio_last_dock = dock_st
		_audio_last_plan = plan_st
		_audio_last_xfer_cnt = xfer_count
		_audio_last_hail = hail_id
		_audio_last_attn = attn
		return
	if _pu_audio_enabled:
		if not dock_st.is_empty() and _audio_last_dock.is_empty():
			pu_audio_cue_requested.emit("dock")
		elif dock_st.is_empty() and not _audio_last_dock.is_empty():
			pu_audio_cue_requested.emit("undock")
		if plan_st == "EXECUTING" and _audio_last_plan != "EXECUTING":
			pu_audio_cue_requested.emit("burn")
		if _audio_last_xfer_cnt > 0 and xfer_count == 0:
			pu_audio_cue_requested.emit("cargo")
		if not hail_id.is_empty() and hail_id != _audio_last_hail:
			pu_audio_cue_requested.emit("hail")
		if attn == "ALERT" and _audio_last_attn != "ALERT":
			pu_audio_cue_requested.emit("alert")
	_audio_last_dock = dock_st
	_audio_last_plan = plan_st
	_audio_last_xfer_cnt = xfer_count
	_audio_last_hail = hail_id
	_audio_last_attn = attn


func _refresh_visual_shipyard_and_range(dd: Dictionary) -> void:
	if _range_readout_lbl == null or _range_calc_grid == null or _shipyard_cards_grid == null:
		return
	var rc_v: Variant = dd.get("range_calculator")
	var rc: Dictionary = rc_v if rc_v is Dictionary else {}
	if dd.is_empty() or not bool(dd.get("ok", false)) or rc.is_empty():
		if not _visual_shipyard_sig.is_empty() or _range_calc_grid.get_child_count() > 0 or _shipyard_cards_grid.get_child_count() > 0:
			_visual_shipyard_sig = ""
			_range_drive_sig = ""
			for c1 in _range_calc_grid.get_children():
				_range_calc_grid.remove_child(c1)
				c1.queue_free()
			for c2 in _shipyard_cards_grid.get_children():
				_shipyard_cards_grid.remove_child(c2)
				c2.queue_free()
		_range_readout_lbl.text = "Sign in and select a ship to calculate Sol range & compare hulls."
		if _range_refit_btn != null:
			_range_refit_btn.disabled = true
			_range_refit_btn.text = "REFIT DRIVE"
		return

	var dps: Array = Array(rc.get("drive_profiles", []))
	var dp_sig_p := PackedStringArray()
	for d_v in dps:
		if d_v is Dictionary:
			var dp: Dictionary = d_v
			dp_sig_p.push_back("%s:%s:%.2f" % [str(dp.get("profile_id", "")), str(dp.get("equipped", false)), float(dp.get("current_dv_km_s", 0.0))])
	var next_dp_sig := "|".join(dp_sig_p)
	if _range_drive_opt != null and next_dp_sig != _range_drive_sig:
		_range_drive_sig = next_dp_sig
		var keep_id := _range_profile_ids[_range_drive_opt.selected] if (_range_drive_opt.selected >= 0 and _range_drive_opt.selected < _range_profile_ids.size()) else ""
		_range_drive_opt.clear()
		_range_profile_ids.clear()
		for d_v in dps:
			if d_v is Dictionary:
				var dp: Dictionary = d_v
				var pid_s := str(dp.get("profile_id", ""))
				_range_profile_ids.push_back(pid_s)
				var eq := bool(dp.get("equipped", false))
				var tag := " [INSTALLED]" if eq else (" (%.0f Cr)" % float(dp.get("cost_cr", 250.0)))
				_range_drive_opt.add_item("%s%s · %.1f km/s max" % [str(dp.get("name", pid_s)), tag, float(dp.get("full_tank_dv_km_s", 0.0))])
		var sel_i := _range_profile_ids.find(keep_id)
		if sel_i < 0:
			sel_i = _range_profile_ids.find(str(rc.get("current_drive_profile", "")))
		if sel_i >= 0:
			_range_drive_opt.select(sel_i)
		elif not _range_profile_ids.is_empty():
			_range_drive_opt.select(0)

	var sel_idx := _range_drive_opt.selected if _range_drive_opt != null else -1
	var sel_prof_id := _range_profile_ids[sel_idx] if (sel_idx >= 0 and sel_idx < _range_profile_ids.size()) else str(rc.get("current_drive_profile", ""))
	var sel_prof: Dictionary = {}
	for d_v in dps:
		if d_v is Dictionary and str((d_v as Dictionary).get("profile_id", "")) == sel_prof_id:
			sel_prof = d_v
			break

	var cur_dv := float(sel_prof.get("current_dv_km_s", rc.get("current_dv_km_s", 0.0)))
	var full_dv := float(sel_prof.get("full_tank_dv_km_s", rc.get("full_tank_dv_km_s", 0.0)))
	_range_readout_lbl.text = "Fuel %.0f/%.0f kg · Reach: %.1f km/s (%.1f km/s full tank)" % [
		float(rc.get("main_fuel_kg", 0.0)),
		float(rc.get("main_fuel_cap_kg", 0.0)),
		cur_dv,
		full_dv,
	]
	var dock_st := str(dd.get("docked_station_id", "") if dd.get("docked_station_id") != null else "")
	var is_equipped := bool(sel_prof.get("equipped", false)) if not sel_prof.is_empty() else false
	if _range_refit_btn != null:
		_range_refit_btn.disabled = dock_st.is_empty() or sel_prof.is_empty() or is_equipped
		_range_refit_btn.text = "DRIVE INSTALLED" if is_equipped else ("REFIT DRIVE (%.0f Cr)" % float(sel_prof.get("cost_cr", 250.0)))

	var hulls: Array = Array(dd.get("shipyard_hulls", []))
	var reach_v: Variant = sel_prof.get("reachability", rc.get("reachability", {}))
	var reach_d: Dictionary = reach_v if reach_v is Dictionary else {}
	var full_sig := "%s|%s|%d|%s|%d|%.2f" % [
		sel_prof_id, dock_st, int(dd.get("quote_revision", 0)), str(cur_dv), hulls.size(), ui_font_scale
	]
	if full_sig == _visual_shipyard_sig:
		return
	_visual_shipyard_sig = full_sig

	for c1 in _range_calc_grid.get_children():
		_range_calc_grid.remove_child(c1)
		c1.queue_free()
	var sm_sz := int(round(11.0 * ui_font_scale))
	var hdr_sz := int(round(13.0 * ui_font_scale))
	var btn_sz := int(round(12.0 * ui_font_scale))
	for r_key in reach_d.keys():
		var rv_i: Variant = reach_d[r_key]
		if not (rv_i is Dictionary):
			continue
		var info: Dictionary = rv_i
		var ok_r := bool(info.get("reachable", false))
		var chip := PanelContainer.new()
		chip.name = "PuRangeChip_%s" % str(r_key)
		var ch_sb := StyleBoxFlat.new()
		ch_sb.bg_color = Color(0.03, 0.12, 0.08, 0.92) if ok_r else Color(0.14, 0.07, 0.05, 0.92)
		ch_sb.border_color = Color(0.38, 0.96, 0.66, 0.72) if ok_r else Color(1.0, 0.56, 0.38, 0.68)
		ch_sb.set_border_width_all(1)
		ch_sb.set_content_margin_all(6)
		chip.add_theme_stylebox_override("panel", ch_sb)
		_range_calc_grid.add_child(chip)

		var ch_v := VBoxContainer.new()
		ch_v.add_theme_constant_override("separation", 2)
		chip.add_child(ch_v)
		var ch_t := Label.new()
		ch_t.text = "%s %s" % ["REACHABLE" if ok_r else "MULTI-HOP", str(info.get("label", str(r_key)))]
		ch_t.add_theme_font_override("font", ExpanseTheme.mono_bold())
		ch_t.add_theme_font_size_override("font_size", sm_sz)
		ch_t.add_theme_color_override("font_color", Color("62f5a8") if ok_r else Color("ffb84d"))
		ch_v.add_child(ch_t)
		var ch_n := Label.new()
		ch_n.text = str(info.get("note", ""))
		ch_n.add_theme_font_size_override("font_size", sm_sz)
		ch_n.add_theme_color_override("font_color", Color("eef4ff"))
		ch_v.add_child(ch_n)

	for c2 in _shipyard_cards_grid.get_children():
		_shipyard_cards_grid.remove_child(c2)
		c2.queue_free()
	for hv in hulls:
		if not (hv is Dictionary):
			continue
		var hd: Dictionary = hv
		var hid := str(hd.get("hull_id", ""))
		var hname := str(hd.get("name", _humanize_token(hid)))
		var elig := bool(hd.get("eligible", false))
		var ref_r := str(hd.get("refusal_reason", "") if hd.get("refusal_reason") != null else "")
		var lock_txt := _humanize_token(ref_r)
		var scard := PanelContainer.new()
		scard.name = "PuShipyardCard_%s" % hid
		var ss_sb := StyleBoxFlat.new()
		ss_sb.bg_color = Color(0.024, 0.056, 0.11, 0.94)
		ss_sb.border_color = Color(0.38, 0.96, 0.66, 0.68) if elig else Color(0.45, 0.56, 0.68, 0.42)
		ss_sb.set_border_width_all(1)
		ss_sb.border_width_left = 4
		ss_sb.set_content_margin_all(7)
		scard.add_theme_stylebox_override("panel", ss_sb)
		_shipyard_cards_grid.add_child(scard)

		var sv := VBoxContainer.new()
		sv.add_theme_constant_override("separation", 3)
		scard.add_child(sv)

		var st_r := HFlowContainer.new()
		st_r.add_theme_constant_override("h_separation", 8)
		st_r.add_theme_constant_override("v_separation", 2)
		sv.add_child(st_r)
		var sh_n := Label.new()
		sh_n.text = hname
		sh_n.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		sh_n.add_theme_font_override("font", ExpanseTheme.mono_bold())
		sh_n.add_theme_font_size_override("font_size", hdr_sz)
		sh_n.add_theme_color_override("font_color", Color("eef4ff"))
		st_r.add_child(sh_n)
		var sh_c := Label.new()
		sh_c.text = "%.0f Cr" % float(hd.get("cost_cr", 0.0))
		sh_c.add_theme_font_override("font", ExpanseTheme.mono_bold())
		sh_c.add_theme_font_size_override("font_size", sm_sz)
		sh_c.add_theme_color_override("font_color", Color("62f5a8") if elig else Color("9ab6d1"))
		st_r.add_child(sh_c)

		var sh_role := Label.new()
		sh_role.text = str(hd.get("recommended_role", _humanize_token(str(hd.get("role_class", "hull")))))
		sh_role.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		sh_role.add_theme_font_size_override("font_size", sm_sz)
		sh_role.add_theme_color_override("font_color", Color("8de4dd"))
		sv.add_child(sh_role)

		var sh_spec := Label.new()
		var cabin_short_map := {"THIRD_CLASS": "3rd Class", "SECOND_CLASS": "2nd Class", "FIRST_CLASS": "1st Class"}
		var cab_tag := str(cabin_short_map.get(str(hd.get("cabin_class", "SECOND_CLASS")), "2nd Class"))
		var trait_bits := PackedStringArray([
			"Cargo %.0f kg" % float(hd.get("cargo_cap_kg", 0.0)),
			"Fuel %.0f kg" % float(hd.get("fuel_cap_kg", 0.0)),
			"Mass %.0f kg" % float(hd.get("dry_mass_kg", 0.0)),
			"Berths %d (%s)" % [int(hd.get("hab_berths", 0)), cab_tag],
			"Min Crew %d" % int(hd.get("min_crew", 1)),
		])
		if float(hd.get("mining_yield_multiplier", 1.0)) > 1.05:
			trait_bits.push_back("Mining %.1fx" % float(hd.get("mining_yield_multiplier", 1.0)))
		if float(hd.get("signature_multiplier", 1.0)) < 0.95:
			trait_bits.push_back("Stealth %.2fx IR" % float(hd.get("signature_multiplier", 1.0)))
		if float(hd.get("sensor_range_multiplier", 1.0)) > 1.05:
			trait_bits.push_back("Sensors %.2fx" % float(hd.get("sensor_range_multiplier", 1.0)))
		if int(hd.get("science_lab_tier", 0)) > 0:
			trait_bits.push_back("Science Lab T%d" % int(hd.get("science_lab_tier", 0)))
		sh_spec.text = " · ".join(trait_bits)
		sh_spec.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		sh_spec.add_theme_font_override("font", ExpanseTheme.mono_font())
		sh_spec.add_theme_font_size_override("font_size", sm_sz)
		sh_spec.add_theme_color_override("font_color", Color("b8d7ee"))
		sv.add_child(sh_spec)

		var sh_wep := Label.new()
		var lore_s := str(hd.get("lore_summary", ""))
		sh_wep.text = ("Weapons: %s — %s" % [str(hd.get("weapons_summary", "Standard")), lore_s]) if not lore_s.is_empty() else ("Weapons: %s" % str(hd.get("weapons_summary", "Standard")))
		sh_wep.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		sh_wep.add_theme_font_size_override("font_size", sm_sz)
		sh_wep.add_theme_color_override("font_color", Color("9ab6d1"))
		sv.add_child(sh_wep)

		var buy_b := Button.new()
		buy_b.name = "VisualBuyHullBtn_%s" % hid
		buy_b.text = ("BUY %s" % hname.to_upper()) if elig else ("LOCKED (%s)" % (lock_txt if not lock_txt.is_empty() else "Unavailable"))
		buy_b.disabled = not elig
		buy_b.add_theme_font_size_override("font_size", btn_sz)
		buy_b.add_theme_color_override("font_color", Color("62f5a8") if elig else Color("9ab6d1"))
		var use_drv := sel_prof_id if not sel_prof_id.is_empty() else "epstein_torch"
		buy_b.pressed.connect(func() -> void: purchase_ship_requested.emit(hid, use_drv))
		sv.add_child(buy_b)


func _sync_story_arcs_toggle_label(arc_cnt: int, is_open: bool) -> void:
	if _story_arcs_toggle_btn == null:
		return
	var act_tag := ""
	var sa_v: Variant = _state.get("story_arcs", {})
	if sa_v is Dictionary:
		var act_v: Variant = (sa_v as Dictionary).get("active_arc", {})
		if act_v is Dictionary and not (act_v as Dictionary).is_empty():
			var act_d: Dictionary = act_v
			act_tag = " · %s %d/%d" % [
				str(act_d.get("title", "")),
				int(act_d.get("chapter_index", 0)) + 1,
				maxi(1, int(act_d.get("total_chapters", 3))),
			]
	_story_arcs_toggle_btn.text = "FACTION STORY ARCS (%d arcs%s) [%s]" % [
		arc_cnt,
		act_tag,
		"-" if is_open else "+",
	]


func _resolve_story_arc_choice(arc_d: Dictionary, ch_opts: Array) -> String:
	var aid := str(arc_d.get("arc_id", ""))
	var srv_raw: Variant = arc_d.get("selected_choice_id", "")
	var srv_c := str(srv_raw) if srv_raw != null else ""
	var prev_srv := str(_story_arc_srv_choice_by_id.get(aid, ""))
	if not srv_c.is_empty() and srv_c != prev_srv:
		_story_arc_srv_choice_by_id[aid] = srv_c
		_story_arc_choice_by_id[aid] = srv_c
	var cur := str(_story_arc_choice_by_id.get(aid, ""))
	if cur.is_empty() and not srv_c.is_empty():
		cur = srv_c
	if cur.is_empty() and not ch_opts.is_empty() and ch_opts[0] is Dictionary:
		cur = str((ch_opts[0] as Dictionary).get("choice_id", ""))
	if not aid.is_empty() and not cur.is_empty():
		_story_arc_choice_by_id[aid] = cur
	return cur


func _refresh_story_arcs() -> void:
	if _story_arcs_readout_lbl == null or _story_arc_cards_grid == null:
		return
	var sa_v: Variant = _state.get("story_arcs", {})
	var sa: Dictionary = sa_v if sa_v is Dictionary else {}
	var arcs: Array = Array(sa.get("arcs", [])) if sa.get("arcs") is Array else []
	if sa.is_empty() or arcs.is_empty():
		if not _story_arcs_sig.is_empty() or _story_arc_cards_grid.get_child_count() > 0:
			_story_arcs_sig = ""
			for c in _story_arc_cards_grid.get_children():
				_story_arc_cards_grid.remove_child(c)
				c.queue_free()
		_story_arcs_readout_lbl.text = "Sign in to view multi-chapter faction story arcs, choices & payouts."
		_sync_story_arcs_toggle_label(0, _story_arcs_box.visible if _story_arcs_box != null else false)
		return

	var done_cnt := 0
	var sig_parts := PackedStringArray()
	sig_parts.push_back(str(sa.get("revision", 0)))
	sig_parts.push_back(str(sa.get("ship_id", _state.get("ship_id", ""))))
	var unlock_ids: Array = Array(sa.get("unlock_ids", [])) if sa.get("unlock_ids") is Array else []
	sig_parts.push_back(",".join(PackedStringArray(unlock_ids)))
	for av in arcs:
		if not (av is Dictionary):
			continue
		var ad: Dictionary = av
		var aid := str(ad.get("arc_id", ""))
		var ast := str(ad.get("status", "AVAILABLE")).to_upper()
		if ast == "COMPLETED":
			done_cnt += 1
		var ch_v: Variant = ad.get("current_chapter", {})
		var ch_d: Dictionary = ch_v if ch_v is Dictionary else {}
		var ch_opts: Array = Array(ch_d.get("choices", [])) if ch_d.get("choices") is Array else []
		var sel_c := _resolve_story_arc_choice(ad, ch_opts)
		var comp_arr: Array = Array(ad.get("completed_chapters", [])) if ad.get("completed_chapters") is Array else []
		sig_parts.push_back("%s:%s:%s:%d:%s:%s:%s" % [
			aid,
			ast,
			str(ad.get("chapter_index", 0)),
			comp_arr.size(),
			sel_c,
			str(ch_d.get("objective_met", false)),
			str(ch_d.get("objective_status", "")),
		])

	var u_suffix := ""
	var unlock_objs: Array = Array(sa.get("unlocks", [])) if sa.get("unlocks") is Array else []
	if not unlock_objs.is_empty():
		var u_names := PackedStringArray()
		for uov in unlock_objs:
			if uov is Dictionary:
				u_names.push_back(str((uov as Dictionary).get("title", "")))
		if not u_names.is_empty():
			u_suffix = " · Unlocks: %s" % ", ".join(u_names)
	var act_v: Variant = sa.get("active_arc", {})
	if act_v is Dictionary and not (act_v as Dictionary).is_empty():
		var act_d: Dictionary = act_v
		_story_arcs_readout_lbl.text = "Active: %s (%s) — Chapter %d/%d%s" % [
			str(act_d.get("title", "")),
			str(act_d.get("faction_name", "")),
			int(act_d.get("chapter_index", 0)) + 1,
			maxi(1, int(act_d.get("total_chapters", 3))),
			u_suffix,
		]
	else:
		_story_arcs_readout_lbl.text = "%d Story Arcs (%d completed) — start an arc to unlock multi-chapter objectives & payouts.%s" % [arcs.size(), done_cnt, u_suffix]
	var contacts: Variant = sa.get("civilian_contacts", [])
	if contacts is Array and not contacts.is_empty():
		_story_arcs_readout_lbl.text += "\n" + "\n".join(PackedStringArray(contacts))
	_sync_story_arcs_toggle_label(arcs.size(), _story_arcs_box.visible if _story_arcs_box != null else false)

	var journeys: Array = Array(sa.get("journeys", [])) if sa.get("journeys") is Array else []
	if journeys.is_empty() and sa.get("journey") is Dictionary:
		journeys.append(sa.get("journey"))
	if _mobile_journey_row != null:
		if not journeys.is_empty() and journeys[0] is Dictionary:
			var j0: Dictionary = journeys[0]
			var jid0 := str(j0.get("arc_id", ""))
			var jtitle := str(j0.get("title", "Journey"))
			var jtask := str(j0.get("task", ""))
			var jfstat := str(j0.get("freight_status", ""))
			var jtxt := "JOURNEY · %s — %s%s" % [jtitle, jtask, (" · " + jfstat) if not jfstat.is_empty() else ""]
			_mobile_journey_lbl.text = jtxt
			_mobile_journey_row.visible = true
			if bool(j0.get("can_start", false)) or bool(j0.get("can_resume", false)):
				_mobile_journey_action_kind = "start_story"
				_mobile_journey_action_id = jid0
				_mobile_journey_btn.text = "Resume journey" if bool(j0.get("can_resume", false)) else str(j0.get("start_label", "Open dispatch"))
				_mobile_journey_btn.visible = true
			else:
				var jact := str(j0.get("action", "")).to_lower()
				_mobile_journey_action_kind = "open_deck"
				if jact in ["comms", "crises", "events", "salvage"]:
					_mobile_journey_action_id = "CRISES"
					_mobile_journey_btn.text = "Open Events & Comms"
				elif jact in ["science", "service", "drydock"]:
					_mobile_journey_action_id = "SERVICE"
					_mobile_journey_btn.text = "Open Service"
				elif jact in ["charter", "company", "career"]:
					_mobile_journey_action_id = "CAREER"
					_mobile_journey_btn.text = "Open Career"
				elif jact == "mining":
					_mobile_journey_action_id = "MINING"
					_mobile_journey_btn.text = "Open Mining"
				else:
					_mobile_journey_action_id = "CAREER"
					_mobile_journey_btn.text = "Open Journal"
				_mobile_journey_btn.visible = true
			_style_mobile_input(_mobile_journey_btn)
		else:
			_mobile_journey_row.visible = false
	var journey_texts: Array[String] = []
	for journey in journeys:
		var lines := PackedStringArray()
		for key in ["title", "task", "note"]:
			var line := str(journey.get(key, ""))
			if not line.is_empty():
				lines.append(line)
		for window in [["remaining_s", "Journal window"], ["rescue_remaining_s", "Rescue grant"]]:
			var seconds: Variant = journey.get(window[0])
			if seconds != null:
				lines.append("%s · %d sim min" % [window[1], ceili(float(seconds) / 60.0)])
		var journal_text := "\n".join(lines)
		journey_texts.append(journal_text)
		sig_parts.append(str([journey.get("arc_id"), journal_text, journey.get("start_label"),
			journey.get("can_start", false), journey.get("can_resume", false)]))
	var new_sig := ";".join(sig_parts)
	var card_count := arcs.size() + journeys.size()
	if new_sig == _story_arcs_sig and _story_arc_cards_grid.get_child_count() == card_count:
		return
	_story_arcs_sig = new_sig
	for c in _story_arc_cards_grid.get_children():
		_story_arc_cards_grid.remove_child(c)
		c.queue_free()

	var hdr_sz := int(round(13.0 * ui_font_scale))
	var sm_sz := int(round(11.0 * ui_font_scale))
	var btn_sz := int(round(12.0 * ui_font_scale))
	for index in journeys.size():
		var journey: Dictionary = journeys[index]
		var journey_id := str(journey.get("arc_id", ""))

		var journal := VBoxContainer.new()
		journal.name = "PuCivilianJourneyJournal_" + journey_id
		_story_arc_cards_grid.add_child(journal)
		var entry := Label.new()
		entry.text = journey_texts[index]
		entry.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		entry.add_theme_font_size_override("font_size", hdr_sz)
		journal.add_child(entry)
		if bool(journey.get("can_start", false)) or bool(journey.get("can_resume", false)):
			var open_dispatch := Button.new()
			open_dispatch.text = "Resume journey" if bool(journey.get("can_resume", false)) else str(journey.get("start_label", "Open dispatch"))
			open_dispatch.pressed.connect(func() -> void: story_arc_start_requested.emit(journey_id))
			journal.add_child(open_dispatch)
		if not _mobile_decks.is_empty():
			_make_mobile_targets(journal)

	for av in arcs:
		if not (av is Dictionary):
			continue
		var ad: Dictionary = av
		var aid := str(ad.get("arc_id", ""))
		var ast := str(ad.get("status", "AVAILABLE")).to_upper()
		var ch_v: Variant = ad.get("current_chapter", {})
		var ch_d: Dictionary = ch_v if ch_v is Dictionary else {}
		var is_act := (ast == "ACTIVE" and not ch_d.is_empty())
		var comp_arr: Array = Array(ad.get("completed_chapters", [])) if ad.get("completed_chapters") is Array else []
		var tot_ch := maxi(1, int(ad.get("total_chapters", 3)))

		var card := PanelContainer.new()
		card.name = "PuStoryArcCard_%s" % aid
		var csb := StyleBoxFlat.new()
		csb.bg_color = Color(0.03, 0.08, 0.14, 0.94) if is_act else Color(0.02, 0.05, 0.10, 0.92)
		if is_act:
			csb.border_color = Color(0.38, 0.96, 0.66, 0.85)
		elif ast == "COMPLETED":
			csb.border_color = Color(0.42, 0.88, 0.62, 0.72)
		else:
			csb.border_color = Color(1.0, 0.82, 0.40, 0.48)
		csb.set_border_width_all(1)
		csb.border_width_left = 4
		csb.set_content_margin_all(7)
		card.add_theme_stylebox_override("panel", csb)
		_story_arc_cards_grid.add_child(card)

		var cv := VBoxContainer.new()
		cv.add_theme_constant_override("separation", 4)
		card.add_child(cv)

		var top_r := HFlowContainer.new()
		top_r.add_theme_constant_override("h_separation", 8)
		top_r.add_theme_constant_override("v_separation", 2)
		cv.add_child(top_r)

		var title_l := Label.new()
		title_l.text = "%s (%s)" % [str(ad.get("title", aid)), str(ad.get("faction_name", ""))]
		title_l.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		title_l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		title_l.add_theme_font_override("font", ExpanseTheme.mono_bold())
		title_l.add_theme_font_size_override("font_size", hdr_sz)
		title_l.add_theme_color_override("font_color", Color("eef4ff"))
		top_r.add_child(title_l)

		var st_l := Label.new()
		st_l.text = "%s %d/%d" % [ast, comp_arr.size(), tot_ch]
		st_l.add_theme_font_override("font", ExpanseTheme.mono_bold())
		st_l.add_theme_font_size_override("font_size", sm_sz)
		st_l.add_theme_color_override("font_color", Color("62f5a8") if ast == "COMPLETED" else (Color("8de4dd") if is_act else Color("9ab6d1")))
		top_r.add_child(st_l)

		var sum_l := Label.new()
		sum_l.text = str(ad.get("summary", ""))
		sum_l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		sum_l.add_theme_font_size_override("font_size", sm_sz)
		sum_l.add_theme_color_override("font_color", Color("b8d7ee"))
		cv.add_child(sum_l)

		var ulbl_txt := str(ad.get("completion_unlock_label", "") if ad.get("completion_unlock_label") != null else "")
		if not ulbl_txt.is_empty():
			var ul_l := Label.new()
			ul_l.text = "COMPLETION UNLOCK: %s" % ulbl_txt
			ul_l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
			ul_l.add_theme_font_override("font", ExpanseTheme.mono_font())
			ul_l.add_theme_font_size_override("font_size", sm_sz)
			ul_l.add_theme_color_override("font_color", Color("8de4dd"))
			cv.add_child(ul_l)

		if is_act:
			var obj_met := bool(ch_d.get("objective_met", false))
			var obj_l := Label.new()
			obj_l.text = "%s: %s" % [str(ch_d.get("title", "")), str(ch_d.get("objective_hint", ""))]
			obj_l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
			obj_l.add_theme_font_override("font", ExpanseTheme.mono_bold())
			obj_l.add_theme_font_size_override("font_size", sm_sz)
			obj_l.add_theme_color_override("font_color", Color("62f5a8"))
			cv.add_child(obj_l)

			var ost_txt := str(ch_d.get("objective_status", "") if ch_d.get("objective_status") != null else "")
			if not ost_txt.is_empty():
				var ost_l := Label.new()
				ost_l.text = ost_txt
				ost_l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
				ost_l.add_theme_font_override("font", ExpanseTheme.mono_font())
				ost_l.add_theme_font_size_override("font_size", sm_sz)
				ost_l.add_theme_color_override("font_color", Color("62f5a8") if obj_met else Color("ffb84d"))
				cv.add_child(ost_l)

			var ch_opts: Array = Array(ch_d.get("choices", [])) if ch_d.get("choices") is Array else []
			var active_cid := _resolve_story_arc_choice(ad, ch_opts)
			if not ch_opts.is_empty():
				var opt_row := HFlowContainer.new()
				opt_row.add_theme_constant_override("h_separation", 6)
				opt_row.add_theme_constant_override("v_separation", 4)
				cv.add_child(opt_row)
				for ov in ch_opts:
					if not (ov is Dictionary):
						continue
					var od: Dictionary = ov
					var opt_cid := str(od.get("choice_id", ""))
					var picked := (opt_cid == active_cid)
					var ob := Button.new()
					ob.name = "StoryChoiceBtn_%s_%s" % [aid, opt_cid]
					ob.toggle_mode = true
					ob.button_pressed = picked
					ob.text = str(od.get("label", opt_cid))
					ob.add_theme_font_size_override("font_size", btn_sz)
					ob.add_theme_color_override("font_color", Color("62f5a8") if picked else Color("b8d7ee"))
					ob.pressed.connect(func() -> void:
						_story_arc_choice_by_id[aid] = opt_cid
						_story_arcs_sig = ""
						story_arc_choice_requested.emit(aid, opt_cid)
						_refresh_story_arcs()
						_refresh_active_mission_card()
					)
					opt_row.add_child(ob)

			var claim_b := Button.new()
			claim_b.name = "StoryClaimBtn_%s" % aid
			claim_b.text = "CLAIM CHAPTER REWARD" if obj_met else "OBJECTIVE INCOMPLETE"
			claim_b.disabled = not obj_met
			claim_b.add_theme_font_size_override("font_size", btn_sz)
			claim_b.add_theme_color_override("font_color", Color("62f5a8") if obj_met else Color("9ab6d1"))
			claim_b.pressed.connect(func() -> void:
				var cid_send := str(_story_arc_choice_by_id.get(aid, active_cid))
				story_arc_claim_requested.emit(aid, cid_send)
			)
			cv.add_child(claim_b)
		elif ast != "COMPLETED":
			var start_b := Button.new()
			start_b.name = "StoryStartBtn_%s" % aid
			start_b.text = "START STORY ARC"
			start_b.add_theme_font_size_override("font_size", btn_sz)
			start_b.add_theme_color_override("font_color", Color("62f5a8"))
			start_b.pressed.connect(func() -> void: story_arc_start_requested.emit(aid))
			cv.add_child(start_b)
		if not _mobile_decks.is_empty():
			_make_mobile_targets(card)


func _refresh_fire_solution_banner() -> void:
	if _fire_sol_banner_lbl == null:
		return
	var bv: Dictionary = _state.get("bridge_view", {}) if _state.get("bridge_view") is Dictionary else {}
	var cbt: Dictionary = bv.get("combat", {}) if bv.get("combat") is Dictionary else {}
	var salvos_v: Variant = bv.get("salvos", _state.get("salvos", []))
	var inc_cnt := 0
	var near_tti := 999.0
	if salvos_v is Array:
		for sl_v in (salvos_v as Array):
			if sl_v is Dictionary and bool((sl_v as Dictionary).get("incoming", false)):
				inc_cnt += 1
				if (sl_v as Dictionary).get("tti_s") != null:
					near_tti = minf(near_tti, float((sl_v as Dictionary).get("tti_s", 999.0)))
	var fs_v: Variant = cbt.get("fire_solution", _state.get("fire_solution", null))
	if inc_cnt > 0:
		var tti_s_txt := ("%.1fs" % near_tti) if near_tti < 900.0 else "?"
		_fire_sol_banner_lbl.text = "INCOMING TORPEDO (%d · Impact in %s) — Set PDC: INTERCEPT & deploy CHAFF!" % [inc_cnt, tti_s_txt]
		_fire_sol_banner_lbl.add_theme_color_override("font_color", Color("ff8066"))
		_fire_sol_banner_lbl.visible = true
	elif fs_v is Dictionary and not (fs_v as Dictionary).is_empty():
		var fs: Dictionary = fs_v
		var locked := bool(fs.get("locked", false))
		var aligned := bool(fs.get("boresight_aligned", false)) and bool(fs.get("rail_in_range", false))
		_fire_sol_banner_lbl.text = "FIRE SOLUTION · %s %s · %.1f km · Closing %.0f m/s — %s" % [
			"LOCKED" if locked else "CONTACT",
			str(fs.get("target_id", "")).to_upper(),
			float(fs.get("range_km", 0.0)),
			float(fs.get("closing_mps", 0.0)),
			str(fs.get("advice", "Ready")),
		]
		_fire_sol_banner_lbl.add_theme_color_override("font_color", Color("62f5a8") if (locked and aligned) else (Color("ffb275") if locked else Color("8de4dd")))
		_fire_sol_banner_lbl.visible = true
	else:
		_fire_sol_banner_lbl.visible = false
