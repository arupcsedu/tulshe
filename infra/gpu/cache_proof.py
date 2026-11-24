"""Bounded public cache probe. An operator-owned launch record is required.

Generation uses only the public synthetic prompt below. Raw output/key material
is never evidence. Reset means a native engine bool plus permanent retirement;
a replacement cell is separately measured, never described as a resumed cache.
"""
import argparse,json,time,os
from pathlib import Path
import httpx
from .qualify_cache import cleanup
from . import cache_window
from services.workers.gpu_policy import DEFAULT_PROFILE,profile_name
from services.workers.text_cache import PINS,control_code_digest,_atomic

PROMPT=('The imaginary library has twelve blue doors. '*100)+'Reply with the number twelve only.'
def usage_record(value,engine):
    details=value.get('prompt_tokens_details');cached=0 if details is None and engine in {'vllm','sglang'} else details.get('cached_tokens') if isinstance(details,dict) else None
    if any(type(value.get(key)) is not int for key in ['prompt_tokens','completion_tokens','total_tokens']) or not 0<value['prompt_tokens']<=1792 or not 0<=value['completion_tokens']<=8 or value['total_tokens']!=value['prompt_tokens']+value['completion_tokens'] or type(cached) is not int or not 0<=cached<=value['prompt_tokens']:raise ValueError('Authoritative dedicated cache meter is missing or unbounded')
    return {key:value[key] for key in ['prompt_tokens','completion_tokens','total_tokens']}|{'cached_tokens':cached}
def probe(record,*,retire=False):
    if record.get('gpu')==0:
        with cache_window.window(record):return _probe(record,retire=retire)
    if profile_name()==DEFAULT_PROFILE:raise ValueError('Current dedicated-cache proofs require physical GPU0')
    return _probe(record,retire=retire)
def _probe(record,*,retire=False):
    cfg=record['config'];folder=Path(record['folder']);secret=(folder/'inference.token').read_text().strip();control=(folder/'control.token').read_text().strip()
    headers={'Authorization':'Bearer '+secret,'X-Workspace-ID':cfg['workspace_namespace'],'X-Release-ID':cfg['release_id']}
    usage=[];statuses={};started=time.monotonic()
    with httpx.Client(base_url=cfg['base_url'],headers=headers,timeout=60,trust_env=False,follow_redirects=False) as client:
        observed=client.get('/internal/cache/status',headers={'Authorization':'Bearer '+control});observed.raise_for_status()
        if observed.json()['control_code_sha256']!=control_code_digest():raise ValueError('Cache control runtime changed')
        for _ in range(2):
            response=client.post('/v1/chat/completions',json={'model':cfg['model_id'],'messages':[{'role':'user','content':PROMPT}],'max_tokens':8,'temperature':0,'stream':False,'chat_template_kwargs':{'enable_thinking':False}});response.raise_for_status();value=response.json()['usage'];usage.append(usage_record(value,cfg['engine']))
        statuses['wrong_workspace']=client.post('/v1/chat/completions',headers={'X-Workspace-ID':'cache-proof-unrelated'},json={}).status_code
        statuses['wrong_release']=client.post('/v1/chat/completions',headers={'X-Release-ID':'unrelated-release'},json={}).status_code
        statuses['native_admin_denied']=client.post('/reset_prefix_cache',json={}).status_code
        if retire:
            response=client.post('/internal/cache/reset',headers={'Authorization':'Bearer '+control},json={'timeout_seconds':10});statuses['native_reset']=response.status_code;statuses['native_reset_verified']=response.status_code==200 and response.json().get('reset_verified') is True
            statuses['retired_request']=client.post('/v1/chat/completions',json={}).status_code
    return {'limits':{key:cfg[key] for key in ['max_input_tokens','max_output_tokens','context_window','concurrency']},'pins':{key:cfg[key] for key in PINS},'physical_profile':{'device':record.get('gpu'),'policy':record.get('physical_device_policy'),'wrapper_sha256':record.get('physical_wrapper_sha256')},'control_code_sha256':control_code_digest(),'usage':usage,'http_statuses':statuses,'client_generation_calls':2,'rejected_generation_calls':2+int(retire),'elapsed_seconds':time.monotonic()-started,'co_resident_image':False if record.get('gpu')==0 else None,'isolated_slo_qualified':False}
def combine(alpha,beta,alpha_absent):
    if alpha['pins']!=beta['pins'] or alpha['limits']!=beta['limits'] or alpha['control_code_sha256']!=beta['control_code_sha256']:raise ValueError('Cache qualification profiles must match exactly')
    if 'physical_profile' in alpha or 'physical_profile' in beta:
        if alpha.get('physical_profile')!=beta.get('physical_profile'):raise ValueError('Cache physical qualification profiles must match exactly')
    checks={'reuse_observed':all(item['usage'][1]['cached_tokens']>0 for item in [alpha,beta]),'cross_workspace_denied':all(item['http_statuses']['wrong_workspace']==403 for item in [alpha,beta]),'release_denied':all(item['http_statuses']['wrong_release']==409 for item in [alpha,beta]),'native_reset_verified':alpha['http_statuses']['native_reset_verified'] is True,'destroyed_cell_absent':alpha_absent is True,'replacement_zero_cached':beta['usage'][0]['cached_tokens']==0,'deletion_denied':alpha['http_statuses']['retired_request']==409,'namespace_immutable':all(item['http_statuses']['wrong_workspace']==403 and item['http_statuses']['native_admin_denied']==404 for item in [alpha,beta])}
    return {'version':1,'public_synthetic':True,'pins':alpha['pins'],'limits':alpha['limits'],'physical_profile':alpha.get('physical_profile'),'control_code_sha256':alpha['control_code_sha256'],'checks':checks,'qualification_scope':'exact engine/control shim/pins/limits, immutable workspace cells; verified native reset then destruction and separately measured fresh namespace','alpha':alpha,'replacement':beta,'production_slo_qualified':False,'quality_qualified':False}
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--launch-record',required=True);parser.add_argument('--output',required=True);parser.add_argument('--retire',action='store_true');parser.add_argument('--run',action='store_true');args=parser.parse_args()
    if not args.run:raise SystemExit('Explicit --run required for two bounded public generation calls')
    path=Path(args.output)
    # Reserve before reading credentials or making any request.
    with os.fdopen(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600),'w') as target:json.dump({'state':'intent','maximum_generation_requests':2,'maximum_output_tokens':16},target)
    path.chmod(0o600)
    try:
        record=json.loads(Path(args.launch_record).read_text())
        if record.get('gpu')!=0:raise ValueError('Current dedicated-cache proofs require physical GPU0')
        cache_window.runtime_environment()
        result=probe(record,retire=args.retire)
    except BaseException as error:
        _atomic(path,json.dumps({'state':'incomplete_unknown','maximum_generation_requests':2,'maximum_output_tokens':16,'error_class':type(error).__name__}).encode());raise
    _atomic(path,(json.dumps(result,indent=2)+'\n').encode());print(json.dumps({'usage':result['usage'],'http_statuses':result['http_statuses'],'generation_calls':2}))
if __name__=='__main__':main()
