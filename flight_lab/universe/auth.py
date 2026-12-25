"""Private cooperative identity, hashed credentials, single-use invites, revocable grants & seat handoffs (PU-04)."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import secrets
import uuid
from typing import Any, Callable

from ..fleet import ShipActor
from .clock import default_utc_iso
from .runtime import UniverseRuntime
from .storage import UniverseStore

VALID_CREW_ROLES = frozenset({
    "CAPTAIN", "HELM", "NAVIGATION", "ENGINEERING", "OPS", "TACTICAL", "OBSERVER", "LOGISTICS",
})

ROLE_TO_SEATS: dict[str, frozenset[str]] = {
    "CAPTAIN": frozenset({"helm", "engineering", "ops", "tactical", "command"}),
    "HELM": frozenset({"helm"}),
    "NAVIGATION": frozenset({"helm", "ops"}),
    "ENGINEERING": frozenset({"engineering"}),
    "OPS": frozenset({"ops"}),
    "TACTICAL": frozenset({"tactical", "ops"}),
    "OBSERVER": frozenset(),
    "LOGISTICS": frozenset({"engineering", "ops"}),
}

PBKDF2_ITERS = 120_000


def hash_secret(secret: str, *, salt_bytes: bytes | None = None, iterations: int = PBKDF2_ITERS) -> str:
    salt = salt_bytes if salt_bytes is not None else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, int(iterations))
    return f"pbkdf2_sha256${int(iterations)}${salt.hex()}${dk.hex()}"


def verify_secret(secret: str, stored_hash: str) -> bool:
    try:
        scheme, iters_s, salt_hex, dk_hex = str(stored_hash).split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iters = int(iters_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
    except Exception:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, iters)
    return hmac.compare_digest(actual, expected)


def hash_invite_code(code: str) -> str:
    return hashlib.sha256(str(code).strip().encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Principal:
    account_id: str
    display_name: str
    membership_role: str  # MEMBER | ADMIN
    rotation_seq: int


class AuthService:
    """Invite-only private cooperative authentication, ship grants & immediate revocation engine."""

    def __init__(
        self,
        store: UniverseStore,
        runtime: UniverseRuntime,
        *,
        on_revocation: Callable[[str, str], None] | None = None,
        on_plan_revoke: Callable[[str, str], None] | None = None,
    ) -> None:
        self.store = store
        self.runtime = runtime
        self.on_revocation = on_revocation
        self.on_plan_revoke = on_plan_revoke
        # Ephemeral in-memory seat handoff offers: (ship_id, seat) -> {"from_session", "to_account_id", "from_account_id"}
        self.handoff_offers: dict[tuple[str, str], dict[str, str]] = {}
        # Active bearer token lookup cache: token_id_prefix -> account_id
        self._token_index: dict[str, str] = {}
        # Bounded verified-digest cache keyed by (account_id, stored_credential_hash) -> sha256(raw_secret)
        # Never stores plaintext secrets; live SQLite row revocation & hash mismatch invalidate immediately (TDD P06).
        self._verified_secret_digests: dict[tuple[str, str], bytes] = {}
        self.sync_grants_to_runtime()

    def _ensure_universe_row(self) -> None:
        row = self.store.conn.execute(
            "SELECT 1 FROM universes WHERE universe_id=?", (self.runtime.universe_id,)
        ).fetchone()
        if row is None:
            self.store.save_runtime(self.runtime, create_checkpoint=True)

    def create_account(
        self,
        account_id: str,
        display_name: str,
        *,
        role: str = "MEMBER",
        secret_override: str | None = None,
    ) -> dict[str, Any]:
        """Create an invite-only account, persist ONLY salted PBKDF2 hash, and return raw token ONCE."""
        self._ensure_universe_row()
        aid = str(account_id).strip()
        role_u = str(role).upper()
        if not aid or role_u not in ("MEMBER", "ADMIN"):
            raise ValueError(f"invalid_account_or_role:{aid}:{role}")
        raw_secret = secret_override or f"pu_{aid}_{secrets.token_urlsafe(24)}"
        cred_hash = hash_secret(raw_secret)
        now_utc = default_utc_iso()

        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
            self.store.conn.execute(
                """
                INSERT INTO accounts(account_id, display_name, credential_hash, created_utc, rotation_seq)
                VALUES(?,?,?,?,0)
                """,
                (aid, str(display_name), cred_hash, now_utc),
            )
            self.store.conn.execute(
                """
                INSERT INTO membership(universe_id, account_id, role)
                VALUES(?,?,?)
                """,
                (self.runtime.universe_id, aid, role_u),
            )
            self.store.conn.execute("COMMIT")
        except Exception:
            self.store.conn.execute("ROLLBACK")
            raise

        if role_u == "ADMIN":
            self.runtime.admins.add(aid)
        # Token format "<account_id>.<secret>" so authenticate_token verifies exact PBKDF2 row in O(1)
        bearer = f"{aid}.{raw_secret}"
        return {
            "account_id": aid,
            "display_name": str(display_name),
            "role": role_u,
            "token": bearer,  # Returned once to caller; never stored in plaintext!
        }

    def rotate_credential(self, account_id: str) -> dict[str, Any]:
        """Rotate credential hash, immediately invalidating all previous bearer tokens."""
        aid = str(account_id)
        raw_secret = f"pu_{aid}_{secrets.token_urlsafe(24)}"
        cred_hash = hash_secret(raw_secret)
        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
            cur = self.store.conn.execute(
                "UPDATE accounts SET credential_hash=?, rotation_seq=rotation_seq+1 WHERE account_id=? AND revoked_utc IS NULL",
                (cred_hash, aid),
            )
            if cur.rowcount == 0:
                raise KeyError(f"active_account_not_found:{aid}")
            self.store.conn.execute("COMMIT")
        except Exception:
            self.store.conn.execute("ROLLBACK")
            raise
        for k in [k for k in self._verified_secret_digests if k[0] == aid]:
            self._verified_secret_digests.pop(k, None)
        if self.on_revocation:
            self.on_revocation("*", aid)
        return {"account_id": aid, "token": f"{aid}.{raw_secret}"}

    def create_invitation(self, admin_account_id: str, *, target_role: str = "MEMBER") -> dict[str, Any]:
        """Admin issues a single-use invite code; only its SHA-256 hash is persisted."""
        self._ensure_universe_row()
        if not self.is_admin(admin_account_id):
            return {"ok": False, "reason": "admin_required"}
        role_u = str(target_role).upper()
        if role_u not in ("MEMBER", "ADMIN"):
            return {"ok": False, "reason": "invalid_role"}
        invite_id = f"inv_{uuid.uuid4().hex[:10]}"
        raw_code = f"INV-{secrets.token_urlsafe(18)}"
        code_h = hash_invite_code(raw_code)
        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
            self.store.conn.execute(
                """
                INSERT INTO invitations(universe_id, invite_id, code_hash, issued_by, target_role, created_utc)
                VALUES(?,?,?,?,?,?)
                """,
                (self.runtime.universe_id, invite_id, code_h, str(admin_account_id), role_u, default_utc_iso()),
            )
            self.store.conn.execute("COMMIT")
        except Exception:
            self.store.conn.execute("ROLLBACK")
            raise
        return {"ok": True, "invite_id": invite_id, "invite_code": raw_code, "target_role": role_u}

    def redeem_invitation(self, invite_code: str, *, account_id: str, display_name: str) -> dict[str, Any]:
        """Atomically redeem a single-use invite code and issue an account bearer token."""
        self._ensure_universe_row()
        aid = str(account_id).strip()
        if not aid:
            return {"ok": False, "reason": "invalid_account_id"}
        code_h = hash_invite_code(invite_code)
        pre = self.store.conn.execute(
            "SELECT invite_id, target_role, redeemed_by, revoked_utc FROM invitations WHERE universe_id=? AND code_hash=?",
            (self.runtime.universe_id, code_h),
        ).fetchone()
        if pre is None:
            return {"ok": False, "reason": "invalid_invite_code"}
        if pre["revoked_utc"] is not None:
            return {"ok": False, "reason": "invite_revoked"}
        if pre["redeemed_by"] is not None:
            return {"ok": False, "reason": "invite_already_redeemed"}

        role_u = str(pre["target_role"]).upper()
        if role_u not in ("MEMBER", "ADMIN"):
            return {"ok": False, "reason": "invalid_role"}
        raw_secret = f"pu_{aid}_{secrets.token_urlsafe(24)}"
        cred_hash = hash_secret(raw_secret)
        now_utc = default_utc_iso()
        invite_id = str(pre["invite_id"])

        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
            self.store.conn.execute(
                """
                INSERT INTO accounts(account_id, display_name, credential_hash, created_utc, rotation_seq)
                VALUES(?,?,?,?,0)
                """,
                (aid, str(display_name), cred_hash, now_utc),
            )
            self.store.conn.execute(
                """
                INSERT INTO membership(universe_id, account_id, role)
                VALUES(?,?,?)
                """,
                (self.runtime.universe_id, aid, role_u),
            )
            cur = self.store.conn.execute(
                "UPDATE invitations SET redeemed_by=?, redeemed_utc=? WHERE universe_id=? AND invite_id=? AND redeemed_by IS NULL AND revoked_utc IS NULL",
                (aid, now_utc, self.runtime.universe_id, invite_id),
            )
            if cur.rowcount != 1:
                self.store.conn.execute("ROLLBACK")
                after = self.store.conn.execute(
                    "SELECT revoked_utc FROM invitations WHERE universe_id=? AND invite_id=?",
                    (self.runtime.universe_id, invite_id),
                ).fetchone()
                rsn = "invite_revoked" if (after is not None and after["revoked_utc"] is not None) else "invite_already_redeemed"
                return {"ok": False, "reason": rsn}
            self.store.conn.execute("COMMIT")
        except Exception:
            if self.store.conn.in_transaction:
                self.store.conn.execute("ROLLBACK")
            raise
        if role_u == "ADMIN":
            self.runtime.admins.add(aid)
        return {
            "ok": True,
            "invite_id": invite_id,
            "account_id": aid,
            "display_name": str(display_name),
            "role": role_u,
            "token": f"{aid}.{raw_secret}",
        }

    def list_invitations(self) -> list[dict[str, Any]]:
        """List invitation metadata (NEVER exposes raw codes or code hashes)."""
        rows = self.store.conn.execute(
            """
            SELECT invite_id, issued_by, target_role, created_utc, redeemed_by, redeemed_utc, revoked_utc
            FROM invitations
            WHERE universe_id=?
            ORDER BY created_utc DESC, invite_id DESC
            """,
            (self.runtime.universe_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def revoke_invitation(self, admin_account_id: str, invite_id: str) -> dict[str, Any]:
        """Admin revokes an unredeemed invitation code."""
        if not self.is_admin(admin_account_id):
            return {"ok": False, "reason": "admin_required"}
        iid = str(invite_id).strip()
        row = self.store.conn.execute(
            "SELECT redeemed_by, revoked_utc FROM invitations WHERE universe_id=? AND invite_id=?",
            (self.runtime.universe_id, iid),
        ).fetchone()
        if row is None:
            return {"ok": False, "reason": "invite_not_found"}
        if row["redeemed_by"] is not None:
            return {"ok": False, "reason": "invite_already_redeemed"}
        if row["revoked_utc"] is not None:
            return {"ok": True, "invite_id": iid, "revoked_utc": str(row["revoked_utc"])}
        now_utc = default_utc_iso()
        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
            cur = self.store.conn.execute(
                "UPDATE invitations SET revoked_utc=? WHERE universe_id=? AND invite_id=? AND redeemed_by IS NULL AND revoked_utc IS NULL",
                (now_utc, self.runtime.universe_id, iid),
            )
            if cur.rowcount != 1:
                self.store.conn.execute("ROLLBACK")
                after = self.store.conn.execute(
                    "SELECT redeemed_by, revoked_utc FROM invitations WHERE universe_id=? AND invite_id=?",
                    (self.runtime.universe_id, iid),
                ).fetchone()
                if after is None:
                    return {"ok": False, "reason": "invite_not_found"}
                if after["redeemed_by"] is not None:
                    return {"ok": False, "reason": "invite_already_redeemed"}
                return {"ok": True, "invite_id": iid, "revoked_utc": str(after["revoked_utc"] or now_utc)}
            self.store.conn.execute("COMMIT")
        except Exception:
            if self.store.conn.in_transaction:
                self.store.conn.execute("ROLLBACK")
            raise
        return {"ok": True, "invite_id": iid, "revoked_utc": now_utc}

    def apply_invite_ship_grant(self, account_id: str, ship_id: str, role: str) -> dict[str, Any]:
        """Grant a ship crew role authorized by a redeemed admin-issued invitation."""
        role_u = str(role).upper()
        if role_u not in VALID_CREW_ROLES:
            return {"ok": False, "reason": f"invalid_role:{role}"}
        rec = self.runtime.registry.get(str(ship_id))
        if rec is None or rec.kind != "SHIP":
            return {"ok": False, "reason": "unknown_ship"}
        ship_row = self.store.conn.execute(
            "SELECT 1 FROM ships WHERE universe_id=? AND ship_id=?",
            (self.runtime.universe_id, str(ship_id)),
        ).fetchone()
        if ship_row is None:
            self.store.save_runtime(self.runtime, create_checkpoint=False)
        grant_id = f"gr_{uuid.uuid4().hex[:10]}"
        now_ns = int(self.runtime.clock.sim_time_ns)
        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
            self.store.conn.execute(
                """
                INSERT INTO crew_grants(
                  universe_id, grant_id, ship_id, account_id, role, capability_revision, granted_ns
                ) VALUES(?,?,?,?,?,1,?)
                """,
                (self.runtime.universe_id, grant_id, str(ship_id), str(account_id), role_u, now_ns),
            )
            self.store.conn.execute("COMMIT")
        except Exception:
            self.store.conn.execute("ROLLBACK")
            raise
        self.sync_grants_to_runtime()
        return {"ok": True, "grant_id": grant_id, "ship_id": str(ship_id), "account_id": str(account_id), "role": role_u}

    def authenticate_token(self, bearer_token: str | None) -> Principal | None:
        if not bearer_token or "." not in str(bearer_token):
            return None
        aid, raw_secret = str(bearer_token).split(".", 1)
        row = self.store.conn.execute(
            """
            SELECT a.account_id, a.display_name, a.credential_hash, a.revoked_utc AS acc_rev,
                   a.rotation_seq, m.role, m.revoked_utc AS mem_rev
            FROM accounts a
            JOIN membership m ON m.account_id = a.account_id AND m.universe_id = ?
            WHERE a.account_id = ?
            """,
            (self.runtime.universe_id, aid),
        ).fetchone()
        if row is None or row["acc_rev"] is not None or row["mem_rev"] is not None:
            return None
        stored_hash = str(row["credential_hash"] or "")
        cache_key = (aid, stored_hash)
        sec_digest = hashlib.sha256(raw_secret.encode("utf-8")).digest()
        cached_digest = self._verified_secret_digests.get(cache_key)
        if cached_digest is None or not hmac.compare_digest(cached_digest, sec_digest):
            if not verify_secret(raw_secret, stored_hash):
                return None
            if len(self._verified_secret_digests) >= 256:
                self._verified_secret_digests.clear()
            self._verified_secret_digests[cache_key] = sec_digest
        return Principal(
            account_id=str(row["account_id"]),
            display_name=str(row["display_name"]),
            membership_role=str(row["role"]),
            rotation_seq=int(row["rotation_seq"]),
        )

    def get_account(self, account_id: str | None) -> dict[str, Any] | None:
        """Return active account & universe membership metadata, or None if absent/revoked."""
        aid = str(account_id or "").strip()
        if not aid:
            return None
        row = self.store.conn.execute(
            """
            SELECT a.account_id, a.display_name, m.role
            FROM accounts a
            JOIN membership m ON m.account_id = a.account_id AND m.universe_id = ?
            WHERE a.account_id = ? AND a.revoked_utc IS NULL AND m.revoked_utc IS NULL
            """,
            (self.runtime.universe_id, aid),
        ).fetchone()
        if row is None:
            return None
        return {
            "account_id": str(row[0]),
            "display_name": str(row[1]),
            "role": str(row[2]),
        }

    def is_admin(self, account_id: str | None) -> bool:
        if not account_id:
            return False
        row = self.store.conn.execute(
            "SELECT role, revoked_utc FROM membership WHERE universe_id=? AND account_id=?",
            (self.runtime.universe_id, str(account_id)),
        ).fetchone()
        return row is not None and row["revoked_utc"] is None and str(row["role"]) == "ADMIN"

    def grant_ship_role(
        self,
        grantor_account_id: str,
        ship_id: str,
        target_account_id: str,
        role: str,
    ) -> dict[str, Any]:
        """Grant a revocable crew role on a ship. Only owner or CAPTAIN may grant roles."""
        role_u = str(role).upper()
        if role_u not in VALID_CREW_ROLES:
            return {"ok": False, "reason": f"invalid_role:{role}"}
        rec = self.runtime.registry.get(str(ship_id))
        if rec is None or rec.kind != "SHIP":
            return {"ok": False, "reason": "not_visible"}
        # Only ship owner or active CAPTAIN grant holder can grant crew roles
        if not self._can_manage_grants(grantor_account_id, str(ship_id)):
            return {"ok": False, "reason": "not_visible"}
        # Ensure target is an active universe member
        mem = self.store.conn.execute(
            "SELECT 1 FROM membership WHERE universe_id=? AND account_id=? AND revoked_utc IS NULL",
            (self.runtime.universe_id, str(target_account_id)),
        ).fetchone()
        if mem is None:
            return {"ok": False, "reason": "target_not_member"}

        # Ensure ship row exists in SQLite before inserting FK crew_grant (only save if missing!)
        ship_row = self.store.conn.execute(
            "SELECT 1 FROM ships WHERE universe_id=? AND ship_id=?",
            (self.runtime.universe_id, str(ship_id)),
        ).fetchone()
        if ship_row is None:
            self.store.save_runtime(self.runtime, create_checkpoint=False)
        grant_id = f"gr_{uuid.uuid4().hex[:10]}"
        now_ns = int(self.runtime.clock.sim_time_ns)
        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
            self.store.conn.execute(
                """
                INSERT INTO crew_grants(
                  universe_id, grant_id, ship_id, account_id, role, capability_revision, granted_ns
                ) VALUES(?,?,?,?,?,1,?)
                """,
                (self.runtime.universe_id, grant_id, str(ship_id), str(target_account_id), role_u, now_ns),
            )
            self.store.conn.execute("COMMIT")
        except Exception:
            self.store.conn.execute("ROLLBACK")
            raise
        self.sync_grants_to_runtime()
        self.runtime._record_event(
            kind="grant_issued",
            priority=15,
            entity_id=str(ship_id),
            principal_id=str(grantor_account_id),
            payload={"grant_id": grant_id, "target_account_id": str(target_account_id), "role": role_u},
        )
        return {"ok": True, "grant_id": grant_id, "ship_id": str(ship_id), "account_id": str(target_account_id), "role": role_u}

    def revoke_grant(self, revoker_account_id: str, ship_id: str, grant_id: str) -> dict[str, Any]:
        """Immediately revoke a crew grant, evict active seats/sessions & hold dependent plans."""
        if not self._can_manage_grants(revoker_account_id, str(ship_id)):
            return {"ok": False, "reason": "not_visible"}
        row = self.store.conn.execute(
            "SELECT * FROM crew_grants WHERE universe_id=? AND ship_id=? AND grant_id=? AND revoked_ns IS NULL",
            (self.runtime.universe_id, str(ship_id), str(grant_id)),
        ).fetchone()
        if row is None:
            return {"ok": False, "reason": "grant_not_found"}
        target_acc = str(row["account_id"])
        now_ns = int(self.runtime.clock.sim_time_ns)
        self.store.conn.execute("BEGIN IMMEDIATE")
        try:
            self.store.conn.execute(
                """
                UPDATE crew_grants
                SET revoked_ns=?, capability_revision=capability_revision+1
                WHERE universe_id=? AND grant_id=?
                """,
                (now_ns, self.runtime.universe_id, str(grant_id)),
            )
            # Hold any active autonomous plans approved by the revoked principal for owner review!
            self.store.conn.execute(
                """
                UPDATE flight_plans
                SET status='HOLDING'
                WHERE universe_id=? AND ship_id=? AND approved_by=? AND status IN('APPROVED','QUEUED','EXECUTING')
                """,
                (self.runtime.universe_id, str(ship_id), target_acc),
            )
            self.store.conn.execute("COMMIT")
        except Exception:
            self.store.conn.execute("ROLLBACK")
            raise

        self.sync_grants_to_runtime()
        if self.on_plan_revoke is not None:
            self.on_plan_revoke(str(ship_id), target_acc)

        # Immediately vacate any live seats held by sessions belonging to `target_acc` on `ship_id`
        rec = self.runtime.registry.get(str(ship_id))
        if rec and isinstance(rec.actor, ShipActor):
            for sname, holder in list(rec.actor.pilot.seats.items()):
                if holder and (holder == target_acc or holder.startswith(f"{target_acc}:")):
                    rec.actor.pilot.seats[sname] = None
                    if sname == "helm":
                        rec.actor.pilot.latch(self.runtime.clock.tick_index, "grant_revoked")
                        rec.actor.assist.abort("grant_revoked")
                        self.runtime._manual_watchdogs.pop(str(ship_id), None)

        ev = self.runtime._record_event(
            kind="grant_revoked",
            priority=0,
            entity_id=str(ship_id),
            principal_id=str(revoker_account_id),
            payload={"grant_id": str(grant_id), "revoked_account_id": target_acc, "role": str(row["role"])},
        )
        if self.on_revocation:
            self.on_revocation(str(ship_id), target_acc)
        return {"ok": True, "grant_id": str(grant_id), "revoked_account_id": target_acc, "event_seq": ev["event_seq"]}

    def sync_grants_to_runtime(self) -> None:
        grants: dict[str, dict[str, set[str]]] = {}
        try:
            rows = self.store.conn.execute(
                "SELECT ship_id, account_id, role FROM crew_grants WHERE universe_id=? AND revoked_ns IS NULL",
                (self.runtime.universe_id,),
            ).fetchall()
        except Exception:
            rows = []
        for r in rows:
            grants.setdefault(str(r["ship_id"]), {}).setdefault(str(r["account_id"]), set()).add(str(r["role"]))
        self.runtime.grants = grants

    def roles_for_ship(self, account_id: str | None, ship_id: str) -> set[str]:
        """Return effective ship roles for `account_id`. Admins do NOT get free tactical intelligence!"""
        if not account_id:
            return set()
        rec = self.runtime.registry.get(str(ship_id))
        if rec is None or rec.kind != "SHIP":
            return set()
        roles: set[str] = set()
        if rec.owner_account_id == account_id:
            roles.add("CAPTAIN")
        roles.update(self.runtime.grants.get(str(ship_id), {}).get(str(account_id), set()))
        return roles

    def _can_manage_grants(self, account_id: str | None, ship_id: str) -> bool:
        roles = self.roles_for_ship(account_id, ship_id)
        return "CAPTAIN" in roles

    def can_view_ship(self, account_id: str | None, ship_id: str) -> bool:
        return bool(self.roles_for_ship(account_id, ship_id))

    def can_command_ship(self, account_id: str | None, ship_id: str) -> bool:
        """True if account holds an operational role on the ship (excludes OBSERVER-only view grants)."""
        roles = self.roles_for_ship(account_id, ship_id)
        return bool(roles - {"OBSERVER"})

    def can_trade_ship(self, account_id: str | None, ship_id: str) -> bool:
        """True if account holds cargo/trade/ops authority on ship (blocks OBSERVER and pure HELM-only observers)."""
        roles = self.roles_for_ship(account_id, ship_id)
        return bool(roles & {"CAPTAIN", "LOGISTICS", "OPS", "ENGINEERING"})

    def list_ship_grants(self, account_id: str, ship_id: str) -> dict[str, Any]:
        """List active crew grants and universe accounts (non-secret) forship captains/owners or members."""
        if not self.can_view_ship(account_id, str(ship_id)):
            return {"ok": False, "reason": "not_visible"}
        rows = self.store.conn.execute(
            """
            SELECT g.grant_id, g.ship_id, g.account_id, g.role, g.capability_revision, g.granted_ns,
                   a.display_name
            FROM crew_grants g
            LEFT JOIN accounts a ON a.account_id = g.account_id
            WHERE g.universe_id=? AND g.ship_id=? AND g.revoked_ns IS NULL
            ORDER BY g.granted_ns ASC, g.grant_id ASC
            """,
            (self.runtime.universe_id, str(ship_id)),
        ).fetchall()
        grants = [
            {
                "grant_id": str(r["grant_id"]),
                "ship_id": str(r["ship_id"]),
                "account_id": str(r["account_id"]),
                "display_name": str(r["display_name"] or r["account_id"]),
                "role": str(r["role"]),
                "capability_revision": int(r["capability_revision"]),
                "granted_ns": str(r["granted_ns"]),
            }
            for r in rows
        ]
        members_rows = self.store.conn.execute(
            """
            SELECT a.account_id, a.display_name, m.role AS membership_role
            FROM membership m
            JOIN accounts a ON a.account_id = m.account_id
            WHERE m.universe_id=? AND m.revoked_utc IS NULL AND a.revoked_utc IS NULL
            ORDER BY a.account_id ASC
            """,
            (self.runtime.universe_id,),
        ).fetchall()
        members = [
            {
                "account_id": str(m["account_id"]),
                "display_name": str(m["display_name"]),
                "membership_role": str(m["membership_role"]),
            }
            for m in members_rows
        ]
        return {
            "ok": True,
            "ship_id": str(ship_id),
            "can_manage": self._can_manage_grants(account_id, str(ship_id)),
            "grants": grants,
            "members": members,
        }

    def can_claim_seat(self, account_id: str | None, ship_id: str, seat: str) -> bool:
        s = str(seat).lower()
        roles = self.roles_for_ship(account_id, ship_id)
        for r in roles:
            if s in ROLE_TO_SEATS.get(r, frozenset()):
                return True
        return False

    def visible_ship_ids(self, account_id: str | None) -> list[str]:
        if not account_id:
            return []
        return [
            r.entity_id
            for r in self.runtime.registry.records(kind="SHIP")
            if self.can_view_ship(account_id, r.entity_id)
        ]

    def scoped_snapshot(self, account_id: str | None, ship_id: str) -> dict[str, Any] | None:
        """Strictly scoped snapshot; admins without a ship grant still receive None (no FoW leak!)."""
        if not self.can_view_ship(account_id, ship_id):
            return None
        return self.runtime.snapshot_for(account_id, ship_id)

    def offer_seat_handoff(
        self,
        *,
        ship_id: str,
        seat: str,
        from_account_id: str,
        from_session: str,
        to_account_id: str,
    ) -> dict[str, Any]:
        s = str(seat).lower()
        rec = self.runtime.registry.get(str(ship_id))
        if rec is None or not isinstance(rec.actor, ShipActor) or not self.can_view_ship(from_account_id, ship_id):
            return {"ok": False, "reason": "not_visible"}
        if rec.actor.pilot.seats.get(s) != from_session:
            return {"ok": False, "reason": "not_seat_holder"}
        if not self.can_claim_seat(to_account_id, ship_id, s):
            return {"ok": False, "reason": "target_lacks_seat_grant"}
        self.handoff_offers[(str(ship_id), s)] = {
            "from_account_id": str(from_account_id),
            "from_session": str(from_session),
            "to_account_id": str(to_account_id),
        }
        return {"ok": True, "status": "offered", "ship_id": str(ship_id), "seat": s, "to_account_id": str(to_account_id)}

    def accept_seat_handoff(
        self,
        *,
        ship_id: str,
        seat: str,
        to_account_id: str,
        to_session: str,
    ) -> dict[str, Any]:
        s = str(seat).lower()
        key = (str(ship_id), s)
        offer = self.handoff_offers.get(key)
        if offer is None or offer["to_account_id"] != str(to_account_id):
            return {"ok": False, "reason": "no_matching_handoff_offer"}
        rec = self.runtime.registry.get(str(ship_id))
        if rec is None or not isinstance(rec.actor, ShipActor):
            return {"ok": False, "reason": "not_visible"}
        if not self.can_claim_seat(to_account_id, ship_id, s):
            self.handoff_offers.pop(key, None)
            return {"ok": False, "reason": "grant_revoked"}
        if rec.actor.pilot.seats.get(s) != offer["from_session"]:
            self.handoff_offers.pop(key, None)
            return {"ok": False, "reason": "offer_stale"}

        # Atomic handoff: neutral/safe latch on helm transfer, swap holder cleanly!
        rec.actor.pilot.seats[s] = str(to_session)
        if s == "helm":
            rec.actor.pilot.latch(self.runtime.clock.tick_index, "seat_handoff")
            self.runtime._manual_watchdogs[str(ship_id)] = {
                "session": str(to_session),
                "last_mono_ns": int(self.runtime.monotonic_ns_fn()),
                "last_tick": int(self.runtime.clock.tick_index),
            }
        self.handoff_offers.pop(key, None)
        rec.revision += 1
        self.runtime.revision += 1
        ev = self.runtime._record_event(
            kind="seat_handoff_completed",
            priority=10,
            entity_id=str(ship_id),
            principal_id=str(to_account_id),
            payload={"seat": s, "from": offer["from_account_id"], "to": str(to_account_id)},
        )
        return {"ok": True, "status": "accepted", "seat": s, "holder": str(to_session), "event_seq": ev["event_seq"]}
