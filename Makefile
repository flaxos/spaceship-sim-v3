PYTHON ?= python3
GODOT ?= godot
CEILING ?= 1.0

.PHONY: play menu cockpit flight-test flight-smoke crew-smoke scenario-smoke expanse-smoke bridge-smoke sector-smoke fleet-smoke web-smoke

play:
	GODOT="$(GODOT)" ./play.sh $(ARGS)

menu: play

cockpit:
	$(PYTHON) -m flight_lab.launch --godot "$(GODOT)" --ceiling "$(CEILING)" $(ARGS)

flight-test:
	$(PYTHON) -m unittest discover -v -s tests

flight-smoke:
	$(PYTHON) -m tools.flight_smoke --godot "$(GODOT)" $(ARGS)

crew-smoke:
	$(PYTHON) -m tools.crew_smoke --godot "$(GODOT)" $(ARGS)

scenario-smoke:
	$(PYTHON) -m tools.scenario_smoke --godot "$(GODOT)" $(ARGS)

expanse-smoke:
	$(PYTHON) -m tools.expanse_smoke --godot "$(GODOT)" $(ARGS)

bridge-smoke:
	$(PYTHON) -m tools.bridge_smoke --godot "$(GODOT)" $(ARGS)

sector-smoke:
	$(PYTHON) -m tools.sector_smoke --godot "$(GODOT)" $(ARGS)

fleet-smoke:
	$(PYTHON) -m tools.fleet_smoke --godot "$(GODOT)" $(ARGS)

web-smoke:
	$(PYTHON) -m tools.web_smoke --godot "$(GODOT)" $(ARGS)

.PHONY: tactical-smoke tactical-progression tactical-browser-smoke
tactical-smoke:
	$(PYTHON) -m tools.tactical_smoke --godot "$(GODOT)" $(ARGS)

tactical-progression:
	$(PYTHON) -m tools.tactical_smoke --godot "$(GODOT)" --progression $(ARGS)

tactical-browser-smoke:
	$(PYTHON) -m tools.tactical_browser_smoke $(ARGS)

.PHONY: universe universe-stop universe-create universe-serve universe-wipe universe-spawn
universe:
	$(PYTHON) -m flight_lab.universe_cli quickstart $(ARGS)

universe-stop:
	$(PYTHON) -m flight_lab.universe_cli stop $(ARGS)

universe-create:
	$(PYTHON) -m flight_lab.universe_cli create $(ARGS)

universe-serve:
	$(PYTHON) -m flight_lab.universe_cli serve $(ARGS)

universe-wipe:
	$(PYTHON) -m flight_lab.universe_cli wipe $(ARGS)

universe-spawn:
	$(PYTHON) -m flight_lab.universe_cli spawn-ship $(ARGS)

.PHONY: creator creator-serve creator-stop creator-list uat-inbox copy-lint android-apk
creator:
	$(PYTHON) -m flight_lab.creation_cli quickstart $(ARGS)

creator-serve:
	$(PYTHON) -m flight_lab.creation_cli serve $(ARGS)

creator-stop:
	$(PYTHON) -m flight_lab.creation_cli stop $(ARGS)

creator-list:
	$(PYTHON) -m flight_lab.creation_cli list $(ARGS)

uat-inbox:
	$(PYTHON) -m flight_lab.uat_feedback list $(ARGS)

copy-lint:
	$(PYTHON) -m tools.lint_lore_copy $(ARGS)

android-apk:
	$(PYTHON) -m tools.export_android_apk --verify $(ARGS)
