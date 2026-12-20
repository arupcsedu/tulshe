"""CPU-only story API source, policy and routing boundaries; no native calls."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import hashlib,io,wave
from types import SimpleNamespace
from PIL import Image
import pytest
from fastapi import HTTPException
from . import assets,capacity,db,model_preparation as prep,routing,story_video as api,video_planning
from services.workers.media.native import story_video_spec as spec


@pytest.fixture(params=['video-ltx25','video-wan22'])
def story(request,monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
    monkeypatch.setattr(spec,'source_digest',lambda:'a'*64)
    for p in spec.PROFILES.values():monkeypatch.setenv(p['flag'],'1')
    cfg={ident:spec.runtime_target(ident,'sha256:'+'b'*64,'/synthetic/token',enabled=True)for ident in spec.PROFILES}
    monkeypatch.setattr(spec,'configuration',lambda ident,**_:(deepcopy(cfg[ident]),'synthetic-token'))
    health={ident:spec.health_fields(ident,'sha256:'+'b'*64)for ident in spec.PROFILES}
    caps=spec.capabilities('creator',30,health=health)
    return SimpleNamespace(id=request.param,cap=next(c for c in caps if c['id']==request.param),caps=caps,cfg=cfg)


def test_prompt_only_duration_receipt_and_flat_price_have_no_asset_queries(story):
    class NoSources:
        def execute(self,*_):raise AssertionError('Prompt-only must not query a source')
    for duration in(1,5,12,30):
        body={'project_id':'p','input':{'prompt':'A synthetic abstract scene.','asset_ids':[]},'parameters':{'resolution':'480p','aspect_ratio':'16:9','duration_seconds':duration}}
        assert api.validate_quote(NoSources(),'w',body,story.cap)=={'master_offset_ms':0,'duration_ms':duration*1000}
        q={**story.cap,'capability_id':story.id,'limits':story.cap['limits'],'parameters':body['parameters']}
        assert capacity.requirements(q)['estimated_gpu_millis']==10800000
        assert story.cap['price_credits']==225 and api.accepted_execution_seconds(q)==10800


@pytest.mark.parametrize('duration',[0,31,2.5,True,'30',None])
def test_invalid_duration_never_reaches_sources(story,duration):
    with pytest.raises(HTTPException)as error:
        api.validate_quote(None,'w',{'project_id':'p','input':{'prompt':'scene'},'parameters':{'resolution':'480p','aspect_ratio':'16:9','duration_seconds':duration}},story.cap)
    assert error.value.status_code==422


@pytest.mark.parametrize('output',spec.output_formats(),ids=lambda row:row['resolution']+'-'+row['aspect_ratio'])
def test_every_delivered_format_is_advertised_and_bound_to_its_native_grid(story,output):
    parameters={'resolution':output['resolution'],'aspect_ratio':output['aspect_ratio'],'duration_seconds':1}
    assert spec.geometry(story.id,parameters)==output
    normalized=spec.settings(story.id,'A cube rotates.',parameters)
    assert set(normalized)=={'resolution','aspect_ratio','width','height','duration_seconds','num_inference_steps','seed'}
    assert normalized['width']==output['width']and normalized['height']==output['height']
    assert output in story.cap['limits']['output_formats']
    assert story.cap['limits']['output_formats_sha256']==spec.formats_digest()
    assert output['native_width']%64==output['native_height']%64==0
    assert output['crop_x']%2==output['crop_y']%2==0
    assert api.validate_quote(None,'w',{'project_id':'p','input':{'prompt':'A cube rotates.'},'parameters':parameters},story.cap)=={'master_offset_ms':0,'duration_ms':1000}


@pytest.mark.parametrize('parameters',[{}, {'resolution':'720p'}, {'aspect_ratio':'9:16'}])
def test_new_public_quotes_require_both_explicit_format_selectors(story,parameters):
    with pytest.raises(HTTPException)as error:
        api.validate_quote(None,'w',{'project_id':'p','input':{'prompt':'scene'},'parameters':parameters},story.cap)
    assert error.value.status_code==422 and error.value.detail['code']=='video_format_required'


@pytest.mark.parametrize('changes',[
    {'resolution':'4k'},{'resolution':True},{'aspect_ratio':'1:1'},{'aspect_ratio':False},
    {'width':480},{'height':854},{'width':854.0},{'height':True},
    {'native_width':896},{'crop_x':20},{'output_geometry_policy':'resize'},
])
def test_arbitrary_or_inconsistent_format_fields_are_rejected_before_sources(story,changes):
    with pytest.raises(HTTPException)as error:
        api.validate_quote(None,'w',{'project_id':'p','input':{'prompt':'scene'},'parameters':{'resolution':'480p','aspect_ratio':'16:9',**changes}},story.cap)
    assert error.value.status_code==422


def test_publication_checks_selected_geometry_instead_of_profile_defaults(story,monkeypatch):
    monkeypatch.setattr(api,'validate_accepted',lambda *_:None)
    parameters={'resolution':'1080p','aspect_ratio':'9:16','duration_seconds':1}
    p=spec.profile(story.id)
    value={**story.cap,'capability_id':story.id,'input':{'prompt':'scene'},'parameters':parameters,
           'conditioning_refs':{'duration_ms':1000,'master_offset_ms':0}}
    manifest={**{k:value[k]for k in('capability_id','model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')},
              'target':p['target'],'duration_ms':1000,**spec.geometry(story.id,parameters),'frame_rate':24,'frame_count':24,
              'output_geometry_policy':'native-64-grid-center-crop-no-rescale','native_execution_verified':True,'native_process_drained':True,
              'synthetic':False,'original_sources_unchanged':True,'conditioning_refs':value['conditioning_refs'],
              'source_assets':[],'size_bytes':12,'sha256':'f'*64}
    assert api.validate_publication(None,value,manifest)==manifest
    for changes in ({'width':p['width'],'height':p['height']},{'aspect_ratio':'16:9'},
                    {'native_width':manifest['native_width']+64},{'crop_x':0},{'output_geometry_policy':'resize'}):
        with pytest.raises(HTTPException)as error:api.validate_publication(None,value,{**manifest,**changes})
        assert error.value.detail['code']=='story_result_binding'


@pytest.mark.parametrize('legacy',[True,False])
def test_plan_history_exposes_frozen_format_without_rewriting_legacy_settings(story,legacy):
    class EmptyRecords:
        def execute(self,*_):return self
        def fetchall(self):return[]
    parameters={'duration_seconds':1}if legacy else{'resolution':'720p','aspect_ratio':'9:16','duration_seconds':1}
    settings=spec.settings(story.id,'scene',parameters)
    row={'id':'vplan_old'if legacy else'vplan_new','workspace_id':'w','project_id':'p','request_hash':'a'*64,
         'created_at':db.now(),'expires_at':db.now()+timedelta(minutes=20),'state':'ready',
         'payload':{'request':{'capability_id':story.id,'prompt':'scene'},'settings':settings}}
    original=deepcopy(row)
    value=video_planning.public(EmptyRecords(),row)
    assert row==original
    if legacy:
        assert 'output_format'not in value
        assert set(settings)=={'width','height','duration_seconds','num_inference_steps','seed'}
    else:
        assert value['output_format']==spec.geometry(story.id,settings)


@pytest.mark.parametrize('field,value',[
    ('model_id','foreign'),('release_id','foreign'),('adapter_digest','c'*64),('conditioning_adapter_digest','c'*64),
    ('runtime_image_digest','sha256:'+'d'*64),('checkpoint_digest','e'*64),('resource_pool_id','gpu-image'),
    ('conditioning',{'target':'foreign'}),('price_credits',0),('limits',{'max_execution_seconds':10800}),
])
def test_changed_profile_policy_or_pins_fail_closed(story,field,value):
    cap=deepcopy(story.cap);cap[field]=value
    with pytest.raises(HTTPException):api.assert_current(cap)


@pytest.mark.parametrize('inputs',[
    {'asset_ids':['hidden']},{'lyrics':'hidden'},{'style':'hidden'},
    {'performer_consent':{}},{'master_offset_ms':1},{'master_offset_ms':True},
    {'master_offset_ms':-1},{'master_offset_ms':120001},
])
def test_extra_or_orphan_inputs_are_not_silently_dropped(story,inputs):
    with pytest.raises(HTTPException)as error:
        api.validate_quote(None,'w',{'project_id':'p','input':{'prompt':'scene',**inputs},'parameters':{'resolution':'480p','aspect_ratio':'16:9'}},story.cap)
    assert error.value.status_code==422


def wav(seconds=35,rate=24000,channels=1,width=2):
    output=io.BytesIO()
    with wave.open(output,'wb')as stream:
        stream.setnchannels(channels);stream.setsampwidth(width);stream.setframerate(rate);stream.writeframes(b'\0'*(int(seconds*rate)*channels*width))
    return output.getvalue()


@pytest.fixture
def source_files(tmp_path,monkeypatch):
    monkeypatch.setattr(assets,'path_for',lambda row:tmp_path/row['object_key'])
    def put(raw,mime='audio/wav'):
        path=tmp_path/'source';path.write_bytes(raw)
        return {'id':'source','workspace_id':'w','object_key':'source','metadata':{},'mime_type':mime,'size_bytes':len(raw),'checksum':hashlib.sha256(raw).hexdigest()}
    return put


def test_actual_pcm_source_supports_full30seconds_at_nonzero_offset(source_files):
    api._source_bytes(source_files(wav()),'master',30000,5000)
    with pytest.raises(HTTPException):api._source_bytes(source_files(wav()),'master',30000,5001)


@pytest.mark.parametrize('raw,mime',[(wav(rate=16000),'audio/wav'),(wav(width=4),'audio/wav'),(wav(channels=3),'audio/wav'),(wav(seconds=121),'audio/wav'),(wav(),'audio/mpeg'),(wav()[:-1],'audio/wav'),(b'not a wav','audio/wav')])
def test_actual_wav_bytes_reject_corruption_and_unsupported_formats(source_files,raw,mime):
    with pytest.raises(HTTPException):api._source_bytes(source_files(raw,mime),'master',30000,0)


def test_actual_image_bytes_are_decoded_and_cannot_use_manifest_as_proof(source_files):
    raw=io.BytesIO();Image.new('RGB',(64,64),(20,30,40)).save(raw,format='PNG')
    row=source_files(raw.getvalue(),'image/png');api._source_bytes(row,'reference',30000,0)
    for patch in({'checksum':'f'*64},{'mime_type':'image/jpeg'},{'size_bytes':row['size_bytes']+1}):
        with pytest.raises(HTTPException):api._source_bytes({**row,**patch},'reference',30000,0)
    with pytest.raises(HTTPException):api._source_bytes(source_files(b'fake validated pixels','image/png'),'reference',30000,0)


def test_source_expiry_has_a_policy_bound_without_optional_sources():
    base=db.now();plain={'retention_days':30,'conditioning_refs':{'duration_ms':30000,'master_offset_ms':0}}
    assert base+timedelta(days=29)<api.source_expiry(plain)<base+timedelta(days=31)
    expiry=base+timedelta(hours=1);plain['conditioning_refs']['master']={'expires_at':expiry.isoformat()}
    assert api.source_expiry(plain)==expiry


def test_auto_prefers_wan_standard_and_ltx_advanced_and_rejects_required_sources(story):
    for level,ident in [('simple','video-wan22'),('standard','video-wan22'),('advanced','video-ltx25')]:
        cap,meta=routing.resolve(story.caps,{'capability_id':'auto','mode_group':'video','difficulty':level})
        assert cap['id']==ident and meta['selection']=='auto'
    required=deepcopy(story.caps)
    for cap in required:cap['conditioning']['master_audio']='required'
    with pytest.raises(HTTPException):routing.resolve(required,{'capability_id':'auto','mode_group':'video'})


def test_additive045_allows_exact11_pairs_and_one_media_execution_ceiling():
    sql=(prep.ROOT/'services/api/migrations/045_model_preparations_story_video.sql').read_text()
    clause=sql.split('-- One physical')[0]
    import re
    historical={'text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16','image-flux-klein','song-acestep15','video-kandinsky6-lite','video-kandinsky-native720','video-wan22-performer','video-ltx25-audio','video-ltx25','video-wan22'}
    assert set(re.findall("'([^']+)'",clause))==historical
    reference=(prep.ROOT/'services/api/migrations/048_model_preparations_image_reference.sql').read_text()
    assert set(re.findall("'([^']+)'",reference))==historical|{'image-flux-klein-edit'}
    assert '21600000'in sql and "WHERE id='gpu-media'"in sql
    assert prep.PreparationCreate(capability_id='video-ltx25').capability_id=='video-ltx25'
    assert prep.PreparationCreate(capability_id='video-wan22').capability_id=='video-wan22'
    assert prep.DEVICES['video-ltx25']==prep.DEVICES['video-wan22']==4
