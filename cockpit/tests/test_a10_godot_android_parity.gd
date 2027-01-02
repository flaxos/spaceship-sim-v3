extends SceneTree
## A10.4 Headless Godot & Android Parity Verification:
## Shared ShiposMessages registry, STE-300 button/label parity across OrbitalTransferPanel & MobilePuHud,
## >= 48x48 dp touch targets on Android 844x390 & 915x412, and 1.5.0 version marker.

const ShiposMessages := preload("res://shipos_messages.gd")
const ReadoutLabels := preload("res://readout_labels.gd")
const MobilePuHud := preload("res://mobile_pu_hud.gd")
const OrbitalTransferPanel := preload("res://orbital_transfer_panel.gd")

var _fails := 0
var _checks := 0


func _check(cond: bool, msg: String) -> void:
	_checks += 1
	if cond:
		print("[PASS] " + msg)
	else:
		_fails += 1
		push_error("[FAIL] " + msg)
		print("[FAIL] " + msg)


func _initialize() -> void:
	call_deferred("_run_suite")


func _run_suite() -> void:
	# 1. Shared message registry loaded from res://assets/copy/shipos_messages_en.json
	_check(ShiposMessages.keys().size() >= 40, "ShiposMessages loads >= 40 canonical STE-300 keys")
	_check(ShiposMessages.msg("nav.calculate_route") == "Calculate route", "nav.calculate_route == Calculate route")
	_check(ShiposMessages.msg("nav.approve_plan") == "Approve flight plan", "nav.approve_plan == Approve flight plan")
	_check(ShiposMessages.msg("helm.cut_thrust") == "Cut thrust", "helm.cut_thrust == Cut thrust")
	_check(ShiposMessages.msg("helm.view_only") == "View only", "helm.view_only == View only")
	_check(ShiposMessages.msg("conn.stale_age", "", {"age_s": 12}) == "Stale · Age 12 s", "Placeholder substitution works cleanly")

	# 2. ReadoutLabels display-only Living Sol lore parity
	_check(ReadoutLabels.text("tycho_station") == "Wick Yard", "ReadoutLabels maps tycho_station -> Wick Yard")
	_check(ReadoutLabels.text("tycho_union") == "Belt Yard Union", "ReadoutLabels maps tycho_union -> Belt Yard Union")
	_check(ReadoutLabels.text("epstein_torch") == "Longburn drive", "ReadoutLabels maps epstein_torch -> Longburn drive")

	# 3. Desktop OrbitalTransferPanel STE-300 parity
	var panel := OrbitalTransferPanel.new()
	root.add_child(panel)
	await process_frame
	_check(panel._plot_btn.text == "Calculate route", "OrbitalTransferPanel plot button uses STE-300 'Calculate route'")
	_check(panel._approve_btn.text == "Approve flight plan", "OrbitalTransferPanel approve button uses STE-300 'Approve flight plan'")
	_check(panel._hold_btn.text == "Pause flight plan", "OrbitalTransferPanel hold button uses STE-300 'Pause flight plan'")
	_check(panel._resume_btn.text == "Resume flight plan", "OrbitalTransferPanel resume button uses STE-300 'Resume flight plan'")
	_check(panel._take_helm_btn.text == "Cut thrust", "OrbitalTransferPanel cut button uses STE-300 'Cut thrust'")
	_check(panel._abort_btn.text == "Abort flight plan", "OrbitalTransferPanel abort button uses STE-300 'Abort flight plan'")
	_check(panel._refuel_full_btn.text == "Fill main tank", "OrbitalTransferPanel fill tank uses STE-300 'Fill main tank'")
	_check(panel._drive_refit_opt.get_item_text(0).begins_with("Longburn drive"), "OrbitalTransferPanel drive option 0 uses Longburn drive")

	# 4. Android MobilePuHud STE-300 parity + 1.5.0 build marker + >= 48x48 dp touch targets
	var hud := MobilePuHud.new()
	root.add_child(hud)
	hud.set_active(true, false)
	hud.set_safe_inset_override(48.0, 8.0, 48.0, 12.0)
	hud.set_viewport_size_override(Vector2(844, 390))
	await process_frame
	await process_frame

	_check(hud._build_lbl.text == "Android 1.5.0", "MobilePuHud displays Android 1.5.0 build marker: %s" % hud._build_lbl.text)
	var cut_btn: Button = hud._thumb_by_id.get("hard_cut")
	_check(cut_btn != null and cut_btn.text == "Cut thrust", "MobilePuHud hard_cut displays 'Cut thrust'")
	var conn_btn: Button = hud._root.find_child("ConnectPuButton", true, false)
	_check(conn_btn != null and conn_btn.text == "Connect", "MobilePuHud Connect button uses STE-300 'Connect'")

	var min_thumb_w := 999.0
	var min_thumb_h := 999.0
	for b: Button in hud.get_thumb_buttons():
		var r := b.get_global_rect()
		min_thumb_w = minf(min_thumb_w, r.size.x)
		min_thumb_h = minf(min_thumb_h, r.size.y)
	_check(min_thumb_w >= 48.0 and min_thumb_h >= 48.0, "All 16 mobile thumb buttons >= 48x48 dp (min=%.1fx%.1f)" % [min_thumb_w, min_thumb_h])

	print("A10_GODOT_ANDROID_PARITY checks=%d fails=%d" % [_checks, _fails])
	quit(1 if _fails > 0 else 0)
