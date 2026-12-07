extends Node3D

const Instruments = preload("res://instruments.gd")

var instruments: Control
var _camera: Camera3D
var _beacon: Node3D
var _berth: Node3D
var _stars: MeshInstance3D
var _player: AudioStreamPlayer
var _drive_player: AudioStreamPlayer
var _tones: Dictionary = {}
var _jitter_phase := 0.0


func _ready() -> void:
	var environment_node := WorldEnvironment.new()
	var night := Environment.new()
	night.background_mode = Environment.BG_COLOR
	night.background_color = Color("060b17")
	environment_node.environment = night
	add_child(environment_node)

	_camera = Camera3D.new()
	_camera.fov = 67.0
	_camera.near = 0.045
	_camera.far = 30_000.0
	add_child(_camera)
	_camera.make_current()
	_make_stars()
	_make_beacon()
	_make_berth()

	var canvas := CanvasLayer.new()
	add_child(canvas)
	instruments = Instruments.new()
	instruments.camera = _camera
	instruments.mouse_filter = Control.MOUSE_FILTER_IGNORE
	canvas.add_child(instruments)
	instruments.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_player = AudioStreamPlayer.new()
	add_child(_player)
	_drive_player = AudioStreamPlayer.new()
	_drive_player.stream = _drive_loop()
	_drive_player.volume_db = -60.0
	add_child(_drive_player)


func show_flight(pose: Dictionary, snapshot: Dictionary, local: Dictionary) -> void:
	if not pose.is_empty():
		_camera.quaternion = pose.orientation
		var delivered: float = float(snapshot.get("delivered", 0.0))
		if delivered > 0.01 and DisplayServer.get_name() != "headless":
			_jitter_phase += 0.37
			_camera.position = Vector3(sin(_jitter_phase * 2.1), cos(_jitter_phase * 1.7), 0.0) * (0.005 * delivered)
		else:
			_camera.position = Vector3.ZERO
		# A camera-relative origin keeps distant flight geometry precise. Only snapshots move it.
		_beacon.position = pose.beacon - pose.position
		_beacon.visible = true
		if _berth != null:
			var berth_raw: Variant = snapshot.get("berth_position_m")
			if berth_raw is Array and berth_raw.size() == 3:
				var berth_g := Vector3(-float(berth_raw[1]), float(berth_raw[2]), -float(berth_raw[0]))
				_berth.position = berth_g - pose.position
				_berth.visible = true
			else:
				_berth.visible = false
	_update_drive_audio(snapshot)
	instruments.update_flight(pose, snapshot, local)


func _update_drive_audio(snapshot: Dictionary) -> void:
	if DisplayServer.get_name() == "headless" or _drive_player == null:
		return
	var delivered: float = float(snapshot.get("delivered", 0.0))
	if delivered > 0.01:
		if not _drive_player.playing:
			_drive_player.play()
		_drive_player.volume_db = lerpf(-26.0, -8.0, delivered)
		_drive_player.pitch_scale = 1.22 if "thermal_derate" in snapshot.get("reasons", []) else lerpf(0.85, 1.15, delivered)
	elif _drive_player.playing:
		_drive_player.stop()


func tone(action: String) -> void:
	if DisplayServer.get_name() == "headless":
		return
	if not _tones.has(action):
		match action:
			"armed": _tones[action] = _chime([440.0, 660.0])
			"cut": _tones[action] = _chime([330.0, 220.0])
			"finished": _tones[action] = _chime([440.0, 587.0, 784.0])
			"latch": _tones[action] = _chime([220.0, 330.0, 440.0])
			"alarm": _tones[action] = _chime([620.0, 440.0, 620.0])
			"rcs": _tones[action] = _chime([190.0])
			_: return
	_player.stream = _tones[action]
	_player.play()


func _make_stars() -> void:
	var random := RandomNumberGenerator.new()
	random.seed = 563_392
	var points := PackedVector3Array()
	var colors := PackedColorArray()
	for i in range(2800):
		var z := random.randf_range(-1.0, 1.0)
		var azimuth := random.randf_range(0.0, TAU)
		var radius := sqrt(1.0 - z * z)
		points.push_back(Vector3(radius * cos(azimuth), z, radius * sin(azimuth)) * 12_000.0)
		var tint := Color("7d98c6").lerp(Color("f3e6d6"), random.randf())
		var brightness := pow(random.randf(), 2.2) * 0.62 + 0.17
		colors.push_back(Color(tint.r * brightness, tint.g * brightness, tint.b * brightness))
	var data := []
	data.resize(Mesh.ARRAY_MAX)
	data[Mesh.ARRAY_VERTEX] = points
	data[Mesh.ARRAY_COLOR] = colors
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_POINTS, data)
	var material := StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.vertex_color_use_as_albedo = true
	material.use_point_size = true
	material.point_size = 1.6
	_stars = MeshInstance3D.new()
	_stars.mesh = mesh
	_stars.material_override = material
	add_child(_stars)


func _make_berth() -> void:
	_berth = Node3D.new()
	_berth.visible = false
	add_child(_berth)
	var collar := TorusMesh.new()
	collar.inner_radius = 1.6
	collar.outer_radius = 2.0
	collar.rings = 32
	collar.ring_segments = 8
	var inst := MeshInstance3D.new()
	inst.mesh = collar
	inst.rotation.x = PI / 2.0
	var mat := StandardMaterial3D.new()
	mat.albedo_color = Color("8de4dd")
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	inst.material_override = mat
	_berth.add_child(inst)


func _make_beacon() -> void:
	_beacon = Node3D.new()
	_beacon.visible = false
	add_child(_beacon)
	var core := SphereMesh.new()
	core.radius = 1.25
	core.height = 2.5
	core.radial_segments = 16
	core.rings = 8
	_add_beacon_mesh(core, Color("fff1b9"))
	var ring := TorusMesh.new()
	ring.inner_radius = 4.7
	ring.outer_radius = 5.0
	ring.rings = 48
	ring.ring_segments = 8
	_add_beacon_mesh(ring, Color("ffaf70"))
	_add_beacon_mesh(ring, Color("ffaf70")).rotation.x = PI / 2.0
	_add_beacon_mesh(ring, Color("ffaf70")).rotation.z = PI / 2.0


func _add_beacon_mesh(mesh: PrimitiveMesh, color: Color) -> MeshInstance3D:
	var instance := MeshInstance3D.new()
	instance.mesh = mesh
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	instance.material_override = material
	_beacon.add_child(instance)
	return instance


func _chime(frequencies: Array) -> AudioStreamWAV:
	const SAMPLE_RATE := 22_050
	const SAMPLES_PER_NOTE := 1700
	var data := PackedByteArray()
	data.resize(frequencies.size() * SAMPLES_PER_NOTE * 2)
	for note in range(frequencies.size()):
		for sample in range(SAMPLES_PER_NOTE):
			var envelope := sin(PI * sample / SAMPLES_PER_NOTE)
			var value := sin(TAU * frequencies[note] * sample / SAMPLE_RATE) * envelope * 2600.0
			data.encode_s16((note * SAMPLES_PER_NOTE + sample) * 2, int(value))
	var sound := AudioStreamWAV.new()
	sound.format = AudioStreamWAV.FORMAT_16_BITS
	sound.mix_rate = SAMPLE_RATE
	sound.data = data
	return sound


func _drive_loop() -> AudioStreamWAV:
	const SAMPLE_RATE := 22_050
	const COUNT := 4410
	var data := PackedByteArray()
	data.resize(COUNT * 2)
	for i in range(COUNT):
		var t := float(i) / SAMPLE_RATE
		var val := (sin(TAU * 68.0 * t) * 0.65 + sin(TAU * 136.0 * t) * 0.35) * 2400.0
		data.encode_s16(i * 2, int(val))
	var loop := AudioStreamWAV.new()
	loop.format = AudioStreamWAV.FORMAT_16_BITS
	loop.mix_rate = SAMPLE_RATE
	loop.loop_mode = AudioStreamWAV.LOOP_FORWARD
	loop.loop_end = COUNT
	loop.data = data
	return loop
