extends Node3D

const AssetLoader = preload("res://asset_loader.gd")
const ScaleRegistry = preload("res://scale_registry.gd")
const HardpointGizmoView = preload("res://menu/hardpoint_gizmo_view.gd")
const CombatVfx = preload("res://vfx/combat_vfx.gd")
const SoundEngine = preload("res://sound_engine.gd")
const PlumeShader = preload("res://shaders/epstein_plume.gdshader")
const PlanetoidShader = preload("res://shaders/planetoid_surface.gdshader")
const DeepSpaceSkyShader = preload("res://shaders/deep_space_sky.gdshader")
const PlanetoidRingShader = preload("res://shaders/planetoid_ring.gdshader")
const CockpitGlassShader = preload("res://shaders/cockpit_glass.gdshader")
const Instruments = preload("res://instruments.gd")
const BridgeRigFactory = preload("res://bridge_rig_factory.gd")
const SyntheticCamWall = preload("res://synthetic_cam_wall.gd")
const EngineeringPanel = preload("res://engineering_panel.gd")
const OpsPanel = preload("res://ops_panel.gd")
const TacticalPanel = preload("res://tactical_panel.gd")
const ShipOSPanel = preload("res://shipos_panel.gd")

var instruments: Control
var bridge_rig: Node3D
var synthetic_wall: Control
var right_drawer_open := false
var combat_vfx: Node3D
var sound_engine: Node
var camera_mode := "HELM_COCKPIT"
var graphics_tier := "high"
var selected_target_id := ""
var freelook_yaw := 0.0
var freelook_pitch := 0.0
var freelook_sensitivity := 0.0045
var orbit_zoom_scale := 1.0
const DEFAULT_ORBIT_YAW := 0.743165
const DEFAULT_ORBIT_PITCH := 0.271725
const DEFAULT_ORBIT_RADIUS_MULT := 1.043264
var orbit_yaw := DEFAULT_ORBIT_YAW
var orbit_pitch := DEFAULT_ORBIT_PITCH
var orbit_sensitivity := 0.0065
var orbit_target_locked := false
var _last_orbit_cam_dir_local := Vector3(0.68, 0.28, 0.74).normalized()
var show_own_prow_in_cockpit := true
var _camera: Camera3D
var _cockpit_layer: CanvasLayer
var _cockpit_vp_container: SubViewportContainer
var _cockpit_vp: SubViewport
var _cic_obscured := false
var _cockpit_camera: Camera3D
var _cockpit_env: WorldEnvironment
var _cockpit_sun_light: DirectionalLight3D
var _cockpit_muzzle_light: OmniLight3D
var _world_env: WorldEnvironment
var _sky_mat: ShaderMaterial
var _cam_attrs: CameraAttributesPractical
var _sun_light: DirectionalLight3D
var _rim_light: DirectionalLight3D
var _bridge_key_light: OmniLight3D
var _bridge_alert_light: OmniLight3D
var _bridge_console_light: OmniLight3D
var _bridge_vac_strobe_light: OmniLight3D
var _mfd_glass_mat: ShaderMaterial
var _canopy_glass_mat: ShaderMaterial
var _beacon: Node3D
var _berth: Node3D
var _berth_drum: Node3D
var _berth_hub_rigs: Dictionary = {}
var _berth_cranes: Array[Node3D] = []
var _berth_commissioned_rig: Node3D
var _berth_window_mat: StandardMaterial3D
var _berth_beacon_mat: StandardMaterial3D
var _berth_accent_mat: StandardMaterial3D
var _berth_hub_theme := "sol_standard"
var _berth_hub_beacon_period := 1.6
var _berth_hub_shortage := false
var _berth_hub_active_cranes := 1
var _berth_hub_commissioned_count := 0
var _berth_hub_sig := ""
var _ship_rig: Node3D
var _hull_fallback_core: Node3D
var _drive_plume: MeshInstance3D
var _rad_port: MeshInstance3D
var _rad_stbd: MeshInstance3D
var _rad_mat: StandardMaterial3D
var _plume_mat: StandardMaterial3D
var _plume_shader_mat: ShaderMaterial
var _plume_inner_shader_mat: ShaderMaterial
var _plume_light: OmniLight3D
var _planetoid_shader_mat: ShaderMaterial
var _ring_shader_mat: ShaderMaterial
var _belt_multimesh: MultiMeshInstance3D
var _vfx_time := 0.0
var _rcs_jets: Dictionary = {}
var _hull_corvette: Node3D
var _hull_tug: Node3D
var _hull_courier: Node3D
var _hull_kestrel: Node3D
var _hull_morrigan: Node3D
var _hull_bastion: Node3D
var _hull_custom: Node3D
var _hull_custom_loaded_id := ""
var _hull_dmg_mat: StandardMaterial3D
var _hull_scorch_mat: StandardMaterial3D
var _hull_glb_meshes: Array[MeshInstance3D] = []
var _hull_prow_top_y: Dictionary = {}
var _pdc_turret_nodes: Array[Dictionary] = []
var _tether_beam: MeshInstance3D
var _tether_mat: StandardMaterial3D
var replay_director_pose: Dictionary = {}
var _gravity_nodes: Array[Dictionary] = []
var _cockpit_rig: Node3D
var _canopy_glass_nodes: Array[Node3D] = []
var _last_frame_delta := 0.016
var _bridge_corvette: Node3D
var _bridge_tug: Node3D
var _bridge_courier: Node3D
var _annunciator_mats: Dictionary = {}
var _throttle_lever: Node3D
var _stick_yoke: Node3D
var _throttle_bar_mat: StandardMaterial3D
var _eng_screen_panel: Control
var _ops_screen_panel: Control
var _tactical_screen_panel: Control
var _shipos_screen_panel: Control
var _eng_screen_mat: StandardMaterial3D
var _ops_screen_mat: StandardMaterial3D
var _monitor_viewports: Array[SubViewport] = []
var _last_monitor_update_usec: int = 0
var _last_monitor_hud_online: bool = true
var _contact_marker: MeshInstance3D
var _track_rigs: Array[Node3D] = []
var _track_mats: Array[StandardMaterial3D] = []
var _track_models: Array[Dictionary] = []
var _track_fallbacks: Array[Array] = []
var _track_flares: Array[MeshInstance3D] = []
var _track_flare_mats: Array[StandardMaterial3D] = []
var _track_drums: Array[Node3D] = []
var _proj_meshes: Array[MeshInstance3D] = []
var _proj_slug_mat: StandardMaterial3D
var _proj_pdc_mat: StandardMaterial3D
var _proj_rocket_mat: StandardMaterial3D
var _salvo_meshes: Array[MeshInstance3D] = []
var _salvo_in_mat: StandardMaterial3D
var _salvo_out_mat: StandardMaterial3D
var _cm_meshes: Array[MeshInstance3D] = []
var _burst_fx: Array[Dictionary] = []
var _prev_threat_positions: Dictionary = {}
var _prev_proj_positions: Array[Vector3] = []
var _prev_salvo_positions: Array[Vector3] = []
var _active_burst_count := 0
var _stars: MeshInstance3D
var _player: AudioStreamPlayer
var _drive_player: AudioStreamPlayer
var _tones: Dictionary = {}
var _jitter_phase := 0.0
var _fx_beam: MeshInstance3D
var _fx_mat: StandardMaterial3D
var _fx_ticks := 0
var _recoil_kick := 0.0
var _recoil_pitch := 0.0
var _muzzle_flash_light: OmniLight3D
var _muzzle_flash_age := 1.0
var _kill_flash_light: OmniLight3D
var _kill_flash_age := 2.0
var _shockwave_ring: MeshInstance3D
var _shockwave_mat: StandardMaterial3D
var _shockwave_age := 2.0
var _shockwave_dur := 1.05
var _shockwave_max_scale := 60.0
var _debris_multimesh: MultiMeshInstance3D
var _debris_chunks: Array[Dictionary] = []
var _debris_age := 6.0
var _debris_dur := 5.0
var _destroyed_track_ids: Dictionary = {}
var _last_pose_position := Vector3.ZERO
var _kill_breakup_count := 0
var _last_vfx_tick := -1
var ghost_hints_enabled := true
var _ghost_mesh: ImmediateMesh
var _ghost_lines: MeshInstance3D
var _ghost_ring: MeshInstance3D
var _ghost_ring_mat: StandardMaterial3D
var _ghost_active_gate := ""


func _ready() -> void:
	_sun_light = DirectionalLight3D.new()
	_sun_light.light_color = Color("fff3df")
	_sun_light.light_energy = 2.15
	_sun_light.shadow_enabled = DisplayServer.get_name() != "headless"
	_sun_light.directional_shadow_mode = DirectionalLight3D.SHADOW_PARALLEL_4_SPLITS
	_sun_light.directional_shadow_max_distance = ScaleRegistry.EXTERIOR_SHADOW_MAX_DIST_M
	_sun_light.rotation_degrees = Vector3(-28.0, -42.0, 0.0)
	add_child(_sun_light)
	var sun_dir := (_sun_light.basis.z).normalized()

	_world_env = WorldEnvironment.new()
	var night := Environment.new()
	var sky := Sky.new()
	_sky_mat = ShaderMaterial.new()
	_sky_mat.shader = DeepSpaceSkyShader
	_sky_mat.set_shader_parameter("sun_dir", sun_dir)
	sky.sky_material = _sky_mat
	sky.process_mode = Sky.PROCESS_MODE_QUALITY
	night.background_mode = Environment.BG_SKY
	night.sky = sky
	night.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	night.ambient_light_sky_contribution = 0.65
	night.ambient_light_color = Color("3a4d6d")
	night.ambient_light_energy = 0.62
	night.reflected_light_source = Environment.REFLECTION_SOURCE_SKY
	night.tonemap_mode = Environment.TONE_MAPPER_ACES
	night.tonemap_exposure = 1.05
	night.glow_enabled = true
	night.glow_blend_mode = Environment.GLOW_BLEND_MODE_SOFTLIGHT
	night.glow_hdr_threshold = 1.26
	night.glow_intensity = 0.40
	night.glow_bloom = 0.14
	night.set_glow_level(1, 0.32)
	night.set_glow_level(2, 0.52)
	night.set_glow_level(3, 0.38)
	night.set_glow_level(4, 0.18)
	_world_env.environment = night
	_cam_attrs = CameraAttributesPractical.new()
	_cam_attrs.exposure_multiplier = 1.0
	_world_env.camera_attributes = _cam_attrs
	add_child(_world_env)

	_rim_light = DirectionalLight3D.new()
	_rim_light.light_color = Color("7aa8e8")
	_rim_light.light_energy = 0.55
	_rim_light.rotation_degrees = Vector3(24.0, 138.0, 0.0)
	add_child(_rim_light)

	combat_vfx = CombatVfx.new()
	add_child(combat_vfx)

	_camera = Camera3D.new()
	_camera.fov = 67.0
	_camera.near = ScaleRegistry.EXTERIOR_CAMERA_NEAR_M
	_camera.far = ScaleRegistry.EXTERIOR_CAMERA_FAR_M
	add_child(_camera)
	_camera.make_current()
	_make_stars()
	_make_beacon()
	_make_berth()
	_make_gravity_and_tether()
	_make_ship_and_contact()
	_make_cockpit_rig()
	apply_graphics_tier(graphics_tier)

	var wall_layer := CanvasLayer.new()
	wall_layer.layer = 0
	add_child(wall_layer)
	synthetic_wall = SyntheticCamWall.new()
	wall_layer.add_child(synthetic_wall)

	var canvas := CanvasLayer.new()
	canvas.layer = 1
	add_child(canvas)
	instruments = Instruments.new()
	instruments.camera = _camera
	instruments.mouse_filter = Control.MOUSE_FILTER_IGNORE
	canvas.add_child(instruments)
	instruments.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	sound_engine = SoundEngine.new()
	add_child(sound_engine)
	_player = AudioStreamPlayer.new()
	_player.bus = "CockpitAlerts"
	add_child(_player)
	_drive_player = AudioStreamPlayer.new()
	_drive_player.bus = "HullVibration"
	_drive_player.stream = _drive_loop()
	_drive_player.volume_db = -60.0
	add_child(_drive_player)


func apply_graphics_tier(tier: String) -> void:
	var t := tier.to_lower()
	if t == "forward_plus":
		t = "high"
	elif t == "gl_compatibility":
		t = "compat"
	if t not in ["high", "ultra", "compat"]:
		t = "high"
	graphics_tier = t
	if _world_env == null or _world_env.environment == null:
		return
	var env := _world_env.environment
	var is_headless := DisplayServer.get_name() == "headless"
	var vp := get_viewport()
	if t == "ultra":
		env.ssao_enabled = not is_headless
		env.ssao_radius = 1.2
		env.ssao_intensity = 1.6
		env.ssil_enabled = not is_headless
		env.ssil_intensity = 0.65
		env.ssr_enabled = not is_headless
		env.ssr_max_steps = 24
		env.glow_enabled = true
		if vp != null and not is_headless:
			vp.msaa_3d = Viewport.MSAA_4X
			vp.use_taa = true
	elif t == "high":
		# ADR-042: SSAO/SSIL/SSR belong to ULTRA; exterior space is >95% empty sky so skipping
		# exterior SSAO on HIGH saves a full-screen depth/normal pass while preserving PBR+Bloom+2xMSAA.
		env.ssao_enabled = false
		env.ssil_enabled = false
		env.ssr_enabled = false
		env.glow_enabled = true
		if vp != null and not is_headless:
			vp.msaa_3d = Viewport.MSAA_2X
			vp.use_taa = false
	else:
		env.ssao_enabled = false
		env.ssil_enabled = false
		env.ssr_enabled = false
		env.glow_enabled = false
		if vp != null and not is_headless:
			vp.msaa_3d = Viewport.MSAA_DISABLED
			vp.use_taa = false


	if vp != null and not is_headless:
		vp.positional_shadow_atlas_size = 0
	if _sun_light != null:
		_sun_light.directional_shadow_mode = (
			DirectionalLight3D.SHADOW_PARALLEL_4_SPLITS if t == "ultra" else DirectionalLight3D.SHADOW_PARALLEL_2_SPLITS
		)
	if _cockpit_vp != null and not is_headless:
		if t == "ultra":
			# Exterior viewport runs full 4x MSAA + TAA + SSAO/SSIL/SSR + Glow (ADR-042);
			# interior bridge uses TAA + FXAA without redundant second-viewport MSAA/bloom passes.
			_cockpit_vp.msaa_3d = Viewport.MSAA_DISABLED
			_cockpit_vp.screen_space_aa = Viewport.SCREEN_SPACE_AA_FXAA
			_cockpit_vp.use_taa = true
		elif t == "high":
			# Interior bridge uses FXAA on HIGH to avoid a second 1080p HDR 2x MSAA resolve pass while keeping crisp edges.
			_cockpit_vp.msaa_3d = Viewport.MSAA_DISABLED
			_cockpit_vp.screen_space_aa = Viewport.SCREEN_SPACE_AA_FXAA
			_cockpit_vp.use_taa = false
		else:
			_cockpit_vp.msaa_3d = Viewport.MSAA_DISABLED
			_cockpit_vp.screen_space_aa = Viewport.SCREEN_SPACE_AA_DISABLED
			_cockpit_vp.use_taa = false
	if _cockpit_env != null and _cockpit_env.environment != null:
		# Exterior viewport owns HDR bloom/glow; disabling redundant transparent-layer bloom saves a 6-mip full-screen pass.
		_cockpit_env.environment.glow_enabled = false


func set_mobile_performance_mode(enabled: bool) -> void:
	if enabled:
		apply_graphics_tier("compat")
		if _sun_light != null:
			_sun_light.directional_shadow_mode = DirectionalLight3D.SHADOW_ORTHOGONAL
	else:
		apply_graphics_tier("high")


func adjust_orbit_zoom(delta_steps: float) -> float:
	orbit_zoom_scale = clampf(orbit_zoom_scale * pow(0.88, delta_steps), 0.45, 3.50)
	return orbit_zoom_scale


func _process(delta: float) -> void:
	_last_frame_delta = delta
	_vfx_time += delta
	if _plume_shader_mat != null:
		_plume_shader_mat.set_shader_parameter("time_sec", _vfx_time)
	if _plume_inner_shader_mat != null:
		_plume_inner_shader_mat.set_shader_parameter("time_sec", _vfx_time)
	if _berth_drum != null and _berth != null and _berth.visible:
		_berth_drum.rotate_z(delta * 0.45)
	if _berth != null and _berth.visible:
		for ci in range(_berth_cranes.size()):
			var crane := _berth_cranes[ci]
			if crane != null and crane.visible:
				var swing := sin(_vfx_time * (0.45 + 0.12 * float(ci)) + float(ci) * 1.57) * 0.24
				crane.rotation.y = swing
		if _berth_beacon_mat != null:
			var period := maxf(0.35, _berth_hub_beacon_period)
			var pulse := 0.30 + 0.70 * pow(maxf(0.0, sin(_vfx_time * TAU / period)), 2.0)
			_berth_beacon_mat.emission_energy_multiplier = (1.8 if _berth_hub_shortage else 1.2) * pulse
		if _berth_window_mat != null and _berth_hub_shortage:
			var warn_p := 0.55 + 0.45 * sin(_vfx_time * 3.2)
			_berth_window_mat.emission_energy_multiplier = 0.42 * warn_p
	for td in _track_drums:
		if td != null and td.is_visible_in_tree():
			td.rotate_z(delta * 0.45)
	var live_bursts := 0
	for b in _burst_fx:
		var age: float = float(b.age)
		var dur: float = float(b.duration)
		if age < dur:
			age += delta
			b.age = age
			var t := clampf(age / maxf(0.05, dur), 0.0, 1.0)
			var mesh_node: MeshInstance3D = b.mesh
			var mat_node: StandardMaterial3D = b.mat
			if t >= 1.0:
				mesh_node.visible = false
			else:
				live_bursts += 1
				var sc := lerpf(1.4, float(b.max_scale), sqrt(t))
				mesh_node.scale = Vector3.ONE * sc
				var c: Color = b.base_col
				mat_node.albedo_color = Color(c.r, c.g, c.b, (1.0 - t) * 0.85)
				mesh_node.visible = true
	_active_burst_count = live_bursts
	if _recoil_kick > 0.0:
		_recoil_kick = move_toward(_recoil_kick, 0.0, delta * 1.45)
	if _recoil_pitch > 0.0:
		_recoil_pitch = move_toward(_recoil_pitch, 0.0, delta * 0.14)
	if _muzzle_flash_light != null:
		if _muzzle_flash_age < 0.16:
			_muzzle_flash_age += delta
			var mt := clampf(_muzzle_flash_age / 0.16, 0.0, 1.0)
			_muzzle_flash_light.light_energy = 9.0 * (1.0 - mt)
			_muzzle_flash_light.visible = mt < 1.0
			if _cockpit_muzzle_light != null:
				_cockpit_muzzle_light.light_energy = 4.2 * (1.0 - mt)
				_cockpit_muzzle_light.visible = mt < 1.0
		else:
			_muzzle_flash_light.visible = false
			if _cockpit_muzzle_light != null:
				_cockpit_muzzle_light.visible = false
	if _kill_flash_light != null:
		if _kill_flash_age < 0.90:
			_kill_flash_age += delta
			var kt := clampf(_kill_flash_age / 0.90, 0.0, 1.0)
			_kill_flash_light.light_energy = 24.0 * pow(1.0 - kt, 1.7)
			_kill_flash_light.visible = kt < 1.0
		else:
			_kill_flash_light.visible = false
	if _shockwave_ring != null and _shockwave_mat != null:
		if _shockwave_age < _shockwave_dur:
			_shockwave_age += delta
			var st := clampf(_shockwave_age / maxf(0.05, _shockwave_dur), 0.0, 1.0)
			if st >= 1.0:
				_shockwave_ring.visible = false
			else:
				var sc := lerpf(2.4, _shockwave_max_scale, sqrt(st))
				_shockwave_ring.scale = Vector3(sc, sc * 0.36, sc)
				var col := _shockwave_mat.albedo_color
				_shockwave_mat.albedo_color = Color(col.r, col.g, col.b, (1.0 - st) * 0.88)
				_shockwave_ring.visible = true
		else:
			_shockwave_ring.visible = false
	if _debris_multimesh != null and _debris_multimesh.multimesh != null:
		if _debris_age < _debris_dur and not _debris_chunks.is_empty():
			_debris_age += delta
			var dt_frac := clampf(_debris_age / maxf(0.1, _debris_dur), 0.0, 1.0)
			if dt_frac >= 1.0:
				_debris_multimesh.visible = false
			else:
				var fade_s := maxf(0.08, 1.0 - pow(dt_frac, 3.0))
				var mm := _debris_multimesh.multimesh
				for i in range(mini(_debris_chunks.size(), mm.instance_count)):
					var c: Dictionary = _debris_chunks[i]
					c.pos = (c.pos as Vector3) + (c.vel as Vector3) * delta
					c.rot = (c.rot as Vector3) + (c.spin as Vector3) * delta
					var b := Basis.from_euler(c.rot as Vector3).scaled((c.scale as Vector3) * fade_s)
					mm.set_instance_transform(i, Transform3D(b, c.pos as Vector3))
				_debris_multimesh.visible = true
		else:
			_debris_multimesh.visible = false


func show_flight(pose: Dictionary, snapshot: Dictionary, local: Dictionary) -> void:
	var snap_tick := int(snapshot.get("tick", -1))
	if snap_tick >= 0:
		if _last_vfx_tick >= 0 and snap_tick < _last_vfx_tick:
			clear_transient_fx()
		_last_vfx_tick = snap_tick
	if _cic_obscured:
		if _cockpit_layer != null:
			_cockpit_layer.visible = false
		if _cockpit_vp != null:
			_cockpit_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED
		_update_drive_audio(snapshot)
		if sound_engine != null:
			sound_engine.update_audio(snapshot)
		instruments.update_flight(pose, snapshot, local)
		return
	if not pose.is_empty():
		_last_pose_position = pose.position
		var hid := str(snapshot.get("hull_id", "lab_courier"))
		if snapshot.get("hull_geometry") is Dictionary and not ScaleRegistry.FALLBACK_HULLS.has(hid):
			ScaleRegistry.register_dynamic_hull(hid, snapshot["hull_geometry"] as Dictionary, str(snapshot.get("visual_model", "corvette_escort")))
		var hspec := ScaleRegistry.hull_spec(hid)
		var bcls := BridgeRigFactory.bridge_class_for_snapshot(snapshot)
		var shuttered := (bcls == "MEDIUM_DECK") and bool(snapshot.get("bridge_shutter_closed", false))
		var orbit_d: float = float(hspec.orbit_distance_m) * orbit_zoom_scale
		var delivered: float = float(snapshot.get("delivered", 0.0))
		var jitter := Vector3.ZERO
		if delivered > 0.01 and DisplayServer.get_name() != "headless":
			_jitter_phase += 0.37
			jitter = Vector3(sin(_jitter_phase * 2.1), cos(_jitter_phase * 1.7), 0.0) * (0.005 * delivered)
		var recoil_off: Vector3 = pose.orientation * Vector3(0.0, _recoil_kick * 0.14, _recoil_kick * 0.48)
		var recoil_q := Quaternion(Vector3.RIGHT, _recoil_pitch)
		var fl_q := Quaternion.from_euler(Vector3(clampf(freelook_pitch, -0.48, 0.48), clampf(freelook_yaw, -0.72, 0.72), 0.0))
		var in_cockpit_cam := camera_mode in ["HELM_COCKPIT", "CONSOLE_LOOK"]
		# Camera modes only alter client presentation; Python remains authoritative.
		if camera_mode != "REPLAY_DIRECTOR" and _camera != null and absf(_camera.fov - 67.0) > 0.01:
			_camera.fov = 67.0
		if camera_mode == "ORBIT_EXTERIOR":
			var orbit_r := orbit_d * DEFAULT_ORBIT_RADIUS_MULT
			var target_pt: Vector3 = pose.orientation * Vector3(0.0, -float(hspec.height_m) * 0.04, -float(hspec.length_m) * 0.04) + jitter
			var up_dir: Vector3 = (pose.orientation * Vector3.UP).normalized()
			var cam_off: Vector3
			if orbit_target_locked:
				var rel_tgt := _resolve_selected_target_rel_g(pose, snapshot)
				if rel_tgt.length_squared() > 0.25:
					var to_tgt := rel_tgt.normalized()
					var ref_up := up_dir if absf(to_tgt.dot(up_dir)) < 0.94 else (Vector3.UP if absf(to_tgt.dot(Vector3.UP)) < 0.94 else Vector3.RIGHT)
					var cam_up := (ref_up - to_tgt * ref_up.dot(to_tgt)).normalized()
					var cam_dir_w := ((-to_tgt) * cos(0.22) + cam_up * sin(0.22)).normalized()
					_last_orbit_cam_dir_local = (pose.orientation.inverse() * cam_dir_w).normalized()
					cam_off = cam_dir_w * orbit_r + jitter + recoil_off
					up_dir = cam_up
				else:
					var cp_f := cos(0.24)
					var local_f := Vector3(0.0, sin(0.24), cp_f).normalized()
					_last_orbit_cam_dir_local = local_f
					cam_off = pose.orientation * (local_f * orbit_r) + jitter + recoil_off
			else:
				var cp_o := cos(orbit_pitch)
				var local_dir := Vector3(cp_o * sin(orbit_yaw), sin(orbit_pitch), cp_o * cos(orbit_yaw)).normalized()
				_last_orbit_cam_dir_local = local_dir
				cam_off = pose.orientation * (local_dir * orbit_r) + jitter + recoil_off
			var look_vec := (target_pt - cam_off).normalized()
			if absf(look_vec.dot(up_dir)) > 0.985:
				up_dir = (pose.orientation * Vector3.FORWARD).normalized()
				if absf(look_vec.dot(up_dir)) > 0.985:
					up_dir = Vector3.RIGHT
			_camera.look_at_from_position(cam_off, target_pt, up_dir)
			if _ship_rig != null:
				_ship_rig.quaternion = pose.orientation
				_ship_rig.position = jitter
				_ship_rig.visible = true
		elif camera_mode == "REPLAY_TACTICAL":
			var cam_off_t: Vector3 = pose.orientation * Vector3(orbit_d * 1.15, orbit_d * 1.35, orbit_d * 1.35) + jitter + recoil_off
			var target_pt_t: Vector3 = pose.orientation * Vector3(0.0, 0.0, -float(hspec.length_m) * 0.15) + jitter
			_camera.look_at_from_position(cam_off_t, target_pt_t, Vector3.UP)
			if _ship_rig != null:
				_ship_rig.quaternion = pose.orientation
				_ship_rig.position = jitter
				_ship_rig.visible = true
		elif camera_mode == "REPLAY_TORPEDO":
			var cam_off_p: Vector3 = pose.orientation * Vector3(-orbit_d * 0.45, -orbit_d * 0.12, -orbit_d * 0.68) + jitter + recoil_off
			var target_pt_p: Vector3 = pose.orientation * Vector3(0.0, 0.1, float(hspec.length_m) * 0.08) + jitter
			var up_p: Vector3 = (pose.orientation * Vector3.UP).normalized()
			_camera.look_at_from_position(cam_off_p, target_pt_p, up_p)
			if _ship_rig != null:
				_ship_rig.quaternion = pose.orientation
				_ship_rig.position = jitter
				_ship_rig.visible = true
		elif camera_mode == "REPLAY_DIRECTOR":
			var off_d: Vector3 = replay_director_pose.get("offset_m", Vector3(-orbit_d * 0.75, orbit_d * 0.35, orbit_d * 0.95)) if (replay_director_pose.get("offset_m") is Vector3) else Vector3(-orbit_d * 0.75, orbit_d * 0.35, orbit_d * 0.95)
			var look_d: Vector3 = replay_director_pose.get("look_offset_m", Vector3(0.0, 0.0, -float(hspec.length_m) * 0.12)) if (replay_director_pose.get("look_offset_m") is Vector3) else Vector3(0.0, 0.0, -float(hspec.length_m) * 0.12)
			var fov_d := clampf(float(replay_director_pose.get("fov_deg", 62.0)), 25.0, 110.0)
			_camera.fov = fov_d
			var cam_pos_d: Vector3 = pose.orientation * off_d + jitter + recoil_off
			var look_pt_d: Vector3 = pose.orientation * look_d + jitter
			if (cam_pos_d - look_pt_d).length_squared() < 0.25:
				cam_pos_d = look_pt_d + Vector3(0.0, 4.0, orbit_d)
			var look_axis_d := (look_pt_d - cam_pos_d).normalized()
			var up_d := Vector3.UP if absf(look_axis_d.dot(Vector3.UP)) < 0.98 else Vector3.RIGHT
			_camera.look_at_from_position(cam_pos_d, look_pt_d, up_d)
			if _ship_rig != null:
				_ship_rig.quaternion = pose.orientation
				_ship_rig.position = jitter
				_ship_rig.visible = true
		elif camera_mode == "TARGET_TRACK":
			var look_dir: Vector3 = (pose.beacon - pose.position).normalized()
			if look_dir.length_squared() > 0.001:
				_camera.look_at_from_position(Vector3.ZERO + jitter + recoil_off, look_dir * 10.0, Vector3.UP)
			else:
				_camera.quaternion = (pose.orientation * recoil_q).normalized()
				_camera.position = jitter + recoil_off
			if _ship_rig != null:
				_ship_rig.visible = false
		elif camera_mode == "CONSOLE_LOOK":
			_camera.quaternion = (pose.orientation * Quaternion(Vector3.RIGHT, -0.34) * fl_q * recoil_q).normalized()
			_camera.position = pose.orientation * Vector3(0.0, -0.18, 0.05) + jitter + recoil_off
			if _ship_rig != null:
				_ship_rig.visible = false
		else:
			_camera.quaternion = (pose.orientation * fl_q * recoil_q).normalized()
			_camera.position = jitter + recoil_off
			if _ship_rig != null:
				# On windowed Small Canopy & unshuttered Medium Deck bridges, position own 1:1 ship
				# relative to bridge_eye_g so the forward prow & nose railgun extend ahead through the canopy!
				var show_prow := show_own_prow_in_cockpit and (bcls == "SMALL_CANOPY" or (bcls == "MEDIUM_DECK" and not shuttered))
				_ship_rig.visible = show_prow
				if show_prow:
					# Native 1:1 hulls (ADR-076) guarantee >=2.0 m clear sightline ahead of bridge_eye_g,
					# letting the sleek forward prow & recessed spinal railgun frame the lower canopy naturally!
					var eye_g: Vector3 = hspec.bridge_eye_g
					_ship_rig.quaternion = pose.orientation
					_ship_rig.position = jitter - (pose.orientation * eye_g)

		# Sync Layer 2 foreground Cockpit SubViewport (near=0.04m, far=20.0m) cleanly with exterior camera
		var show_cockpit_fg := in_cockpit_cam and not _cic_obscured
		if _cockpit_layer != null:
			_cockpit_layer.visible = show_cockpit_fg
		if _cockpit_vp != null:
			_cockpit_vp.render_target_update_mode = SubViewport.UPDATE_ALWAYS if show_cockpit_fg else SubViewport.UPDATE_DISABLED
		if _cockpit_rig != null:
			_cockpit_rig.visible = show_cockpit_fg
			if show_cockpit_fg:
				_cockpit_rig.quaternion = pose.orientation
				_cockpit_rig.position = jitter
		if _cockpit_camera != null and show_cockpit_fg:
			_cockpit_camera.quaternion = _camera.quaternion
			_cockpit_camera.position = _camera.position

		_update_ship_visuals(snapshot, local)

		# A camera-relative origin keeps distant flight geometry precise. Only snapshots move it.
		var is_pu_snap := bool(snapshot.get("persistent_mode", false))
		_beacon.position = pose.beacon - pose.position
		_beacon.visible = (not is_pu_snap) and _beacon.position.length() > 1.5
		if _berth != null:
			var berth_raw: Variant = snapshot.get("berth_position_m")
			if berth_raw is Array and berth_raw.size() == 3:
				var berth_g := Vector3(-float(berth_raw[1]), float(berth_raw[2]), -float(berth_raw[0]))
				var berth_pos: Vector3 = berth_g - (pose.position as Vector3)
				var b_tr: Dictionary = snapshot.get("tracks", {}).get(str(snapshot.get("berth_id", "")), {})
				var b_fw: Variant = b_tr.get("forward_world")
				var fg := Vector3.ZERO
				if b_fw is Array and b_fw.size() == 3:
					fg = Vector3(-float(b_fw[1]), float(b_fw[2]), -float(b_fw[0]))
				if fg.length_squared() > 0.001:
					var fg_n := fg.normalized()
					# Offset station along -berth_fwd by ship's nose collar distance so at dist=0 m
					# the ship's 1:1 nose collar sits flush against the 18 m station collar (zero physics change!).
					# In Persistent Universe, the ship launches outward from the 640 m belt_station collar
					# whose capture petals protrude 20.1 m forward in -Z, so add 24 m clearance behind the hull.
					var collar_off := ScaleRegistry.visual_station_berth_offset_m(hid) + (24.0 if is_pu_snap else 0.0)
					berth_pos -= fg_n * collar_off
					var b_uw: Variant = b_tr.get("up_world")
					var ug := Vector3(-float(b_uw[1]), float(b_uw[2]), -float(b_uw[0])) if (b_uw is Array and b_uw.size() == 3) else Vector3.UP
					if absf(fg_n.dot(ug.normalized())) > 0.98:
						ug = Vector3.RIGHT
					_berth.look_at_from_position(berth_pos, berth_pos + fg_n * maxf(1.0, berth_pos.length() * 0.01), ug)
				else:
					_berth.position = berth_pos
				_berth.visible = true
				_apply_station_hub_visuals(snapshot)
			else:
				_berth.visible = false
		_update_gravity_bodies(pose, snapshot)
		_update_tether_beam(pose, snapshot)
		_update_contact_marker(pose, snapshot)
		_update_projectiles(pose, snapshot)
		_update_shakedown_ghosts(pose, snapshot)
		var ship_ori: Quaternion = pose.orientation
		var eye_offset_g: Vector3 = hspec.bridge_eye_g
		var ship_rel_origin: Vector3 = jitter
		if _ship_rig != null and _ship_rig.visible:
			ship_rel_origin = _ship_rig.position
		elif in_cockpit_cam:
			ship_rel_origin = jitter - (ship_ori * eye_offset_g)
		if _fx_beam != null:
			var beam_len := clampf(float(hspec.length_m) * 2.8, 96.0, 280.0)
			var beam_mid_z := -(float(hspec.length_m) * 0.50 + beam_len * 0.50)
			var beam_y := -float(hspec.height_m) * 0.06
			_fx_beam.position = ship_rel_origin + (ship_ori * Vector3(0.0, beam_y, beam_mid_z))
			_fx_beam.quaternion = ship_ori * Quaternion(Vector3.RIGHT, -PI * 0.5)
			_fx_beam.scale = Vector3(1.0, beam_len, 1.0)
		if _muzzle_flash_light != null:
			_muzzle_flash_light.omni_range = clampf(float(hspec.length_m) * 1.15, 36.0, 128.0)
			_muzzle_flash_light.position = ship_rel_origin + (ship_ori * Vector3(0.0, -float(hspec.height_m) * 0.06, -(float(hspec.length_m) * 0.52)))
		if combat_vfx != null:
			var vfx_pose := pose.duplicate()
			vfx_pose["ship_origin"] = ship_rel_origin
			combat_vfx.update_vfx(snapshot, vfx_pose)
	if _fx_ticks > 0:
		_fx_ticks -= 1
	if _fx_beam != null:
		_fx_beam.visible = _fx_ticks > 0
	_update_drive_audio(snapshot)
	if sound_engine != null:
		sound_engine.update_audio(snapshot)
	update_monitors(snapshot)
	if synthetic_wall != null:
		synthetic_wall.update_wall(pose, snapshot, _camera, camera_mode, _last_frame_delta, right_drawer_open, selected_target_id)
	var hud_local := local.duplicate()
	hud_local["camera_info"] = camera_facing_info(pose, snapshot)
	instruments.update_flight(pose, snapshot, hud_local)


func camera_facing_info(pose: Dictionary = {}, snapshot: Dictionary = {}) -> Dictionary:
	var label := "BRIDGE · FORWARD"
	var short_lbl := "BRIDGE FWD"
	var hint := "Looking out ship bow · [C] Next Camera"
	match camera_mode:
		"CONSOLE_LOOK":
			label = "BRIDGE · CONSOLE LOOK"
			short_lbl = "CONSOLE"
			hint = "Bridge instrument angle · [C] Next Camera"
		"ORBIT_EXTERIOR":
			label = "EXTERIOR ORBIT"
			short_lbl = "EXT ORBIT"
			hint = "[RMB Drag] Orbit · [2xRMB] Lock Target · [C] Bridge"
		"TARGET_TRACK":
			label = "TARGET TRACK CAM"
			short_lbl = "TGT TRACK"
			hint = "Auto-aimed at active target · [C] Bridge"
		"REPLAY_TACTICAL":
			label = "REPLAY · TACTICAL"
			short_lbl = "TACTICAL"
			hint = "Tactical replay angle"
		"REPLAY_TORPEDO":
			label = "REPLAY · ORDNANCE"
			short_lbl = "ORDNANCE"
			hint = "Ordnance replay camera"
		"REPLAY_DIRECTOR":
			label = "REPLAY · DIRECTOR SPLINE"
			short_lbl = "DIRECTOR"
			hint = "Catmull-Rom keyframed machinima spline"

	var ship_ori: Quaternion = pose.get("orientation", Quaternion.IDENTITY) if (pose.get("orientation") is Quaternion) else Quaternion.IDENTITY
	var ship_fwd: Vector3 = (ship_ori * Vector3.FORWARD).normalized()
	var cam_fwd: Vector3 = (-_camera.global_transform.basis.z).normalized() if _camera != null else ship_fwd
	var off_nose_deg := rad_to_deg(acos(clampf(cam_fwd.dot(ship_fwd), -1.0, 1.0)))

	var bcls := str(snapshot.get("bridge_class", "MEDIUM_DECK")).to_upper()
	var shuttered := bool(snapshot.get("bridge_shutter_closed", false))
	var wall_active := (camera_mode in ["HELM_COCKPIT", "CONSOLE_LOOK"]) and (bcls == "LARGE_CIC" or (bcls == "MEDIUM_DECK" and shuttered))
	var wall_mode := str(snapshot.get("cam_wall_mode", "FWD_OPTICAL")).to_upper()
	var rear_wall := wall_active and wall_mode == "AFT_RETRO"
	var rear_ext := (camera_mode in ["ORBIT_EXTERIOR", "TARGET_TRACK"]) and off_nose_deg >= 105.0
	var is_rear := rear_wall or rear_ext
	var facing := "AFT" if is_rear else ("OBLIQUE" if (camera_mode in ["ORBIT_EXTERIOR", "TARGET_TRACK"] and off_nose_deg >= 45.0) else "FORWARD")

	if rear_wall:
		label = "AFT RETRO-CAM · REAR VIEW"
		short_lbl = "AFT RETRO"
		hint = "Looking out stern · [Alt+C] Forward Cam"
		off_nose_deg = 180.0
	elif rear_ext:
		short_lbl = "%s · AFT" % short_lbl

	return {
		"mode": camera_mode,
		"label": label,
		"short": short_lbl,
		"hint": hint,
		"facing": facing,
		"off_nose_deg": off_nose_deg,
		"is_rear_facing": is_rear,
		"wall_mode": wall_mode if wall_active else "",
		"orbit_target_locked": orbit_target_locked if camera_mode == "ORBIT_EXTERIOR" else false,
	}


func orbit_drag(rel: Vector2) -> void:
	if orbit_target_locked:
		var ld := _last_orbit_cam_dir_local.normalized()
		orbit_yaw = atan2(ld.x, ld.z)
		orbit_pitch = clampf(asin(clampf(ld.y, -0.99, 0.99)), -1.35, 1.35)
		orbit_target_locked = false
	orbit_yaw = wrapf(orbit_yaw - rel.x * orbit_sensitivity, -PI, PI)
	orbit_pitch = clampf(orbit_pitch + rel.y * orbit_sensitivity, -1.35, 1.35)


func _resolve_selected_target_rel_g(pose: Dictionary, snapshot: Dictionary) -> Vector3:
	if pose.is_empty():
		return Vector3.ZERO
	var ship_pos: Vector3 = pose.get("position", Vector3.ZERO)
	var tid := selected_target_id
	if tid.is_empty():
		tid = str(snapshot.get("selected_target_id", ""))
	var tracks_v: Variant = snapshot.get("tracks", {})
	if not tid.is_empty() and tracks_v is Dictionary:
		var tracks_d: Dictionary = tracks_v
		if tracks_d.has(tid) and tracks_d[tid] is Dictionary:
			var tr_p: Variant = (tracks_d[tid] as Dictionary).get("position_m")
			if tr_p is Array and tr_p.size() == 3:
				return Vector3(-float(tr_p[1]), float(tr_p[2]), -float(tr_p[0])) - ship_pos
	var contacts_v: Variant = snapshot.get("contacts", [])
	if not tid.is_empty() and contacts_v is Array:
		for c in contacts_v:
			if c is Dictionary and str((c as Dictionary).get("id", "")) == tid:
				var cp: Variant = (c as Dictionary).get("position_m")
				if cp is Array and cp.size() == 3:
					return Vector3(-float(cp[1]), float(cp[2]), -float(cp[0])) - ship_pos
	var berth_raw: Variant = snapshot.get("berth_position_m")
	if berth_raw is Array and berth_raw.size() == 3:
		var bp := Vector3(-float(berth_raw[1]), float(berth_raw[2]), -float(berth_raw[0])) - ship_pos
		if bp.length_squared() > 0.25:
			return bp
	var is_pu_snap := bool(snapshot.get("persistent_mode", false))
	if not is_pu_snap and pose.has("beacon"):
		var b_rel: Vector3 = (pose.beacon as Vector3) - ship_pos
		if b_rel.length_squared() > 1.5:
			return b_rel
	if tracks_v is Dictionary:
		var best_rel := Vector3.ZERO
		var best_d2 := INF
		for k in (tracks_v as Dictionary).keys():
			var tv: Variant = (tracks_v as Dictionary)[k]
			if tv is Dictionary:
				var tp: Variant = (tv as Dictionary).get("position_m")
				if tp is Array and tp.size() == 3:
					var rel := Vector3(-float(tp[1]), float(tp[2]), -float(tp[0])) - ship_pos
					var d2 := rel.length_squared()
					if d2 > 0.25 and d2 < best_d2:
						best_d2 = d2
						best_rel = rel
		return best_rel
	return Vector3.ZERO


func reset_orbit_camera_to_target(pose: Dictionary, snapshot: Dictionary) -> String:
	var rel := _resolve_selected_target_rel_g(pose, snapshot)
	if rel.length_squared() > 0.25:
		orbit_target_locked = true
		var tid := selected_target_id
		if tid.is_empty():
			tid = str(snapshot.get("selected_target_id", ""))
		var disp_name := tid.replace("_", " ").to_upper()
		var tracks_v: Variant = snapshot.get("tracks")
		if tracks_v is Dictionary and (tracks_v as Dictionary).has(tid) and (tracks_v as Dictionary)[tid] is Dictionary:
			var t_nm := str(((tracks_v as Dictionary)[tid] as Dictionary).get("name", ""))
			if not t_nm.is_empty():
				disp_name = t_nm.to_upper()
		return ("LOCKED ON %s" % disp_name) if not disp_name.is_empty() else "LOCKED ON TARGET"
	orbit_target_locked = false
	orbit_yaw = 0.0
	orbit_pitch = 0.24
	return "RESET FORWARD"


func set_cic_obscured(obscured: bool) -> void:
	_cic_obscured = obscured
	visible = not obscured
	if _cockpit_layer != null and obscured:
		_cockpit_layer.visible = false
	if _cockpit_vp != null and obscured:
		_cockpit_vp.render_target_update_mode = SubViewport.UPDATE_DISABLED
	if synthetic_wall != null and obscured:
		synthetic_wall.visible = false


func update_monitors(snapshot: Dictionary) -> void:
	if _cic_obscured or snapshot.is_empty():
		return
	var hud_online: bool = snapshot.get("hud_bus_online", true)
	var now_usec := Time.get_ticks_usec()
	if _last_monitor_update_usec != 0 and hud_online == _last_monitor_hud_online and (now_usec - _last_monitor_update_usec) < 66_000:
		return
	_last_monitor_update_usec = now_usec
	_last_monitor_hud_online = hud_online
	if _eng_screen_mat != null:
		_eng_screen_mat.albedo_color = Color.WHITE if hud_online else Color(0.09, 0.09, 0.12)
	if _ops_screen_mat != null:
		_ops_screen_mat.albedo_color = Color.WHITE if hud_online else Color(0.09, 0.09, 0.12)
	if _eng_screen_panel != null:
		_eng_screen_panel.update_state(snapshot)
	var show_tactical := snapshot.get("tactical") is Dictionary
	if _tactical_screen_panel != null:
		_tactical_screen_panel.visible = show_tactical
		if show_tactical:
			_tactical_screen_panel.update_state(snapshot)
	if _ops_screen_panel != null:
		_ops_screen_panel.visible = not show_tactical
		if not show_tactical:
			_ops_screen_panel.update_state(snapshot)
	if _shipos_screen_panel != null:
		_shipos_screen_panel.update_state(snapshot)
	for vp in _monitor_viewports:
		if vp != null:
			vp.render_target_update_mode = SubViewport.UPDATE_ONCE


func clear_transient_fx() -> void:
	## Reset transient weapon/breakup/debris FX cleanly across scenario reset or switch.
	_fx_ticks = 0
	_recoil_kick = 0.0
	_recoil_pitch = 0.0
	_muzzle_flash_age = 1.0
	_kill_flash_age = 2.0
	_shockwave_age = _shockwave_dur
	_debris_age = _debris_dur
	_debris_chunks.clear()
	_prev_threat_positions.clear()
	_prev_proj_positions.clear()
	_prev_salvo_positions.clear()
	_destroyed_track_ids.clear()
	if _fx_beam != null:
		_fx_beam.visible = false
	if _muzzle_flash_light != null:
		_muzzle_flash_light.visible = false
	if _kill_flash_light != null:
		_kill_flash_light.visible = false
	if _shockwave_ring != null:
		_shockwave_ring.visible = false
	if _debris_multimesh != null:
		_debris_multimesh.visible = false
	for b in _burst_fx:
		b.age = float(b.duration)
		var mesh_node: MeshInstance3D = b.mesh
		if mesh_node != null:
			mesh_node.visible = false
	_active_burst_count = 0
	if combat_vfx != null and combat_vfx.has_method("reset_vfx"):
		combat_vfx.reset_vfx()


func trigger_fx(reason: String) -> void:
	if combat_vfx != null:
		combat_vfx.trigger_fx(reason)
	if sound_engine != null:
		sound_engine.trigger_fx(reason)
	if _fx_beam == null or _fx_mat == null:
		return
	match reason:
		"railgun_fired":
			_recoil_kick = 0.24
			_recoil_pitch = 0.018
			_muzzle_flash_age = 0.0
			if _muzzle_flash_light != null:
				_muzzle_flash_light.light_energy = 9.0
				_muzzle_flash_light.visible = true
			if _cockpit_muzzle_light != null:
				_cockpit_muzzle_light.light_energy = 4.2
				_cockpit_muzzle_light.visible = true
			_fx_mat.albedo_color = Color(0.78, 0.96, 1.0, 0.94)
			_fx_ticks = 9
		"rocket_fired":
			_fx_mat.albedo_color = Color("ffb275")
			_fx_ticks = 7
		"torpedo_launched", "missile_launched":
			_fx_mat.albedo_color = Color("ffb275")
			_fx_ticks = 10
		"pd_intercept", "escort_pd_intercept", "npc_pd_intercept", "pdc_flak_hit":
			_fx_mat.albedo_color = Color("8de4dd")
			_fx_ticks = 8
		"pdc_strafe", "pdc_manual_burst", "pdc_burst_ordered":
			_fx_mat.albedo_color = Color("ffb275")
			_fx_ticks = 6
		"sector_jumped":
			_fx_mat.albedo_color = Color("b3a1de")
			_fx_ticks = 14
		_:
			return
	_fx_beam.visible = true


func _make_shakedown_ghosts() -> void:
	# Sprint 49 (ADR-053): Zero-cost 3D ghost trajectories & attitude rings for Mission 0 CADET mode
	_ghost_mesh = ImmediateMesh.new()
	_ghost_lines = MeshInstance3D.new()
	_ghost_lines.mesh = _ghost_mesh
	var lmat := StandardMaterial3D.new()
	lmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	lmat.vertex_color_use_as_albedo = true
	lmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	lmat.no_depth_test = true
	_ghost_lines.material_override = lmat
	_ghost_lines.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_ghost_lines.visible = false
	add_child(_ghost_lines)

	var torus := TorusMesh.new()
	torus.inner_radius = 1.65
	torus.outer_radius = 1.88
	torus.rings = 32
	torus.ring_segments = 8
	_ghost_ring = MeshInstance3D.new()
	_ghost_ring.mesh = torus
	_ghost_ring_mat = StandardMaterial3D.new()
	_ghost_ring_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_ghost_ring_mat.albedo_color = Color(0.49, 0.91, 1.0, 0.72)
	_ghost_ring_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_ghost_ring_mat.no_depth_test = true
	_ghost_ring.material_override = _ghost_ring_mat
	_ghost_ring.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_ghost_ring.visible = false
	add_child(_ghost_ring)


func _update_shakedown_ghosts(pose: Dictionary, snapshot: Dictionary) -> void:
	var shk_v: Variant = snapshot.get("shakedown")
	if not ghost_hints_enabled or not (shk_v is Dictionary) or not bool(snapshot.get("hud_bus_online", true)):
		if _ghost_lines != null:
			_ghost_lines.visible = false
		if _ghost_ring != null:
			_ghost_ring.visible = false
		_ghost_active_gate = ""
		return
	var shk: Dictionary = shk_v
	var gid := str(shk.get("gate_id", ""))
	if bool(shk.get("completed", false)) or str(shk.get("mode", "CADET")).to_upper() != "CADET" or gid not in ["M0.3", "M0.4", "M0.6", "M0.7"]:
		if _ghost_lines != null:
			_ghost_lines.visible = false
		if _ghost_ring != null:
			_ghost_ring.visible = false
		_ghost_active_gate = ""
		return
	if _ghost_lines == null or _ghost_ring == null:
		_make_shakedown_ghosts()

	_ghost_active_gate = gid
	_ghost_mesh.clear_surfaces()
	var cyan := Color(0.49, 0.91, 1.0, 0.78)
	var amber := Color(1.0, 0.70, 0.46, 0.76)
	var coral := Color(0.99, 0.51, 0.42, 0.86)
	var emerald := Color(0.38, 0.96, 0.66, 0.88)

	var ori: Quaternion = pose.orientation
	var nose_dir := (ori * Vector3.FORWARD).normalized()
	var vel_raw: Array = snapshot.get("velocity_mps", [0.0, 0.0, 0.0])
	var vel_g := Vector3(-float(vel_raw[1]), float(vel_raw[2]), -float(vel_raw[0])) if vel_raw.size() == 3 else Vector3.ZERO
	var spd := vel_g.length()
	var vdir := vel_g / spd if spd > 0.25 else nose_dir

	_ghost_mesh.surface_begin(Mesh.PRIMITIVE_LINES)
	if gid == "M0.3":
		# 3D ghost attitude slew target ring 22 deg starboard of forward
		var target_dir := (ori * Quaternion(Vector3.UP, deg_to_rad(-22.0)) * Vector3.FORWARD).normalized()
		for i in range(10):
			var t0 := float(i) / 10.0
			var t1 := minf(1.0, t0 + 0.06)
			var p0 := nose_dir.slerp(target_dir, t0) * 18.0
			var p1 := nose_dir.slerp(target_dir, t1) * 18.0
			_ghost_mesh.surface_set_color(cyan)
			_ghost_mesh.surface_add_vertex(p0)
			_ghost_mesh.surface_add_vertex(p1)
		_ghost_ring_mat.albedo_color = cyan
		_place_ghost_ring(target_dir * 18.0, target_dir)
	elif gid == "M0.4":
		# Dotted cyan 6-DOF RCS translation rail 10m starboard without rotating hull
		var stbd := (ori * Vector3.RIGHT).normalized()
		var fwd_off := nose_dir * 14.0
		for i in range(10):
			var d0 := float(i) * 1.0
			var d1 := d0 + 0.55
			_ghost_mesh.surface_set_color(cyan)
			_ghost_mesh.surface_add_vertex(fwd_off + stbd * d0)
			_ghost_mesh.surface_add_vertex(fwd_off + stbd * d1)
		_ghost_ring_mat.albedo_color = cyan
		_place_ghost_ring(fwd_off + stbd * 10.0, nose_dir)
	elif gid == "M0.6":
		# Dotted cyan inertial velocity ray + amber separation arc between NOSE and VELOCITY
		for i in range(18):
			var d0 := 6.0 + float(i) * 9.0
			var d1 := d0 + 5.0
			_ghost_mesh.surface_set_color(cyan)
			_ghost_mesh.surface_add_vertex(vdir * d0)
			_ghost_mesh.surface_add_vertex(vdir * d1)
		for i in range(12):
			var t0 := float(i) / 12.0
			var t1 := minf(1.0, t0 + 0.055)
			var p0 := vdir.slerp(nose_dir, t0) * 18.0
			var p1 := vdir.slerp(nose_dir, t1) * 18.0
			_ghost_mesh.surface_set_color(amber)
			_ghost_mesh.surface_add_vertex(p0)
			_ghost_mesh.surface_add_vertex(p1)
		_ghost_ring_mat.albedo_color = cyan
		_place_ghost_ring(vdir * 22.0, vdir)
	elif gid == "M0.7":
		# Dotted braking path to stop_point_m + Coral (or Emerald when locked!) 180-deg Retrograde flip ring
		var ng: Dictionary = snapshot.get("nav_guidance", {}) if snapshot.get("nav_guidance") is Dictionary else {}
		var ret_locked := bool(ng.get("retro_locked", false))
		var stop_pt_v: Variant = ng.get("stop_point_m")
		var ship_raw: Array = snapshot.get("position_m", [0.0, 0.0, 0.0])
		if stop_pt_v is Array and (stop_pt_v as Array).size() == 3 and ship_raw.size() == 3:
			var sp_a: Array = stop_pt_v
			var rel_sim := Vector3(float(sp_a[0]) - float(ship_raw[0]), float(sp_a[1]) - float(ship_raw[1]), float(sp_a[2]) - float(ship_raw[2]))
			var rel_g := Vector3(-rel_sim.y, rel_sim.z, -rel_sim.x)
			var dist_g := minf(rel_g.length(), 450.0)
			if dist_g > 6.0:
				var rdir := rel_g.normalized()
				var segs := 16
				for i in range(segs):
					var f0 := float(i) / float(segs)
					var f1 := minf(1.0, f0 + 0.038)
					var c_seg := cyan.lerp(amber, f0)
					_ghost_mesh.surface_set_color(c_seg)
					_ghost_mesh.surface_add_vertex(rdir * (4.0 + f0 * dist_g))
					_ghost_mesh.surface_add_vertex(rdir * (4.0 + f1 * dist_g))
		var retro_dir := -vdir
		for i in range(10):
			var t0 := float(i) / 10.0
			var t1 := minf(1.0, t0 + 0.055)
			var p0 := nose_dir.slerp(retro_dir, t0) * 18.0
			var p1 := nose_dir.slerp(retro_dir, t1) * 18.0
			_ghost_mesh.surface_set_color(emerald if ret_locked else coral)
			_ghost_mesh.surface_add_vertex(p0)
			_ghost_mesh.surface_add_vertex(p1)
		_ghost_ring_mat.albedo_color = emerald if ret_locked else coral
		_place_ghost_ring(retro_dir * 18.0, retro_dir)
	_ghost_mesh.surface_end()
	_ghost_lines.visible = true
	_ghost_ring.visible = true


func _place_ghost_ring(pos: Vector3, normal_dir: Vector3) -> void:
	var n := normal_dir.normalized()
	var up := Vector3.UP if absf(n.dot(Vector3.UP)) < 0.96 else Vector3.RIGHT
	_ghost_ring.look_at_from_position(pos, pos + n, up)
	# TorusMesh lies in XZ plane (hole along +Y); rotate +90 deg X so ring faces normal_dir
	_ghost_ring.rotate_object_local(Vector3.RIGHT, PI * 0.5)


func _update_ship_visuals(snapshot: Dictionary, local: Dictionary) -> void:
	var delivered := float(snapshot.get("delivered", 0.0))
	var overdrive := bool(snapshot.get("overdrive", false))
	var temp_k := float(snapshot.get("drive_temp_k", 300.0))
	var rad_dep := bool(snapshot.get("radiator_deployed", true))
	var heat_t := clampf((temp_k - 300.0) / 550.0, 0.0, 1.0)

	if _throttle_lever != null:
		var demand: Dictionary = local.get("demand", {})
		var req := float(demand.get("throttle", snapshot.get("requested", 0.0)))
		var trans: Array = demand.get("translation", [0.0, 0.0, 0.0])
		var lat_t := float(trans[1]) if trans.size() >= 2 else 0.0
		_throttle_lever.rotation = Vector3(
			lerpf(0.38, -0.46, clampf(req, 0.0, 1.0)),
			0.0,
			clampf(-lat_t * 0.22, -0.26, 0.26)
		)
	if _throttle_bar_mat != null:
		var tcol := Color("243146").lerp(Color("ffb275"), delivered)
		_throttle_bar_mat.albedo_color = tcol
		_throttle_bar_mat.emission_enabled = delivered > 0.02
		_throttle_bar_mat.emission = Color("8de4dd") if overdrive else Color("ffb275")
		_throttle_bar_mat.emission_energy_multiplier = (3.4 if overdrive else 2.2) * delivered
	if _stick_yoke != null:
		var demand2: Dictionary = local.get("demand", {})
		var rate: Array = demand2.get("rate", [0.0, 0.0, 0.0])
		if rate.size() == 3:
			_stick_yoke.rotation = Vector3(-float(rate[1]) * 0.25, -float(rate[2]) * 0.22, -float(rate[0]) * 0.25)

	var hid := str(snapshot.get("hull_id", "lab_courier"))
	if snapshot.get("hull_geometry") is Dictionary and not ScaleRegistry.FALLBACK_HULLS.has(hid):
		ScaleRegistry.register_dynamic_hull(hid, snapshot["hull_geometry"] as Dictionary, str(snapshot.get("visual_model", "corvette_escort")))
	var hspec := ScaleRegistry.hull_spec(hid)
	var h_len := float(hspec.length_m)
	var h_beam := float(hspec.beam_m)
	var h_ht := float(hspec.height_m)
	var bell_g: Vector3 = hspec.drive_bell_g
	var kb: Dictionary = hspec.get("kitbash", {}) if hspec.get("kitbash") is Dictionary else {}
	var kb_vfx: Dictionary = kb.get("vfx_audio", {}) if kb.get("vfx_audio") is Dictionary else {}
	var plume_len_mult := clampf(float(kb_vfx.get("plume_length_scale", 1.0)), 0.5, 2.0)

	if _drive_plume != null:
		_drive_plume.visible = delivered > 0.01
		var pw := clampf(h_beam * 0.28, 1.8, 9.5)
		var pl := clampf(h_len * 0.22, 4.0, 26.0) * (0.35 + delivered * 2.15) * plume_len_mult
		_drive_plume.scale = Vector3(pw, pl, pw)
		_drive_plume.position = bell_g + Vector3(0.0, 0.0, pl * 0.85)
		if _plume_mat != null:
			_plume_mat.albedo_color = Color("d8f8ff") if overdrive else Color("ffb275")
		if _plume_shader_mat != null:
			_plume_shader_mat.set_shader_parameter("throttle", clampf(delivered, 0.0, 1.0))
			_plume_shader_mat.set_shader_parameter("overdrive", 1.0 if overdrive else 0.0)
			if not kb_vfx.is_empty():
				HardpointGizmoView.apply_plume_vfx_parameters(_plume_shader_mat, kb_vfx)
		if _plume_inner_shader_mat != null:
			_plume_inner_shader_mat.set_shader_parameter("throttle", clampf(delivered, 0.0, 1.0))
			_plume_inner_shader_mat.set_shader_parameter("overdrive", 1.0 if overdrive else 0.0)
			if not kb_vfx.is_empty():
				HardpointGizmoView.apply_plume_vfx_parameters(_plume_inner_shader_mat, kb_vfx)
	if not kb_vfx.is_empty() and _fx_mat != null and kb_vfx.has("railgun_beam_hex"):
		var rcol := Color.from_string(str(kb_vfx["railgun_beam_hex"]), Color("7ce8ff"))
		_fx_mat.albedo_color = rcol
		_fx_mat.emission = rcol
	if not kb.is_empty() and sound_engine != null and sound_engine.has_method("apply_hull_audio_bindings"):
		sound_engine.apply_hull_audio_bindings(hid, kb, ScaleRegistry.resolve_content_dir())
	if _plume_light != null:
		_plume_light.visible = delivered > 0.01
		_plume_light.position = bell_g + Vector3(0.0, 0.0, h_len * 0.22)
		_plume_light.light_energy = delivered * (5.6 if overdrive else 3.6)
		_plume_light.light_color = Color("c59dff") if overdrive else Color("7ed6ff")
		_plume_light.omni_range = h_len * 2.2 + delivered * h_len * 2.0

	if _rad_port != null and _rad_stbd != null:
		var ext := h_beam * (0.62 if rad_dep else 0.30)
		_rad_port.position = Vector3(-ext, -h_ht * 0.04, h_len * 0.12)
		_rad_stbd.position = Vector3(ext, -h_ht * 0.04, h_len * 0.12)
		var rad_sx := clampf(h_beam * 0.45, 2.2, 12.0) * (1.0 if rad_dep else 0.22)
		var rad_sz := clampf(h_len * 0.22, 4.0, 22.0)
		_rad_port.scale = Vector3(rad_sx, 1.0, rad_sz)
		_rad_stbd.scale = Vector3(rad_sx, 1.0, rad_sz)
		if _rad_mat != null:
			_rad_mat.albedo_color = Color("222d3e").lerp(Color("a8432b"), heat_t)
			_rad_mat.emission_enabled = heat_t > 0.04
			_rad_mat.emission = Color("b82c12").lerp(Color("ff8c42"), heat_t)
			_rad_mat.emission_energy_multiplier = heat_t * 1.35

	var is_custom_ship := (not hid.is_empty() and hid != "lab_ship" and not ScaleRegistry.FALLBACK_HULLS.has(hid) and ScaleRegistry.has_hull(hid))
	if is_custom_ship and _hull_custom != null and _hull_custom_loaded_id != hid:
		for ch in _hull_custom.get_children():
			_hull_custom.remove_child(ch)
			ch.free()
		var vis_m := ScaleRegistry.visual_model_for_hull(hid)
		var custom_glb := str(kb.get("custom_glb_file", ""))
		var c_glb: Node3D = null
		if not custom_glb.is_empty():
			c_glb = AssetLoader.load_custom_or_stock_glb(vis_m, custom_glb, true, ScaleRegistry.resolve_content_dir())
			if c_glb != null:
				_hull_custom.add_child(c_glb)
		if c_glb == null:
			c_glb = _mount_glb_into(_hull_custom, "res://assets/models/%s.glb" % vis_m, [], true, _hull_scorch_mat)
		if c_glb != null:
			var f_c := AssetLoader.fit_node_to_length_m(c_glb, h_len, "z")
			if kb.get("pbr_livery") is Dictionary and not (kb["pbr_livery"] as Dictionary).is_empty():
				AssetLoader.apply_pbr_livery(c_glb, kb["pbr_livery"] as Dictionary)
			_hull_prow_top_y[hid] = AssetLoader.measure_node_aabb(c_glb).end.y * f_c
		if not kb.is_empty():
			HardpointGizmoView.build_kitbash_modules_into(_hull_custom, kb)
		_hull_custom_loaded_id = hid
	if _hull_custom != null:
		_hull_custom.visible = is_custom_ship
	if _hull_corvette != null:
		_hull_corvette.visible = (not is_custom_ship and hid == "corvette_escort")
	if _hull_tug != null:
		_hull_tug.visible = (not is_custom_ship and hid == "heavy_tug")
	if _hull_kestrel != null:
		_hull_kestrel.visible = (not is_custom_ship and hid == "kestrel_recon")
	if _hull_morrigan != null:
		_hull_morrigan.visible = (not is_custom_ship and hid == "morrigan_patrol")
	if _hull_bastion != null:
		_hull_bastion.visible = (not is_custom_ship and hid == "bastion_gunship")
	if _hull_courier != null:
		_hull_courier.visible = (not is_custom_ship and hid not in ["corvette_escort", "heavy_tug", "kestrel_recon", "morrigan_patrol", "bastion_gunship"])
	var bcls_cur := str(snapshot.get("bridge_class", hspec.get("bridge_class", "MEDIUM_DECK")))
	if _bridge_tug != null:
		_bridge_tug.visible = (hid in ["heavy_tug", "bastion_gunship"]) or (is_custom_ship and bcls_cur == "LARGE_CIC")
	if _bridge_courier != null:
		_bridge_courier.visible = (hid in ["lab_courier", "kestrel_recon"]) or (is_custom_ship and bcls_cur == "SMALL_CANOPY")
	if _bridge_corvette != null:
		_bridge_corvette.visible = not ((_bridge_tug != null and _bridge_tug.visible) or (_bridge_courier != null and _bridge_courier.visible))
	if bridge_rig != null:
		bridge_rig.update_rig(_last_frame_delta, snapshot, _canopy_glass_nodes, _canopy_glass_mat)

	var subs: Variant = snapshot.get("subsystems", {})
	var comps: Dictionary = snapshot.get("compartments", {}) if snapshot.get("compartments") is Dictionary else {}
	var breaches := int(comps.get("breach_count", 0))
	var fires := int(comps.get("fire_count", 0))
	var worst := 0
	if subs is Dictionary:
		for sk in ["drive_a", "drive_b", "reactor", "pd_turret"]:
			var st := str(subs.get(sk, {}).get("status", "NOMINAL"))
			if st in ["OFFLINE", "DESTROYED"]:
				worst = maxi(worst, 2)
			elif st == "DEGRADED":
				worst = maxi(worst, 1)
	if _hull_dmg_mat != null:
		_hull_dmg_mat.albedo_color = Color("fd826b") if worst >= 2 else (Color("ffb275") if worst == 1 else Color("7e8ca8"))
	if _hull_scorch_mat != null:
		var scorch_alpha := clampf(float(worst) * 0.22 + float(mini(breaches + fires, 3)) * 0.14, 0.0, 0.62)
		_hull_scorch_mat.albedo_color = Color(0.24, 0.09, 0.06, scorch_alpha)
		_hull_scorch_mat.emission_enabled = (worst >= 2 or breaches > 0 or fires > 0)
		_hull_scorch_mat.emission = Color("ff5c2b")
		_hull_scorch_mat.emission_energy_multiplier = 1.6 if (breaches > 0 or fires > 0) else 0.7

	var warn_k := float(snapshot.get("t_warn_k", 650.0))
	var alert_c := str(snapshot.get("alert_condition", "GREEN"))
	var mean_p := float(comps.get("mean_pressure_kpa", 101.3))
	var decompressing := (breaches > 0 or mean_p < 70.0)
	var hud_online := bool(snapshot.get("hud_bus_online", true))
	var sun_fwd := 0.0
	if _sun_light != null and _cockpit_rig != null:
		sun_fwd = maxf(0.0, (_cockpit_rig.quaternion * Vector3.FORWARD).dot((_sun_light.basis.z).normalized()))

	_set_annunciator("THERM", temp_k >= warn_k or bool(snapshot.get("thermal_trip", false)), Color("ffb275"))
	_set_annunciator("BREACH", breaches > 0 or fires > 0, Color("ff4c44"))
	_set_annunciator("G-LOC", bool(snapshot.get("g_loc_active", false)) or float(snapshot.get("crew_stress", 0.0)) >= 0.7, Color("fd826b"))
	_set_annunciator("RED", alert_c in ["YELLOW", "RED"], Color("ff3b30") if alert_c == "RED" else Color("ffb275"))
	if _bridge_key_light != null:
		if alert_c == "RED":
			_bridge_key_light.light_color = Color("5a2832")
			_bridge_key_light.light_energy = 0.65 + sun_fwd * 0.35
		elif alert_c == "YELLOW":
			_bridge_key_light.light_color = Color("f2b370")
			_bridge_key_light.light_energy = 1.05 + sun_fwd * 0.40
		else:
			_bridge_key_light.light_color = Color("a7c6ee").lerp(Color("ffebd1"), sun_fwd * 0.35)
			_bridge_key_light.light_energy = 1.45 + sun_fwd * 0.50
	if _bridge_alert_light != null:
		if alert_c == "RED":
			_bridge_alert_light.visible = true
			_bridge_alert_light.light_color = Color("ff2e24")
			_bridge_alert_light.light_energy = 1.4 + 0.65 * sin(_vfx_time * 5.0)
		elif alert_c == "YELLOW":
			_bridge_alert_light.visible = true
			_bridge_alert_light.light_color = Color("ffb275")
			_bridge_alert_light.light_energy = 0.80
		else:
			_bridge_alert_light.visible = false
			_bridge_alert_light.light_energy = 0.0
	if _bridge_console_light != null:
		if not hud_online:
			_bridge_console_light.light_energy = 0.08
			_bridge_console_light.light_color = Color("3a4258")
		else:
			var base_c := Color("62d2e8") if alert_c != "RED" else Color("ff7a52")
			if overdrive:
				base_c = base_c.lerp(Color("b690ff"), 0.45)
			elif delivered > 0.05:
				base_c = base_c.lerp(Color("9ceeff"), delivered * 0.35)
			_bridge_console_light.light_color = base_c
			_bridge_console_light.light_energy = 0.82 + delivered * 0.55 + sun_fwd * 0.25
	if _bridge_vac_strobe_light != null:
		_bridge_vac_strobe_light.visible = decompressing
		if decompressing:
			var pulse := 0.5 + 0.5 * sin(_vfx_time * 9.5)
			_bridge_vac_strobe_light.light_color = Color("ff9e3b").lerp(Color("ff3b30"), pulse)
			_bridge_vac_strobe_light.light_energy = 0.75 + 1.55 * pulse
		else:
			_bridge_vac_strobe_light.light_energy = 0.0
	if _mfd_glass_mat != null or _canopy_glass_mat != null:
		var a_str := 0.0
		var a_col := Vector3(0.42, 0.78, 0.92)
		if alert_c == "RED":
			a_str = 0.75 + 0.25 * sin(_vfx_time * 5.0)
			a_col = Vector3(1.0, 0.22, 0.18)
		elif decompressing:
			a_str = 0.65 + 0.35 * sin(_vfx_time * 9.5)
			a_col = Vector3(1.0, 0.62, 0.24)
		elif alert_c == "YELLOW":
			a_str = 0.42
			a_col = Vector3(1.0, 0.72, 0.38)
		if _mfd_glass_mat != null:
			_mfd_glass_mat.set_shader_parameter("alert_tint", a_col)
			_mfd_glass_mat.set_shader_parameter("alert_strength", a_str)
		if _canopy_glass_mat != null:
			_canopy_glass_mat.set_shader_parameter("alert_tint", a_col)
			_canopy_glass_mat.set_shader_parameter("alert_strength", a_str)

	var pdcs: Array = snapshot.get("pdc_turrets", [])
	var pdc_offsets: Array = (hspec.muzzle_offsets_m as Dictionary).get("pdc", []) if hspec.muzzle_offsets_m is Dictionary else []
	var pdc_scale := clampf(h_len / 14.0, 1.6, 5.2)
	for i in range(_pdc_turret_nodes.size()):
		var slot: Dictionary = _pdc_turret_nodes[i]
		var tnode: Node3D = slot.root
		if i < pdcs.size() and pdcs[i] is Dictionary:
			var pd: Dictionary = pdcs[i]
			var nb: Array = pd.get("normal_body", [0.0, 0.0, 1.0])
			var ab: Array = pd.get("aim_body", [1.0, 0.0, 0.0])
			var n_g := Vector3(-float(nb[1]), float(nb[2]), -float(nb[0])) if nb.size() == 3 else Vector3.UP
			if n_g.length_squared() < 0.001:
				n_g = Vector3.UP
			n_g = n_g.normalized()
			if i < pdc_offsets.size() and pdc_offsets[i] is Array:
				tnode.position = ScaleRegistry.sim_to_godot(pdc_offsets[i])
			else:
				tnode.position = n_g * (h_ht * 0.45) + Vector3(0.0, 0.0, -h_len * 0.14 if i < 2 else h_len * 0.14)
			tnode.scale = Vector3.ONE * pdc_scale
			var a_g := Vector3(-float(ab[1]), float(ab[2]), -float(ab[0])) if ab.size() == 3 else Vector3.FORWARD
			if a_g.length_squared() > 0.001:
				var up_ref := n_g if absf(a_g.normalized().dot(n_g)) < 0.96 else Vector3.RIGHT
				tnode.look_at_from_position(tnode.position, tnode.position + a_g.normalized(), up_ref)
			var muzzle: MeshInstance3D = slot.muzzle
			muzzle.visible = int(pd.get("burst_ticks", 0)) > 0
			tnode.visible = true
		else:
			tnode.visible = false

	if not _rcs_jets.is_empty():
		var rcs_sc := clampf(h_len / 10.0, 2.2, 8.0)
		_rcs_jets["fore"].position = Vector3(0.0, 0.0, -h_len * 0.48)
		_rcs_jets["aft"].position = Vector3(0.0, h_ht * 0.20, h_len * 0.46)
		_rcs_jets["port"].position = Vector3(-h_beam * 0.50, 0.0, -h_len * 0.25)
		_rcs_jets["stbd"].position = Vector3(h_beam * 0.50, 0.0, -h_len * 0.25)
		_rcs_jets["dorsal"].position = Vector3(0.0, h_ht * 0.50, -h_len * 0.25)
		_rcs_jets["ventral"].position = Vector3(0.0, -h_ht * 0.50, -h_len * 0.25)
		for rk in _rcs_jets:
			(_rcs_jets[rk] as Node3D).scale = Vector3.ONE * rcs_sc
		var rcs: Array = snapshot.get("rcs_delivered_n", [0.0, 0.0, 0.0])
		var omega: Array = snapshot.get("omega_body_rad_s", snapshot.get("rate_rad_s", [0.0, 0.0, 0.0]))
		var fx := float(rcs[0]) if rcs.size() >= 1 else 0.0
		var fy := float(rcs[1]) if rcs.size() >= 2 else 0.0
		var fz := float(rcs[2]) if rcs.size() >= 3 else 0.0
		var ox := float(omega[0]) if omega.size() >= 1 else 0.0
		var oy := float(omega[1]) if omega.size() >= 2 else 0.0
		var oz := float(omega[2]) if omega.size() >= 3 else 0.0
		_rcs_jets["fore"].visible = fx < -0.5 or absf(oy) > 0.03 or absf(oz) > 0.03
		_rcs_jets["aft"].visible = fx > 0.5
		_rcs_jets["stbd"].visible = fy > 0.5 or oz < -0.03
		_rcs_jets["port"].visible = fy < -0.5 or oz > 0.03
		_rcs_jets["ventral"].visible = fz > 0.5 or oy < -0.03 or absf(ox) > 0.03
		_rcs_jets["dorsal"].visible = fz < -0.5 or oy > 0.03 or absf(ox) > 0.03


func _update_gravity_bodies(pose: Dictionary, snapshot: Dictionary) -> void:
	var gravs: Array = snapshot.get("gravity_sources", [])
	var max_d := 140_000.0
	var idx := 0
	for g in gravs:
		if not (g is Dictionary) or idx >= _gravity_nodes.size():
			continue
		var mu := float(g.get("mu", 0.0))
		if mu <= 0.0:
			continue
		var gp_arr: Array = g.get("position_m", [0.0, 0.0, 0.0])
		if gp_arr.size() != 3:
			continue
		var gp_g := Vector3(-float(gp_arr[1]), float(gp_arr[2]), -float(gp_arr[0]))
		var rel: Vector3 = gp_g - pose.position
		var dist := maxf(rel.length(), 1.0)
		var vis_scale := minf(1.0, max_d / dist)
		var pos := rel * vis_scale
		var vis_r := maxf(1.5, float(g.get("radius_m", 1500.0)) * vis_scale)
		var vis_ring := vis_r * 2.6
		var node: Dictionary = _gravity_nodes[idx]
		node.root.position = pos
		node.body.scale = Vector3.ONE * vis_r
		node.ring.scale = Vector3(vis_ring, maxf(0.12, vis_r * 0.015), vis_ring)
		node.ring.rotation = Vector3(0.22, 0.0, -0.10)
		node.root.visible = true
		idx += 1
	for j in range(idx, _gravity_nodes.size()):
		_gravity_nodes[j].root.visible = false
	if _belt_multimesh != null:
		if idx > 0:
			var lead_g: Dictionary = _gravity_nodes[0]
			_belt_multimesh.position = lead_g.root.position
			var ring_scale: float = maxf(6.0, lead_g.body.scale.x * 2.2)
			_belt_multimesh.scale = Vector3.ONE * ring_scale
			_belt_multimesh.visible = true
		else:
			_belt_multimesh.visible = false


func _update_tether_beam(pose: Dictionary, snapshot: Dictionary) -> void:
	if _tether_beam == null:
		return
	_tether_beam.visible = false
	if str(snapshot.get("tether_state", "FREE")) != "ATTACHED":
		return
	var tid := str(snapshot.get("tether_target", ""))
	var tracks: Dictionary = snapshot.get("tracks", {})
	if not tracks.has(tid) or tracks[tid].get("lost", false):
		return
	var tp_arr: Variant = tracks[tid].get("position_m")
	if not (tp_arr is Array and tp_arr.size() == 3):
		return
	var hid := str(snapshot.get("hull_id", "lab_courier"))
	if snapshot.get("hull_geometry") is Dictionary and not ScaleRegistry.FALLBACK_HULLS.has(hid):
		ScaleRegistry.register_dynamic_hull(hid, snapshot["hull_geometry"] as Dictionary, str(snapshot.get("visual_model", "corvette_escort")))
	var hspec := ScaleRegistry.hull_spec(hid)
	var ori: Quaternion = pose.orientation
	var ship_origin := (_ship_rig.position if (_ship_rig != null and _ship_rig.visible) else Vector3.ZERO)
	var winch_g: Vector3 = ship_origin + (ori * (hspec.tether_hardpoint_g as Vector3))
	var tp_g := Vector3(-float(tp_arr[1]), float(tp_arr[2]), -float(tp_arr[0]))
	var end_g: Vector3 = tp_g - pose.position
	# Keep tethered target endpoint visually clear of bow winch boom when center-to-center distance is short
	var com_vec: Vector3 = end_g - ship_origin
	var tgt_mkey := ScaleRegistry.resolve_track_model_key(tid, tracks[tid] as Dictionary)
	var tgt_half := ScaleRegistry.target_length_for_model_key(tgt_mkey) * 0.5
	var min_clear := float(hspec.length_m) * 0.5 + maxf(8.5, tgt_half + 4.0)
	if com_vec.length() > 0.1 and com_vec.length() < min_clear:
		end_g = ship_origin + com_vec.normalized() * min_clear
	var rel: Vector3 = end_g - winch_g
	var length := rel.length()
	if length <= 0.4 or length > 800.0:
		return
	var mid := winch_g + rel * 0.5
	var dir := rel / length
	var q_tether := Quaternion.IDENTITY if dir.y > 0.999 else (Quaternion(Vector3.RIGHT, PI) if dir.y < -0.999 else Quaternion(Vector3.UP, dir))
	_tether_beam.position = mid
	_tether_beam.quaternion = q_tether
	_tether_beam.scale = Vector3(1.8, length, 1.8)
	var ratio := clampf(float(snapshot.get("tether_tension_n", 0.0)) / maxf(1.0, float(snapshot.get("tether_max_n", 450.0))), 0.0, 1.0)
	if _tether_mat != null:
		_tether_mat.albedo_color = Color("8de4dd").lerp(Color("fd826b"), ratio)
	_tether_beam.visible = true


func _model_res_for_track_key(model_key: String) -> String:
	match model_key:
		"kestrel_recon": return "res://assets/models/kestrel_recon.glb"
		"lab_courier": return "res://assets/models/lab_courier.glb"
		"morrigan_patrol": return "res://assets/models/morrigan_patrol.glb"
		"corvette_escort": return "res://assets/models/corvette_escort.glb"
		"heavy_tug": return "res://assets/models/heavy_tug.glb"
		"bastion_gunship": return "res://assets/models/bastion_gunship.glb"
		"freighter_hull": return "res://assets/models/freighter_hull.glb"
		"belt_station": return "res://assets/models/belt_station.glb"
		"salvage_pod":
			if FileAccess.file_exists("res://assets/models/salvage_pod.glb"):
				return "res://assets/models/salvage_pod.glb"
			return "res://assets/models/wreck_hulk.glb"
		"wreck_hulk": return "res://assets/models/wreck_hulk.glb"
		_:
			if model_key.begins_with("asteroid_"):
				var ast_path := "res://assets/models/%s.glb" % model_key
				if FileAccess.file_exists(ast_path):
					return ast_path
				return "res://assets/models/asteroid_01.glb"
			if ScaleRegistry.has_hull(model_key):
				return "res://assets/models/%s.glb" % ScaleRegistry.visual_model_for_hull(model_key)
			return "res://assets/models/morrigan_patrol.glb"


func _ensure_track_model(idx: int, model_key: String) -> Node3D:
	if idx < 0 or idx >= _track_models.size():
		return null
	var tmods: Dictionary = _track_models[idx]
	if tmods.has(model_key):
		return tmods[model_key] as Node3D
	var res_p := _model_res_for_track_key(model_key)
	var fb: Array = _track_fallbacks[idx] if idx < _track_fallbacks.size() else []
	var inst := _mount_glb_into(_track_rigs[idx], res_p, fb)
	if inst != null:
		var target_len := ScaleRegistry.target_length_for_model_key(model_key)
		AssetLoader.fit_node_to_length_m(inst, target_len, "z")
		if model_key == "belt_station":
			var tdrum := inst.find_child("CentrifugeDrum", true, false) as Node3D
			if tdrum != null:
				_track_drums.push_back(tdrum)
	tmods[model_key] = inst
	return inst


func _update_contact_marker(pose: Dictionary, snapshot: Dictionary) -> void:
	var tracks: Dictionary = snapshot.get("tracks", {})
	var tethered_tid := str(snapshot.get("tether_target", "")) if str(snapshot.get("tether_state", "FREE")) == "ATTACHED" else ""
	var own_hid := str(snapshot.get("hull_id", "lab_courier"))
	var own_half_len := float(ScaleRegistry.hull_spec(own_hid).length_m) * 0.5
	var ship_origin := (_ship_rig.position if (_ship_rig != null and _ship_rig.visible) else Vector3.ZERO)
	var idx := 0
	for tid in tracks:
		var tr: Dictionary = tracks[tid]
		if tr.get("kind") in ["ship", "hostile", "salvage", "gate"] and not tr.get("lost", false) and not bool(tr.get("bearing_only", false)) and tr.get("position_m") is Array:
			if idx < _track_rigs.size():
				var rig := _track_rigs[idx]
				var p_raw: Array = tr.position_m
				var p_g := Vector3(-float(p_raw[1]), float(p_raw[2]), -float(p_raw[0]))
				var pos_rel: Vector3 = p_g - (pose.position as Vector3)
				if str(tid) == tethered_tid:
					var com_v: Vector3 = pos_rel - ship_origin
					var t_mkey := ScaleRegistry.resolve_track_model_key(str(tid), tr)
					var t_half := ScaleRegistry.target_length_for_model_key(t_mkey) * 0.5
					var min_c := own_half_len + maxf(8.5, t_half + 4.0)
					if com_v.length() > 0.1 and com_v.length() < min_c:
						pos_rel = ship_origin + com_v.normalized() * min_c
				if pos_rel.length() > 240_000.0:
					continue
				rig.position = pos_rel
				rig.scale = Vector3.ONE
				var fw: Variant = tr.get("forward_world")
				if fw is Array and fw.size() == 3:
					var fg := Vector3(-float(fw[1]), float(fw[2]), -float(fw[0]))
					if fg.length_squared() > 0.001:
						var uw: Variant = tr.get("up_world")
						var ug := Vector3(-float(uw[1]), float(uw[2]), -float(uw[0])) if (uw is Array and uw.size() == 3) else Vector3.UP
						if absf(fg.normalized().dot(ug.normalized())) > 0.98:
							ug = Vector3.RIGHT
						rig.look_at_from_position(rig.position, rig.position + fg.normalized() * maxf(1.0, rig.position.length() * 0.01), ug)
				var is_dead := _destroyed_track_ids.has(str(tid)) or bool(tr.get("destroyed", false))
				var tkind := str(tr.get("kind", "ship"))
				if is_dead:
					rig.rotate_x(_vfx_time * 0.35)
					rig.rotate_y(_vfx_time * 0.22)
					_track_mats[idx].albedo_color = Color("3a2b28")
				else:
					_track_mats[idx].albedo_color = Color("fd826b") if tr.get("hostile", false) else (Color("b3a1de") if tkind == "gate" else (Color("ffb275") if tkind == "salvage" else Color("8de4dd")))
				var active_key := "wreck_hulk" if is_dead else ScaleRegistry.resolve_track_model_key(str(tid), tr)
				_ensure_track_model(idx, active_key)
				if idx < _track_models.size():
					var tmods: Dictionary = _track_models[idx]
					for mkey in tmods:
						var mnode: Node3D = tmods[mkey]
						if mnode != null:
							mnode.visible = (mkey == active_key)
				# Long-range drive torch flare keeps true 1:1 ships visually legible across 4-25 km
				if idx < _track_flares.size():
					var fl_mi := _track_flares[idx]
					var fl_mat := _track_flare_mats[idx]
					var dist_m := pos_rel.length()
					var show_flare := (not is_dead) and (tkind in ["ship", "hostile"]) and dist_m >= 260.0
					fl_mi.visible = show_flare
					if show_flare:
						var fl_sc := clampf(dist_m * 0.0085, 2.0, 32.0)
						fl_mi.scale = Vector3.ONE * fl_sc
						var t_len := ScaleRegistry.target_length_for_model_key(active_key)
						fl_mi.position = Vector3(0.0, 0.0, t_len * 0.52)
						fl_mat.albedo_color = Color(1.0, 0.52, 0.36, 0.85) if bool(tr.get("hostile", false)) else Color(0.54, 0.92, 1.0, 0.82)
				rig.visible = true
				idx += 1
	for j in range(idx, _track_rigs.size()):
		_track_rigs[j].visible = false
	if _contact_marker != null:
		_contact_marker.visible = false


func trigger_kill_breakup(pos_sim: Vector3, vel_sim: Vector3 = Vector3.ZERO, kill_kind: String = "hull_shatter", target_id: String = "") -> void:
	# Sprint 80 (ADR-074): Multi-stage ship breakup VFX (plasma flash, shockwave torus, 32 tumbling hull shards, audio)
	_kill_breakup_count += 1
	if not target_id.is_empty():
		_destroyed_track_ids[target_id] = true
	trigger_fx("ship_detonation")
	var pos_g := Vector3(-pos_sim.y, pos_sim.z, -pos_sim.x)
	var vel_g := Vector3(-vel_sim.y, vel_sim.z, -vel_sim.x)
	var rel := pos_g - _last_pose_position
	if rel.length() < 0.01:
		rel = Vector3(0.0, 0.0, -140.0)
	var d_scale := clampf(rel.length() / 320.0, 1.0, 4.2)
	var core_col := Color("a6f2ff") if kill_kind == "reactor_breach" else (Color("ff9e44") if kill_kind == "mobility_kill" else Color("ffb86b"))
	var ring_col := Color(0.58, 0.94, 1.0, 0.92) if kill_kind == "reactor_breach" else Color(1.0, 0.62, 0.28, 0.90)
	_spawn_world_burst(rel, core_col, 28.0 * d_scale, 0.78)
	_spawn_world_burst(rel, Color("ff6c36"), 46.0 * d_scale, 1.28)
	if _kill_flash_light != null:
		_kill_flash_light.position = rel
		_kill_flash_light.light_color = core_col
		_kill_flash_light.omni_range = 240.0 * d_scale
		_kill_flash_light.light_energy = 24.0
		_kill_flash_light.visible = true
		_kill_flash_age = 0.0
	if _shockwave_ring != null and _shockwave_mat != null:
		_shockwave_ring.position = rel
		var look_target := Vector3.ZERO
		if rel.length() > 1.0:
			var n := (look_target - rel).normalized()
			var up := Vector3.UP if absf(n.dot(Vector3.UP)) < 0.96 else Vector3.RIGHT
			_shockwave_ring.look_at_from_position(rel, look_target, up)
			_shockwave_ring.rotate_object_local(Vector3.RIGHT, PI * 0.5 + 0.28)
		_shockwave_mat.albedo_color = ring_col
		_shockwave_dur = 1.05
		_shockwave_max_scale = 58.0 * d_scale
		_shockwave_age = 0.0
		_shockwave_ring.scale = Vector3.ONE * 2.4
		_shockwave_ring.visible = true
	if _debris_multimesh != null and _debris_multimesh.multimesh != null:
		var mm := _debris_multimesh.multimesh
		var rng := RandomNumberGenerator.new()
		rng.seed = 8000 + _kill_breakup_count * 131
		_debris_chunks.clear()
		var shard_boost := clampf(d_scale * 0.65, 1.0, 2.5)
		for i in range(mm.instance_count):
			var dir := Vector3(rng.randf_range(-1.0, 1.0), rng.randf_range(-1.0, 1.0), rng.randf_range(-1.0, 1.0))
			if dir.length_squared() < 0.01:
				dir = Vector3.UP
			dir = dir.normalized()
			var spd := rng.randf_range(44.0, 118.0) * clampf(d_scale * 0.65, 1.0, 2.4)
			var c_pos := rel + dir * rng.randf_range(4.0, 16.0)
			var c_vel := vel_g * 0.35 + dir * spd
			var c_rot := Vector3(rng.randf_range(0.0, TAU), rng.randf_range(0.0, TAU), rng.randf_range(0.0, TAU))
			var c_spin := Vector3(rng.randf_range(-4.8, 4.8), rng.randf_range(-4.8, 4.8), rng.randf_range(-4.8, 4.8))
			var c_scale := Vector3(rng.randf_range(1.1, 3.0), rng.randf_range(0.55, 1.5), rng.randf_range(1.4, 3.8)) * shard_boost
			_debris_chunks.push_back({
				"pos": c_pos, "vel": c_vel, "rot": c_rot, "spin": c_spin, "scale": c_scale,
			})
			mm.set_instance_transform(i, Transform3D(Basis.from_euler(c_rot).scaled(c_scale), c_pos))
		_debris_age = 0.0
		_debris_dur = 5.0
		_debris_multimesh.visible = true


func _spawn_world_burst(world_offset: Vector3, col: Color, max_scale: float = 18.0, duration: float = 0.55) -> void:
	for b in _burst_fx:
		if float(b.age) >= float(b.duration):
			var mesh_node: MeshInstance3D = b.mesh
			var mat_node: StandardMaterial3D = b.mat
			mesh_node.position = world_offset
			mesh_node.scale = Vector3.ONE * 1.4
			mesh_node.visible = true
			b.base_col = col
			b.max_scale = max_scale
			b.duration = duration
			b.age = 0.0
			mat_node.albedo_color = Color(col.r, col.g, col.b, 0.85)
			_active_burst_count += 1
			return


func _update_projectiles(pose: Dictionary, snapshot: Dictionary) -> void:
	var projs: Array = snapshot.get("projectiles", [])
	var kinds: Array = snapshot.get("projectile_kinds", [])
	var pdirs: Array = snapshot.get("projectile_dirs", [])
	var hid := str(snapshot.get("hull_id", "lab_courier"))
	var h_len := float(ScaleRegistry.hull_spec(hid).length_m)
	var ship_rel: Vector3 = _ship_rig.position if (_ship_rig != null and _ship_rig.visible) else Vector3.ZERO
	var default_fwd: Vector3 = ((pose.orientation as Quaternion) * Vector3.FORWARD).normalized()
	var next_proj_pos: Array[Vector3] = []
	for i in range(_proj_meshes.size()):
		var mi := _proj_meshes[i]
		if i < projs.size() and projs[i] is Array and projs[i].size() == 3:
			var pr: Array = projs[i]
			var p_g := Vector3(-float(pr[1]), float(pr[2]), -float(pr[0]))
			var dir_g := default_fwd
			if i < pdirs.size() and pdirs[i] is Array and (pdirs[i] as Array).size() == 3:
				var pd: Array = pdirs[i]
				var dv := Vector3(-float(pd[1]), float(pd[2]), -float(pd[0]))
				if dv.length_squared() > 0.001:
					dir_g = dv.normalized()
			elif i < _prev_proj_positions.size():
				var delta_v := p_g - _prev_proj_positions[i]
				if delta_v.length_squared() > 0.05:
					dir_g = delta_v.normalized()
			next_proj_pos.push_back(p_g)
			var rel_pos: Vector3 = p_g - (pose.position as Vector3)
			# Offset CoM-spawned ordnance cleanly ahead of the 1:1 bow railgun muzzle on frame 0
			if (rel_pos - ship_rel).length() < 4.5:
				rel_pos += dir_g * (h_len * 0.50)
			var dist_m := rel_pos.length()
			var w_boost := clampf(1.0 + dist_m / 1150.0, 1.0, 3.8)
			var pkind := str(kinds[i]) if i < kinds.size() else "slug"
			var sc := Vector3(0.46 * w_boost, 0.46 * w_boost, clampf(16.0 + maxf(0.0, dist_m - 250.0) * 0.011, 16.0, 52.0))
			if pkind == "rocket":
				mi.material_override = _proj_rocket_mat if _proj_rocket_mat != null else _proj_slug_mat
				var rkt_z := 2.2 + maxf(0.0, dist_m - 900.0) * 0.0055
				sc = Vector3(0.75 * w_boost, 0.75 * w_boost, clampf(rkt_z, 2.2, 18.0))
			elif pkind in ["pdc_tracer", "pdc_round"]:
				mi.material_override = _proj_pdc_mat if _proj_pdc_mat != null else _proj_slug_mat
				sc = Vector3(0.36 * w_boost, 0.36 * w_boost, clampf(10.0 + maxf(0.0, dist_m - 250.0) * 0.008, 10.0, 32.0))
			else:
				if _proj_slug_mat != null:
					mi.material_override = _proj_slug_mat
			var up_ref := Vector3.UP if absf(dir_g.dot(Vector3.UP)) < 0.96 else Vector3.RIGHT
			mi.look_at_from_position(rel_pos, rel_pos + dir_g, up_ref)
			mi.scale = sc
			mi.visible = true
		else:
			mi.visible = false
	_prev_proj_positions = next_proj_pos
	var salvos: Array = snapshot.get("salvos", [])
	var sdirs: Array = snapshot.get("salvo_dirs", [])
	var th_v: Variant = snapshot.get("threats")
	var th_arr: Array = th_v if th_v is Array else []
	var in_count: int = th_arr.size()
	# Detect intercepted / detonated incoming threats and trigger world-space 3D flak bursts
	var cur_threats: Dictionary = {}
	for th in th_arr:
		if th is Dictionary and th.get("position_m") is Array and (th.position_m as Array).size() == 3:
			var tp: Array = th.position_m
			var tg := Vector3(-float(tp[1]), float(tp[2]), -float(tp[0]))
			cur_threats[str(th.get("id", ""))] = tg
	var pose_pos: Vector3 = pose.position
	for old_id in _prev_threat_positions.keys():
		if not cur_threats.has(old_id):
			var old_g: Vector3 = _prev_threat_positions[old_id]
			var rel_off: Vector3 = old_g - pose_pos
			if rel_off.length() <= 1450.0:
				var is_hit: bool = rel_off.length() <= 85.0
				_spawn_world_burst(rel_off, Color("ff5c4a") if is_hit else Color("8de4dd"), 28.0 if is_hit else 18.0, 0.68 if is_hit else 0.48)
	_prev_threat_positions = cur_threats
	var next_salvo_pos: Array[Vector3] = []
	for i in range(_salvo_meshes.size()):
		var sm := _salvo_meshes[i]
		if i < salvos.size() and salvos[i] is Array and salvos[i].size() == 3:
			var sr: Array = salvos[i]
			var s_g := Vector3(-float(sr[1]), float(sr[2]), -float(sr[0]))
			var sdir_g := default_fwd
			if i < sdirs.size() and sdirs[i] is Array and (sdirs[i] as Array).size() == 3:
				var sd: Array = sdirs[i]
				var sv := Vector3(-float(sd[1]), float(sd[2]), -float(sd[0]))
				if sv.length_squared() > 0.001:
					sdir_g = sv.normalized()
			elif i < _prev_salvo_positions.size():
				var sdelta := s_g - _prev_salvo_positions[i]
				if sdelta.length_squared() > 0.05:
					sdir_g = sdelta.normalized()
			next_salvo_pos.push_back(s_g)
			var srel := s_g - pose_pos
			var sdist := srel.length()
			var sw_boost := clampf(1.0 + sdist / 1200.0, 1.0, 3.6)
			var s_up := Vector3.UP if absf(sdir_g.dot(Vector3.UP)) < 0.96 else Vector3.RIGHT
			sm.look_at_from_position(srel, srel + sdir_g, s_up)
			if i < in_count and _salvo_in_mat != null:
				sm.material_override = _salvo_in_mat
				sm.scale = Vector3(0.85 * sw_boost, 0.85 * sw_boost, clampf(8.5 + sdist * 0.007, 8.5, 28.0))
			elif _salvo_out_mat != null:
				sm.material_override = _salvo_out_mat
				sm.scale = Vector3(0.75 * sw_boost, 0.75 * sw_boost, clampf(7.5 + sdist * 0.006, 7.5, 24.0))
			sm.visible = true
		else:
			sm.visible = false
	_prev_salvo_positions = next_salvo_pos
	var cms: Array = snapshot.get("countermeasures", [])
	for i in range(_cm_meshes.size()):
		var cm_m := _cm_meshes[i]
		if i < cms.size() and cms[i] is Array and cms[i].size() == 3:
			var cr: Array = cms[i]
			var c_g := Vector3(-float(cr[1]), float(cr[2]), -float(cr[0]))
			cm_m.position = c_g - pose.position
			cm_m.visible = true
		else:
			cm_m.visible = false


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


func stop_all_audio() -> void:
	clear_transient_fx()
	if _drive_player != null and _drive_player.playing:
		_drive_player.stop()
	if _player != null and _player.playing:
		_player.stop()
	if sound_engine != null and sound_engine.has_method("stop_all_audio"):
		sound_engine.stop_all_audio()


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
		points.push_back(Vector3(radius * cos(azimuth), z, radius * sin(azimuth)) * 180_000.0)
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


func _unshaded_box(parent: Node3D, size: Vector3, pos: Vector3, color: Color, rot_euler: Vector3 = Vector3.ZERO) -> MeshInstance3D:
	var m := MeshInstance3D.new()
	var b := BoxMesh.new()
	b.size = size
	m.mesh = b
	m.position = pos
	m.rotation = rot_euler
	var mat := StandardMaterial3D.new()
	mat.albedo_color = color
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	m.material_override = mat
	parent.add_child(m)
	return m


func _set_annunciator(key: String, active: bool, active_col: Color) -> void:
	if not _annunciator_mats.has(key):
		return
	var amat: StandardMaterial3D = _annunciator_mats[key]
	if active:
		amat.albedo_color = active_col
		amat.emission_enabled = true
		amat.emission = active_col
		amat.emission_energy_multiplier = 2.4
	else:
		amat.albedo_color = Color("1f293c")
		amat.emission_enabled = false


func _mount_glb_into(parent: Node3D, res_path: String, fallback_nodes: Array = [],
		collect_meshes: bool = false, overlay_mat: StandardMaterial3D = null) -> Node3D:
	var inst := AssetLoader.load_glb_instance(res_path)
	if inst == null:
		return null
	for fb in fallback_nodes:
		if fb is Node3D:
			(fb as Node3D).visible = false
	parent.add_child(inst)
	if collect_meshes or overlay_mat != null:
		var stack: Array[Node] = [inst]
		while not stack.is_empty():
			var cur: Node = stack.pop_back()
			if cur is MeshInstance3D:
				var mi := cur as MeshInstance3D
				if collect_meshes:
					_hull_glb_meshes.push_back(mi)
				if overlay_mat != null:
					mi.material_overlay = overlay_mat
			for ch in cur.get_children():
				stack.push_back(ch)
	return inst


func _pbr_part(parent: Node3D, mesh: Mesh, pos: Vector3, rot: Vector3, color: Color,
		metallic: float = 0.55, roughness: float = 0.42, emission: Color = Color.BLACK,
		emission_energy: float = 0.0) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.mesh = mesh
	mi.position = pos
	mi.rotation = rot
	var mat := StandardMaterial3D.new()
	mat.albedo_color = color
	mat.metallic = metallic
	mat.roughness = roughness
	if emission_energy > 0.0:
		mat.emission_enabled = true
		mat.emission = emission
		mat.emission_energy_multiplier = emission_energy
	mi.material_override = mat
	parent.add_child(mi)
	return mi


func _make_pbr_box(parent: Node3D, size: Vector3, pos: Vector3, color: Color,
		rot: Vector3 = Vector3.ZERO, metallic: float = 0.55, roughness: float = 0.42,
		emission: Color = Color.BLACK, emission_energy: float = 0.0) -> MeshInstance3D:
	var b := BoxMesh.new()
	b.size = size
	return _pbr_part(parent, b, pos, rot, color, metallic, roughness, emission, emission_energy)


func _make_pbr_cyl(parent: Node3D, r_top: float, r_bot: float, height: float, pos: Vector3,
		color: Color, rot: Vector3 = Vector3.ZERO, metallic: float = 0.60, roughness: float = 0.38,
		segs: int = 16) -> MeshInstance3D:
	var c := CylinderMesh.new()
	c.top_radius = r_top
	c.bottom_radius = r_bot
	c.height = height
	c.radial_segments = segs
	return _pbr_part(parent, c, pos, rot, color, metallic, roughness)


func _make_cockpit_rig() -> void:
	# Sprint 81 (ADR-075): Dual-Layer Depth Architecture — Layer 2 foreground transparent SubViewport
	# renders 4 cm cockpit controls & 3-class bridges (near=0.04m, far=20.0m) composited cleanly over
	# Layer 1 Vulkan Reversed-Z 1:1 Exterior Space (near=1.0m, far=250,000m) with zero Z-fighting.
	_cockpit_layer = CanvasLayer.new()
	_cockpit_layer.name = "CockpitForegroundLayer"
	_cockpit_layer.layer = -1
	add_child(_cockpit_layer)

	_cockpit_vp_container = SubViewportContainer.new()
	_cockpit_vp_container.name = "CockpitSubViewportContainer"
	_cockpit_vp_container.stretch = true
	_cockpit_vp_container.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_cockpit_vp_container.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_cockpit_layer.add_child(_cockpit_vp_container)

	_cockpit_vp = SubViewport.new()
	_cockpit_vp.name = "CockpitForegroundViewport"
	_cockpit_vp.size = Vector2i(1280, 760)
	_cockpit_vp.own_world_3d = true
	_cockpit_vp.transparent_bg = true
	_cockpit_vp.positional_shadow_atlas_size = 0
	_cockpit_vp.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	_cockpit_vp_container.add_child(_cockpit_vp)

	_cockpit_env = WorldEnvironment.new()
	var c_env := Environment.new()
	c_env.background_mode = Environment.BG_CLEAR_COLOR
	c_env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	c_env.ambient_light_color = Color("5c7296")
	c_env.ambient_light_energy = 0.72
	c_env.tonemap_mode = Environment.TONE_MAPPER_ACES
	c_env.tonemap_exposure = 1.05
	c_env.glow_enabled = false
	c_env.glow_blend_mode = Environment.GLOW_BLEND_MODE_SOFTLIGHT
	c_env.glow_hdr_threshold = 1.24
	c_env.glow_intensity = 0.36
	c_env.glow_bloom = 0.12
	_cockpit_env.environment = c_env
	_cockpit_vp.add_child(_cockpit_env)

	_cockpit_sun_light = DirectionalLight3D.new()
	_cockpit_sun_light.light_color = Color("fff3df")
	_cockpit_sun_light.light_energy = 1.45
	_cockpit_sun_light.shadow_enabled = false
	_cockpit_sun_light.rotation_degrees = Vector3(-28.0, -42.0, 0.0)
	_cockpit_vp.add_child(_cockpit_sun_light)

	var c_rim := DirectionalLight3D.new()
	c_rim.light_color = Color("7aa8e8")
	c_rim.light_energy = 0.48
	c_rim.rotation_degrees = Vector3(24.0, 138.0, 0.0)
	_cockpit_vp.add_child(c_rim)

	_cockpit_camera = Camera3D.new()
	_cockpit_camera.name = "CockpitInteriorCamera"
	_cockpit_camera.fov = 67.0
	_cockpit_camera.near = ScaleRegistry.INTERIOR_CAMERA_NEAR_M
	_cockpit_camera.far = ScaleRegistry.INTERIOR_CAMERA_FAR_M
	_cockpit_vp.add_child(_cockpit_camera)
	_cockpit_camera.make_current()

	_cockpit_muzzle_light = OmniLight3D.new()
	_cockpit_muzzle_light.position = Vector3(0.0, 0.12, -1.6)
	_cockpit_muzzle_light.light_color = Color("b6f3ff")
	_cockpit_muzzle_light.omni_range = 6.0
	_cockpit_muzzle_light.light_energy = 0.0
	_cockpit_muzzle_light.visible = false
	_cockpit_camera.add_child(_cockpit_muzzle_light)

	_cockpit_rig = Node3D.new()
	_cockpit_vp.add_child(_cockpit_rig)
	var frame_col := Color("161e2e")
	var trim_col := Color("334461")

	if CockpitGlassShader != null:
		_mfd_glass_mat = ShaderMaterial.new()
		_mfd_glass_mat.shader = CockpitGlassShader
		_mfd_glass_mat.set_shader_parameter("center_alpha", 0.028)
		_mfd_glass_mat.set_shader_parameter("edge_alpha", 0.14)
		_mfd_glass_mat.set_shader_parameter("fresnel_power", 3.0)

		_canopy_glass_mat = ShaderMaterial.new()
		_canopy_glass_mat.shader = CockpitGlassShader
		_canopy_glass_mat.set_shader_parameter("center_alpha", 0.0)
		_canopy_glass_mat.set_shader_parameter("edge_alpha", 0.13)
		_canopy_glass_mat.set_shader_parameter("fresnel_power", 4.6)

	_bridge_corvette = AssetLoader.load_glb_instance("res://assets/models/bridge_corvette.glb", true)
	if _bridge_corvette != null:
		_cockpit_rig.add_child(_bridge_corvette)
	_bridge_tug = AssetLoader.load_glb_instance("res://assets/models/bridge_tug.glb", true)
	if _bridge_tug != null:
		_bridge_tug.visible = false
		_cockpit_rig.add_child(_bridge_tug)
	_bridge_courier = AssetLoader.load_glb_instance("res://assets/models/bridge_courier.glb", true)
	if _bridge_courier != null:
		_bridge_courier.visible = false
		_cockpit_rig.add_child(_bridge_courier)

	_bridge_key_light = OmniLight3D.new()
	_bridge_key_light.position = Vector3(0.0, 0.42, -0.35)
	_bridge_key_light.light_color = Color("a7c6ee")
	_bridge_key_light.light_energy = 1.45
	_bridge_key_light.omni_range = 3.8
	_cockpit_rig.add_child(_bridge_key_light)

	_bridge_alert_light = OmniLight3D.new()
	_bridge_alert_light.position = Vector3(0.0, 0.56, -0.70)
	_bridge_alert_light.light_color = Color("ff2e24")
	_bridge_alert_light.light_energy = 0.0
	_bridge_alert_light.omni_range = 4.2
	_bridge_alert_light.visible = false
	_cockpit_rig.add_child(_bridge_alert_light)

	_bridge_console_light = OmniLight3D.new()
	_bridge_console_light.position = Vector3(0.0, -0.30, -0.60)
	_bridge_console_light.light_color = Color("62d2e8")
	_bridge_console_light.light_energy = 0.85
	_bridge_console_light.omni_range = 2.6
	_cockpit_rig.add_child(_bridge_console_light)

	_bridge_vac_strobe_light = OmniLight3D.new()
	_bridge_vac_strobe_light.position = Vector3(-0.42, 0.48, -0.68)
	_bridge_vac_strobe_light.light_color = Color("ff9e3b")
	_bridge_vac_strobe_light.light_energy = 0.0
	_bridge_vac_strobe_light.omni_range = 3.6
	_bridge_vac_strobe_light.visible = false
	_cockpit_rig.add_child(_bridge_vac_strobe_light)

	if _bridge_corvette == null:
		# Fallback pillars & cowl only when GLB bridge assets are absent
		_make_pbr_box(_cockpit_rig, Vector3(0.025, 0.90, 0.03), Vector3(-1.12, 0.16, -1.05), frame_col, Vector3(0.0, 0.0, -0.10))
		_make_pbr_box(_cockpit_rig, Vector3(0.025, 0.90, 0.03), Vector3(1.12, 0.16, -1.05), frame_col, Vector3(0.0, 0.0, 0.10))
		_make_pbr_box(_cockpit_rig, Vector3(2.28, 0.025, 0.04), Vector3(0.0, 0.66, -1.05), frame_col)
		_make_pbr_box(_cockpit_rig, Vector3(2.04, 0.04, 0.07), Vector3(0.0, -0.35, -1.02), trim_col)
		_make_pbr_box(_cockpit_rig, Vector3(1.92, 0.15, 0.56), Vector3(0.0, -0.54, -0.78), Color("111928"), Vector3(0.32, 0.0, 0.0))

	# Subtle outer canopy perimeter anti-glare glass wings (clear of central HUD sightline |X| < 0.72)
	if _canopy_glass_mat != null:
		var side_glass := QuadMesh.new()
		side_glass.size = Vector2(0.38, 0.96)
		for side_x in [-1.0, 1.0]:
			var gm := MeshInstance3D.new()
			gm.mesh = side_glass
			gm.position = Vector3(side_x * 0.94, 0.16, -1.00)
			gm.rotation = Vector3(0.0, -side_x * 0.24, side_x * 0.12)
			gm.material_override = _canopy_glass_mat
			_cockpit_rig.add_child(gm)
			_canopy_glass_nodes.append(gm)

	bridge_rig = BridgeRigFactory.new()
	_cockpit_rig.add_child(bridge_rig)

	# Recessed metallic overhead annunciator strip housing + 4 physical backlit warning LEDs
	_make_pbr_box(_cockpit_rig, Vector3(1.00, 0.042, 0.048), Vector3(0.0, 0.575, -1.015), Color("161e2c"), Vector3.ZERO, 0.72, 0.34)
	var ann_defs := [
		["THERM", -0.36], ["BREACH", -0.12], ["G-LOC", 0.12], ["RED", 0.36],
	]
	for ad in ann_defs:
		var ax := float(ad[1])
		_make_pbr_box(_cockpit_rig, Vector3(0.128, 0.028, 0.020), Vector3(ax, 0.57, -1.005), Color("0d131e"), Vector3.ZERO, 0.65, 0.40)
		var bar := _unshaded_box(_cockpit_rig, Vector3(0.11, 0.018, 0.024), Vector3(ax, 0.57, -0.996), Color("1f293c"))
		_annunciator_mats[str(ad[0])] = bar.material_override as StandardMaterial3D

	# 3 SubViewport physical monitor panels mounted inside chamfered PBR curved-glass bezels
	_shipos_screen_panel = ShipOSPanel.new()
	var sp_res := _mount_viewport_screen(_cockpit_rig, _shipos_screen_panel, Vector2i(560, 300),
		Vector2(0.38, 0.21), Vector3(-0.48, -0.43, -0.78), Vector3(-0.55, 0.24, 0.0))
	_engineering_screen_setup(_cockpit_rig)
	_ops_screen_setup(_cockpit_rig)
	var _unused_sp := sp_res

	# Sculpted Left Angled VKB Omni-Throttle Rig (gimbal base, dust boot, 42-deg neck, contoured grip, glowing power bar)
	var base_dark := Color("141a24")
	var gunmetal := Color("2e3a4e")
	var grip_poly := Color("1a2230")
	var brass_acc := Color("b88b4a")
	var cyan_led := Color("6ef0ff")

	_make_pbr_box(_cockpit_rig, Vector3(0.12, 0.024, 0.13), Vector3(-0.24, -0.475, -0.52), base_dark, Vector3.ZERO, 0.72, 0.36)
	_make_pbr_box(_cockpit_rig, Vector3(0.12, 0.024, 0.13), Vector3(0.24, -0.475, -0.52), base_dark, Vector3.ZERO, 0.72, 0.36)
	for sx in [-0.24, 0.24]:
		for bi in range(4):
			var br := 0.036 - float(bi) * 0.0045
			_make_pbr_cyl(_cockpit_rig, br * 0.88, br, 0.011, Vector3(sx, -0.456 + float(bi) * 0.010, -0.52), base_dark, Vector3.ZERO, 0.14, 0.80, 16)

	_throttle_lever = Node3D.new()
	_throttle_lever.position = Vector3(-0.24, -0.418, -0.52)
	_cockpit_rig.add_child(_throttle_lever)
	# Angled 42-deg Omni-Throttle shaft & gimbal knuckle pivoting cleanly above stationary dust boot
	_make_pbr_cyl(_throttle_lever, 0.012, 0.014, 0.044, Vector3(0.0, 0.018, 0.0), gunmetal, Vector3.ZERO, 0.82, 0.28, 16)
	_make_pbr_cyl(_throttle_lever, 0.014, 0.014, 0.064, Vector3(0.022, 0.056, 0.0), gunmetal, Vector3(0.0, 0.0, -0.72), 0.76, 0.32, 16)
	# Contoured angled ergonomic grip + palm shelf + rotary thumb wheel
	var tgrip := CapsuleMesh.new()
	tgrip.radius = 0.021
	tgrip.height = 0.115
	_pbr_part(_throttle_lever, tgrip, Vector3(0.044, 0.084, 0.0), Vector3(0.12, 0.0, -0.68), grip_poly, 0.22, 0.74)
	_make_pbr_box(_throttle_lever, Vector3(0.055, 0.012, 0.036), Vector3(0.016, 0.060, 0.006), gunmetal, Vector3(0.0, 0.0, -0.68), 0.65, 0.42)
	_make_pbr_cyl(_throttle_lever, 0.013, 0.013, 0.014, Vector3(0.068, 0.108, 0.012), brass_acc, Vector3(PI / 2.0, 0.0, 0.0), 0.85, 0.28, 16)
	# Illuminated throttle authority bar (preserves _throttle_bar_mat live telemetry drive)
	var tbar := _make_pbr_box(_throttle_lever, Vector3(0.062, 0.014, 0.018), Vector3(0.046, 0.104, -0.020), Color("243146"), Vector3(0.0, 0.0, -0.68), 0.30, 0.32)
	_throttle_bar_mat = tbar.material_override as StandardMaterial3D
	_make_pbr_box(_throttle_lever, Vector3(0.016, 0.010, 0.016), Vector3(0.064, 0.118, 0.0), cyan_led, Vector3(0.0, 0.0, -0.68), 0.2, 0.3, cyan_led, 1.4)
	_make_pbr_cyl(_throttle_lever, 0.008, 0.008, 0.012, Vector3(0.038, 0.112, 0.014), Color("ffb275"), Vector3(0.2, 0.0, -0.68), 0.6, 0.35, 12)

	# Sculpted Right VKB Gladiator Flight Stick pivoting cleanly above stationary dust boot
	_stick_yoke = Node3D.new()
	_stick_yoke.position = Vector3(0.24, -0.418, -0.52)
	_cockpit_rig.add_child(_stick_yoke)
	_make_pbr_cyl(_stick_yoke, 0.011, 0.013, 0.046, Vector3(0.0, 0.018, 0.0), gunmetal, Vector3.ZERO, 0.82, 0.28, 16)
	var sgrip := CapsuleMesh.new()
	sgrip.radius = 0.020
	sgrip.height = 0.118
	_pbr_part(_stick_yoke, sgrip, Vector3(0.0, 0.080, 0.005), Vector3(0.14, 0.0, 0.0), grip_poly, 0.22, 0.74)
	# Ergonomic palm shelf + forward dual-stage metallic trigger + red weapon pickle + cyan POV castle hat
	_make_pbr_box(_stick_yoke, Vector3(0.048, 0.012, 0.034), Vector3(0.014, 0.044, 0.014), gunmetal, Vector3(0.14, 0.0, 0.0), 0.65, 0.42)
	_make_pbr_box(_stick_yoke, Vector3(0.010, 0.028, 0.018), Vector3(0.0, 0.096, -0.022), Color("8898b2"), Vector3(-0.35, 0.0, 0.0), 0.88, 0.24)
	_make_pbr_cyl(_stick_yoke, 0.007, 0.007, 0.010, Vector3(-0.014, 0.124, 0.004), Color("ff4438"), Vector3(0.3, 0.0, 0.0), 0.35, 0.35, 12)
	var hat_cap := _make_pbr_box(_stick_yoke, Vector3(0.020, 0.012, 0.020), Vector3(0.006, 0.136, 0.012), Color("28344a"), Vector3(0.15, 0.0, 0.0), 0.60, 0.35)
	var hat_ring := _make_pbr_box(_stick_yoke, Vector3(0.024, 0.004, 0.024), Vector3(0.006, 0.130, 0.012), cyan_led, Vector3(0.15, 0.0, 0.0), 0.2, 0.3, cyan_led, 1.5)
	_make_pbr_cyl(_stick_yoke, 0.006, 0.006, 0.012, Vector3(0.014, 0.118, 0.012), brass_acc, Vector3(0.1, 0.0, -0.4), 0.82, 0.30, 12)
	var _unused_hat := [hat_cap, hat_ring]


func _engineering_screen_setup(parent: Node3D) -> void:
	_eng_screen_panel = EngineeringPanel.new()
	_eng_screen_mat = _mount_viewport_screen(parent, _eng_screen_panel, Vector2i(700, 424),
		Vector2(0.36, 0.22), Vector3(0.0, -0.46, -0.82), Vector3(-0.58, 0.0, 0.0))


func _ops_screen_setup(parent: Node3D) -> void:
	_ops_screen_panel = OpsPanel.new()
	_ops_screen_mat = _mount_viewport_screen(parent, _ops_screen_panel, Vector2i(720, 424),
		Vector2(0.38, 0.24), Vector3(0.48, -0.43, -0.78), Vector3(-0.55, -0.24, 0.0))
	_tactical_screen_panel = TacticalPanel.new()
	_tactical_screen_panel.monitor_only = true
	_ops_screen_panel.get_parent().add_child(_tactical_screen_panel)
	_tactical_screen_panel.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)


func _mount_viewport_screen(parent: Node3D, panel: Control, px_size: Vector2i, quad_size: Vector2,
		pos: Vector3, rot: Vector3) -> StandardMaterial3D:
	var vp := SubViewport.new()
	vp.size = px_size
	vp.render_target_update_mode = SubViewport.UPDATE_ONCE
	_monitor_viewports.append(vp)
	vp.add_child(panel)
	panel.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	parent.add_child(vp)
	panel.visible = true
	panel.set_deferred("visible", true)

	# Ruggedized anodized PBR MFD chassis with chamfered bezel rails, softkey pips & anti-glare cover glass
	var bezel := _make_pbr_box(parent, Vector3(quad_size.x + 0.028, quad_size.y + 0.028, 0.022), pos, Color("172133"), rot, 0.72, 0.34)
	var rail_col := Color("2d3c56")
	var bw := quad_size.x + 0.030
	var bh := quad_size.y + 0.030
	_make_pbr_box(bezel, Vector3(bw, 0.011, 0.014), Vector3(0.0, bh * 0.5 - 0.003, 0.012), rail_col, Vector3(0.24, 0.0, 0.0), 0.78, 0.30)
	_make_pbr_box(bezel, Vector3(bw, 0.013, 0.014), Vector3(0.0, -bh * 0.5 + 0.003, 0.012), rail_col, Vector3(-0.24, 0.0, 0.0), 0.78, 0.30)
	_make_pbr_box(bezel, Vector3(0.011, bh, 0.014), Vector3(-bw * 0.5 + 0.003, 0.0, 0.012), rail_col, Vector3(0.0, -0.24, 0.0), 0.78, 0.30)
	_make_pbr_box(bezel, Vector3(0.011, bh, 0.014), Vector3(bw * 0.5 - 0.003, 0.0, 0.012), rail_col, Vector3(0.0, 0.24, 0.0), 0.78, 0.30)
	for ki in range(3):
		var kx := (float(ki) - 1.0) * (quad_size.x * 0.26)
		_make_pbr_box(bezel, Vector3(0.024, 0.005, 0.006), Vector3(kx, -bh * 0.5 + 0.004, 0.019),
			Color("5fd4e8"), Vector3.ZERO, 0.2, 0.3, Color("5fd4e8"), 1.2)

	var quad := QuadMesh.new()
	quad.size = quad_size
	var screen := MeshInstance3D.new()
	screen.mesh = quad
	screen.position = Vector3(0.0, 0.0, 0.0125)
	var smat := StandardMaterial3D.new()
	smat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	smat.albedo_texture = vp.get_texture()
	screen.material_override = smat
	bezel.add_child(screen)

	if _mfd_glass_mat != null:
		var gquad := QuadMesh.new()
		gquad.size = quad_size + Vector2(0.006, 0.006)
		var glass := MeshInstance3D.new()
		glass.mesh = gquad
		glass.position = Vector3(0.0, 0.0, 0.0165)
		glass.material_override = _mfd_glass_mat
		bezel.add_child(glass)
	return smat


func _make_gravity_and_tether() -> void:
	var sun_dir := (_sun_light.basis.z).normalized() if _sun_light != null else Vector3(0.58, 0.46, 0.67)
	var body_mesh := SphereMesh.new()
	body_mesh.radius = 1.0
	body_mesh.height = 2.0
	body_mesh.radial_segments = 96
	body_mesh.rings = 48
	var body_mat: Material
	if PlanetoidShader != null:
		_planetoid_shader_mat = ShaderMaterial.new()
		_planetoid_shader_mat.shader = PlanetoidShader
		_planetoid_shader_mat.set_shader_parameter("sun_dir", sun_dir)
		body_mat = _planetoid_shader_mat
	else:
		var std_body_mat := StandardMaterial3D.new()
		std_body_mat.albedo_color = Color("6b6257")
		std_body_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		body_mat = std_body_mat

	var ring_mesh := TorusMesh.new()
	ring_mesh.inner_radius = 0.72
	ring_mesh.outer_radius = 1.02
	ring_mesh.rings = 96
	ring_mesh.ring_segments = 8
	var ring_mat: Material
	if PlanetoidRingShader != null:
		_ring_shader_mat = ShaderMaterial.new()
		_ring_shader_mat.shader = PlanetoidRingShader
		_ring_shader_mat.set_shader_parameter("sun_dir", sun_dir)
		ring_mat = _ring_shader_mat
	else:
		var fallback_rm := StandardMaterial3D.new()
		fallback_rm.albedo_color = Color(0.55, 0.88, 0.86, 0.45)
		fallback_rm.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		fallback_rm.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		ring_mat = fallback_rm

	for _i in range(6):
		var groot := Node3D.new()
		groot.visible = false
		add_child(groot)
		var binst := MeshInstance3D.new()
		binst.mesh = body_mesh
		binst.material_override = body_mat
		groot.add_child(binst)
		var rinst := MeshInstance3D.new()
		rinst.mesh = ring_mesh
		rinst.material_override = ring_mat
		groot.add_child(rinst)
		_gravity_nodes.push_back({"root": groot, "body": binst, "ring": rinst})

	# Procedural Belt debris ring across 8 high-poly sculpted cratered asteroid variants
	var asteroid_meshes: Array[Mesh] = []
	for ai in range(1, 9):
		var am := AssetLoader.extract_mesh("res://assets/models/asteroid_%02d.glb" % ai, "_LOD1")
		if am != null:
			asteroid_meshes.push_back(am)
	if asteroid_meshes.is_empty():
		var fb_rock := BoxMesh.new()
		fb_rock.size = Vector3(0.018, 0.012, 0.015)
		asteroid_meshes.push_back(fb_rock)
	var rock_rng := RandomNumberGenerator.new()
	rock_rng.seed = 2901
	var primary_mm := MultiMesh.new()
	primary_mm.transform_format = MultiMesh.TRANSFORM_3D
	primary_mm.mesh = asteroid_meshes[0]
	primary_mm.instance_count = 240
	for k in range(240):
		var ang := (float(k) / 240.0) * TAU + rock_rng.randf_range(-0.04, 0.04)
		var rad := rock_rng.randf_range(0.78, 1.38)
		var y_off := rock_rng.randf_range(-0.055, 0.055)
		var basis := Basis.from_euler(Vector3(rock_rng.randf_range(0, TAU), rock_rng.randf_range(0, TAU), rock_rng.randf_range(0, TAU)))
		basis = basis.scaled(Vector3.ONE * rock_rng.randf_range(0.008, 0.024))
		primary_mm.set_instance_transform(k, Transform3D(basis, Vector3(cos(ang) * rad, y_off, sin(ang) * rad)))
	_belt_multimesh = MultiMeshInstance3D.new()
	_belt_multimesh.multimesh = primary_mm
	_belt_multimesh.visible = false
	add_child(_belt_multimesh)
	for vi in range(1, asteroid_meshes.size()):
		var mm := MultiMesh.new()
		mm.transform_format = MultiMesh.TRANSFORM_3D
		mm.mesh = asteroid_meshes[vi]
		mm.instance_count = 40
		for k in range(40):
			var ang := (float(vi * 40 + k) / 280.0) * TAU + rock_rng.randf_range(-0.06, 0.06)
			var rad := rock_rng.randf_range(0.80, 1.36)
			var y_off := rock_rng.randf_range(-0.050, 0.050)
			var basis := Basis.from_euler(Vector3(rock_rng.randf_range(0, TAU), rock_rng.randf_range(0, TAU), rock_rng.randf_range(0, TAU)))
			basis = basis.scaled(Vector3.ONE * rock_rng.randf_range(0.010, 0.030))
			mm.set_instance_transform(k, Transform3D(basis, Vector3(cos(ang) * rad, y_off, sin(ang) * rad)))
		var mmi := MultiMeshInstance3D.new()
		mmi.multimesh = mm
		_belt_multimesh.add_child(mmi)

	var cyl := CylinderMesh.new()
	cyl.top_radius = 0.08
	cyl.bottom_radius = 0.08
	cyl.height = 1.0
	_tether_mat = StandardMaterial3D.new()
	_tether_mat.albedo_color = Color("8de4dd")
	_tether_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_tether_beam = MeshInstance3D.new()
	_tether_beam.mesh = cyl
	_tether_beam.material_override = _tether_mat
	_tether_beam.visible = false
	add_child(_tether_beam)


func _make_ship_and_contact() -> void:
	_ship_rig = Node3D.new()
	_ship_rig.visible = false
	add_child(_ship_rig)
	_hull_dmg_mat = StandardMaterial3D.new()
	_hull_dmg_mat.albedo_color = Color("7e8ca8")
	_hull_dmg_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_hull_scorch_mat = StandardMaterial3D.new()
	_hull_scorch_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_hull_scorch_mat.albedo_color = Color(0.24, 0.09, 0.06, 0.0)
	_hull_scorch_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED

	_hull_fallback_core = Node3D.new()
	_ship_rig.add_child(_hull_fallback_core)
	var core_box := BoxMesh.new()
	core_box.size = Vector3(1.1, 0.9, 3.2)
	var core_mi := MeshInstance3D.new()
	core_mi.mesh = core_box
	core_mi.material_override = _hull_dmg_mat
	_hull_fallback_core.add_child(core_mi)
	_unshaded_box(_hull_fallback_core, Vector3(0.9, 0.85, 0.65), Vector3(0.0, 0.0, 1.85), Color("333b53"))

	_hull_courier = Node3D.new()
	_ship_rig.add_child(_hull_courier)
	var courier_fb := [
		_unshaded_box(_hull_courier, Vector3(0.7, 0.55, 1.1), Vector3(0.0, 0.0, -2.05), Color("b3a1de")),
		_unshaded_box(_hull_courier, Vector3(0.12, 0.12, 2.2), Vector3(0.0, 0.36, -1.45), Color("8de4dd")),
	]
	var courier_glb := _mount_glb_into(_hull_courier, "res://assets/models/lab_courier.glb", courier_fb, true, _hull_scorch_mat)
	if courier_glb != null:
		var f_c := AssetLoader.fit_node_to_length_m(courier_glb, float(ScaleRegistry.hull_spec("lab_courier").length_m), "z")
		_hull_prow_top_y["lab_courier"] = AssetLoader.measure_node_aabb(courier_glb).end.y * f_c
		_hull_fallback_core.visible = false

	_hull_corvette = Node3D.new()
	_hull_corvette.visible = false
	_ship_rig.add_child(_hull_corvette)
	var corvette_fb := [
		_unshaded_box(_hull_corvette, Vector3(0.85, 0.65, 1.4), Vector3(0.0, 0.0, -2.2), Color("fd826b")),
		_unshaded_box(_hull_corvette, Vector3(0.16, 0.16, 2.9), Vector3(0.0, 0.42, -1.85), Color("8de4dd")),
		_unshaded_box(_hull_corvette, Vector3(1.85, 0.18, 1.1), Vector3(0.0, -0.1, 0.9), Color("334461")),
	]
	var corvette_glb := _mount_glb_into(_hull_corvette, "res://assets/models/corvette_escort.glb", corvette_fb, true, _hull_scorch_mat)
	if corvette_glb != null:
		var f_v := AssetLoader.fit_node_to_length_m(corvette_glb, float(ScaleRegistry.hull_spec("corvette_escort").length_m), "z")
		_hull_prow_top_y["corvette_escort"] = AssetLoader.measure_node_aabb(corvette_glb).end.y * f_v

	_hull_tug = Node3D.new()
	_hull_tug.visible = false
	_ship_rig.add_child(_hull_tug)
	var tug_fb := [
		_unshaded_box(_hull_tug, Vector3(2.5, 0.7, 1.6), Vector3(0.0, 0.0, -1.6), Color("ffb275")),
		_unshaded_box(_hull_tug, Vector3(0.35, 0.35, 2.8), Vector3(-1.1, 0.0, -0.6), Color("7e8ca8")),
		_unshaded_box(_hull_tug, Vector3(0.35, 0.35, 2.8), Vector3(1.1, 0.0, -0.6), Color("7e8ca8")),
	]
	var tug_glb := _mount_glb_into(_hull_tug, "res://assets/models/heavy_tug.glb", tug_fb, true, _hull_scorch_mat)
	if tug_glb != null:
		var f_t := AssetLoader.fit_node_to_length_m(tug_glb, float(ScaleRegistry.hull_spec("heavy_tug").length_m), "z")
		_hull_prow_top_y["heavy_tug"] = AssetLoader.measure_node_aabb(tug_glb).end.y * f_t

	_hull_kestrel = Node3D.new()
	_hull_kestrel.visible = false
	_ship_rig.add_child(_hull_kestrel)
	var kestrel_fb := [
		_unshaded_box(_hull_kestrel, Vector3(0.55, 0.42, 1.35), Vector3(0.0, 0.0, -2.15), Color("8de4dd")),
		_unshaded_box(_hull_kestrel, Vector3(1.65, 0.10, 1.25), Vector3(0.0, 0.0, -0.45), Color("b3a1de")),
		_unshaded_box(_hull_kestrel, Vector3(0.10, 0.45, 0.65), Vector3(0.0, 0.55, -0.95), Color("7ce8ff")),
	]
	var kestrel_glb := _mount_glb_into(_hull_kestrel, "res://assets/models/kestrel_recon.glb", kestrel_fb, true, _hull_scorch_mat)
	if kestrel_glb != null:
		var f_k := AssetLoader.fit_node_to_length_m(kestrel_glb, float(ScaleRegistry.hull_spec("kestrel_recon").length_m), "z")
		_hull_prow_top_y["kestrel_recon"] = AssetLoader.measure_node_aabb(kestrel_glb).end.y * f_k

	_hull_morrigan = Node3D.new()
	_hull_morrigan.visible = false
	_ship_rig.add_child(_hull_morrigan)
	var morrigan_fb := [
		_unshaded_box(_hull_morrigan, Vector3(0.68, 0.48, 1.45), Vector3(0.0, 0.0, -2.15), Color("62f5a8")),
		_unshaded_box(_hull_morrigan, Vector3(2.15, 0.14, 0.85), Vector3(0.0, -0.05, 0.65), Color("334461")),
		_unshaded_box(_hull_morrigan, Vector3(0.14, 0.14, 2.4), Vector3(0.0, 0.38, -1.65), Color("ffb275")),
	]
	var morrigan_glb := _mount_glb_into(_hull_morrigan, "res://assets/models/morrigan_patrol.glb", morrigan_fb, true, _hull_scorch_mat)
	if morrigan_glb != null:
		var f_m := AssetLoader.fit_node_to_length_m(morrigan_glb, float(ScaleRegistry.hull_spec("morrigan_patrol").length_m), "z")
		_hull_prow_top_y["morrigan_patrol"] = AssetLoader.measure_node_aabb(morrigan_glb).end.y * f_m

	_hull_bastion = Node3D.new()
	_hull_bastion.visible = false
	_ship_rig.add_child(_hull_bastion)
	var bastion_fb := [
		_unshaded_box(_hull_bastion, Vector3(1.55, 1.15, 1.85), Vector3(0.0, 0.0, -2.35), Color("fd826b")),
		_unshaded_box(_hull_bastion, Vector3(0.20, 0.20, 3.4), Vector3(-0.34, 0.48, -1.95), Color("8de4dd")),
		_unshaded_box(_hull_bastion, Vector3(0.20, 0.20, 3.4), Vector3(0.34, 0.48, -1.95), Color("8de4dd")),
		_unshaded_box(_hull_bastion, Vector3(2.85, 0.35, 2.2), Vector3(0.0, 0.0, 0.35), Color("334461")),
	]
	var bastion_glb := _mount_glb_into(_hull_bastion, "res://assets/models/bastion_gunship.glb", bastion_fb, true, _hull_scorch_mat)
	if bastion_glb != null:
		var f_b := AssetLoader.fit_node_to_length_m(bastion_glb, float(ScaleRegistry.hull_spec("bastion_gunship").length_m), "z")
		_hull_prow_top_y["bastion_gunship"] = AssetLoader.measure_node_aabb(bastion_glb).end.y * f_b

	_hull_custom = Node3D.new()
	_hull_custom.visible = false
	_ship_rig.add_child(_hull_custom)

	# 4 articulated PDC rotary turrets driven by snapshot.pdc_turrets
	for _i in range(4):
		var troot := Node3D.new()
		troot.visible = false
		_ship_rig.add_child(troot)
		_unshaded_box(troot, Vector3(0.22, 0.16, 0.24), Vector3.ZERO, Color("202b40"))
		_unshaded_box(troot, Vector3(0.07, 0.07, 0.46), Vector3(0.0, 0.04, -0.30), Color("8de4dd"))
		var muz := _unshaded_box(troot, Vector3(0.14, 0.14, 0.24), Vector3(0.0, 0.04, -0.58), Color("fff1b9"))
		muz.visible = false
		_pdc_turret_nodes.push_back({"root": troot, "muzzle": muz})

	var rmesh := BoxMesh.new()
	rmesh.size = Vector3(0.76, 0.024, 1.18)
	_rad_mat = StandardMaterial3D.new()
	_rad_mat.albedo_color = Color("222d3e")
	_rad_mat.metallic = 0.68
	_rad_mat.roughness = 0.36
	_rad_port = MeshInstance3D.new()
	_rad_port.mesh = rmesh
	_rad_port.material_override = _rad_mat
	_rad_port.position = Vector3(-1.45, 0.0, 0.5)
	_ship_rig.add_child(_rad_port)

	_rad_stbd = MeshInstance3D.new()
	_rad_stbd.mesh = rmesh
	_rad_stbd.material_override = _rad_mat
	_rad_stbd.position = Vector3(1.45, 0.0, 0.5)
	_ship_rig.add_child(_rad_stbd)

	var pcone := CylinderMesh.new()
	pcone.top_radius = 0.48
	pcone.bottom_radius = 0.03
	pcone.height = 2.2
	pcone.radial_segments = 32
	pcone.rings = 8
	pcone.cap_top = false
	pcone.cap_bottom = false
	_plume_mat = StandardMaterial3D.new()
	_plume_mat.albedo_color = Color("ffb275")
	_plume_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_drive_plume = MeshInstance3D.new()
	_drive_plume.mesh = pcone
	_drive_plume.rotation.x = PI / 2.0
	if PlumeShader != null:
		_plume_shader_mat = ShaderMaterial.new()
		_plume_shader_mat.shader = PlumeShader
		_plume_shader_mat.set_shader_parameter("shell_layer", 0.0)
		_drive_plume.material_override = _plume_shader_mat
		var inner_cone := CylinderMesh.new()
		inner_cone.top_radius = 0.22
		inner_cone.bottom_radius = 0.01
		inner_cone.height = 1.95
		inner_cone.radial_segments = 24
		inner_cone.rings = 6
		inner_cone.cap_top = false
		inner_cone.cap_bottom = false
		_plume_inner_shader_mat = ShaderMaterial.new()
		_plume_inner_shader_mat.shader = PlumeShader
		_plume_inner_shader_mat.set_shader_parameter("shell_layer", 1.0)
		var inner_mi := MeshInstance3D.new()
		inner_mi.mesh = inner_cone
		inner_mi.material_override = _plume_inner_shader_mat
		_drive_plume.add_child(inner_mi)
	else:
		_drive_plume.material_override = _plume_mat
	_drive_plume.visible = false
	_ship_rig.add_child(_drive_plume)

	_plume_light = OmniLight3D.new()
	_plume_light.position = Vector3(0.0, 0.0, 2.8)
	_plume_light.omni_range = 18.0
	_plume_light.light_color = Color("8fd8ff")
	_plume_light.light_energy = 0.0
	_plume_light.visible = false
	_ship_rig.add_child(_plume_light)

	var rcs_mat := StandardMaterial3D.new()
	rcs_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	rcs_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	rcs_mat.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
	rcs_mat.albedo_color = Color(0.62, 0.94, 1.0, 0.72)
	var rcs_cone := CylinderMesh.new()
	rcs_cone.top_radius = 0.02
	rcs_cone.bottom_radius = 0.14
	rcs_cone.height = 0.78
	rcs_cone.radial_segments = 14
	var rcs_defs := {
		"fore": [Vector3(0.0, 0.0, -2.65), Vector3(-PI / 2.0, 0.0, 0.0)],
		"aft": [Vector3(0.0, 0.3, 2.2), Vector3(PI / 2.0, 0.0, 0.0)],
		"port": [Vector3(-1.05, 0.0, -1.2), Vector3(0.0, 0.0, PI / 2.0)],
		"stbd": [Vector3(1.05, 0.0, -1.2), Vector3(0.0, 0.0, -PI / 2.0)],
		"dorsal": [Vector3(0.0, 0.85, -1.2), Vector3(0.0, 0.0, 0.0)],
		"ventral": [Vector3(0.0, -0.85, -1.2), Vector3(PI, 0.0, 0.0)],
	}
	for rk in rcs_defs:
		var rmi := MeshInstance3D.new()
		rmi.mesh = rcs_cone
		rmi.material_override = rcs_mat
		rmi.position = rcs_defs[rk][0]
		rmi.rotation = rcs_defs[rk][1]
		rmi.visible = false
		_ship_rig.add_child(rmi)
		_rcs_jets[rk] = rmi

	var fx_mesh := CylinderMesh.new()
	fx_mesh.top_radius = 0.09
	fx_mesh.bottom_radius = 0.34
	fx_mesh.height = 1.0
	_fx_mat = StandardMaterial3D.new()
	_fx_mat.albedo_color = Color(0.84, 1.25, 1.45, 0.92)
	_fx_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_fx_mat.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
	_fx_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_fx_beam = MeshInstance3D.new()
	_fx_beam.mesh = fx_mesh
	_fx_beam.rotation.x = -PI / 2.0
	_fx_beam.position = Vector3(0.0, -0.32, -60.0)
	_fx_beam.material_override = _fx_mat
	_fx_beam.visible = false
	add_child(_fx_beam)

	_muzzle_flash_light = OmniLight3D.new()
	_muzzle_flash_light.position = Vector3(0.0, -0.32, -24.0)
	_muzzle_flash_light.light_color = Color("b6f3ff")
	_muzzle_flash_light.omni_range = 52.0
	_muzzle_flash_light.light_energy = 0.0
	_muzzle_flash_light.visible = false
	add_child(_muzzle_flash_light)

	_kill_flash_light = OmniLight3D.new()
	_kill_flash_light.light_color = Color("ff9e4a")
	_kill_flash_light.omni_range = 240.0
	_kill_flash_light.light_energy = 0.0
	_kill_flash_light.visible = false
	add_child(_kill_flash_light)

	var sw_torus := TorusMesh.new()
	sw_torus.inner_radius = 0.87
	sw_torus.outer_radius = 1.0
	sw_torus.rings = 64
	sw_torus.ring_segments = 12
	_shockwave_mat = StandardMaterial3D.new()
	_shockwave_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_shockwave_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	_shockwave_mat.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
	_shockwave_mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	_shockwave_mat.albedo_color = Color(1.0, 0.72, 0.35, 0.0)
	_shockwave_ring = MeshInstance3D.new()
	_shockwave_ring.mesh = sw_torus
	_shockwave_ring.material_override = _shockwave_mat
	_shockwave_ring.visible = false
	add_child(_shockwave_ring)

	var deb_box := BoxMesh.new()
	deb_box.size = Vector3(1.5, 0.65, 2.4)
	var deb_mat := StandardMaterial3D.new()
	deb_mat.albedo_color = Color("523a32")
	deb_mat.metallic = 0.65
	deb_mat.roughness = 0.42
	deb_mat.emission_enabled = true
	deb_mat.emission = Color("ff8038")
	deb_mat.emission_energy_multiplier = 2.65
	deb_box.material = deb_mat
	var deb_mm := MultiMesh.new()
	deb_mm.transform_format = MultiMesh.TRANSFORM_3D
	deb_mm.mesh = deb_box
	deb_mm.instance_count = 32
	_debris_multimesh = MultiMeshInstance3D.new()
	_debris_multimesh.multimesh = deb_mm
	_debris_multimesh.visible = false
	add_child(_debris_multimesh)

	var target := BoxMesh.new()
	target.size = Vector3(3.2, 2.2, 6.0)
	_contact_marker = MeshInstance3D.new()
	_contact_marker.mesh = target
	_contact_marker.visible = false
	var cmat := StandardMaterial3D.new()
	cmat.albedo_color = Color("fd826b")
	cmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_contact_marker.material_override = cmat
	add_child(_contact_marker)

	_proj_slug_mat = StandardMaterial3D.new()
	_proj_slug_mat.albedo_color = Color(0.78, 1.38, 1.65, 1.0)
	_proj_slug_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_proj_pdc_mat = StandardMaterial3D.new()
	_proj_pdc_mat.albedo_color = Color(1.42, 1.08, 0.42, 1.0)
	_proj_pdc_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_proj_rocket_mat = StandardMaterial3D.new()
	_proj_rocket_mat.albedo_color = Color(1.50, 0.72, 0.28, 1.0)
	_proj_rocket_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	for _i in range(24):
		var psph := SphereMesh.new()
		psph.radius = 0.55
		psph.height = 1.1
		var pmi := MeshInstance3D.new()
		pmi.mesh = psph
		pmi.material_override = _proj_slug_mat
		pmi.visible = false
		add_child(pmi)
		_proj_meshes.push_back(pmi)

	_salvo_out_mat = StandardMaterial3D.new()
	_salvo_out_mat.albedo_color = Color(1.45, 0.92, 0.45, 1.0)
	_salvo_out_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_salvo_in_mat = StandardMaterial3D.new()
	_salvo_in_mat.albedo_color = Color(1.65, 0.35, 0.42, 1.0)
	_salvo_in_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	for _i in range(16):
		var sb := SphereMesh.new()
		sb.radius = 0.78
		sb.height = 1.56
		var smi := MeshInstance3D.new()
		smi.mesh = sb
		smi.material_override = _salvo_out_mat
		smi.visible = false
		add_child(smi)
		_salvo_meshes.push_back(smi)

	var cm_mat := StandardMaterial3D.new()
	cm_mat.albedo_color = Color("fff1b9")
	cm_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	for _i in range(12):
		var cmb := SphereMesh.new()
		cmb.radius = 0.9
		cmb.height = 1.8
		var cmi := MeshInstance3D.new()
		cmi.mesh = cmb
		cmi.material_override = cm_mat
		cmi.visible = false
		add_child(cmi)
		_cm_meshes.push_back(cmi)

	for _i in range(8):
		var bsph := SphereMesh.new()
		bsph.radius = 0.6
		bsph.height = 1.2
		bsph.radial_segments = 14
		bsph.rings = 8
		var bmat := StandardMaterial3D.new()
		bmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		bmat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		bmat.albedo_color = Color(0.55, 0.90, 0.87, 0.0)
		var bmi := MeshInstance3D.new()
		bmi.mesh = bsph
		bmi.material_override = bmat
		bmi.visible = false
		add_child(bmi)
		_burst_fx.push_back({
			"mesh": bmi,
			"mat": bmat,
			"age": 1.0,
			"duration": 0.5,
			"max_scale": 16.0,
			"base_col": Color("8de4dd"),
		})

	for _i in range(8):
		var trig := Node3D.new()
		trig.visible = false
		add_child(trig)
		var hmat := StandardMaterial3D.new()
		hmat.albedo_color = Color("fd826b")
		hmat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		var body_mesh := BoxMesh.new()
		body_mesh.size = Vector3(8.0, 6.0, 32.0)
		var bmi := MeshInstance3D.new()
		bmi.mesh = body_mesh
		bmi.material_override = hmat
		trig.add_child(bmi)
		var nose_mesh := BoxMesh.new()
		nose_mesh.size = Vector3(4.0, 4.0, 12.0)
		var nmi := MeshInstance3D.new()
		nmi.mesh = nose_mesh
		nmi.position = Vector3(0.0, 0.0, -18.0)
		nmi.material_override = hmat
		trig.add_child(nmi)

		# Long-range drive torch flare (keeps 1:1 28-108 m hulls visible across 4-25 km)
		var flare_sph := SphereMesh.new()
		flare_sph.radius = 0.55
		flare_sph.height = 1.1
		flare_sph.radial_segments = 12
		flare_sph.rings = 6
		var flare_mat := StandardMaterial3D.new()
		flare_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		flare_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		flare_mat.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
		flare_mat.albedo_color = Color(0.54, 0.92, 1.0, 0.82)
		var flare_mi := MeshInstance3D.new()
		flare_mi.mesh = flare_sph
		flare_mi.material_override = flare_mat
		flare_mi.visible = false
		trig.add_child(flare_mi)

		_track_fallbacks.push_back([bmi, nmi])
		_track_models.push_back({})
		_track_flares.push_back(flare_mi)
		_track_flare_mats.push_back(flare_mat)
		_track_rigs.push_back(trig)
		_track_mats.push_back(hmat)


func _make_berth() -> void:
	_berth = Node3D.new()
	_berth.visible = false
	add_child(_berth)
	var collar := TorusMesh.new()
	collar.inner_radius = 8.2
	collar.outer_radius = 9.0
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
	var berth_fb: Array = [inst]
	var gate_mat := StandardMaterial3D.new()
	gate_mat.albedo_color = Color("ffb275")
	gate_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	for gx in [-9.6, 9.6]:
		var rail := BoxMesh.new()
		rail.size = Vector3(0.9, 0.9, 24.0)
		var rmi := MeshInstance3D.new()
		rmi.mesh = rail
		rmi.position = Vector3(gx, 0.0, -12.0)
		rmi.material_override = gate_mat
		_berth.add_child(rmi)
		berth_fb.push_back(rmi)
	var station_glb := _mount_glb_into(_berth, "res://assets/models/belt_station.glb", berth_fb)
	if station_glb != null:
		AssetLoader.fit_node_to_length_m(station_glb, float(ScaleRegistry.structure_spec("belt_station").length_m), "z")
		_berth_drum = station_glb.find_child("CentrifugeDrum", true, false) as Node3D
	_build_station_hub_hero_modules()


func _add_hub_mesh(parent: Node3D, mesh: PrimitiveMesh, pos: Vector3, rot: Vector3, mat: Material, lod_end: float = 18000.0) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.mesh = mesh
	mi.position = pos
	mi.rotation = rot
	mi.material_override = mat
	mi.visibility_range_end = lod_end
	mi.visibility_range_end_margin = 600.0
	parent.add_child(mi)
	return mi


func _build_station_hub_hero_modules() -> void:
	var steel_mat := StandardMaterial3D.new()
	steel_mat.albedo_color = Color("526170")
	steel_mat.metallic = 0.72
	steel_mat.roughness = 0.38

	_berth_accent_mat = StandardMaterial3D.new()
	_berth_accent_mat.albedo_color = Color("b87d4b")
	_berth_accent_mat.metallic = 0.58
	_berth_accent_mat.roughness = 0.42
	_berth_accent_mat.emission_enabled = true
	_berth_accent_mat.emission = Color("ffb275")
	_berth_accent_mat.emission_energy_multiplier = 0.22

	_berth_window_mat = StandardMaterial3D.new()
	_berth_window_mat.albedo_color = Color("5a7d76")
	_berth_window_mat.metallic = 0.30
	_berth_window_mat.roughness = 0.25
	_berth_window_mat.emission_enabled = true
	_berth_window_mat.emission = Color("ffd39b")
	_berth_window_mat.emission_energy_multiplier = 0.58

	_berth_beacon_mat = StandardMaterial3D.new()
	_berth_beacon_mat.albedo_color = Color("ff9f43")
	_berth_beacon_mat.emission_enabled = true
	_berth_beacon_mat.emission = Color("ff9f43")
	_berth_beacon_mat.emission_energy_multiplier = 1.35

	# Illuminated habitation window strip & 4 corner approach beacons around the berth apron
	var win_ring := TorusMesh.new()
	win_ring.inner_radius = 15.8
	win_ring.outer_radius = 16.9
	win_ring.rings = 32
	win_ring.ring_segments = 8
	_add_hub_mesh(_berth, win_ring, Vector3(0.0, 0.0, -28.0), Vector3(PI * 0.5, 0.0, 0.0), _berth_window_mat, 14000.0)
	_add_hub_mesh(_berth, win_ring, Vector3(0.0, 0.0, -52.0), Vector3(PI * 0.5, 0.0, 0.0), _berth_window_mat, 14000.0)

	var b_orb := SphereMesh.new()
	b_orb.radius = 1.35
	b_orb.height = 2.7
	b_orb.radial_segments = 12
	b_orb.rings = 6
	for bp in [Vector3(14.5, 11.5, -8.0), Vector3(-14.5, 11.5, -8.0), Vector3(14.5, -11.5, -8.0), Vector3(-14.5, -11.5, -8.0)]:
		_add_hub_mesh(_berth, b_orb, bp, Vector3.ZERO, _berth_beacon_mat, 22000.0)

	# 1. Ceres Hub: Twin amber industrial cargo gantry towers flanking the collar
	var ceres_rig := Node3D.new()
	ceres_rig.name = "HubCeresRig"
	ceres_rig.visible = false
	_berth.add_child(ceres_rig)
	var pylon := BoxMesh.new()
	pylon.size = Vector3(4.2, 34.0, 7.0)
	var cross_arm := BoxMesh.new()
	cross_arm.size = Vector3(42.0, 3.2, 4.5)
	_add_hub_mesh(ceres_rig, pylon, Vector3(-21.0, 2.0, -24.0), Vector3.ZERO, steel_mat)
	_add_hub_mesh(ceres_rig, pylon, Vector3(21.0, 2.0, -24.0), Vector3.ZERO, steel_mat)
	_add_hub_mesh(ceres_rig, cross_arm, Vector3(0.0, 18.0, -24.0), Vector3.ZERO, _berth_accent_mat)
	_berth_hub_rigs["ceres_amber"] = ceres_rig

	# 2. Tycho-Hygiea Hub: Heavy drydock slipway truss frame + foundry bridge
	var tycho_rig := Node3D.new()
	tycho_rig.name = "HubTychoRig"
	tycho_rig.visible = false
	_berth.add_child(tycho_rig)
	var slip_beam := BoxMesh.new()
	slip_beam.size = Vector3(3.4, 3.4, 72.0)
	var arch_bar := BoxMesh.new()
	arch_bar.size = Vector3(54.0, 3.8, 5.2)
	for sx in [-26.0, 26.0]:
		for sy in [-18.0, 18.0]:
			_add_hub_mesh(tycho_rig, slip_beam, Vector3(sx, sy, -38.0), Vector3.ZERO, steel_mat)
	_add_hub_mesh(tycho_rig, arch_bar, Vector3(0.0, 20.0, -18.0), Vector3.ZERO, _berth_accent_mat)
	_add_hub_mesh(tycho_rig, arch_bar, Vector3(0.0, -20.0, -54.0), Vector3.ZERO, _berth_accent_mat)
	_berth_hub_rigs["tycho_cyan"] = tycho_rig

	# 3. Saturn Hub: Dual concentric petrochemical cryo-tank rings + refinery flare mast
	var saturn_rig := Node3D.new()
	saturn_rig.name = "HubSaturnRig"
	saturn_rig.visible = false
	_berth.add_child(saturn_rig)
	var cryo_ring := TorusMesh.new()
	cryo_ring.inner_radius = 25.0
	cryo_ring.outer_radius = 29.0
	cryo_ring.rings = 32
	cryo_ring.ring_segments = 10
	_add_hub_mesh(saturn_rig, cryo_ring, Vector3(0.0, 0.0, -32.0), Vector3(PI * 0.5, 0.0, 0.0), _berth_accent_mat)
	_add_hub_mesh(saturn_rig, cryo_ring, Vector3(0.0, 0.0, -64.0), Vector3(PI * 0.5, 0.0, 0.0), steel_mat)
	var flare_mast := CylinderMesh.new()
	flare_mast.top_radius = 1.2
	flare_mast.bottom_radius = 2.4
	flare_mast.height = 42.0
	_add_hub_mesh(saturn_rig, flare_mast, Vector3(0.0, 32.0, -48.0), Vector3.ZERO, steel_mat)
	_berth_hub_rigs["saturn_gold"] = saturn_rig

	# 4. Jupiter Hub: Illuminated hydro-dome cluster + shielded radial collector vanes
	var jovian_rig := Node3D.new()
	jovian_rig.name = "HubJovianRig"
	jovian_rig.visible = false
	_berth.add_child(jovian_rig)
	var dome := SphereMesh.new()
	dome.radius = 6.2
	dome.height = 12.4
	dome.radial_segments = 16
	dome.rings = 8
	var dome_collar := TorusMesh.new()
	dome_collar.inner_radius = 6.0
	dome_collar.outer_radius = 7.0
	dome_collar.rings = 20
	dome_collar.ring_segments = 8
	var vane := BoxMesh.new()
	vane.size = Vector3(20.0, 1.2, 12.0)
	for ang_idx in range(4):
		var a := float(ang_idx) * (PI * 0.5) + PI * 0.25
		var dx := cos(a) * 32.0
		var dy := sin(a) * 32.0
		_add_hub_mesh(jovian_rig, dome, Vector3(dx, dy, -26.0), Vector3.ZERO, _berth_window_mat)
		_add_hub_mesh(jovian_rig, dome_collar, Vector3(dx, dy, -26.0), Vector3(PI * 0.5, 0.0, a), steel_mat)
		_add_hub_mesh(jovian_rig, vane, Vector3(dx * 1.32, dy * 1.32, -46.0), Vector3(0.0, 0.0, a), _berth_accent_mat)
	_berth_hub_rigs["jovian_emerald"] = jovian_rig

	# Articulated docking cargo cranes (1..4 driven by real docked traffic + commissioned projects)
	_berth_cranes.clear()
	var boom_mesh := BoxMesh.new()
	boom_mesh.size = Vector3(1.6, 1.6, 20.0)
	var crane_tip := BoxMesh.new()
	crane_tip.size = Vector3(2.8, 2.8, 2.8)
	var crane_anchors := [
		Vector3(16.0, 9.0, -14.0),
		Vector3(-16.0, 9.0, -14.0),
		Vector3(16.0, -9.0, -34.0),
		Vector3(-16.0, -9.0, -34.0),
	]
	for ci in range(crane_anchors.size()):
		var pivot := Node3D.new()
		pivot.name = "BerthCargoCrane_%d" % ci
		pivot.position = crane_anchors[ci]
		pivot.visible = (ci == 0)
		_add_hub_mesh(pivot, boom_mesh, Vector3(0.0, 0.0, 9.5), Vector3.ZERO, steel_mat, 10000.0)
		_add_hub_mesh(pivot, crane_tip, Vector3(0.0, 0.0, 19.5), Vector3.ZERO, _berth_accent_mat, 10000.0)
		_berth.add_child(pivot)
		_berth_cranes.append(pivot)

	# Commissioned infrastructure bay (visibly activates when station_projects are COMMISSIONED!)
	_berth_commissioned_rig = Node3D.new()
	_berth_commissioned_rig.name = "BerthCommissionedModule"
	_berth_commissioned_rig.visible = false
	var mod_frame := BoxMesh.new()
	mod_frame.size = Vector3(36.0, 6.0, 18.0)
	var mod_glow := BoxMesh.new()
	mod_glow.size = Vector3(32.0, 2.2, 14.0)
	_add_hub_mesh(_berth_commissioned_rig, mod_frame, Vector3(0.0, -23.0, -26.0), Vector3.ZERO, steel_mat, 16000.0)
	_add_hub_mesh(_berth_commissioned_rig, mod_glow, Vector3(0.0, -19.2, -26.0), Vector3.ZERO, _berth_window_mat, 16000.0)
	_berth.add_child(_berth_commissioned_rig)


func _apply_station_hub_visuals(snapshot: Dictionary) -> void:
	var hv_v: Variant = snapshot.get("pu_reference_hub_visual")
	var hv: Dictionary = hv_v if hv_v is Dictionary else {}
	if hv.is_empty():
		return
	var theme := str(hv.get("hub_theme", "sol_standard"))
	var shortage := bool(hv.get("shortage_alert", false))
	var cranes := clampi(int(hv.get("active_cranes", 1)), 1, _berth_cranes.size())
	var comm_mods: Array = Array(hv.get("commissioned_modules", []))
	var accent_hex := str(hv.get("accent_hex", "#8de4dd"))
	var win_hex := str(hv.get("window_hex", "#cfeff0"))
	var bcn_hex := str(hv.get("beacon_hex", "#8de4dd"))
	var bcn_p := float(hv.get("beacon_period_s", 1.6))
	var sig := "%s|%s|%d|%d|%s|%s|%s" % [theme, str(shortage), cranes, comm_mods.size(), accent_hex, win_hex, bcn_hex]
	if sig == _berth_hub_sig:
		return
	_berth_hub_sig = sig
	_berth_hub_theme = theme
	_berth_hub_shortage = shortage
	_berth_hub_active_cranes = cranes
	_berth_hub_commissioned_count = comm_mods.size()
	_berth_hub_beacon_period = bcn_p
	for k in _berth_hub_rigs.keys():
		var rig: Node3D = _berth_hub_rigs[k]
		if rig != null:
			rig.visible = (str(k) == theme)
	for ci in range(_berth_cranes.size()):
		if _berth_cranes[ci] != null:
			_berth_cranes[ci].visible = (ci < cranes)
	if _berth_commissioned_rig != null:
		_berth_commissioned_rig.visible = (comm_mods.size() > 0)
	if _berth_accent_mat != null:
		var ac := Color(accent_hex)
		_berth_accent_mat.albedo_color = ac.darkened(0.28)
		_berth_accent_mat.emission = ac
		_berth_accent_mat.emission_energy_multiplier = 0.22
	if _berth_window_mat != null:
		var wc := Color(win_hex)
		_berth_window_mat.albedo_color = wc.darkened(0.35)
		_berth_window_mat.emission = wc
		_berth_window_mat.emission_energy_multiplier = 0.35 if shortage else 0.58
	if _berth_beacon_mat != null:
		var bc := Color(bcn_hex)
		_berth_beacon_mat.albedo_color = bc
		_berth_beacon_mat.emission = bc


func get_berth_hub_visual_state() -> Dictionary:
	return {
		"hub_theme": _berth_hub_theme,
		"shortage_alert": _berth_hub_shortage,
		"active_cranes": _berth_hub_active_cranes,
		"commissioned_count": _berth_hub_commissioned_count,
		"commissioned_visible": _berth_commissioned_rig != null and _berth_commissioned_rig.visible,
		"beacon_period_s": _berth_hub_beacon_period,
		"visible_rig": _berth_hub_theme if _berth_hub_rigs.has(_berth_hub_theme) and (_berth_hub_rigs[_berth_hub_theme] as Node3D).visible else "default",
	}


func _make_beacon() -> void:
	_beacon = Node3D.new()
	_beacon.visible = false
	add_child(_beacon)
	var core := SphereMesh.new()
	core.radius = 1.6
	core.height = 3.2
	core.radial_segments = 16
	core.rings = 8
	var fb0 := _add_beacon_mesh(core, Color("fff1b9"))
	var ring := TorusMesh.new()
	ring.inner_radius = 4.7
	ring.outer_radius = 5.0
	ring.rings = 48
	ring.ring_segments = 8
	var fb1 := _add_beacon_mesh(ring, Color("ffaf70"))
	var fb2 := _add_beacon_mesh(ring, Color("ffaf70"))
	fb2.rotation.x = PI / 2.0
	var fb3 := _add_beacon_mesh(ring, Color("ffaf70"))
	fb3.rotation.z = PI / 2.0
	var b_glb := _mount_glb_into(_beacon, "res://assets/models/nav_beacon.glb", [fb0, fb1, fb2, fb3])
	if b_glb != null:
		AssetLoader.fit_node_to_length_m(b_glb, float(ScaleRegistry.structure_spec("nav_beacon").length_m), "longest")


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
