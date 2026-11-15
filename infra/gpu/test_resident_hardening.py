"""CPU/mocked-Docker tests; no model imports, resident changes or live database."""
import copy,json,threading
from pathlib import Path
import pytest
from infra.gpu import resident_hardening as hard

@pytest.fixture
def world(tmp_path,monkeypatch):
    root=tmp_path/'project';(root/'services/workers').mkdir(parents=True);(root/'services/workers/public.py').write_text('# public worker fixture\n');state=root/'.data/resident-hardening';monkeypatch.setattr(hard,'ROOT',root);monkeypatch.setattr(hard,'STATE',state);models=tmp_path/'public-models';model=models/('a'*40);model.mkdir(parents=True);monkeypatch.setattr(hard,'MODEL_ROOT',models)
    for key in ['text-runtime.token','research-runtime.token','media-runtime.token']:
        path=root/'.data'/key;path.parent.mkdir(exist_ok=True);path.write_text('synthetic-private-cell-key-'*3);path.chmod(0o600)
    flags=['--model','/models','--served-model-name','public-model','--max-model-len','10000','--no-enable-prefix-caching']
    row={'Id':'a'*64,'Image':'sha256:'+'b'*64,'Name':'/tulshe-text-gpu0','Config':{'Entrypoint':['/usr/bin/python3'],'Cmd':['-c','import runpy; flags='+repr(flags)],'Env':['TULSHE_TEXT_SERVICE_TOKEN='+('synthetic-private-cell-key-'*3),'DATABASE_URL=must-never-copy-app-secret']},'HostConfig':{'DeviceRequests':[{'DeviceIDs':['0']}],'PortBindings':{'8000/tcp':[{'HostIp':'127.0.0.1','HostPort':'18000'}]}},'Mounts':[{'Source':str(model),'Destination':'/models','RW':False},{'Source':str(root),'Destination':'/workspace','RW':False}],'State':{'Running':True},'NetworkSettings':{'Networks':{}}}
    return root,state,row

def test_plan_removes_root_mount_and_inline_credentials_preserving_fixed_flags(world):
    root,state,row=world;plan=hard.make_plan([row])[0];encoded=json.dumps(plan)
    assert 'must-never-copy-app-secret' not in encoded and 'synthetic-private-cell-key-' not in encoded
    assert all(mount['destination']!='/workspace' and Path(mount['source'])!=root for mount in plan['mounts'])
    assert plan['flags'][-1]=='--no-enable-prefix-caching' and plan['memory_gib']==64 and plan['pids_limit']==2048
    args=hard.launch_args(plan,'sha256:'+'c'*64);assert '--read-only' in args and args[args.index('--dns')+1]=='127.0.0.1' and '--api-key' not in args
    assert not any('DATABASE_URL=' in value or 'TULSHE_TEXT_SERVICE_TOKEN=' in value for value in args)
    assert args[args.index('--entrypoint')+1]=='/usr/bin/python3'

def test_unreviewed_device_origin_and_app_root_model_scope_fail_closed(world):
    root,state,row=world
    for edit in ['gpu','origin','scope']:
        changed=copy.deepcopy(row)
        if edit=='gpu':changed['HostConfig']['DeviceRequests'][0]['DeviceIDs']=['3']
        elif edit=='origin':changed['HostConfig']['PortBindings']['8000/tcp'][0]['HostIp']='0.0.0.0'
        else:changed['Mounts'][0]['Source']=str(root)
        with pytest.raises(hard.HardeningError):hard.make_plan([changed])

def test_mount_order_is_canonical_but_all_mount_fields_remain_attested(world):
    root,state,row=world;before=copy.deepcopy(row);other=copy.deepcopy(row);other['Mounts'].reverse()
    first=hard.make_plan([row])[0];second=hard.make_plan([other])[0]
    assert first['fingerprint_version']==2 and first==second
    assert hard.plan_fingerprint(first,other)==first['old_fingerprint']
    assert hard.fingerprint(row)!=hard.fingerprint(other),'Legacy v1 hashes retain their exact historical algorithm'
    assert hard.plan_fingerprint({'old_fingerprint':'unused'},row)==hard.fingerprint(row)
    assert row==before,'Canonicalization must not change the captured original snapshot'
    for key,value in [('Source',str(root/'different')),('Destination','/different'),('RW',True)]:
        changed=copy.deepcopy(other);changed['Mounts'][1][key]=value
        assert hard.plan_fingerprint(first,changed)!=first['old_fingerprint']
    for version in [True,0,3,'2']:
        with pytest.raises(hard.HardeningError):hard.plan_fingerprint({'fingerprint_version':version},row)

def test_applied_legacy_plan_keeps_exact_label_and_receipt_for_idempotent_health(world,monkeypatch):
    root,state,row=world;plan=hard.make_plan([row])[0];plan.pop('fingerprint_version');plan['old_fingerprint']=hard.fingerprint(row);plan['plan_id']=hard.digest({key:value for key,value in plan.items() if key!='plan_id'})
    original=copy.deepcopy(plan);image='sha256:'+'c'*64;running=copy.deepcopy(row);running['Image']=image;running['Config']['Labels']={hard.LABEL:plan['cell'],'com.tulshe.resident-plan':plan['plan_id']};calls=[]
    monkeypatch.setattr(hard,'idle',lambda _:True);monkeypatch.setattr(hard,'private_json',lambda _:{'plan_id':plan['plan_id'],'runtime_image_digest':image});monkeypatch.setattr(hard,'inspect',lambda _:running)
    monkeypatch.setattr(hard,'ensure_proxy',lambda *a:calls.append('proxy'));monkeypatch.setattr(hard,'ready',lambda *a:calls.append('ready'));monkeypatch.setattr(hard,'update_pins',lambda *a:calls.append('pins'));monkeypatch.setattr(hard,'docker',lambda *a,**k:pytest.fail('Idempotent legacy plan must not replace its resident'))
    assert hard._apply(plan,maintenance_confirmed=True)['already_running'] is True
    assert plan==original and calls==['proxy','ready','pins']

def test_changed_source_or_token_blocks_build_before_docker(world,monkeypatch):
    root,state,row=world;plan=hard.make_plan([row])[0];calls=[];monkeypatch.setattr(hard,'docker',lambda *a,**k:calls.append(a))
    (root/'services/workers/public.py').write_text('# changed after review\n')
    with pytest.raises(hard.HardeningError,match='reviewed deployment boundary'):hard.stage(plan)
    assert not calls

def test_cpu_build_is_source_only_and_refuses_extra_private_context_file(world,monkeypatch):
    root,state,row=world;plan=hard.make_plan([row])[0];calls=[];image='sha256:'+'c'*64
    def docker(args,**kwargs):
        calls.append(args)
        if args[:2]==['image','inspect']:
            if '--format' in args:return image+'\n'
            return json.dumps([{'Config':{'Env':['PATH=/usr/bin']}}])
        if args[:2]==['run','--rm']:return '{"private_app_paths_present":[]}'
        return ''
    monkeypatch.setattr(hard,'docker',docker);receipt=hard.stage(plan)
    assert receipt['cpu_only_filesystem_audit'] and receipt['gpu_calls']==0
    run=next(args for args in calls if args[:2]==['run','--rm']);assert '--gpus' not in run and 'NVIDIA_VISIBLE_DEVICES=void' in run and '--read-only' in run
    assert not any(args[0] in {'stop','start','rename','rm'} for args in calls)
    newer=copy.deepcopy(plan);newer['observed_idle_pids']=42;newer['plan_id']=hard.digest({key:value for key,value in newer.items() if key!='plan_id'})
    hard.stage(newer)
    assert hard.private_json(state/plan['cell']/'build-history'/(plan['plan_id']+'.json'))==receipt
    assert hard.private_json(state/plan['cell']/'build.json')['plan_id']==newer['plan_id']
    context=next((state/plan['cell']).glob('source-*'));(context/'services/.env').write_text('synthetic-secret=do-not-copy')
    before=len(calls)
    with pytest.raises(hard.HardeningError):hard.stage(plan)
    assert len(calls)==before

def test_per_pool_maintenance_flock_excludes_another_operator(world):
    root,state,row=world;plan=hard.make_plan([row])[0];outcome=[]
    def second():
        try:
            with hard.maintenance(plan):outcome.append('entered')
        except hard.HardeningError as error:outcome.append(error.code)
    with hard.maintenance(plan):thread=threading.Thread(target=second);thread.start();thread.join(1)
    assert outcome==['MAINTENANCE_ALREADY_RUNNING']
    with hard.maintenance(plan):pass

def test_poison_and_live_unfenced_peer_refuse_before_any_docker_mutation(world,monkeypatch):
    root,state,row=world;plan=hard.make_plan([row])[0];monkeypatch.setattr(hard,'idle',lambda _:True);calls=[];monkeypatch.setattr(hard,'docker',lambda *a,**k:calls.append(a))
    path=hard.host_lock(plan);path.parent.mkdir(parents=True);Path(str(path)+'.poison').symlink_to(root/'absent')
    with pytest.raises(hard.HardeningError) as caught:hard.apply(plan,maintenance_confirmed=True)
    assert caught.value.code=='GPU_DEVICE_FENCED' and not calls

def test_idempotent_pin_update_preserves_first_exact_configuration_backup(world):
    root,state,row=world;path=root/'.data/text-runtime.json';original={'image_digest':'sha256:'+'b'*64,'base_url':'http://127.0.0.1:18000','cache_mode':'disabled'};path.write_text(json.dumps(original));plan=hard.make_plan([row])[0];image='sha256:'+'c'*64
    first=hard.update_pins(plan,image);assert first is not None
    assert hard.update_pins(plan,image)is None
    assert hard.private_json(state/plan['cell']/'config.before.json')==original
    assert json.loads(path.read_text())=={**original,'image_digest':image}

def test_missing_explicit_run_performs_no_snapshot_or_secret_read(monkeypatch,tmp_path):
    monkeypatch.setattr(hard,'private_json',lambda _:pytest.fail('pre-gate private snapshot read'))
    with pytest.raises(hard.HardeningError) as error:hard.main(['build','--plans',str(tmp_path/'missing'),'--cell','tulshe-text-gpu0'])
    assert error.value.code=='EXPLICIT_RUN_REQUIRED'
