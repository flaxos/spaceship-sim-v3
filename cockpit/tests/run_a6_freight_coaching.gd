extends "res://tests/run_a2_civilian_comms.gd"
## Verify the live Freight board through the Persistent Universe Main Menu.


func _run() -> void:
	var helm := await _join_persistent_universe()
	if helm == null:
		quit(1)
		return
	var panel: Control = helm._cic_holotable.orbital_panel
	panel._mode_market_btn.pressed.emit()
	if not await _wait_for(func() -> bool:
		return panel._freight_coaching.is_visible_in_tree() and "ctr_ceres_water_01" in panel.contract_option_ids()
	):
		push_error("Native Freight board did not load")
		quit(1)
		return
	panel.select_contract("ctr_ceres_water_01")
	var window: Label = panel._contract_card_rows[3]
	if not ("Local job" in window.text and "reserve" in window.text and "current shared rate" in window.text):
		push_error("Conservative coaching did not show the shared deadline and safety buffer: " + window.text)
		quit(1)
		return
	panel._freight_coaching.select(1)
	panel._freight_coaching.item_selected.emit(1)
	if "reserve" in window.text or "Loaded leg and queues" not in window.text:
		push_error("Demanding coaching did not remove the safety buffer: " + window.text)
		quit(1)
		return
	panel._freight_coaching.select(2)
	panel._freight_coaching.item_selected.emit(2)
	if "Loaded leg and queues" in window.text or "issuer needs the cargo" not in window.text:
		push_error("Coaching off should leave the issuer deadline visible: " + window.text)
		quit(1)
		return
	print("PASS native Main Menu → live Freight board → conservative, demanding and off")
	helm.queue_free()
	await process_frame
	quit()
