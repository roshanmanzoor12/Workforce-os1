"""Server-derived lease namespace; no browser-supplied device ID or credentials.
Assignment identity is not proof of the browser's physical machine.
"""
from __future__ import annotations

import base64
import hashlib
import re
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from app.modules.auth.models import RefreshSession


def authenticate_access_token(token):
    from app.modules.auth.permissions import authenticate_access_token as validate
    return validate(token)


MAX_ROTATION_LINKS = 256
KEY_RE = re.compile(r"v4:([0-9a-f]{32}):([0-9a-f]{32}):[A-Za-z0-9_-]{22}")


def utc(value):
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def verified_login_root(request, context):
    """Check the current server-side login, then resolve its rotation lineage.

    Previous refresh rows can be revoked only by normal refresh rotation.
    Missing history starts a new lineage, never grants another login's lease.
    Ambiguous or cyclic history fails closed. No tenant write occurs here.
    """
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "Active browser login required.")
    claims = authenticate_access_token(token.strip())
    if claims.user_id != context.actor_user_id:
        raise HTTPException(403, "Browser login identity mismatch.")
    db = context.control_session
    current = await db.get(RefreshSession, claims.session_id, populate_existing=True)
    now = datetime.now(timezone.utc)
    if (current is None or current.user_id != claims.user_id
            or current.revoked_at is not None or current.rotated_at is not None
            or current.replaced_by_session_id is not None
            or utc(current.expires_at) <= now):
        raise HTTPException(401, "Browser login revoked or expired.")
    root = current.id
    seen = {root}
    for _ in range(MAX_ROTATION_LINKS):
        rows = (await db.execute(select(RefreshSession).where(
            RefreshSession.replaced_by_session_id == root,
            RefreshSession.user_id == claims.user_id,
        ).limit(2))).scalars().all()
        if not rows:
            return root
        if len(rows) != 1:
            raise HTTPException(409, "Ambiguous browser login history.")
        previous = rows[0]
        if (previous.id in seen or previous.revoked_at is None
                or previous.rotated_at is None or previous.revoke_reason != "refresh_rotation"):
            raise HTTPException(409, "Invalid browser login history.")
        root = previous.id
        seen.add(root)
    raise HTTPException(409, "Browser login history exceeds the supported depth; sign in again.")


def lease_key(login_id: uuid.UUID, device_uuid: uuid.UUID, client_id: str) -> str:
    # 91 characters; existing client_session_id VARCHAR(100) remains unchanged.
    tail = base64.urlsafe_b64encode(hashlib.sha256(client_id.encode()).digest()[:16]).decode().rstrip("=")
    return f"v4:{login_id.hex}:{device_uuid.hex}:{tail}"


def belongs_to_login(key: str, login_id: uuid.UUID) -> bool:
    match = KEY_RE.fullmatch(key or "")
    return bool(match and match.group(1) == login_id.hex)


def belongs_to_assignment(key: str, device_uuid: uuid.UUID) -> bool:
    match = KEY_RE.fullmatch(key or "")
    return bool(match and match.group(2) == device_uuid.hex)


def assignment_pattern(device_uuid: uuid.UUID) -> str:
    # SQL LIKE underscores deliberately match exactly 32 + 22 characters.
    # The device segment is server-derived hex, not a caller-provided pattern.
    return "v4:" + "_" * 32 + ":" + device_uuid.hex + ":" + "_" * 22
