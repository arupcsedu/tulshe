"""Scoped retained MP4 projection; synthetic CPU bytes are not model evidence."""
import pytest
from . import assets,billing,db,jobs,model_lab as lab,model_lab_production_jobs as media,safety,worker
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary
from .test_model_lab_production_owned import approved,create,private
from .test_model_lab_production_jobs_owned import complete_native


@pytest.fixture
def videos(approved):
 env=approved['env'];env['monkeypatch'].setenv('TULSHE_GPU_PROFILE','two-a100')
 env['monkeypatch'].setattr(safety,'scan',lambda *_a,**_k:safety.Decision('allow','explicit-synthetic-artifact-test','policy-v1','scanner-v1',True))
 # This suite verifies delivery/integrity only; actual isolated MP4 decoding is
 # exercised by the separate canonical-media tests and is not claimed here.
 env['monkeypatch'].setattr(media,'validate_file',lambda *_a,**_k:None)
 with db.transaction()as conn:billing.grant(conn,'workspaceA','allowance',3000,'owned-artifact-funding')
 response=create(approved);assert response.status_code==201,response.text
 parent=lab.claim('artifact-coordinator');env['pair']=parent['config']['production'];raw=b'Explicit synthetic owned test bytes'*100
 asset_ids={}
 for variant in ['baseline','candidate']:
  with db.transaction()as conn:admitted=media.create_children(conn,parent)
  child=worker.claim(job_id=admitted['jobs'][variant]['id']);assert child and child['_lease_token']
  metadata=complete_native(env,child)
  path=worker.attempt_folder(child)/'video.mp4';path.parent.mkdir(parents=True);path.write_bytes(raw)
  result={'provenance':{'environment_profile':'gpu-staging','synthetic':False,'engine':'native-story-video',
   **{k:child['payload'][k]for k in ('model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')}}}
  worker._publish(child,result,path,'video/mp4',metadata)
  with db.transaction()as conn:
   stored=jobs.internal_job(conn,'workspaceA',child['id']);assert stored['state']=='completed'
   asset_ids[variant]=stored['result']['assets'][0]['asset_id']
 return {'approved':approved,'env':env,'parent':parent,'raw':raw,'assets':asset_ids}


def get(videos):
 env=videos['env'];return env['client'].get('/v1/model-lab/experiments/'+videos['parent']['id'],headers=env['headers']('operator'))


def test_actual_retained_assets_project_two_authenticated_mp4_previews(videos):
 response=get(videos);assert response.status_code==200,response.text
 previews=response.json()['artifacts'];assert len(previews)==2
 assert {p['filename']for p in previews}=={'baseline.mp4','candidate.mp4'}
 assert {p['role']for p in previews}=={'baseline-preview','candidate-preview'}
 assert all(p['mime_type']=='video/mp4'and p['sample_id']=='production-pair-seed-42'and p['seed']==42 for p in previews)
 env=videos['env']
 for entry in previews:
  read=env['client'].get(entry['url'],headers=env['headers']('owner'))
  assert read.status_code==200 and read.content==videos['raw']
  assert read.headers['content-type']=='video/mp4'and read.headers['cache-control']=='private, no-store'
  assert read.headers['etag']=='"'+entry['sha256']+'"'and read.headers['content-disposition'].startswith('inline;')
  assert env['client'].get(entry['url']).status_code==401
  assert env['client'].get(entry['url'],headers=env['headers']('other','workspaceB')).status_code==404
 assert response.json()['candidate_version_id']is None and response.json()['release_gate']['qualified']is False
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM model_lab_versions').fetchone()['n']==0


def test_retained_historical_mp4_does_not_need_new_runtime_admission(videos):
 approved=videos['approved'];approved['document']['enabled']=False;private(approved['path'],approved['document'])
 response=get(videos);assert response.status_code==200 and len(response.json()['artifacts'])==2
 entry=response.json()['artifacts'][0]
 assert videos['env']['client'].get(entry['url'],headers=videos['env']['headers']()).content==videos['raw']


@pytest.mark.parametrize('damage',['expired','rejected','changed_bytes','wrong_pair'])
def test_expired_unsafe_corrupt_or_rebound_media_is_never_served(videos,damage):
 env=videos['env'];url='/v1/model-lab/experiments/'+videos['parent']['id']+'/artifacts/baseline.mp4'
 with db.transaction()as conn:
  asset=conn.execute('SELECT * FROM assets WHERE id=%s',(videos['assets']['baseline'],)).fetchone()
  if damage=='expired':conn.execute("UPDATE assets SET expires_at=now()-interval '1 second'WHERE id=%s",(asset['id'],))
  if damage=='rejected':conn.execute("UPDATE assets SET status='rejected'WHERE id=%s",(asset['id'],))
  if damage=='wrong_pair':
   manifest=dict(asset['metadata']['manifest']);manifest['pair_digest']='0'*64
   conn.execute("UPDATE assets SET metadata=jsonb_set(metadata,'{manifest}',%s)WHERE id=%s",(db.jsonb(manifest),asset['id']))
 if damage=='changed_bytes':assets.path_for(asset).write_bytes(b'Corrupt stored encrypted artifact')
 read=env['client'].get(url,headers=env['headers']('operator'));assert read.status_code==404
