"""Authenticated planning lifecycle; no browser receives engine credentials."""
from typing import Any,Literal
from fastapi import APIRouter,Request
from pydantic import BaseModel,ConfigDict,Field
from . import identity,video_planning
from .db import transaction

router=APIRouter(prefix='/v1/video-plans')

class PlanCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    prompt:str=Field(min_length=1,max_length=2000)
    capability_id:Literal['video-wan22','video-ltx25']
    parameters:dict[str,Any]=Field(default_factory=dict)
    project_id:str|None=Field(default=None,min_length=1,max_length=160)
    reference_asset_id:str|None=Field(default=None,min_length=1,max_length=160)
    master_asset_id:str|None=Field(default=None,min_length=1,max_length=160)
    master_offset_ms:int=Field(default=0,strict=True,ge=0)
    chat_id:str|None=Field(default=None,min_length=1,max_length=160)
    chat_turn_id:str|None=Field(default=None,min_length=1,max_length=160)

class PlanApprove(BaseModel):
    model_config=ConfigDict(extra='forbid')
    prompt:str=Field(min_length=1,max_length=2000)
    draft_sha256:str=Field(pattern='^[a-f0-9]{64}$')

@router.post('',status_code=202)
def create(body:PlanCreate,request:Request):
    with transaction()as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        return video_planning.create(conn,user,workspace,body.model_dump(exclude_none=True),request.headers.get('idempotency-key'))

@router.get('/{ident}')
def get(ident:str,request:Request):
    with transaction()as conn:
        user,workspace=identity.scoped(conn,request)
        return video_planning.get(conn,user,workspace,ident)

@router.post('/{ident}/approve')
def approve(ident:str,body:PlanApprove,request:Request):
    with transaction()as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        return video_planning.approve(conn,user,workspace,ident,body.prompt,body.draft_sha256)

@router.post('/{ident}/cancel')
def cancel(ident:str,request:Request):
    with transaction()as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        return video_planning.cancel(conn,user,workspace,ident)
