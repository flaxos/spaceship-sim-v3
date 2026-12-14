extends SceneTree
const Scope = preload("res://docking_scope.gd")
var failures: Array[String] = []
func check(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)
func _initialize() -> void:
	call_deferred("run")
func run() -> void:
	var scope = Scope.new()
	root.add_child(scope)
	var baseline := {"dock_state":"FREE", "berth_id":"berth_alpha", "dock_metrics":{
		"axial_m":2.5,"lateral_m":0.0,"angle_deg":0.0,"roll_deg":0.0,
		"closing_mps":0.1,"lateral_mps":0.0,"corridor_ok":false}}
	var cases := [["closing_mps",0.36,"Match speed"], ["closing_mps",-0.36,"Match speed"],
		["lateral_mps",0.16,"Stop drift"], ["angle_deg",8.1,"Align nose"],
		["roll_deg",15.1,"Level roll"], ["lateral_m",0.76,"Centre pip"],
		["axial_m",5.1,"Approach"], ["axial_m",5.0,"Wait for latch"]]
	for dimensions in [Vector2i(1280,760),Vector2i(1920,1080)]:
		root.size = dimensions
		await process_frame
		for item in cases:
			var snapshot := baseline.duplicate(true)
			snapshot.dock_metrics[item[0]] = item[1]
			var before := snapshot.duplicate(true)
			scope.update_scope(snapshot)
			var hint := Scope.latch_hint(snapshot)
			check(item[2] in hint and hint in scope.status_text, "Scope exposes the blocking condition")
			check(scope._mono.get_string_size(hint,HORIZONTAL_ALIGNMENT_LEFT,-1,9).x <= 194, "Hint fits existing compact scope")
			check(snapshot == before, "Guidance leaves authoritative state unchanged")
		print("Docking hints fit at ",root.get_visible_rect().size)
	check(Scope.latch_hint({}) == "Await docking readings", "Missing telemetry never grants readiness")
	check(Scope.latch_hint(baseline) == "Wait for latch clearance", "Only server grants readiness")
	baseline.dock_metrics.corridor_ok = true
	check(Scope.latch_hint(baseline) == "[L] LATCH · PRESS L TO DOCK", "Server corridor gives latch action")
	baseline.dock_state = "HARD_LATCH"
	check(Scope.latch_hint(baseline) == "Latched · [U] undock", "Latched state explains undock")
	scope.queue_free()
	await process_frame
	for message in failures:
		push_error(message)
	if failures.is_empty():
		print("test_docking_guidance: all checks passed")
	quit(0 if failures.is_empty() else 1)
