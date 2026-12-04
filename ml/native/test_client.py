"""Durable client/cipher/pin tests; every HTTP operation uses MockTransport."""
from copy import deepcopy
import base64,hashlib,json
from pathlib import Path
from types import SimpleNamespace
import httpx,pytest
from . import client as c,protocol,profiles

PROFILE='qwen35-9b-lora';SOURCE='a'*64;IMAGE='sha256:'+'b'*64

class Registry:
    def __init__(self):self.calls=[]
    def authorize(self,*args,**kwargs):
        self.calls.append((args,kwargs));return {'manifest':{'workspace_id':args[0]},'signature':'synthetic-authority'}

@pytest.fixture
def world(tmp_path,monkeypatch):
    root=tmp_path/'project';folder=root/'.data/native-training/profiles'/PROFILE;folder.mkdir(parents=True)
    record={'schema_version':'1.0.0','profile_id':PROFILE,'runtime_image_digest':IMAGE,'executor_digest':SOURCE,
        'container_id':'c'*64,'container_name':'tulshe-native-qwen-adapter-gpu0','base_path':'/immutable/pinned-qwen','enabled':False,'qualified':False}
    record['stage_digest']=profiles.digest(record)
    stage=folder/'stage.json';stage.write_text(json.dumps(record));stage.chmod(0o600)
    token=folder/'service.token';token.write_text('d'*64);token.chmod(0o600)
    layout=root/'infra/gpu/two-a100.json';layout.parent.mkdir(parents=True);layout.write_text('{"unit":"layout"}\n')
    control=root/'.data/two-a100/applied.json';control.parent.mkdir(parents=True)
    deployment={'profile':'two-a100','cells':{'native-qwen-adapter':{'id':record['container_id'],'image':IMAGE}},'layout_sha256':profiles.file_sha(layout)}
    control.write_text(json.dumps(deployment));control.chmod(0o600)
    monkeypatch.setattr(c,'ROOT',root);monkeypatch.setattr(c,'source_digest',lambda _:SOURCE);monkeypatch.setenv('TULSHE_NATIVE_TRAINING_ENABLED','1')
    monkeypatch.setattr(c.time,'sleep',lambda *_:pytest.fail('Unexpected client polling sleep'))
    registry=Registry();requests=[];states={};behavior={'post':'complete','mutation':None,'terminal':'completed','purge':{'purged':True,'pending':False}}
    def terminal(body):
        packet={'operation':body['operation'],'result':{'state':behavior['terminal'],'total_steps':2},'bundle':{}}
        cipher=protocol.encrypt_result(packet,base64.b64decode(body['response_key']),body['workspace_id'],body['request_id'],PROFILE)
        metadata={key:body[key]for key in('workspace_id','profile_id','operation','runtime_image_digest','executor_digest')}
        metadata['encrypted_blob_sha256']=hashlib.sha256(base64.b64decode(cipher)).hexdigest()
        state={'request_id':body['request_id'],'state':behavior['terminal'],'metadata':metadata,'encrypted_result_base64':cipher}
        if behavior['mutation']:behavior['mutation'](state)
        return state
    def handler(request):
        assert request.url.host=='127.0.0.1'and request.url.port==18130
        assert request.headers['Authorization']=='Bearer '+'d'*64
        requests.append(request);workspace=request.headers['X-Workspace-ID'];key=(workspace,request.url.path.rsplit('/',1)[-1])
        if request.method=='POST'and request.url.path=='/v1/native/operations':
            body=json.loads(request.content);assert body['workspace_id']==workspace
            key=(workspace,body['request_id']);states[key]=terminal(body)
            if behavior['post']=='lost':raise httpx.ReadTimeout('Synthetic lost acknowledgment',request=request)
            if behavior['post']=='absent':states.pop(key);raise httpx.ConnectError('Synthetic request never delivered',request=request)
            return httpx.Response(202,json=states[key])
        if request.method=='GET':return httpx.Response(200,json=states[key])if key in states else httpx.Response(404,json={'error':{'code':'NATIVE_REQUEST_UNKNOWN'}})
        if request.method=='DELETE':
            if behavior.get('purge_offline'):raise httpx.ConnectError('Synthetic cold cell',request=request)
            return httpx.Response(200,json=behavior['purge'])
        if request.method=='POST'and request.url.path.endswith('/cancel'):return httpx.Response(200,json={'cancelled':True,'pending':False})
        return httpx.Response(422,json={'error':{'code':'POLICY_DENIED'}})
    payload={'dataset':{'dataset':{'dataset_id':'dataset-original','text':'Private in-memory original fixture marker'}},'steps':2,'seed':42}
    def make():return c.Client(PROFILE,data_root=tmp_path/'store',transport=httpx.MockTransport(handler))
    return SimpleNamespace(root=root,folder=folder,stage=stage,record=record,control=control,layout=layout,registry=registry,requests=requests,
        states=states,behavior=behavior,payload=payload,make=make)


def test_successful_operation_encrypts_intent_and_never_reposts_after_client_restart(world):
    with world.make()as client:
        result=client.operation('workspace-a','request-a','train',world.payload,world.registry)
        assert result['result']['total_steps']==2
        path=client.path('workspace-a','request-a');raw=path.read_bytes();saved=client.read(path)
        assert world.payload['dataset']['dataset']['text'].encode()not in raw and saved['body']['response_key'].encode()not in raw
        assert saved['body']['payload']==world.payload and saved['sent']is True and path.stat().st_mode&0o777==0o600
    with world.make()as client:assert client.operation('workspace-a','request-a','train',world.payload,world.registry)==result
    assert[request.method for request in world.requests]==['POST','GET']and len(world.registry.calls)==1
    assert world.registry.calls[0][1]['dataset_id']=='dataset-original'

def test_purge_erases_local_response_key_and_corpus_but_preserves_no_replay_tombstone(world):
    with world.make()as client:
        client.operation('workspace-a','request-a','train',world.payload,world.registry)
        path=client.path('workspace-a','request-a');body=client.read(path)['body'];assert path.exists()
        assert client.purge('workspace-a','request-a')is True
        assert not path.exists();raw=path.with_suffix('.retired.json').read_bytes()
        assert b'Private in-memory'not in raw and body['response_key'].encode()not in raw
    posts=sum(request.method=='POST'for request in world.requests)
    with world.make()as client,pytest.raises(c.NativeError,match='rejected')as error:
        client.operation('workspace-a','request-a','train',world.payload,world.registry)
    assert error.value.code=='ATTEMPT_RETIRED'and sum(request.method=='POST'for request in world.requests)==posts

def test_expired_authority_erases_local_key_and_corpus_when_stage_is_unavailable(world,monkeypatch):
    from services.api import config
    with world.make()as client:
        client.operation('workspace-a','request-a','train',world.payload,world.registry)
        path=client.path('workspace-a','request-a');value=client.read(path)
        value['body']['authorization']['manifest']['expires_at']='2000-01-01T00:00:00+00:00';client.write(path,value)
        monkeypatch.setattr(config,'DATA_ROOT',client.root.parent)
    def unavailable(*_args,**_kwargs):raise c.NativeError('NATIVE_EXECUTOR_UNAVAILABLE')
    monkeypatch.setattr(c,'Client',unavailable)
    assert c.cleanup_requests()==1 and not path.exists()
    assert json.loads(path.with_suffix('.retired.json').read_bytes())['retired']is True
    assert c.cleanup_requests()==0

def test_cancelled_without_checkpoint_is_confirmed_terminal_without_returning_payload(world):
    world.behavior['terminal']='cancelled'
    world.behavior['mutation']=lambda state:state.update(encrypted_result_base64=None)
    with world.make()as client,pytest.raises(c.NativeError)as error:
        client.operation('workspace-a','request-a','train',world.payload,world.registry)
    assert error.value.code=='NATIVE_OPERATION_CANCELLED'and error.value.native_terminal is True

@pytest.mark.parametrize('code',['CHILD_CUDA_DRAIN_UNCONFIRMED','CHILD_FORCED','CHILD_IDENTITY_CHANGED','GPU_CUSTODY_CHANGED','GPU_SYNCHRONIZATION_FAILED','GPU_DEVICE_FENCED','WORKER_RESTART_OR_OPERATION_FAILED',None,'invalid code'])
def test_failed_attempt_without_custody_confirmation_never_authorizes_restore_or_reposts(world,code):
    world.behavior['terminal']='failed'
    world.behavior['mutation']=lambda state:state.update(error_code=code,encrypted_result_base64=None)
    for _ in range(2):
        with world.make()as client,pytest.raises(c.NativeError)as error:
            client.operation('workspace-a','request-a','train',world.payload,world.registry)
        assert error.value.native_terminal is False
        assert error.value.code==(code if isinstance(code,str)and code!='invalid code'else'NATIVE_OPERATION_FAILED')
    assert[request.method for request in world.requests]==['POST','GET']

def test_known_failed_operation_retains_confirmed_terminal_signal(world):
    world.behavior['terminal']='failed'
    world.behavior['mutation']=lambda state:state.update(error_code='NATIVE_OPERATION_FAILED',encrypted_result_base64=None)
    with world.make()as client,pytest.raises(c.NativeError)as error:
        client.operation('workspace-a','request-a','train',world.payload,world.registry)
    assert error.value.code=='NATIVE_OPERATION_FAILED'and error.value.native_terminal is True

@pytest.mark.parametrize('state',['completed','failed','cancelled','purged','processing','queued'])
def test_cold_cell_purge_erases_only_terminal_scoped_ciphertexts_without_starting_gpu(world,state):
    import sqlite3
    folder=world.folder/'runtime/attempts';folder.mkdir(parents=True,mode=0o700);path=folder/'attempts.sqlite'
    conn=sqlite3.connect(path)
    conn.execute('CREATE TABLE attempts(workspace TEXT,id TEXT,profile TEXT,operation TEXT,body_hash TEXT,state TEXT,metadata TEXT,ciphertext TEXT,purged INTEGER,cancelled INTEGER,PRIMARY KEY(workspace,id))')
    for workspace in('workspace-a','workspace-b'):
        metadata={'workspace_id':workspace,'request_id':'request-a','profile_id':PROFILE}
        conn.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)',(workspace,'request-a',PROFILE,'infer','e'*64,state,json.dumps(metadata),'encrypted-original-'+workspace,0,0))
    conn.commit();conn.close();path.chmod(0o600);world.behavior['purge_offline']=True
    with world.make()as client:
        client.operation('workspace-a','request-a','train',world.payload,world.registry)
        intent=client.path('workspace-a','request-a')
        if state in{'processing','queued'}:
            with pytest.raises(c.NativeError)as error:client.purge('workspace-a','request-a')
            assert error.value.code=='PURGE_PENDING'and intent.exists()
        else:assert client.purge('workspace-a','request-a')is True and not intent.exists()
    conn=sqlite3.connect(path)
    a=conn.execute('SELECT state,ciphertext,purged FROM attempts WHERE workspace=?',('workspace-a',)).fetchone()
    b=conn.execute('SELECT ciphertext,purged FROM attempts WHERE workspace=?',('workspace-b',)).fetchone();conn.close()
    assert b==('encrypted-original-workspace-b',0)
    assert a==((state,'encrypted-original-workspace-a',0)if state in{'processing','queued'}else('purged',None,1))
    assert [request.method for request in world.requests]==['POST','DELETE']
    if state not in{'processing','queued'}:assert b'encrypted-original-workspace-a'not in path.read_bytes()


def test_lost_post_ack_reconciles_get_once_without_repeat_generation(world):
    world.behavior['post']='lost'
    with world.make()as client:assert client.operation('workspace-a','request-a','train',world.payload,world.registry)['operation']=='train'
    assert[request.method for request in world.requests]==['POST','GET']


def test_request_absent_after_ambiguous_post_stays_unknown_and_never_replays(world):
    world.behavior['post']='absent'
    for _ in range(2):
        with world.make()as client:
            with pytest.raises(profiles.NativeError,match='bounded')as caught:client.operation('workspace-a','request-a','train',world.payload,world.registry)
            assert caught.value.code=='NATIVE_REQUEST_UNKNOWN'
    assert[request.method for request in world.requests]==['POST','GET','GET']


def test_changed_payload_same_id_denied_before_network_and_namespace_is_distinct(world):
    with world.make()as client:
        client.operation('workspace-a','request-a','train',world.payload,world.registry)
        with pytest.raises(profiles.NativeError)as caught:client.operation('workspace-a','request-a','train',{**world.payload,'steps':4},world.registry)
        assert caught.value.code=='REQUEST_IDEMPOTENCY_CONFLICT'
        assert client.path('workspace-a','request-a')!=client.path('workspace-b','request-a')
        client.operation('workspace-b','request-a','train',world.payload,world.registry)
    assert len(world.requests)==2 and all(request.method=='POST'for request in world.requests)


@pytest.mark.parametrize('field',['workspace_id','profile_id','operation','runtime_image_digest','executor_digest'])
def test_result_pin_mismatch_is_rejected_before_decryption(world,field):
    world.behavior['mutation']=lambda state:state['metadata'].update({field:'changed'})
    with world.make()as client:
        with pytest.raises(profiles.NativeError)as caught:client.operation('workspace-a','request-a','train',world.payload,world.registry)
    assert caught.value.code=='RESULT_PINS'


@pytest.mark.parametrize('mutation',['request','cipher','hash','state'])
def test_wrong_request_corrupt_cipher_and_unknown_state_fail_closed_without_poll_or_repost(world,mutation):
    def change(state):
        if mutation=='request':state['request_id']='different-request'
        elif mutation=='cipher':state['encrypted_result_base64']='AAAA'
        elif mutation=='hash':state['metadata']['encrypted_blob_sha256']='0'*64
        else:state['state']='unrecognized-state'
    world.behavior['mutation']=change
    with world.make()as client:
        with pytest.raises(profiles.NativeError):client.operation('workspace-a','request-a','train',world.payload,world.registry)
    assert len(world.requests)==1


def test_authority_is_rechecked_and_cancel_is_sent_after_revocation(world):
    calls=[]
    def authority():
        calls.append(True)
        if len(calls)==3:raise profiles.NativeError('POLICY_DENIED')
    with world.make()as client:
        with pytest.raises(profiles.NativeError)as caught:client.operation('workspace-a','request-a','train',world.payload,world.registry,authority=authority)
    assert caught.value.code=='POLICY_DENIED'
    assert[request.url.path for request in world.requests]==['/v1/native/operations','/v1/native/request-a/cancel']


@pytest.mark.parametrize('pending',[True,False])
def test_purge_is_scoped_and_reports_pending_until_child_drained(world,pending):
    world.behavior['purge']['pending']=pending
    with world.make()as client:assert client.purge('workspace-a','request-a')is(not pending)
    assert world.requests[-1].method=='DELETE'and world.requests[-1].headers['X-Workspace-ID']=='workspace-a'


def test_tampered_encrypted_intent_does_not_generate_a_replacement_request(world):
    with world.make()as client:
        client.operation('workspace-a','request-a','train',world.payload,world.registry)
        path=client.path('workspace-a','request-a');raw=bytearray(path.read_bytes());raw[-1]^=1;path.write_bytes(raw)
        with pytest.raises(profiles.NativeError)as caught:client.operation('workspace-a','request-a','train',world.payload,world.registry)
    assert caught.value.code=='REQUEST_STORE_CORRUPT'and len(world.requests)==1


@pytest.mark.parametrize('mutation',['source','stage','container','image','layout','permissions'])
def test_stage_checks_sources_private_record_and_controller_pins_without_http(world,monkeypatch,mutation):
    if mutation=='source':monkeypatch.setattr(c,'source_digest',lambda _:'e'*64)
    elif mutation=='stage':
        value=json.loads(world.stage.read_text());value['qualified']=True;world.stage.write_text(json.dumps(value))
    elif mutation in{'container','image'}:
        value=json.loads(world.control.read_text());value['cells']['native-qwen-adapter']['id'if mutation=='container'else'image']='changed';world.control.write_text(json.dumps(value))
    elif mutation=='layout':world.layout.write_text('{"changed":"layout"}')
    else:world.stage.chmod(0o644)
    with pytest.raises(profiles.NativeError):world.make()
    assert world.requests==[]


def test_result_cipher_is_bound_to_namespace_even_when_outer_hash_is_correct(world):
    def change(state):
        wrong=protocol.encrypt_result({'operation':'train','result':{},'bundle':{}},bytes(32),'workspace-b','request-a',PROFILE)
        state['encrypted_result_base64']=wrong;state['metadata']['encrypted_blob_sha256']=hashlib.sha256(base64.b64decode(wrong)).hexdigest()
    world.behavior['mutation']=change
    with world.make()as client:
        with pytest.raises(profiles.NativeError)as caught:client.operation('workspace-a','request-a','train',world.payload,world.registry)
    assert caught.value.code=='RESULT_CIPHER'


def test_encrypted_intent_cannot_be_copied_between_workspaces(world):
    with world.make()as client:
        client.operation('workspace-a','request-a','train',world.payload,world.registry)
        source=client.path('workspace-a','request-a');other=client.path('workspace-b','request-a');other.write_bytes(source.read_bytes())
        with pytest.raises(profiles.NativeError)as caught:client.operation('workspace-b','request-a','train',world.payload,world.registry)
    assert caught.value.code=='REQUEST_STORE_CORRUPT'and len(world.requests)==1


def test_disabled_operation_never_authorizes_or_submits_a_request(world,monkeypatch):
    monkeypatch.setenv('TULSHE_NATIVE_TRAINING_ENABLED','0')
    with world.make()as client:
        with pytest.raises(profiles.NativeError)as caught:client.operation('workspace-a','request-a','train',world.payload,world.registry)
    assert caught.value.code=='NATIVE_TRAINING_DISABLED'and world.requests==world.registry.calls==[]
