"""Shared engineering input and identity checks; no import-time effects.

Profiles authorize only a finite engineering operation. They cannot create a
scientific approval, renew a step-up, replace an original intent or open test
media. Kind-specific immutable rows remain the admission authority.
"""
from datetime import datetime
import math
from pathlib import Path
from . import model_lab_curriculum as core
from .db import now


def require(value, code):
    if not value: raise ValueError('BOOTSTRAP_'+code)


def instant(value):
    try: result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError): raise ValueError('BOOTSTRAP_EXPIRY') from None
    require(result.utcoffset() is not None, 'EXPIRY')
    return result


def private_profile(path, pin, *, maximum=16*1024**2):
    path = Path(path).absolute()
    require(path.resolve() == path and core.definitions.SHA.fullmatch(str(pin)), 'PRIVATE_PROFILE')
    value, actual = core._private_record(path, maximum=maximum)
    require(actual == pin and type(value) is dict, 'PROFILE_PIN_CHANGED')
    return value


def current_operator(conn, scope, *, session_hash=None, lock=False, allow_expired_session=False):
    """Current real account/head/ownership; no invented session or reviewer."""
    row = core._find(conn, scope['campaign_id'], scope['workspace_id'], lock=lock)
    core.require_current(conn, row, lock=lock)
    require(type(scope['head_epoch']) is int and row['head_epoch'] == scope['head_epoch']
        and row['config_sha256'] == scope['campaign_config_sha256'], 'CURRENT_HEAD')
    actor = conn.execute("""SELECT u.id,m.role FROM users u JOIN memberships m ON m.user_id=u.id
      WHERE u.id=%s AND u.is_staff=true AND u.deleted_at IS NULL AND m.workspace_id=%s
      AND m.role IN ('owner','admin','editor')""", (scope['operator_id'], scope['workspace_id'])).fetchone()
    require(actor, 'CURRENT_STAFF')
    if session_hash is not None:
        session = conn.execute("""SELECT s.token_hash,s.expires_at,p.expires_at AS stepup_expires_at
          FROM sessions s JOIN session_stepups p ON p.token_hash=s.token_hash
          WHERE s.token_hash=%s AND s.user_id=%s AND s.revoked_at IS NULL
          AND(s.expires_at>clock_timestamp() OR %s)""", (session_hash, scope['operator_id'],allow_expired_session)).fetchone()
        require(session, 'CURRENT_SESSION')
        return row, session
    return row


def finite_cap(value, low, high, code):
    require(type(value) is int and low <= value <= high, code)
    return value


def grant(profile, *, active=True):
    """An operator-approved service grant has an explicit finite lifetime."""
    expiry = instant(profile['expires_at'])
    if active: require(0 < (expiry-now()).total_seconds() <= 7*86400, 'GRANT_EXPIRED')
    return expiry
