extends RefCounted

signal opened(hello: Dictionary)
signal snapshot_received(snapshot: Dictionary)
signal acknowledged(ack: Dictionary)
signal event_received(event: Dictionary)
signal closed(reason: String)

const MAX_LINE := 16 * 1024
const MAX_IO := 64 * 1024
const RETRY_US := 500_000
const CONNECT_TIMEOUT_US := 2_000_000
const IDENTITY_FIELDS := ["v", "type", "epoch", "session", "tick", "revision"]
const HELLO_FIELDS_V1 := ["role", "fixture", "seed"]
const HELLO_EXTRA_V2 := ["held_seats", "enabled_seats", "solo_mode", "auth_required"]
const HELLO_EXTRA_V3 := ["held_seats", "enabled_seats", "solo_mode", "auth_required", "keyframe_interval", "static_meta"]
const DELTA_FIELDS_V3 := ["base_revision", "ship_id", "changed"]
const ACK_FIELDS := ["seq", "request_type", "status", "reason"]
const EVENT_FIELDS_V1 := ["seq", "reason"]
const SNAPSHOT_FIELDS := [
	"fixture", "seed", "sim_time_s", "role", "ship_id", "position_m", "velocity_mps", "q",
	"rate_rad_s", "beacon_id", "beacon_position_m", "beacon_velocity_mps", "mode", "armed",
	"neutral_ready", "last_applied_seq", "owner", "requested", "available", "delivered",
	"delivered_n", "rcs_requested", "rcs_delivered_n", "drive_s", "rcs_s", "reasons", "range_m",
	"closing_mps", "speed_mps", "dwell_ticks", "finished",
]

var port := 0
var host := "127.0.0.1"
var version := 1
var online := false
var epoch := ""
var session := ""
var _peer: StreamPeerTCP
var _incoming := PackedByteArray()
var _outgoing := PackedByteArray()
var _last_attempt_us := -RETRY_US
var _seq := 0
var _key_tokens := RegEx.new()
var _static_meta: Dictionary = {}
var _v3_state: Dictionary = {}
var _keyframe_interval := 60


func _init() -> void:
	_key_tokens.compile('"(?:[^"\\\\]|\\\\.)*"\\s*:?')


func poll(now_us: int) -> void:
	if port <= 0:
		return
	if _peer == null:
		if now_us - _last_attempt_us < RETRY_US:
			return
		_last_attempt_us = now_us
		_peer = StreamPeerTCP.new()
		if _peer.connect_to_host(host, port) != OK:
			_drop("Connection refused")
		return
	if _peer.poll() != OK:
		_drop("Connection interrupted")
		return
	match _peer.get_status():
		StreamPeerTCP.STATUS_CONNECTED:
			_peer.set_no_delay(true)
			_receive()
			_flush()
		StreamPeerTCP.STATUS_CONNECTING:
			if now_us - _last_attempt_us >= CONNECT_TIMEOUT_US:
				_drop("Connection timed out")
		_:
			_drop("Local link closed")
	if _peer != null and not online and now_us - _last_attempt_us >= CONNECT_TIMEOUT_US:
		_drop("No server hello")


func send(request: String, tick: int, demand: Dictionary = {}) -> int:
	if not online:
		return 0
	_seq += 1
	var message := {"v": version, "type": request, "epoch": epoch, "session": session, "seq": _seq, "seen_tick": tick}
	if request in ["input", "arm"]:
		message.merge(demand)
	elif version >= 2:
		if request in ["claim", "release"] and not demand.has("seat"):
			message["seat"] = "helm"
		message.merge(demand)
	_outgoing.append_array((JSON.stringify(message) + "\n").to_utf8_buffer())
	if _outgoing.size() > MAX_IO:
		_drop("Local write backlog")
		return 0
	var sent_seq := _seq
	_flush()
	return sent_seq if online else 0


func disconnect_link() -> void:
	port = 0
	_drop("Cockpit closed")


func reconnect() -> void:
	_last_attempt_us = -RETRY_US
	_drop("Reconnecting")


func connect_to(new_host: String, new_port: int) -> void:
	host = new_host
	port = new_port
	_last_attempt_us = -RETRY_US
	_drop("Connecting")


func _flush() -> void:
	if _peer == null or _outgoing.is_empty():
		return
	var result := _peer.put_partial_data(_outgoing)
	if result[0] != OK:
		_drop("Local write failed")
	elif result[1] > 0:
		_outgoing = _outgoing.slice(result[1])


func _drop(reason: String) -> void:
	if _peer != null:
		_peer.disconnect_from_host()
	_peer = null
	online = false
	epoch = ""
	session = ""
	_seq = 0
	_incoming.clear()
	_outgoing.clear()
	_static_meta.clear()
	_v3_state.clear()
	closed.emit(reason)


func _receive() -> void:
	var available := mini(_peer.get_available_bytes(), MAX_IO)
	if available <= 0:
		return
	var result := _peer.get_partial_data(available)
	if result[0] != OK:
		_drop("Local read failed")
		return
	_incoming.append_array(result[1])
	var newline := _incoming.find(10)
	while newline >= 0:
		var line := _incoming.slice(0, newline)
		_incoming = _incoming.slice(newline + 1)
		var line_text := line.get_string_from_utf8()
		if newline > MAX_LINE or line_text.to_utf8_buffer() != line or not _record(line_text):
			_drop("Invalid flight telemetry")
			return
		if _peer == null:
			return
		newline = _incoming.find(10)
	if _incoming.size() > MAX_LINE:
		_drop("Telemetry record too long")


func _record(line: String) -> bool:
	var decoded: Variant = JSON.parse_string(line)
	if not decoded is Dictionary:
		return false
	var record: Dictionary = decoded
	if not record.has_all(IDENTITY_FIELDS):
		return false
	if not _whole(record.v, 1) or int(record.v) not in [1, 2, 3] or not record.type is String:
		return false
	var rec_version := int(record.v)
	if rec_version == 1:
		var key_count := 0
		for match_ in _key_tokens.search_all(line):
			if match_.get_string().ends_with(":"):
				key_count += 1
		if key_count != record.size():
			return false
	if not _whole(record.tick) or not _whole(record.revision):
		return false
	if not record.epoch is String or record.epoch.is_empty():
		return false
	if record.type == "event" and online and record.epoch == epoch and rec_version == version and record.has_all(EVENT_FIELDS_V1):
		if version == 1 and not _exact_fields(record, EVENT_FIELDS_V1):
			return false
		if record.session != null and (not record.session is String or record.session.is_empty()):
			return false
		if (record.seq != null and not _whole(record.seq, 1)) or not record.reason is String:
			return false
		event_received.emit(record)
		return true
	if not record.session is String or record.session.is_empty():
		return false
	if record.type == "hello" and not online:
		var expected_hello: Array = HELLO_FIELDS_V1.duplicate()
		if rec_version == 2:
			expected_hello.append_array(HELLO_EXTRA_V2)
		elif rec_version >= 3:
			expected_hello.append_array(HELLO_EXTRA_V3)
		var ok_exact := _exact_fields(record, expected_hello)
		if not ok_exact and rec_version >= 3:
			var with_sq := expected_hello.duplicate()
			with_sq.append("squadron_state")
			ok_exact = _exact_fields(record, with_sq)
		if not ok_exact:
			return false
		if record.role != "observer" or not record.fixture is String or not _whole(record.seed):
			return false
		if rec_version >= 3:
			if not _whole(record.keyframe_interval, 1) or not record.static_meta is Dictionary:
				return false
			_static_meta = record.static_meta.duplicate(true)
			_keyframe_interval = int(record.keyframe_interval)
			_v3_state.clear()
		version = rec_version
		epoch = record.epoch
		session = record.session
		online = true
		opened.emit(record)
		return true
	if not online or rec_version != version or record.epoch != epoch or record.session != session:
		return false
	if record.type == "snapshot":
		var full := _restore_static_v3(record) if rec_version >= 3 else record
		if _valid_snapshot(full):
			if rec_version >= 3:
				_v3_state = full.duplicate(true)
			snapshot_received.emit(full)
			return true
		return false
	if record.type == "snapshot_delta" and rec_version >= 3:
		if not _exact_fields(record, DELTA_FIELDS_V3):
			return false
		if _v3_state.is_empty() or not _whole(record.base_revision) or not record.ship_id is String or not record.changed is Dictionary:
			return false
		if int(_v3_state.get("revision", -1)) != int(record.base_revision) or str(_v3_state.get("ship_id", "")) != str(record.ship_id):
			return false
		var merged := _apply_dict_delta(_v3_state, record.changed)
		merged["v"] = rec_version
		merged["type"] = "snapshot"
		merged["epoch"] = record.epoch
		merged["session"] = record.session
		merged["tick"] = record.tick
		merged["revision"] = record.revision
		merged["ship_id"] = record.ship_id
		merged = _restore_static_v3(merged)
		if not _valid_snapshot(merged):
			return false
		_v3_state = merged.duplicate(true)
		snapshot_received.emit(merged)
		return true
	if record.type == "ack" and _exact_fields(record, ACK_FIELDS):
		if not _whole(record.seq, 1) or not record.reason is String:
			return false
		if record.request_type not in [
			"auth", "claim", "release", "switch_seat", "handoff_offer", "handoff_accept",
			"input", "cut", "arm", "assist", "set_heading", "plot_course", "abort_assist", "shipos",
			"engineering", "ops", "command", "watch_officer", "lobby_ready", "c2_order", "c2_response", "hail_reply",
			"dock_latch", "undock", "sas", "tether",
			"eng_policy", "chat", "phrase_draft", "phrase_confirm", "fire",
			"cruise_skip", "service", "select_berth", "contract", "sector_save", "theater_jump", "loadout", "select_ship", "alert_ack",
			"shakedown", "cic_pin", "tactical",
		]:
			return false
		if record.status not in ["accepted", "limited", "denied", "superseded"]:
			return false
		acknowledged.emit(record)
		return true
	return false


func _valid_snapshot(record: Dictionary) -> bool:
	if version == 1:
		if not _exact_fields(record, SNAPSHOT_FIELDS):
			return false
	elif not record.has_all(SNAPSHOT_FIELDS):
		return false
	for key in ["fixture", "ship_id", "beacon_id", "mode"]:
		if not record[key] is String:
			return false
	if record.role not in ["observer", "pilot", "helm", "engineering", "ops", "command", "tactical"] or not _whole(record.seed) or not _whole(record.dwell_ticks):
		return false
	if record.owner != null and not record.owner is String:
		return false
	if record.last_applied_seq != null and not _whole(record.last_applied_seq):
		return false
	for key in ["sim_time_s", "requested", "available", "delivered", "delivered_n", "drive_s", "rcs_s", "range_m", "speed_mps"]:
		if not _number(record[key]):
			return false
	if record.closing_mps != null and not _number(record.closing_mps):
		return false
	for key in ["armed", "neutral_ready", "finished"]:
		if not record[key] is bool:
			return false
	for key in ["position_m", "velocity_mps", "rate_rad_s", "beacon_position_m", "beacon_velocity_mps", "rcs_requested", "rcs_delivered_n"]:
		if not _numeric_array(record[key], 3):
			return false
	if not _numeric_array(record.q, 4) or record.q == [0, 0, 0, 0] or not record.reasons is Array:
		return false
	for reason in record.reasons:
		if not reason is String:
			return false
	return true


func _restore_static_v3(record: Dictionary) -> Dictionary:
	var out := record.duplicate(true)
	out.erase("keyframe")
	var sc: Variant = _static_meta.get("scenario", {})
	if sc is Dictionary:
		for k in sc:
			if not out.has(k):
				var v: Variant = sc[k]
				out[k] = v.duplicate(true) if (v is Dictionary or v is Array) else v
	var sid := str(out.get("ship_id", ""))
	var ships: Variant = _static_meta.get("ships", {})
	if ships is Dictionary and ships.get(sid) is Dictionary:
		var sh: Dictionary = ships[sid]
		for k in sh:
			if not out.has(k):
				var v: Variant = sh[k]
				out[k] = v.duplicate(true) if (v is Dictionary or v is Array) else v
	return out


func _apply_dict_delta(base_d: Dictionary, changed_d: Dictionary) -> Dictionary:
	var out := base_d.duplicate(true)
	var dels: Variant = changed_d.get("__del__")
	if dels is Array:
		for dk in dels:
			out.erase(dk)
	for k in changed_d:
		if k == "__del__":
			continue
		var dv: Variant = changed_d[k]
		if dv is Dictionary and out.get(k) is Dictionary:
			out[k] = _apply_dict_delta(out[k], dv)
		else:
			out[k] = dv.duplicate(true) if (dv is Dictionary or dv is Array) else dv
	return out


func _exact_fields(record: Dictionary, fields: Array) -> bool:
	return record.size() == IDENTITY_FIELDS.size() + fields.size() and record.has_all(fields)


func _number(value: Variant) -> bool:
	return (value is float or value is int) and is_finite(value)


func _whole(value: Variant, minimum: int = 0) -> bool:
	return _number(value) and value >= minimum and value <= 9_007_199_254_740_991 and floorf(value) == value


func _numeric_array(value: Variant, length: int) -> bool:
	if not value is Array or value.size() != length:
		return false
	for item in value:
		if not _number(item):
			return false
	return true
