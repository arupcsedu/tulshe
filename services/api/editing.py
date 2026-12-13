"""Versioned editorial snapshots and bounded, server-authored export quotes."""
from typing import Literal
from fastapi import APIRouter,Request,Query
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_serializer
from . import config,identity,jobs
from .db import transaction,jsonb,audit
from .errors import fail

router=APIRouter()
@router.get('/v1/projects/{ident}/assets')
def project_assets(ident:str,request:Request,include_unready:bool=False,cursor:str|None=None,limit:int=Query(100,ge=1,le=100)):
    from .assets import public_asset,assert_safe
    from .chat_access import visible_asset_sql
    from . import asset_cursor
    from fastapi import HTTPException
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request)
        jobs.project(conn,workspace['id'],ident)
        position=asset_cursor.decode(cursor,workspace['id'],ident,include_unready) if cursor is not None else None
        boundary=" AND (a.created_at<%s OR (a.created_at=%s AND a.id>%s))" if position else ""
        parameters=[workspace['id'],ident,include_unready,user['user_id']]
        if position:parameters.extend([position[0],position[0],position[1]])
        parameters.append(limit+1)
        rows=conn.execute("SELECT a.* FROM assets a WHERE a.workspace_id=%s AND a.project_id=%s AND (a.status='ready' OR (%s AND a.status IN ('uploading','scanning','rejected'))) AND a.expires_at>now() AND "+visible_asset_sql('a')+boundary+" ORDER BY a.created_at DESC,a.id ASC LIMIT %s",parameters).fetchall()
        visible=[]
        scanned=rows[:limit]
        for row in scanned:
            if row['status']!='ready':
                visible.append(public_asset(row));continue
            try:assert_safe(conn,row)
            except HTTPException as error:
                if isinstance(error.detail,dict) and error.detail.get('code') in {'route_suspended','document_source_unavailable'}:continue
                raise
            visible.append(public_asset(row))
        return {'items':visible,'next_cursor':asset_cursor.encode(workspace['id'],ident,include_unready,scanned[-1]) if len(rows)>limit else None}

class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid')
class ArchiveUpdate(Strict):
    archived:bool=Field(strict=True)

@router.post('/v1/projects/{ident}/archive')
def archive_project(ident:str,body:ArchiveUpdate,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        row=conn.execute('SELECT * FROM projects WHERE id=%s AND workspace_id=%s AND archived=false FOR UPDATE',(ident,workspace['id'])).fetchone()
        if not row:fail(404,'not_found','Project is unavailable.')
        if row['is_archived']!=body.archived:
            row=conn.execute('UPDATE projects SET is_archived=%s,revision=revision+1,updated_at=now() WHERE id=%s RETURNING *',(body.archived,ident)).fetchone()
            conn.execute('INSERT INTO project_history(project_id,revision,snapshot) VALUES(%s,%s,%s)',(ident,row['revision'],jsonb({'name':row['name'],'timeline':row['timeline'],'is_archived':body.archived})))
            audit(conn,workspace['id'],user['user_id'],'project.archived' if body.archived else 'project.restored',ident)
        return row
class TimelineFraming(Strict):
    x:int=Field(strict=True,ge=0,le=1000)
    y:int=Field(strict=True,ge=0,le=1000)
class Clip(Strict):
    asset_id:str=Field(min_length=1,max_length=128)
    offset_ms:int=Field(default=0,strict=True,ge=0,le=180000)
    duration_ms:int=Field(strict=True,ge=100,le=180000)
    fade_in_ms:int=Field(default=0,strict=True,ge=0,le=3000)
    fade_out_ms:int=Field(default=0,strict=True,ge=0,le=3000)
    framing:TimelineFraming|None=None
    @field_validator('framing',mode='before')
    @classmethod
    def framing_is_optional_not_null(cls,value):
        if value is None:raise ValueError('Omit framing to retain centered cropping.')
        return value
    @model_serializer(mode='wrap')
    def preserve_legacy_omission(self,handler):
        value=handler(self)
        if self.framing is None:value.pop('framing',None)
        return value
class Caption(Strict):
    start_ms:int=Field(strict=True,ge=0,le=180000)
    end_ms:int=Field(strict=True,ge=1,le=180000)
    text:str=Field(min_length=1,max_length=500)
class Timeline(Strict):
    clips:list[Clip]=Field(default_factory=list,max_length=16)
    captions:list[Caption]=Field(default_factory=list,max_length=100)
    master_asset_id:str|None=None
    master_offset_ms:int=Field(default=0,strict=True,ge=0,le=180000)
    width:int=Field(default=1280,strict=True,ge=256,le=1920)
    height:int=Field(default=720,strict=True,ge=256,le=1920)
class TimelineUpdate(Strict):
    base_revision:int=Field(strict=True,ge=1)
    timeline:Timeline
class ExportCreate(Strict):
    format:Literal['mp4','wav','mp3','html','md','pdf']
    timeline_revision:int|None=Field(default=None,strict=True,ge=1)
    report_job_id:str|None=None

def source(conn,workspace,project_id,asset_id):
    row=conn.execute("SELECT * FROM assets WHERE workspace_id=%s AND project_id=%s AND id=%s AND status='ready' AND expires_at>now()",(workspace,project_id,asset_id)).fetchone()
    if not row:fail(422,'asset_not_ready','An export source is missing, expired or unavailable in this project.')
    from .assets import assert_safe
    assert_safe(conn,row)
    return row

def assert_timeline_access(conn,workspace,user_id,timeline):
    """Apply current private-chat ownership before reading editorial sources."""
    from .chat_access import assert_asset
    if not isinstance(timeline,dict):return
    clips=timeline.get('clips',[])
    identifiers={clip['asset_id'] for clip in clips if isinstance(clip,dict) and isinstance(clip.get('asset_id'),str)} if isinstance(clips,list) else set()
    if isinstance(timeline.get('master_asset_id'),str) and timeline['master_asset_id']:identifiers.add(timeline['master_asset_id'])
    for ident in sorted(identifiers):
        assert_asset(conn,workspace,user_id,ident)

def validate_timeline(conn,workspace,project_id,value,*,require_clips=False):
    try:timeline=Timeline.model_validate(value).model_dump()
    except ValueError:fail(422,'invalid_timeline','The timeline contains unsupported or out-of-range settings.')
    clips=timeline['clips'];duration=sum(clip['duration_ms'] for clip in clips)
    if require_clips and not clips:fail(422,'empty_timeline','Add at least one clip to export.')
    if duration>180000:fail(422,'timeline_limit','The local editor supports at most three minutes per export.')
    if timeline['width']%2 or timeline['height']%2:fail(422,'invalid_dimensions','Export dimensions must be even numbers.')
    if timeline['width']*timeline['height']>2073600:fail(422,'invalid_dimensions','Export dimensions exceed the 1080p pixel limit.')
    for clip in clips:
        row=source(conn,workspace,project_id,clip['asset_id'])
        if not row['mime_type'].startswith(('audio/','video/','image/')):fail(422,'unsupported_export_source','Only decoded audio, video and images can be placed on this timeline.')
        if 'framing' in clip and row['mime_type'].startswith('audio/'):fail(422,'invalid_framing','Only image and video clips support framing.')
        if clip['fade_in_ms']+clip['fade_out_ms']>clip['duration_ms']:fail(422,'invalid_fade','Clip fades cannot overlap.')
        if not row['mime_type'].startswith('image/'):
            metadata=row['metadata'];manifest=metadata.get('manifest',{})
            probe=metadata.get('probe',{})
            length=manifest.get('duration_ms') or round(float(probe.get('format',{}).get('duration',0))*1000)
            if not length or clip['offset_ms']+clip['duration_ms']>length+25:fail(422,'invalid_trim','A clip trim exceeds its decoded source duration.')
        elif clip['offset_ms']:fail(422,'invalid_trim','A still image has no media offset.')
    for caption in timeline['captions']:
        if caption['start_ms']>=caption['end_ms'] or caption['end_ms']>duration or any(ord(c)<32 and c!='\n' for c in caption['text']):fail(422,'invalid_caption','Caption times must fit the timeline and contain plain text.')
    if timeline['master_asset_id']:
        row=source(conn,workspace,project_id,timeline['master_asset_id'])
        if not row['mime_type'].startswith('audio/'):fail(422,'invalid_master','Choose an immutable audio source as the master.')
        manifest=row['metadata'].get('manifest',{});probe=row['metadata'].get('probe',{})
        length=manifest.get('duration_ms') or round(float(probe.get('format',{}).get('duration',0))*1000)
        if timeline['master_offset_ms']+duration>length+25:fail(422,'invalid_master','The master audio excerpt is shorter than this timeline.')
    return timeline

@router.get('/v1/projects/{ident}/timeline')
def get_timeline(ident:str,request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request)
        row=jobs.project(conn,workspace['id'],ident)
        return {'project_id':ident,'revision':row['revision'],'timeline':row['timeline']}

@router.put('/v1/projects/{ident}/timeline')
def save_timeline(ident:str,body:TimelineUpdate,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        row=conn.execute('SELECT * FROM projects WHERE id=%s AND workspace_id=%s AND archived=false FOR UPDATE',(ident,workspace['id'])).fetchone()
        if not row:fail(404,'not_found','Project is unavailable.')
        if row['revision']!=body.base_revision:fail(409,'revision_conflict','This project changed on another device. Reload its timeline before saving.')
        assert_timeline_access(conn,workspace['id'],user['user_id'],body.timeline.model_dump())
        timeline=validate_timeline(conn,workspace['id'],ident,body.timeline.model_dump())
        revision=row['revision']+1
        conn.execute('UPDATE projects SET timeline=%s,revision=%s,updated_at=now() WHERE id=%s',(jsonb(timeline),revision,ident))
        conn.execute('INSERT INTO project_history(project_id,revision,snapshot) VALUES(%s,%s,%s)',(ident,revision,jsonb({'name':row['name'],'timeline':timeline})))
        audit(conn,workspace['id'],user['user_id'],'project.timeline_saved',ident,{'revision':revision})
        return {'project_id':ident,'revision':revision,'timeline':timeline}

def validate_export(conn,workspace,body):
    ident=body['capability_id'];fmt=ident.removeprefix('export-')
    if fmt not in {'mp4','wav','mp3','html','md','pdf'}:fail(422,'unsupported_export','Choose a supported export format.')
    project_id=body['project_id'];inputs=body['input']
    if body.get('parameters'):fail(422,'unsupported_parameter','Export settings are frozen in the timeline snapshot.')
    if fmt in {'html','md','pdf'}:
        report=jobs.get_job(conn,workspace['id'],inputs.get('report_job_id',''))
        from .document_lifecycle import assert_live
        assert_live(conn,report['payload'])
        from .retention import expired
        if expired(report) or report['payload'].get('content_removed'):fail(410,'job_content_expired','This report content has expired.')
        if report['project_id']!=project_id or report['state'] not in {'completed','partial'} or not (report['result'] or {}).get('report'):fail(422,'report_unavailable','Choose a completed research report in this project.')
    else:
        timeline=validate_timeline(conn,workspace['id'],project_id,inputs.get('timeline',{}),require_clips=True)
        if fmt in {'wav','mp3'} and not timeline['master_asset_id']:
            if any(not source(conn,workspace['id'],project_id,clip['asset_id'])['mime_type'].startswith('audio/') for clip in timeline['clips']):fail(422,'audio_source_required','Audio export needs audio clips or a selected master.')
    cap={'id':ident,'mode':'export','model_id':'ffmpeg-editor-v1' if fmt not in {'html','md','pdf'} else 'report-document-v1','route':'editor-export','release_id':'editor-export-v1','price_credits':5,'limits':{'max_duration_seconds':180,'max_clips':16,'max_output_bytes':134217728},'environment_profile':'cpu-dev'}
    if fmt in {'mp4','wav','mp3'}:cap['limits'].update(audio_sample_rate=48000,audio_channels=2)
    resolution={'version':'editor-v1','selection':'explicit','capability_id':ident,'difficulty':'standard','mode_group':'export','task_type':'export','limitation':None,'reason':'Immutable project export snapshot'}
    return cap,resolution

def source_expiry(conn,workspace,body):
    """Derived exports cannot extend the original hosted retention window."""
    from datetime import timedelta
    if body['capability_id'] in {'export-html','export-md','export-pdf'}:
        row=jobs.get_job(conn,workspace,body['input']['report_job_id'])
        from .document_lifecycle import assert_live,expiry
        assert_live(conn,row['payload'])
        normal=row['created_at']+timedelta(days=row['payload']['retention_days'])
        deadline=expiry(row['payload'])
        return min(normal,deadline) if deadline is not None else normal
    timeline=body['input']['timeline']
    identifiers={clip['asset_id'] for clip in timeline['clips']}
    if timeline.get('master_asset_id'):identifiers.add(timeline['master_asset_id'])
    return min(source(conn,workspace,body['project_id'],ident)['expires_at'] for ident in identifiers)

@router.post('/v1/projects/{ident}/exports/quote',status_code=201)
def quote_export(ident:str,body:ExportCreate,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        row=jobs.project(conn,workspace['id'],ident)
        if body.timeline_revision is not None and body.timeline_revision!=row['revision']:fail(409,'revision_conflict','Reload the latest project timeline before exporting.')
        if body.format in {'html','md','pdf'}:
            from .chat_access import assert_job
            assert_job(conn,workspace['id'],user['user_id'],body.report_job_id)
        else:
            assert_timeline_access(conn,workspace['id'],user['user_id'],row['timeline'])
        inputs={'prompt':'Export project','timeline':row['timeline'],'timeline_revision':row['revision'],'report_job_id':body.report_job_id}
        return jobs.quote(conn,workspace,user,{'project_id':ident,'capability_id':'export-'+body.format,'input':inputs,'parameters':{},'consent':None})
