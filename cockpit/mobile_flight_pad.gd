extends Control
## A momentary, touch-only input. The HUD owns pointer indices across control boundaries.

var caption := ""
var vertical_only := false
var value := Vector2.ZERO
var finger := -1
var _origin := Vector2.ZERO


func _ready() -> void:
	mouse_filter = Control.MOUSE_FILTER_STOP
	custom_minimum_size = Vector2(44, 44)
	resized.connect(queue_redraw)


func begin(index: int, point: Vector2) -> void:
	finger = index
	_origin = point
	queue_redraw()


func move(point: Vector2, deadzone: float, sensitivity: float) -> void:
	var travel := maxf(18.0, minf(size.x, size.y) * 0.4)
	var raw := (point - _origin) * sensitivity / travel
	if vertical_only:
		raw = Vector2(0.0, minf(raw.y, 0.0))
	var magnitude := clampf((raw.length() - deadzone) / (1.0 - deadzone), 0.0, 1.0)
	value = raw.normalized() * magnitude
	queue_redraw()


func reset() -> void:
	finger = -1
	value = Vector2.ZERO
	queue_redraw()


func _draw() -> void:
	var ink := Color("8de4dd")
	var box := Rect2(Vector2.ZERO, size)
	draw_rect(box, Color(0.02, 0.07, 0.12, 0.88))
	draw_rect(box.grow(-0.5), ink, false, 1.0)
	var center := Vector2(size.x * 0.5, (size.y + 18.0) * 0.5)
	var radius := minf(size.x, size.y - 18.0) * 0.30
	draw_arc(center, radius, 0.0, TAU, 24, ink.darkened(0.45), 1.0, true)
	draw_circle(center + value * radius, 5.0, ink if finger >= 0 else ink.darkened(0.4))
	draw_string(get_theme_default_font(), Vector2(0, 15), caption, HORIZONTAL_ALIGNMENT_CENTER, size.x, 13, ink)
