"""Stateless pagination positions, bound to one authorized project asset feed."""
import base64
import binascii
from datetime import datetime
import hashlib
import hmac
import json
import re

from . import config
from .errors import fail


def _signature(raw: bytes) -> str:
    return hmac.new(config.SECRET.encode(), b'project-assets-v1\0' + raw, hashlib.sha256).hexdigest()


def encode(workspace: str, project: str, include_unready: bool, row: dict) -> str:
    value = {'v': 1, 'workspace': workspace, 'project': project,
             'unready': include_unready, 'created_at': row['created_at'].isoformat(), 'id': row['id']}
    raw = json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode() + '.' + _signature(raw)


def decode(token: str, workspace: str, project: str, include_unready: bool) -> tuple[datetime, str]:
    try:
        if not isinstance(token, str) or len(token) > 2048:
            raise ValueError
        encoded, signature = token.split('.')
        if not re.fullmatch(r'[A-Za-z0-9_-]+', encoded) or not re.fullmatch(r'[a-f0-9]{64}', signature):
            raise ValueError
        raw = base64.b64decode(encoded + '=' * (-len(encoded) % 4), altchars=b'-_', validate=True)
        if not hmac.compare_digest(signature, _signature(raw)):
            raise ValueError
        value = json.loads(raw)
        if (not isinstance(value, dict)
                or set(value) != {'v', 'workspace', 'project', 'unready', 'created_at', 'id'}
                or type(value['v']) is not int or value['v'] != 1
                or value['workspace'] != workspace or value['project'] != project
                or type(value['unready']) is not bool or value['unready'] != include_unready
                or not isinstance(value['created_at'], str) or len(value['created_at']) > 64
                or not isinstance(value['id'], str) or not 1 <= len(value['id']) <= 128
                or any(ord(char) < 32 for char in value['id'])):
            raise ValueError
        created_at = datetime.fromisoformat(value['created_at'])
        if created_at.utcoffset() is None:
            raise ValueError
        return created_at, value['id']
    except (ValueError, TypeError, KeyError, UnicodeError, binascii.Error, RecursionError):
        fail(400, 'invalid_cursor', 'This file-list position is invalid. Reload the project files.')
