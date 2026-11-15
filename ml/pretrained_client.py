"""App bridge to an exact signed and warmed local pretrained adapter cell."""
import httpx
from .pretrained_registry import configured
from .pipeline import TrainingError

def generate(prompt,parameters,*,job_id,workspace_id,release_id,checkpoint_digest,on_token=lambda value:True,cancelled=lambda:False):
    registry=configured();manifest=registry.read(release_id)
    if manifest['checkpoint_digest']!=checkpoint_digest:raise TrainingError('RELEASE_MISMATCH','Accepted adapter checkpoint pin changed')
    port=registry.state()['warm'].get(release_id)
    if not isinstance(port,int) or not 18200<=port<=18209:raise TrainingError('COLD_CANDIDATE','Pinned adapter cell is unavailable')
    if cancelled():raise InterruptedError('Cancelled before pretrained dispatch')
    body={'request_id':job_id,'job_id':job_id,'workspace_id':workspace_id,'release_id':release_id,'checkpoint_digest':checkpoint_digest,'prompt':prompt,'parameters':parameters}
    with httpx.Client(timeout=30,trust_env=False,follow_redirects=False) as client:response=client.post(f'http://127.0.0.1:{port}/generate',headers={'Authorization':'Bearer '+(registry.root/'.service-token').read_text().strip()},json=body)
    if response.status_code!=200:raise TrainingError('INFERENCE_REJECTED','The private adapter cell rejected the recorded attempt')
    result=response.json()
    if result.get('request_id')!=job_id or result.get('state')!='completed' or result.get('provenance',{}).get('release_id')!=release_id or result['provenance'].get('checkpoint_digest')!=checkpoint_digest or result['provenance'].get('adapter_sha256')!=manifest['adapter_sha256'] or result['provenance'].get('runtime_code_digest')!=manifest.get('runtime_code_digest'):raise TrainingError('RELEASE_MISMATCH','The adapter result differs from its accepted pins')
    usage=result.get('usage',{});text=result.get('text')
    if not isinstance(text,str) or any(isinstance(usage.get(key),bool) or not isinstance(usage.get(key),int) or usage[key]<0 for key in ('input_tokens','output_tokens','total_tokens')) or usage['total_tokens']!=usage['input_tokens']+usage['output_tokens'] or usage['input_tokens']>1024 or usage['output_tokens']>parameters.get('max_output_tokens',64):raise TrainingError('INVALID_USAGE','Authoritative local inference usage is invalid')
    for offset in range(0,len(text),16):
        if cancelled() or not on_token(text[offset:offset+16]):raise InterruptedError('Stopped while publishing pretrained text')
    return {key:value for key,value in result.items() if key not in {'request_id','state'}}

def purge(request_id,workspace_id,release_id):
    registry=configured();manifest=registry.read(release_id,allow_retired=True)
    if not manifest.get('runtime_code_digest'):
        # One-time migration for the original development-only cells which did
        # not yet implement DELETE. Never start or re-infer a legacy release.
        import sqlite3,time
        path=registry.root/'cells'/release_id/'attempts.sqlite'
        with sqlite3.connect(path) as db:
            db.execute('PRAGMA secure_delete=ON')
            row=db.execute('SELECT workspace_id FROM attempts WHERE request_id=?',(request_id,)).fetchone()
            if row and row[0]!=workspace_id:raise TrainingError('PURGE_FAILED','Legacy receipt belongs to another workspace')
            if row:db.execute("UPDATE attempts SET state='purged',response=NULL WHERE request_id=?",(request_id,))
            else:db.execute("INSERT INTO attempts VALUES(?,?,?,'purged',NULL,?)",(request_id,workspace_id,'purged-before-dispatch',time.time()))
        return True
    port=registry.state()['warm'].get(release_id)
    if not isinstance(port,int) or not 18200<=port<=18209:raise TrainingError('COLD_CANDIDATE','The recorded private cell is unavailable for payload deletion')
    with httpx.Client(timeout=5,trust_env=False,follow_redirects=False) as client:response=client.delete(f'http://127.0.0.1:{port}/v1/attempts/'+request_id,headers={'Authorization':'Bearer '+(registry.root/'.service-token').read_text().strip(),'X-Workspace-ID':workspace_id})
    if response.status_code!=200 or response.json().get('purged') is not True:raise TrainingError('PURGE_FAILED','The private cell did not acknowledge payload deletion')
    return True
