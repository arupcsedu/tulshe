"""Operator-owned, default-disabled profiles for the two fixed vendor protocols.

Discovery reads local approved configuration only. Public pins contain no
credentials, local paths, supplier output URLs or account/project identifiers.
"""
from dataclasses import dataclass,field,replace
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
import hashlib,json,os,re,secrets,time
import httpx
from services.provider_gateway.gateway import ProviderError
from services.provider_gateway.live import LiveProviderGateway,ProviderPolicy,ExecutionProfile,timestamp
from services.provider_gateway.real_adapters import RunwayVideo,VertexLyria
from . import config
from .errors import fail

ROUTES={'live-provider-runway':'runway','live-provider-vertex-lyria':'vertex-lyria'}
MODELS={'runway':'gen4.5','vertex-lyria':'lyria-002'}
TOOLS={'model.capabilities.v1','generation.submit.v1','generation.status.v1','generation.cancel.v1','usage.reconcile.v1'}
ID=re.compile(r'^[A-Za-z0-9_.:-]{1,128}$')
def is_live(value):return isinstance(value,dict) and value.get('route') in ROUTES
def is_external(value):return isinstance(value,dict) and isinstance(value.get('route'),str) and value['route'].startswith(('fixture-provider','live-provider-'))
def root():return config.DATA_ROOT/'live-provider'
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def require(value,code='PROFILE_INVALID'):
    if not value:raise ProviderError(code,'The operator-reviewed provider profile is unavailable.')
def private_json(path):
    path=Path(path);require(path.is_file() and not path.is_symlink() and not path.stat().st_mode&0o077 and path.stat().st_size<=65536)
    return json.loads(path.read_bytes())
def secret(path,minimum=16):
    path=Path(path);require(path.is_absolute() and path.is_file() and not path.is_symlink() and not path.stat().st_mode&0o077 and path.stat().st_size<=8192,'CREDENTIALS_MISSING');value=path.read_text().strip();require(minimum<=len(value)<=8192 and value.isascii(),'CREDENTIALS_MISSING');return value
def integer(value,low,high):return type(value)is int and low<=value<=high

@dataclass(frozen=True)
class Profile:
    raw:dict=field(repr=False)
    digest:str
    @property
    def id(self):return self.raw['id']
    @property
    def provider(self):return self.raw['provider_id']
    def policy(self):
        p=self.raw['policy'];return ProviderPolicy(provider_id=self.provider,account_id=p['account_id'],region=p['region'],project_id=p.get('project_id',''),terms_version=p['terms_version'],retention_policy=p['retention_policy'],rate_revision=p['rate_revision'],rate_expires_at=timestamp(p['rate_expires_at']),cost_ceiling_minor=p['cost_ceiling_minor'],max_provider_credits=p.get('max_provider_credits'),output_hosts=frozenset(p['output_hosts']),terms_approved=True,processor_approved=True,region_approved=True,rates_approved=True,credential=lambda:secret(p['credential_file']))
    def execution(self):
        e=self.raw['execution'];return ExecutionProfile(enabled=e['enabled'] and os.getenv('TULSHE_PROVIDER_ENABLED')=='1',authorization_id=e['authorization_id'],qualification_sha256=e['qualification_sha256'],expires_at=timestamp(e['expires_at']),max_calls=e['max_calls'],max_spend_minor=e['max_spend_minor'],provider_ids=frozenset(e['provider_ids']))

def parse(raw,*,current=True):
    require(isinstance(raw,dict) and set(raw)=={'id','enabled','provider_id','model_id','release_id','label','price_credits','price_approved','deadline_seconds','policy','execution','service_token_file','output_egress_approved'})
    require(raw['provider_id'] in MODELS and raw['model_id']==MODELS[raw['provider_id']]);require(all(isinstance(raw[k],str) and ID.fullmatch(raw[k]) for k in ['id','release_id']));require(isinstance(raw['label'],str) and 1<=len(raw['label'])<=100)
    require(raw['enabled']is True and raw['price_approved']is True and type(raw['output_egress_approved'])is bool and integer(raw['price_credits'],1,1000000) and integer(raw['deadline_seconds'],30,900))
    p=raw['policy'];allowed={'account_id','region','project_id','terms_version','retention_policy','rate_revision','rate_expires_at','cost_ceiling_minor','max_provider_credits','output_hosts','terms_approved','processor_approved','region_approved','rates_approved','credential_file'}
    require(isinstance(p,dict) and set(p)==allowed);require(all(isinstance(p[k],str) and 1<=len(p[k])<=256 for k in ['account_id','region','terms_version','retention_policy','rate_revision','credential_file']));require(all(p[k]is True for k in ['terms_approved','processor_approved','region_approved','rates_approved']))
    require(integer(p['cost_ceiling_minor'],1,1000000) and (p['max_provider_credits']is None or integer(p['max_provider_credits'],0,1000000000)))
    require(isinstance(p['output_hosts'],list) and len(p['output_hosts'])<=8 and all(isinstance(h,str) and re.fullmatch(r'[a-z0-9.-]{3,253}',h) and '.' in h for h in p['output_hosts']))
    require(raw['provider_id']!='runway' or bool(p['output_hosts']) and raw['output_egress_approved']is True)
    require(raw['provider_id']!='vertex-lyria' or p['region'] in {'global','us-central1'} and isinstance(p['project_id'],str) and re.fullmatch(r'[a-z][a-z0-9-]{4,61}[a-z0-9]',p['project_id']))
    e=raw['execution'];require(isinstance(e,dict) and set(e)=={'enabled','authorization_id','qualification_sha256','expires_at','max_calls','max_spend_minor','provider_ids'})
    require(e['enabled']is True and isinstance(e['authorization_id'],str) and ID.fullmatch(e['authorization_id']) and isinstance(e['qualification_sha256'],str) and re.fullmatch('[0-9a-f]{64}',e['qualification_sha256']) and integer(e['max_calls'],1,1000) and integer(e['max_spend_minor'],p['cost_ceiling_minor'],1000000000))
    require(isinstance(e['provider_ids'],list) and set(e['provider_ids'])<=set(MODELS) and raw['provider_id'] in e['provider_ids'])
    from .billing import premium_floor
    require(raw['price_credits']>=premium_floor(Decimal(p['cost_ceiling_minor'])/100))
    expiry=min(timestamp(p['rate_expires_at']),timestamp(e['expires_at']))
    if current:require(expiry>=time.time()+raw['deadline_seconds'],'STALE_RATE');secret(p['credential_file']);secret(raw['service_token_file'],32)
    return Profile(raw,hashlib.sha256(packed(raw)).hexdigest())

def profiles(*,strict=False,reconcile=False):
    if os.getenv('TULSHE_PROVIDER_ENABLED')!='1':return {}
    try:
        data=private_json(os.getenv('TULSHE_PROVIDER_PROFILES_FILE',str(config.DATA_ROOT/'provider-profiles.json')));require(isinstance(data,dict) and set(data)=={'schema_version','profiles'} and data['schema_version']=='1.0.0' and isinstance(data['profiles'],list) and len(data['profiles'])<=8)
        result={}
        for raw in data['profiles']:
            if isinstance(raw,dict) and raw.get('enabled')is False:continue
            profile=parse(raw,current=not reconcile)
            if reconcile:require(profile.execution().enabled and profile.execution().expires_at>time.time(),'EXECUTION_EXPIRED')
            require(profile.id not in result);result[profile.id]=profile
        return result
    except (ProviderError,OSError,ValueError,TypeError,KeyError):
        if strict:raise ProviderError('PROVIDER_DISABLED','The selected provider profile is unavailable.') from None
        return {}

def freeze(profile):
    base=root();base.mkdir(parents=True,exist_ok=True,mode=0o700);require(base.is_dir() and not base.is_symlink())
    folder=base/'profiles';folder.mkdir(exist_ok=True,mode=0o700);require(not folder.is_symlink());path=folder/(profile.digest+'.json');temporary=folder/('.publish-'+secrets.token_hex(16))
    descriptor=os.open(temporary,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(descriptor,'wb') as stream:stream.write(packed(profile.raw));stream.flush();os.fsync(stream.fileno())
        try:os.link(temporary,path,follow_symlinks=False)
        except FileExistsError:pass
        require(hashlib.sha256(packed(private_json(path))).hexdigest()==profile.digest)
        directory=os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(directory)
        finally:os.close(directory)
    finally:temporary.unlink(missing_ok=True)

def frozen(q):
    digest=q.get('provider_profile_digest');require(isinstance(digest,str) and re.fullmatch('[0-9a-f]{64}',digest));profile=parse(private_json(root()/'profiles'/(digest+'.json')),current=False);require(profile.digest==digest and profile.id==q.get('provider_profile_id'));return profile

def details(profile):
    p=profile.raw['policy'];return {'id':profile.provider,'name':'Runway' if profile.provider=='runway' else 'Google Vertex Lyria','region':p['region'],'policy_version':p['terms_version'],'retention_policy':p['retention_policy'],'retention':p['retention_policy'],'currency':'USD','max_spend_minor':p['cost_ceiling_minor']}

def capabilities(plan,retention_days):
    result=[]
    for p in profiles().values():
        video=p.provider=='runway';params={'seed':{'type':'integer','minimum':0,'maximum':4294967295 if video else 2147483647,'default':42,'title':'Seed'}}
        if video:params.update(duration_seconds={'type':'integer','minimum':2,'maximum':5,'default':5,'title':'Duration (seconds)'},aspect_ratio={'type':'string','enum':['16:9','9:16'],'default':'16:9','title':'Aspect ratio'})
        result.append({'id':p.id,'label':p.raw['label'],'name':p.raw['label'],'mode':'video' if video else 'song','model_id':p.raw['model_id'],'route':'live-provider-'+p.provider,'release_id':p.raw['release_id'],'price_credits':p.raw['price_credits'],'readiness':'dev_ready','available':plan!='free','unavailable_reason':None if plan!='free' else 'A paid plan is required.','unavailable_code':None if plan!='free' else 'entitlement_required','qualified':False,'auto_eligible':False,'environment_profile':'provider-staging','languages':['en'],'inputs':['text'],'outputs':['video' if video else 'audio'],'supports_reference_images':False,'external':True,'paid_only':True,'provider':p.provider,'provider_profile_id':p.id,'provider_profile_digest':p.digest,'provider_details':details(p),'parameters':params,'limits':{'max_input_tokens':2048,'max_prompt_utf16_units':1000,'max_duration_seconds':5 if video else 33,'max_provider_units_ms':5000 if video else 32800,'max_output_bytes':20*1024*1024 if video else 8*1024*1024,'max_execution_seconds':p.raw['deadline_seconds']},'retention_days':retention_days,'cancel_terms':'Cancellation targets the original supplier operation. Unknown acceptance or cancellation remains reconciling; no generation is resubmitted.','partial_terms':'Only a completely validated output is published. Supplier invoice truth remains separate from customer credit settlement.','data_handling_terms':p.raw['policy']['retention_policy'],'limitation':'Operator-approved protocol profile; live supplier execution, model quality and current pricing qualification remain separate. Lyria is instrumental-only and delivers a measured30–32.8second clip.' if not video else 'Text-to-video only, two-to-five seconds at the selected720p orientation. No hidden model or codec-fixture fallback.'})
    return result

def parameters(profile,body):
    inputs=body.get('input',{});values=body.get('parameters',{})
    require(isinstance(inputs,dict) and isinstance(values,dict),'UNSUPPORTED_INPUT')
    for key,value in inputs.items():
        if key=='prompt':continue
        require(key in {'asset_ids','lyrics','style','master_asset_id','master_offset_ms','reference_asset_id','performer_consent'} and value in (None,'',0,[]) and value is not True,'UNSUPPORTED_INPUT')
    if profile.provider=='runway':
        require(not set(values)-{'duration_seconds','aspect_ratio','seed'},'UNSUPPORTED_INPUT');aspect=values.get('aspect_ratio','16:9');require(aspect in {'16:9','9:16'},'UNSUPPORTED_INPUT')
        result={'duration_seconds':values.get('duration_seconds',5),'ratio':'1280:720' if aspect=='16:9' else '720:1280','seed':values.get('seed',42)}
    else:require(not set(values)-{'seed'},'UNSUPPORTED_INPUT');result={'seed':values.get('seed',42)}
    # Pure protocol preparation verifies all integer/text/quantity constraints.
    envelope={'input':{'prompt':inputs.get('prompt')},'parameters':result,'asset_refs':[],'max_units':result.get('duration_seconds',0)*1000 if profile.provider=='runway' and type(result.get('duration_seconds'))is int else 32800}
    (RunwayVideo() if profile.provider=='runway' else VertexLyria()).prepare(envelope,profile.policy());return result

def validate_quote(conn,workspace,body,cap):
    if not is_live(cap):return {}
    try:
        profile=profiles(strict=True).get(cap.get('provider_profile_id'));require(profile is not None and profile.digest==cap.get('provider_profile_digest') and ROUTES[cap['route']]==profile.provider and cap['model_id']==profile.raw['model_id'] and cap['release_id']==profile.raw['release_id'] and cap['price_credits']==profile.raw['price_credits'])
        require(workspace['plan']!='free','ENTITLEMENT_REQUIRED');parameters(profile,body)
        expected={'accepted':True,'provider':profile.provider,'region':profile.raw['policy']['region'],'policy_version':profile.raw['policy']['terms_version'],'retention_policy':profile.raw['policy']['retention_policy']}
        consent=body.get('consent');require(type(consent)is dict and not set(consent)-set(expected)-{'accepted_at'} and all(consent.get(k)==v for k,v in expected.items()) and consent.get('accepted')is True,'CONSENT_REQUIRED')
        if 'accepted_at' in consent:
            try:accepted=timestamp(consent['accepted_at'])
            except ProviderError:raise ProviderError('CONSENT_REQUIRED','A bounded UTC consent timestamp is required') from None
            require(isinstance(consent['accepted_at'],str) and len(consent['accepted_at'])<=64 and accepted<=time.time(),'CONSENT_REQUIRED')
        freeze(profile)
        return {'provider_profile_id':profile.id,'provider_profile_digest':profile.digest}
    except ProviderError as error:fail(422 if error.code in {'UNSUPPORTED_INPUT','INVALID_INPUT','CONSENT_REQUIRED','ENTITLEMENT_REQUIRED','UNIT_CAP'} else 503,error.code.lower(),'The selected provider profile or explicit transfer approval is unavailable.')

def validate_accepted(conn,workspace,q,cap):
    pins=validate_quote(conn,workspace,{'input':q['input'],'parameters':q['parameters'],'consent':q.get('consent')},cap)
    if any(q.get(k)!=v for k,v in pins.items()):fail(409,'release_withdrawn','The accepted provider profile changed. Request a fresh quote.')

class Runtime:
    def __init__(self,profile,*,transport=None,download_transport=None,resolver=None,reconciliation=None):
        from services.provider_gateway.live_mcp import create_live_server
        self.profile=profile;self.download_transport=download_transport;self.resolver=resolver;self.reconciliation_only=reconciliation is not None and reconciliation.digest!=profile.digest
        policy=profile.policy();execution=profile.execution()
        if self.reconciliation_only:
            require(same_supplier(profile,reconciliation),'PROVIDER_SCOPE_CHANGED');policy=replace(policy,credential=reconciliation.policy().credential);execution=reconciliation.execution()
        self.gateway=LiveProviderGateway(root()/'operations.sqlite',policies={profile.provider:policy},execution_profile=execution,transport=transport)
        self.mcp,_=create_live_server(self.gateway,service_token=secret(profile.raw['service_token_file'],32))
    def call(self,name,arguments):
        import asyncio
        require(name in TOOLS,'UNKNOWN_TOOL')
        if name=='generation.submit.v1':require(not self.reconciliation_only and os.getenv('TULSHE_PROVIDER_ENABLED')=='1','RECONCILIATION_ONLY')
        result=asyncio.run(self.mcp.call_tool(name,arguments))
        # FastMCP's internal conversion preserves structuredContent but releases
        # no arbitrary tool/URL/credential interface to the worker.
        if isinstance(result,tuple):result=result[1]
        if hasattr(result,'structuredContent'):result=result.structuredContent
        if isinstance(result,list):result=json.loads(result[0].text)
        if isinstance(result,dict) and 'structuredContent' in result:result=result['structuredContent']
        require(isinstance(result,dict),'MALFORMED_RESPONSE')
        if result.get('error') and 'state' not in result:raise ProviderError(result['error'].get('code','PROVIDER_FAILED'),'The private provider boundary rejected this operation.')
        return result

def same_supplier(original,current):
    return original.provider==current.provider and original.raw['model_id']==current.raw['model_id'] and all(original.raw['policy'][key]==current.raw['policy'][key] for key in ['account_id','region','project_id'])

def runtime_for(q):
    profile=frozen(q);current=profiles(reconcile=True).get(profile.id)
    return Runtime(profile,reconciliation=current if current is not None and same_supplier(profile,current) else None)

def purge(job_id,workspace_id,q):
    profile=frozen(q);current=profiles(reconcile=True).get(profile.id);policy=profile.policy();execution=profile.execution()
    if current is not None and same_supplier(profile,current):policy=replace(policy,credential=current.policy().credential);execution=current.execution()
    gateway=LiveProviderGateway(root()/'operations.sqlite',policies={profile.provider:policy},execution_profile=execution)
    try:return gateway.purge(job_id+'_provider',workspace_id).get('payload_purged')is True
    except ProviderError as error:
        if error.code=='NOT_FOUND':return True
        raise
