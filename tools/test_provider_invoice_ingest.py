"""Temporary provider SQLite and original signed internal fixtures only."""
from datetime import datetime,timezone,timedelta
import hashlib,hmac,importlib.util,json,os
from pathlib import Path
import sqlite3,subprocess,sys
import pytest
from services.provider_gateway.gateway import ProviderError,canonical
from services.provider_gateway.live import LiveProviderGateway

spec=importlib.util.spec_from_file_location('invoice_ingest_test_target',Path(__file__).with_name('provider_invoice_ingest.py'))
t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)


def private(path,raw):
    path.write_bytes(raw);path.chmod(0o600);return path

def dump(path,value):return private(path,json.dumps(value,sort_keys=True).encode())

@pytest.fixture
def fixture(tmp_path):
    tmp_path.chmod(0o700);ledger=tmp_path/'provider';ledger.mkdir(mode=0o700);finance=tmp_path/'finance';finance.mkdir(mode=0o700)
    dbpath=ledger/'operations.sqlite';gateway=LiveProviderGateway(dbpath)
    scope={'provider_id':'runway','model_id':'gen4.5','account_id':'original-fixture-account','currency':'USD',
      'max_spend_minor':50,'job_id':'original-job','attempt_id':'original-attempt','reservation_id':'original-reservation',
      'max_units':5000,'unit':'milliseconds','execution_environment':'provider-boundary-test'}
    with gateway._db()as db:
        db.execute("INSERT INTO live_attempts(request_id,workspace_id,body_hash,scope_json,state,remote_id,updated_at)VALUES(?,?,?,?,?,?,?)",
                   ('original-request','original-workspace','a'*64,canonical(scope),'completed','task_original',100))
    db=sqlite3.connect(dbpath)
    try:schema=t.schema_digest(db)
    finally:db.close()
    source=private(finance/'original-invoice.txt',b'Original internal fixture invoice line; not a vendor invoice.\n')
    key=private(finance/'finance.key',b'F'*64)
    evidence={'invoice_id':'original-invoice','line_id':'original-line','request_id':'original-request','workspace_id':'original-workspace',
      'provider_id':'runway','account_id':'original-fixture-account','operation_id':'task_original','currency':'USD',
      'amount_minor':40,'source_sha256':t.sha(source.read_bytes()),'allocation':'operation','line_type':'charge'}
    proof=finance/'proof.json';profile=finance/'approval.json';now=datetime.now(timezone.utc)
    values={'schema_version':t.PROFILE_VERSION,'profile_id':'original-internal-profile','approved':True,'authority_id':'fixture-finance',
      'approval_receipt_sha256':'b'*64,'approved_at':(now-timedelta(minutes=1)).isoformat(),'expires_at':(now+timedelta(minutes=5)).isoformat(),
      'database_path':str(dbpath),'database_identity':{'device':dbpath.stat().st_dev,'inode':dbpath.stat().st_ino},'database_schema_sha256':schema,
      'finance_key_path':str(key),'finance_key_sha256':t.sha(key.read_bytes()),'proof_path':str(proof),'proof_sha256':'c'*64,
      'source_path':str(source),'source_sha256':t.sha(source.read_bytes()),'max_source_bytes':4096,'evidence_sha256':'d'*64,'scope':{}}
    def sign(e=None):
        current=evidence if e is None else e
        signed={'schema_version':'provider-signed-invoice-line-v1','evidence':current,
                'signature':hmac.new(key.read_bytes(),canonical(current).encode(),hashlib.sha256).hexdigest()}
        dump(proof,signed);values.update(proof_sha256=t.sha(proof.read_bytes()),evidence_sha256=t.digest(current),
          scope={**{k:current[k]for k in current if k not in{'amount_minor','source_sha256'}},'max_amount_minor':current['amount_minor']})
        dump(profile,values);return current
    sign()
    return {'path':dbpath,'key':key,'source':source,'proof':proof,'profile':profile,'values':values,'evidence':evidence,'sign':sign,'gateway':gateway}


def status(f):return f['gateway'].status('original-request','original-workspace')

def test_one_line_uses_existing_gateway_semantics_and_is_idempotent(fixture):
    f=fixture;before=set(f['path'].parent.iterdir())
    result=t.ingest(f['profile'],enabled=True)
    assert result['status']=='APPLIED'and result['invoice_lines_added']==1 and status(f)['amount_minor']==40
    again=t.ingest(f['profile'],enabled=True)
    assert again['status']=='ALREADY_RECORDED'and again['invoice_lines_added']==0
    assert f['gateway'].audit()['invoice_lines']==1 and status(f)['invoice_state']=='verified'
    assert result['network_requests']==result['customer_credit_mutations']==0
    assert not result['actual_cost_qualified']and not result['authentic_vendor_invoice_qualified']
    serialized=json.dumps(result);assert 'original-workspace'not in serialized and str(f['path'])not in serialized and 'F'*64 not in serialized


def test_credit_lines_preserve_net_total_and_overcap_circuit(fixture):
    f=fixture;charge={**f['evidence'],'amount_minor':66};f['sign'](charge)
    result=t.ingest(f['profile'],enabled=True);assert result['invoice_state']=='verified_over_cap'
    db=sqlite3.connect(f['path']);assert db.execute('SELECT count(*)FROM live_circuits').fetchone()[0]==1;db.close()
    refund={**charge,'line_id':'original-credit','line_type':'credit','amount_minor':10};f['sign'](refund)
    t.ingest(f['profile'],enabled=True);assert status(f)['amount_minor']==56
    t.ingest(f['profile'],enabled=True);assert status(f)['amount_minor']==56


def test_aggregate_or_unknown_operation_never_guesses_an_allocation(fixture):
    f=fixture;line={**f['evidence'],'allocation':'aggregate','operation_id':None};f['sign'](line)
    result=t.ingest(f['profile'],enabled=True)
    assert result['invoice_state']=='unallocated'and result['allocation_applied']is False and status(f)['amount_minor']is None


def test_wrong_original_operation_is_retained_unallocated_not_autoconverted(fixture):
    f=fixture;f['sign']({**f['evidence'],'operation_id':'different_original_task'})
    assert t.ingest(f['profile'],enabled=True)['allocation_applied']is False
    assert status(f)['amount_minor']is None


def test_changed_line_identity_fails_original_conflict_rule(fixture):
    f=fixture;t.ingest(f['profile'],enabled=True);f['sign']({**f['evidence'],'amount_minor':41})
    with pytest.raises(ProviderError)as error:t.ingest(f['profile'],enabled=True)
    assert error.value.code=='INVOICE_CONFLICT'and status(f)['amount_minor']==40


@pytest.mark.parametrize('field,value',[('workspace_id','different-workspace'),('request_id','unknown-request'),
 ('account_id','different-account'),('currency','EUR')])
def test_signed_but_wrong_existing_supplier_scope_does_not_mutate(fixture,field,value):
    f=fixture;f['sign']({**f['evidence'],field:value})
    with pytest.raises(ProviderError):t.ingest(f['profile'],enabled=True)
    assert f['gateway'].audit()['invoice_lines']==0 and status(f)['amount_minor']is None


def test_source_mismatch_and_forged_signature_fail_before_writable_db(fixture,monkeypatch):
    f=fixture;f['source'].write_bytes(b'Changed source bytes')
    monkeypatch.setattr(t,'connect_existing',lambda *_a:(_ for _ in()).throw(AssertionError('Must not open ledger')))
    with pytest.raises(t.IngestError,match='SOURCE_PIN'):t.ingest(f['profile'],enabled=True)


def test_forged_signature_with_new_operator_proof_hash_still_fails_finance_authentication(fixture,monkeypatch):
    f=fixture;p=json.loads(f['proof'].read_bytes());p['signature']='e'*64;dump(f['proof'],p)
    f['values']['proof_sha256']=t.sha(f['proof'].read_bytes());dump(f['profile'],f['values'])
    monkeypatch.setattr(t,'connect_existing',lambda *_a:(_ for _ in()).throw(AssertionError('Must not open ledger')))
    with pytest.raises(t.IngestError,match='INVOICE_AUTH'):t.ingest(f['profile'],enabled=True)


@pytest.mark.parametrize('change',['disabled','expired','future','too-long','wrong-inode','extra-table','proof-list','duplicate-key','key-in-runtime','symlink'])
def test_closed_authority_and_custody_reject_without_invoice_change(fixture,change):
    f=fixture;p=f['values']
    if change=='disabled':p['approved']=False
    elif change=='expired':p['expires_at']=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
    elif change=='future':p['approved_at']=(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat()
    elif change=='too-long':p['expires_at']=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()
    elif change=='wrong-inode':p['database_identity']['inode']+=1
    elif change=='extra-table':
        db=sqlite3.connect(f['path']);db.execute('CREATE TABLE customer_credits(value INTEGER)');db.close()
    elif change=='proof-list':dump(f['proof'],[]);p['proof_sha256']=t.sha(f['proof'].read_bytes())
    elif change=='duplicate-key':private(f['proof'],b'{"evidence":{},"evidence":{}}');p['proof_sha256']=t.sha(f['proof'].read_bytes())
    elif change=='key-in-runtime':
        target=f['path'].parent/'key';private(target,f['key'].read_bytes());p['finance_key_path']=str(target)
    else:
        original=f['source'];link=original.with_name('source-link');link.symlink_to(original);p['source_path']=str(link)
    dump(f['profile'],p)
    with pytest.raises(t.IngestError):t.ingest(f['profile'],enabled=True)
    assert status(f)['amount_minor']is None


def test_missing_database_cannot_be_created_by_tool(fixture):
    f=fixture;f['path'].unlink()
    with pytest.raises(FileNotFoundError):t.ingest(f['profile'],enabled=True)
    assert not f['path'].exists()


def test_expiry_after_reconciliation_writes_rolls_back_before_commit(fixture,monkeypatch):
    f=fixture;state={'expired':False};now=datetime.now(timezone.utc).timestamp()
    original=LiveProviderGateway._snapshot
    def expire_after_writes(gateway,row):
        result=original(gateway,row);state['expired']=True;return result
    monkeypatch.setattr(LiveProviderGateway,'_snapshot',expire_after_writes)
    with pytest.raises(t.IngestError,match='EXPIRED'):
        t.ingest(f['profile'],enabled=True,clock=lambda:now+86400 if state['expired']else now)
    assert status(f)['amount_minor']is None and f['gateway'].audit()['invoice_lines']==0


def test_source_changed_after_reconciliation_writes_rolls_back_before_commit(fixture,monkeypatch):
    f=fixture;original=LiveProviderGateway._snapshot
    def change_source_after_writes(gateway,row):
        result=original(gateway,row);f['source'].write_bytes(b'Changed original source');return result
    monkeypatch.setattr(LiveProviderGateway,'_snapshot',change_source_after_writes)
    with pytest.raises(t.IngestError,match='APPROVED_INPUT_CHANGED'):t.ingest(f['profile'],enabled=True)
    assert status(f)['amount_minor']is None and f['gateway'].audit()['invoice_lines']==0


def test_default_disabled_never_opens_profile_or_network(tmp_path):
    target=tmp_path/'not-existing'
    with pytest.raises(t.IngestError,match='OPT_IN'):t.ingest(target)
    env={**os.environ};env.pop(t.OPT_IN,None)
    result=subprocess.run([sys.executable,str(Path(t.__file__)),'--profile',str(target)],env=env,text=True,capture_output=True,timeout=10)
    assert result.returncode==2 and 'EXPLICIT_INVOICE_INGEST_OPT_IN_REQUIRED'in result.stdout
    assert str(target)not in result.stdout
