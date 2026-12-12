"""CPU-only story API source, policy and routing boundaries; no native calls."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import hashlib,io,wave
from types import SimpleNamespace
from PIL import Image
import pytest
from fastapi import HTTPException
from . import assets,capacity,db,model_preparation as prep,routing,story_video as api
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
        body={'project_id':'p','input':{'prompt':'A synthetic abstract scene.','asset_ids':[]},'parameters':{'duration_seconds':duration}}
        assert api.validate_quote(NoSources(),'w',body,story.cap)=={'master_offset_ms':0,'duration_ms':duration*1000}
        q={**story.cap,'capability_id':story.id,'limits':story.cap['limits'],'parameters':body['parameters']}
        assert capacity.requirements(q)['estimated_gpu_millis']==10800000
        assert story.cap['price_credits']==225 and api.accepted_execution_seconds(q)==10800


@pytest.mark.parametrize('duration',[0,31,2.5,True,'30',None])
def test_invalid_duration_never_reaches_sources(story,duration):
    with pytest.raises(HTTPException)as error:
        api.validate_quote(None,'w',{'project_id':'p','input':{'prompt':'scene'},'parameters':{'duration_seconds':duration}},story.cap)
    assert error.value.status_code==422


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
        api.validate_quote(None,'w',{'project_id':'p','input':{'prompt':'scene',**inputs},'parameters':{}},story.cap)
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
    assert set(re.findall("'([^']+)'",clause))==set(prep.PROFILES)
    assert '21600000'in sql and "WHERE id='gpu-media'"in sql
    assert prep.PreparationCreate(capability_id='video-ltx25').capability_id=='video-ltx25'
    assert prep.PreparationCreate(capability_id='video-wan22').capability_id=='video-wan22'
    assert prep.DEVICES['video-ltx25']==prep.DEVICES['video-wan22']==4
