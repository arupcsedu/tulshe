"""Explicit fixed120-second ACE engineering profile; the existing60s stays intact."""
import hashlib,json,os,re,threading,time
from pathlib import Path
import httpx
from .music import MODEL,REVISION,CHECKPOINT,SOURCE,NativeMusicGenerator,validate_music
from .validation import MediaError

ROOT=Path(__file__).resolve().parents[4]
CAPABILITY='song-acestep15-120'
ROUTE='native-acestep-music-120'
RELEASE='acestep15-turbo-19671f40-native-120-v1'
MAX_BYTES=23040044
EXECUTION_SECONDS=600
MIN_FREE_GPU_BYTES=2*1024**3
SOURCE_FILES=['services/workers/media/native/music.py','services/workers/media/native/music120.py','services/workers/media/native/music120_server.py','services/workers/media/native/server.py','services/workers/media/native/pins.py','services/workers/media/native/validation.py','services/workers/gpu_device.py','services/workers/isolated_entrypoint.py']

def source_digest():
    entries={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()for name in SOURCE_FILES}
    return hashlib.sha256(json.dumps(entries,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def settings(prompt,parameters=None,*,lyrics='',style=''):
    if not isinstance(prompt,str)or not prompt.strip()or not isinstance(style,str)or len(prompt)+len(style)>500:raise MediaError('INVALID_INPUT','Use a caption and style of at most500characters combined.')
    if not isinstance(lyrics,str)or len(lyrics)>4096:raise MediaError('INVALID_INPUT','Lyrics must contain at most4096characters.')
    if not(prompt+style+lyrics).isascii():raise MediaError('UNSUPPORTED_LANGUAGE','This fixed120s engineering profile accepts ASCII English text only.')
    p={}if parameters is None else parameters
    if not isinstance(p,dict)or set(p)-{'duration_seconds','inference_steps','seed','bpm','language'}:raise MediaError('UNSUPPORTED_OPTION','Only the declared fixed120s controls are supported.')
    values={'duration_seconds':p.get('duration_seconds',120),'inference_steps':p.get('inference_steps',8),'seed':p.get('seed',42),'bpm':p.get('bpm',120),'language':p.get('language','en')}
    for key,low,high in [('duration_seconds',120,120),('inference_steps',8,8),('seed',0,2147483647),('bpm',30,300)]:
        if type(values[key])is not int or not low<=values[key]<=high:raise MediaError('INVALID_LIMIT','A fixed120s native control is outside its admitted bounds.')
    if values['language']!='en':raise MediaError('UNSUPPORTED_LANGUAGE','Only English is declared for this engineering profile.')
    return values

def validate_audio(data,*,expected=None):
    value=validate_music(data,duration_seconds=120,expected=expected)
    if not 119900<=value['duration_ms']<=120000:raise MediaError('DURATION_MISMATCH','The fixed120s profile requires a complete119.9–120.0second output.')
    return value

def require_headroom(torch_module=None):
    if torch_module is None:
        import torch as torch_module
    free,_=torch_module.cuda.mem_get_info()
    if free<MIN_FREE_GPU_BYTES:raise MediaError('GPU_HEADROOM','The fixed120s attempt requires at least2GiB live device headroom.')
    return int(free)

class NativeMusic120Generator(NativeMusicGenerator):
    capability_id=CAPABILITY
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.lock=threading.RLock()
    @staticmethod
    def validate(body):return settings(body.get('prompt'),body.get('parameters'),lyrics=body.get('lyrics',''),style=body.get('style',''))
    def health(self):
        return{**super().health(),'capability_id':CAPABILITY,'release_id':RELEASE,'adapter_digest':source_digest(),'resource_pool_id':'gpu-media','max_duration_seconds':120,'max_execution_seconds':EXECUTION_SECONDS,'qualified':False}
    def generate_job(self,body,path,*,cancelled):
        self.validate(body)
        free_samples=[]
        def guard(module,args):
            if cancelled():raise InterruptedError('Two-minute native attempt cancelled before a denoiser pass.')
            free_samples.append(require_headroom())
        with self.lock:
            hook=self.handler.model.decoder.register_forward_pre_hook(guard)
            try:meta=super().generate_job(body,path,cancelled=cancelled)
            finally:hook.remove()
        checked=validate_audio(Path(path).read_bytes(),expected=meta)
        return{**meta,**checked,'capability_id':CAPABILITY,'release_id':RELEASE,'adapter_digest':source_digest(),'duration_limit_seconds':120,'minimum_observed_free_gpu_bytes':min(free_samples)if free_samples else None,'native_forward_calls_checked':len(free_samples),'qualified':False}

def _private_file(path,maximum):
    path=Path(path)
    if path.is_symlink()or not path.is_file()or path.stat().st_mode&0o077 or path.stat().st_size>maximum:raise ValueError('Private regular profile and token files are required')
    return path

def configuration():
    try:
        path=_private_file(os.getenv('TULSHE_MUSIC_120_RUNTIME_FILE',str(ROOT/'.data/music120-runtime/runtime.json')),65536)
        config=json.loads(path.read_text())
        required={'schema_version','enabled','base_url','token_file','model_id','upstream_revision','release_id','checkpoint_digest','runtime_image_digest','adapter_digest','resource_pool_id','max_execution_seconds'}
        if not isinstance(config,dict)or set(config)!=required or config['schema_version']!='1.0.0'or config['enabled']is not True or config['base_url']!='http://127.0.0.1:18111':raise ValueError()
        expected={'model_id':MODEL,'upstream_revision':REVISION,'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'adapter_digest':source_digest(),'resource_pool_id':'gpu-media','max_execution_seconds':EXECUTION_SECONDS}
        if any(config[k]!=v for k,v in expected.items())or type(config['max_execution_seconds'])is not int or not re.fullmatch(r'sha256:[0-9a-f]{64}',str(config['runtime_image_digest'])):raise ValueError()
        token=_private_file(config['token_file'],4096).read_text().strip()
        if not 32<=len(token)<=4096:raise ValueError()
        return config,token
    except(OSError,ValueError,TypeError,KeyError):raise MediaError('RUNTIME_UNAVAILABLE','The exact isolated120s music profile is not configured.')from None

def status():
    try:
        config,token=configuration()
        with httpx.Client(timeout=.5,trust_env=False,follow_redirects=False)as client:r=client.get(config['base_url']+'/healthz',headers={'Authorization':'Bearer '+token})
        v=r.json()
        keys=['model_id','upstream_revision','release_id','checkpoint_digest','runtime_image_digest','adapter_digest','resource_pool_id','max_execution_seconds']
        if r.status_code!=200 or not isinstance(v,dict)or v.get('ready')is not True or v.get('capability_id')!=CAPABILITY or any(v.get(k)!=config[k]for k in keys)or v.get('max_duration_seconds')!=120 or v.get('qualified')is not False:return{}
        return v
    except(MediaError,httpx.HTTPError,ValueError,TypeError):return{}

def capabilities(plan,retention_days,*,health=None,include_disabled=False):
    enabled=os.getenv('TULSHE_MUSIC_120_ENABLED')=='1'
    if not enabled and not include_disabled:return[]
    health=(status()if health is None else health)if enabled else{}
    ready=bool(health);entitled=plan in{'creator','pro','team','enterprise'};available=ready and entitled
    return[{'id':CAPABILITY,'name':'ACE-Step1.5 Turbo · two-minute engineering song','label':'ACE-Step1.5 Turbo · two-minute engineering song','mode':'song','model_id':MODEL,'route':ROUTE,'release_id':RELEASE,'price_credits':100,'price_scope':'Provisional local engineering credits; production pricing and quality unqualified.','readiness':'dev_ready'if ready else'blocked','available':available,'qualified':False,'auto_eligible':False,'environment_profile':'gpu-staging','unavailable_code':None if available else'entitlement_required'if ready and not entitled else'route_unavailable','unavailable_reason':None if available else'A paid plan is required.'if ready and not entitled else'The exact isolated two-minute native worker is not enabled or healthy.','inputs':['text','lyrics','style'],'outputs':['audio'],'output_mime_types':['audio/wav'],'supports_reference_images':False,'supports_reference_audio':False,'languages':['en'],'parameters':{'duration_seconds':{'type':'integer','enum':[120],'minimum':120,'maximum':120,'default':120,'title':'Song duration(seconds)'},'inference_steps':{'type':'integer','enum':[8],'minimum':8,'maximum':8,'default':8,'title':'Native diffusion steps'},'seed':{'type':'integer','minimum':0,'maximum':2147483647,'default':42,'title':'Seed'},'bpm':{'type':'integer','minimum':30,'maximum':300,'default':120,'title':'Tempo(BPM)'},'language':{'type':'string','enum':['en'],'default':'en','title':'Lyrics language'}},'limits':{'max_input_characters':500,'max_lyrics_characters':4096,'max_duration_seconds':120,'max_execution_seconds':EXECUTION_SECONDS,'max_output_bytes':MAX_BYTES,'sample_rate':48000,'channels':2},'external':False,'provider':None,'provider_details':{},'paid_only':False,'retention_days':retention_days,'checkpoint_revision':REVISION,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':health.get('runtime_image_digest'),'adapter_digest':source_digest(),'runtime_version':'Exact isolated ACE8-step fixed120s native engineering profile','license':'MIT; bundled component licenses retained in the immutable snapshot.','limitation':'Fixed120-second ASCII English engineering profile. Lyrics are supplied to the native model; ordering,intelligibility,Bengali,quality and latency/yield require independent qualification. Separate from the unchanged60-second route.'}]
