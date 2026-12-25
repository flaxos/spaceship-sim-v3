extends SceneTree

const HotasWizard = preload("res://menu/hotas_wizard.gd")
const PilotInput = preload("res://pilot_input.gd")

var _failed := 0
var _passed := 0


func _init() -> void:
	call_deferred("_run")


func _check(cond: bool, msg: String) -> void:
	if cond:
		_passed += 1
	else:
		_failed += 1
		printerr("FAIL: %s" % msg)


func _run() -> void:
	var hw := HotasWizard.new()
	root.add_child(hw)
	await process_frame

	_check(hw._axis_preview_lbl != null and "50% Deflection Gain" in hw._axis_preview_lbl.text, "Axis preview label renders curve deflection gain")
	_check(is_equal_approx(hw.evaluate_curve_response(0.03), 0.0), "Deadzone clamps sub-threshold input to zero")
	_check(hw.evaluate_curve_response(0.50) > 0.35 and hw.evaluate_curve_response(0.50) < 0.65, "Linear mid-deflection curve gain in expected band")

	hw._deadzone = 0.15
	hw._curve = 2.00
	hw._apply_tuning()
	_check("DZ 0.15" in hw._axis_preview_lbl.text and "EXP 2.00" in hw._axis_preview_lbl.text, "Preview updates live after tuning change")

	hw.reset_tuning()
	_check(is_equal_approx(hw._deadzone, 0.05) and is_equal_approx(hw._curve, 1.00), "Reset tuning restores 0.05 deadzone and 1.00 curve")

	var pilot := PilotInput.new()
	pilot.assign_role("flight_stick", 1)
	pilot.assign_role("throttle", 2)
	hw.bind(pilot)
	hw.quick_swap_hands()
	_check(int(pilot.role_assignments.get("flight_stick", -1)) == 2 and int(pilot.role_assignments.get("throttle", -1)) == 1, "Quick swap L<->R swaps and confirms roles")

	hw.filter_bindings("railgun")
	_check(hw._visible_bind_count == 1, "Keybind filter narrows to railgun")
	hw.filter_bindings("")
	_check(hw._visible_bind_count >= 8, "Clearing keybind filter restores full list")

	print("CB-01 HOTAS Polish Checks: %d passed, %d failed" % [_passed, _failed])
	quit(0 if _failed == 0 else 1)
