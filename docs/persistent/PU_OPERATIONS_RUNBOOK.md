# Persistent Universe Operations Runbook (PU-12 · Gate G7)

Reference implementation: [universe_cli.py](../../flight_lab/universe_cli.py), [dedicated.py](../../flight_lab/dedicated.py), [gateway_v2.py](../../flight_lab/universe/gateway_v2.py), [storage.py](../../flight_lab/universe/storage.py), [recovery.py](../../flight_lab/universe/recovery.py), [auth.py](../../flight_lab/universe/auth.py), [README.md](../../README.md).

## 1. Prerequisites & Host Capacity
- Python 3.12+ (standard library only; zero tracked runtime dependencies).
- Godot 4.4+ for desktop clients (`GODOT=/home/flax/bin/godot` if not on `$PATH`).
- Storage headroom: SQLite WAL persistence rejects writes (`StorageBudgetError`) whenever free disk headroom drops below `min_free_bytes` (default `8 MiB`; provision at least `500 MiB`–`2 GiB` for long-running Sol DB + checkpoints + online backups).
- Single-writer ownership: `UniverseStore` acquires `fcntl.flock(LOCK_EX | LOCK_NB)` on `<db>.lock`. Never start two writers on the same DB (`SingleWriterLockError`).

## 2. Create, Invite & Token Management
Initialize a persistent Sol universe (with `105` autonomous NPC freighters and 35 Sol facilities) or Ceres starter sector, writing initial hashed credentials (`0600`) to JSON:

```sh
python3 -m flight_lab.universe_cli create \
  --db ~/.local/share/spaceship-sim-v3/pu/sol_pu.db \
  --catalogue sol \
  --out-tokens ~/.local/share/spaceship-sim-v3/pu/ceres_tokens.json
chmod 600 ~/.local/share/spaceship-sim-v3/pu/ceres_tokens.json
```

All bearer secrets are stored ONLY as `pbkdf2_sha256` hashes (`120,000` iterations) in SQLite. Never commit `ceres_tokens.json` or paste bearer tokens into shell URLs stored in logs/history (the Web UI reads `#token=...` URL fragments and clears `window.location.hash` immediately).

### Inviting Additional Crew Members
Issue single-use invite codes (`AuthService.create_invitation`) from `acc_admin` and redeem them once (`redeem_invitation`), storing only SHA-256 invite hashes in `invitations`. Grant ship-scoped roles (`CAPTAIN`, `HELM`, `ENGINEERING`, `OPS`, `TACTICAL`, `NAVIGATION`, `LOGISTICS`, `OBSERVER`) via `/api/v2/ships/{ship_id}/grants` and revoke immediately via `DELETE /api/v2/ships/{ship_id}/grants/{grant_id}` (auto-holding dependent active flight plans).

### Rotating Compromised Credentials
- **While the server is live:**
  ```sh
  python3 -m flight_lab.universe_cli rotate-token \
    --url http://127.0.0.1:8770 \
    --admin-token "$PU_ADMIN_TOKEN" \
    --account acc_captain \
    --tokens ~/.local/share/spaceship-sim-v3/pu/ceres_tokens.json
  ```
  Or call `POST /api/v2/admin/tokens/rotate` with `{"account_id": "acc_captain"}`. Active WebSocket connections for that account immediately receive `session_revoked` (close code `4401`) and old REST bearer tokens immediately return HTTP `401`.
- **While the server is stopped:**
  ```sh
  python3 -m flight_lab.universe_cli rotate-token \
    --db ~/.local/share/spaceship-sim-v3/pu/sol_pu.db \
    --account acc_captain \
    --tokens ~/.local/share/spaceship-sim-v3/pu/ceres_tokens.json
  ```

## 3. Running, Stopping & Monitoring the Server
Loopback is the default (`127.0.0.1`). Pass `--bind 0.0.0.0` explicitly only on trusted LANs.

```sh
# Foreground serve (direct or via dedicated.py --universe-db)
python3 -m flight_lab.universe_cli serve --db ./sol_pu.db --port 8770 --rate 4
# Equivalent wrapper:
python3 -m flight_lab.dedicated --universe-db ./sol_pu.db --port 8770

# Background quickstart / inspect / clean shutdown
make universe ARGS="--catalogue sol --port 8770"
python3 -m flight_lab.universe_cli discover --url http://127.0.0.1:8770
make universe-stop
```

### Health, Readiness & Operational Metrics
- `GET /health` -> HTTP `200` liveness without world/account leaks.
- `GET /ready` -> HTTP `200` (`{"ready": true}`) when `READY`/`RUNNING`; HTTP `503` during `PAUSED`, `RECOVERY_REQUIRED`, `PREVIEW`, `RECOVERING`, or `QUARANTINED`.
- `GET /api/v2/admin/metrics` (admin bearer token required -> `403` for members) -> structured JSON containing:
  - `clock` (`sim_time_ns`, shared `rate_num`/`rate_den`, `debt_s`),
  - `storage` (`db_bytes`, `wal_bytes`, `free_bytes`, `low_headroom`, `schema_version`, `checkpoint_age_s`, `save_latency_ms` `p50`/`p95`/`p99`/`max`, `last_backup`),
  - `ships` (`by_fidelity`, `active_powered`, `manual_watchdogs`) & `promotions.reasons`,
  - `planner_latency_ms`, `sessions` (`ws_connected`, `ws_subscriptions`, `outbox_seq`), `denial_counts` (`401`/`403`/`404`/`409`/`503`),
  - `ledger.ok` (`phantom_replenishments == 0`) & `logistics`,
  - `alerts` (raises `STORAGE_HEADROOM_LOW`, `CLOCK_DEBT_HIGH`, `LEDGER_MISMATCH`, `REFUEL_CHAIN_BROKEN`, `LIFECYCLE_*`).

## 4. Backups & Verified Restore
Run consistent SQLite online backups using the SQLite Backup API while the DB is idle or live:

```sh
python3 -m flight_lab.universe_cli backup \
  --db ./sol_pu.db \
  --dest ./backups/sol_pu_$(date -u +%Y%m%dT%H%M%SZ).db \
  --verify
```

`--verify` opens the destination file in an isolated read-only `UniverseStore` (`PRAGMA integrity_check`, schema checksum validation, `catalogue_hash` check, and `canonical_state_hash()` check). To restore from a verified backup: stop the running server (`make universe-stop` or `SIGTERM`), move the failed `.db`/`.db-wal`/`.db-shm` aside for post-mortem inspection, copy the verified backup to `.db`, and start the server cleanly.

## 5. Crash & Outage Recovery (`RECOVERY_REQUIRED`)
Unclean exits (`SIGKILL`, power loss) leave `clean_shutdown=0`, booting the DB into `RECOVERY_REQUIRED` (`/ready` returns `503`) without silently forwarding ships or corrupting wall time.
1. Inspect outage duration and backward-clock detection:
   ```sh
   python3 -m flight_lab.universe_cli status --db ./sol_pu.db
   # or GET /api/v2/admin/recovery on a running server waiting for recovery
   ```
2. Preview **`FREEZE`** (resume from committed `sim_time_ns` with zero elapsed outage propagation) or explicit **`ADVANCE`** (`--duration-s <sec>`) in isolation:
   ```sh
   python3 -m flight_lab.universe_cli recovery --db ./sol_pu.db --mode freeze
   python3 -m flight_lab.universe_cli recovery --db ./sol_pu.db --mode advance --duration-s 1800
   ```
   *(If `backward_clock_detected` is true, explicit `--duration-s` / `duration_ns` is mandatory.)*
3. Commit recovery (`--commit`, or `POST /api/v2/admin/recovery/commit` with `preview_hash`). This bumps `generation`, assigns a fresh `epoch`, writes return-after-absence summaries cleanly, and transitions to `READY`.

## 6. Catalogue Upgrade & Rollback
Create a verified pre-migration backup automatically while upgrading `pu-sol-ceres-v1` -> `pu-sol-system-v1`:

```sh
python3 -m flight_lab.universe_cli migrate \
  --db ./ceres_pu.db \
  --to sol \
  --backup ./backups/pre_sol_upgrade.db
```

The command verifies the backup before mutating, checks all docked/in-flight ship & active plan references against the target catalogue, and preserves depots and ships atomically. **Rollback procedure:** stop the server, restore `./backups/pre_sol_upgrade.db` cleanly (removing stale `-wal`/`-shm` sidecars of the post-migration DB), verify with `status --db`, and restart.

## 7. Troubleshooting Fault States
| Symptom / Error | Meaning & Diagnosis | Safe Operator Action |
|---|---|---|
| `SingleWriterLockError` | Another writer holds `<db>.lock` (`flock`) | Inspect lock PID (`cat <db>.lock`); use live HTTP admin endpoints or stop existing server before offline CLI writes. |
| `StorageBudgetError` | Free disk headroom `< min_free_bytes` (`8 MiB`) | Free disk space before further writes or backups; confirm `low_headroom: false` in `status`/`metrics`. |
| `DatabaseQuarantineError` | Failed `PRAGMA integrity_check`, migration SHA-256 tamper check, `payload_hash` check, or `catalogue_hash` mismatch | Do NOT bypass quarantine. Preserve failing DB for forensics and restore from the latest `--verify` backup. |
| `LEDGER_MISMATCH` in `/api/v2/admin/metrics` | Conservation / escrow invariant check reported mismatch | Pause universe (`POST /api/v2/admin/clock` `action="pause"`), inspect `trade.reconcile_ledger()`, retain backup & DB logs before resuming. |
| HTTP `401` / WS close `4401` | Token expired, rotated, or mismatched against DB | Reload freshly exported `ceres_tokens.json` in Godot/Web **LOAD TOKENS** or ask Admin to re-issue/rotate credential. |
