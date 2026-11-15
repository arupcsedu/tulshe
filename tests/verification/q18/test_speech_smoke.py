"""One genuine native speech job; independent PCM decode/hash and settlement."""
from array import array
import hashlib,io,json,os
from pathlib import Path
import wave
import httpx
import pytest
from q0.test_ledger_integration import reconcile
from q13.test_editor import wait_terminal


@pytest.mark.skipif(os.getenv('TULSHE_VERIFY_LIVE_SPEECH')!='1',reason='Explicit bounded native speech GPU reservation required')
def test_one_actual_pinned_english_stock_voice_wav_publication(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=1000);cap=next(c for c in owner.capabilities() if c['id']=='speech-qwen3-06b')
    assert cap['available'] and cap['qualified'] is False and cap['voices']==['Ryan','Aiden']
    response=owner.request('POST','/v1/quotes',json={'project_id':owner.create_project()['id'],'capability_id':cap['id'],'mode_group':'music','task_type':'speech','selection':'explicit','difficulty':'standard','input':{'prompt':'Welcome to Tulshe.'},'parameters':{'voice':'Ryan','language':'en','duration_seconds':15,'seed':42}})
    assert response.status_code==201,response.text
    quote=response.json();key='q18-speech-'+quote['id']
    first,second=owner.submit(quote,key),owner.submit(quote,key)
    assert first.status_code==second.status_code==202 and first.json()['id']==second.json()['id']
    job=wait_terminal(owner,first.json()['id']);assert job['state']=='completed',job
    manifest=job['result']['assets'][0]
    assert manifest['synthetic'] is False and manifest['environment_profile']=='gpu-staging' and manifest['qualified'] is False
    for name in ['model_id','release_id','checkpoint_digest','runtime_image_digest']:assert manifest[name]==quote[name],name
    assert manifest['upstream_revision']==quote['checkpoint_revision'] and manifest['voice']=='Ryan' and manifest['language']=='en' and manifest['seed']==42
    assert manifest['mime_type']=='audio/wav' and manifest['sample_rate']==24000 and manifest['channels']==1
    signed=owner.request('GET',f"/v1/assets/{manifest['asset_id']}/download");assert signed.status_code==200,signed.text
    downloaded=httpx.get(signed.json()['url'],timeout=20);assert downloaded.status_code==200
    assert hashlib.sha256(downloaded.content).hexdigest()==manifest['sha256'] and len(downloaded.content)==manifest['size_bytes']
    with wave.open(io.BytesIO(downloaded.content),'rb') as stream:
        assert stream.getframerate()==24000 and stream.getnchannels()==1 and stream.getsampwidth()==2 and stream.getcomptype()=='NONE'
        frames=stream.getnframes();pcm=stream.readframes(frames)
        assert len(pcm)==frames*2 and 2400<=frames<=15*24000
        assert abs(frames/24-manifest['duration_ms'])<=1
        samples=array('h',pcm);assert max(abs(x) for x in samples)>16
    assert job['charged_credits']==quote['max_credits']==60 and job['released_credits']==0
    other=wallet_factory();assert other.request('GET',f"/v1/assets/{manifest['asset_id']}/download").status_code==404
    reconcile(verification_dsn,owner.workspace_id)
    folder=os.environ.get('TULSHE_VERIFY_EVIDENCE_DIR')
    if folder:
        target=Path(folder);target.mkdir(parents=True,exist_ok=True)
        (target/'public-speech.json').write_text(json.dumps({'synthetic_prompt':True,'job_id':job['id'],'quote':quote,'manifest':manifest,'independent_full_pcm_decode':True,'decoded_frames':frames,'charged_credits':job['charged_credits'],'quality':'Not independently listened to or human-quality qualified.'},indent=2)+'\n')
