extends RefCounted
class_name ShiposMessages
## Shared ShipOS-STE-300 operational copy registry loader (A10.4 / A10.6).
## Packaged inside res://assets/copy/shipos_messages_en.json (synced 1:1 with data/copy/shipos_messages_en.json).

const REGISTRY_PATH := "res://assets/copy/shipos_messages_en.json"

static var _cache: Dictionary = {}
static var _loaded := false


static func _ensure_loaded() -> void:
	if _loaded:
		return
	_loaded = true
	if not FileAccess.file_exists(REGISTRY_PATH):
		return
	var raw := FileAccess.get_file_as_string(REGISTRY_PATH)
	var parsed: Variant = JSON.parse_string(raw)
	if parsed is Dictionary and parsed.get("messages") is Dictionary:
		_cache = parsed["messages"] as Dictionary


static func has_key(key: String) -> bool:
	_ensure_loaded()
	return _cache.has(key)


static func msg(key: String, fallback: String = "", params: Dictionary = {}) -> String:
	_ensure_loaded()
	var text := fallback if not fallback.is_empty() else key
	var entry: Variant = _cache.get(key, null)
	if entry is Dictionary and entry.has("text"):
		text = str(entry["text"])
	for k in params.keys():
		text = text.replace("{%s}" % str(k), str(params[k]))
	return text


static func keys() -> Array:
	_ensure_loaded()
	return _cache.keys()
