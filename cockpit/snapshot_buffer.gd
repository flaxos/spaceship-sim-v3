extends RefCounted

const Frame = preload("res://frame.gd")
const STALE_US := 250_000
const DISPLAY_DELAY_S := 0.05

var latest: Dictionary = {}
var received_us := 0
var _poses: Array[Dictionary] = []
var _clock_origin_us := 0
var _clock_origin_s := 0.0


func clear() -> void:
	latest = {}
	_poses.clear()
	received_us = 0


func accept(snapshot: Dictionary, now_us: int) -> bool:
	if not latest.is_empty() and snapshot.revision <= latest.revision:
		return false
	var ship_changed := not latest.is_empty() and str(latest.get("ship_id", "")) != str(snapshot.get("ship_id", ""))
	var sector_changed := not latest.is_empty() and str(latest.get("sector_id", "")) != str(snapshot.get("sector_id", ""))
	var cruise_changed := not latest.is_empty() and int(latest.get("cruise_rate", 1)) != int(snapshot.get("cruise_rate", 1))
	if _poses.is_empty() or stale(now_us) or ship_changed or sector_changed or cruise_changed:
		_poses.clear()
		_clock_origin_us = now_us
		_clock_origin_s = snapshot.sim_time_s
	latest = snapshot
	received_us = now_us
	_poses.push_back({
		"time": snapshot.sim_time_s,
		"position": Frame.to_godot(Frame.wire_vector(snapshot.position_m)),
		"orientation": Frame.orientation_to_godot(Frame.wire_orientation(snapshot.q)).normalized(),
		"beacon": Frame.to_godot(Frame.wire_vector(snapshot.beacon_position_m)),
		"relative_velocity": Frame.to_godot(
			Frame.wire_vector(snapshot.velocity_mps) - Frame.wire_vector(snapshot.beacon_velocity_mps)
		),
	})
	if _poses.size() > 32:
		_poses.pop_front()
	return true


func stale(now_us: int) -> bool:
	return latest.is_empty() or now_us - received_us >= STALE_US


func display_pose(now_us: int) -> Dictionary:
	if _poses.is_empty():
		return {}
	if stale(now_us):
		return _poses.back()
	var rate := maxi(1, int(latest.get("cruise_rate", 1)))
	var render_time := _clock_origin_s + ((now_us - _clock_origin_us) / 1_000_000.0 - DISPLAY_DELAY_S) * float(rate)
	var newest: Dictionary = _poses.back()
	render_time = minf(render_time, newest.time)
	while _poses.size() > 2 and _poses[1].time <= render_time:
		_poses.pop_front()
	var first: Dictionary = _poses.front()
	if render_time <= first.time or _poses.size() == 1:
		return first
	var second: Dictionary = _poses[1]
	var weight := clampf((render_time - first.time) / (second.time - first.time), 0.0, 1.0)
	return {
		"position": first.position.lerp(second.position, weight),
		"orientation": first.orientation.slerp(second.orientation, weight).normalized(),
		"beacon": first.beacon.lerp(second.beacon, weight),
		"relative_velocity": first.relative_velocity.lerp(second.relative_velocity, weight),
	}
