-- Spaceship V3 PU-1.0: executable reference schema, NOT a production migration.
-- Application must validate finite vectors, JSON payload schemas, cross-row
-- invariants, event ordering, permissions, conservation and catalogue ancestry.
-- SQLite 3.37+ (STRICT). Initialise an empty local database only.
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = FULL;
PRAGMA busy_timeout = 5000;
BEGIN IMMEDIATE;
CREATE TABLE schema_migrations (
  version INTEGER PRIMARY KEY, applied_utc TEXT NOT NULL, checksum TEXT NOT NULL
) STRICT;
CREATE TABLE universes (
  universe_id TEXT PRIMARY KEY, name TEXT NOT NULL, seed INTEGER NOT NULL,
  catalogue_hash TEXT NOT NULL, model_version TEXT NOT NULL, ephemeris_epoch TEXT NOT NULL,
  sim_time_ns INTEGER NOT NULL DEFAULT 0 CHECK(sim_time_ns>=0),
  rate_num INTEGER NOT NULL DEFAULT 1 CHECK(rate_num>=0),
  rate_den INTEGER NOT NULL DEFAULT 1 CHECK(rate_den>0),
  revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),
  event_seq INTEGER NOT NULL DEFAULT 0 CHECK(event_seq>=0),
  lifecycle TEXT NOT NULL CHECK(lifecycle IN ('NEW','INITIALISING','READY','RUNNING','PAUSED','STOPPING','STOPPED','RECOVERY_REQUIRED','PREVIEW','RECOVERING','QUARANTINED')),
  last_wall_utc TEXT, clean_shutdown INTEGER NOT NULL DEFAULT 0 CHECK(clean_shutdown IN(0,1)),
  config_json TEXT NOT NULL CHECK(json_valid(config_json))
) STRICT;
CREATE TABLE celestial_bodies (
  universe_id TEXT NOT NULL REFERENCES universes, body_id TEXT NOT NULL,
  parent_id TEXT, name TEXT NOT NULL, gm_m3_s2 REAL NOT NULL CHECK(gm_m3_s2>0),
  radius_m REAL NOT NULL CHECK(radius_m>0), frame_id TEXT NOT NULL,
  ephemeris_json TEXT NOT NULL CHECK(json_valid(ephemeris_json)), source TEXT NOT NULL,
  PRIMARY KEY(universe_id,body_id),
  FOREIGN KEY(universe_id,parent_id) REFERENCES celestial_bodies(universe_id,body_id) DEFERRABLE INITIALLY DEFERRED,
  CHECK(parent_id IS NULL OR parent_id<>body_id)
) STRICT;
CREATE TABLE accounts (
  account_id TEXT PRIMARY KEY, display_name TEXT NOT NULL, credential_hash TEXT,
  created_utc TEXT NOT NULL, revoked_utc TEXT
) STRICT;
CREATE TABLE membership (
  universe_id TEXT NOT NULL REFERENCES universes, account_id TEXT NOT NULL REFERENCES accounts,
  role TEXT NOT NULL CHECK(role IN('MEMBER','ADMIN')), revoked_utc TEXT,
  PRIMARY KEY(universe_id,account_id)
) STRICT;
CREATE TABLE entities (
  universe_id TEXT NOT NULL REFERENCES universes, entity_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN('SHIP','STATION','WRECK','PROJECTILE','COUNTERMEASURE','SALVAGE','OTHER')),
  lifecycle TEXT NOT NULL CHECK(lifecycle IN('ACTIVE','DESTROYED','RETIRED')),
  faction TEXT, created_ns INTEGER NOT NULL CHECK(created_ns>=0), destroyed_ns INTEGER,
  revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),
  manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)),
  PRIMARY KEY(universe_id,entity_id), CHECK(destroyed_ns IS NULL OR destroyed_ns>=created_ns)
) STRICT;
CREATE TABLE ships (
  universe_id TEXT NOT NULL, ship_id TEXT NOT NULL,
  owner_account_id TEXT, hull_id TEXT NOT NULL, loadout_id TEXT NOT NULL, drive_profile TEXT NOT NULL,
  PRIMARY KEY(universe_id,ship_id),
  FOREIGN KEY(universe_id,ship_id) REFERENCES entities(universe_id,entity_id),
  FOREIGN KEY(universe_id,owner_account_id) REFERENCES membership(universe_id,account_id)
) STRICT;
CREATE TABLE crew_grants (
  universe_id TEXT NOT NULL, ship_id TEXT NOT NULL, account_id TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN('CAPTAIN','HELM','NAVIGATION','ENGINEERING','OPS','OBSERVER','LOGISTICS')),
  granted_ns INTEGER NOT NULL CHECK(granted_ns>=0), revoked_ns INTEGER,
  PRIMARY KEY(universe_id,ship_id,account_id,role),
  FOREIGN KEY(universe_id,ship_id) REFERENCES ships,
  FOREIGN KEY(universe_id,account_id) REFERENCES membership,
  CHECK(revoked_ns IS NULL OR revoked_ns>=granted_ns)
) STRICT;
CREATE TABLE kinematics (
  universe_id TEXT NOT NULL, entity_id TEXT NOT NULL, epoch_ns INTEGER NOT NULL CHECK(epoch_ns>=0),
  frame_id TEXT NOT NULL, frame_revision INTEGER NOT NULL CHECK(frame_revision>=0),
  rx_m REAL NOT NULL, ry_m REAL NOT NULL, rz_m REAL NOT NULL,
  vx_mps REAL NOT NULL, vy_mps REAL NOT NULL, vz_mps REAL NOT NULL,
  qw REAL NOT NULL, qx REAL NOT NULL, qy REAL NOT NULL, qz REAL NOT NULL,
  wx_rad_s REAL NOT NULL, wy_rad_s REAL NOT NULL, wz_rad_s REAL NOT NULL,
  fidelity TEXT NOT NULL CHECK(fidelity IN('ACTIVE','POWERED','COAST_ANALYTIC','COAST_NUMERIC','DOCKED','DESTROYED')),
  propagator_json TEXT NOT NULL CHECK(json_valid(propagator_json)),
  PRIMARY KEY(universe_id,entity_id), FOREIGN KEY(universe_id,entity_id) REFERENCES entities,
  CHECK(abs(qw*qw+qx*qx+qy*qy+qz*qz-1.0)<0.000001)
) STRICT;
CREATE TABLE ship_state (
  universe_id TEXT NOT NULL, ship_id TEXT NOT NULL, epoch_ns INTEGER NOT NULL CHECK(epoch_ns>=0),
  format_version INTEGER NOT NULL CHECK(format_version>0),
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)), payload_hash TEXT NOT NULL,
  PRIMARY KEY(universe_id,ship_id), FOREIGN KEY(universe_id,ship_id) REFERENCES ships
) STRICT;
CREATE TABLE stations (
  universe_id TEXT NOT NULL, station_id TEXT NOT NULL, parent_body_id TEXT,
  public_name TEXT NOT NULL, published INTEGER NOT NULL CHECK(published IN(0,1)),
  services_json TEXT NOT NULL CHECK(json_valid(services_json)),
  PRIMARY KEY(universe_id,station_id), FOREIGN KEY(universe_id,station_id) REFERENCES entities,
  FOREIGN KEY(universe_id,parent_body_id) REFERENCES celestial_bodies
) STRICT;
CREATE TABLE berths (
  universe_id TEXT NOT NULL, station_id TEXT NOT NULL, berth_id TEXT NOT NULL,
  occupant_ship_id TEXT, port_json TEXT NOT NULL CHECK(json_valid(port_json)),
  PRIMARY KEY(universe_id,station_id,berth_id), FOREIGN KEY(universe_id,station_id) REFERENCES stations,
  FOREIGN KEY(universe_id,occupant_ship_id) REFERENCES ships,
  UNIQUE(universe_id,occupant_ship_id)
) STRICT;
CREATE TABLE standing_orders (
  universe_id TEXT NOT NULL, ship_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
  approved_by TEXT REFERENCES accounts, approved_ns INTEGER NOT NULL CHECK(approved_ns>=0),
  policy_json TEXT NOT NULL CHECK(json_valid(policy_json)),
  PRIMARY KEY(universe_id,ship_id,revision), FOREIGN KEY(universe_id,ship_id) REFERENCES ships
) STRICT;
CREATE TABLE flight_plans (
  universe_id TEXT NOT NULL, plan_id TEXT NOT NULL, ship_id TEXT NOT NULL,
  revision INTEGER NOT NULL CHECK(revision>0), candidate_hash TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN('DRAFT','SOLVING','PROPOSED','APPROVED','QUEUED','EXECUTING','HOLDING','COMPLETED','REJECTED','ABORTED','FAILED','SUPERSEDED','EXPIRED')),
  approved_by TEXT REFERENCES accounts, approved_ns INTEGER, order_revision INTEGER,
  validity_ns INTEGER, request_json TEXT NOT NULL CHECK(json_valid(request_json)),
  authority_json TEXT NOT NULL CHECK(json_valid(authority_json)),
  PRIMARY KEY(universe_id,plan_id), FOREIGN KEY(universe_id,ship_id) REFERENCES ships,
  FOREIGN KEY(universe_id,ship_id,order_revision) REFERENCES standing_orders
) STRICT;
CREATE UNIQUE INDEX one_active_plan ON flight_plans(universe_id,ship_id)
  WHERE status IN('APPROVED','QUEUED','EXECUTING','HOLDING');
CREATE TABLE manoeuvres (
  universe_id TEXT NOT NULL, plan_id TEXT NOT NULL, sequence INTEGER NOT NULL CHECK(sequence>=0),
  manoeuvre_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN('ALIGN','BURN','COAST','CORRECT','INSERT','RENDEZVOUS','DOCK','HOLD')),
  earliest_ns INTEGER NOT NULL CHECK(earliest_ns>=0), latest_ns INTEGER NOT NULL,
  definition_json TEXT NOT NULL CHECK(json_valid(definition_json)),
  PRIMARY KEY(universe_id,plan_id,sequence), UNIQUE(universe_id,manoeuvre_id),
  FOREIGN KEY(universe_id,plan_id) REFERENCES flight_plans, CHECK(latest_ns>=earliest_ns)
) STRICT;
CREATE TABLE plan_progress (
  universe_id TEXT NOT NULL, plan_id TEXT NOT NULL, sequence INTEGER NOT NULL,
  phase TEXT NOT NULL, last_epoch_ns INTEGER NOT NULL CHECK(last_epoch_ns>=0),
  started_ns INTEGER, delivered_impulse_n_s REAL NOT NULL DEFAULT 0 CHECK(delivered_impulse_n_s>=0),
  consumed_propellant_kg REAL NOT NULL DEFAULT 0 CHECK(consumed_propellant_kg>=0),
  controller_json TEXT NOT NULL CHECK(json_valid(controller_json)),
  PRIMARY KEY(universe_id,plan_id), FOREIGN KEY(universe_id,plan_id,sequence) REFERENCES manoeuvres
) STRICT;
CREATE TABLE commands (
  universe_id TEXT NOT NULL REFERENCES universes, principal_id TEXT NOT NULL, command_id TEXT NOT NULL,
  payload_hash TEXT NOT NULL, payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  received_utc TEXT NOT NULL, effective_ns INTEGER, aggregate_revision INTEGER,
  outcome_json TEXT NOT NULL CHECK(json_valid(outcome_json)),
  PRIMARY KEY(universe_id,principal_id,command_id)
) STRICT;
CREATE TABLE events (
  universe_id TEXT NOT NULL REFERENCES universes, event_seq INTEGER NOT NULL CHECK(event_seq>0),
  event_id TEXT NOT NULL, effective_ns INTEGER NOT NULL CHECK(effective_ns>=0), priority INTEGER NOT NULL,
  entity_id TEXT, principal_id TEXT, command_id TEXT, kind TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  PRIMARY KEY(universe_id,event_seq), UNIQUE(universe_id,event_id),
  FOREIGN KEY(universe_id,entity_id) REFERENCES entities,
  FOREIGN KEY(universe_id,principal_id,command_id) REFERENCES commands,
  CHECK((principal_id IS NULL)=(command_id IS NULL))
) STRICT;
CREATE INDEX event_time_idx ON events(universe_id,effective_ns,priority,event_seq);
CREATE TABLE scheduled_events (
  universe_id TEXT NOT NULL REFERENCES universes, event_id TEXT NOT NULL,
  due_ns INTEGER NOT NULL CHECK(due_ns>=0), priority INTEGER NOT NULL, entity_id TEXT,
  kind TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN('PENDING','APPLIED','CANCELLED')),
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  PRIMARY KEY(universe_id,event_id), FOREIGN KEY(universe_id,entity_id) REFERENCES entities
) STRICT;
CREATE INDEX scheduled_due_idx ON scheduled_events(universe_id,due_ns,priority,entity_id,event_id) WHERE status='PENDING';
CREATE TABLE commodities (
  universe_id TEXT NOT NULL REFERENCES universes, commodity_id TEXT NOT NULL, name TEXT NOT NULL,
  unit TEXT NOT NULL, kg_per_minor_unit REAL NOT NULL CHECK(kg_per_minor_unit>=0),
  PRIMARY KEY(universe_id,commodity_id)
) STRICT;
CREATE TABLE inventory (
  universe_id TEXT NOT NULL, entity_id TEXT NOT NULL, commodity_id TEXT NOT NULL,
  quantity_minor INTEGER NOT NULL CHECK(quantity_minor>=0), capacity_minor INTEGER NOT NULL CHECK(capacity_minor>=quantity_minor),
  PRIMARY KEY(universe_id,entity_id,commodity_id), FOREIGN KEY(universe_id,entity_id) REFERENCES entities,
  FOREIGN KEY(universe_id,commodity_id) REFERENCES commodities
) STRICT;
CREATE TABLE reservations (
  universe_id TEXT NOT NULL, reservation_id TEXT NOT NULL, entity_id TEXT NOT NULL, commodity_id TEXT NOT NULL,
  direction TEXT NOT NULL CHECK(direction IN('OUT','IN')), quantity_minor INTEGER NOT NULL CHECK(quantity_minor>0),
  expires_ns INTEGER NOT NULL CHECK(expires_ns>=0), status TEXT NOT NULL CHECK(status IN('ACTIVE','CONSUMED','RELEASED','EXPIRED')),
  PRIMARY KEY(universe_id,reservation_id), FOREIGN KEY(universe_id,entity_id,commodity_id) REFERENCES inventory
) STRICT;
CREATE INDEX active_reservations ON reservations(universe_id,entity_id,commodity_id,direction) WHERE status='ACTIVE';
CREATE TABLE commodity_ledger (
  universe_id TEXT NOT NULL, movement_id TEXT NOT NULL, event_seq INTEGER NOT NULL, commodity_id TEXT NOT NULL,
  source_entity_id TEXT, dest_entity_id TEXT, quantity_minor INTEGER NOT NULL CHECK(quantity_minor>0),
  reason TEXT NOT NULL, PRIMARY KEY(universe_id,movement_id),
  FOREIGN KEY(universe_id,event_seq) REFERENCES events,
  FOREIGN KEY(universe_id,source_entity_id,commodity_id) REFERENCES inventory,
  FOREIGN KEY(universe_id,dest_entity_id,commodity_id) REFERENCES inventory,
  CHECK(source_entity_id IS NOT NULL OR dest_entity_id IS NOT NULL),
  CHECK(source_entity_id IS NULL OR dest_entity_id IS NULL OR source_entity_id<>dest_entity_id)
) STRICT;
CREATE TABLE wallets (
  universe_id TEXT NOT NULL REFERENCES universes, wallet_id TEXT NOT NULL,
  owner_account_id TEXT REFERENCES accounts, owner_entity_id TEXT,
  balance_minor INTEGER NOT NULL CHECK(balance_minor>=0),
  PRIMARY KEY(universe_id,wallet_id), FOREIGN KEY(universe_id,owner_entity_id) REFERENCES entities
) STRICT;
CREATE TABLE money_ledger (
  universe_id TEXT NOT NULL, settlement_id TEXT NOT NULL, event_seq INTEGER NOT NULL,
  debit_wallet TEXT, credit_wallet TEXT, amount_minor INTEGER NOT NULL CHECK(amount_minor>0), reason TEXT NOT NULL,
  PRIMARY KEY(universe_id,settlement_id), FOREIGN KEY(universe_id,event_seq) REFERENCES events,
  FOREIGN KEY(universe_id,debit_wallet) REFERENCES wallets,
  FOREIGN KEY(universe_id,credit_wallet) REFERENCES wallets,
  CHECK(debit_wallet IS NOT NULL OR credit_wallet IS NOT NULL),
  CHECK(debit_wallet IS NULL OR credit_wallet IS NULL OR debit_wallet<>credit_wallet)
) STRICT;
CREATE TABLE contracts (
  universe_id TEXT NOT NULL REFERENCES universes, contract_id TEXT NOT NULL,
  source_station_id TEXT, dest_station_id TEXT, assigned_ship_id TEXT,
  status TEXT NOT NULL CHECK(status IN('OFFERED','RESERVED','ACCEPTED','IN_PROGRESS','COMPLETED','FAILED','EXPIRED','CANCELLED')),
  deadline_ns INTEGER, reward_minor INTEGER NOT NULL CHECK(reward_minor>=0), revision INTEGER NOT NULL CHECK(revision>0),
  objective_json TEXT NOT NULL CHECK(json_valid(objective_json)),
  PRIMARY KEY(universe_id,contract_id), FOREIGN KEY(universe_id,source_station_id) REFERENCES stations,
  FOREIGN KEY(universe_id,dest_station_id) REFERENCES stations, FOREIGN KEY(universe_id,assigned_ship_id) REFERENCES ships
) STRICT;
CREATE TABLE npc_orders (
  universe_id TEXT NOT NULL, order_id TEXT NOT NULL, ship_id TEXT NOT NULL, contract_id TEXT, plan_id TEXT,
  status TEXT NOT NULL CHECK(status IN('QUEUED','ACTIVE','COMPLETED','FAILED','CANCELLED')),
  payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
  PRIMARY KEY(universe_id,order_id), FOREIGN KEY(universe_id,ship_id) REFERENCES ships,
  FOREIGN KEY(universe_id,contract_id) REFERENCES contracts, FOREIGN KEY(universe_id,plan_id) REFERENCES flight_plans
) STRICT;
CREATE UNIQUE INDEX one_active_npc_order ON npc_orders(universe_id,ship_id) WHERE status='ACTIVE';
CREATE TABLE sensor_tracks (
  universe_id TEXT NOT NULL, observer_ship_id TEXT NOT NULL, track_id TEXT NOT NULL,
  observed_ns INTEGER NOT NULL CHECK(observed_ns>=0), expires_ns INTEGER NOT NULL,
  track_json TEXT NOT NULL CHECK(json_valid(track_json)),
  PRIMARY KEY(universe_id,observer_ship_id,track_id), FOREIGN KEY(universe_id,observer_ship_id) REFERENCES ships,
  CHECK(expires_ns>=observed_ns)
) STRICT;
CREATE TABLE checkpoints (
  universe_id TEXT NOT NULL REFERENCES universes, checkpoint_id TEXT NOT NULL,
  sim_time_ns INTEGER NOT NULL CHECK(sim_time_ns>=0), event_highwater INTEGER NOT NULL CHECK(event_highwater>=0),
  schema_version INTEGER NOT NULL, model_version TEXT NOT NULL, catalogue_hash TEXT NOT NULL,
  payload BLOB NOT NULL, payload_sha256 TEXT NOT NULL, created_utc TEXT NOT NULL,
  PRIMARY KEY(universe_id,checkpoint_id)
) STRICT;
CREATE INDEX checkpoint_latest ON checkpoints(universe_id,sim_time_ns DESC,event_highwater DESC);
CREATE TABLE imports (
  universe_id TEXT NOT NULL REFERENCES universes, source_sha256 TEXT NOT NULL,
  imported_ns INTEGER NOT NULL CHECK(imported_ns>=0), report_json TEXT NOT NULL CHECK(json_valid(report_json)),
  PRIMARY KEY(universe_id,source_sha256)
) STRICT;
-- Production migrations must supply actual version/checksum through the migration runner.
PRAGMA user_version = 1;
COMMIT;
