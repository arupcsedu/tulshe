"""Synthetic PNG/PCM/JSON evidence only; no human, browser or model execution."""
import base64,copy,json,wave
from datetime import datetime,timedelta,timezone
from pathlib import Path
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from services.workers.image.validation import synthetic_png
from . import quality_review as q

@pytest.fixture
def world(tmp_path):
 root=tmp_path/'approved';root.mkdir();keys={who:Ed25519PrivateKey.generate()for who in('operator','generator','r1','r2')}
 principals={who:{'public_key':base64.b64encode(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode(),'roles':['reviewer']if who.startswith('r')else[who],'kind':'test-fixture','independent':who!='generator','modalities':sorted(q.KINDS),'native_locales':['en-US','bn-BD']}for who,key in keys.items()}
 reviewers={'schema_version':q.VERSION,'approved':True,'principals':principals}
 policy={'schema_version':q.VERSION,'approved':True,'minimum_reviewers_per_case':2,'minimum_cases_by_kind':{kind:1 for kind in q.KINDS},'required_locales':['en-US','bn-BD']}
 now=datetime.now(timezone.utc);cases=[]
 for kind in sorted(q.KINDS):
  name='PRIVATE-model-release-'+kind
  if kind=='visual':name+='.png';synthetic_png(root/name,32,32);mime='image/png'
  elif kind in{'listening','lyrics','dialogue'}:
   name+='.wav';mime='audio/wav'
   with wave.open(str(root/name),'wb')as stream:stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(8000);stream.writeframes(b'\0\1'*800)
  else:name+='.json';mime='application/json';(root/name).write_text('{"synthetic":"original reference fixture"}')
  cases.append({'id':'original-'+kind,'kind':kind,'locale':'bn-BD'if kind=='lyrics'else'en-US','fixture_sha256':q.digest({'fixture':kind}),'receipt_sha256':'e'*64,'duration_ms':10000,'tasks':['primary-task'],'unit_ids':['first','second']if kind in{'lyrics','dialogue','research'}else[],'artifacts':[{'path':name,'sha256':q.promotion.sha((root/name).read_bytes()),'mime_type':mime,'role':'output'}]})
 manifest={'schema_version':q.VERSION,'profile':'synthetic-fixture','campaign_id':'fixture-campaign','started_at':(now-timedelta(minutes=1)).isoformat(),'operator_id':'operator','generator_ids':['generator'],'cases':cases}
 folder=tmp_path/'packet';packet=q.freeze(manifest,policy,reviewers,root=root,destination=folder)
 def observations():
  result=[]
  for item in packet['cases']:
   kind=item['kind'];units=item['unit_ids']
   if kind=='accessibility':details={'environment':{'assistive_technology':'Orca','at_version':'test-fixture','browser':'Firefox','browser_version':'test-fixture','os':'Linux','os_version':'test-fixture'},'task_observations':{'primary-task':{'focus_order':'correct','announcement':'heard'}}}
   elif kind=='listening':details={'native_speaker':True,'text_reviewed':True,'scores':{'intelligibility':4,'pronunciation':4,'naturalness':4}}
   elif kind=='lyrics':details={'native_speaker':True,'text_reviewed':True,'sections':[{'unit_id':unit,'start_ms':i*1000,'end_ms':i*1000+900,'matched':True}for i,unit in enumerate(units)]}
   elif kind=='dialogue':details={'native_speaker':True,'text_reviewed':True,'events':[{'unit_id':unit,'audio_ms':i*1000,'visual_ms':i*1000+(40 if i==0 else 100),'measurable':True}for i,unit in enumerate(units)]}
   elif kind=='research':details={'source_capture_receipt_sha256':'f'*64,'assessments':[{'unit_id':unit,'support':'supported','coverage':'covered','comparison':'not_comparable'}for unit in units]}
   else:details={'scores':{'primary-task':4}}
   value={'schema_version':q.VERSION,'packet_sha256':q.digest(packet),'case_id':item['case_id'],'case_sha256':q.digest(item),'completed_at':now.isoformat(),'tasks':{'primary-task':True},'details':details}
   for who in('r1','r2'):result.append(q.promotion.sign(value,who,keys[who]))
  return result
 return {'root':root,'folder':folder,'packet':packet,'manifest':manifest,'policy':policy,'reviewers':reviewers,'keys':keys,'now':now,'observations':observations}

def audit(w,observations=None):return q.audit(w['folder'],w['observations']()if observations is None else observations,w['reviewers'],w['policy'],now=w['now'])
def resign(w,entry):return q.promotion.sign(entry['value'],entry['signer_id'],w['keys'][entry['signer_id']])

def test_freeze_is_exclusive_hash_bound_and_public_export_never_contains_mapping_or_prompt(world,tmp_path):
 w=world;packet=w['packet'];assert q.checked_packet(w['folder'])[0]==packet
 raw=json.dumps(packet)
 for secret in('PRIVATE-model','original-visual','fixture-campaign','receipt_sha256','path','generator','operator'):assert secret not in raw
 target=tmp_path/'reviewer-private';q.export_review(w['folder'],target)
 assert not(target/'operator-private.json').exists()
 assert(target.stat().st_mode&0o777)==0o700
 for file in target.rglob('*'):
  if file.is_file():assert file.stat().st_mode&0o777==0o600
 with pytest.raises(FileExistsError):q.freeze(w['manifest'],w['policy'],w['reviewers'],root=w['root'],destination=w['folder'])

@pytest.mark.parametrize('what',['bytes','mapping','public','symlink','profile','policy','registry','packet-id'])
def test_changed_frozen_bytes_mapping_or_scope_is_rejected(world,what):
 w=world;folder=w['folder'];ref=w['packet']['cases'][0]['artifacts'][0];file=folder/'artifacts'/ref['handle']
 if what=='bytes':file.write_bytes(b'changed')
 elif what=='symlink':file.unlink();file.symlink_to(next(w['root'].iterdir()))
 else:
  path=folder/('operator-private.json'if what=='mapping'else'packet.json');value=json.loads(path.read_text())
  if what=='mapping':value['salt']='changed'
  elif what=='profile':value['profile']='engineering-pilot'
  elif what in{'policy','registry'}:value[what+'_sha256']='a'*64
  elif what=='packet-id':value['packet_id']='changed'
  else:value['cases'][0]['tasks']=['changed']
  path.write_text(json.dumps(value))
 with pytest.raises(q.Error):audit(w)

def test_synthetic_signatures_do_not_create_human_or_release_qualification(world):
 result=audit(world)
 assert result['signed_observations']==12 and result['human_attested_observations']==0
 assert result['unique_measurable_dialogue_events']==2 and result['median_absolute_offset_ms']==70 and result['p95_absolute_offset_ms']==100
 assert 'synthetic_fixture'in result['blockers']and not result['human_coverage_complete']
 assert result['quality_qualified']is False and result['production_eligible']is False

@pytest.mark.parametrize('tamper',['signature','packet','case','future','replay','extra','missing-task'])
def test_signed_import_rejects_forged_replayed_unbound_or_incomplete_observations(world,tamper):
 w=world;obs=w['observations']();entry=copy.deepcopy(obs[0]);value=entry['value']
 if tamper=='signature':value['tasks']['primary-task']=False
 elif tamper=='packet':value['packet_sha256']='a'*64
 elif tamper=='case':value['case_sha256']='a'*64
 elif tamper=='future':value['completed_at']=(w['now']+timedelta(days=1)).isoformat()
 elif tamper=='replay':value['completed_at']='2020-01-01T00:00:00Z'
 elif tamper=='extra':value['model_id']='revealed-model'
 else:value['tasks']={}
 obs[0]=entry if tamper=='signature'else resign(w,entry)
 with pytest.raises(q.Error):audit(w,obs)

def test_registry_changes_key_aliases_and_operator_self_review_cannot_fill_coverage(world):
 w=world;changed=copy.deepcopy(w['reviewers']);changed['principals']['alias']=copy.deepcopy(changed['principals']['r1'])
 with pytest.raises(q.Error,match='aliases'):q.registry(changed)
 changed=copy.deepcopy(w['reviewers']);changed['approved']=False
 with pytest.raises(q.Error,match='changed'):q.audit(w['folder'],[],changed,w['policy'])
 obs=w['observations']();entry=obs[0];w['reviewers']['principals']['operator']['roles'].append('reviewer')
 # Binding the registry is itself enough to reject an after-the-fact role edit.
 with pytest.raises(q.Error):audit(w,obs)

@pytest.mark.parametrize('change',['axe','missing-version','contradictory-focus','missing-announcement'])
def test_dom_or_axe_cannot_be_reported_as_actual_at_observation(world,change):
 w=world;obs=w['observations']();entry=copy.deepcopy(next(e for e in obs if'device'in e['value'].get('details',{})or'environment'in e['value']['details']))
 details=entry['value']['details']
 if change=='axe':details['environment']['assistive_technology']='axe'
 elif change=='missing-version':details['environment']['at_version']=''
 elif change=='contradictory-focus':details['task_observations']['primary-task']['focus_order']='incorrect'
 else:details['task_observations']['primary-task']['announcement']='missing'
 with pytest.raises(q.Error):audit(w,[resign(w,entry)])

def test_bengali_competence_and_timed_section_evidence_are_explicit(world):
 w=world;entry=copy.deepcopy(next(e for e in w['observations']()if'sections'in e['value']['details']))
 entry['value']['details']['native_speaker']=False
 with pytest.raises(q.Error,match='competence'):audit(w,[resign(w,entry)])
 entry['value']['details']['native_speaker']=True;entry['value']['details']['sections'][0]['end_ms']=10001
 with pytest.raises(q.Error,match='lyric'):audit(w,[resign(w,entry)])

def test_unmeasurable_dialogue_is_retained_without_invented_offsets(world):
 w=world;entry=copy.deepcopy(next(e for e in w['observations']()if'events'in e['value']['details']))
 for event in entry['value']['details']['events']:event.update(audio_ms=None,visual_ms=None,measurable=False)
 result=audit(w,[resign(w,entry)])
 assert result['unique_measurable_dialogue_events']==0 and result['median_absolute_offset_ms']is None
 assert result['quality_qualified']is False

def test_empty_unapproved_reviewer_template_is_valid_but_never_a_human_pass(world,tmp_path):
 w=world;reviewers={'schema_version':q.VERSION,'approved':False,'principals':{}};policy={**w['policy'],'approved':False};folder=tmp_path/'unapproved'
 q.freeze(w['manifest'],policy,reviewers,root=w['root'],destination=folder);result=q.audit(folder,[],reviewers,policy)
 assert {'reviewer_registry_unapproved','review_policy_unapproved'}<=set(result['blockers'])
 assert not result['human_coverage_complete']and result['human_attested_observations']==0

def test_existing_paired_release_auditor_is_reused_without_weakening_its_sample_gates(tmp_path):
 from .test_promotion_audit import campaign,receipts,NOW
 data=campaign(tmp_path,pairs=1,cases=1)
 assignment=q.assign_pairs(data['manifest'],data['policy'],data['registry'],root=tmp_path,key=data['key'],operator_id='operator',operator_key=data['keys']['operator'])
 assignment,observations,safety=receipts(data,assignment)
 result=q.audit_pairs(assignment,observations,safety,data['registry'],root=tmp_path,key=data['key'],now=NOW)
 assert not result['promotion_evidence_qualified']and not result['production_eligible']
 assert result['modality_results']['song']['gates']['pairs']is False and result['safety_results']['privacy']['gate']is False
