"""Opt-in bounded actual staging generation, serial on the shared GPU."""
import hashlib,io,json,os,subprocess,time,wave
from pathlib import Path
import httpx
import pytest
from q0.test_ledger_integration import reconcile

ROOT=Path(__file__).resolve().parents[3]
pytestmark=pytest.mark.skipif(os.getenv('TULSHE_VERIFY_LIVE_NATIVE')!='1',reason='Explicit bounded local native staging execution required')

CASES=[('song-acestep15','music','song','An original gentle acoustic guitar instrumental with warm piano and a steady beat, no vocals.',{'duration_seconds':10,'bpm':120,'inference_steps':8,'language':'en','seed':42}),
 ('effects-moss','music','effects','Soft rain falling on a wooden roof, gentle ambience, no music or speech.',{'duration_seconds':4,'language':'en','seed':42}),
 ('video-kandinsky6-lite','video','video','A small red paper boat floating slowly on calm water, gentle water sounds, no text or speech.',{'duration_seconds':5,'width':864,'height':480,'num_inference_steps':10,'seed':42})]


@pytest.mark.parametrize('capability,group,task,prompt,parameters',CASES)
def test_actual_native_job_has_one_pinned_settlement_and_fully_decodable_download(wallet_factory,verification_dsn,tmp_path,capability,group,task,prompt,parameters):
    owner=wallet_factory(allowance=1000);cap=next(row for row in owner.capabilities() if row['id']==capability)
    assert cap['available'] and cap['qualified'] is False
    body={'project_id':owner.create_project()['id'],'capability_id':capability,'mode_group':group,'task_type':task,'selection':'explicit','difficulty':'simple','input':{'prompt':prompt},'parameters':parameters}
    response=owner.request('POST','/v1/quotes',json=body);assert response.status_code==201,response.text
    quote=response.json();key='q22-'+quote['id'];first=owner.submit(quote,key);second=owner.submit(quote,key)
    assert first.status_code==second.status_code==202 and first.json()['id']==second.json()['id']
    ident=first.json()['id'];started=time.monotonic();deadline=started+240
    while time.monotonic()<deadline:
        job=owner.request('GET','/v1/jobs/'+ident).json()
        if job['state'] in {'completed','partial','cancelled','failed'}:break
        time.sleep(.2)
    assert job['state']=='completed',job
    manifest=job['result']['assets'][0]
    assert manifest['synthetic'] is False and manifest['qualified'] is False
    for name in ['model_id','release_id','checkpoint_digest','runtime_image_digest']:assert manifest[name]==quote[name]
    signed=owner.request('GET','/v1/assets/'+manifest['asset_id']+'/download');assert signed.status_code==200,signed.text
    download=httpx.get(signed.json()['url'],timeout=25);assert download.status_code==200
    data=download.content;assert len(data)==manifest['size_bytes'] and hashlib.sha256(data).hexdigest()==manifest['sha256']
    if task=='video':
        path=tmp_path/'actual.mp4';path.write_bytes(data);tools=ROOT/'.tools/ffmpeg-7.0.2-amd64-static'
        info=json.loads(subprocess.run([str(tools/'ffprobe'),'-v','error','-count_frames','-show_streams','-of','json',str(path)],capture_output=True,timeout=20,check=True).stdout)
        v=next(row for row in info['streams'] if row['codec_type']=='video');a=next(row for row in info['streams'] if row['codec_type']=='audio')
        assert (v['width'],v['height'],int(v['nb_read_frames']))==(864,480,121) and a['codec_name']=='aac'
        result=subprocess.run([str(tools/'ffmpeg'),'-v','error','-nostdin','-i',str(path),'-threads','2','-f','null','-'],capture_output=True,timeout=30)
        assert result.returncode==0 and result.stderr==b''
        decoded={'video_frames':121,'audio_present':True,'stream_duration_offset_ms':round(abs(float(v['duration'])-float(a['duration']))*1000)}
        assert decoded['stream_duration_offset_ms']<=100
    else:
        with wave.open(io.BytesIO(data),'rb') as stream:
            frames=stream.getnframes();pcm=stream.readframes(frames)
            assert stream.getnchannels()==manifest['channels'] and stream.getframerate()==manifest['sample_rate'] and stream.getsampwidth()==2
            assert len(pcm)==frames*stream.getnchannels()*2 and frames>stream.getframerate()
        decoded={'pcm_frames':frames,'sample_rate':manifest['sample_rate'],'channels':manifest['channels']}
    assert job['charged_credits']==quote['max_credits']==cap['price_credits'] and job['released_credits']==0
    other=wallet_factory();assert other.request('GET','/v1/jobs/'+ident).status_code==404 and other.request('GET','/v1/assets/'+manifest['asset_id']+'/download').status_code==404
    reconcile(verification_dsn,owner.workspace_id)
    folder=os.getenv('TULSHE_VERIFY_EVIDENCE_DIR')
    if folder:
        out=Path(folder);out.mkdir(parents=True,exist_ok=True)
        (out/f'public-{capability}.json').write_text(json.dumps({'synthetic_public_prompt':True,'quote':quote,'job_id':ident,'manifest':manifest,'full_decode':decoded,'charged_credits':job['charged_credits'],'wall_seconds':time.monotonic()-started,'scope':'One actual local staging job; no semantic, lyric-order, voice, lip-sync,locale,load or production qualification.'},indent=2)+'\n')
