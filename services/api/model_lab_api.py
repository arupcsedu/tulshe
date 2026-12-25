"""Authenticated model-lab dashboard routes; no user paths or runtime secrets."""
from typing import Any
from fastapi import APIRouter,Request,Query,Body,Response
from .db import transaction
from . import model_lab,model_lab_curriculum

router=APIRouter(prefix='/v1/model-lab',tags=['Model lab'])

@router.get('/private-video-preview/schema')
def private_video_preview_schema(request:Request):
 from . import model_lab_private_video_preview as preview
 with transaction()as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  return preview.schema(conn,request)

@router.post('/private-video-previews',status_code=201)
def create_private_video_preview(request:Request,body:dict[str,Any]=Body(...)):
 from . import model_lab_private_video_preview as preview
 with transaction()as conn:return preview.create(conn,request,body)

@router.post('/private-video-preview/timeline')
def private_video_preview_timeline(request: Request, body: dict[str, Any] = Body(...)):
 from . import model_lab_private_video_preview as preview
 with transaction() as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  model_lab.scope(conn, request)
  return preview.timeline_preview(body)

@router.get('/engineering-bootstrap/schema')
def engineering_bootstrap_schema(request:Request):
 from . import model_lab_bootstrap_api as api
 with transaction()as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  return api.catalog(conn,request)

@router.post('/engineering-bootstrap/{kind}',status_code=202)
def admit_engineering_bootstrap(kind:str,request:Request,body:dict[str,Any]=Body(...)):
 from . import model_lab_bootstrap_api as api
 return api.admit(request,kind,body)

@router.get('/engineering-bootstrap/{kind}/by-request/{request_id}')
def engineering_bootstrap_by_request(kind:str,request_id:str,request:Request):
 from . import model_lab_bootstrap_api as api
 with transaction()as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  return api.status(conn,request,kind,request_id=request_id)

@router.get('/engineering-bootstrap/{kind}/{collection_id}')
def engineering_bootstrap_status(kind:str,collection_id:str,request:Request):
 from . import model_lab_bootstrap_api as api
 with transaction()as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  return api.status(conn,request,kind,collection_id=collection_id)

@router.post('/engineering-bootstrap/{kind}/{collection_id}/cancel')
def cancel_engineering_bootstrap(kind:str,collection_id:str,request:Request,body:dict[str,Any]=Body(default={})):
 from . import model_lab_bootstrap_api as api
 with transaction()as conn:return api.cancel(conn,request,kind,collection_id,body)

@router.get('/production-evaluation/schema')
def production_evaluation_schema(request:Request):
 from . import model_lab_production
 with transaction()as conn:return model_lab_production.schema(conn,request)

@router.post('/production-evaluations',status_code=201)
def create_production_evaluation(request:Request,body:dict[str,Any]=Body(...)):
 from . import model_lab_production
 with transaction()as conn:return model_lab_production.create(conn,request,body)

@router.post('/curriculum/campaigns/{campaign_id}/revisions',status_code=201)
def create_campaign_revision(campaign_id:str,request:Request,body:dict[str,Any]=Body(...)):
 from . import model_lab_revisions
 with transaction()as conn:return model_lab_revisions.create(conn,request,campaign_id,body)

@router.get('/curriculum/campaigns/by-request/{request_id}')
def campaign_by_request(request_id:str,request:Request):
 from .errors import fail
 with transaction()as conn:
  _,workspace=model_lab.scope(conn,request)
  found=conn.execute('SELECT id FROM model_lab_campaigns WHERE workspace_id=%s AND request_id=%s',(workspace['id'],request_id)).fetchone()
  if not found:fail(404,'model_lab_campaign_not_found','No campaign is recorded for this request in the current workspace.')
  row=model_lab_curriculum._find(conn,found['id'],workspace['id'])
  return model_lab_curriculum._public(row,model_lab_curriculum._receipts(conn,row['id']))

@router.get('/curriculum/campaigns/{campaign_id}/source-reviews')
def source_reviews(campaign_id:str,request:Request):
 from . import model_lab_source_reviews
 with transaction()as conn:return model_lab_source_reviews.summary(conn,request,campaign_id)

@router.post('/curriculum/campaigns/{campaign_id}/source-reviews',status_code=201)
def submit_source_review(campaign_id:str,request:Request,body:dict[str,Any]=Body(...)):
 from . import model_lab_source_reviews
 with transaction()as conn:return model_lab_source_reviews.submit(conn,request,campaign_id,body)

@router.get('/curriculum/campaigns/{campaign_id}/review-packet')
def curriculum_review_packet(campaign_id:str,request:Request):
 from . import model_lab_curriculum
 with transaction()as conn:entry,raw=model_lab_curriculum.review_packet(conn,request,campaign_id)
 return Response(raw,media_type=entry['mime_type'],headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff','Content-Disposition':'attachment; filename="'+entry['filename']+'"','ETag':'"'+entry['sha256']+'"'})

@router.get('/curriculum')
def curriculum(request:Request):
 with transaction()as conn:return model_lab_curriculum.listing(conn,request)

@router.post('/curriculum/campaigns',status_code=201)
def create_campaign(request:Request,body:dict[str,Any]=Body(...)):
 with transaction()as conn:return model_lab_curriculum.create(conn,request,body)

@router.post('/curriculum/campaigns/{campaign_id}/imports')
def register_campaign_import(campaign_id:str,request:Request,body:dict[str,Any]=Body(...)):
 with transaction()as conn:return model_lab_curriculum.register_import(conn,request,campaign_id,body)

@router.get('/curriculum/campaigns/{campaign_id}/assessments')
def campaign_assessments(campaign_id:str,request:Request):
 from . import model_lab_campaign_assessments
 with transaction()as conn:return model_lab_campaign_assessments.targets(conn,request,campaign_id)

@router.get('/curriculum/campaigns/{campaign_id}/assessments/{target_id}')
def campaign_assessment(campaign_id:str,target_id:str,request:Request):
 from . import model_lab_campaign_assessments
 with transaction()as conn:return model_lab_campaign_assessments.target(conn,request,campaign_id,target_id)

@router.post('/curriculum/campaigns/{campaign_id}/assessments/{target_id}')
def submit_campaign_assessment(campaign_id:str,target_id:str,request:Request,body:dict[str,Any]=Body(...)):
 from . import model_lab_campaign_assessments
 with transaction()as conn:return model_lab_campaign_assessments.submit(conn,request,campaign_id,target_id,body)

@router.get('/curriculum/campaigns/{campaign_id}/engineering')
def campaign_engineering(campaign_id:str,request:Request):
 from . import model_lab_engineering
 with transaction()as conn:return model_lab_engineering.public(conn,request,campaign_id)

@router.get('/curriculum/campaigns/{campaign_id}/execution')
def campaign_execution(campaign_id:str,request:Request):
 from . import model_lab_campaigns
 with transaction()as conn:return model_lab_campaigns.readiness(conn,request,campaign_id)

@router.get('/curriculum/campaigns/{campaign_id}/planning-preview/schema')
def campaign_planning_schema(campaign_id:str,request:Request):
 from . import model_lab_planning_preview
 with transaction()as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  return model_lab_planning_preview.schema(conn,request,campaign_id)

@router.get('/curriculum/campaigns/{campaign_id}/dependencies')
def campaign_dependencies(campaign_id:str,request:Request,method_protocol:str='physical_v1'):
 from . import model_lab_dependency_intake
 with transaction()as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  return model_lab_dependency_intake.get(conn,request,campaign_id,method_protocol)

@router.post('/curriculum/campaigns/{campaign_id}/planning-preview')
def campaign_planning_preview(campaign_id:str,request:Request,body:dict[str,Any]=Body(...)):
 from . import model_lab_planning_preview
 with transaction()as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  return model_lab_planning_preview.preview(conn,request,campaign_id,body)

@router.post('/curriculum/campaigns/{campaign_id}/runs',status_code=202)
def create_campaign_run(campaign_id:str,request:Request,body:dict[str,Any]=Body(...)):
 from . import model_lab_campaigns
 with transaction()as conn:return model_lab_campaigns.create(conn,request,campaign_id,body)

@router.get('/curriculum/campaigns/{campaign_id}/runs/by-request/{request_id}')
def campaign_run_by_request(campaign_id:str,request_id:str,request:Request):
 from . import model_lab_campaigns
 with transaction()as conn:return model_lab_campaigns.by_request(conn,request,campaign_id,request_id)

@router.get('/curriculum/campaigns/{campaign_id}/runs/{run_id}')
def campaign_run(campaign_id:str,run_id:str,request:Request):
 from . import model_lab_campaigns
 with transaction()as conn:return model_lab_campaigns.get(conn,request,campaign_id,run_id)

@router.post('/curriculum/campaigns/{campaign_id}/runs/{run_id}/cancel')
def cancel_campaign_run(campaign_id:str,run_id:str,request:Request,body:dict[str,Any]=Body(default={})):
 from . import model_lab_campaigns
 with transaction()as conn:return model_lab_campaigns.cancel(conn,request,campaign_id,run_id,body)

@router.post('/curriculum/campaigns/{campaign_id}/runs/{run_id}/resume',status_code=202)
def resume_campaign_run(campaign_id:str,run_id:str,request:Request,body:dict[str,Any]=Body(...)):
 from . import model_lab_campaigns
 with transaction()as conn:return model_lab_campaigns.resume(conn,request,campaign_id,run_id,body)

@router.post('/curriculum/campaigns/{campaign_id}/final-runs',status_code=202)
def create_campaign_final_run(campaign_id:str,request:Request,body:dict[str,Any]=Body(...)):
 from . import model_lab_campaign_final
 try:
  with transaction()as conn:return model_lab_campaign_final.create(conn,request,campaign_id,body)
 except ValueError:
  from .errors import fail
  fail(409,'model_lab_final_prerequisites_required','Canonical validation, sealed final protocol and complete bounded evidence are required.')

@router.get('/curriculum/campaigns/{campaign_id}/runs/{run_id}/safety')
def campaign_safety_status(campaign_id:str,run_id:str,request:Request):
 from . import model_lab_campaign_safety
 with transaction()as conn:return model_lab_campaign_safety.status(conn,request,campaign_id,run_id)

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
 disposition='inline'if entry['mime_type']in {'image/gif','video/mp4'}else'attachment'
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
