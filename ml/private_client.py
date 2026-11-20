"""Canonical bridge to one signed namespace-private deployment."""
import os,re,sqlite3
import httpx
from .private_registry import configured,require

def generate(prompt,parameters,*,job_id,workspace_id,release_id,checkpoint_digest,on_token=lambda value:True,cancelled=lambda:False):
 registry=configured();manifest=registry.assert_allowed(release_id,workspace_id,checkpoint_digest)
 require(release_id in registry.state()['verified'],'PRIVATE_QUALIFICATION_INCOMPLETE')
 require(registry.refresh_policy(release_id,workspace_id),'RELEASE_RETIRED')
 cell=registry.state()['warm'].get(release_id);require(cell and cell['workspace_namespace']==workspace_id,'COLD_CANDIDATE')
 if cancelled():raise InterruptedError('Private generation cancelled before dispatch')
 body={'request_id':job_id,'job_id':job_id,'workspace_id':workspace_id,'release_id':release_id,'checkpoint_digest':checkpoint_digest,'prompt':prompt,'parameters':parameters}
 secret=(registry.path(release_id)/'service.token').read_text().strip()
 with httpx.Client(timeout=30,trust_env=False,follow_redirects=False) as client:response=client.post(cell['base_url']+'/generate',headers={'Authorization':'Bearer '+secret},json=body)
 require(response.status_code==200,'PRIVATE_INFERENCE_REJECTED');result=response.json();provenance=result.get('provenance',{})
 registry.assert_allowed(release_id,workspace_id,checkpoint_digest)
 require(result.get('request_id')==job_id and result.get('state')=='completed' and all(provenance.get(key)==manifest[key] for key in ['release_id','workspace_namespace','checkpoint_digest','adapter_sha256','private_runtime_code_digest','training_dataset_digest','deployment_rights_dataset_digest']),'PRIVATE_COMPONENT_MISMATCH')
 usage=result.get('usage',{});text=result.get('text')
 require(isinstance(text,str) and len(text.encode())<=32768 and all(type(usage.get(k))is int and usage[k]>=0 for k in ['input_tokens','output_tokens','total_tokens'])
         and usage['input_tokens']<=1024 and usage['output_tokens']<=parameters.get('max_output_tokens',32) and usage['total_tokens']==usage['input_tokens']+usage['output_tokens'],'INVALID_USAGE')
 for offset in range(0,len(text),16):
  registry.assert_allowed(release_id,workspace_id,checkpoint_digest)
  if cancelled() or not on_token(text[offset:offset+16]):raise InterruptedError('Stopped while publishing private text')
 return {key:value for key,value in result.items() if key not in {'request_id','state'}}

def purge(request_id,workspace_id,release_id):
 registry=configured();manifest=registry.read(release_id,workspace_id,allow_retired=True)
 require(isinstance(request_id,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}',request_id),'PRIVATE_ATTEMPT_ID')
 state=registry.state();orphan=state.get('orphaned_cells',{}).get(release_id)
 if orphan is not None:
  from .launch_private import orphan_stopped
  require(orphan_stopped(registry,manifest,orphan),'PRIVATE_PURGE_UNCONFIRMED')
  return purge_store(registry,release_id,workspace_id,request_id,allow_missing=True)
 cell=state['warm'].get(release_id);require(cell and cell['workspace_namespace']==workspace_id,'COLD_CANDIDATE')
 secret=(registry.path(release_id)/'service.token').read_text().strip()
 try:
  with httpx.Client(timeout=5,trust_env=False,follow_redirects=False) as client:response=client.delete(cell['base_url']+'/v1/attempts/'+request_id,headers={'Authorization':'Bearer '+secret,'X-Workspace-ID':workspace_id})
  require(response.status_code==200 and response.json().get('purged') is True,'PRIVATE_PURGE_UNCONFIRMED');return True
 except httpx.HTTPError:
  # The namespace-owned controller also owns the stopped cell's encrypted receipt
  # store. A durable tombstone prevents any future cell from replaying the ID.
  return purge_store(registry,release_id,workspace_id,request_id)

def purge_store(registry,release_id,workspace_id,request_id=None,*,allow_missing=False):
 """Erase only this namespace's own stopped/encrypted receipt store."""
 registry.read(release_id,workspace_id,allow_retired=True)
 if request_id is not None:require(isinstance(request_id,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}',request_id),'PRIVATE_ATTEMPT_ID')
 folder=registry.root/'cells'/release_id;path=folder/'attempts.sqlite'
 require(folder.is_dir() and not folder.is_symlink() and not folder.parent.is_symlink() and folder.resolve().is_relative_to(registry.root.resolve())
         and not path.is_symlink() and (path.is_file() or allow_missing and not path.exists()),'PRIVATE_PURGE_UNCONFIRMED')
 with sqlite3.connect(path,timeout=5) as db:
  db.execute('PRAGMA secure_delete=ON')
  db.execute('CREATE TABLE IF NOT EXISTS attempts(request_id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,body_hash TEXT NOT NULL,state TEXT NOT NULL,response TEXT,created_at REAL NOT NULL)')
  if request_id is None:db.execute("UPDATE attempts SET state='purged',response=NULL WHERE workspace_id=?",(workspace_id,))
  else:
   row=db.execute('SELECT workspace_id FROM attempts WHERE request_id=?',(request_id,)).fetchone();require(row is None or row[0]==workspace_id,'TENANT_DENIED')
   if row:db.execute("UPDATE attempts SET state='purged',response=NULL WHERE request_id=?",(request_id,))
   else:db.execute("INSERT INTO attempts VALUES(?,?,?,'purged',NULL,0)",(request_id,workspace_id,'purged-before-dispatch'))
 os.chmod(path,0o600);return True

def verify_fixture(registry,manifest,*,request_id):
 """One original public question, one output, foreign denial and payload purge."""
 release=manifest['release_id'];namespace=manifest['workspace_namespace'];cell=registry.state()['warm'][release]
 registry.refresh_policy(release,namespace);secret=(registry.path(release)/'service.token').read_text().strip();ident=request_id
 body={'request_id':ident,'job_id':ident,'workspace_id':namespace,'release_id':release,'checkpoint_digest':manifest['checkpoint_digest'],'prompt':'hello tulshe','parameters':{'max_output_tokens':12}}
 with httpx.Client(timeout=30,trust_env=False,follow_redirects=False) as client:
  denied=client.post(cell['base_url']+'/generate',headers={'Authorization':'Bearer '+secret},json={**body,'workspace_id':'foreign-fixture-namespace'})
  require(denied.status_code==422,'TENANT_DENIED')
  response=client.post(cell['base_url']+'/generate',headers={'Authorization':'Bearer '+secret},json=body)
  require(response.status_code==200,'PRIVATE_INFERENCE_REJECTED');result=response.json()
  require(result.get('state')=='completed' and isinstance(result.get('text'),str) and result['text'].strip()
          and all(result.get('provenance',{}).get(key)==manifest[key] for key in ['release_id','workspace_namespace','checkpoint_digest','adapter_sha256','private_runtime_code_digest','training_dataset_digest','deployment_rights_dataset_digest'])
          and all(type(result.get('usage',{}).get(key))is int for key in ['input_tokens','output_tokens','total_tokens'])
          and 0<result['usage']['output_tokens']<=12 and 0<result['usage']['input_tokens']<=1024
          and result['usage']['total_tokens']==result['usage']['input_tokens']+result['usage']['output_tokens'],'PRIVATE_QUALIFICATION_INCOMPLETE')
  erased=client.delete(cell['base_url']+'/v1/attempts/'+ident,headers={'Authorization':'Bearer '+secret,'X-Workspace-ID':namespace})
  require(erased.status_code==200 and erased.json().get('purged') is True,'PRIVATE_PURGE_UNCONFIRMED')
  replay=client.post(cell['base_url']+'/generate',headers={'Authorization':'Bearer '+secret},json=body)
  require(replay.status_code==422,'PRIVATE_ATTEMPT_REPLAYED')
 import hashlib
 receipt={'release_id':release,'workspace_namespace':namespace,'actual_cpu_output':True,'foreign_namespace_denied':True,
          'purge_acknowledged':True,'purged_attempt_replay_denied':True,'request_id':ident,'output_sha256':hashlib.sha256(result['text'].encode()).hexdigest(),
          'usage':result['usage'],'training_dataset_digest':manifest['training_dataset_digest'],
          'deployment_rights_dataset_digest':manifest['deployment_rights_dataset_digest'],'private_training_performed':False,'quality_qualified':False,'production_eligible':False}
 registry.assert_allowed(release,namespace,manifest['checkpoint_digest']);return receipt
