extends RefCounted


static func to_godot(value: Vector3) -> Vector3:
	return Vector3(-value.y, value.z, -value.x)


static func to_sim(value: Vector3) -> Vector3:
	return Vector3(-value.z, -value.x, value.y)


static func orientation_to_godot(value: Quaternion) -> Quaternion:
	return Quaternion(-value.y, value.z, -value.x, value.w)


static func orientation_to_sim(value: Quaternion) -> Quaternion:
	return Quaternion(-value.z, -value.x, value.y, value.w)


static func wire_vector(value: Array) -> Vector3:
	return Vector3(value[0], value[1], value[2])


static func wire_orientation(value: Array) -> Quaternion:
	return Quaternion(value[1], value[2], value[3], value[0])
