"""Durable single-writer SQLite WAL store, transactional commands, checkpoints & online backups (PU-03)."""
from __future__ import annotations

from collections import deque
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time
from urllib.parse import quote
import uuid
import zlib
from typing import Any, Callable

from ..fleet import ShipActor
from .clock import default_utc_iso
from .migrations import SCHEMA_VERSION_LATEST, apply_migrations, configure_connection
from .runtime import UniverseRuntime


class SingleWriterLockError(RuntimeError):
    """Raised when a second writer attempts to acquire an already-locked universe database."""


class StorageBudgetError(RuntimeError):
    """Raised when disk free headroom falls below the safe minimum before writing."""


class DatabaseQuarantineError(RuntimeError):
    """Raised when DB integrity, migration checksum, payload hash, or catalogue hash fails validation."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_CANON_ENCODER = json.JSONEncoder(sort_keys=True, separators=(",", ":"), allow_nan=False)


def _canonical_json(obj: Any) -> str:
    return _CANON_ENCODER.encode(obj)


def _canonical_object_bytes(encoded_fields: dict[str, bytes]) -> bytes:
    """Assemble canonical JSON from fields whose values are already encoded."""
    parts = [b"{"]
    separator = b""
    for key in sorted(encoded_fields):
        parts.extend((separator, _canonical_json(key).encode("utf-8"), b":", encoded_fields[key]))
        separator = b","
    parts.append(b"}")
    return b"".join(parts)


class UniverseStore:
    """Single-writer durable SQLite WAL persistence engine for Persistent Universe (ADR-081)."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        min_free_bytes: int = 8 * 1024 * 1024,
        read_only: bool = False,
    ) -> None:
        self.db_path = Path(db_path)
        self.lock_path = Path(f"{self.db_path}.lock")
        self.min_free_bytes = int(min_free_bytes)
        self.read_only = bool(read_only)
        self._lock_fd: int | None = None
        self._conn: sqlite3.Connection | None = None
        self._outbox_seq = 0
        self._before_save_hook: Callable[[UniverseRuntime], None] | None = None
        self._in_tx_save_hook: Callable[[sqlite3.Connection, str, UniverseRuntime], None] | None = None
        self._post_commit_save_hook: Callable[[UniverseRuntime], None] | None = None
        self._rollback_save_hook: Callable[[UniverseRuntime], None] | None = None
        self._persisted_event_ids: set[str] = set()
        self._persisted_event_seq_hwm: dict[str, int] = {}
        self._persisted_ship_state_cache: dict[tuple[str, str], tuple[str, str, int]] = {}
        self.generation = 1
        self.last_save_monotonic_s: float = time.monotonic()
        self._save_latencies_ms: deque[float] = deque(maxlen=128)
        self.last_backup_info: dict[str, Any] | None = None
        self._open()

    def _check_disk_budget(self) -> None:
        target = self.db_path.parent if self.db_path.parent.exists() else Path(".")
        usage = shutil.disk_usage(target)
        if usage.free < self.min_free_bytes:
            raise StorageBudgetError(
                f"insufficient_disk_headroom:free={usage.free}<min={self.min_free_bytes}"
            )

    def _acquire_writer_lock(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            raise SingleWriterLockError(f"universe_db_locked:{self.db_path}") from exc
        os.ftruncate(fd, 0)
        os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        self._lock_fd = fd

    def _open(self) -> None:
        if self.read_only:
            if not self.db_path.exists():
                raise FileNotFoundError(f"missing_universe_db:{self.db_path}")
        else:
            self._check_disk_budget()
            self._acquire_writer_lock()
        try:
            if self.read_only:
                uri = f"file:{quote(str(self.db_path.resolve()), safe='/:')}?mode=ro"
                conn = sqlite3.connect(uri, uri=True, isolation_level=None)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA foreign_keys = ON")
            else:
                conn = sqlite3.connect(str(self.db_path), isolation_level=None)
                configure_connection(conn)
            self._conn = conn
            self._verify_integrity()
            if not self.read_only:
                apply_migrations(conn)
        except Exception as exc:
            self.close()
            if isinstance(exc, (SingleWriterLockError, StorageBudgetError, DatabaseQuarantineError)):
                raise
            raise DatabaseQuarantineError(f"database_open_failed:{exc}") from exc

    def _verify_integrity(self) -> None:
        assert self._conn is not None
        try:
            rows = self._conn.execute("PRAGMA integrity_check").fetchall()
        except sqlite3.DatabaseError as exc:
            raise DatabaseQuarantineError(f"sqlite_corrupt:{exc}") from exc
        if not rows or any(str(r[0]).lower() != "ok" for r in rows):
            raise DatabaseQuarantineError(f"integrity_check_failed:{[r[0] for r in rows]}")

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("store_closed")
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
        if self._lock_fd is not None:
            try:
                fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self._lock_fd)
            except OSError:
                pass
            self._lock_fd = None

    def __enter__(self) -> "UniverseStore":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def save_runtime(
        self,
        runtime: UniverseRuntime,
        *,
        create_checkpoint: bool = True,
        generation: int | None = None,
        clean_shutdown: bool | None = None,
        recovery_choice: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Atomically persist the complete UniverseRuntime state and optional verified checkpoint."""
        if self.read_only:
            raise PermissionError("store_is_read_only")
        self._check_disk_budget()
        gen = int(generation if generation is not None else self.generation)
        self.generation = gen
        uid = runtime.universe_id
        now_utc = runtime.utc_now_fn()
        c_shut = int(runtime.clean_shutdown if clean_shutdown is None else bool(clean_shutdown))
        runtime.clean_shutdown = bool(c_shut)

        if self._before_save_hook is not None:
            self._before_save_hook(runtime)
        t0_save = time.perf_counter()
        bundle = runtime.export_snapshot_bundle(copy_data=False)
        entities_list = bundle["registry"]["entities"]
        ent_json_by_id: dict[str, str] = {}
        ent_json_ordered: list[str] = []
        for ent_d in entities_list:
            eid_s = str(ent_d["entity_id"])
            ej = _canonical_json(ent_d)
            ent_json_by_id[eid_s] = ej
            ent_json_ordered.append(ej)
        registry_bytes = (
            '{"entities":[' + ",".join(ent_json_ordered)
            + '],"universe_seed":' + str(int(bundle["registry"]["universe_seed"])) + "}"
        ).encode("utf-8")
        config_json = _canonical_json(bundle["config"])
        clock_json = _canonical_json(bundle["clock"])

        # Share the canonical field encodings across the database row, state hash and checkpoint.
        shared_top_json: dict[str, bytes] = {"config": config_json.encode("utf-8")}
        for bk, bv in bundle.items():
            if bk in ("registry", "generation", "clean_shutdown", "clock", "config"):
                continue
            shared_top_json[bk] = _canonical_json(bv).encode("utf-8")
        hash_clk = dict(bundle["clock"])
        hash_clk["last_wall_utc"] = ""
        hash_clk["rate_history"] = [
            {**entry, "wall_utc": ""} for entry in hash_clk.get("rate_history", ())
        ]
        hash_top_json = dict(shared_top_json)
        hash_top_json["clean_shutdown"] = b"false"
        hash_top_json["clock"] = _canonical_json(hash_clk).encode("utf-8")
        hash_top_json["registry"] = registry_bytes
        state_hash = _sha256_bytes(_canonical_object_bytes(hash_top_json))
        bundle["generation"] = gen

        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                """
                INSERT INTO universes(
                  universe_id, name, seed, catalogue_hash, model_version, ephemeris_epoch,
                  sim_time_ns, tick_index, rate_num, rate_den, generation, epoch, revision,
                  event_seq, lifecycle, last_wall_utc, clean_shutdown, clock_phase_json,
                  rate_history_json, recovery_choice_json, config_json
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(universe_id) DO UPDATE SET
                  name=excluded.name,
                  catalogue_hash=excluded.catalogue_hash,
                  model_version=excluded.model_version,
                  sim_time_ns=excluded.sim_time_ns,
                  tick_index=excluded.tick_index,
                  rate_num=excluded.rate_num,
                  rate_den=excluded.rate_den,
                  generation=excluded.generation,
                  epoch=excluded.epoch,
                  revision=excluded.revision,
                  event_seq=excluded.event_seq,
                  lifecycle=excluded.lifecycle,
                  last_wall_utc=excluded.last_wall_utc,
                  clean_shutdown=excluded.clean_shutdown,
                  clock_phase_json=excluded.clock_phase_json,
                  rate_history_json=excluded.rate_history_json,
                  recovery_choice_json=excluded.recovery_choice_json,
                  config_json=excluded.config_json
                """,
                (
                    uid,
                    runtime.name,
                    int(runtime.seed),
                    runtime.catalogue_hash,
                    runtime.model_version,
                    runtime.clock.ephemeris_epoch_utc,
                    int(runtime.clock.sim_time_ns),
                    int(runtime.clock.tick_index),
                    int(runtime.clock.rate_num),
                    int(runtime.clock.rate_den),
                    gen,
                    runtime.epoch,
                    int(runtime.revision),
                    int(runtime.event_seq),
                    runtime.lifecycle,
                    now_utc,
                    c_shut,
                    clock_json,
                    _canonical_json(runtime.clock.rate_history),
                    _canonical_json(recovery_choice or {}),
                    config_json,
                ),
            )

            # Persist all entities, ships, kinematics & full ship_state with SHA-256 payload hashes (batched & delta-cached)
            entity_rows: list[tuple[Any, ...]] = []
            ship_rows: list[tuple[Any, ...]] = []
            kin_rows: list[tuple[Any, ...]] = []
            state_rows: list[tuple[Any, ...]] = []
            for rec in runtime.registry.all_records():
                is_ship = rec.kind == "SHIP" and isinstance(rec.actor, ShipActor)
                if is_ship:
                    st_json = ent_json_by_id[rec.entity_id]
                    ep_ns_i = int(rec.epoch_ns)
                    cache_k = (uid, rec.entity_id)
                    cached_st = self._persisted_ship_state_cache.get(cache_k)
                    if cached_st is not None and cached_st[0] == st_json and cached_st[2] == ep_ns_i:
                        continue
                    a = rec.actor
                    ship_rows.append((
                        uid,
                        rec.entity_id,
                        rec.owner_account_id,
                        a.systems.hull_id,
                        a.systems.loadout_id,
                        str(rec.manifest.get("drive_profile", "chemical_high_thrust")),
                    ))
                    pos = a.motion.position
                    vel = a.motion.velocity
                    q = a.motion.q
                    w = a.motion.omega_body
                    kin_rows.append((
                        uid, rec.entity_id, ep_ns_i, rec.frame_id, int(rec.frame_revision),
                        float(pos[0]), float(pos[1]), float(pos[2]),
                        float(vel[0]), float(vel[1]), float(vel[2]),
                        float(q[0]), float(q[1]), float(q[2]), float(q[3]),
                        float(w[0]), float(w[1]), float(w[2]),
                        rec.fidelity,
                        _canonical_json({"mode": rec.fidelity}),
                    ))
                    st_hash = cached_st[1] if (cached_st is not None and cached_st[0] == st_json) else _sha256_bytes(st_json.encode("utf-8"))
                    state_rows.append((uid, rec.entity_id, ep_ns_i, 1, st_json, st_hash))
                entity_rows.append((
                    uid,
                    rec.entity_id,
                    rec.kind,
                    rec.lifecycle,
                    rec.faction,
                    int(rec.created_ns),
                    int(rec.destroyed_ns) if rec.destroyed_ns is not None else None,
                    rec.destroy_reason,
                    int(rec.revision),
                    str(rec.rng_seed),
                    _canonical_json(rec.manifest),
                ))

            if entity_rows:
                self.conn.executemany(
                    """
                    INSERT INTO entities(
                      universe_id, entity_id, kind, lifecycle, faction, created_ns,
                      destroyed_ns, destroy_reason, revision, entity_seed, manifest_json
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(universe_id, entity_id) DO UPDATE SET
                      lifecycle=excluded.lifecycle,
                      faction=excluded.faction,
                      destroyed_ns=excluded.destroyed_ns,
                      destroy_reason=excluded.destroy_reason,
                      revision=excluded.revision,
                      manifest_json=excluded.manifest_json
                    """,
                    entity_rows,
                )
            if ship_rows:
                self.conn.executemany(
                    """
                    INSERT INTO ships(universe_id, ship_id, owner_account_id, hull_id, loadout_id, drive_profile)
                    VALUES(?,?,?,?,?,?)
                    ON CONFLICT(universe_id, ship_id) DO UPDATE SET
                      owner_account_id=excluded.owner_account_id,
                      hull_id=excluded.hull_id,
                      loadout_id=excluded.loadout_id,
                      drive_profile=excluded.drive_profile
                    """,
                    ship_rows,
                )
            if kin_rows:
                self.conn.executemany(
                    """
                    INSERT INTO kinematics(
                      universe_id, entity_id, epoch_ns, frame_id, frame_revision,
                      rx_m, ry_m, rz_m, vx_mps, vy_mps, vz_mps,
                      qw, qx, qy, qz, wx_rad_s, wy_rad_s, wz_rad_s, fidelity, propagator_json
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(universe_id, entity_id) DO UPDATE SET
                      epoch_ns=excluded.epoch_ns,
                      frame_id=excluded.frame_id,
                      frame_revision=excluded.frame_revision,
                      rx_m=excluded.rx_m, ry_m=excluded.ry_m, rz_m=excluded.rz_m,
                      vx_mps=excluded.vx_mps, vy_mps=excluded.vy_mps, vz_mps=excluded.vz_mps,
                      qw=excluded.qw, qx=excluded.qx, qy=excluded.qy, qz=excluded.qz,
                      wx_rad_s=excluded.wx_rad_s, wy_rad_s=excluded.wy_rad_s, wz_rad_s=excluded.wz_rad_s,
                      fidelity=excluded.fidelity,
                      propagator_json=excluded.propagator_json
                    """,
                    kin_rows,
                )
            if state_rows:
                self.conn.executemany(
                    """
                    INSERT INTO ship_state(universe_id, ship_id, epoch_ns, format_version, payload_json, payload_hash)
                    VALUES(?,?,?,?,?,?)
                    ON CONFLICT(universe_id, ship_id) DO UPDATE SET
                      epoch_ns=excluded.epoch_ns,
                      format_version=excluded.format_version,
                      payload_json=excluded.payload_json,
                      payload_hash=excluded.payload_hash
                    """,
                    state_rows,
                )

            # Persist applied/consumed event IDs & recent events using high-water mark batching
            new_applied = sorted(set(runtime.consumed_event_ids) - self._persisted_event_ids)
            if new_applied:
                sim_ns_now = int(runtime.clock.sim_time_ns)
                self.conn.executemany(
                    "INSERT OR IGNORE INTO applied_events(universe_id, event_id, applied_ns) VALUES(?,?,?)",
                    [(uid, eid, sim_ns_now) for eid in new_applied],
                )
            prev_ev_hwm = self._persisted_event_seq_hwm.get(uid, -1)
            if prev_ev_hwm >= 0 and runtime.events_log:
                max_seen = max(int(ev["event_seq"]) for ev in runtime.events_log)
                if max_seen < prev_ev_hwm:
                    prev_ev_hwm = -1
            ev_rows: list[tuple[Any, ...]] = []
            new_ev_hwm = prev_ev_hwm
            for ev in runtime.events_log:
                seq_i = int(ev["event_seq"])
                if seq_i <= prev_ev_hwm:
                    continue
                if seq_i > new_ev_hwm:
                    new_ev_hwm = seq_i
                ev_rows.append((
                    uid,
                    seq_i,
                    str(ev["event_id"]),
                    gen,
                    int(ev["effective_ns"]),
                    int(ev["priority"]),
                    ev.get("entity_id"),
                    ev.get("principal_id"),
                    ev.get("command_id"),
                    str(ev["kind"]),
                    _canonical_json(ev.get("payload", {})),
                ))
            if ev_rows:
                self.conn.executemany(
                    """
                    INSERT OR IGNORE INTO events(
                      universe_id, event_seq, event_id, generation, effective_ns,
                      priority, entity_id, principal_id, command_id, kind, payload_json
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    ev_rows,
                )
            if runtime.scheduled_events:
                self.conn.executemany(
                    """
                    INSERT INTO scheduled_events(
                      universe_id, event_id, due_ns, priority, entity_id, kind, status, payload_json
                    ) VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(universe_id, event_id) DO UPDATE SET
                      status=excluded.status,
                      payload_json=excluded.payload_json
                    """,
                    [
                        (
                            uid,
                            str(sev["event_id"]),
                            int(sev["due_ns"]),
                            int(sev["priority"]),
                            sev.get("entity_id"),
                            str(sev["kind"]),
                            str(sev["status"]),
                            _canonical_json(sev.get("payload", {})),
                        )
                        for sev in runtime.scheduled_events
                    ],
                )

            if self._in_tx_save_hook is not None:
                self._in_tx_save_hook(self.conn, uid, runtime)

            ckpt_id = None
            if create_checkpoint:
                ckpt_id = f"ckpt_{gen}_{runtime.clock.sim_time_ns}_{uuid.uuid4().hex[:8]}"
                ckpt_top_json = dict(shared_top_json)
                ckpt_top_json["clean_shutdown"] = b"true" if bundle["clean_shutdown"] else b"false"
                ckpt_top_json["clock"] = clock_json.encode("utf-8")
                ckpt_top_json["generation"] = str(gen).encode("ascii")
                ckpt_top_json["registry"] = registry_bytes
                blob = zlib.compress(_canonical_object_bytes(ckpt_top_json), level=1)
                blob_sha = _sha256_bytes(blob)
                self.conn.execute(
                    """
                    INSERT INTO checkpoints(
                      universe_id, checkpoint_id, generation, sim_time_ns, event_highwater,
                      schema_version, model_version, catalogue_hash, state_hash,
                      payload, payload_sha256, created_utc
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        uid,
                        ckpt_id,
                        gen,
                        int(runtime.clock.sim_time_ns),
                        int(runtime.event_seq),
                        SCHEMA_VERSION_LATEST,
                        runtime.model_version,
                        runtime.catalogue_hash,
                        state_hash,
                        blob,
                        blob_sha,
                        now_utc,
                    ),
                )
                if ((int(getattr(self, "_ckpt_write_count", 0)) + 1) % 4) == 0:
                    cnt_row = self.conn.execute(
                        "SELECT COUNT(*) FROM checkpoints WHERE universe_id = ?", (uid,)
                    ).fetchone()
                    max_ck = max(4, int(getattr(self, "max_checkpoints", 8)))
                    if cnt_row is not None and int(cnt_row[0]) > (max_ck + 4):
                        self.conn.execute(
                            """
                            DELETE FROM checkpoints
                            WHERE universe_id = ?
                              AND checkpoint_id NOT IN (
                                SELECT checkpoint_id FROM checkpoints
                                WHERE universe_id = ?
                                ORDER BY rowid DESC LIMIT ?
                              )
                            """,
                            (uid, uid, max_ck),
                        )
            self.conn.execute("COMMIT")
            if self._post_commit_save_hook is not None:
                self._post_commit_save_hook(runtime)
            if create_checkpoint:
                self._ckpt_write_count = int(getattr(self, "_ckpt_write_count", 0)) + 1
                if (self._ckpt_write_count % 8) == 0:
                    try:
                        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    except sqlite3.Error:
                        pass
            self._persisted_event_ids.update(new_applied)
            if new_ev_hwm > prev_ev_hwm:
                self._persisted_event_seq_hwm[uid] = new_ev_hwm
            for s_uid, s_id, s_ep, _fv, s_json, s_hash in state_rows:
                self._persisted_ship_state_cache[(s_uid, s_id)] = (s_json, s_hash, s_ep)
            self._save_latencies_ms.append(round((time.perf_counter() - t0_save) * 1000.0, 3))
            self.last_save_monotonic_s = time.monotonic()
            return {
                "universe_id": uid,
                "generation": gen,
                "sim_time_ns": int(runtime.clock.sim_time_ns),
                "event_seq": int(runtime.event_seq),
                "state_hash": state_hash,
                "checkpoint_id": ckpt_id,
            }
        except Exception:
            self.conn.execute("ROLLBACK")
            if self._rollback_save_hook is not None:
                self._rollback_save_hook(runtime)
            raise

    def load_runtime(
        self,
        universe_id: str,
        *,
        expected_catalogue_hash: str | None = None,
        require_recovery_if_unclean: bool = True,
        monotonic_ns_fn: Callable[[], int] | None = None,
        utc_now_fn: Callable[[], str] | None = None,
    ) -> UniverseRuntime:
        """Load and validate persisted UniverseRuntime from latest verified checkpoint & row integrity checks."""
        u_row = self.conn.execute(
            "SELECT * FROM universes WHERE universe_id = ?", (str(universe_id),)
        ).fetchone()
        if u_row is None:
            raise KeyError(f"unknown_universe:{universe_id}")

        if expected_catalogue_hash is not None and str(u_row["catalogue_hash"]) != str(expected_catalogue_hash):
            raise DatabaseQuarantineError(
                f"catalogue_hash_mismatch:db={u_row['catalogue_hash']}!=expected={expected_catalogue_hash}"
            )

        # Verify every ship_state row's payload SHA-256 against silent DB corruption
        verified_ships: dict[str, dict[str, Any]] = {}
        for srow in self.conn.execute(
            "SELECT ship_id, payload_json, payload_hash FROM ship_state WHERE universe_id = ?",
            (str(universe_id),),
        ):
            actual = _sha256_bytes(str(srow["payload_json"]).encode("utf-8"))
            if actual != str(srow["payload_hash"]):
                raise DatabaseQuarantineError(
                    f"ship_state_hash_mismatch:{srow['ship_id']}:actual={actual}!=stored={srow['payload_hash']}"
                )
            try:
                srec = json.loads(str(srow["payload_json"]))
                if isinstance(srec, dict):
                    verified_ships[str(srow["ship_id"])] = srec
            except Exception:
                pass

        ckpt = self.conn.execute(
            """
            SELECT * FROM checkpoints WHERE universe_id = ?
            ORDER BY generation DESC, sim_time_ns DESC, event_highwater DESC, rowid DESC LIMIT 1
            """,
            (str(universe_id),),
        ).fetchone()
        if ckpt is None:
            raise DatabaseQuarantineError(f"missing_checkpoint:{universe_id}")

        blob = bytes(ckpt["payload"])
        if _sha256_bytes(blob) != str(ckpt["payload_sha256"]):
            raise DatabaseQuarantineError(f"checkpoint_sha256_mismatch:{ckpt['checkpoint_id']}")
        try:
            bundle = json.loads(zlib.decompress(blob).decode("utf-8"))
        except Exception as exc:
            raise DatabaseQuarantineError(f"checkpoint_corrupt_payload:{exc}") from exc

        if expected_catalogue_hash is not None and bundle.get("catalogue_hash") != expected_catalogue_hash:
            raise DatabaseQuarantineError("checkpoint_catalogue_hash_mismatch")

        # Reconcile uncheckpointed atomic state committed via save_runtime(..., create_checkpoint=False)
        if int(u_row["generation"]) == int(ckpt["generation"]) and (
            int(u_row["sim_time_ns"]) > int(ckpt["sim_time_ns"])
            or int(u_row["revision"]) > int(bundle.get("revision", 0))
            or int(u_row["event_seq"]) > int(bundle.get("event_seq", 0))
        ):
            try:
                u_cfg = json.loads(str(u_row["config_json"] or "{}"))
                if isinstance(u_cfg, dict) and u_cfg:
                    bundle["config"] = u_cfg
                u_clk = json.loads(str(u_row["clock_phase_json"] or "{}"))
                if isinstance(u_clk, dict) and u_clk:
                    bundle["clock"] = u_clk
                bundle["revision"] = int(u_row["revision"])
                bundle["event_seq"] = int(u_row["event_seq"])
                reg = bundle.get("registry")
                if isinstance(reg, dict) and isinstance(reg.get("entities"), list) and verified_ships:
                    merged_entities = []
                    seen_eids: set[str] = set()
                    for ent in reg["entities"]:
                        eid = str(ent.get("entity_id", "")) if isinstance(ent, dict) else ""
                        if eid in verified_ships:
                            merged_entities.append(verified_ships[eid])
                            seen_eids.add(eid)
                        else:
                            merged_entities.append(ent)
                            if eid:
                                seen_eids.add(eid)
                    for sid, srec in sorted(verified_ships.items()):
                        if sid not in seen_eids:
                            merged_entities.append(srec)
                            seen_eids.add(sid)
                    # Also reconcile persisted non-SHIP WRECK entities created since last checkpoint (PU-21)
                    for wrow in self.conn.execute(
                        "SELECT entity_id, kind, lifecycle, faction, created_ns, destroyed_ns, destroy_reason, revision, entity_seed, manifest_json FROM entities WHERE universe_id = ? AND kind = 'WRECK'",
                        (str(universe_id),),
                    ):
                        wid = str(wrow["entity_id"])
                        w_man = json.loads(str(wrow["manifest_json"] or "{}"))
                        w_body = str(w_man.get("primary_body_id", "ceres"))
                        w_rec = {
                            "entity_id": wid,
                            "kind": "WRECK",
                            "lifecycle": str(wrow["lifecycle"]),
                            "created_ns": str(wrow["created_ns"]),
                            "destroyed_ns": str(wrow["destroyed_ns"]) if wrow["destroyed_ns"] is not None else None,
                            "destroy_reason": wrow["destroy_reason"],
                            "faction": str(wrow["faction"]),
                            "owner_account_id": None,
                            "revision": int(wrow["revision"]),
                            "manifest": w_man,
                            "frame_id": f"BCI:{w_body}",
                            "frame_revision": 0,
                            "epoch_ns": str(w_man.get("epoch_ns", wrow["created_ns"])),
                            "fidelity": "ACTIVE",
                            "drive_profile": "chemical_high_thrust",
                            "is_npc": False,
                            "rng_seed": str(wrow["entity_seed"]),
                        }
                        if wid in seen_eids:
                            merged_entities = [w_rec if (isinstance(e, dict) and str(e.get("entity_id", "")) == wid) else e for e in merged_entities]
                        else:
                            merged_entities.append(w_rec)
                            seen_eids.add(wid)
                    reg["entities"] = merged_entities
            except Exception:
                pass

        # Reconcile scheduled_events from durable table whenever generation matches checkpoint
        # (schedule_event + create_checkpoint=False updates the table without advancing revision/sim_time_ns).
        if int(u_row["generation"]) == int(ckpt["generation"]):
            try:
                sev_map: dict[str, dict[str, Any]] = {}
                for item in bundle.get("scheduled_events") or ():
                    if isinstance(item, dict) and item.get("event_id"):
                        sev_map[str(item["event_id"])] = dict(item)
                for srow in self.conn.execute(
                    """
                    SELECT event_id, due_ns, priority, entity_id, kind, status, payload_json
                    FROM scheduled_events
                    WHERE universe_id = ?
                    ORDER BY due_ns ASC, priority ASC, event_id ASC
                    """,
                    (str(universe_id),),
                ):
                    eid = str(srow["event_id"])
                    payload_obj: dict[str, Any] = {}
                    try:
                        parsed = json.loads(str(srow["payload_json"] or "{}"))
                        if isinstance(parsed, dict):
                            payload_obj = parsed
                    except Exception:
                        payload_obj = {}
                    sev_map[eid] = {
                        "event_id": eid,
                        "due_ns": int(srow["due_ns"]),
                        "priority": int(srow["priority"]),
                        "entity_id": srow["entity_id"],
                        "kind": str(srow["kind"]),
                        "status": str(srow["status"]),
                        "payload": payload_obj,
                    }
                if sev_map:
                    bundle["scheduled_events"] = sorted(
                        sev_map.values(),
                        key=lambda e: (int(e["due_ns"]), int(e["priority"]), str(e.get("entity_id") or ""), str(e["event_id"])),
                    )
            except Exception:
                pass

        kwargs: dict[str, Any] = {}
        if monotonic_ns_fn is not None:
            kwargs["monotonic_ns_fn"] = monotonic_ns_fn
        if utc_now_fn is not None:
            kwargs["utc_now_fn"] = utc_now_fn
        rt = UniverseRuntime.from_snapshot_bundle(bundle, **kwargs)
        # Fresh session epoch on every process start!
        rt.epoch = uuid.uuid4().hex
        rt.registry.epoch = rt.epoch
        for rec in rt.registry.active_ships():
            if isinstance(rec.actor, ShipActor):
                rec.actor.epoch = rt.epoch
                rec.actor.pilot.epoch = rt.epoch
                # Invalidate ephemeral seat leases across restart (ADR-081)
                for sname in list(rec.actor.pilot.seats.keys()):
                    rec.actor.pilot.seats[sname] = None
                rec.actor.pilot.latch(rt.clock.tick_index, "server_restarted")

        # Restore consumed event uniqueness set & durable outbox cursor
        self._persisted_event_ids.clear()
        for arow in self.conn.execute(
            "SELECT event_id FROM applied_events WHERE universe_id = ?", (str(universe_id),)
        ):
            eid = str(arow["event_id"])
            rt.consumed_event_ids.add(eid)
            self._persisted_event_ids.add(eid)
        ob_row = self.conn.execute(
            "SELECT COALESCE(MAX(outbox_seq), 0) FROM outbox WHERE universe_id = ?",
            (str(universe_id),),
        ).fetchone()
        self._outbox_seq = int(ob_row[0]) if ob_row else 0

        self.generation = int(u_row["generation"])
        if require_recovery_if_unclean and int(u_row["clean_shutdown"]) == 0:
            rt.lifecycle = "RECOVERY_REQUIRED"
        elif str(u_row["lifecycle"]) in ("PAUSED", "RECOVERY_REQUIRED", "PREVIEW", "RECOVERING", "QUARANTINED"):
            rt.lifecycle = str(u_row["lifecycle"])
        elif rt.clock.paused:
            rt.lifecycle = "PAUSED"
        else:
            rt.lifecycle = "READY"
        return rt

    def list_universe_ids(self) -> list[str]:
        rows = self.conn.execute("SELECT universe_id FROM universes ORDER BY universe_id").fetchall()
        return [str(r["universe_id"]) for r in rows]

    def get_universe_metadata(self, universe_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM universes WHERE universe_id = ?", (str(universe_id),)).fetchone()
        if row is None:
            avail = self.list_universe_ids()
            suffix = f" (available: {', '.join(avail)})" if avail else " (database has no initialized universes)"
            raise KeyError(f"unknown_universe:{universe_id}{suffix}")
        return dict(row)

    def reset_universe_data(self, universe_id: str, *, preserve_memberships: bool = True) -> list[dict[str, Any]]:
        """Atomically wipe all persisted state for `universe_id`, optionally returning preserved memberships."""
        if self.read_only:
            raise PermissionError("store_is_read_only")
        uid = str(universe_id)
        preserved_memberships: list[dict[str, Any]] = []
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            if preserve_memberships:
                rows = self.conn.execute(
                    "SELECT account_id, role, revoked_utc FROM membership WHERE universe_id = ?",
                    (uid,),
                ).fetchall()
                preserved_memberships = [dict(r) for r in rows]
            # Delete in strict child-before-parent foreign-key order
            tables_in_order = (
                "plan_progress",
                "manoeuvres",
                "flight_plans",
                "standing_orders",
                "crew_grants",
                "sensor_tracks",
                "berths",
                "stations",
                "reservations",
                "inventory",
                "commodities",
                "commodity_ledger",
                "wallets",
                "money_ledger",
                "contracts",
                "cargo_lots",
                "berth_reservations",
                "transfer_jobs",
                "escrow_holds",
                "npc_ships",
                "station_recipes",
                "logistics_metrics",
                "ship_state",
                "kinematics",
                "ships",
                "entities",
                "celestial_bodies",
                "invitations",
                "membership",
                "commands",
                "events",
                "applied_events",
                "scheduled_events",
                "outbox",
                "checkpoints",
                "recovery_runs",
                "imports",
                "universes",
            )
            for tbl in tables_in_order:
                self.conn.execute(f"DELETE FROM {tbl} WHERE universe_id = ?", (uid,))
            if not preserve_memberships:
                self.conn.execute("DELETE FROM accounts")
            self.conn.execute("COMMIT")
            self.generation = 1
            self._persisted_event_ids.clear()
            self._persisted_event_seq_hwm.clear()
            self._persisted_ship_state_cache.clear()
            self._outbox_seq = 0
        except Exception:
            self.conn.execute("ROLLBACK")
            if self._rollback_save_hook is not None:
                self._rollback_save_hook(runtime)
            raise
        return preserved_memberships

    def execute_durable_command(
        self,
        runtime: UniverseRuntime,
        *,
        principal_id: str,
        command_id: str,
        command: dict[str, Any],
        session: str = "s1",
    ) -> dict[str, Any]:
        """Execute an idempotent durable command with (universe_id, principal_id, command_id) + payload digest."""
        if self.read_only:
            raise PermissionError("store_is_read_only")
        self._check_disk_budget()
        uid = runtime.universe_id
        pid = str(principal_id)
        cid = str(command_id)
        payload_json = _canonical_json(command)
        payload_hash = _sha256_bytes(payload_json.encode("utf-8"))

        existing = self.conn.execute(
            "SELECT payload_hash, outcome_json FROM commands WHERE universe_id=? AND principal_id=? AND command_id=?",
            (uid, pid, cid),
        ).fetchone()
        if existing is not None:
            if str(existing["payload_hash"]) != payload_hash:
                return {
                    "status": "conflict",
                    "http_status": 409,
                    "reason": "command_id_payload_mismatch",
                    "command_id": cid,
                }
            stored = json.loads(str(existing["outcome_json"]))
            stored["replayed"] = True
            return stored

        # Execute against authoritative runtime
        msg = dict(command)
        msg["principal_id"] = pid
        msg["session"] = session
        outcome = runtime.dispatch(msg)

        now_utc = runtime.utc_now_fn()
        agg_id = str(command.get("ship_id") or command.get("entity_id") or uid)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                """
                INSERT INTO commands(
                  universe_id, principal_id, command_id, aggregate_id, generation,
                  payload_hash, payload_json, received_utc, effective_ns, aggregate_revision, outcome_json
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    uid, pid, cid, agg_id, int(self.generation),
                    payload_hash, payload_json, now_utc,
                    int(runtime.clock.sim_time_ns), int(runtime.revision), _canonical_json(outcome),
                ),
            )
            if outcome.get("event_seq"):
                ob_row = self.conn.execute(
                    "SELECT COALESCE(MAX(outbox_seq), 0) FROM outbox WHERE universe_id = ?",
                    (uid,),
                ).fetchone()
                self._outbox_seq = max(self._outbox_seq, int(ob_row[0]) if ob_row else 0) + 1
                self.conn.execute(
                    "INSERT INTO outbox(universe_id, outbox_seq, event_seq, topic, payload_json) VALUES(?,?,?,?,?)",
                    (uid, self._outbox_seq, int(outcome["event_seq"]), f"ship:{agg_id}", _canonical_json(outcome)),
                )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            if self._rollback_save_hook is not None:
                self._rollback_save_hook(runtime)
            raise

        # Persist full world checkpoint for durable state-mutating commands (undock/cut/set_rate/etc.).
        # Ephemeral lease, target & real-time manual/assist flight commands are already durably
        # journaled in `commands` + `outbox` above in O(1), avoiding O(N_ships) checkpoint stalls (TDD P06).
        cmd_kind = str(command.get("type", "")).lower()
        if outcome.get("status") == "accepted" and cmd_kind not in (
            "claim", "release", "arm", "input", "assist", "abort_assist", "select_target",
            "fire", "launch_torpedo", "launch_ordnance", "launch_countermeasure", "set_pdc_mode", "sensor_ping",
        ):
            self.save_runtime(runtime, create_checkpoint=True)
        # Re-anchor newly armed manual watchdog AFTER SQLite commit/fsync completes so the
        # 250 ms ADR-078 dead-man window measures client heartbeat latency, not host disk fsync.
        if outcome.get("status") == "accepted" and cmd_kind == "arm":
            sid_arm = str(command.get("ship_id") or "")
            wd_arm = runtime._manual_watchdogs.get(sid_arm)
            if wd_arm is not None:
                wd_arm["last_mono_ns"] = int(runtime.monotonic_ns_fn())
                wd_arm["last_tick"] = int(runtime.clock.tick_index)
        outcome_copy = dict(outcome)
        outcome_copy["replayed"] = False
        return outcome_copy

    def compact_database(self, universe_id: str | None = None, *, keep_checkpoints: int = 4, vacuum: bool = True) -> dict[str, Any]:
        """Truncate WAL, prune excess checkpoints, and optionally VACUUM to reclaim disk space safely (PU-36)."""
        if self.read_only:
            raise PermissionError("cannot_compact_read_only_store")
        before_db = self.db_path.stat().st_size if self.db_path.exists() else 0
        wal_p = Path(f"{self.db_path}-wal")
        before_wal = wal_p.stat().st_size if wal_p.exists() else 0
        pruned_ckpts = 0
        if universe_id:
            keep_n = max(1, int(keep_checkpoints))
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                cur = self.conn.execute(
                    """
                    DELETE FROM checkpoints
                    WHERE universe_id = ?
                      AND checkpoint_id NOT IN (
                        SELECT checkpoint_id FROM checkpoints
                        WHERE universe_id = ?
                        ORDER BY rowid DESC LIMIT ?
                      )
                    """,
                    (str(universe_id), str(universe_id), keep_n),
                )
                pruned_ckpts = int(cur.rowcount or 0)
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        try:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        if vacuum:
            self.conn.execute("VACUUM")
            try:
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
        after_db = self.db_path.stat().st_size if self.db_path.exists() else 0
        after_wal = wal_p.stat().st_size if wal_p.exists() else 0
        return {
            "ok": True,
            "pruned_checkpoints": pruned_ckpts,
            "before_bytes": int(before_db + before_wal),
            "after_bytes": int(after_db + after_wal),
            "reclaimed_bytes": max(0, int((before_db + before_wal) - (after_db + after_wal))),
        }

    def backup_to(self, dest_path: str | Path) -> dict[str, Any]:
        """Create a consistent SQLite online backup using SQLite's native Backup API."""
        dst = Path(dest_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(dst.parent)
        if usage.free < self.min_free_bytes:
            raise StorageBudgetError(
                f"insufficient_disk_headroom:free={usage.free}<min={self.min_free_bytes}"
            )
        tmp_dst = dst.with_name(f".{dst.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
        dst_conn = sqlite3.connect(str(tmp_dst))
        try:
            self.conn.backup(dst_conn)
            dst_conn.commit()
            dst_conn.close()
            dst_conn = None
            os.replace(tmp_dst, dst)
        finally:
            if dst_conn is not None:
                try:
                    dst_conn.close()
                except Exception:
                    pass
            if tmp_dst.exists():
                try:
                    tmp_dst.unlink()
                except Exception:
                    pass
        info = {
            "backup_path": str(dst),
            "size_bytes": dst.stat().st_size,
            "sha256": _sha256_bytes(dst.read_bytes()),
            "utc": default_utc_iso(),
        }
        self.last_backup_info = dict(info)
        return info

    def rotate_backups(
        self,
        backup_dir: str | Path,
        *,
        universe_id: str,
        keep: int = 7,
        expected_catalogue_hash: str | None = None,
    ) -> dict[str, Any]:
        """Create a verified online SQLite backup and prune oldest backups exceeding `keep`."""
        uid_s = str(universe_id)
        if not re.fullmatch(r"[A-Za-z0-9._-]+", uid_s):
            raise ValueError(f"invalid_universe_id_for_backup:{uid_s}")
        bdir = Path(backup_dir)
        bdir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        dst = bdir / f"{uid_s}_{stamp}_{uuid.uuid4().hex[:6]}.sqlite"
        b_info = self.backup_to(dst)
        try:
            ver = UniverseStore.verify_backup(
                dst,
                uid_s,
                expected_catalogue_hash=expected_catalogue_hash,
            )
            if not ver.get("ok"):
                raise RuntimeError(f"backup_verification_failed:{ver}")
        except Exception:
            if dst.exists():
                try:
                    dst.unlink()
                except OSError:
                    pass
            raise

        keep_n = max(1, int(keep))
        dst_res = dst.resolve()
        candidates = sorted(
            (p for p in bdir.glob(f"{uid_s}_*.sqlite") if p.is_file() and not p.is_symlink()),
            key=lambda p: (p.stat().st_mtime_ns, p.name),
        )
        pruned: list[str] = []
        idx = 0
        while len(candidates) > keep_n and idx < len(candidates):
            old = candidates[idx]
            if old.resolve() == dst_res:
                idx += 1
                continue
            candidates.pop(idx)
            old.unlink()
            pruned.append(str(old))
        return {
            "ok": True,
            "created": str(dst),
            "size_bytes": b_info["size_bytes"],
            "sha256": b_info["sha256"],
            "verified": ver,
            "kept": [str(p) for p in candidates],
            "pruned": pruned,
        }

    def storage_telemetry(self) -> dict[str, Any]:
        """Collect bounded SQLite DB/WAL size, free headroom, schema version, and save latencies."""
        db_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
        wal_path = Path(f"{self.db_path}-wal")
        wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0
        parent = self.db_path.parent if self.db_path.parent.exists() else Path(".")
        free_bytes = int(shutil.disk_usage(parent).free)
        schema_ver = int(self.conn.execute("PRAGMA user_version").fetchone()[0]) if self._conn is not None else 0
        lats = sorted(self._save_latencies_ms)
        if lats:
            n = len(lats)
            lat_stats = {
                "count": n,
                "p50": lats[n // 2],
                "p95": lats[min(n - 1, int(0.95 * n))],
                "p99": lats[min(n - 1, int(0.99 * n))],
                "max": lats[-1],
            }
        else:
            lat_stats = {"count": 0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
        return {
            "db_bytes": int(db_bytes),
            "wal_bytes": int(wal_bytes),
            "free_bytes": free_bytes,
            "min_free_bytes": int(self.min_free_bytes),
            "low_headroom": free_bytes < int(self.min_free_bytes),
            "schema_version": schema_ver,
            "checkpoint_age_s": round(max(0.0, time.monotonic() - self.last_save_monotonic_s), 3),
            "save_latency_ms": lat_stats,
            "last_backup": dict(self.last_backup_info) if self.last_backup_info else None,
        }

    @staticmethod
    def verify_backup(
        backup_path: str | Path,
        universe_id: str,
        *,
        expected_catalogue_hash: str | None = None,
    ) -> dict[str, Any]:
        """Open a backup in an isolated read-only store and verify integrity, hashes, and loadability."""
        with UniverseStore(backup_path, read_only=True) as ro:
            rt = ro.load_runtime(
                universe_id,
                expected_catalogue_hash=expected_catalogue_hash,
                require_recovery_if_unclean=False,
            )
            return {
                "ok": True,
                "universe_id": rt.universe_id,
                "sim_time_ns": rt.clock.sim_time_ns,
                "state_hash": rt.canonical_state_hash(),
                "entity_count": len(rt.registry.all_records()),
            }
