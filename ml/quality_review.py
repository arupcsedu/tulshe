"""Offline private review packets; signatures record people, never invent them.

No model, browser, decoder, networking, registry mutation or promotion occurs.
Public metadata contains opaque IDs and hashes only. Reviewer media export is a
separate private operation; operator mappings and source paths never accompany it.
"""
from __future__ import annotations
import argparse,base64,hashlib,json,math,os,re,secrets,shutil,statistics
from datetime import datetime,timezone
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from . import promotion_audit as promotion

VERSION='quality-review-v1';KINDS={'visual','listening','lyrics','dialogue','accessibility','research','text'}
MIMES={'image/png','image/jpeg','audio/wav','video/mp4','text/plain','application/json'}
ATS={'NVDA','JAWS','VoiceOver','TalkBack','Orca','Narrator'}
TASKS={'primary-task','prompt-adherence','structure','artifact-defects','intelligibility','pronunciation','naturalness','section-order','event-sync','keyboard-composer','focus-return','status-announcements','error-recovery','media-controls','text-reflow','citation-support','material-coverage','comparison-quality','clarity','relevance','factual-support','coherence'}
MUSIC_RUBRICS={'instrumental-music-v1','vocal-music-v1'}
MUSIC_SCORES={'prompt-adherence','musical-coherence','audio-quality'}
SPEECH_SCORES={'intelligibility','pronunciation','naturalness'}
SPOKEN_LOCALES={'en-US','bn','bn-BD','bn-IN'}
LOCALES=SPOKEN_LOCALES|{'und'}
TASKS |= MUSIC_SCORES|{'vocal-presence'}
MAX_BYTES=128*1024**2
Error=promotion.AuditError
packed=promotion.packed
digest=promotion.digest
assign_pairs=promotion.assign
audit_pairs=promotion.audit
def need(value,code):
 if not value:raise Error(code)
def exact(value,fields):need(type(value)is dict and set(value)==set(fields),'Unexpected or missing fields')
def ident(value):return type(value)is str and re.fullmatch('[A-Za-z0-9_.-]{1,120}',value)is not None
def text(value):return type(value)is str and 0<len(value)<=160 and all(32<=ord(c)!=127 for c in value)
def hashes(value):return type(value)is str and re.fullmatch('[a-f0-9]{64}',value)is not None
def integer(value):return type(value)is int and 0<=value<=86400000
def ids(value):return type(value)is list and bool(value)and len(value)<=100 and all(ident(v)for v in value)and len(set(value))==len(value)
def timestamp(value):return promotion.date(value)
def private_json(path,value):
 path=Path(path);fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb')as stream:stream.write(packed(value)+b'\n');stream.flush();os.fsync(stream.fileno())
def read(path):
 path=Path(path);need(not path.is_symlink()and path.is_file()and 0<path.stat().st_size<=16*1024**2,'Invalid bounded JSON file')
 def pairs(rows):
  result={}
  for key,value in rows:need(key not in result,'Duplicate JSON key');result[key]=value
  return result
 return json.loads(path.read_bytes(),object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in()).throw(Error('Nonfinite JSON')))
def registry(value):
 exact(value,{'schema_version','approved','principals'});need(value['schema_version']==VERSION and type(value['approved'])is bool and type(value['principals'])is dict,'Invalid reviewer registry')
 if not value['principals']:return {}
 normalized={}
 for who,principal in value['principals'].items():
  need(type(principal)is dict,'Invalid principal')
  if 'listening_rubrics'in principal:
   rubrics=principal['listening_rubrics']
   need(type(rubrics)is list and rubrics and all(type(v)is str and v in MUSIC_RUBRICS for v in rubrics)and len(set(rubrics))==len(rubrics)and type(principal.get('modalities'))is list and 'listening'in principal['modalities'],'Explicit approved music reviewer scope required')
  if principal.get('kind')=='agent-evaluator':
   need(type(principal.get('modalities'))is list and principal['modalities']and set(principal['modalities'])<={'text','research'},'Agents cannot attest human AT/listening observations')
   normalized[who]={**principal,'kind':'independent-evaluator'}
  else:normalized[who]=principal
 keys=promotion.registry_keys(normalized);need(len(set(keys.values()))==len(keys),'Reviewer key aliases are forbidden');return keys
def policy(value):
 exact(value,{'schema_version','approved','minimum_reviewers_per_case','minimum_cases_by_kind','required_locales'})
 need(value['schema_version']==VERSION and type(value['approved'])is bool and type(value['minimum_reviewers_per_case'])is int and 1<=value['minimum_reviewers_per_case']<=10,'Invalid review policy')
 need(type(value['minimum_cases_by_kind'])is dict and value['minimum_cases_by_kind']and set(value['minimum_cases_by_kind'])<=KINDS and all(type(n)is int and 1<=n<=2000 for n in value['minimum_cases_by_kind'].values()),'Invalid kind coverage')
 need(type(value['required_locales'])is list and len(set(value['required_locales']))==len(value['required_locales'])and all(v in LOCALES for v in value['required_locales']),'Invalid locale coverage')

def music_rubric(item):
 if 'listening_rubric'not in item:return None # Historical speech packets stay unchanged.
 value=item['listening_rubric']
 need(item.get('kind')=='listening'and type(value)is str and value in MUSIC_RUBRICS,'Invalid frozen listening rubric')
 return value

def music_scores(rubric):return MUSIC_SCORES|(SPEECH_SCORES if rubric=='vocal-music-v1'else set())

def freeze(manifest,review_policy,reviewers,*,root,destination):
 """Copy approved exact bytes once; never silently replace or re-label a packet."""
 policy(review_policy);registry(reviewers)
 exact(manifest,{'schema_version','profile','campaign_id','started_at','operator_id','generator_ids','cases'})
 need(manifest['schema_version']==VERSION and manifest['profile']in{'synthetic-fixture','engineering-pilot','release-candidate'}and ident(manifest['campaign_id'])and ident(manifest['operator_id'])and ids(manifest['generator_ids']),'Invalid campaign scope')
 started=timestamp(manifest['started_at']);need(started<=datetime.now(timezone.utc),'Future campaign')
 rows=manifest['cases'];need(type(rows)is list and 1<=len(rows)<=2000,'Bounded case inventory required')
 source=Path(root);need(source.is_dir()and not source.is_symlink(),'Approved source root required');source=source.resolve()
 public=[];mapping={};seen=set();sources=[];size=0
 for item in rows:
  exact(item,{'id','kind','locale','fixture_sha256','receipt_sha256','duration_ms','tasks','unit_ids','artifacts'}|({'listening_rubric'}if type(item)is dict and 'listening_rubric'in item else set()))
  need(ident(item['id'])and item['id']not in seen and item['kind']in KINDS and item['locale']in LOCALES and hashes(item['fixture_sha256'])and hashes(item['receipt_sha256'])and integer(item['duration_ms'])and ids(item['tasks'])and set(item['tasks'])<=TASKS,'Invalid case identity/rights receipt/tasks');seen.add(item['id'])
  rubric=music_rubric(item)
  if rubric:
   need(item['duration_ms']>0 and not item['unit_ids']and set(item['tasks'])==music_scores(rubric)|{'vocal-presence'},'Music rubric needs its exact planned score/presence tasks and duration; timed lyrics need a separate case')
   need(item['locale']=='und'if rubric=='instrumental-music-v1'else item['locale']in SPOKEN_LOCALES,'Instrumental music has no lyric locale; vocal music requires one')
  need(type(item['unit_ids'])is list and len(set(item['unit_ids']))==len(item['unit_ids'])and all(ident(v)for v in item['unit_ids'])and len(item['unit_ids'])<=100,'Invalid timed/research unit IDs')
  if item['kind']in{'lyrics','dialogue','research'}:need(item['unit_ids']and item['duration_ms']>0,'Explicit timed units and duration required')
  need(type(item['artifacts'])is list and 1<=len(item['artifacts'])<=4,'One to four exact reference/output artifacts required')
  case_id=secrets.token_hex(16);artifacts=[]
  for ref in item['artifacts']:
   exact(ref,{'path','sha256','mime_type','role'});need(ref['mime_type']in MIMES and ref['role']in{'reference','output'},'Invalid artifact type')
   promotion.artifact({'path':ref['path'],'sha256':ref['sha256']},source);path=source/ref['path'];length=path.stat().st_size;size+=length;need(size<=512*1024**2,'Packet exceeds512MiB')
   handle=secrets.token_hex(16);sources.append((path,handle,ref['sha256']));artifacts.append({'handle':handle,'sha256':ref['sha256'],'size_bytes':length,'mime_type':ref['mime_type'],'role':ref['role']})
  if rubric:
   need(sum(r['role']=='output'and r['mime_type']=='audio/wav'for r in artifacts)==1,'Music review needs one exact original audio output')
   need(any(r['role']=='reference'and r['mime_type']=='text/plain'and r['sha256']==item['fixture_sha256']for r in artifacts),'Music review needs the retained approved prompt/lyric fixture')
  if item['kind']=='research':
   need(any(r['role']=='output'and r['mime_type']in{'application/json','text/plain'}for r in artifacts),'Research needs retained exact report bytes')
   need(any(r['role']=='reference'and r['mime_type']=='application/json'and r['sha256']==item['receipt_sha256']for r in artifacts),'Research needs retained exact capture receipt')
  if item['kind']=='text':
   need(sum(r['role']=='output'and r['mime_type']=='text/plain'for r in artifacts)==1,'Text needs one retained exact original output')
   need(any(r['role']=='reference'and r['mime_type']=='text/plain'and r['sha256']==item['fixture_sha256']for r in artifacts),'Text needs retained exact approved prompt fixture')
  units=[secrets.token_hex(16)for _ in item['unit_ids']]
  entry={'case_id':case_id,'kind':item['kind'],'locale':item['locale'],'fixture_sha256':item['fixture_sha256'],'duration_ms':item['duration_ms'],'tasks':item['tasks'],'unit_ids':units,'artifacts':artifacts}
  if rubric:entry['listening_rubric']=rubric
  public.append(entry);mapping[case_id]={'case':item,'unit_mapping':dict(zip(units,item['unit_ids'])),'artifact_handles':[r['handle']for r in artifacts]}
 private={'manifest':manifest,'mapping':mapping,'salt':secrets.token_hex(32),'packet_id':secrets.token_hex(16),'policy_sha256':digest(review_policy),'registry_sha256':digest(reviewers)}
 packet={'schema_version':VERSION,'packet_id':private['packet_id'],'profile':manifest['profile'],'started_at':manifest['started_at'],'policy_sha256':private['policy_sha256'],'registry_sha256':private['registry_sha256'],'private_commitment':digest(private),'cases':public}
 folder=Path(destination);folder.mkdir(mode=0o700);(folder/'artifacts').mkdir(mode=0o700)
 for source_path,handle,expected in sources:
  target=folder/'artifacts'/handle
  with source_path.open('rb')as inp,target.open('xb')as out:shutil.copyfileobj(inp,out)
  target.chmod(0o600);need(hashlib.sha256(target.read_bytes()).hexdigest()==expected,'Source changed during freeze')
 private_json(folder/'operator-private.json',private);private_json(folder/'packet.json',packet)
 return packet

def checked_packet(folder):
 folder=Path(folder);need(folder.is_dir()and not folder.is_symlink()and not folder.stat().st_mode&0o077,'Private packet directory required')
 value=read(folder/'packet.json');private=read(folder/'operator-private.json')
 exact(value,{'schema_version','packet_id','profile','started_at','policy_sha256','registry_sha256','private_commitment','cases'})
 need(digest(private)==value['private_commitment'],'Private mapping changed')
 need(value['schema_version']==VERSION and all(value[k]==private[k]for k in('packet_id','policy_sha256','registry_sha256'))and all(value[k]==private['manifest'][k]for k in('profile','started_at')),'Frozen packet scope changed')
 need(set(private['mapping'])=={row['case_id']for row in value['cases']},'Case mapping changed')
 for item in value['cases']:
  original=private['mapping'][item['case_id']]['case']
  exact(item,{'case_id','kind','locale','fixture_sha256','duration_ms','tasks','unit_ids','artifacts'}|({'listening_rubric'}if 'listening_rubric'in original else set()))
  need(item.get('listening_rubric')==original.get('listening_rubric'),'Frozen listening rubric changed')
  need(all(item[k]==original[k]for k in('kind','locale','fixture_sha256','duration_ms','tasks')),'Case content changed')
  units=private['mapping'][item['case_id']]['unit_mapping'];need(set(units)==set(item['unit_ids'])and[units[k]for k in item['unit_ids']]==original['unit_ids'],'Timed unit mapping changed')
  need(sorted((r['sha256'],r['mime_type'],r['role'])for r in item['artifacts'])==sorted((r['sha256'],r['mime_type'],r['role'])for r in original['artifacts']),'Artifact mapping changed')
  need([r['handle']for r in item['artifacts']]==private['mapping'][item['case_id']]['artifact_handles'],'Opaque artifact mapping changed')
  for ref in item['artifacts']:
   path=folder/'artifacts'/ref['handle'];promotion.artifact({'path':'artifacts/'+ref['handle'],'sha256':ref['sha256']},folder.resolve());need(path.stat().st_size==ref['size_bytes'],'Artifact size changed')
 return value,private

def export_review(folder,destination):
 """Explicit PRIVATE reviewer delivery. Public summaries never embed bytes."""
 packet,_=checked_packet(folder);target=Path(destination);target.mkdir(mode=0o700);(target/'artifacts').mkdir(mode=0o700)
 private_json(target/'packet.json',packet)
 for item in packet['cases']:
  for ref in item['artifacts']:
   copied=target/'artifacts'/ref['handle'];shutil.copyfile(Path(folder)/'artifacts'/ref['handle'],copied);copied.chmod(0o600)
   need(copied.stat().st_size==ref['size_bytes']and hashlib.sha256(copied.read_bytes()).hexdigest()==ref['sha256'],'Reviewer copy changed during export')
 # No source names, model IDs, prompt text, operator mapping or keys are exported.
 instructions={'schema_version':VERSION,'packet_sha256':digest(packet),'instructions':'Review the approved opaque files privately. Record actual tasks and timed evidence. Sign the closed observation JSON with your independently registered key. Never submit agent/axe/DOM output as a human observation. Keys and media do not belong in public evidence.','observation_fields':['schema_version','packet_sha256','case_id','case_sha256','completed_at','tasks','details']}
 private_json(target/'instructions.json',instructions);return packet

def details(value,item,principal,tasks,*,receipt_sha256,text_output=None):
 kind=item['kind'];units=item['unit_ids'];result={}
 if kind=='accessibility':
  exact(value,{'environment','task_observations'});env=value['environment'];exact(env,{'assistive_technology','at_version','browser','browser_version','os','os_version'})
  need(env['assistive_technology']in ATS and all(text(v)for v in env.values()),'Actual named AT/browser/OS versions required')
  need(type(value['task_observations'])is dict and set(value['task_observations'])==set(tasks),'Every AT task needs focus/announcement evidence')
  for task,row in value['task_observations'].items():
   exact(row,{'focus_order','announcement'});need(row['focus_order']in{'correct','incorrect','not-applicable'}and row['announcement']in{'heard','missing','misleading','not-applicable'},'Invalid AT task evidence')
   if tasks[task]:need(row['focus_order']!='incorrect'and row['announcement']not in{'missing','misleading'},'Passing AT task contradicts its observation')
 elif kind=='listening'and music_rubric(item):
  rubric=music_rubric(item);vocal=rubric=='vocal-music-v1'
  expected={'listened_complete','vocal_presence','scores'}|({'native_speaker','text_reviewed'}if vocal else set())
  exact(value,expected)
  need(rubric in principal.get('listening_rubrics',[]),'Reviewer lacks approved music rubric scope')
  need(value['listened_complete']is True,'Complete actual listening observation required')
  need(type(value['vocal_presence'])is str and value['vocal_presence']in{'none','vocals','uncertain'},'Explicit heard vocal presence required')
  if tasks['vocal-presence']:need(value['vocal_presence']==('vocals'if vocal else'none'),'Passing vocal-presence task contradicts the observation')
  scores=value['scores'];exact(scores,music_scores(rubric))
  need(all(type(v)is int and 1<=v<=5 for v in scores.values()),'One-to-five actual music scores required')
  if vocal:
   need(type(value['native_speaker'])is bool and type(value['text_reviewed'])is bool,'Explicit language competence required')
   need(item['locale']in principal.get('native_locales',[])and value['native_speaker']and value['text_reviewed'],'Approved native-locale competence and reviewed text required')
  result.update(listening_rubric=rubric,listening_scores=scores,listened_complete=True,vocal_presence=value['vocal_presence'])
 elif kind in{'listening','lyrics','dialogue'}:

  expected={'native_speaker','text_reviewed'}|({'sections'}if kind=='lyrics'else{'events'}if kind=='dialogue'else{'scores'})
  exact(value,expected);need(type(value['native_speaker'])is bool and type(value['text_reviewed'])is bool,'Explicit language competence required')
  need(item['locale']in principal.get('native_locales',[])and value['native_speaker']and value['text_reviewed'],'Approved native-locale competence and reviewed text required')
  if kind=='listening':
   scores=value['scores'];exact(scores,{'intelligibility','pronunciation','naturalness'});need(all(type(v)is int and 1<=v<=5 for v in scores.values()),'One-to-five actual listening scores required')
  else:
   key='sections'if kind=='lyrics'else'events';rows=value[key];need(type(rows)is list and len(rows)==len(units)and {r.get('unit_id')for r in rows}==set(units),'Every planned timed unit needs one observation')
   for row in rows:
    if kind=='lyrics':
     exact(row,{'unit_id','start_ms','end_ms','matched'});need(type(row['matched'])is bool,'Explicit lyric match outcome required')
     missing=row['start_ms']is None and row['end_ms']is None
     timed=integer(row['start_ms'])and integer(row['end_ms'])and row['start_ms']<=row['end_ms']<=item['duration_ms']
     need(timed or(not row['matched']and missing),'Invalid timed lyric section; omitted lines have two null timestamps')
    else:
     exact(row,{'unit_id','audio_ms','visual_ms','measurable'});need(type(row['measurable'])is bool,'Explicit dialogue event measurability required')
     if row['measurable']:need(integer(row['audio_ms'])and integer(row['visual_ms'])and max(row['audio_ms'],row['visual_ms'])<=item['duration_ms'],'Dialogue timestamps exceed artifact')
     else:need(row['audio_ms']is None and row['visual_ms']is None,'Unmeasurable event has no invented timestamps')
   by_id={r['unit_id']:r for r in rows}
   if kind=='lyrics':result['lyric_order']={'ordered_adjacent_pairs':sum(by_id[a]['matched']and by_id[b]['matched']and by_id[a]['start_ms']<=by_id[b]['start_ms']for a,b in zip(units,units[1:])),'planned_adjacent_pairs':max(0,len(units)-1),'matched_sections':sum(r['matched']for r in rows),'planned_sections':len(units)}
   else:result['dialogue_offsets']={r['unit_id']:abs(r['audio_ms']-r['visual_ms'])for r in rows if r['measurable']}
 elif kind=='text':
  exact(value,{'scores','unsupported_claims'});exact(value['scores'],{'relevance','factual_support','coherence'})
  need(all(type(v)is int and 1<=v<=5 for v in value['scores'].values()),'Explicit one-to-five text rubric required')
  need(type(text_output)is str,'Frozen original text required');rows=value['unsupported_claims'];need(type(rows)is list and len(rows)<=128,'Bounded signed claim annotations required');seen=set()
  for row in rows:
   exact(row,{'start_char','end_char','claim_sha256','assessment'});a,b=row['start_char'],row['end_char']
   need(type(a)is int and type(b)is int and 0<=a<b<=len(text_output)and(a,b)not in seen,'Unique exact original text span required');seen.add((a,b))
   need(hashes(row['claim_sha256'])and row['claim_sha256']==hashlib.sha256(text_output[a:b].encode()).hexdigest()and row['assessment']in{'unsupported','contradicted','unassessed'},'Claim annotation differs from immutable original output')
  result.update(text_scores=value['scores'],unsupported_claim_annotations=rows)
 elif kind=='research':
  exact(value,{'source_capture_receipt_sha256','assessments'});need(hashes(value['source_capture_receipt_sha256']),'Current authorized capture receipt required')
  need(value['source_capture_receipt_sha256']==receipt_sha256,'Capture receipt differs from frozen research case')
  rows=value['assessments'];need(type(rows)is list and len(rows)==len(units)and {r.get('unit_id')for r in rows}==set(units),'All planned research units need explicit assessment')
  for row in rows:
   exact(row,{'unit_id','support','coverage','comparison'});need(row['support']in{'supported','unsupported','unassessed'}and row['coverage']in{'covered','missing','unassessed'}and row['comparison']in{'possible_conflict','source_agreement','not_comparable','unassessed'},'Invalid human research labels')
 else:
  exact(value,{'scores'});need(type(value['scores'])is dict and set(value['scores'])==set(tasks)and all(type(v)is int and 1<=v<=5 for v in value['scores'].values()),'Explicit visual rubric scores required')
 return result

def audit(folder,observations,reviewers,review_policy,*,now=None):
 packet,private=checked_packet(folder);registry(reviewers);policy(review_policy);now=now or datetime.now(timezone.utc)
 need(digest(reviewers)==packet['registry_sha256']and digest(review_policy)==packet['policy_sha256'],'Approved registry/policy changed; freeze a new packet')
 need(type(observations)is list and len(observations)<=20000,'Bounded signed observations required')
 principals=reviewers['principals'];keys=registry(reviewers);cases={c['case_id']:c for c in packet['cases']};seen=set();by_case={k:[]for k in cases};results=[]
 forbidden=set(private['manifest']['generator_ids'])|{private['manifest']['operator_id']};forbidden_keys={keys[k]for k in forbidden if k in keys}
 for envelope in observations:
  value,principal=promotion.verified(envelope,principals,'reviewer');who=envelope['signer_id'];need(who not in forbidden and keys[who]not in forbidden_keys,'Generator/operator cannot review own outputs')
  exact(value,{'schema_version','packet_sha256','case_id','case_sha256','completed_at','tasks','details'});item=cases.get(value['case_id']);need(item is not None,'Unknown opaque case')
  need(value['schema_version']==VERSION and value['packet_sha256']==digest(packet)and value['case_sha256']==digest(item),'Observation differs from exact packet/case bytes')
  need(timestamp(packet['started_at'])<=timestamp(value['completed_at'])<=now,'Observation is replayed/future dated')
  need((who,item['case_id'])not in seen and item['kind']in principal.get('modalities',[]),'Unassigned scope or repeated reviewer observation');seen.add((who,item['case_id']))
  need(type(value['tasks'])is dict and set(value['tasks'])==set(item['tasks'])and all(type(v)is bool for v in value['tasks'].values()),'Every planned task needs explicit actual outcome')
  original_text=None
  if item['kind']=='text':
   ref=next(r for r in item['artifacts']if r['role']=='output'and r['mime_type']=='text/plain');need(ref['size_bytes']<=1024*1024,'Text review exceeds1MiB')
   try:original_text=(Path(folder)/'artifacts'/ref['handle']).read_text(encoding='utf8')
   except UnicodeError:raise Error('Original text must be exact UTF-8')from None
  measured=details(value['details'],item,principal,value['tasks'],receipt_sha256=private['mapping'][item['case_id']]['case']['receipt_sha256'],text_output=original_text);human=principal['kind']=='independent-human';by_case[item['case_id']].append(human)
  results.append({'case_id':item['case_id'],'reviewer_id':who,'reviewer_kind':principal['kind'],'human_registry_attestation':human,'tasks_passed':sum(value['tasks'].values()),'tasks_planned':len(item['tasks']),**measured})
 coverage={kind:{'planned_cases':sum(c['kind']==kind for c in cases.values()),'human_reviewed_cases':sum(c['kind']==kind and sum(by_case[c['case_id']])>=review_policy['minimum_reviewers_per_case']for c in cases.values())}for kind in sorted(KINDS)}
 blockers=[]
 if packet['profile']=='synthetic-fixture':blockers.append('synthetic_fixture')
 if not reviewers['approved']:blockers.append('reviewer_registry_unapproved')
 if not review_policy['approved']:blockers.append('review_policy_unapproved')
 for kind,minimum in review_policy['minimum_cases_by_kind'].items():
  if coverage[kind]['human_reviewed_cases']<minimum:blockers.append(kind+':human_coverage_incomplete')
 for locale in review_policy['required_locales']:
  if not any(c['locale']==locale and sum(by_case[c['case_id']])>=review_policy['minimum_reviewers_per_case']for c in cases.values()):blockers.append(locale+':human_coverage_incomplete')
 offsets={}
 for row in results:
  for unit,value in row.get('dialogue_offsets',{}).items():offsets.setdefault((row['case_id'],unit),[]).append(value)
 per_event=sorted(statistics.median(v)for v in offsets.values())
 return {'schema_version':VERSION,'packet_sha256':digest(packet),'profile':packet['profile'],'signed_observations':len(results),'human_attested_observations':sum(r['human_registry_attestation']for r in results),'coverage':coverage,'observations':results,'failed_attested_tasks':sum(r['tasks_planned']-r['tasks_passed']for r in results),'unique_measurable_dialogue_events':len(per_event),'median_absolute_offset_ms':statistics.median(per_event)if per_event else None,'p95_absolute_offset_ms':per_event[math.ceil(len(per_event)*.95)-1]if per_event else None,'human_coverage_complete':not blockers,'blockers':blockers,'quality_qualified':False,'production_eligible':False,'scope':'Bounded signed task/competence/timing attestations only. Registry identity/independence and actual human participation are external facts. No agent/DOM/axe/self-judge human pass; release pairs/safety/cost gates remain in ml.promotion_audit.'}

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('action',choices=['freeze','export-review','audit','sign']);parser.add_argument('--packet');parser.add_argument('--manifest');parser.add_argument('--root');parser.add_argument('--policy');parser.add_argument('--reviewers');parser.add_argument('--observations');parser.add_argument('--observation');parser.add_argument('--signer-id');parser.add_argument('--private-key');parser.add_argument('--output',required=True);args=parser.parse_args()
 need(args.output,'Exclusive output required')
 if args.action=='freeze':freeze(read(args.manifest),read(args.policy),read(args.reviewers),root=args.root,destination=args.output)
 elif args.action=='export-review':export_review(args.packet,args.output)
 elif args.action=='audit':private_json(args.output,audit(args.packet,read(args.observations),read(args.reviewers),read(args.policy)))
 else:
  key_path=Path(args.private_key);need(key_path.is_file()and not key_path.is_symlink()and not key_path.stat().st_mode&0o077,'Private independently held signer key required')
  key=serialization.load_pem_private_key(key_path.read_bytes(),password=None);private_json(args.output,promotion.sign(read(args.observation),args.signer_id,key))
if __name__=='__main__':main()
