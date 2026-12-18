"""Numbered, SHA-256 checksummed SQLite STRICT migrations for Persistent Universe (PU-03)."""
from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

from .clock import default_utc_iso

SCHEMA_VERSION_LATEST = 4

MIGRATION_1_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  applied_utc TEXT NOT NULL,
  checksum TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT ''
) STRICT;

CREATE TABLE universes (
  universe_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  seed INTEGER NOT NULL,
  catalogue_hash TEXT NOT NULL,
  model_version TEXT NOT NULL,
  ephemeris_epoch TEXT NOT NULL,
  sim_time_ns INTEGER NOT NULL DEFAULT 0 CHECK(sim_time_ns>=0),
  tick_index INTEGER NOT NULL DEFAULT 0 CHECK(tick_index>=0),
  rate_num INTEGER NOT NULL DEFAULT 1 CHECK(rate_num>=0),
  rate_den INTEGER NOT NULL DEFAULT 1 CHECK(rate_den>0),
  generation INTEGER NOT NULL DEFAULT 1 CHECK(generation>=1),
  epoch TEXT NOT NULL DEFAULT '',
  revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),
  event_seq INTEGER NOT NULL DEFAULT 0 CHECK(event_seq>=0),
  lifecycle TEXT NOT NULL CHECK(lifecycle IN (
    'NEW','INITIALISING','READY','RUNNING','PAUSED',
    'STOPPING','STOPPED','RECOVERY_REQUIRED','PREVIEW','RECOVERING','QUARANTINED'
  )),
  last_wall_utc TEXT,
  clean_shutdown INTEGER NOT NULL DEFAULT 0 CHECK(clean_shutdown IN(0,1)),
  clock_phase_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(clock_phase_json)),
  rate_history_json TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(rate_history_json)),
  recovery_choice_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(recovery_choice_json)),
  config_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(config_json))
) STRICT;

CREATE TABLE celestial_bodies (
  universe_id TEXT NOT NULL REFERENCES universes,
  body_id TEXT NOT NULL,
  parent_id TEXT,
  name TEXT NOT NULL,
  gm_m3_s2 REAL NOT NULL CHECK(gm_m3_s2>0),
  radius_m REAL NOT NULL CHECK(radius_m>0),
  frame_id TEXT NOT NULL,
  ephemeris_json TEXT NOT NULL CHECK(json_valid(ephemeris_json)),
  source TEXT NOT NULL,
  PRIMARY KEY(universe_id,body_id),
  FOREIGN KEY(universe_id,parent_id) REFERENCES celestial_bodies(universe_id,body_id) DEFERRABLE INITIALLY DEFERRED,
  CHECK(parent_id IS NULL OR parent_id<>body_id)
) STRICT;

CREATE TABLE accounts (
  account_id TEXT PRIMARY KEY,
  display_name TEXT NOT NULL,
  credential_hash TEXT,
  created_utc TEXT NOT NULL,
  revoked_utc TEXT,
  rotation_seq INTEGER NOT NULL DEFAULT 0 CHECK(rotation_seq>=0)
) STRICT;

CREATE TABLE invitations (
  universe_id TEXT NOT NULL REFERENCES universes,
  invite_id TEXT NOT NULL,
  code_hash TEXT NOT NULL,
  issued_by TEXT REFERENCES accounts,
  target_role TEXT NOT NULL DEFAULT 'MEMBER' CHECK(target_role IN('MEMBER','ADMIN')),
  created_utc TEXT NOT NULL,
  redeemed_by TEXT REFERENCES accounts,
  redeemed_utc TEXT,
  revoked_utc TEXT,
  PRIMARY KEY(universe_id,invite_id),
  UNIQUE(universe_id,code_hash)
) STRICT;

CREATE TABLE membership (
  universe_id TEXT NOT NULL REFERENCES universes,
  account_id TEXT NOT NULL REFERENCES accounts,
  role TEXT NOT NULL CHECK(role IN('MEMBER','ADMIN')),
  revoked_utc TEXT,
  PRIMARY KEY(universe_id,account_id)
) STRICT;

CREATE TABLE entities (
  universe_id TEXT NOT NULL REFERENCES universes,
  entity_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN('SHIP','STATION','WRECK','PROJECTILE','COUNTERMEASURE','SALVAGE','OTHER')),
  lifecycle TEXT NOT NULL CHECK(lifecycle IN('ACTIVE','DESTROYED','RETIRED')),
  faction TEXT,
  created_ns INTEGER NOT NULL CHECK(created_ns>=0),
  destroyed_ns INTEGER,
  destroy_reason TEXT,
  revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),
  entity_seed TEXT NOT NULL DEFAULT '0',
  manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)),
  PRIMARY KEY(universe_id,entity_id),
  CHECK(destroyed_ns IS NULL OR destroyed_ns>=created_ns)
) STRICT;

CREATE TABLE ships (
  universe_id TEXT NOT NULL,
  ship_id TEXT NOT NULL,
  owner_account_id TEXT,
  hull_id TEXT NOT NULL,
  loadout_id TEXT NOT NULL,
  drive_profile TEXT NOT NULL,
  PRIMARY KEY(universe_id,ship_id),
  FOREIGN KEY(universe_id,ship_id) REFERENCES entities(universe_id,entity_id)
) STRICT;

CREATE TABLE crew_grants (
  universe_id TEXT NOT NULL,
  grant_id TEXT NOT NULL,
  ship_id TEXT NOT NULL,
  account_id TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN('CAPTAIN','HELM','NAVIGATION','ENGINEERING','OPS','TACTICAL','OBSERVER','LOGISTICS')),
  capability_revision INTEGER NOT NULL DEFAULT 1 CHECK(capability_revision>=1),
  granted_ns INTEGER NOT NULL CHECK(granted_ns>=0),
  revoked_ns INTEGER,
  PRIMARY KEY(universe_id,grant_id),
  FOREIGN KEY(universe_id,ship_id) REFERENCES ships,
  CHECK(revoked_ns IS NULL OR revoked_ns>=granted_ns)
) STRICT;
CREATE INDEX crew_grants_active_idx ON crew_grants(universe_id,ship_id,account_id,role) WHERE revoked_ns IS NULL;

CREATE TABLE kinematics (
  universe_id TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  epoch_ns INTEGER NOT NULL CHECK(epoch_ns>=0),
  frame_id TEXT NOT NULL,
  frame_revision INTEGER NOT NULL CHECK(frame_revision>=0),
  rx_m REAL NOT NULL, ry_m REAL NOT NULL, rz_m REAL NOT NULL,
  vx_mps REAL NOT NULL, vy_mps REAL NOT NULL, vz_mps REAL NOT NULL,
  qw REAL NOT NULL, qx REAL NOT NULL, qy REAL NOT NULL, qz REAL NOT NULL,
  wx_rad_s REAL NOT NULL, wy_rad_s REAL NOT NULL, wz_rad_s REAL NOT NULL,
  fidelity TEXT NOT NULL CHECK(fidelity IN('ACTIVE','POWERED','COAST_ANALYTIC','COAST_NUMERIC','DOCKED','DESTROYED')),
  propagator_json TEXT NOT NULL CHECK(json_valid(propagator_json)),
  PRIMARY KEY(universe_id,entity_id),
  FOREIGN KEY(universe_id,entity_id) REFERENCES entities,
  CHECK(abs(qw*qw+qx*qx+qy*qy+qz*qz-1.0)<0.0001)
) STRICT;

CREATE TABLE ship_state (
  universe_id TEXT NOT NULL,
  ship_id TEXT NOT NULL,
  epoch_ns INTEGER NOT NULL CHECK(epoch_ns>=0),
  format_version INTEGER NOT NULL CHECK(format_version>0),
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  payload_hash TEXT NOT NULL,
  PRIMARY KEY(universe_id,ship_id),
  FOREIGN KEY(universe_id,ship_id) REFERENCES ships
) STRICT;

CREATE TABLE stations (
  universe_id TEXT NOT NULL,
  station_id TEXT NOT NULL,
  parent_body_id TEXT,
  public_name TEXT NOT NULL,
  published INTEGER NOT NULL CHECK(published IN(0,1)),
  services_json TEXT NOT NULL CHECK(json_valid(services_json)),
  PRIMARY KEY(universe_id,station_id),
  FOREIGN KEY(universe_id,station_id) REFERENCES entities
) STRICT;

CREATE TABLE berths (
  universe_id TEXT NOT NULL,
  station_id TEXT NOT NULL,
  berth_id TEXT NOT NULL,
  occupant_ship_id TEXT,
  reserved_by_ship_id TEXT,
  reservation_expires_ns INTEGER,
  port_json TEXT NOT NULL CHECK(json_valid(port_json)),
  service_progress_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(service_progress_json)),
  PRIMARY KEY(universe_id,station_id,berth_id),
  FOREIGN KEY(universe_id,station_id) REFERENCES stations,
  FOREIGN KEY(universe_id,occupant_ship_id) REFERENCES ships,
  UNIQUE(universe_id,occupant_ship_id)
) STRICT;
"""

MIGRATION_2_SQL = """
CREATE TABLE standing_orders (
  universe_id TEXT NOT NULL,
  ship_id TEXT NOT NULL,
  revision INTEGER NOT NULL CHECK(revision>0),
  approved_by TEXT,
  approved_ns INTEGER NOT NULL CHECK(approved_ns>=0),
  policy_json TEXT NOT NULL CHECK(json_valid(policy_json)),
  PRIMARY KEY(universe_id,ship_id,revision),
  FOREIGN KEY(universe_id,ship_id) REFERENCES ships
) STRICT;

CREATE TABLE flight_plans (
  universe_id TEXT NOT NULL,
  plan_id TEXT NOT NULL,
  revision INTEGER NOT NULL CHECK(revision>0),
  ship_id TEXT NOT NULL,
  candidate_hash TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN(
    'DRAFT','SOLVING','PROPOSED','APPROVED','QUEUED','EXECUTING','HOLDING',
    'COMPLETED','REJECTED','ABORTED','FAILED','SUPERSEDED','EXPIRED'
  )),
  approved_by TEXT,
  approved_ns INTEGER,
  order_revision INTEGER,
  validity_ns INTEGER,
  request_json TEXT NOT NULL CHECK(json_valid(request_json)),
  authority_json TEXT NOT NULL CHECK(json_valid(authority_json)),
  PRIMARY KEY(universe_id,plan_id,revision),
  FOREIGN KEY(universe_id,ship_id) REFERENCES ships
) STRICT;
CREATE UNIQUE INDEX one_active_plan ON flight_plans(universe_id,ship_id)
  WHERE status IN('APPROVED','QUEUED','EXECUTING','HOLDING');

CREATE TABLE manoeuvres (
  universe_id TEXT NOT NULL,
  plan_id TEXT NOT NULL,
  plan_revision INTEGER NOT NULL CHECK(plan_revision>0),
  sequence INTEGER NOT NULL CHECK(sequence>=0),
  manoeuvre_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN('ALIGN','BURN','COAST','CORRECT','INSERT','RENDEZVOUS','DOCK','HOLD')),
  earliest_ns INTEGER NOT NULL CHECK(earliest_ns>=0),
  latest_ns INTEGER NOT NULL,
  definition_json TEXT NOT NULL CHECK(json_valid(definition_json)),
  PRIMARY KEY(universe_id,plan_id,plan_revision,sequence),
  UNIQUE(universe_id,manoeuvre_id),
  FOREIGN KEY(universe_id,plan_id,plan_revision) REFERENCES flight_plans,
  CHECK(latest_ns>=earliest_ns)
) STRICT;

CREATE TABLE plan_progress (
  universe_id TEXT NOT NULL,
  plan_id TEXT NOT NULL,
  plan_revision INTEGER NOT NULL CHECK(plan_revision>0),
  sequence INTEGER NOT NULL,
  phase TEXT NOT NULL,
  last_epoch_ns INTEGER NOT NULL CHECK(last_epoch_ns>=0),
  started_ns INTEGER,
  delivered_impulse_n_s REAL NOT NULL DEFAULT 0 CHECK(delivered_impulse_n_s>=0),
  consumed_propellant_kg REAL NOT NULL DEFAULT 0 CHECK(consumed_propellant_kg>=0),
  event_cursor INTEGER NOT NULL DEFAULT 0 CHECK(event_cursor>=0),
  controller_json TEXT NOT NULL CHECK(json_valid(controller_json)),
  PRIMARY KEY(universe_id,plan_id,plan_revision),
  FOREIGN KEY(universe_id,plan_id,plan_revision,sequence) REFERENCES manoeuvres
) STRICT;

CREATE TABLE commands (
  universe_id TEXT NOT NULL REFERENCES universes,
  principal_id TEXT NOT NULL,
  command_id TEXT NOT NULL,
  aggregate_id TEXT NOT NULL DEFAULT '',
  generation INTEGER NOT NULL DEFAULT 1 CHECK(generation>=1),
  payload_hash TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  received_utc TEXT NOT NULL,
  effective_ns INTEGER,
  aggregate_revision INTEGER,
  outcome_json TEXT NOT NULL CHECK(json_valid(outcome_json)),
  PRIMARY KEY(universe_id,principal_id,command_id)
) STRICT;

CREATE TABLE events (
  universe_id TEXT NOT NULL REFERENCES universes,
  event_seq INTEGER NOT NULL CHECK(event_seq>0),
  event_id TEXT NOT NULL,
  generation INTEGER NOT NULL DEFAULT 1 CHECK(generation>=1),
  causal_event_id TEXT,
  effective_ns INTEGER NOT NULL CHECK(effective_ns>=0),
  priority INTEGER NOT NULL,
  entity_id TEXT,
  principal_id TEXT,
  command_id TEXT,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  PRIMARY KEY(universe_id,event_seq),
  UNIQUE(universe_id,event_id)
) STRICT;
CREATE INDEX event_time_idx ON events(universe_id,effective_ns,priority,event_seq);

CREATE TABLE applied_events (
  universe_id TEXT NOT NULL REFERENCES universes,
  event_id TEXT NOT NULL,
  applied_ns INTEGER NOT NULL CHECK(applied_ns>=0),
  PRIMARY KEY(universe_id,event_id)
) STRICT;

CREATE TABLE scheduled_events (
  universe_id TEXT NOT NULL REFERENCES universes,
  event_id TEXT NOT NULL,
  due_ns INTEGER NOT NULL CHECK(due_ns>=0),
  priority INTEGER NOT NULL,
  entity_id TEXT,
  kind TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN('PENDING','APPLIED','CANCELLED')),
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  PRIMARY KEY(universe_id,event_id)
) STRICT;
CREATE INDEX scheduled_due_idx ON scheduled_events(universe_id,due_ns,priority,entity_id,event_id) WHERE status='PENDING';

CREATE TABLE outbox (
  universe_id TEXT NOT NULL REFERENCES universes,
  outbox_seq INTEGER NOT NULL CHECK(outbox_seq>0),
  event_seq INTEGER NOT NULL CHECK(event_seq>0),
  topic TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  published_utc TEXT,
  PRIMARY KEY(universe_id,outbox_seq)
) STRICT;

CREATE TABLE commodities (
  universe_id TEXT NOT NULL REFERENCES universes,
  commodity_id TEXT NOT NULL,
  name TEXT NOT NULL,
  unit TEXT NOT NULL,
  kg_per_minor_unit REAL NOT NULL CHECK(kg_per_minor_unit>=0),
  PRIMARY KEY(universe_id,commodity_id)
) STRICT;

CREATE TABLE inventory (
  universe_id TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  commodity_id TEXT NOT NULL,
  quantity_minor INTEGER NOT NULL CHECK(quantity_minor>=0),
  capacity_minor INTEGER NOT NULL CHECK(capacity_minor>=quantity_minor),
  PRIMARY KEY(universe_id,entity_id,commodity_id),
  FOREIGN KEY(universe_id,entity_id) REFERENCES entities,
  FOREIGN KEY(universe_id,commodity_id) REFERENCES commodities
) STRICT;

CREATE TABLE reservations (
  universe_id TEXT NOT NULL,
  reservation_id TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  commodity_id TEXT NOT NULL,
  direction TEXT NOT NULL CHECK(direction IN('OUT','IN')),
  quantity_minor INTEGER NOT NULL CHECK(quantity_minor>0),
  expires_ns INTEGER NOT NULL CHECK(expires_ns>=0),
  status TEXT NOT NULL CHECK(status IN('ACTIVE','CONSUMED','RELEASED','EXPIRED')),
  PRIMARY KEY(universe_id,reservation_id),
  FOREIGN KEY(universe_id,entity_id,commodity_id) REFERENCES inventory
) STRICT;

CREATE TABLE commodity_ledger (
  universe_id TEXT NOT NULL,
  movement_id TEXT NOT NULL,
  event_seq INTEGER NOT NULL,
  commodity_id TEXT NOT NULL,
  source_entity_id TEXT,
  dest_entity_id TEXT,
  quantity_minor INTEGER NOT NULL CHECK(quantity_minor>0),
  reason TEXT NOT NULL,
  PRIMARY KEY(universe_id,movement_id)
) STRICT;

CREATE TABLE wallets (
  universe_id TEXT NOT NULL REFERENCES universes,
  wallet_id TEXT NOT NULL,
  owner_account_id TEXT,
  owner_entity_id TEXT,
  balance_minor INTEGER NOT NULL CHECK(balance_minor>=0),
  PRIMARY KEY(universe_id,wallet_id)
) STRICT;

CREATE TABLE money_ledger (
  universe_id TEXT NOT NULL,
  settlement_id TEXT NOT NULL,
  settlement_ref TEXT NOT NULL,
  event_seq INTEGER NOT NULL,
  debit_wallet TEXT,
  credit_wallet TEXT,
  amount_minor INTEGER NOT NULL CHECK(amount_minor>0),
  reason TEXT NOT NULL,
  PRIMARY KEY(universe_id,settlement_id),
  UNIQUE(universe_id,settlement_ref)
) STRICT;

CREATE TABLE contracts (
  universe_id TEXT NOT NULL REFERENCES universes,
  contract_id TEXT NOT NULL,
  source_station_id TEXT,
  dest_station_id TEXT,
  assigned_ship_id TEXT,
  status TEXT NOT NULL CHECK(status IN('OFFERED','RESERVED','ACCEPTED','IN_PROGRESS','COMPLETED','FAILED','EXPIRED','CANCELLED')),
  deadline_ns INTEGER,
  reward_minor INTEGER NOT NULL CHECK(reward_minor>=0),
  revision INTEGER NOT NULL CHECK(revision>0),
  objective_json TEXT NOT NULL CHECK(json_valid(objective_json)),
  PRIMARY KEY(universe_id,contract_id)
) STRICT;

CREATE TABLE sensor_tracks (
  universe_id TEXT NOT NULL,
  observer_ship_id TEXT NOT NULL,
  track_id TEXT NOT NULL,
  observed_ns INTEGER NOT NULL CHECK(observed_ns>=0),
  expires_ns INTEGER NOT NULL,
  track_json TEXT NOT NULL CHECK(json_valid(track_json)),
  PRIMARY KEY(universe_id,observer_ship_id,track_id),
  FOREIGN KEY(universe_id,observer_ship_id) REFERENCES ships,
  CHECK(expires_ns>=observed_ns)
) STRICT;

CREATE TABLE checkpoints (
  universe_id TEXT NOT NULL REFERENCES universes,
  checkpoint_id TEXT NOT NULL,
  generation INTEGER NOT NULL DEFAULT 1 CHECK(generation>=1),
  sim_time_ns INTEGER NOT NULL CHECK(sim_time_ns>=0),
  event_highwater INTEGER NOT NULL CHECK(event_highwater>=0),
  schema_version INTEGER NOT NULL,
  model_version TEXT NOT NULL,
  catalogue_hash TEXT NOT NULL,
  state_hash TEXT NOT NULL,
  payload BLOB NOT NULL,
  payload_sha256 TEXT NOT NULL,
  created_utc TEXT NOT NULL,
  PRIMARY KEY(universe_id,checkpoint_id)
) STRICT;
CREATE INDEX checkpoint_latest ON checkpoints(universe_id,generation DESC,sim_time_ns DESC,event_highwater DESC);

CREATE TABLE recovery_runs (
  universe_id TEXT NOT NULL REFERENCES universes,
  preview_hash TEXT NOT NULL,
  mode TEXT NOT NULL CHECK(mode IN('FREEZE','ADVANCE')),
  status TEXT NOT NULL CHECK(status IN('PREVIEWED','COMMITTED','CANCELLED')),
  admin_principal_id TEXT NOT NULL,
  source_generation INTEGER NOT NULL,
  target_generation INTEGER NOT NULL,
  duration_ns INTEGER NOT NULL CHECK(duration_ns>=0),
  report_json TEXT NOT NULL CHECK(json_valid(report_json)),
  created_utc TEXT NOT NULL,
  committed_utc TEXT,
  PRIMARY KEY(universe_id,preview_hash)
) STRICT;

CREATE TABLE imports (
  universe_id TEXT NOT NULL REFERENCES universes,
  source_sha256 TEXT NOT NULL,
  imported_ns INTEGER NOT NULL CHECK(imported_ns>=0),
  report_json TEXT NOT NULL CHECK(json_valid(report_json)),
  PRIMARY KEY(universe_id,source_sha256)
) STRICT;
"""

MIGRATION_3_SQL = """
CREATE TABLE cargo_lots (
  universe_id TEXT NOT NULL REFERENCES universes,
  lot_id TEXT NOT NULL,
  commodity_id TEXT NOT NULL,
  contract_id TEXT,
  owner_account_id TEXT,
  custodian_entity_id TEXT NOT NULL,
  quantity_minor INTEGER NOT NULL CHECK(quantity_minor>=0),
  status TEXT NOT NULL CHECK(status IN('HOLD','RESERVED','TRANSIT','DELIVERED','LOST','SALVAGED','RELEASED')),
  wreck_id TEXT,
  created_ns INTEGER NOT NULL CHECK(created_ns>=0),
  updated_ns INTEGER NOT NULL CHECK(updated_ns>=0),
  PRIMARY KEY(universe_id,lot_id)
) STRICT;
CREATE INDEX cargo_lots_custodian_idx ON cargo_lots(universe_id,custodian_entity_id,status);

CREATE TABLE berth_reservations (
  universe_id TEXT NOT NULL REFERENCES universes,
  berth_res_id TEXT NOT NULL,
  station_id TEXT NOT NULL,
  berth_id TEXT NOT NULL,
  ship_id TEXT NOT NULL,
  account_id TEXT,
  purpose TEXT NOT NULL DEFAULT 'FREIGHT',
  expires_ns INTEGER NOT NULL CHECK(expires_ns>=0),
  status TEXT NOT NULL CHECK(status IN('ACTIVE','DOCKED','RELEASED','EXPIRED')),
  created_ns INTEGER NOT NULL CHECK(created_ns>=0),
  PRIMARY KEY(universe_id,berth_res_id)
) STRICT;
CREATE UNIQUE INDEX one_active_berth_res ON berth_reservations(universe_id,station_id,berth_id) WHERE status='ACTIVE';

CREATE TABLE transfer_jobs (
  universe_id TEXT NOT NULL REFERENCES universes,
  transfer_id TEXT NOT NULL,
  ship_id TEXT NOT NULL,
  station_id TEXT NOT NULL,
  berth_id TEXT NOT NULL,
  direction TEXT NOT NULL CHECK(direction IN('LOAD','UNLOAD','SERVICE')),
  commodity_id TEXT,
  service_kind TEXT,
  target_minor INTEGER NOT NULL CHECK(target_minor>0),
  moved_minor INTEGER NOT NULL DEFAULT 0 CHECK(moved_minor>=0),
  unit_price_minor INTEGER NOT NULL DEFAULT 0 CHECK(unit_price_minor>=0),
  rate_minor_s REAL NOT NULL CHECK(rate_minor_s>0),
  contract_id TEXT,
  lot_id TEXT,
  reservation_id TEXT,
  command_id TEXT,
  status TEXT NOT NULL CHECK(status IN('ACTIVE','COMPLETED','PAUSED','CANCELLED','FAILED')),
  remainder_minor REAL NOT NULL DEFAULT 0.0,
  last_epoch_ns INTEGER NOT NULL CHECK(last_epoch_ns>=0),
  movement_seq INTEGER NOT NULL DEFAULT 0 CHECK(movement_seq>=0),
  settlement_ref TEXT,
  PRIMARY KEY(universe_id,transfer_id)
) STRICT;

CREATE TABLE escrow_holds (
  universe_id TEXT NOT NULL REFERENCES universes,
  contract_id TEXT NOT NULL,
  holder_wallet_id TEXT NOT NULL,
  issuer_wallet_id TEXT NOT NULL,
  amount_minor INTEGER NOT NULL CHECK(amount_minor>=0),
  released_minor INTEGER NOT NULL DEFAULT 0 CHECK(released_minor>=0),
  refunded_minor INTEGER NOT NULL DEFAULT 0 CHECK(refunded_minor>=0),
  status TEXT NOT NULL CHECK(status IN('LOCKED','SETTLED','REFUNDED')),
  PRIMARY KEY(universe_id,contract_id)
) STRICT;
"""

MIGRATION_4_SQL = """
CREATE TABLE npc_ships (
  universe_id TEXT NOT NULL REFERENCES universes,
  ship_id TEXT NOT NULL,
  home_station_id TEXT NOT NULL,
  region_id TEXT NOT NULL,
  faction TEXT NOT NULL,
  drive_profile TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN('HAULER','REFUELLER','SALVAGE','PATROL')),
  status TEXT NOT NULL CHECK(status IN(
    'IDLE','WAITING_BERTH','LOADING','EN_ROUTE','UNLOADING','REFUELLING','DISABLED','RETIRED','DESTROYED'
  )),
  assigned_contract_id TEXT,
  origin_station_id TEXT,
  dest_station_id TEXT,
  cargo_commodity_id TEXT,
  depart_ns INTEGER NOT NULL DEFAULT 0 CHECK(depart_ns>=0),
  eta_ns INTEGER NOT NULL DEFAULT 0 CHECK(eta_ns>=0),
  wait_started_ns INTEGER NOT NULL DEFAULT 0 CHECK(wait_started_ns>=0),
  total_wait_ns INTEGER NOT NULL DEFAULT 0 CHECK(total_wait_ns>=0),
  trips_completed INTEGER NOT NULL DEFAULT 0 CHECK(trips_completed>=0),
  trips_failed INTEGER NOT NULL DEFAULT 0 CHECK(trips_failed>=0),
  route_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(route_json)),
  PRIMARY KEY(universe_id,ship_id)
) STRICT;
CREATE INDEX npc_ships_region_idx ON npc_ships(universe_id,region_id,status);

CREATE TABLE station_recipes (
  universe_id TEXT NOT NULL REFERENCES universes,
  station_id TEXT NOT NULL,
  recipe_id TEXT NOT NULL,
  cycle_ns INTEGER NOT NULL CHECK(cycle_ns>0),
  next_run_ns INTEGER NOT NULL CHECK(next_run_ns>=0),
  runs_completed INTEGER NOT NULL DEFAULT 0 CHECK(runs_completed>=0),
  runs_blocked_input INTEGER NOT NULL DEFAULT 0 CHECK(runs_blocked_input>=0),
  runs_blocked_cap INTEGER NOT NULL DEFAULT 0 CHECK(runs_blocked_cap>=0),
  last_status TEXT NOT NULL DEFAULT 'READY',
  PRIMARY KEY(universe_id,station_id,recipe_id)
) STRICT;

CREATE TABLE logistics_metrics (
  universe_id TEXT NOT NULL REFERENCES universes,
  metric_epoch_ns INTEGER NOT NULL CHECK(metric_epoch_ns>=0),
  region_id TEXT NOT NULL,
  stockouts_count INTEGER NOT NULL DEFAULT 0 CHECK(stockouts_count>=0),
  contracts_generated INTEGER NOT NULL DEFAULT 0 CHECK(contracts_generated>=0),
  contracts_completed INTEGER NOT NULL DEFAULT 0 CHECK(contracts_completed>=0),
  contracts_failed INTEGER NOT NULL DEFAULT 0 CHECK(contracts_failed>=0),
  npc_dispatches INTEGER NOT NULL DEFAULT 0 CHECK(npc_dispatches>=0),
  route_revalidations_failed INTEGER NOT NULL DEFAULT 0 CHECK(route_revalidations_failed>=0),
  total_wait_s REAL NOT NULL DEFAULT 0.0 CHECK(total_wait_s>=0.0),
  phantom_replenishments INTEGER NOT NULL DEFAULT 0 CHECK(phantom_replenishments>=0),
  report_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(report_json)),
  PRIMARY KEY(universe_id,region_id)
) STRICT;
"""

MIGRATIONS: tuple[tuple[int, str, str], ...] = (
    (1, "core_universe_entities_auth_kinematics", MIGRATION_1_SQL),
    (2, "plans_commands_events_outbox_economy_recovery", MIGRATION_2_SQL),
    (3, "pu10_trade_lots_berths_transfers_escrow", MIGRATION_3_SQL),
    (4, "pu11_npc_logistics_recipes_routes", MIGRATION_4_SQL),
)


def migration_checksum(sql: str) -> str:
    return hashlib.sha256(sql.strip().encode("utf-8")).hexdigest()


def configure_connection(conn: sqlite3.Connection) -> None:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = FULL")
    conn.execute("PRAGMA busy_timeout = 5000")


def apply_migrations(conn: sqlite3.Connection) -> dict[str, Any]:
    """Apply all pending numbered checksummed migrations and verify existing checksums."""
    configure_connection(conn)
    # Check if schema_migrations exists yet
    has_tbl = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
    ).fetchone() is not None
    existing: dict[int, str] = {}
    if has_tbl:
        for row in conn.execute("SELECT version, checksum FROM schema_migrations ORDER BY version"):
            existing[int(row["version"])] = str(row["checksum"])

    applied_now: list[int] = []
    for version, desc, sql in MIGRATIONS:
        csum = migration_checksum(sql)
        if version in existing:
            if existing[version] != csum:
                raise ValueError(
                    f"migration_checksum_mismatch:v{version}:stored={existing[version]}!=expected={csum}"
                )
            continue
        with conn:
            conn.executescript(sql)
            # executescript commits implicitly; record migration & user_version atomically
        with conn:
            conn.execute(
                "INSERT INTO schema_migrations(version, applied_utc, checksum, description) VALUES(?,?,?,?)",
                (version, default_utc_iso(), csum, desc),
            )
            conn.execute(f"PRAGMA user_version = {int(version)}")
        applied_now.append(version)

    # Re-enforce pragmas after executescript
    configure_connection(conn)
    return {"schema_version": SCHEMA_VERSION_LATEST, "applied_now": applied_now}
