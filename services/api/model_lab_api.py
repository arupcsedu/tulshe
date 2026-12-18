"""Authenticated model-lab dashboard routes; no user paths or runtime secrets."""
from typing import Any
from fastapi import APIRouter,Request,Query,Body,Response
from .db import transaction
from . import model_lab

router=APIRouter(prefix='/v1/model-lab',tags=['Model lab'])

@router.get('/schema')
def schema(request:Request):
 with transaction()as conn:return model_lab.schema(conn,request)

@router.get('/experiments')
def experiments(request:Request,limit:int=Query(default=25,ge=1,le=100)):
 with transaction()as conn:return model_lab.listing(conn,request,limit)

@router.get('/experiments/by-request/{request_id}')
def by_request(request_id:str,request:Request):
 with transaction()as conn:return model_lab.get(conn,request,request_id=request_id)

@router.get('/experiments/{experiment_id}')
def experiment(experiment_id:str,request:Request):
 with transaction()as conn:return model_lab.get(conn,request,experiment_id)

@router.get('/experiments/{experiment_id}/artifacts/{filename}')
def artifact(experiment_id:str,filename:str,request:Request):
 with transaction()as conn:entry,raw=model_lab.artifact(conn,request,experiment_id,filename)
 disposition='inline'if entry['mime_type']=='image/gif'else'attachment'
 return Response(raw,media_type=entry['mime_type'],headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Content-Disposition':disposition+'; filename="'+entry['filename']+'"','ETag':'"'+entry['sha256']+'"'})

@router.post('/experiments',status_code=202)
def create(request:Request,body:dict[str,Any]=Body(...)):
 with transaction()as conn:return model_lab.create(conn,request,body)

@router.post('/experiments/{experiment_id}/cancel')
def cancel(experiment_id:str,request:Request,body:dict[str,Any]=Body(default={})):
 if body:
  from .errors import fail
  fail(422,'model_lab_cancel_invalid','Cancellation does not accept configuration changes.')
 with transaction()as conn:return model_lab.cancel(conn,request,experiment_id)

@router.post('/experiments/{experiment_id}/reviews')
def review(experiment_id:str,request:Request,body:dict[str,Any]=Body(...)):
 with transaction()as conn:return model_lab.review(conn,request,experiment_id,body)

@router.get('/versions')
def versions(request:Request):
 with transaction()as conn:
  _,workspace=model_lab.scope(conn,request)
  return {'versions':model_lab.public_versions(conn,workspace['id'])}
