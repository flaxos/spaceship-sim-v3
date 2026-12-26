extends Node
## Sprint 30 spatial audio & vacuum decompression acoustic engine.
## Manages 5 AudioServer buses and sweeps CockpitAlerts low-pass cutoff with deck pressure_kpa.

const BUS_NAMES := ["Master", "HullVibration", "CockpitAlerts", "SuitAndRadio", "MusicStems"]

var alert_lpf: AudioEffectLowPassFilter
var pressure_kpa := 101.3
var lpf_cutoff_hz := 18000.0
var suit_gain_db := -60.0
var heartbeat_gain_db := -60.0
var hull_hum_db := -60.0
var alert_condition := "GREEN"
var last_cue := ""
var last_combat_cue := ""
var last_rwr_cue := ""
var rwr_active := false
var rwr_interval_ms := 900
var instructor_audio_mode := "VOICE+TEXT"  # VOICE+TEXT | TEXT ONLY | MINIMAL BEEP
var last_instructor_cue := ""
var pu_audio_enabled := true
var last_pu_cue := ""
var active_audio_kitbash_hull := ""
var applied_audio_binding_count := 0

var _hum_player: AudioStreamPlayer
var _suit_player: AudioStreamPlayer
var _heart_player: AudioStreamPlayer
var _radio_player: AudioStreamPlayer
var _combat_cue_player: AudioStreamPlayer
var _rwr_player: AudioStreamPlayer
var _radio_streams: Dictionary = {}
var _fx_players: Dictionary = {}
var _prev_alert := "GREEN"
var _prev_fc_state := "IDLE"
var _last_acq_pulse_ms := 0
var _last_rwr_pulse_ms := 0


func _ready() -> void:
	_ensure_buses()
	_hum_player = _make_loop_player("res://assets/audio/epstein_hum.wav", "HullVibration")
	_suit_player = _make_loop_player("res://assets/audio/suit_breath.wav", "SuitAndRadio")
	_heart_player = _make_loop_player("res://assets/audio/heartbeat_g.wav", "SuitAndRadio")
	for k in [
		["railgun_fired", "res://assets/audio/railgun_thump.wav", "HullVibration"],
		["pdc_strafe", "res://assets/audio/pdc_burst.wav", "HullVibration"],
		["pd_intercept", "res://assets/audio/pdc_burst.wav", "HullVibration"],
		["escort_pd_intercept", "res://assets/audio/pdc_burst.wav", "HullVibration"],
		["npc_pd_intercept", "res://assets/audio/pdc_burst.wav", "HullVibration"],
		["torpedo_launched", "res://assets/audio/torp_launch.wav", "HullVibration"],
		["missile_launched", "res://assets/audio/torp_launch.wav", "HullVibration"],
		["rocket_fired", "res://assets/audio/torp_launch.wav", "HullVibration"],
		["hull_impact", "res://assets/audio/hull_impact.wav", "HullVibration"],
		["rcs", "res://assets/audio/rcs_hiss.wav", "HullVibration"],
		["alert_klaxon", "res://assets/audio/alert_klaxon.wav", "CockpitAlerts"],
	]:
		var p := AudioStreamPlayer.new()
		p.bus = str(k[2])
		p.stream = _load_wav(str(k[1]), false)
		add_child(p)
		_fx_players[str(k[0])] = p
	_radio_player = AudioStreamPlayer.new()
	_radio_player.bus = "SuitAndRadio"
	_radio_player.volume_db = -8.0
	add_child(_radio_player)
	_combat_cue_player = AudioStreamPlayer.new()
	_combat_cue_player.bus = "CockpitAlerts"
	_combat_cue_player.volume_db = -7.0
	add_child(_combat_cue_player)
	_rwr_player = AudioStreamPlayer.new()
	_rwr_player.bus = "CockpitAlerts"
	_rwr_player.volume_db = -8.0
	add_child(_rwr_player)
	_radio_streams = {
		"gate_open": _synth_radio_cue([640.0, 820.0], 0.065, true),
		"gate_certified": _synth_radio_cue([587.3, 784.0, 1046.5], 0.070, true),
		"coach_caution": _synth_radio_cue([660.0, 520.0], 0.075, true),
		"retro_lock": _synth_radio_cue([880.0, 1174.6], 0.055, false),
		"beep": _synth_radio_cue([740.0], 0.045, false),
		"lock_acquiring": _synth_radio_cue([680.0], 0.042, false),
		"lock_acquired": _synth_radio_cue([920.0, 1280.0], 0.065, false),
		"lock_broken": _synth_radio_cue([620.0, 390.0], 0.075, false),
		"missile_rwr": _synth_radio_cue([1180.0, 1480.0], 0.038, false),
		"cm_spoof": _synth_radio_cue([760.0, 1020.0], 0.045, false),
		"hit_confirm": _synth_radio_cue([540.0, 820.0], 0.036, false),
		"precision_hit": _synth_radio_cue([760.0, 1180.0, 1520.0], 0.042, false),
		"ship_detonation": _synth_detonation_cue(),
		"pu_dock": _synth_radio_cue([196.0, 330.0], 0.095, false),
		"pu_undock": _synth_radio_cue([330.0, 220.0], 0.085, false),
		"pu_burn": _synth_radio_cue([523.25, 659.25], 0.090, false),
		"pu_cargo": _synth_radio_cue([440.0, 554.37], 0.075, false),
		"pu_hail": _synth_radio_cue([660.0, 880.0], 0.095, true),
		"pu_alert": _synth_radio_cue([280.0, 240.0], 0.120, false),
		"pu_payday": _synth_radio_cue([523.25, 659.25, 783.99, 1046.5], 0.090, false),
		"pu_chatter": _synth_radio_cue([740.0, 920.0], 0.045, true),
		"pu_debrief": _synth_radio_cue([392.0, 523.25, 659.25], 0.085, false),
		"pu_stealth_cold": _synth_radio_cue([220.0, 185.0], 0.090, false),
	}


func _ensure_buses() -> void:
	for bname in BUS_NAMES:
		if bname == "Master":
			continue
		if AudioServer.get_bus_index(bname) == -1:
			var idx := AudioServer.bus_count
			AudioServer.add_bus(idx)
			AudioServer.set_bus_name(idx, bname)
			AudioServer.set_bus_send(idx, "Master")
	var alerts_idx := AudioServer.get_bus_index("CockpitAlerts")
	if alerts_idx != -1:
		alert_lpf = null
		for i in range(AudioServer.get_bus_effect_count(alerts_idx)):
			var fx := AudioServer.get_bus_effect(alerts_idx, i)
			if fx is AudioEffectLowPassFilter:
				alert_lpf = fx as AudioEffectLowPassFilter
				break
		if alert_lpf == null:
			alert_lpf = AudioEffectLowPassFilter.new()
			alert_lpf.cutoff_hz = 18000.0
			AudioServer.add_bus_effect(alerts_idx, alert_lpf, 0)


func _load_wav(res_path: String, looped: bool) -> AudioStreamWAV:
	var wav: AudioStreamWAV = null
	if OS.has_feature("mobile") or not FileAccess.file_exists(res_path):
		if ResourceLoader.exists(res_path):
			var loaded := ResourceLoader.load(res_path)
			if loaded is AudioStreamWAV:
				wav = (loaded as AudioStreamWAV).duplicate() as AudioStreamWAV
	if wav == null and FileAccess.file_exists(res_path):
		var abs_p := ProjectSettings.globalize_path(res_path)
		wav = AudioStreamWAV.load_from_file(abs_p)
	if wav != null and looped:
		wav.loop_mode = AudioStreamWAV.LOOP_FORWARD
		var sample_count: int = wav.data.size() / 2
		if sample_count > 0:
			wav.loop_end = sample_count
	return wav


func _make_loop_player(res_path: String, bus_name: String) -> AudioStreamPlayer:
	var p := AudioStreamPlayer.new()
	p.bus = bus_name
	p.volume_db = -60.0
	p.stream = _load_wav(res_path, true)
	add_child(p)
	return p


func get_bus_names() -> Array[String]:
	var out: Array[String] = []
	for i in range(AudioServer.bus_count):
		out.push_back(AudioServer.get_bus_name(i))
	return out


func set_bus_volume_linear(bus_name: String, linear: float) -> void:
	var idx := AudioServer.get_bus_index(bus_name)
	if idx == -1:
		return
	var clamped := clampf(linear, 0.0, 1.5)
	AudioServer.set_bus_volume_db(idx, linear_to_db(clamped) if clamped > 0.001 else -60.0)


func get_bus_volume_linear(bus_name: String) -> float:
	var idx := AudioServer.get_bus_index(bus_name)
	if idx == -1:
		return 1.0
	var db := AudioServer.get_bus_volume_db(idx)
	return 0.0 if db <= -59.0 else db_to_linear(db)


func _bridge_pressure_kpa(snapshot: Dictionary) -> float:
	var comps: Variant = snapshot.get("compartments")
	if not (comps is Dictionary):
		return 101.3
	var cdict := comps as Dictionary
	var decks: Variant = cdict.get("decks")
	if decks is Array:
		for d in (decks as Array):
			if d is Dictionary and str((d as Dictionary).get("id", "")) == "bridge":
				return float((d as Dictionary).get("pressure_kpa", 101.3))
	return float(cdict.get("mean_pressure_kpa", 101.3))


func update_audio(snapshot: Dictionary) -> void:
	if snapshot.is_empty():
		return
	pressure_kpa = clampf(_bridge_pressure_kpa(snapshot), 0.0, 120.0)
	# Sweep CockpitAlerts LPF cutoff from 18000 Hz (>= 80 kPa) down to 320 Hz (<= 5 kPa vacuum).
	var t_atmo := clampf((pressure_kpa - 5.0) / 75.0, 0.0, 1.0)
	lpf_cutoff_hz = lerpf(320.0, 18000.0, t_atmo * t_atmo)
	if alert_lpf != null:
		alert_lpf.cutoff_hz = lpf_cutoff_hz

	var delivered := float(snapshot.get("delivered", 0.0))
	hull_hum_db = lerpf(-28.0, -6.0, delivered) if delivered > 0.01 else -60.0

	alert_condition = str(snapshot.get("alert_condition", "GREEN"))
	var vac_mode := pressure_kpa < 25.0
	suit_gain_db = -14.0 if vac_mode else (-22.0 if alert_condition == "RED" else -60.0)

	var accel_g := absf(float(snapshot.get("accel_g", 0.0)))
	var stress := float(snapshot.get("crew_stress", 0.0))
	var g_loc := bool(snapshot.get("g_loc_active", false))
	if g_loc or stress >= 0.45 or accel_g >= 2.2:
		var g_t := clampf(maxf(stress, (accel_g - 1.5) / 4.5), 0.25, 1.0)
		heartbeat_gain_db = lerpf(-24.0, -8.0, g_t)
	else:
		heartbeat_gain_db = -60.0

	if alert_condition == "RED" and _prev_alert != "RED":
		trigger_fx("alert_klaxon")
	_prev_alert = alert_condition

	var now_ms := Time.get_ticks_msec()
	var fc_v: Variant = snapshot.get("fire_control")
	var fc_state := str((fc_v as Dictionary).get("state", "IDLE")).to_upper() if fc_v is Dictionary else "IDLE"
	var fc_prog := float((fc_v as Dictionary).get("progress", 0.0)) if fc_v is Dictionary else 0.0
	if fc_state == "LOCKED" and _prev_fc_state != "LOCKED":
		_play_combat_cue("lock_acquired", 1.0)
	elif fc_state == "BROKEN" and _prev_fc_state != "BROKEN":
		_play_combat_cue("lock_broken", 1.0)
	elif fc_state == "ACQUIRING":
		if now_ms - _last_acq_pulse_ms >= 360 or _prev_fc_state != "ACQUIRING":
			_last_acq_pulse_ms = now_ms
			_play_combat_cue("lock_acquiring", lerpf(0.92, 1.24, clampf(fc_prog, 0.0, 1.0)))
	_prev_fc_state = fc_state

	var threats_v: Variant = snapshot.get("threats")
	if threats_v is Array and not (threats_v as Array).is_empty():
		rwr_active = true
		var min_tti := 12.0
		for th in (threats_v as Array):
			if th is Dictionary and th.get("tti_s") != null:
				min_tti = minf(min_tti, float(th.get("tti_s", 12.0)))
		var urgency := 1.0 - clampf((min_tti - 1.5) / 8.5, 0.0, 1.0)
		rwr_interval_ms = int(round(lerpf(900.0, 240.0, urgency)))
		if now_ms - _last_rwr_pulse_ms >= rwr_interval_ms:
			_last_rwr_pulse_ms = now_ms
			_play_rwr_cue(lerpf(0.96, 1.18, urgency))
	else:
		rwr_active = false
		rwr_interval_ms = 900

	if DisplayServer.get_name() == "headless":
		return
	_sync_loop_player(_hum_player, hull_hum_db, delivered > 0.01, lerpf(0.85, 1.18, delivered))
	_sync_loop_player(_suit_player, suit_gain_db, suit_gain_db > -50.0, 1.0)
	_sync_loop_player(_heart_player, heartbeat_gain_db, heartbeat_gain_db > -50.0, 1.0)


func _play_combat_cue(cue_kind: String, pitch: float = 1.0) -> void:
	last_combat_cue = cue_kind
	if DisplayServer.get_name() == "headless" or _combat_cue_player == null:
		return
	var st: AudioStreamWAV = _radio_streams.get(cue_kind)
	if st != null:
		_combat_cue_player.stream = st
		_combat_cue_player.pitch_scale = pitch
		_combat_cue_player.play()


func _play_rwr_cue(pitch: float = 1.0) -> void:
	last_rwr_cue = "missile_rwr"
	if DisplayServer.get_name() == "headless" or _rwr_player == null:
		return
	var st: AudioStreamWAV = _radio_streams.get("missile_rwr")
	if st != null:
		_rwr_player.stream = st
		_rwr_player.pitch_scale = pitch
		_rwr_player.play()


func _sync_loop_player(p: AudioStreamPlayer, vol_db: float, active: bool, pitch: float) -> void:
	if p == null or p.stream == null:
		return
	p.volume_db = vol_db
	p.pitch_scale = pitch
	if active and not p.playing:
		p.play()
	elif not active and p.playing:
		p.stop()


func stop_all_audio() -> void:
	hull_hum_db = -60.0
	suit_gain_db = -60.0
	heartbeat_gain_db = -60.0
	rwr_active = false
	_prev_alert = "GREEN"
	_prev_fc_state = "IDLE"
	for p in [_hum_player, _suit_player, _heart_player, _radio_player, _combat_cue_player, _rwr_player]:
		if p != null and (p as AudioStreamPlayer).playing:
			(p as AudioStreamPlayer).stop()
	for fp in _fx_players.values():
		if fp is AudioStreamPlayer and (fp as AudioStreamPlayer).playing:
			(fp as AudioStreamPlayer).stop()


func trigger_fx(reason: String) -> void:
	last_cue = reason
	if reason in ["lock_acquired", "lock_broken", "cm_spoof", "lock_acquiring", "hit_confirm", "precision_hit", "ship_detonation"]:
		_play_combat_cue(reason, 1.0)
		return
	if reason == "target_subsystem_hit":
		_play_combat_cue("hit_confirm", 1.0)
		return
	if reason == "target_neutralized":
		_play_combat_cue("ship_detonation", 1.0)
		return
	if DisplayServer.get_name() == "headless":
		return
	var mapped := reason
	if mapped == "salvo_impact":
		mapped = "hull_impact"
	elif mapped == "salvo_launched":
		mapped = "torpedo_launched"
	elif mapped == "incoming_salvo":
		mapped = "alert_klaxon"
	elif mapped in ["pdc_flak_hit", "pdc_manual_burst", "pdc_burst_ordered"]:
		mapped = "pd_intercept"
	var p: AudioStreamPlayer = _fx_players.get(mapped)
	if p != null and p.stream != null:
		p.play()


func set_instructor_audio_mode(mode: String) -> void:
	var m := mode.to_upper()
	if m in ["VOICE+TEXT", "TEXT ONLY", "MINIMAL BEEP"]:
		instructor_audio_mode = m


func set_pu_audio_enabled(enabled: bool) -> void:
	pu_audio_enabled = enabled


func is_pu_audio_enabled() -> bool:
	return pu_audio_enabled


func play_pu_cue(cue_kind: String) -> String:
	var k := cue_kind.strip_edges().to_lower()
	if not pu_audio_enabled or k.is_empty():
		return ""
	var stream_key := k if k.begins_with("pu_") else ("pu_" + k)
	if not _radio_streams.has(stream_key):
		return ""
	last_pu_cue = stream_key
	if DisplayServer.get_name() == "headless" or _radio_player == null:
		return stream_key
	var st: AudioStreamWAV = _radio_streams.get(stream_key)
	if st != null:
		_radio_player.stream = st
		_radio_player.play()
	return stream_key


func play_instructor_cue(cue_kind: String) -> void:
	if instructor_audio_mode == "TEXT ONLY":
		return
	var effective := "beep" if instructor_audio_mode == "MINIMAL BEEP" else cue_kind
	last_instructor_cue = effective
	if DisplayServer.get_name() == "headless" or _radio_player == null:
		return
	var st: AudioStreamWAV = _radio_streams.get(effective, _radio_streams.get("beep"))
	if st != null:
		_radio_player.stream = st
		_radio_player.play()


func _synth_radio_cue(freqs: Array, tone_s: float, with_squelch: bool) -> AudioStreamWAV:
	var sr := 22050
	var squelch_n := int(round(sr * 0.028)) if with_squelch else 0
	var tone_n := int(round(sr * tone_s))
	var gap_n := int(round(sr * 0.018))
	var total := squelch_n + freqs.size() * (tone_n + gap_n)
	var pcm := PackedByteArray()
	pcm.resize(total * 2)
	var idx := 0
	var rng := RandomNumberGenerator.new()
	rng.seed = 4901
	for i in range(squelch_n):
		var env := sin(PI * float(i) / maxf(1.0, float(squelch_n))) * 0.12
		var s := clampi(int(round(rng.randf_range(-1.0, 1.0) * env * 32767.0)), -32768, 32767)
		pcm.encode_s16(idx * 2, s)
		idx += 1
	for fv in freqs:
		var f := float(fv)
		for i in range(tone_n):
			var t := float(i) / float(sr)
			var env := minf(1.0, float(i) / 140.0) * minf(1.0, float(tone_n - i) / 180.0)
			# Subtle radio formant harmonics (fundamental + soft 2nd harmonic)
			var wave := (0.72 * sin(TAU * f * t) + 0.18 * sin(TAU * f * 2.0 * t)) * env * 0.30
			pcm.encode_s16(idx * 2, clampi(int(round(wave * 32767.0)), -32768, 32767))
			idx += 1
		for _g in range(gap_n):
			pcm.encode_s16(idx * 2, 0)
			idx += 1
	var wav := AudioStreamWAV.new()
	wav.format = AudioStreamWAV.FORMAT_16_BITS
	wav.mix_rate = sr
	wav.stereo = false
	wav.data = pcm
	return wav


func apply_hull_audio_bindings(hull_id: String, kitbash: Dictionary, content_dir: String = "") -> int:
	## CS-07 (ADR-102): Apply per-hull custom .wav or procedural synth:<f1>:<f2>:<dur_ms> audio bindings.
	if hull_id == active_audio_kitbash_hull:
		return applied_audio_binding_count
	active_audio_kitbash_hull = hull_id
	applied_audio_binding_count = 0
	var vfx_aud: Dictionary = kitbash.get("vfx_audio", {}) if kitbash.get("vfx_audio") is Dictionary else {}
	var bindings: Dictionary = vfx_aud.get("audio_bindings", {}) if vfx_aud.get("audio_bindings") is Dictionary else {}
	if bindings.is_empty():
		return 0
	var croot := content_dir if not content_dir.is_empty() else OS.get_environment("SSV3_CONTENT_DIR").strip_edges()
	if croot.is_empty():
		var home := OS.get_environment("HOME").strip_edges()
		croot = home.path_join(".local/share/spaceship-sim-v3/content") if not home.is_empty() else OS.get_user_data_dir().path_join("content")

	for slot_v in bindings.keys():
		var slot := str(slot_v)
		if not (bindings[slot_v] is Dictionary):
			continue
		var entry: Dictionary = bindings[slot_v]
		var src := str(entry.get("source", "")).strip_edges().to_lower()
		var pitch := clampf(float(entry.get("pitch_scale", 1.0)), 0.5, 2.0)
		var gain_db := clampf(float(entry.get("gain_db", 0.0)), -24.0, 6.0)
		var stream: AudioStreamWAV = null
		var is_loop := (slot == "epstein_hum")

		if src.begins_with("synth:"):
			var parts := src.split(":")
			if parts.size() >= 3:
				var freqs: Array = [float(parts[1])]
				var dur_ms := float(parts[2])
				if parts.size() >= 4:
					freqs.push_back(float(parts[2]))
					dur_ms = float(parts[3])
				stream = _synth_radio_cue(freqs, clampf(dur_ms / 1000.0, 0.02, 1.5), false)
		elif not src.is_empty() and not ("/" in src or "\\" in src or ".." in src):
			var stock_res := "res://assets/audio/" + src
			if FileAccess.file_exists(stock_res):
				stream = _load_wav(stock_res, is_loop)
			else:
				var custom_abs := croot.path_join("assets/audio").path_join(src)
				if FileAccess.file_exists(custom_abs):
					stream = AudioStreamWAV.load_from_file(custom_abs)
					if stream != null and is_loop:
						stream.loop_mode = AudioStreamWAV.LOOP_FORWARD
						var sc: int = stream.data.size() / 2
						if sc > 0:
							stream.loop_end = sc

		if stream != null:
			if slot == "epstein_hum" and _hum_player != null:
				_hum_player.stream = stream
				_hum_player.pitch_scale = pitch
				applied_audio_binding_count += 1
			elif _fx_players.has(slot):
				var fp: AudioStreamPlayer = _fx_players[slot]
				fp.stream = stream
				fp.pitch_scale = pitch
				fp.volume_db = gain_db
				applied_audio_binding_count += 1
				if slot == "pdc_strafe" and _fx_players.has("pd_intercept"):
					var pdp: AudioStreamPlayer = _fx_players["pd_intercept"]
					pdp.stream = stream
					pdp.pitch_scale = pitch
					pdp.volume_db = gain_db
	return applied_audio_binding_count


func _synth_detonation_cue() -> AudioStreamWAV:
	# Sprint 80 (ADR-074): Synthesized sub-bass reactor/hull detonation rumble + metallic fracture crack
	var sr := 22050
	var dur_s := 0.36
	var total := int(round(sr * dur_s))
	var pcm := PackedByteArray()
	pcm.resize(total * 2)
	var rng := RandomNumberGenerator.new()
	rng.seed = 8042
	var phase := 0.0
	for i in range(total):
		var t := float(i) / float(sr)
		var u := float(i) / maxf(1.0, float(total))
		var freq := lerpf(118.0, 38.0, sqrt(u))
		phase += TAU * freq / float(sr)
		var attack := minf(1.0, float(i) / 110.0)
		var decay := exp(-u * 3.4)
		var sub_boom := sin(phase) * 0.65 + sin(phase * 1.52) * 0.22
		var crack := rng.randf_range(-1.0, 1.0) * exp(-u * 9.5) * 0.55
		var sample := clampf((sub_boom + crack) * attack * decay * 0.52, -1.0, 1.0)
		pcm.encode_s16(i * 2, clampi(int(round(sample * 32767.0)), -32768, 32767))
	var wav := AudioStreamWAV.new()
	wav.format = AudioStreamWAV.FORMAT_16_BITS
	wav.mix_rate = sr
	wav.stereo = false
	wav.data = pcm
	return wav
