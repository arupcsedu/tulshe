"""Owned pure source-binding/publication tests with in-memory DB row doubles."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import hashlib
import json

import pytest
from fastapi import HTTPException

from . import research_documents as api,assets,document_lifecycle
from services.research import documents
from services.research.engine import ResearchError

NOW=datetime(2026,11,25,tzinfo=timezone.utc)


class Result:
    def __init__(self,row):self.row=row
    def fetchone(self):return self.row
    def fetchall(self):return self.row


class Connection:
    def __init__(self,rows):self.rows={row['id']:row for row in rows};self.project=True;self.calls=[]
    def execute(self,sql,params):
        self.calls.append((sql,params))
        if 'FROM projects' in sql:return Result({'id':'project_one'} if self.project and params==('project_one','workspace_one') else None)
        if 'FROM assets' in sql:
            if 'id=ANY' in sql:
                workspace,project,ids=params
                return Result([r for r in self.rows.values() if r['id'] in ids and (r['workspace_id'],r['project_id'])==(workspace,project)])
            row=self.rows.get(params[0])
            return Result(row if row and (row['workspace_id'],row['project_id'])==params[1:] else None)
        raise AssertionError('Unexpected SQL in source-only helper')


@pytest.fixture
def originals(tmp_path,monkeypatch):
    raw='\ufeffSolar বাংলা · Café evidence.\r\n'.encode();path=tmp_path/'original.txt';path.write_bytes(raw)
    row={'id':'asset_one','workspace_id':'workspace_one','project_id':'project_one','status':'ready',
        'checksum':hashlib.sha256(raw).hexdigest(),'size_bytes':len(raw),'mime_type':'text/plain',
        'expires_at':NOW+timedelta(days=1),'filename':'private-original.txt'}
    conn=Connection([row]);active=[]
    @contextmanager
    def plaintext(_row):
        active.append(_row['id'])
        try:yield path
        finally:active.remove(_row['id'])
    monkeypatch.setattr(assets,'plaintext',plaintext);monkeypatch.setattr(assets,'assert_safe',lambda _conn,_row:None)
    monkeypatch.setattr(document_lifecycle,'now',lambda:NOW)
    monkeypatch.setattr(api,'_utcnow',lambda:NOW)
    return conn,row,path,active


def accepted(originals):
    conn,row,_path,_active=originals
    snapshots=api.bind_sources(conn,'workspace_one','project_one',[row['id']])
    quote={'route':documents.ROUTE,'release_id':documents.RELEASE,'mode':'research_brief',
        'workspace_id':'workspace_one','project_id':'project_one','input':{'prompt':'solar','asset_ids':[row['id']]},
        'document_sources':snapshots,'research_document_pins':documents.component_pins(),
        'created_at':NOW.isoformat(),'retention_days':1,
        'document_source_expires_at':min(NOW+timedelta(days=1),row['expires_at']).isoformat()}
    with api.load_documents(conn,'workspace_one','project_one',snapshots) as loaded:
        report=documents.run_document_research('solar','research_brief',loaded,now=lambda:NOW)
    return quote,report


def test_binding_retains_only_hash_metadata_and_publication_proves_original_bytes(originals):
    conn,row,_path,active=originals;quote,report=accepted(originals)
    assert set(quote['document_sources'][0])==api.SNAPSHOT_FIELDS
    assert row['filename'] not in json.dumps(quote) and 'Solar' not in json.dumps(quote)
    assert active==[]
    api.validate_publication(conn,quote,report)
    assert active==[] and report['sources'][0]['filename']==row['filename']


@pytest.mark.parametrize('fault',['foreign-workspace','foreign-project','deleted','expired','wrong-mime','oversized','no-project','duplicate'])
def test_ineligible_input_fails_before_any_hold(originals,fault):
    conn,row,_path,active=originals;ids=[row['id']]
    if fault=='foreign-workspace':row['workspace_id']='foreign'
    elif fault=='foreign-project':row['project_id']='foreign'
    elif fault=='deleted':row['status']='deleted'
    elif fault=='expired':row['expires_at']=NOW
    elif fault=='wrong-mime':row['mime_type']='application/pdf'
    elif fault=='oversized':row['size_bytes']=262145
    elif fault=='no-project':conn.project=False
    else:ids*=2
    with pytest.raises(ResearchError):api.bind_sources(conn,'workspace_one','project_one',ids)
    assert active==[]


@pytest.mark.parametrize('raw',[b'\xff',b'solar\x00text'])
def test_invalid_utf8_or_nul_rejects_binding_and_closes_plaintext(originals,raw):
    conn,row,path,active=originals;path.write_bytes(raw)
    row.update(size_bytes=len(raw),checksum=hashlib.sha256(raw).hexdigest())
    with pytest.raises(ResearchError):api.bind_sources(conn,'workspace_one','project_one',[row['id']])
    assert active==[]


@pytest.mark.parametrize('fault',['bytes','checksum','size','mime','expiry','deleted','pins','pin-version','report-pin-version','filename','range','budget','budget-bool','order'])
def test_publication_rechecks_every_current_authority_and_slice(originals,fault):
    conn,row,path,active=originals;quote,report=accepted(originals)
    if fault=='bytes':path.write_bytes(b'changed original bytes')
    elif fault=='checksum':row['checksum']='0'*64
    elif fault=='size':row['size_bytes']+=1
    elif fault=='mime':row['mime_type']='application/pdf'
    elif fault=='expiry':monkeytime=NOW+timedelta(days=2);api._utcnow=lambda:monkeytime
    elif fault=='deleted':row['status']='deleted'
    elif fault=='pins':quote['research_document_pins']['pipeline_digest']='0'*64
    elif fault=='pin-version':quote['research_document_pins']['version']=True
    elif fault=='report-pin-version':report['component_pins']['version']=True
    elif fault=='filename':report['sources'][0]['filename']='spoof.txt';report['sources'][0]['title']='spoof.txt'
    elif fault=='range':report['sources'][0]['start_byte']=1
    elif fault=='budget':report['budget']['input_bytes_used']=0
    elif fault=='budget-bool':report['budget']['documents_used']=True
    else:quote['input']['asset_ids']=[]
    with pytest.raises(ResearchError):api.validate_publication(conn,quote,report)
    assert active==[]


def test_snapshot_cannot_add_filename_or_boolean_size(originals):
    conn,_row,_path,_active=originals;quote,_report=accepted(originals)
    for key,value in [('filename','not-allowed.txt'),('size_bytes',True)]:
        changed=deepcopy(quote['document_sources']);changed[0][key]=value
        with pytest.raises(ResearchError):
            with api.load_documents(conn,'workspace_one','project_one',changed):pass


def test_plaintext_contexts_close_when_executor_or_caller_fails(originals):
    conn,row,_path,active=originals;snapshots=api.bind_sources(conn,'workspace_one','project_one',[row['id']])
    with pytest.raises(RuntimeError):
        with api.load_documents(conn,'workspace_one','project_one',snapshots):
            assert active==['asset_one'];raise RuntimeError('synthetic caller failure')
    assert active==[]


@pytest.mark.parametrize('ident',['\ud800','asset\x00bad',True])
def test_bad_asset_identity_rejects_before_any_database_encoding(originals,ident):
    conn,_row,_path,_active=originals
    with pytest.raises(ResearchError):api.bind_sources(conn,'workspace_one','project_one',[ident])
    assert conn.calls==[]


def test_asset_operations_rejection_is_typed_and_hides_private_details(originals,monkeypatch):
    conn,row,_path,active=originals
    def denied(_conn,_row):raise HTTPException(410,detail={'private':'never expose this path'})
    monkeypatch.setattr(assets,'assert_safe',denied)
    with pytest.raises(ResearchError) as rejected:api.bind_sources(conn,'workspace_one','project_one',[row['id']])
    assert 'never expose' not in str(rejected.value) and active==[]


def test_earlier_report_retention_deadline_is_rechecked_after_source_io(originals,monkeypatch):
    conn,row,_path,active=originals;row['expires_at']=NOW+timedelta(days=10)
    quote,report=accepted(originals);clock=[NOW];original=assets.plaintext
    @contextmanager
    def delayed_source(asset):
        with original(asset) as path:yield path
        clock[0]=NOW+timedelta(days=2)
    monkeypatch.setattr(assets,'plaintext',delayed_source)
    monkeypatch.setattr(document_lifecycle,'now',lambda:clock[0])
    with pytest.raises(ResearchError):api.validate_publication(conn,quote,report)
    assert active==[] and row['expires_at']>clock[0]
