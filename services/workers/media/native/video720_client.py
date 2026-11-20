"""One-submit fixed720p native client with strict bounded canonical ingress."""
import base64,json,re,time
from pathlib import Path
import httpx
from .video720 import CAPABILITY,MODEL,RELEASE,CHECKPOINT,MAX_BYTES,EXECUTION_SECONDS,configuration,settings,source_digest,validate_video
from .validation import MediaError

def _id(value):
    if not isinstance(value,str)or not re.fullmatch(r'[A-Za-z0-9_:.-]{1,160}',value):raise MediaError('INVALID_INPUT','A bounded immutable native attempt ID is required.')
    return value

def generate_video720(prompt,parameters,output_path,*,job_id,workspace_id,request_id=None,model_id=None,release_id=None,checkpoint_digest=None,runtime_image_digest=None,adapter_digest=None,cancelled=lambda:False,_transport=None,_clock=time.monotonic,_sleep=time.sleep):
    p=settings(prompt,parameters);config,token=configuration();ident=_id(request_id or job_id)
    if not isinstance(workspace_id,str)or not 1<=len(workspace_id)<=160:raise MediaError('INVALID_INPUT','A trusted workspace is required.')
    pins={'model_id':model_id or MODEL,'release_id':release_id or RELEASE,'checkpoint_digest':checkpoint_digest or CHECKPOINT,'runtime_image_digest':runtime_image_digest or config['runtime_image_digest'],'adapter_digest':adapter_digest or source_digest()}
    if any(pins[k]!=config[k]for k in pins):raise MediaError('RELEASE_MISMATCH','The accepted upscaled720 native pins differ from configuration.')
    if cancelled():raise InterruptedError('Cancelled before the native720p request.')
    def request(client,method,path,body=None):
        with client.stream(method,path,json=body)as response:
            raw=bytearray()
            for chunk in response.iter_bytes():
                raw.extend(chunk)
                if len(raw)>MAX_BYTES*4//3+65536:raise MediaError('RESPONSE_LIMIT','The native720p response exceeds its admitted transfer cap.')
            try:value=json.loads(raw)
            except ValueError:raise MediaError('MALFORMED_RESPONSE','The native720p response is not JSON.')from None
            if not isinstance(value,dict):raise MediaError('MALFORMED_RESPONSE','A native720p response object is required.')
            return response.status_code,value
    with httpx.Client(base_url=config['base_url'],headers={'Authorization':'Bearer '+token,'X-Workspace-ID':workspace_id},timeout=httpx.Timeout(5,connect=1),trust_env=False,follow_redirects=False,transport=_transport)as client:
        code,health=request(client,'GET','/healthz')
        expected={**pins,'adapter_digest':source_digest(),'max_execution_seconds':EXECUTION_SECONDS,'resource_pool_id':'gpu-media'}
        if code!=200 or health.get('ready')is not True or health.get('capability_id')!=CAPABILITY or health.get('max_duration_seconds')!=5 or health.get('native_720_generation')is not False or any(health.get(k)!=v for k,v in expected.items()):raise MediaError('RELEASE_MISMATCH','The exact upscaled720 native worker is not ready on its admitted pins.')
        body={'schema_version':'1.0.0','request_id':ident,'job_id':job_id,'workspace_id':workspace_id,'capability_id':CAPABILITY,**pins,'prompt':prompt,'parameters':p}
        if cancelled():raise InterruptedError('Cancelled before the native720p dispatch.')
        state=None
        try:
            code,state=request(client,'POST','/v1/media/generate',body)
            if code not in{200,202}:raise MediaError('DISPATCH_REJECTED','The upscaled720 native attempt was rejected.')
        except httpx.TransportError:pass
        deadline=_clock()+EXECUTION_SECONDS
        while not isinstance(state,dict)or state.get('state')not in{'completed','failed','cancelled'}:
            if cancelled():
                try:request(client,'POST','/v1/media/'+ident+'/cancel')
                except httpx.HTTPError:pass
                raise InterruptedError('Upscaled720 native cancellation requested.')
            if _clock()>=deadline:raise MediaError('ATTEMPT_UNKNOWN','The original native720p attempt needs reconciliation; do not redispatch.')
            _sleep(.1)
            try:
                code,state=request(client,'GET','/v1/media/'+ident)
                if code==404:raise MediaError('ATTEMPT_UNKNOWN','The original native720p receipt is unavailable; do not resubmit.')
                if code!=200:raise MediaError('STATUS_FAILED','The original native720p status is unavailable.')
            except httpx.TransportError:continue
        if state['state']=='cancelled':raise InterruptedError('Upscaled720 native generation cancelled.')
        if state['state']!='completed':raise MediaError('GENERATION_FAILED','Native720p did not produce one validated complete audiovisual artifact.')
        if state.get('request_id')!=ident or state.get('workspace_id')!=workspace_id or state.get('job_id')!=job_id:raise MediaError('MANIFEST_MISMATCH','The native720p receipt differs from the trusted job/workspace scope.')
        meta=state.get('metadata');encoded=state.get('video_base64')
        if not isinstance(meta,dict)or any(meta.get(k)!=v for k,v in pins.items())or meta.get('adapter_digest')!=source_digest()or meta.get('duration_limit_seconds')!=5 or meta.get('num_inference_steps')!=10 or meta.get('sr_evaluations')!=12 or meta.get('sr_tiles')!=6 or meta.get('sr_steps_per_tile')!=2 or meta.get('native_720_generation')is not False or meta.get('input_training_included')is not False:raise MediaError('MANIFEST_MISMATCH','The native720p output differs from admitted pins or steps.')
        if not isinstance(encoded,str)or len(encoded)>MAX_BYTES*4//3+8:raise MediaError('RESPONSE_LIMIT','The native720p video transfer is too large.')
        try:data=base64.b64decode(encoded,validate=True)
        except ValueError:raise MediaError('MALFORMED_RESPONSE','The native720p video is not valid base64.')from None
        if cancelled():raise InterruptedError('Upscaled720 native cancelled before quarantine.')
        output=Path(output_path);output.parent.mkdir(parents=True,exist_ok=True);quarantine=output.with_suffix(output.suffix+'.quarantine')
        try:
            quarantine.write_bytes(data)
            checked=validate_video(quarantine,expected=meta)
            if cancelled():raise InterruptedError('Upscaled720 native cancelled before publication.')
            quarantine.replace(output);meta['decode_sandbox']=checked['decode_sandbox']
        finally:quarantine.unlink(missing_ok=True)
        return meta

def purge_video720(request_id,workspace_id,*,_transport=None):
    ident=_id(request_id);config,token=configuration()
    if not isinstance(workspace_id,str)or not workspace_id:raise MediaError('INVALID_INPUT','A trusted workspace is required.')
    with httpx.Client(timeout=5,trust_env=False,follow_redirects=False,transport=_transport)as client:
        response=client.delete(config['base_url']+'/v1/media/'+ident,headers={'Authorization':'Bearer '+token,'X-Workspace-ID':workspace_id})
    if response.status_code!=200:raise MediaError('PURGE_FAILED','The exact native720p purge acknowledgment must be retried.')
    value=response.json()
    return isinstance(value,dict)and value.get('deleted')is True and value.get('pending')is False
