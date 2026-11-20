"""One-submit fixed120s native client with strict bounded canonical ingress."""
import base64,json,re,time
from pathlib import Path
import httpx
from .music120 import CAPABILITY,MODEL,RELEASE,CHECKPOINT,MAX_BYTES,EXECUTION_SECONDS,configuration,settings,source_digest,validate_audio
from .validation import MediaError

def _id(value):
    if not isinstance(value,str)or not re.fullmatch(r'[A-Za-z0-9_:.-]{1,160}',value):raise MediaError('INVALID_INPUT','A bounded immutable native attempt ID is required.')
    return value

def generate_song120(prompt,parameters,output_path,*,job_id,workspace_id,request_id=None,lyrics='',style='',model_id=None,release_id=None,checkpoint_digest=None,runtime_image_digest=None,cancelled=lambda:False,_transport=None,_clock=time.monotonic,_sleep=time.sleep):
    p=settings(prompt,parameters,lyrics=lyrics,style=style);config,token=configuration();ident=_id(request_id or job_id)
    if not isinstance(workspace_id,str)or not 1<=len(workspace_id)<=160:raise MediaError('INVALID_INPUT','A trusted workspace is required.')
    pins={'model_id':model_id or MODEL,'release_id':release_id or RELEASE,'checkpoint_digest':checkpoint_digest or CHECKPOINT,'runtime_image_digest':runtime_image_digest or config['runtime_image_digest']}
    if any(pins[k]!=config[k]for k in pins):raise MediaError('RELEASE_MISMATCH','The accepted two-minute native pins differ from configuration.')
    if cancelled():raise InterruptedError('Cancelled before the native120s request.')
    def request(client,method,path,body=None):
        with client.stream(method,path,json=body)as response:
            raw=bytearray()
            for chunk in response.iter_bytes():
                raw.extend(chunk)
                if len(raw)>MAX_BYTES*4//3+65536:raise MediaError('RESPONSE_LIMIT','The native120s response exceeds its admitted transfer cap.')
            try:value=json.loads(raw)
            except ValueError:raise MediaError('MALFORMED_RESPONSE','The native120s response is not JSON.')from None
            if not isinstance(value,dict):raise MediaError('MALFORMED_RESPONSE','A native120s response object is required.')
            return response.status_code,value
    with httpx.Client(base_url=config['base_url'],headers={'Authorization':'Bearer '+token,'X-Workspace-ID':workspace_id},timeout=httpx.Timeout(5,connect=1),trust_env=False,follow_redirects=False,transport=_transport)as client:
        code,health=request(client,'GET','/healthz')
        expected={**pins,'adapter_digest':source_digest(),'max_execution_seconds':EXECUTION_SECONDS,'resource_pool_id':'gpu-media'}
        if code!=200 or health.get('ready')is not True or health.get('capability_id')!=CAPABILITY or health.get('max_duration_seconds')!=120 or any(health.get(k)!=v for k,v in expected.items()):raise MediaError('RELEASE_MISMATCH','The exact two-minute native worker is not ready on its admitted pins.')
        body={'schema_version':'1.0.0','request_id':ident,'job_id':job_id,'workspace_id':workspace_id,'capability_id':CAPABILITY,**pins,'prompt':prompt,'parameters':p,'lyrics':lyrics,'style':style}
        if cancelled():raise InterruptedError('Cancelled before the native120s dispatch.')
        state=None
        try:
            code,state=request(client,'POST','/v1/media/generate',body)
            if code not in{200,202}:raise MediaError('DISPATCH_REJECTED','The two-minute native attempt was rejected.')
        except httpx.TransportError:pass
        deadline=_clock()+EXECUTION_SECONDS
        while not isinstance(state,dict)or state.get('state')not in{'completed','failed','cancelled'}:
            if cancelled():
                try:request(client,'POST','/v1/media/'+ident+'/cancel')
                except httpx.HTTPError:pass
                raise InterruptedError('Two-minute native cancellation requested.')
            if _clock()>=deadline:raise MediaError('ATTEMPT_UNKNOWN','The original native120s attempt needs reconciliation; do not redispatch.')
            _sleep(.1)
            try:
                code,state=request(client,'GET','/v1/media/'+ident)
                if code==404:raise MediaError('ATTEMPT_UNKNOWN','The original native120s receipt is unavailable; do not resubmit.')
                if code!=200:raise MediaError('STATUS_FAILED','The original native120s status is unavailable.')
            except httpx.TransportError:continue
        if state['state']=='cancelled':raise InterruptedError('Two-minute native generation cancelled.')
        if state['state']!='completed':raise MediaError('GENERATION_FAILED','Native120s did not produce one validated full-duration artifact.')
        if state.get('request_id')!=ident or state.get('workspace_id')!=workspace_id or state.get('job_id')!=job_id:raise MediaError('MANIFEST_MISMATCH','The native120s receipt differs from the trusted job/workspace scope.')
        meta=state.get('metadata');encoded=state.get('audio_base64')
        if not isinstance(meta,dict)or any(meta.get(k)!=v for k,v in pins.items())or meta.get('adapter_digest')!=source_digest()or meta.get('duration_limit_seconds')!=120 or meta.get('num_inference_steps')!=8:raise MediaError('MANIFEST_MISMATCH','The native120s output differs from admitted pins or steps.')
        if not isinstance(encoded,str)or len(encoded)>MAX_BYTES*4//3+8:raise MediaError('RESPONSE_LIMIT','The native120s audio transfer is too large.')
        try:data=base64.b64decode(encoded,validate=True)
        except ValueError:raise MediaError('MALFORMED_RESPONSE','The native120s audio is not valid base64.')from None
        validate_audio(data,expected=meta)
        if cancelled():raise InterruptedError('Two-minute native cancelled before quarantine.')
        output=Path(output_path);output.parent.mkdir(parents=True,exist_ok=True);quarantine=output.with_suffix(output.suffix+'.quarantine')
        try:
            quarantine.write_bytes(data)
            from services.asset_processing.client import probe,SandboxError
            try:full=probe(quarantine,timeout=60,max_duration_seconds=120,max_tracks=1,cancelled=cancelled)
            except SandboxError:raise MediaError('INVALID_AUDIO','The isolated full120s audio decode failed.')from None
            streams=full.get('streams',[])
            if full.get('_sandbox',{}).get('full_decode')is not True or len(streams)!=1 or streams[0].get('codec_name')!='pcm_s16le' or int(streams[0].get('sample_rate',0))!=48000 or streams[0].get('channels')!=2:raise MediaError('INVALID_AUDIO','The isolated native120s format differs from the accepted preset.')
            duration=float(full.get('format',{}).get('duration',0))
            if not 119.9<=duration<=120 or round(duration*1000)!=meta['duration_ms']:raise MediaError('DURATION_MISMATCH','The isolated native120s decode differs from the full preset.')
            if cancelled():raise InterruptedError('Two-minute native cancelled before publication.')
            quarantine.replace(output);meta['decode_sandbox']=full['_sandbox']
        finally:quarantine.unlink(missing_ok=True)
        return meta

def purge_music120(request_id,workspace_id,*,_transport=None):
    ident=_id(request_id);config,token=configuration()
    if not isinstance(workspace_id,str)or not workspace_id:raise MediaError('INVALID_INPUT','A trusted workspace is required.')
    with httpx.Client(timeout=5,trust_env=False,follow_redirects=False,transport=_transport)as client:
        response=client.delete(config['base_url']+'/v1/media/'+ident,headers={'Authorization':'Bearer '+token,'X-Workspace-ID':workspace_id})
    if response.status_code!=200:raise MediaError('PURGE_FAILED','The exact native120s purge acknowledgment must be retried.')
    value=response.json()
    return isinstance(value,dict)and value.get('deleted')is True and value.get('pending')is False
