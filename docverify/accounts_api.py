"""Account and institution endpoints. Every protected write rechecks access in its transaction."""
import hmac
import re
import sqlite3
import time
from contextlib import contextmanager
from typing import Literal

from cryptography.hazmat.primitives import serialization
from fastapi import Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool

from . import identity
from .core import new_id
from .storage import db


class APIInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(APIInput):
    username: str = Field(min_length=3, max_length=64)
    password: SecretStr = Field(min_length=1, max_length=128)


class NewAccount(Credentials):
    role: Literal["institution_admin", "issuer"] = "issuer"


class NewInstitution(APIInput):
    name: str = Field(min_length=1, max_length=100)


class InstitutionStatus(APIInput):
    status: Literal["active", "suspended"]


class AccountStatus(APIInput):
    enabled: StrictBool


class PasswordChange(APIInput):
    current: SecretStr = Field(min_length=1, max_length=128)
    replacement: SecretStr = Field(min_length=12, max_length=128)


def authenticate(conn, auth, legacy_token=None):
    if auth and auth.startswith("Bearer "):
        token = auth[7:]
        if re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            row = conn.execute(
                """SELECT a.id,a.role,a.institution_id,i.name AS issuer,i.active_key
                   FROM sessions s JOIN accounts a ON a.id=s.account_id
                   LEFT JOIN institutions i ON i.id=a.institution_id
                   WHERE s.digest=? AND s.expires>? AND a.enabled=1
                     AND (a.role='superadmin' OR i.status='active')""",
                (identity.digest(token), int(time.time())),
            ).fetchone()
            if row:
                return dict(row)
        if legacy_token and hmac.compare_digest(token.encode(), legacy_token.encode()) and not identity.managed(conn):
            return {"id": None, "role": "administrator", "institution_id": identity.LEGACY,
                    "issuer": conn.execute("SELECT name FROM institutions WHERE id=?",
                                           (identity.LEGACY,)).fetchone()[0], "active_key": None}
    raise HTTPException(401, "Valid credentials required")


def install(app, home):
    dummy_hash = identity.PASSWORDS.hash("dummy password used for unknown accounts")

    @contextmanager
    def authorized(auth, roles=None, write=False):
        with db(home) as conn:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            account = authenticate(conn, auth)
            if roles and account["role"] not in roles:
                raise HTTPException(403, "Insufficient permissions")
            yield conn, account

    def require_tenant(conn, account, tenant):
        if account["role"] != "superadmin" and account["institution_id"] != tenant:
            raise HTTPException(404, "Institution not found")
        row = conn.execute("SELECT id,name,status,active_key FROM institutions WHERE id=?", (tenant,)).fetchone()
        if not row:
            raise HTTPException(404, "Institution not found")
        return dict(row)

    @app.get("/api/reports/registry")
    def report(authorization: str | None = Header(default=None)):
        with authorized(authorization, {"superadmin", "institution_admin"}) as (conn, actor):
            return registry_report(conn, actor)

    @app.get("/api/reports/audit")
    def audit_report(authorization: str | None = Header(default=None)):
        with authorized(authorization, {"superadmin", "institution_admin"}) as (conn, actor):
            try:
                identity.audit_head(conn)
            except (OSError, ValueError) as exc:
                raise HTTPException(409, "Audit integrity check failed") from exc
            where, params = audit_scope(actor)
            rows = conn.execute(f"""SELECT substr(occurred_at,1,10) AS day,event,COUNT(*) AS count
                FROM admin_audit {where} GROUP BY day,event ORDER BY day DESC,event LIMIT 1000""", params)
            return [dict(row) for row in rows]

    @app.post("/api/auth/login")
    def login(body: Credentials, request: Request):
        username = identity.normalize(body.username)
        address = request.client.host if request.client else "unknown"
        window = int(time.time()) // 60
        with db(home) as conn:
            conn.execute("BEGIN IMMEDIATE")
            address = hmac.digest(identity.audit_key(conn), f"login:{window}:{address}".encode(), "sha256").hex()
            conn.execute("DELETE FROM login_limits WHERE window<?", (window - 1,))
            count = conn.execute("SELECT attempts FROM login_limits WHERE address=? AND window=?",
                                 (address, window)).fetchone()
            if count and count[0] >= 10:
                raise HTTPException(429, "Try again later", headers={"Retry-After": "60"})
            conn.execute("""INSERT INTO login_limits VALUES(?,?,1) ON CONFLICT(address)
                DO UPDATE SET attempts=CASE WHEN window=excluded.window THEN attempts+1 ELSE 1 END,
                window=excluded.window""", (address, window))
            row = conn.execute("SELECT * FROM accounts WHERE username=?", (username,)).fetchone()
        checked_hash = row["password_hash"] if row else dummy_hash
        if not identity.verify_password(checked_hash, body.password.get_secret_value()) or not row:
            raise HTTPException(401, "Invalid credentials")
        with db(home) as conn:
            conn.execute("BEGIN IMMEDIATE")
            active = conn.execute("""SELECT a.id FROM accounts a LEFT JOIN institutions i
                ON i.id=a.institution_id WHERE a.id=? AND a.password_hash=? AND a.enabled=1
                AND (a.role='superadmin' OR i.status='active')""", (row["id"], checked_hash)).fetchone()
            if not active:
                raise HTTPException(401, "Invalid credentials")
            token = identity.create_session(conn, row["id"])
            account = authenticate(conn, "Bearer " + token)
            identity.audit(conn, account["id"], account["institution_id"], None, "signed_in")
        return JSONResponse({"token": token, "expires_in": identity.SESSION_SECONDS, "account": account},
                            headers={"Cache-Control": "no-store"})

    @app.post("/api/auth/logout", status_code=204)
    def logout(authorization: str | None = Header(default=None)):
        with authorized(authorization, write=True) as (conn, actor):
            conn.execute("DELETE FROM sessions WHERE digest=?", (identity.digest(authorization[7:]),))
            identity.audit(conn, actor["id"], actor["institution_id"], None, "signed_out")

    @app.post("/api/auth/password", status_code=204)
    def change_password(body: PasswordChange, authorization: str | None = Header(default=None)):
        with authorized(authorization) as (conn, actor):
            old = conn.execute("SELECT password_hash FROM accounts WHERE id=?", (actor["id"],)).fetchone()[0]
        if not identity.verify_password(old, body.current.get_secret_value()):
            raise HTTPException(401, "Invalid credentials")
        encoded = identity.password_hash(body.replacement.get_secret_value())
        with authorized(authorization, write=True) as (conn, actor):
            updated = conn.execute("UPDATE accounts SET password_hash=? WHERE id=? AND password_hash=?",
                                   (encoded, actor["id"], old))
            if not updated.rowcount:
                raise HTTPException(409, "Credential changed concurrently")
            conn.execute("DELETE FROM sessions WHERE account_id=?", (actor["id"],))
            identity.audit(conn, actor["id"], actor["institution_id"], actor["id"], "password_changed")

    @app.get("/api/institutions")
    def institutions(authorization: str | None = Header(default=None)):
        with authorized(authorization) as (conn, actor):
            if actor["role"] == "superadmin":
                return [dict(row) for row in conn.execute(
                    "SELECT id,name,status,active_key FROM institutions ORDER BY name")]
            return [require_tenant(conn, actor, actor["institution_id"])]

    @app.post("/api/institutions", status_code=201)
    def register(body: NewInstitution, authorization: str | None = Header(default=None)):
        name = body.name.strip()
        if not name or any(ord(c) < 32 for c in name):
            raise HTTPException(422, "Invalid institution name")
        with authorized(authorization, {"superadmin"}, write=True) as (conn, actor):
            tenant = new_id()
            try:
                conn.execute("INSERT INTO institutions VALUES(?,?,?,'pending',NULL)", (tenant, name, name.casefold()))
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "Institution name already registered") from exc
            identity.audit(conn, actor["id"], tenant, tenant, "institution_registered")
        return {"id": tenant, "name": name, "status": "pending", "active_key": None}

    @app.patch("/api/institutions/{tenant}")
    def status(tenant: str, body: InstitutionStatus, authorization: str | None = Header(default=None)):
        with authorized(authorization, {"superadmin"}, write=True) as (conn, actor):
            row = require_tenant(conn, actor, tenant)
            if tenant != identity.LEGACY and body.status == "active" and not row["active_key"]:
                row["active_key"] = identity.new_signing_key(home, conn, tenant)
            conn.execute("UPDATE institutions SET status=? WHERE id=?", (body.status, tenant))
            if body.status == "suspended":
                conn.execute("DELETE FROM sessions WHERE account_id IN (SELECT id FROM accounts WHERE institution_id=?)",
                             (tenant,))
            identity.audit(conn, actor["id"], tenant, tenant, "institution_" + body.status)
            return row | {"status": body.status}

    @app.post("/api/institutions/{tenant}/keys", status_code=201)
    def rotate(tenant: str, authorization: str | None = Header(default=None)):
        with authorized(authorization, {"superadmin"}, write=True) as (conn, actor):
            row = require_tenant(conn, actor, tenant)
            if row["status"] != "active" or tenant == identity.LEGACY:
                raise HTTPException(409, "Rotation requires an active managed institution")
            key_id = identity.new_signing_key(home, conn, tenant)
            identity.audit(conn, actor["id"], tenant, key_id, "key_rotated")
            return {"key_id": key_id}

    @app.get("/api/institutions/{tenant}/keys")
    def keys(tenant: str, authorization: str | None = Header(default=None)):
        with authorized(authorization) as (conn, actor):
            require_tenant(conn, actor, tenant)
            return [{"key_id": row["id"], "public_key": identity.signing_key(home, row["id"]).public_key()
                     .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()}
                    for row in conn.execute("SELECT id FROM signing_keys WHERE institution_id=? ORDER BY id", (tenant,))]

    managers = {"superadmin", "institution_admin"}

    @app.get("/api/institutions/{tenant}/accounts")
    def accounts(tenant: str, authorization: str | None = Header(default=None)):
        with authorized(authorization, managers) as (conn, actor):
            require_tenant(conn, actor, tenant)
            return [dict(row) for row in conn.execute(
                "SELECT id,username,role,enabled FROM accounts WHERE institution_id=? ORDER BY username", (tenant,))]

    @app.post("/api/institutions/{tenant}/accounts", status_code=201)
    def add_account(tenant: str, body: NewAccount, authorization: str | None = Header(default=None)):
        with authorized(authorization, managers) as (conn, actor):
            require_tenant(conn, actor, tenant)
            if actor["role"] != "superadmin" and body.role != "issuer":
                raise HTTPException(403, "Only the superadmin can appoint institution administrators")
        try:
            encoded = identity.password_hash(body.password.get_secret_value())
            with authorized(authorization, managers, write=True) as (conn, actor):
                require_tenant(conn, actor, tenant)
                if actor["role"] != "superadmin" and body.role != "issuer":
                    raise HTTPException(403, "Only the superadmin can appoint institution administrators")
                account_id = identity.insert_account(conn, body.username, encoded, body.role, tenant)
                identity.audit(conn, actor["id"], tenant, account_id, "account_created")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "Username already registered") from exc
        return {"id": account_id, "role": body.role}

    @app.patch("/api/institutions/{tenant}/accounts/{account_id}")
    def account_status(tenant: str, account_id: str, body: AccountStatus,
                       authorization: str | None = Header(default=None)):
        with authorized(authorization, managers, write=True) as (conn, actor):
            require_tenant(conn, actor, tenant)
            row = conn.execute("SELECT role FROM accounts WHERE id=? AND institution_id=?", (account_id, tenant)).fetchone()
            if not row:
                raise HTTPException(404, "Account not found")
            if actor["role"] != "superadmin" and row["role"] != "issuer":
                raise HTTPException(403, "Only the superadmin can manage institution administrators")
            conn.execute("UPDATE accounts SET enabled=? WHERE id=?", (body.enabled, account_id))
            if not body.enabled:
                conn.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
            identity.audit(conn, actor["id"], tenant, account_id, "account_enabled" if body.enabled else "account_suspended")
        return {"id": account_id, "enabled": body.enabled}


def audit_scope(actor):
    if actor["role"] == "superadmin":
        return "", ()
    return "WHERE institution_id=?", (actor["institution_id"],)


def registry_report(conn, actor):
    where, params = audit_scope(actor)
    if actor["institution_id"] == identity.LEGACY:
        where, params = "WHERE institution_id IS NULL", ()
    return [dict(row) for row in conn.execute(
        f"""SELECT substr(issued_at,1,10) AS day,status,COUNT(*) AS count
            FROM documents {where} GROUP BY day,status ORDER BY day DESC,status LIMIT 1000""", params)]
