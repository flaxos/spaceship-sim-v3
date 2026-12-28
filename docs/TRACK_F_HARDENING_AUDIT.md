# Track F Engineering & Hardening Audit (`H-01..H-04`, `v1.0.0`)

Date: `2026-12-26`  
Scope: Commits `c9eec8d..HEAD` (`H-01` `PR #118`, `H-02` `PR #119`, `H-03` `PR #120`) plus `H-04` (`antigravity/h-04-public-hardening-and-v1-release`) covering:
- Persistence & save caching: `flight_lab/universe/storage.py`, `runtime.py`, `registry.py`, `trade.py`
- Timing, propagation & logistics: `flight_lab/universe/ceres_world.py`, `scheduler.py`, `ephemeris.py`, `npc_logistics.py`
- Auth, invitations, public hardening & CLI: `flight_lab/universe/auth.py`, `gateway_v2.py`, `universe_cli.py`
- Web cockpit & CSP: `web_cockpit/universe.html`, `web_cockpit/js/pages/universe.js`, `web_cockpit/creator.html`, `web_cockpit/js/uat_feedback_creator_init.js`
- CI & ops docs: `.github/workflows/ci.yml`, `docs/persistent/PU_OPERATIONS_RUNBOOK.md`

> [!IMPORTANT]
> **Evidence Separation (`AGENTS.md`):** This document records an **automated engineering & independent read-only subagent audit** paired with automated unit/integration/CDP verification. It does **not** constitute external human UAT play acceptance, physical hardware/joystick testing, or an external GPT-6.2 Astra sign-off.

---

## Findings Remediated in `H-04`

| Severity | Area | Finding | Fix Applied |
| --- | --- | --- | --- |
| **HIGH** | `trade.py`, `storage.py`, `ceres_world.py` | `sync_to_sqlite()` mutated `_sql_ledger_hwm` and `_sql_row_cache` inside the open SQLite transaction before `COMMIT`; any outer rollback would permanently poison caches and skip rolled-back ledger/contract/lot/job/escrow rows. | Added `defer_cache_commit=True` staging with `finalize_sqlite_commit()` / `discard_sqlite_commit()` invoked via `UniverseStore._post_commit_save_hook` (post-`COMMIT`) and `_rollback_save_hook` (post-`ROLLBACK`). |
| **HIGH** | `gateway_v2.py` | `_ws_ip_counts[client_ip]` was incremented before `try/finally`; non-ASCII `Sec-WebSocket-Key` or TCP drop during handshake/hello leaked the slot permanently, eventually returning `429`. | Wrapped key validation (`isascii()`), `101` handshake, and initial Wire v4 hello inside the single `try ... finally` block that always decrements/pops `_ws_ip_counts`. |
| **HIGH** | `trade.py` | `ctr_cache` omitted `(loaded_minor, delivered_minor)` (mutated without bumping `revision`) and `job_cache` omitted `remainder_minor` (mutated when `delta == 0`). | Added `(int(ctr.loaded_minor), int(ctr.delivered_minor))` to `ctr_cache`, `lot.wreck_id` to `lot_cache`, and `round(float(job.remainder_minor), 9)` to `job_cache`. |
| **HIGH** | `auth.py` | Pre-fix `redeem_invitation()` called `create_account()` (committed) before `UPDATE invitations`, risking orphan `accounts`/`membership` rows on race loss. | Moved `INSERT INTO accounts`, `INSERT INTO membership`, and conditional `UPDATE invitations ... WHERE redeemed_by IS NULL AND revoked_utc IS NULL` into one `BEGIN IMMEDIATE ... COMMIT` transaction; rolls back cleanly on `cur.rowcount != 1`. Verified with deterministic race simulation test. |
| **MEDIUM** | `gateway_v2.py`, `PU_OPERATIONS_RUNBOOK.md` | `_client_ip()` took leftmost `X-Forwarded-For` hop, allowing rate-limit/WS-cap spoofing behind appending proxies. | Walk `X-Forwarded-For` **right-to-left**, validating via `ipaddress.ip_address()`, returning the first valid hop not in `trusted_proxies`. |
| **MEDIUM** | `gateway_v2.py` | WebSocket `auth` frames bypassed `auth_rate_limit_per_min`, and unauth HTTP `POST` triggered double PBKDF2 before checking `_auth_hits`. | Added non-recording peek before PBKDF2 on both HTTP `POST` and WS `auth`, reused resolved `principal` in `_dispatch_http(..., pre_authed=...)`, and recorded failed WS `auth` attempts in `_auth_hits` (`4429`). |
| **MEDIUM** | `gateway_v2.py` | Unauth `POST /api/v2/uat/feedback` bypassed the `16 KiB` unauth `POST` cap under `public_hardening`; `frame-ancestors` stayed `'self'` while `X-Frame-Options` was `DENY`; `Transfer-Encoding` was accepted. | Collapsed `POST` body cap logic so all unauth `POST`s under `public_hardening` cap at `16 KiB` (`413`); aligned CSP `frame-ancestors 'none'` with `DENY`; rejected `Transfer-Encoding` with `400`. |
| **MEDIUM** | `universe.js` | `puModalConnectBtn` / `puRedeemInviteBtn` did not clear stale `adminToken` (or `savedRoles` on invite), and invite modal closed even when `authRejected` became true. | Cleared `adminToken` / `STORAGE_ADMIN_KEY` + refreshed admin pill (`savedRoles` cleared on invite), guarded `$("puAuthModal")?.close()` with `if (!authRejected)`. |
| **MEDIUM** | `ceres_world.py` | `advance_to()` `finally` flushed deferred saves even after mid-step exceptions (risking partial state commit) and cleared `_deferred_persist_dirty` before `persist()` succeeded. | Tracked `step_succeeded` flag; auto-flush runs only on normal exit and clears `_deferred_persist_dirty` only after `persist()` returns. |
| **MEDIUM** | `scheduler.py`, `npc_logistics.py` | 50 km heliocentric conic budget checked bare `ship_id.startswith("npc_")`, unintentionally matching hostile `npc_raider_ambush_` / `npc_blockade_` craft. | Added explicit `HybridShipNode.is_background_logistics: bool = False`, set `True` only on background freighters created by `npc_logistics.py`. |
| **LOW** | `auth.py`, `gateway_v2.py`, `universe_cli.py`, `storage.py`, `universe.js` | `revoke_invitation` missing `rowcount`/`revoked_utc IS NULL`; admin invite endpoints missing pre-create `ship_id`/`crew_roles` validation and strict `revoke` ID check; `redeem-invite` type checks & grant cleanup; strict ASCII `Content-Length` + conflicting duplicate check; `rotate_backups` `universe_id` validation, symlink exclusion & never pruning `dst`; `read_only=True` URI percent-encoding; clearing invite inputs on sign-out. | All remediated across `auth.py`, `gateway_v2.py`, `universe_cli.py`, `storage.py`, and `universe.js`. |

## Deferred / Informational Observations (Non-Blocking)
- `universe.js` WS reconnect backoff & busy-button sweeps (**Remediated in `ADR-168`):** `scheduleWsReconnect()` now applies ±20% randomized jitter, halts blind retries on `4401`/`4403` auth rejection, elevates rate-limit backoff (`10–30 s`) on `4429`/`429`, and `runGuardedBtn()`/`sweepStaleBusyButtons()` honor per-request `data-pu-busy-timeout` deadlines.
- `create-invite --url` transmits admin bearer tokens over plain HTTP if an operator passes a remote `http://` URL; runbook documents HTTPS reverse proxy for remote deployments.
- `upgrade-check` leaves source `.db` SHA-256 unchanged via SQLite `mode=ro` + temp copy; WAL coordination still requires read/shm access on the DB directory.
- `tests/test_pu11_npc_logistics.py` and `tests/test_pu38_soak_hardening_and_remote_ux.py` run locally (and pass) outside the lightweight GitHub Actions stdlib suite to keep PR CI well under 2 minutes; `tests/test_h04_public_hardening_and_invites.py` is included in CI (non-CDP checks run on Linux runners, CDP test skips cleanly when Chromium is absent).

## Invariants Verified Clean
- **Save-hash parity & cache hygiene:** `copy_data=False` export never mutates shared runtime dicts; `_persisted_ship_state_cache`, `_persisted_event_ids`, and `_persisted_event_seq_hwm` update strictly post-`COMMIT` and clear on `reset_universe_data()`; `trade.py` caches now update strictly post-`COMMIT`.
- **60 Hz / hybrid exit determinism:** `_has_live_60hz_work()` covers disconnected sessions, projectiles, salvos, countermeasures, probes, jammers, DC, watch officers, attached tethers, queued/accepted C2 orders, active `weapons_hot_until_ns`/`sensor_ping_until_ns`, armed pilot, non-`MANUAL` assist, and ship salvos; `npc_logistics` 50 km budget applies strictly via `is_background_logistics=True`.
- **Bounded caches:** `_primary_pos_cache` clears at `4096` entries (`ephemeris.py`); `_unmatched_ctr_until` prunes expired entries above `256` (`npc_logistics.py`); `pu_invite_grants[invite_id]` is popped upon redemption.
- **Security & XSS hygiene:** Admin-only `/api/v2/admin/invites*` routes never expose raw codes or `code_hash`; Web UI scrubs `#token=`/`?token=`/`admin_token=` via `history.replaceState` and renders auth/invite status strictly via `.textContent` (zero unsafe HTML sinks); `creator.html` satisfies strict CSP `script-src 'self'`.
- **Backups & upgrades:** `rotate_backups()` verifies new online backup via `verify_backup()` before pruning and removes failed `dst` without touching existing backups; `upgrade-check` migrates strictly on an isolated temporary copy.
