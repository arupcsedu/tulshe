"""Owned CPU PostgreSQL story lifecycle; inference and moderation are fakes.

Actual source bytes, ownership, crypto, holds, durable intents and publication
are exercised. No CUDA, native generation, qualified moderation or media quality
claim follows from these deliberately synthetic returned output bytes.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib,io,os,wave
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import pytest
from PIL import Image
from fastapi import HTTPException

if os.getenv('TULSHE_STORY_OWNED_TEST')!='1':pytest.skip('Explicit owned story CPU tests required',allow_module_level=True)
if os.getenv('TULSHE_JOB_ACTIVITY_OWNED_TEST')!='1':raise RuntimeError('Standard owned PostgreSQL custody guard required')
from .test_job_activity_owned import owned_custody
from .test_operations import environment
from . import assets,billing,config,db,jobs,runtime_cleanup,safety,story_video,worker,video_planning
from . import video_planning_protocol as protocol
from services.research.video_grounding import ground_context
from services.research.test_video_grounding import FixtureFetcher
from services.workers.media.native import story_video_client as client,story_video_spec as spec
REAL_GENERATE=client.generate_story_video
REAL_PURGE=client.purge_story_video

@pytest.fixture(autouse=True)
def custody(owned_custody):pass


@pytest.fixture(params=['video-ltx25','video-wan22'])
def story(request,environment,monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100');monkeypatch.setenv('TULSHE_MODEL_PREPARATION_ENABLED','0')
    monkeypatch.setenv('TULSHE_STORAGE_BACKEND','local');monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION','1');monkeypatch.setenv('TULSHE_CRYPTO_BACKEND','local')
    monkeypatch.setattr(spec,'source_digest',lambda:'a'*64)
    for p in spec.PROFILES.values():monkeypatch.setenv(p['flag'],'1')
    cfg={ident:spec.runtime_target(ident,'sha256:'+'b'*64,'/synthetic/token',enabled=True)for ident in spec.PROFILES}
    monkeypatch.setattr(spec,'configuration',lambda ident,**_:(deepcopy(cfg[ident]),'synthetic-token'))
    health={ident:spec.health_fields(ident,'sha256:'+'b'*64)for ident in spec.PROFILES}
    cap=next(c for c in spec.capabilities('creator',30,health=health)if c['id']==request.param)
    state=SimpleNamespace(id=request.param,cap=cap,cfg=cfg,env=environment,job=None,generations=0,purges=[],after_native=None,after_scan=None,after_persist=None,output_status='allow',lose_lease=False)
    monkeypatch.setattr(jobs,'capabilities',lambda *_a,**_k:{'capabilities':[deepcopy(state.cap)]})
    def scan(*_a,phase,**_kw):return safety.Decision('allow'if phase=='input'else state.output_status,'synthetic-owned-story','policy-v1','scanner-v1',True)
    monkeypatch.setattr(safety,'scan',scan)
    original_scan=safety.check_output
    def checked(conn,job,**kwargs):
        result=original_scan(conn,job,**kwargs)
        if state.after_scan:state.after_scan(conn)
        return result
    monkeypatch.setattr(safety,'check_output',checked)
    with db.transaction()as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('storyA','workspaceA','Owned story'),('storyOther','workspaceA','Other project'),('storyB','workspaceB','Foreign project')")
        billing.grant(conn,'workspaceA','allowance',1000,'synthetic-owned-story-funding')
        for ident,workspace,project,kind in [('storyImage','workspaceA','storyA','image'),('storyAudio','workspaceA','storyA','audio'),('storyForeign','workspaceB','storyB','audio'),('storyOtherSource','workspaceA','storyOther','image')]:
            path=config.DATA_ROOT/'objects'/workspace/ident;path.parent.mkdir(parents=True,exist_ok=True)
            if kind=='image':Image.new('RGB',(64,64),(30,90,140)).save(path,format='PNG')
            else:
                with wave.open(str(path),'wb')as audio:audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(24000);audio.writeframes(b'\0'*(35*24000*2))
            raw=path.read_bytes();mime='image/png'if kind=='image'else'audio/wav'
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready',%s,%s,%s,%s,%s,'{}',%s)",
                (ident,workspace,project,ident,mime,len(raw),hashlib.sha256(raw).hexdigest(),workspace+'/'+ident,db.now()+timedelta(days=1)))
    state.body={'project_id':'storyA','capability_id':state.id,'mode_group':'video','task_type':'video','selection':'explicit',
                'input':{'prompt':'Scene1: an original abstract shape moves across a plain background.','asset_ids':[]},'parameters':{'resolution':'480p','aspect_ratio':'16:9','duration_seconds':30,'seed':42}}
    def quote(body=None):
        with db.transaction()as conn:
            workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            body=deepcopy(state.body if body is None else body);user={'user_id':'owner'}
            request={'prompt':body['input']['prompt'],'capability_id':state.id,'project_id':body['project_id'],
                     'parameters':deepcopy(body['parameters']),'master_offset_ms':body['input'].get('master_offset_ms',0)}
            for field in('reference_asset_id','master_asset_id'):
                if body['input'].get(field):request[field]=body['input'][field]
            draft=video_planning.create(conn,user,workspace,request,'synthetic-owned-plan-'+uuid4().hex)
            # Explicit synthetic model outputs pass the real protocol, durable
            # draft and approval boundaries. No planning gate is bypassed and
            # no source transport, model preparation or inference is invoked.
            context=protocol.parse_context({'kind':'creative','entities':[],'research_queries':[],
                'user_constraints':[],'explicit_alternate_history':False,'uncertainties':[]},request['prompt'])
            fetcher=FixtureFetcher();grounding=ground_context(context,fetcher=fetcher);assert fetcher.calls==[]
            proposal=protocol.parse_plan({'selected_fact_ids':[],'creative_choices':[],
                'scenes':[{'index':index,'duration_seconds':seconds,
                    'description':'An original abstract shape moves across a plain background.',
                    'fact_ids':[],'creative_choice_ids':[]}for index,seconds in enumerate(protocol.scene_durations(body['parameters']['duration_seconds']))],
                'corrections':[],'unresolved_questions':[]},request['prompt'],context,grounding,body['parameters']['duration_seconds'],state.id)
            critic=protocol.parse_critic({'verdict':'pass','issues':[],'checked_fact_ids':[]},proposal,grounding)
            retained=conn.execute('SELECT * FROM video_prompt_plans WHERE id=%s',(draft['id'],)).fetchone()
            payload=deepcopy(retained['payload']);payload.update(context=context,grounding=grounding,proposal=proposal,critic=critic,next_stage=None)
            conn.execute("UPDATE video_prompt_plans SET state='ready',payload=%s WHERE id=%s",(db.jsonb(payload),draft['id']))
            approved=video_planning.approve(conn,user,workspace,draft['id'],proposal['compiled_prompt'],draft['draft_sha256'])
            assert approved['state']=='approved'
            body['input']['prompt']=approved['approved_prompt']
            body.update(video_plan_id=approved['id'],video_approval_id=approved['approval_id'])
            return jobs.quote(conn,workspace,user,body)
    def admit(q):
        with db.transaction()as conn:
            workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.admit(conn,workspace,{'user_id':'owner'},q['id'],'owned-story-'+q['id'])
    def prepare(body=None):
        state.quote=quote(body);admitted=admit(state.quote);state.job=worker.claim(job_id=admitted['id']);assert state.job and state.job['_lease_token'];return state.job
    def generate(prompt,parameters,output,**kwargs):
        state.generations+=1;q=state.job['payload'];assert kwargs['conditioning_refs']==q['conditioning_refs']
        assert kwargs['request_id']==kwargs['job_id']==state.job['id']and kwargs['workspace_id']=='workspaceA'
        for role in('reference','master'):
            local=kwargs[role]
            if role in q['conditioning_refs']:assert local.asset_id==q['conditioning_refs'][role]['asset_id']and hashlib.sha256(Path(local.path).read_bytes()).hexdigest()==local.sha256
            else:assert local is None
        if state.lose_lease:raise worker.LeaseLost('Synthetic owned lease loss after one durable intent')
        output.write_bytes(b'explicitly-synthetic-owned-video-return')
        p=spec.profile(state.id);duration=parameters['duration_seconds'];raw=output.read_bytes()
        metadata={**{k:q[k]for k in('capability_id','model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')},
            'target':p['target'],'duration_ms':duration*1000,**spec.geometry(state.id,parameters),'output_geometry_policy':'native-64-grid-center-crop-no-rescale','frame_rate':24,'frame_count':duration*24,
            'size_bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'synthetic':False,'qualified':False,
            'native_execution_verified':True,'native_process_drained':True,'original_sources_unchanged':True,'conditioning_refs':deepcopy(q['conditioning_refs']),
            'source_assets':[{'role':role,**{k:q['conditioning_refs'][role][k]for k in('asset_id','workspace_id','mime_type','sha256','size_bytes')}}for role in('reference','master')if role in q['conditioning_refs']]}
        if state.after_native:state.after_native()
        return metadata
    monkeypatch.setattr(client,'generate_story_video',generate)
    monkeypatch.setattr(client,'purge_story_video',lambda ident,workspace,**kw:state.purges.append((ident,workspace,kw['capability_id']))or True)
    original_persist=assets.persist_validated
    def persist(row,path):
        stored=original_persist(row,path)
        if state.after_persist:state.after_persist()
        return stored
    monkeypatch.setattr(assets,'persist_validated',persist)
    safety.set_resolution_handler(worker.resolve_quarantined)
    state.make_quote,state.admit,state.prepare=quote,admit,prepare
    return state


def snapshot(state):
    with db.transaction()as conn:return jobs.internal_job(conn,'workspaceA',state.job['id'])


def no_generation_or_hold():
    with db.transaction()as conn:
        for table in('jobs','reservations','inference_attempts'):assert conn.execute('SELECT count(*) n FROM '+table).fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0


@pytest.mark.parametrize('duration',[1,5,30])
def test_prompt_only_quote_is_bound_and_free_before_admission(story,duration):
    body=deepcopy(story.body);body['parameters']['duration_seconds']=duration;q=story.make_quote(body)
    assert q['conditioning_refs']=={'master_offset_ms':0,'duration_ms':duration*1000}
    assert q['max_credits']==225 and q['limits']['max_execution_seconds']==10800
    no_generation_or_hold()


@pytest.mark.parametrize('changes',[{'master_asset_id':'storyForeign'},{'reference_asset_id':'storyOtherSource'},{'master_asset_id':'missing'},{'master_offset_ms':1},{'performer_consent':{}},{'asset_ids':['storyAudio']},{'lyrics':'hidden'}])
def test_invalid_optional_sources_fail_before_reservation(story,changes):
    body=deepcopy(story.body);body['input'].update(changes)
    with pytest.raises(HTTPException)as error:story.make_quote(body)
    assert error.value.status_code==422;no_generation_or_hold()


@pytest.mark.parametrize('source',['reference','master','both','none'])
def test_complete_control_flow_settles_once_encrypts_and_purges(story,source):
    body=deepcopy(story.body)
    if source in{'reference','both'}:body['input']['reference_asset_id']='storyImage'
    if source in{'master','both'}:body['input'].update(master_asset_id='storyAudio',master_offset_ms=5000)
    story.prepare(body);worker.execute(story.job);value=snapshot(story)
    assert value['state']=='completed'and value['charged_credits']==225 and story.generations==1
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==1
        plan=conn.execute("SELECT data->'activity' a FROM job_events WHERE job_id=%s AND type='activity' AND data->'activity'->>'id'='video-scene-plan'",(story.job['id'],)).fetchone()['a']
        assert plan['agent']=='Video scene planner'and '30-second'in plan['summary']and 'Model calls:0'in plan['decision_summary']
        assert story.body['input']['prompt']not in plan['summary']
        if source=='both':
            assert list(story.job['payload']['conditioning_refs']).index('master')<list(story.job['payload']['conditioning_refs']).index('reference')
            assert [ref['role']for ref in value['result']['assets'][0]['source_assets']]==['reference','master']
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+story.job['id'],)).fetchone()['n']==1
        row=conn.execute('SELECT * FROM assets WHERE id=%s',(value['result']['assets'][0]['asset_id'],)).fetchone()
        assert row['metadata'].get('encryption')and row['expires_at']<=db.now()+timedelta(days=30)
    worker.execute(deepcopy(story.job));assert story.generations==1
    assert runtime_cleanup.cleanup()==1 and story.purges==[(story.job['id'],'workspaceA',story.id)]


@pytest.mark.parametrize('phase',['after_native','after_scan','after_persist'])
def test_source_mutation_at_each_publication_boundary_refunds_without_result(story,phase):
    body=deepcopy(story.body);body['input']['reference_asset_id']='storyImage';story.prepare(body)
    def mutate(conn=None):
        if conn is not None:conn.execute("UPDATE assets SET checksum=repeat('e',64) WHERE id='storyImage'")
        else:
            with db.transaction()as current:current.execute("UPDATE assets SET checksum=repeat('e',64) WHERE id='storyImage'")
    setattr(story,phase,mutate);worker.execute(story.job);value=snapshot(story)
    assert value['state']=='failed'and value['charged_credits']==0 and value['released_credits']==225 and value['result']is None
    assert story.generations==1


def test_reclaimed_intent_never_repeats_native_dispatch(story):
    story.prepare();story.lose_lease=True;worker.execute(story.job);assert story.generations==1
    stale=deepcopy(story.job)
    with db.transaction()as conn:conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 second' WHERE job_id=%s",(story.job['id'],))
    story.job=worker.claim(job_id=story.job['id']);assert story.job;story.lose_lease=False
    with db.transaction()as conn,pytest.raises(worker.LeaseLost):jobs.terminal(conn,'workspaceA',stale['id'],'failed',expected_worker_lease=stale['_lease_token'])
    worker.execute(story.job)
    value=snapshot(story);assert value['state']=='failed'and value['charged_credits']==0 and value['released_credits']==225 and story.generations==1


def test_required_safety_hold_releases_without_regeneration(story):
    story.output_status='review';story.prepare();worker.execute(story.job);value=snapshot(story)
    assert value['state']=='validating'and value['charge_state']=='reserved'and story.generations==1
    case=value['error']['details']['case_id'];env=story.env
    response=env['client'].post('/internal/operations/safety/'+case+'/resolve',headers=env['headers']('operator',private=True),
        json={'decision':'allow','reason':'Explicit synthetic owned control-flow review.','evidence_id':'owned-story-fixture-review'})
    assert response.status_code==200
    value=snapshot(story);assert value['state']=='completed'and value['charged_credits']==225 and story.generations==1


def test_required_safety_release_rejects_changed_source_and_refunds_without_inference(story):
    story.output_status='review';body=deepcopy(story.body);body['input']['reference_asset_id']='storyImage';story.prepare(body);worker.execute(story.job)
    value=snapshot(story);assert value['state']=='validating';case=value['error']['details']['case_id']
    with db.transaction()as conn:conn.execute("UPDATE assets SET checksum=repeat('f',64) WHERE id='storyImage'")
    env=story.env;response=env['client'].post('/internal/operations/safety/'+case+'/resolve',headers=env['headers']('operator',private=True),
        json={'decision':'allow','reason':'Explicit synthetic owned source-withdrawal regression.','evidence_id':'owned-story-fixture-review'})
    assert response.status_code==200
    value=snapshot(story);assert value['state']=='failed'and value['charged_credits']==0 and value['released_credits']==225 and story.generations==1
    with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM quarantined_results').fetchone()['n']==0


def test_queued_source_deletion_cancels_original_without_dispatch_or_hold(story):
    body=deepcopy(story.body);body['input']['reference_asset_id']='storyImage'
    q=story.make_quote(body);job=story.admit(q);story.job={'id':job['id']}
    with db.transaction()as conn:
        assets.tombstone(conn,'workspaceA','storyImage')
        value=jobs.internal_job(conn,'workspaceA',job['id'])
        assert value['state']=='cancelled'and value['cancel_requested']is True
        assert value['charged_credits']==0 and value['released_credits']==225
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==0
        assert conn.execute("SELECT state FROM runtime_purges WHERE job_id=%s",(job['id'],)).fetchone()['state']=='pending'
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0
    assert worker.claim(job_id=job['id'])is None and story.generations==0
    assert runtime_cleanup.cleanup()==1 and story.purges==[(job['id'],'workspaceA',story.id)]


@pytest.mark.parametrize('role,source',[('reference','storyImage'),('master','storyAudio')])
def test_inflight_source_withdrawal_sends_original_native_cancel_and_purge_once(story,monkeypatch,role,source):
    """Real client HTTP/control flow; intercepted worker, no real inference."""
    import httpx
    body=deepcopy(story.body);body['input'][role+'_asset_id']=source;story.prepare(body)
    calls=[]
    def request(req):
        ident=story.job['id'];calls.append((req.method,req.url.path))
        assert req.headers['x-workspace-id']=='workspaceA'
        if req.method=='GET'and req.url.path=='/healthz':return httpx.Response(200,json=spec.health_fields(story.id,story.cfg[story.id]['runtime_image_digest']))
        if req.method=='POST'and req.url.path=='/v1/conditioned/generate':
            posted=__import__('json').loads(req.content)
            assert posted['request_id']==posted['job_id']==ident and posted['workspace_id']=='workspaceA'
            assert posted['conditioning_refs']==story.job['payload']['conditioning_refs']
            story.generations+=1
            with db.transaction()as conn:assets.tombstone(conn,'workspaceA',source)
            return httpx.Response(202,json={'request_id':ident,'workspace_id':'workspaceA','job_id':ident,'state':'processing'})
        if req.method=='POST'and req.url.path=='/v1/conditioned/'+ident+'/cancel':
            return httpx.Response(200,json={'request_id':ident,'state':'processing','cancel_requested':True})
        if req.method=='DELETE'and req.url.path=='/v1/conditioned/'+ident:
            return httpx.Response(200,json={'request_id':ident,'deleted':True,'pending':False})
        raise AssertionError('Unexpected synthetic native request: '+req.method+' '+req.url.path)
    transport=httpx.MockTransport(request)
    monkeypatch.setattr(client,'generate_story_video',lambda *args,**kwargs:REAL_GENERATE(*args,**kwargs,_transport=transport))
    monkeypatch.setattr(client,'purge_story_video',lambda *args,**kwargs:REAL_PURGE(*args,**kwargs,_transport=transport))
    worker.execute(story.job);value=snapshot(story)
    assert value['state']=='cancelled'and value['cancel_requested']is True
    assert value['charged_credits']==0 and value['released_credits']==225 and value['result']is None and story.generations==1
    assert runtime_cleanup.cleanup()==1
    assert calls==[('GET','/healthz'),('POST','/v1/conditioned/generate'),('POST','/v1/conditioned/'+story.job['id']+'/cancel'),('DELETE','/v1/conditioned/'+story.job['id'])]
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==1
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==1
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0
        assert conn.execute("SELECT state FROM runtime_purges WHERE job_id=%s",(story.job['id'],)).fetchone()['state']=='done'


def test_held_source_deletion_revokes_retained_artifact_and_cancels_without_regeneration(story):
    story.output_status='review';body=deepcopy(story.body);body['input']['reference_asset_id']='storyImage';story.prepare(body);worker.execute(story.job)
    assert snapshot(story)['state']=='validating'
    with db.transaction()as conn:
        removed=assets.tombstone(conn,'workspaceA','storyImage')
        assert len(removed)==2
        value=jobs.internal_job(conn,'workspaceA',story.job['id'])
        assert value['state']=='cancelled'and value['charged_credits']==0 and value['released_credits']==225
        assert conn.execute('SELECT count(*) n FROM quarantined_results').fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0
    assert story.generations==1 and runtime_cleanup.cleanup()==1
