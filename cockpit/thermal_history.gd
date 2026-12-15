extends PanelContainer
## Shows the stored heat ledger and authored events from the current ship snapshot.

const ExpanseTheme = preload("res://theme/expanse_theme.gd")
const Tokens = preload("res://theme/expanse_tokens.gd")


class HeatChart extends Control:
	var history: Array = []
	var marker_ticks: Array = []
	var capacity := 1.0
	var palette := "DEFAULT"

	func _ready() -> void:
		custom_minimum_size.y = 60.0
		mouse_filter = Control.MOUSE_FILTER_PASS
		resized.connect(queue_redraw)

	func _draw() -> void:
		draw_rect(Rect2(Vector2.ZERO, size), Tokens.color(palette, "bg_void"))
		draw_rect(Rect2(Vector2.ZERO, size), Tokens.color(palette, "border_muted"), false, 1.0)
		if history.is_empty():
			return
		var area := Rect2(8.0, 8.0, maxf(1.0, size.x - 16.0), maxf(1.0, size.y - 16.0))
		var start := float(history[0][0])
		var finish := float(history[-1][0])
		var duration := maxf(1.0, finish - start)
		var guide := Tokens.color(palette, "border_muted")
		for i in range(3):
			var y := area.position.y + area.size.y * float(i) * 0.5
			draw_line(Vector2(area.position.x, y), Vector2(area.end.x, y), guide, 1.0)
		var marker_color := Tokens.color(palette, "accent_amber")
		for tick in marker_ticks:
			if float(tick) < start or float(tick) > finish:
				continue
			var x := area.position.x + area.size.x * (float(tick) - start) / duration
			draw_dashed_line(Vector2(x, area.position.y + 5.0), Vector2(x, area.end.y), marker_color, 1.25, 3.0)
			draw_colored_polygon(PackedVector2Array([
				Vector2(x - 4.0, area.position.y), Vector2(x + 4.0, area.position.y),
				Vector2(x, area.position.y + 6.0),
			]), marker_color)
		var points := PackedVector2Array()
		for row in history:
			var fraction := clampf(float(row[1]) / maxf(capacity, 0.001), 0.0, 1.0)
			points.append(Vector2(
				area.position.x + area.size.x * (float(row[0]) - start) / duration,
				area.end.y - area.size.y * fraction,
			))
		var line := Tokens.color(palette, "accent_teal")
		if points.size() >= 2:
			draw_polyline(points, line, 2.0, true)
		draw_circle(points[-1], 3.0, line)


var _title: Label
var _readout: Label
var _chart: HeatChart
var _time_axis: Label
var _sources: Label
var _events: Label
var _last_values: Dictionary = {}
var _last_fresh := true
var _palette := "DEFAULT"


func _ready() -> void:
	hide()
	ExpanseTheme.apply_glass_panel(self, "border_muted", _palette, 7, 1)
	var box := VBoxContainer.new()
	box.add_theme_constant_override("separation", 3)
	add_child(box)
	_title = _add_label(box)
	_title.text = "Linked heat history"
	_title.add_theme_font_override("font", ExpanseTheme.display_bold())
	_readout = _add_label(box)
	_chart = HeatChart.new()
	_chart.tooltip_text = "Stored heat (MJ) uses up room for new work. A negative trend (MW) means cooling is freeing room. Coolant (kg) carries the heat. Triangles mark events by tick."
	box.add_child(_chart)
	_time_axis = _add_label(box)
	_sources = _add_label(box)
	_events = _add_label(box)
	apply_palette(_palette)


func _add_label(box: VBoxContainer) -> Label:
	var label := Label.new()
	label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	box.add_child(label)
	return label


func apply_palette(palette: String) -> void:
	_palette = Tokens.normalize_mode(palette)
	ExpanseTheme.apply_glass_panel(self, "border_muted", _palette, 7, 1)
	if _chart != null:
		_chart.palette = _palette
		_chart.queue_redraw()
		_title.add_theme_color_override("font_color", Tokens.color(_palette, "accent_teal"))
		_time_axis.add_theme_color_override("font_color", Tokens.color(_palette, "muted"))
		_events.add_theme_color_override("font_color", Tokens.color(_palette, "accent_amber"))


func update_state(snapshot: Dictionary, fresh: bool = true) -> void:
	var tactical: Variant = snapshot.get("tactical")
	var raw: Variant = tactical.get("thermal") if tactical is Dictionary else null
	if not raw is Dictionary or raw.is_empty():
		hide()
		_last_values = {}
		return
	show()
	if raw == _last_values and fresh == _last_fresh:
		return
	_last_values = raw.duplicate(true)
	_last_fresh = fresh
	var capacity := float(raw.get("capacity_mj", 0.0))
	var stored := float(raw.get("stored_mj", 0.0))
	var trend := float(raw.get("trend_mw", 0.0))
	var coolant := float(raw.get("coolant_kg", 0.0))
	_title.text = "Linked heat history" if fresh else "Linked heat history · last confirmed"
	var direction := "Falling" if trend < 0 else ("Rising" if trend > 0 else "Steady")
	_readout.text = "%.1f / %.1f MJ stored  ·  %s %+.2f MW  ·  %.2f kg coolant" % [stored, capacity, direction, trend, coolant]

	_chart.history = _rows(raw.get("history", []), 3)
	_chart.marker_ticks.clear()
	_chart.capacity = capacity
	for row in _chart.history:
		if bool(row[2]):
			_chart.marker_ticks.append(int(row[0]))
	var event_lines := PackedStringArray()
	for row in _rows(raw.get("events", []), 2):
		var tick := int(row[0])
		event_lines.append("△  Tick %d  ·  %s" % [tick, str(row[1])])
		if tick not in _chart.marker_ticks:
			_chart.marker_ticks.append(tick)
	_events.text = "\n".join(event_lines)
	_events.visible = not event_lines.is_empty()
	_chart.visible = not _chart.history.is_empty()
	if _chart.history.is_empty():
		_time_axis.text = "Waiting for history samples"
	else:
		_time_axis.text = "0–%.1f MJ  ·  Ticks %d–%d" % [capacity, int(_chart.history[0][0]), int(_chart.history[-1][0])]
	var parts := PackedStringArray()
	for row in _rows(raw.get("sources", []), 2):
		parts.append("%s  %+.1f MJ" % [row[0], float(row[1])])
	_sources.text = "Contributions  ·  " + "  /  ".join(parts)
	_sources.visible = not parts.is_empty()
	_chart.queue_redraw()


func _rows(values: Variant, length: int) -> Array:
	if not values is Array:
		return []
	return values.filter(func(row: Variant) -> bool:
		return row is Array and row.size() >= length
	)
