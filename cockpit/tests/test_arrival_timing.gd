extends SceneTree
const Timing = preload("res://arrival_timing.gd")
const Scope = preload("res://docking_scope.gd")
const Fonts = preload("res://theme/expanse_theme.gd")
var failures: Array[String] = []
func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)
func _initialize() -> void:
	call_deferred("run")
func run() -> void:
	var snap := {"beacon_id":"berth_alpha", "tracks":{"berth_alpha":{"kind":"berth"}},
		"position_m":[0,0,0],"velocity_mps":[10,0,0],"beacon_position_m":[100,0,0],"beacon_velocity_mps":[0,0,0]}
	var original := snap.duplicate(true)
	var result := Timing.readings(snap,true)
	check("Coast ~10s" in result.coast and "no stop" in result.coast, "Closing estimate never implies a stopped arrival")
	check("unavailable" in result.plan and "Max-thrust estimate unavailable" in result.action, "No invented plan or max-thrust estimate")
	check(snap == original, "Readout never mutates snapshots")
	for vel in [[0,0,0],[-10,0,0],[0,10,0],[10,2,0]]:
		snap.velocity_mps = vel
		check(not "Coast ~" in Timing.readings(snap,true).coast, "No closing estimate while stationary, opening or drifting sideways")
	snap.velocity_mps = [10,0,0]
	snap.plotted_course = {"target_id":"berth_alpha","arrival_mode":"RENDEZVOUS","feasible":true,
		"feasibility_note":"NOMINAL","eta_s":60,"flip_time_s":25,"leg_count":1}
	result = Timing.readings(snap,true)
	check("Rendezvous plan total ~60s" in result.plan and "at staging" in result.plan, "Plan estimate has a distinct name and origin")
	check("Plan flip +25s" in result.action, "Planner flip time remains relative to staging")
	check(not "60s" in Timing.readings(snap,false).plan and "stale" in Timing.readings(snap,false).coast, "Stale readings suppress all estimates")
	for change in [{"feasible":false},{"arrival_mode":"FLYBY"},{"target_id":"other"},{"eta_s":-1},{"hazard_body":"rock"}]:
		var invalid := snap.duplicate(true)
		invalid.plotted_course.merge(change,true)
		check("unavailable" in Timing.readings(invalid,true).plan, "Invalid or different plans cannot imply rendezvous")
	var multi := snap.duplicate(true)
	multi.plotted_course.leg_count = 2
	check("Flip timing unavailable" in Timing.readings(multi,true).action, "Multi-leg plan has no invented live flip countdown")
	var lost := snap.duplicate(true)
	lost.tracks.berth_alpha.lost = true
	check("unavailable" in Timing.readings(lost,true).plan, "Lost navigation object suppresses plan display")
	var moving := original.duplicate(true)
	moving.beacon_velocity_mps = [5,0,0]
	check("Coast ~20s at +5.00" in Timing.readings(moving,true).coast, "Closing uses relative beacon motion")
	moving.velocity_mps = [NAN,0,0]
	check(not "Coast ~" in Timing.readings(moving,true).coast, "Invalid vectors cannot produce timing")
	var ship := original.duplicate(true)
	ship.tracks.berth_alpha.kind = "ship"
	check(not Timing.readings(ship,true).eligible, "Strip is limited to navigation objects")
	var scope = Scope.new()
	root.add_child(scope)
	for dimensions in [Vector2i(1280,760),Vector2i(1920,1080)]:
		root.size = dimensions
		await process_frame
		var panel_width := (float(dimensions.x)-82)/3
		for reading in [Timing.readings(original,true),Timing.readings(snap,true),Timing.readings(snap,false)]:
			for key in ["coast","plan","action"]:
				check(Fonts.mono_font().get_string_size(reading[key],HORIZONTAL_ALIGNMENT_LEFT,-1,10).x <= panel_width-30,"Timing fits existing approach panel")
		var ready := {"dock_state":"FREE","dock_metrics":{"corridor_ok":true}}
		check(Scope.latch_hint(ready) == "[L] LATCH · PRESS L TO DOCK", "Ready cue is prominent and explicit")
		check(not "PRESS L" in Scope.latch_hint(ready,false), "Stale docking readings never invite latching")
		check(Fonts.mono_font().get_string_size(Scope.latch_hint(ready),HORIZONTAL_ALIGNMENT_LEFT,-1,11).x <= 194,"Latch headline fits original scope")
		print("Arrival timing checked at ",root.get_visible_rect().size)
	scope.queue_free()
	await process_frame
	for message in failures:
		push_error(message)
	if failures.is_empty():
		print("test_arrival_timing: all checks passed")
	quit(0 if failures.is_empty() else 1)
