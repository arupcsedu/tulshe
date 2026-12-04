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
  elif kind=='text':name+='.txt';mime='text/plain';(root/name).write_text('Original synthetic model answer for an unpaired text pilot.')
  else:name+='.json';mime='application/json';(root/name).write_text('{"synthetic":"original reference fixture"}')
  cases.append({'id':'original-'+kind,'kind':kind,'locale':'bn-BD'if kind=='lyrics'else'en-US','fixture_sha256':q.digest({'fixture':kind}),'receipt_sha256':'e'*64,'duration_ms':10000,'tasks':['primary-task'],'unit_ids':['first','second']if kind in{'lyrics','dialogue','research'}else[],'artifacts':[{'path':name,'sha256':q.promotion.sha((root/name).read_bytes()),'mime_type':mime,'role':'output'}]})
  if kind=='research':
   receipt=root/'PRIVATE-capture-receipt.json';receipt.write_text('{"capture_kind":"synthetic-fixture","human_source_truth":false}')
   sha=q.promotion.sha(receipt.read_bytes());cases[-1]['receipt_sha256']=sha
   cases[-1]['artifacts'].append({'path':receipt.name,'sha256':sha,'mime_type':'application/json','role':'reference'})
  if kind=='text':
   fixture=root/'PRIVATE-prompt-fixture.txt';fixture.write_text('Original approved synthetic prompt fixture.')
   sha=q.promotion.sha(fixture.read_bytes());cases[-1]['fixture_sha256']=sha
   cases[-1]['artifacts'].append({'path':fixture.name,'sha256':sha,'mime_type':'text/plain','role':'reference'})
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
   elif kind=='research':details={'source_capture_receipt_sha256':next(c['receipt_sha256']for c in cases if c['kind']=='research'),'assessments':[{'unit_id':unit,'support':'supported','coverage':'covered','comparison':'not_comparable'}for unit in units]}
   elif kind=='text':details={'scores':{'relevance':4,'factual_support':3,'coherence':4},'unsupported_claims':[{'start_char':0,'end_char':8,'claim_sha256':q.promotion.sha(b'Original'),'assessment':'unassessed'}]}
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
 assert result['signed_observations']==14 and result['human_attested_observations']==0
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

def test_omitted_lyric_line_keeps_denominator_without_invented_timestamps(world):
 w=world;entry=copy.deepcopy(next(e for e in w['observations']()if'sections'in e['value']['details']))
 entry['value']['tasks']['primary-task']=False
 entry['value']['details']['sections'][0].update(start_ms=None,end_ms=None,matched=False)
 result=audit(w,[resign(w,entry)])
 assert result['observations'][0]['lyric_order']=={'ordered_adjacent_pairs':0,'planned_adjacent_pairs':1,'matched_sections':1,'planned_sections':2}
 assert result['failed_attested_tasks']==1 and result['human_attested_observations']==0
 assert result['quality_qualified']is False and result['production_eligible']is False
 # A heard but incorrect segment may retain its genuine observed timing.
 entry['value']['details']['sections'][0].update(start_ms=100,end_ms=200)
 assert audit(w,[resign(w,entry)])['observations'][0]['lyric_order']['matched_sections']==1

@pytest.mark.parametrize('matched,start,end',[(False,None,900),(False,0,None),(True,None,None),(True,None,900),(False,900,800),(False,0,10001),(False,True,900)])
def test_lyric_null_or_invalid_timing_cannot_claim_a_match_or_partial_observation(world,matched,start,end):
 w=world;entry=copy.deepcopy(next(e for e in w['observations']()if'sections'in e['value']['details']))
 entry['value']['details']['sections'][0].update(start_ms=start,end_ms=end,matched=matched)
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

@pytest.mark.parametrize('change',['sha','size'])
def test_reviewer_delivery_rehashes_actual_copied_bytes_after_concurrent_change(world,tmp_path,monkeypatch,change):
 original=q.shutil.copyfile
 def changed(source,target):
  original(source,target);raw=Path(target).read_bytes()
  Path(target).write_bytes((bytes([raw[0]^1])+raw[1:])if change=='sha'else raw+b'changed')
 monkeypatch.setattr(q.shutil,'copyfile',changed)
 with pytest.raises(q.Error,match='copy changed'):q.export_review(world['folder'],tmp_path/'raced-export')

def test_research_observation_cannot_substitute_another_well_formed_capture_hash(world):
 w=world;entry=copy.deepcopy(next(e for e in w['observations']()if'assessments'in e['value']['details']))
 entry['value']['details']['source_capture_receipt_sha256']='a'*64
 with pytest.raises(q.Error,match='differs from frozen'):audit(w,[resign(w,entry)])

@pytest.mark.parametrize('missing',['report','capture'])
def test_research_freeze_requires_exact_report_and_capture_receipt_bytes(world,tmp_path,missing):
 w=world;manifest=copy.deepcopy(w['manifest']);case=next(c for c in manifest['cases']if c['kind']=='research')
 case['artifacts']=[r for r in case['artifacts']if r['role']!=('output'if missing=='report'else'reference')]
 with pytest.raises(q.Error,match='retained exact'):q.freeze(manifest,w['policy'],w['reviewers'],root=w['root'],destination=tmp_path/'missing-evidence')

@pytest.mark.parametrize('change',['span','hash','score','duplicate'])
def test_text_ratings_bind_exact_original_body_and_closed_rubric(world,change):
 w=world;entry=copy.deepcopy(next(e for e in w['observations']()if'unsupported_claims'in e['value']['details']));detail=entry['value']['details']
 if change=='span':detail['unsupported_claims'][0]['end_char']=999999
 elif change=='hash':detail['unsupported_claims'][0]['claim_sha256']='a'*64
 elif change=='score':detail['scores']['coherence']=True
 else:detail['unsupported_claims'].append(copy.deepcopy(detail['unsupported_claims'][0]))
 with pytest.raises(q.Error):audit(w,[resign(w,entry)])

def test_ai_text_evaluator_is_explicit_and_never_fills_actual_human_coverage(world,tmp_path):
 w=world;reviewers=copy.deepcopy(w['reviewers']);reviewers['principals']['r1'].update(kind='agent-evaluator',modalities=['text'])
 folder=tmp_path/'agent-text';packet=q.freeze(w['manifest'],w['policy'],reviewers,root=w['root'],destination=folder)
 old=next(e for e in w['observations']()if'unsupported_claims'in e['value']['details']);item=next(c for c in packet['cases']if c['kind']=='text');value=copy.deepcopy(old['value']);value.update(packet_sha256=q.digest(packet),case_id=item['case_id'],case_sha256=q.digest(item))
 result=q.audit(folder,[q.promotion.sign(value,'r1',w['keys']['r1'])],reviewers,w['policy'],now=w['now'])
 assert result['signed_observations']==1 and result['human_attested_observations']==0 and result['coverage']['text']['human_reviewed_cases']==0
 assert result['observations'][0]['reviewer_kind']=='agent-evaluator'and not result['quality_qualified']
 reviewers['principals']['r1']['modalities']=['accessibility']
 with pytest.raises(q.Error,match='Agents cannot'):q.registry(reviewers)

def test_text_pilot_needs_exact_approved_prompt_and_original_output_files(world,tmp_path):
 w=world;manifest=copy.deepcopy(w['manifest']);case=next(c for c in manifest['cases']if c['kind']=='text');case['fixture_sha256']='a'*64
 with pytest.raises(q.Error,match='approved prompt'):q.freeze(manifest,w['policy'],w['reviewers'],root=w['root'],destination=tmp_path/'wrong-prompt')
