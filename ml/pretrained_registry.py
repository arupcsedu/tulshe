"""Signed local-only pretrained adapters, sticky canaries and immutable job pins."""
import base64,contextlib,fcntl,json,os,re,shutil,subprocess,uuid,math
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from .pipeline import TrainingError,check_dataset,digest,file_digest,packed,write_json
from .pretrained import MODEL,REVISION,BASE_DIGEST
from .serving_http import PUBLIC_SOURCES,source_hashes

class Registry:
    def __init__(self,root):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True);path=self.root/'.signing-key.pem'
        if not path.exists():
            value=Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
            temporary=path.with_name(path.name+'.'+os.urandom(8).hex());fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as output:output.write(value)
            try:os.link(temporary,path)
            except FileExistsError:pass
            finally:temporary.unlink(missing_ok=True)
        self.key=serialization.load_pem_private_key(path.read_bytes(),None)
    @contextlib.contextmanager
    def locked(self):
        with (self.root/'.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            try:yield
            finally:fcntl.flock(lock,fcntl.LOCK_UN)
    def state(self):
        path=self.root/'routing.json'
        return json.loads(path.read_text()) if path.exists() else {'current':None,'previous':None,'canary':None,'percentage':0,'paused':False,'retired':[],'warm':{}}
    def path(self,ident):
        if not re.fullmatch(r'pretrained-release-[0-9a-f]{16}',ident or ''):raise TrainingError('INVALID_RELEASE','Choose an immutable registered pretrained release')
        return self.root/'releases'/ident
    def read(self,ident,*,allow_retired=False):
        path=self.path(ident);signed=json.loads((path/'manifest.json').read_text());manifest=signed['manifest']
        try:self.key.public_key().verify(base64.b64decode(signed['signature'],validate=True),packed(manifest))
        except Exception:raise TrainingError('BAD_SIGNATURE','Pretrained release signature verification failed') from None
        if manifest['release_id']!=ident or manifest['base_checkpoint_digest']!=BASE_DIGEST or manifest['model_id']!=MODEL:raise TrainingError('BASE_INCOMPATIBLE','Registered release pins changed')
        if file_digest(path/'adapter.safetensors')!=manifest['adapter_sha256']:raise TrainingError('CORRUPT_ARTIFACT','Registered adapter bytes changed')
        if manifest.get('runtime_code_digest'):
            try:actual=digest(source_hashes(path/'code/ml',closed=True))
            except (OSError,ValueError):raise TrainingError('CORRUPT_ARTIFACT','Signed serving-code snapshot is unavailable') from None
            if actual!=manifest['runtime_code_digest']:raise TrainingError('CORRUPT_ARTIFACT','Signed serving-code snapshot changed')
        if not allow_retired and ident in self.state()['retired']:raise TrainingError('RELEASE_RETIRED','This adapter was withdrawn and cannot serve new or in-flight work')
        return manifest
    def register(self,experiment):
        experiment=Path(experiment);checkpoint=json.loads((experiment/'checkpoint.json').read_text());metrics=json.loads((experiment/'metrics.json').read_text());data=checkpoint['dataset_manifest'];check_dataset(data)
        if checkpoint.get('checkpoint_digest')!=digest({k:v for k,v in checkpoint.items() if k!='checkpoint_digest'}) or file_digest(experiment/checkpoint['tensor_file'])!=checkpoint['tensor_sha256']:raise TrainingError('CORRUPT_ARTIFACT','Training checkpoint integrity failed')
        config=checkpoint['config']
        if config['model_id']!=MODEL or config['upstream_revision']!=REVISION or config['base_checkpoint_digest']!=BASE_DIGEST or config['dataset_digest']!=digest(data) or metrics['checkpoint_digest']!=checkpoint['checkpoint_digest']:raise TrainingError('BASE_INCOMPATIBLE','Experiment, base and dataset pins differ')
        adapter_sha=file_digest(experiment/'adapter.safetensors')
        if metrics['adapter_sha256']!=adapter_sha or type(config['rank']) is not int or not 1<=config['rank']<=8:raise TrainingError('ADAPTER_LIMIT','Adapter hash or rank is invalid')
        if any(not isinstance(name,str) or not re.fullmatch(r'model\.layers\.[0-9]+\.self_attn\.(q_proj|v_proj)',name) for name in config['targets']):raise TrainingError('ADAPTER_LIMIT','Only reviewed attention projections can import adapters')
        if not 8<=config['max_sequence_tokens']<=256 or len(data['train'])+len(data['evaluation'])>128 or any(len(value.encode())>4096 for value in data['train']+data['evaluation']):raise TrainingError('TRAINING_BUDGET','Evaluation input exceeds its approved bound')
        if metrics['total_steps']<1 or metrics['state']!='completed':raise TrainingError('EVALUATION_REGRESSION','Local held-out evaluation and completion gates must pass')
        evaluated=self.evaluate(experiment)
        if evaluated['adapter_sha256']!=adapter_sha or evaluated['checkpoint_digest']!=checkpoint['checkpoint_digest'] or evaluated['dataset_digest']!=digest(data):raise TrainingError('EVALUATION_MISMATCH','Independent evaluation does not bind the candidate artifacts')
        if not math.isclose(metrics['after']['loss'],evaluated['after']['loss'],rel_tol=1e-6,abs_tol=1e-6):raise TrainingError('EVALUATION_MISMATCH','Claimed loss differs from recomputed held-out evaluation')
        if not 0<evaluated['after']['loss']<=evaluated['before']['loss']:raise TrainingError('EVALUATION_REGRESSION','Recomputed held-out evaluation regressed against the frozen pretrained base')
        runtime_code_digest=digest(source_hashes(Path(__file__).parent))
        ident='pretrained-release-'+digest({'adapter':adapter_sha,'config':config,'runtime_code_digest':runtime_code_digest,'evaluation_profile':'independent-base-adapter-v2'})[:16];path=self.path(ident)
        manifest={'schema_version':'1.0.0','release_id':ident,'model_id':MODEL,'upstream_revision':REVISION,'base_checkpoint_digest':BASE_DIGEST,'adapter_sha256':adapter_sha,'checkpoint_digest':checkpoint['checkpoint_digest'],'dataset_digest':digest(data),'dataset_id':data['dataset_id'],'workspace_namespace':'public-synthetic','rank':config['rank'],'targets':config['targets'],'tokenizer_digest':BASE_DIGEST,'template_digest':digest('plain-causal-eos-v1'),'license':'Apache-2.0','dataset_license':data['license'],'runtime_image_digest':'sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833','runtime':'torch2.10.0+transformers5.5.0','cell':'isolated-cpu-pretrained','quality_qualified':False,'production_eligible':False,'evaluation':{'before':evaluated['before'],'after':evaluated['after'],'samples':evaluated['after']['sequences'],'independently_recomputed':True}}
        manifest['runtime_code_digest']=runtime_code_digest
        with self.locked():
            if not path.exists():
                path.parent.mkdir(parents=True,exist_ok=True)
                temporary=self.root/('candidate-'+os.urandom(8).hex());temporary.mkdir()
                shutil.copyfile(experiment/'adapter.safetensors',temporary/'adapter.safetensors')
                code=temporary/'code'/'ml';code.mkdir(parents=True)
                for name in PUBLIC_SOURCES:shutil.copyfile(Path(__file__).with_name(name),code/name)
                if digest(source_hashes(code,closed=True))!=runtime_code_digest:raise TrainingError('CORRUPT_ARTIFACT','Serving code changed during immutable candidate registration')
                write_json(temporary/'manifest.json',{'manifest':manifest,'signature':base64.b64encode(self.key.sign(packed(manifest))).decode(),'algorithm':'Ed25519'})
                os.replace(temporary,path)
        return manifest
    def evaluate(self,experiment):
        base=Path(os.getenv('TULSHE_TRAINING_BASE_PATH','/raid/arup/.cache/tulshe-models/SmolLM2-135M')).resolve();experiment=Path(experiment).resolve();code=Path(__file__).resolve().parent
        name='tulshe-adapter-evaluation-'+uuid.uuid4().hex
        cmd=['docker','run','--rm','--name',name,'--network','none','--cpus','4','--memory','8g','--pids-limit','256','--read-only','--tmpfs','/tmp:rw,size=1g','--user',f'{os.getuid()}:{os.getgid()}']
        for key,value in {'USER':'tulshe-evaluator','LOGNAME':'tulshe-evaluator','HOME':'/tmp/home','HF_HOME':'/tmp/hf','TORCH_HOME':'/tmp/torch','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','NVIDIA_VISIBLE_DEVICES':'void','PYTHONPATH':'/workspace'}.items():cmd+=['-e',key+'='+value]
        for source,target in [(base,'/model'),(experiment,'/candidate'),(code,'/workspace/ml')]:cmd+=['-v',str(source)+':'+target+':ro']
        cmd+=['-w','/workspace','--entrypoint','/usr/bin/python3','vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833','-m','ml.evaluate_pretrained','--base','/model','--experiment','/candidate']
        try:
            result=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
            rows=[line.removeprefix('TULSHE_EVALUATION=') for line in result.stdout.splitlines() if line.startswith('TULSHE_EVALUATION=')]
            if result.returncode or len(rows)!=1:raise TrainingError('EVALUATION_UNAVAILABLE','Isolated independent evaluation did not complete')
            return json.loads(rows[0])
        except subprocess.TimeoutExpired:raise TrainingError('EVALUATION_UNAVAILABLE','Independent evaluation exceeded its bounded deadline') from None
        finally:subprocess.run(['docker','rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def warm(self,ident,port):
        self.read(ident)
        if isinstance(port,bool) or not isinstance(port,int) or not 18200<=port<=18209:raise TrainingError('CELL_POLICY','Only assigned private local CPU cell ports are allowed')
        import httpx
        secret=(self.root/'.service-token').read_text().strip()
        with httpx.Client(timeout=2,trust_env=False,follow_redirects=False) as client:response=client.get(f'http://127.0.0.1:{port}/healthz',headers={'Authorization':'Bearer '+secret})
        health=response.json();manifest=self.read(ident)
        if response.status_code!=200 or health.get('release_id')!=ident or health.get('adapter_sha256')!=manifest['adapter_sha256'] or health.get('checkpoint_digest')!=manifest['checkpoint_digest'] or health.get('model_id')!=MODEL or health.get('runtime_code_digest')!=manifest.get('runtime_code_digest') or health.get('ready') is not True:raise TrainingError('COLD_CANDIDATE','The exact candidate cell is not warm and healthy')
        with self.locked():state=self.state();state['warm'][ident]=port;write_json(self.root/'routing.json',state)
    def rollout(self,ident,percentage=100):
        if percentage not in {1,5,25,50,100}:raise TrainingError('CANARY_POLICY','Use approved sticky cohort percentages')
        with self.locked():
            state=self.state()
            self.read(ident)
            if ident not in state['warm'] or state['paused']:raise TrainingError('COLD_CANDIDATE','Unhealthy or paused candidates cannot receive traffic')
            if percentage==100:
                if state['current']==ident:
                    if not state['canary']:return state
                    state.update(canary=None,percentage=0,last_action='canary_rollback',rolled_back_from=state['canary'])
                    write_json(self.root/'routing.json',state)
                    return state
                state.update(previous=state['current'],current=ident,canary=None,percentage=0,last_action='promote')
            else:
                if not state['current']:raise TrainingError('ROLLBACK_REQUIRED','A warm baseline is required before a canary')
                state.update(canary=ident,percentage=percentage)
            write_json(self.root/'routing.json',state)
        return state
    def resolve(self,workspace):
        state=self.state()
        if state['paused']:return None
        ident=state['current']
        if not state['paused'] and state['canary'] and int(digest(workspace)[:8],16)%100<state['percentage']:ident=state['canary']
        return self.read(ident) if ident else None
    def rollback(self):
        with self.locked():
            state=self.state()
            if state['canary']:
                old=state['canary'];self.read(state['current'])
                state.update(canary=None,percentage=0,last_action='canary_rollback',rolled_back_from=old)
                write_json(self.root/'routing.json',state);return state
            if state.get('last_action') in {'rollback','canary_rollback'}:return state
            if not state['previous']:raise TrainingError('ROLLBACK_REQUIRED','No previous warm safe release is registered')
            self.read(state['previous']);old=state['current'];target=state['previous']
            state.update(current=target,previous=target,canary=None,percentage=0,last_action='rollback',rolled_back_from=old)
            write_json(self.root/'routing.json',state);return state
    def pause(self,paused=True):
        with self.locked():state=self.state();state['paused']=bool(paused);write_json(self.root/'routing.json',state)
    def retire_dataset(self,dataset_digest):
        retired=[]
        for path in (self.root/'releases').glob('pretrained-release-*'):
            try:manifest=self.read(path.name)
            except TrainingError:continue
            if manifest['dataset_digest']==dataset_digest:retired.append(path.name)
        with self.locked():state=self.state();state['retired']=sorted(set(state['retired']+retired));write_json(self.root/'routing.json',state)
        return retired

def configured():
    return Registry(os.getenv('TULSHE_TRAINED_REGISTRY',str(Path(__file__).resolve().parents[1]/'.data/pretrained-registry')))

def capabilities(retention_days,workspace_id=None):
    if os.getenv('TULSHE_TRAINED_ENABLED')!='1':return []
    try:
        registry=configured();state=registry.state();manifest=registry.read(state['current']) if state['paused'] and state['current'] else registry.resolve(workspace_id or 'public-preview')
        if not manifest:return []
        port=registry.state()['warm'].get(manifest['release_id'])
        import httpx
        with httpx.Client(timeout=.35,trust_env=False,follow_redirects=False) as client:r=client.get(f'http://127.0.0.1:{port}/healthz',headers={'Authorization':'Bearer '+(registry.root/'.service-token').read_text().strip()})
        ready=not state['paused'] and r.status_code==200 and r.json().get('release_id')==manifest['release_id'] and r.json().get('ready') is True
    except Exception:return []
    return [{'id':'text-trained-smollm','name':'SmolLM2 LoRA · local training proof','label':'SmolLM2 LoRA · local training proof','mode':'text','model_id':MODEL,'route':'trained-smollm-cpu','release_id':manifest['release_id'],'price_credits':20,'readiness':'dev_ready' if ready else 'blocked','qualified':False,'available':ready,'unavailable_reason':None if ready else 'The exact signed adapter cell is unavailable.','environment_profile':'cpu-pretrained-staging','languages':['en'],'inputs':['text'],'outputs':['text'],'limits':{'max_input_tokens':1024,'max_output_tokens':128},'parameters':{'max_output_tokens':{'type':'integer','minimum':1,'maximum':128,'default':64,'title':'Maximum output tokens'}},'external':False,'paid_only':False,'provider':None,'provider_details':{},'retention_days':retention_days,'checkpoint_digest':manifest['checkpoint_digest'],'runtime_image_digest':manifest['runtime_image_digest'],'license':'Apache-2.0','price_scope':'Provisional local engineering credits; quality and production price unqualified.','partial_terms':'Explicit stop saves available text and releases the hold when authoritative terminal usage is unavailable.'}]
