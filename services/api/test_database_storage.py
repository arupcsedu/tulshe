"""Synthetic SDK and real libpq parser only; no AWS/database/TLS qualification."""
from copy import deepcopy
from contextlib import contextmanager
import json
import os
import sys
from types import SimpleNamespace
import pytest
from psycopg.conninfo import make_conninfo
from . import database_storage as storage, database_security as security
from .test_database_security import ca, Connection

REGION='us-east-1'
RDS='arn:aws:rds:us-east-1:123456789012:db:synthetic-db'
KMS='arn:aws:kms:us-east-1:123456789012:key/12345678-1234-1234-1234-123456789abc'
HOST='synthetic-db.abcdefghijkl.us-east-1.rds.amazonaws.com'

class FakeRDS:
    def __init__(self):
        self.calls=[];self.hook=lambda:None
        self.response={'DBInstances':[{'DBInstanceArn':RDS,'DBInstanceIdentifier':'synthetic-db','DBInstanceStatus':'available',
            'Engine':'postgres','StorageEncrypted':True,'KmsKeyId':KMS,'Endpoint':{'Address':HOST,'Port':5432}}]}
    def describe_db_instances(self,**kwargs):
        self.calls.append(kwargs);self.hook();return deepcopy(self.response)

class FakeKMS:
    def __init__(self):
        self.calls=[];self.metadata={'Arn':KMS,'AWSAccountId':'123456789012','KeyManager':'CUSTOMER',
            'Enabled':True,'KeyState':'Enabled','KeyUsage':'ENCRYPT_DECRYPT','KeySpec':'SYMMETRIC_DEFAULT'}
    def describe_key(self,**kwargs):self.calls.append(kwargs);return {'KeyMetadata':deepcopy(self.metadata)}

@pytest.fixture
def world(ca,monkeypatch):
    for key in storage.ENV_KEYS:monkeypatch.delenv(key,raising=False)
    dsn=make_conninfo(host=HOST,port=5432,user='synthetic-user',dbname='synthetic-db',password='PRIVATE_PASSWORD',sslmode='verify-full',sslrootcert=str(ca))
    conn=Connection(dsn);conn.info.backend_pid=321
    return {'dsn':dsn,'conn':conn,'tls':security.observe(conn,dsn),'environment':dict(zip(storage.ENV_KEYS,('aws-rds',RDS,KMS))),
        'clients':{'rds':FakeRDS(),'kms':FakeKMS()},'ca':ca}

def observe(w):return storage.observe(w['conn'],w['dsn'],w['tls'],environment=w['environment'],_clients=w['clients'])

def test_exact_cloud_metadata_binds_current_tls_session_without_public_identifiers(world):
    result=observe(world)
    assert result['storage_encryption_verified']and result['storage_session_bound']and result['storage_provider_proof_observed']
    assert result['storage_verification_status']=='verified'and result['production_qualified']is False
    assert len(result['storage_profile_sha256'])==64
    assert world['clients']['rds'].calls==[{'DBInstanceIdentifier':RDS,'MaxRecords':20}]
    assert world['clients']['kms'].calls==[{'KeyId':KMS}]
    for private in(RDS,KMS,HOST,'123456789012','PRIVATE_PASSWORD','synthetic-user',str(world['ca'])):assert private not in json.dumps(result)

@pytest.mark.parametrize('backend',[None,'','local','https://private.invalid'])
def test_unconfigured_or_unknown_backend_never_calls_sdk(world,monkeypatch,backend):
    world['environment'][storage.ENV_KEYS[0]]=backend
    monkeypatch.setattr(storage,'clients_for',lambda *_:(_ for _ in()).throw(AssertionError('no SDK')))
    result=storage.observe(world['conn'],world['dsn'],world['tls'],environment=world['environment'])
    assert not result['storage_encryption_verified']and'private.invalid'not in json.dumps(result)

@pytest.mark.parametrize('rds,key',[('alias/unpinned',KMS),(RDS,'alias/unpinned'),(RDS,KMS.replace('us-east-1','us-west-2')),
    (RDS,KMS.replace('123456789012','999999999999')),(RDS.replace('arn:aws:','arn:aws-cn:'),KMS.replace('arn:aws:','arn:aws-cn:')),
    (RDS+'--',KMS),(RDS.rsplit(':',1)[0]+':'+'a'*64,KMS)])
def test_pins_require_full_matching_arn_region_account_partition_and_name(world,rds,key):
    world['environment'][storage.ENV_KEYS[1]]=rds;world['environment'][storage.ENV_KEYS[2]]=key
    result=observe(world)
    assert not result['storage_encryption_verified']and not world['clients']['rds'].calls
    assert result['storage_verification_status']=='configuration_invalid'

def test_exact_multiregion_customer_key_is_supported(world):
    key=KMS.rsplit('/',1)[0]+'/mrk-'+'a'*32
    world['environment'][storage.ENV_KEYS[2]]=key;world['clients']['rds'].response['DBInstances'][0]['KmsKeyId']=key;world['clients']['kms'].metadata['Arn']=key
    assert observe(world)['storage_encryption_verified']

@pytest.mark.parametrize('change',['tls','mode','host','port','hostaddr','multi-host','cname','pid','suffix'])
def test_unverified_or_different_session_never_reaches_cloud_probe(world,change):
    if change=='tls':world['tls']['tls_verified']=False
    elif change=='mode':world['conn'].parameters['sslmode']='require'
    elif change=='host':world['conn'].parameters['host']='127.0.0.1'
    elif change=='port':world['conn'].parameters['port']='55432'
    elif change=='hostaddr':world['conn'].parameters['hostaddr']='127.0.0.1'
    elif change=='pid':world['conn'].info.backend_pid=True
    else:
        host=HOST+',127.0.0.1'if change=='multi-host'else'private.example.test'if change=='cname'else HOST+'.private.invalid'
        world['dsn']=make_conninfo(world['dsn'],host=host);world['conn'].parameters['host']=host
    assert not observe(world)['storage_encryption_verified']and not world['clients']['rds'].calls

@pytest.mark.parametrize('change',['empty','duplicate','marker','arn','name','state','engine','encrypted','truthy','key','endpoint','port','bool-port'])
def test_ambiguous_wrong_or_unencrypted_instance_never_reaches_key_probe(world,change):
    response=world['clients']['rds'].response;row=response['DBInstances'][0]
    if change=='empty':response['DBInstances']=[]
    elif change=='duplicate':response['DBInstances'].append(deepcopy(row))
    elif change=='marker':response['Marker']='additional-pages'
    elif change=='arn':row['DBInstanceArn']=RDS+'-other'
    elif change=='name':row['DBInstanceIdentifier']='different-db'
    elif change=='state':row['DBInstanceStatus']='modifying'
    elif change=='engine':row['Engine']='aurora-postgresql'
    elif change=='encrypted':row['StorageEncrypted']=False
    elif change=='truthy':row['StorageEncrypted']=1
    elif change=='key':row['KmsKeyId']=KMS+'-other'
    elif change=='endpoint':row['Endpoint']['Address']='other-db.abcdefghijkl.us-east-1.rds.amazonaws.com'
    elif change=='port':row['Endpoint']['Port']=55432
    else:row['Endpoint']['Port']=True
    assert not observe(world)['storage_encryption_verified']and world['clients']['kms'].calls==[]

@pytest.mark.parametrize('field,value',[('Arn',KMS+'-other'),('AWSAccountId','999999999999'),('KeyManager','AWS'),('Enabled',False),
    ('Enabled',1),('KeyState','PendingDeletion'),('KeyUsage','SIGN_VERIFY'),('KeySpec','RSA_2048')])
def test_exact_enabled_customer_symmetric_key_is_required(world,field,value):
    world['clients']['kms'].metadata[field]=value
    assert observe(world)['storage_encryption_verified']is False

@pytest.mark.parametrize('change',['environment','endpoint','pid'])
def test_session_or_config_change_while_awaiting_provider_invalidates_proof(world,change):
    def changed():
        if change=='environment':world['environment'][storage.ENV_KEYS[2]]=KMS+'-other'
        elif change=='endpoint':world['conn'].parameters['host']='127.0.0.1'
        else:world['conn'].info.backend_pid=322
    world['clients']['rds'].hook=changed
    assert not observe(world)['storage_encryption_verified']

def test_provider_diagnostics_are_never_public(world):
    world['clients']['rds'].hook=lambda:(_ for _ in()).throw(RuntimeError('PRIVATE_PROVIDER_CREDENTIAL_DIAGNOSTIC'))
    result=observe(world)
    assert not result['storage_encryption_verified']and'PRIVATE_PROVIDER'not in json.dumps(result)

@pytest.mark.parametrize('method',['iam-role','container-role','assume-role-with-web-identity','assume-role','env','shared-credentials-file',None])
def test_rds_and_kms_share_hardened_session_with_only_workload_credential_methods(monkeypatch,method):
    from . import kms_keyring
    calls=[];config=object();core=SimpleNamespace(get_default_client_config=lambda:config)
    monkeypatch.setattr(kms_keyring,'core_session',lambda region:core)
    for key in list(os.environ):
        if key=='AWS_ENDPOINT_URL'or key.startswith('AWS_ENDPOINT_URL_'):monkeypatch.delenv(key)
    class Session:
        def __init__(self,**kwargs):assert kwargs=={'botocore_session':core}
        def get_credentials(self):calls.append('credentials');return SimpleNamespace(method=method)if method else None
        def client(self,service,**kwargs):calls.append((service,kwargs));return service
    monkeypatch.setitem(sys.modules,'boto3',SimpleNamespace(session=SimpleNamespace(Session=Session)))
    if method not in kms_keyring.METHODS:
        with pytest.raises(storage.StorageError):storage.clients_for(REGION)
        assert calls==['credentials']
    else:
        assert storage.clients_for(REGION)=={'rds':'rds','kms':'kms'}and calls[0]=='credentials'
        for service,kwargs in calls[1:]:assert kwargs=={'region_name':REGION,'use_ssl':True,'verify':True,'config':config}

@pytest.mark.parametrize('name',['AWS_ENDPOINT_URL','AWS_ENDPOINT_URL_RDS','AWS_ENDPOINT_URL_KMS','AWS_ENDPOINT_URL_STS'])
def test_endpoint_override_rejected_before_credentials(monkeypatch,name):
    from . import kms_keyring
    monkeypatch.setenv(name,'https://private.invalid')
    monkeypatch.setattr(kms_keyring,'core_session',lambda *_:(_ for _ in()).throw(AssertionError('before credentials')))
    with pytest.raises(storage.StorageError,match='provider_unavailable_or_invalid'):storage.clients_for(REGION)

def test_cli_default_and_unconfigured_probe_open_neither_database_nor_sdk(monkeypatch,capsys):
    import psycopg
    monkeypatch.setattr(psycopg,'connect',lambda *_a,**_k:(_ for _ in()).throw(AssertionError('no database')))
    monkeypatch.setattr(storage,'clients_for',lambda *_:(_ for _ in()).throw(AssertionError('no SDK')))
    for key in storage.ENV_KEYS:monkeypatch.delenv(key,raising=False)
    monkeypatch.setattr(sys,'argv',['database_storage'])
    assert storage.main()==0 and json.loads(capsys.readouterr().out)['storage_verification_status']=='not_probed'
    monkeypatch.setattr(sys,'argv',['database_storage','--probe'])
    assert storage.main()==2 and json.loads(capsys.readouterr().out)['storage_encryption_verified']is False

def test_database_security_merges_actual_provider_contract_after_its_existing_tls_probe(world,monkeypatch):
    for key,value in world['environment'].items():monkeypatch.setenv(key,value)
    monkeypatch.setattr(storage,'clients_for',lambda region:world['clients'])
    report=security.observe(world['conn'],world['dsn'])
    assert report['tls_verified']and report['storage_encryption_verified']and report['production_qualified']is False
    assert world['clients']['rds'].calls==[{'DBInstanceIdentifier':RDS,'MaxRecords':20}]

def test_operations_gate_can_accept_session_bound_storage_without_qualifying_production(world,monkeypatch):
    from . import operations,config,crypto,safety
    from services.asset_processing import client as media
    @contextmanager
    def transaction():yield world['conn']
    for key,value in world['environment'].items():monkeypatch.setenv(key,value)
    monkeypatch.setattr(storage,'clients_for',lambda region:world['clients'])
    monkeypatch.setattr(operations,'transaction',transaction)
    monkeypatch.setattr(operations,'database_metrics',lambda _:{'wallet_projection_drift':0})
    monkeypatch.setattr(config,'DATABASE_URL',world['dsn']);monkeypatch.setattr(config,'PROFILE','staging')
    monkeypatch.setattr(crypto,'enabled',lambda:True)
    monkeypatch.setattr(crypto,'configured',lambda:SimpleNamespace(status=lambda:{'backend':'aws-kms'}))
    monkeypatch.setattr(safety,'readiness',lambda:{'ready':True,'mode':'required'})
    monkeypatch.setattr(media,'readiness',lambda:{'ready':True})
    monkeypatch.setenv('TULSHE_SAFETY_URL','http://private-scanner.invalid')
    monkeypatch.delenv('TULSHE_WRITER_FENCE_REQUIRED',raising=False)
    report=operations.readiness()
    assert report['ready']and report['problems']==[]and report['production_qualified']is False
    assert report['checks']['database_security']['storage_encryption_verified']
    world['clients']['rds'].response['DBInstances'][0]['StorageEncrypted']=False
    report=operations.readiness()
    assert not report['ready']and'database_storage_encryption_unverified'in report['problems']
