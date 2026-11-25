"""P2 public editorial jobs: real codecs, immutable inputs and independent decode."""
from array import array
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import html
import io
import json
import math
from pathlib import Path
import shutil
import subprocess
import time
import wave

import httpx
from PIL import Image
import psycopg
import pytest
from q0.test_ledger_integration import reconcile
from q0.test_public_api import error_code

ROOT=Path(__file__).resolve().parents[3]


def upload(owner,project,payload,mime,filename):
    reserved=owner.request('POST','/v1/assets/uploads',json={'project_id':project['id'],'filename':filename,'mime_type':mime,'size_bytes':len(payload),'sha256':hashlib.sha256(payload).hexdigest()})
    assert reserved.status_code==201,reserved.text
    value=reserved.json();ident=value['asset']['id']
    sent=httpx.put(value['upload_url'],content=payload,headers=value['headers'],timeout=20)
    assert sent.status_code in {200,201,204},sent.text
    ready=owner.request('POST',f'/v1/assets/{ident}/complete',json={})
    assert ready.status_code==200 and ready.json()['state']=='ready',ready.text
    return ready.json()


def download(owner,ident):
    signed=owner.request('GET',f'/v1/assets/{ident}/download')
    assert signed.status_code==200,signed.text
    response=httpx.get(signed.json()['url'],timeout=30)
    assert response.status_code==200,response.text
    return response.content


def pcm_wave():
    samples=array('h')
    for index in range(3*48000):
        value=round(10000*math.sin(2*math.pi*317*index/48000))
        samples.extend([value,-value])
    if __import__('sys').byteorder!='little':samples.byteswap()
    pcm=samples.tobytes();output=io.BytesIO()
    with wave.open(output,'wb') as stream:
        stream.setnchannels(2);stream.setsampwidth(2);stream.setframerate(48000);stream.writeframes(pcm)
    return output.getvalue(),pcm


@pytest.fixture
def editing_sources(wallet_factory):
    owner=wallet_factory(allowance=1000);project=owner.create_project();pictures=[]
    for color in [(10,30,220),(220,25,15)]:
        output=io.BytesIO();Image.new('RGB',(320,256),color).save(output,'PNG')
        pictures.append(upload(owner,project,output.getvalue(),'image/png','synthetic-still.png'))
    payload,pcm=pcm_wave();master=upload(owner,project,payload,'audio/wav','immutable-master.wav')
    return owner,project,pictures,master,pcm


def timeline(pictures,master):
    return {'clips':[{'asset_id':p['id'],'offset_ms':0,'duration_ms':500,'fade_in_ms':0,'fade_out_ms':0} for p in pictures],
        'captions':[],'master_asset_id':master['id'],'master_offset_ms':500,'width':320,'height':256}


def save(owner,project,value,revision=1):
    response=owner.request('PUT',f"/v1/projects/{project['id']}/timeline",json={'base_revision':revision,'timeline':value})
    assert response.status_code==200,response.text
    return response.json()


def quote_export(owner,project,fmt,revision=2,**extra):
    response=owner.request('POST',f"/v1/projects/{project['id']}/exports/quote",json={'format':fmt,'timeline_revision':revision,**extra})
    assert response.status_code in {200,201},response.text
    assert response.json()['capability_id']=='export-'+fmt
    return response.json()


def wait_terminal(owner,ident):
    deadline=time.monotonic()+45
    while time.monotonic()<deadline:
        response=owner.request('GET',f'/v1/jobs/{ident}')
        assert response.status_code==200,response.text
        job=response.json()
        if job['state'] in {'completed','partial','cancelled','failed'}:return job
        time.sleep(.05)
    raise AssertionError(f'Export never became terminal: {job}')


def ffmpeg():
    result=shutil.which('ffmpeg')
    if result:return result
    paths=list((ROOT/'.tools').glob('ffmpeg-*-static/ffmpeg'))
    assert paths,'Independent decode requires provisioned FFmpeg'
    return str(paths[0])


@pytest.mark.parametrize('source_kind',['stills','aac-video'])
def test_public_mp4_without_master_preserves_audio_order_or_silence(editing_sources,verification_dsn,tmp_path,source_kind):
    owner,project,pictures,_,_=editing_sources
    sources=pictures
    if source_kind=='aac-video':
        sources=[]
        for index,(color,frequency) in enumerate([('blue',330),('red',660)]):
            path=tmp_path/f'input-{index}.mp4'
            subprocess.run([ffmpeg(),'-v','error','-nostdin','-y','-f','lavfi','-i',f'color=c={color}:s=320x256:r=24','-f','lavfi','-i',f'sine=frequency={frequency}:sample_rate=48000','-t','0.5','-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-c:a','aac','-ac','2',str(path)],check=True,timeout=20,capture_output=True)
            sources.append(upload(owner,project,path.read_bytes(),'video/mp4',path.name))
    value=timeline(sources,{'id':None});value['master_offset_ms']=0
    saved=save(owner,project,value);quote=quote_export(owner,project,'mp4',saved['revision'])
    accepted=owner.submit(quote);assert accepted.status_code==202,accepted.text
    job=wait_terminal(owner,accepted.json()['id']);assert job['state']=='completed',job
    manifest=job['result']['assets'][0]
    assert manifest['master'] is None and manifest['audio_present'] is True
    assert manifest['caption_mode'] is None and manifest['captions']==[]
    assert manifest['duration_ms']==1000 and [r['asset_id'] for r in manifest['source_assets']]==[r['id'] for r in sources]
    content=download(owner,manifest['asset_id']);assert hashlib.sha256(content).hexdigest()==manifest['sha256']
    result=tmp_path/'output.mp4';result.write_bytes(content)
    decoded=subprocess.run([ffmpeg(),'-v','error','-xerror','-nostdin','-i',str(result),'-map','0:a:0','-ar','48000','-ac','2','-c:a','pcm_s16le','-f','s16le','-'],check=True,capture_output=True,timeout=20).stdout
    samples=array('h',decoded)
    if __import__('sys').byteorder!='little':samples.byteswap()
    assert 48000<=len(samples)//2<=49152
    if source_kind=='stills':assert not any(samples)
    else:
        for start,frequency in [(4800,330),(28800,660)]:
            window=samples[start*2:(start+9600)*2:2]
            crossings=sum(a<=0<b for a,b in zip(window,window[1:]))
            assert abs(crossings/.2-frequency)<=10
            assert sum(v*v for v in window)/len(window)>100000
    for source in sources:assert hashlib.sha256(download(owner,source['id'])).hexdigest()==source['sha256']
    assert job['charged_credits']==quote['max_credits'] and job['released_credits']==0
    reconcile(verification_dsn,owner.workspace_id)


def test_timeline_snapshot_has_optimistic_concurrency_without_reserving_credits(editing_sources):
    owner,project,pictures,master,_=editing_sources
    initial=owner.request('GET',f"/v1/projects/{project['id']}/timeline")
    assert initial.status_code==200 and initial.json()['revision']==1,initial.text
    value=timeline(pictures,master);before=owner.request('GET','/v1/billing/credits').json()
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda _:owner.request('PUT',f"/v1/projects/{project['id']}/timeline",json={'base_revision':1,'timeline':value}),range(2)))
    assert sorted(r.status_code for r in responses)==[200,409],[(r.status_code,r.text) for r in responses]
    assert error_code(next(r for r in responses if r.status_code==409))=='revision_conflict'
    assert owner.request('GET','/v1/billing/credits').json()==before
    items=owner.request('GET',f"/v1/projects/{project['id']}/assets").json()['items']
    assert {p['id'] for p in items}=={master['id'],*(p['id'] for p in pictures)}


@pytest.mark.parametrize('change',[
    {'width':321},{'width':1920,'height':1920},
    {'clips':[{'asset_id':'missing','duration_ms':500}]},
    {'clips':[{'asset_id':'PICTURE','duration_ms':500,'offset_ms':1}]},
    {'clips':[{'asset_id':'PICTURE','duration_ms':500,'fade_in_ms':300,'fade_out_ms':300}]},
    {'clips':[{'asset_id':'MASTER','duration_ms':2000,'offset_ms':2000}]},
    {'master_asset_id':'PICTURE'}, {'master_offset_ms':2900},
    {'captions':[{'start_ms':500,'end_ms':400,'text':'Wrong order'}]},
    {'captions':[{'start_ms':0,'end_ms':1500,'text':'Too long'}]},
    {'captions':[{'start_ms':0,'end_ms':500,'text':'Control\x00character'}]},
    {'clips':[{'asset_id':'PICTURE','duration_ms':180000},{'asset_id':'PICTURE','duration_ms':500}]},
])
def test_invalid_editor_parameters_fail_without_a_job_or_hold(editing_sources,change):
    owner,project,pictures,master,_=editing_sources;value=timeline(pictures,master)
    value.update(json.loads(json.dumps(change).replace('PICTURE',pictures[0]['id']).replace('MASTER',master['id'])))
    before=owner.request('GET','/v1/billing/credits').json()
    response=owner.request('PUT',f"/v1/projects/{project['id']}/timeline",json={'base_revision':1,'timeline':value})
    assert response.status_code==422,response.text
    assert owner.request('GET','/v1/jobs').json()['items']==[]
    assert owner.request('GET','/v1/billing/credits').json()==before


def test_foreign_and_other_project_editor_sources_are_unavailable(editing_sources,wallet_factory):
    owner,project,pictures,master,_=editing_sources;other=wallet_factory()
    for suffix in ['assets','timeline']:
        assert other.request('GET',f"/v1/projects/{project['id']}/{suffix}").status_code==404
    unrelated=owner.create_project();value=timeline(pictures,master)
    response=owner.request('PUT',f"/v1/projects/{unrelated['id']}/timeline",json={'base_revision':1,'timeline':value})
    assert response.status_code==422,response.text
    assert other.request('POST',f"/v1/projects/{project['id']}/exports/quote",json={'format':'mp4'}).status_code==404


@pytest.mark.parametrize('fmt',['wav','mp3','mp4'])
def test_real_export_pins_master_sources_snapshot_and_one_settlement(editing_sources,verification_dsn,tmp_path,fmt):
    owner,project,pictures,master,pcm=editing_sources;value=timeline(pictures,master)
    value['captions']=[{'start_ms':0,'end_ms':800,'text':'Independent synthetic caption'}]
    saved=save(owner,project,value);quote=quote_export(owner,project,fmt,saved['revision'])
    key='q13-export-'+quote['id'];first=owner.submit(quote,key);second=owner.submit(quote,key)
    assert first.status_code in {200,201,202} and second.status_code in {200,201,202},first.text
    assert first.json()['id']==second.json()['id']
    job=wait_terminal(owner,first.json()['id']);assert job['state']=='completed',job
    assert job['charged_credits']==quote['max_credits']==5
    manifest=job['result']['assets'][0]
    assert manifest['originals_immutable'] is True and manifest['timeline_revision']==2
    assert manifest['captions']==value['captions']
    assert manifest['caption_mode']==('burned_in' if fmt=='mp4' else None)
    assert [p['asset_id'] for p in manifest['source_assets']]==[p['id'] for p in pictures]
    assert manifest['master']['asset_id']==master['id'] and manifest['master']['sha256']==master['sha256']
    assert manifest['master']['offset_ms']==500 and manifest['master']['duration_ms']==1000
    assert abs(manifest['duration_ms']-1000)<=100
    result=download(owner,manifest['asset_id'])
    assert hashlib.sha256(result).hexdigest()==manifest['sha256'] and len(result)==manifest['size_bytes']
    path=tmp_path/f'export.{fmt}';path.write_bytes(result)
    subprocess.run([ffmpeg(),'-v','error','-i',str(path),'-f','null','-'],check=True,timeout=20,capture_output=True)
    if fmt=='wav':
        with wave.open(io.BytesIO(result),'rb') as decoded:
            assert decoded.getnchannels()==2 and decoded.getframerate()==48000 and decoded.getsampwidth()==2
            assert decoded.readframes(decoded.getnframes())==pcm[24000*4:72000*4],'Master PCM excerpt changed during WAV composition'
    elif fmt=='mp4':
        assert (manifest['width'],manifest['height'])==(320,256) and manifest['caption_mode']=='burned_in'
        for instant,wanted in [(.1,(10,30,220)),(.8,(220,25,15))]:
            frame=subprocess.run([ffmpeg(),'-v','error','-ss',str(instant),'-i',str(path),'-frames:v','1','-vf','crop=2:2:4:4,format=rgb24','-f','rawvideo','-'],check=True,timeout=20,capture_output=True).stdout
            assert len(frame)==12
            assert all(abs(actual-expect)<=15 for actual,expect in zip(frame[:3],wanted)),(instant,list(frame[:3]),wanted)
    for asset in [master,*pictures]:assert hashlib.sha256(download(owner,asset['id'])).hexdigest()==asset['sha256']
    with psycopg.connect(verification_dsn) as conn:assert conn.execute("SELECT count(*) FROM journals WHERE operation_id=%s",('settle:'+job['id'],)).fetchone()[0]==1
    reconcile(verification_dsn,owner.workspace_id)


def test_quote_pins_old_editor_snapshot_and_deleted_source_blocks_new_admission(editing_sources):
    owner,project,pictures,master,_=editing_sources
    save(owner,project,timeline(pictures,master));old=quote_export(owner,project,'wav')
    changed=timeline(pictures[:1],master);save(owner,project,changed,2)
    submitted=owner.submit(old);assert submitted.status_code in {200,201,202},submitted.text
    job=wait_terminal(owner,submitted.json()['id']);assert job['state']=='completed',job
    assert job['result']['assets'][0]['timeline_revision']==2
    assert len(job['result']['assets'][0]['source_assets'])==2
    fresh=quote_export(owner,project,'wav',3)
    assert owner.request('DELETE',f"/v1/assets/{master['id']}").status_code==200
    blocked=owner.submit(fresh)
    assert blocked.status_code==422 and error_code(blocked)=='asset_not_ready',blocked.text
    assert owner.request('GET','/v1/billing/credits').json()['held_credits']==0


def test_html_report_export_keeps_evidence_partial_markers_and_escapes_markup(wallet_factory):
    owner=wallet_factory(allowance=1000);project=owner.create_project()
    cap=next(c for c in owner.capabilities() if c['id']=='research-brief')
    quote=owner.quote(project,cap,prompt='Renewable energy evidence <script>alert(1)</script>',parameters={'max_searches':4,'max_pages':3})
    admitted=owner.submit(quote);assert admitted.status_code in {200,201,202},admitted.text
    report_job=wait_terminal(owner,admitted.json()['id']);assert report_job['state'] in {'completed','partial'},report_job
    report=report_job['result']['report'];assert report['sources'] and report['claims']
    export_quote=quote_export(owner,project,'html',1,report_job_id=report_job['id'])
    sent=owner.submit(export_quote);assert sent.status_code in {200,201,202},sent.text
    job=wait_terminal(owner,sent.json()['id']);assert job['state']=='completed',job
    manifest=job['result']['assets'][0];assert manifest['mime_type']=='text/html'
    output=download(owner,manifest['asset_id']).decode('utf-8');plain=html.unescape(output)
    assert '<script' not in output.lower()
    assert report['coverage'] in output and report['completion_reason'] in output
    for claim in report['claims']:assert claim['text'] in plain
    for source in report['sources']:
        assert source['title'] in plain and source['url'] in plain and source['retrieved_at'] in plain and source['digest'] in plain
    assert manifest['source_job_id']==report_job['id']
