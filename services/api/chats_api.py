"""Personal chat history; assistant output always comes from canonical jobs."""
from typing import Literal
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from . import chats, identity
from .db import transaction

router = APIRouter(prefix='/v1/chats')


class ChatCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    project_id: str | None = Field(default=None, min_length=1, max_length=160)


class ChatRename(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str = Field(min_length=1, max_length=160)


class ChatTurnCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    prompt: str = Field(min_length=1, max_length=262144)
    mode: Literal['text', 'music', 'image', 'video', 'research']
    capability_id: str | None = Field(default=None, min_length=1, max_length=160)


@router.post('', status_code=201)
def create(body: ChatCreate, request: Request):
    with transaction() as conn:
        user, workspace = identity.scoped(conn, request, write=True)
        return chats.create(conn, user, workspace, body.model_dump(exclude_none=True), request.headers.get('idempotency-key'))


@router.get('')
def list_chats(request: Request, limit: int = Query(30, ge=1, le=100), cursor: str | None = None):
    with transaction() as conn:
        user, workspace = identity.scoped(conn, request)
        return chats.list_chats(conn, user, workspace, limit=limit, cursor=cursor)


@router.get('/{ident}')
def get(ident: str, request: Request):
    with transaction() as conn:
        user, workspace = identity.scoped(conn, request)
        return chats.get(conn, user, workspace, ident)


@router.post('/{ident}/open')
def open_chat(ident: str, request: Request):
    with transaction() as conn:
        user, workspace = identity.scoped(conn, request, write=True)
        return chats.get(conn, user, workspace, ident, touch=True)


@router.patch('/{ident}')
def rename(ident: str, body: ChatRename, request: Request):
    with transaction() as conn:
        user, workspace = identity.scoped(conn, request, write=True)
        return chats.rename(conn, user, workspace, ident, body.title)


@router.delete('/{ident}')
def delete(ident: str, request: Request):
    with transaction() as conn:
        user, workspace = identity.scoped(conn, request, write=True)
        return chats.delete(conn, user, workspace, ident)


@router.post('/{ident}/turns', status_code=201)
def add_turn(ident: str, body: ChatTurnCreate, request: Request):
    with transaction() as conn:
        user, workspace = identity.scoped(conn, request, write=True)
        return chats.add_turn(conn, user, workspace, ident, body.model_dump(exclude_none=True), request.headers.get('idempotency-key'))
