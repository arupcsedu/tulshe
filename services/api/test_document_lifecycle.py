"""Pure document-authority, exact expiry and terminal-content erasure checks."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json

from fastapi import HTTPException
import pytest

from . import document_lifecycle as lifecycle
from . import retention

NOW=datetime(2026,11,25,6,tzinfo=timezone.utc)


def quote():
    source={'id':'asset_document','checksum':'a'*64,'size_bytes':42,'mime_type':'text/plain',
            'expires_at':(NOW+timedelta(hours=1)).isoformat()}
    return {'workspace_id':'workspace_alpha','project_id':'project_alpha','route':lifecycle.ROUTE,
        'mode':'research_brief','release_id':'document-fixture-v1','created_at':NOW.isoformat(),
        'retention_days':7,'input':{'prompt':'Private original question.','asset_ids':[source['id']]},
        'document_sources':[source],'document_source_expires_at':source['expires_at'],
        'research_document_pins':{'version':1,'pipeline_release_id':'document-fixture-v1'},
        'input_digest':'b'*64,'limits':{'max_source_files':8},'max_credits':80}


def asset(value=None):
    accepted=value or quote();source=accepted['document_sources'][0]
    return {**source,'workspace_id':accepted['workspace_id'],'project_id':accepted['project_id'],
        'status':'ready','expires_at':datetime.fromisoformat(source['expires_at'])}


class Cursor:
    def __init__(self,rows=()):self.rows=list(rows)
    def fetchall(self):return self.rows
    def fetchone(self):return self.rows[0] if self.rows else None


class Connection:
    def __init__(self,rows=(),report=None):self.rows=list(rows);self.report=report;self.calls=[]
    def execute(self,sql,parameters=()):
        self.calls.append((sql,parameters))
        if sql.startswith('SELECT id,workspace_id,project_id,status'):return Cursor(self.rows)
        if sql.startswith('SELECT j.payload,j.created_at,p.archived'):return Cursor([self.report] if self.report else [])
        return Cursor()


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(lifecycle,'now',lambda:NOW)
    monkeypatch.setattr(retention,'now',lambda:NOW)


def test_live_document_uses_exact_accepted_snapshot_and_scoped_source_query():
    accepted=quote();conn=Connection([asset(accepted)])
    assert lifecycle.expiry(accepted)==NOW+timedelta(hours=1)
    assert lifecycle.live(conn,accepted)
    assert conn.calls[0][1]==('workspace_alpha','project_alpha',['asset_document'])
    lifecycle.assert_live(conn,accepted)


def test_unrelated_legacy_routes_never_query_or_change_availability():
    conn=Connection()
    for accepted in ({'route':'fixture-sglang'},{'route':'wikipedia-readonly'},{'route':'editor-export'}):
        assert lifecycle.live(conn,accepted)
        assert lifecycle.expiry(accepted) is None
        lifecycle.assert_live(conn,accepted)
    assert conn.calls==[]


@pytest.mark.parametrize('fault',['missing','deleted','expired','checksum','size','mime','workspace','project','expiry_changed','duplicate'])
def test_changed_or_unavailable_source_cannot_reveal_retained_report(fault):
    accepted=quote();row=asset(accepted);rows=[row]
    if fault=='missing':rows=[]
    elif fault=='deleted':row['status']='deleted'
    elif fault=='expired':row['expires_at']=NOW
    elif fault=='checksum':row['checksum']='c'*64
    elif fault=='size':row['size_bytes']=43
    elif fault=='mime':row['mime_type']='text/html'
    elif fault=='workspace':row['workspace_id']='workspace_foreign'
    elif fault=='project':row['project_id']='project_foreign'
    elif fault=='expiry_changed':row['expires_at']+=timedelta(seconds=1)
    else:rows.append(deepcopy(row))
    conn=Connection(rows)
    assert not lifecycle.live(conn,accepted)
    with pytest.raises(HTTPException) as rejected:lifecycle.assert_live(conn,accepted)
    assert rejected.value.status_code==410 and rejected.value.detail['code']=='job_content_expired'


@pytest.mark.parametrize('fault',['no_sources','extra_source_field','wrong_asset_ids','duplicate_ids','bad_checksum','boolean_size','oversized_file','oversized_total','unaware_expiry','wrong_deadline','pins','retention','erased'])
def test_malformed_document_binding_fails_before_any_database_read(fault):
    accepted=quote()
    if fault=='no_sources':accepted['document_sources']=[]
    elif fault=='extra_source_field':accepted['document_sources'][0]['filename']='Private filename.txt'
    elif fault=='wrong_asset_ids':accepted['input']['asset_ids']=['unbound_asset']
    elif fault=='duplicate_ids':accepted['document_sources']*=2;accepted['input']['asset_ids']*=2
    elif fault=='bad_checksum':accepted['document_sources'][0]['checksum']='A'*64
    elif fault=='boolean_size':accepted['document_sources'][0]['size_bytes']=True
    elif fault=='oversized_file':accepted['document_sources'][0]['size_bytes']=262145
    elif fault=='oversized_total':
        accepted['document_sources']=[{**accepted['document_sources'][0],'id':'asset_'+str(index),'size_bytes':262144} for index in range(5)]
        accepted['input']['asset_ids']=[source['id'] for source in accepted['document_sources']]
    elif fault=='unaware_expiry':accepted['document_sources'][0]['expires_at']='2026-11-25T07:00:00'
    elif fault=='wrong_deadline':accepted['document_source_expires_at']=(NOW+timedelta(days=7)).isoformat()
    elif fault=='pins':accepted['research_document_pins']['pipeline_release_id']='different-release'
    elif fault=='retention':accepted['retention_days']=True
    else:accepted['content_removed']=True
    conn=Connection([asset()])
    assert lifecycle.expiry(accepted) is None
    assert not lifecycle.live(conn,accepted)
    assert conn.calls==[]


def test_exact_deadline_and_normal_retention_never_extend_copied_source_life():
    accepted=quote();job={'payload':accepted,'created_at':NOW}
    assert not retention.expired(job)
    accepted['document_sources'][0]['expires_at']=NOW.isoformat()
    accepted['document_source_expires_at']=NOW.isoformat()
    conn=Connection([asset(accepted)])
    assert not lifecycle.live(conn,accepted) and conn.calls==[]
    assert retention.expired(job)
    accepted=quote();accepted['document_sources'][0]['expires_at']=(NOW+timedelta(days=30)).isoformat()
    accepted['document_source_expires_at']=(NOW+timedelta(days=7)).isoformat()
    assert lifecycle.expiry(accepted)==NOW+timedelta(days=7)


def test_deadline_is_checked_again_after_a_blocked_source_read(monkeypatch):
    accepted=quote();accepted['document_sources'][0]['expires_at']=(NOW+timedelta(days=30)).isoformat()
    accepted['document_source_expires_at']=(NOW+timedelta(days=7)).isoformat()
    current=[NOW]
    monkeypatch.setattr(lifecycle,'now',lambda:current[0])
    class Slow(Connection):
        def execute(self,sql,parameters=()):
            value=super().execute(sql,parameters)
            current[0]=NOW+timedelta(days=7)
            return value
    assert not lifecycle.live(Slow([asset(accepted)]),accepted)


def test_scoped_export_and_copied_export_recheck_original_report_sources():
    accepted=quote();row={'workspace_id':'workspace_alpha','metadata':{'manifest':{'source_job_id':'job_report','copied_from':{'asset_id':'original_export'}}}}
    report={'payload':accepted,'created_at':NOW,'archived':False}
    conn=Connection([asset(accepted)],report)
    assert lifecycle.asset_live(conn,row)
    report['archived']=True
    assert not lifecycle.asset_live(conn,row)
    with pytest.raises(HTTPException) as rejected:lifecycle.assert_asset_live(conn,row)
    assert rejected.value.detail['code']=='document_source_unavailable'
    report['archived']=False;accepted['content_removed']=True
    assert not lifecycle.asset_live(conn,row)
    report['payload']={'route':'fixture-sglang'}
    assert lifecycle.asset_live(conn,row)


def test_explicit_document_export_fails_closed_without_its_original_report():
    row={'workspace_id':'workspace_alpha','metadata':{'manifest':{'source_job_id':'job_missing','workspace_document_export':True}}}
    assert not lifecycle.asset_live(Connection(),row)
    assert not lifecycle.asset_live(Connection(report={'payload':{'route':'fixture-sglang'}}),row)
    del row['metadata']['manifest']['source_job_id']
    assert not lifecycle.asset_live(Connection(),row)
    del row['metadata']['manifest']['workspace_document_export']
    assert lifecycle.asset_live(Connection(),row)


def test_terminal_content_erasure_preserves_financial_route_hash_and_source_receipts(monkeypatch):
    from . import jobs
    def unexpected(*_args,**_kwargs):raise AssertionError('A completed privacy withdrawal must not settle money again')
    monkeypatch.setattr(jobs,'terminal',unexpected)
    accepted=quote();job={'id':'job_report','workspace_id':'workspace_alpha','payload':accepted,'state':'partial',
        'charged_credits':80,'released_credits':0,'max_credits':80}
    conn=Connection()
    assert lifecycle._erase_job(conn,job,'document_source_removed')
    update=next(parameters for sql,parameters in conn.calls if sql.startswith('UPDATE jobs SET output_text'))
    erased=update[0].obj
    assert erased['input']=={'prompt':'','asset_ids':[]} and erased['content_removed'] is True
    assert erased['document_sources']==accepted['document_sources']
    assert erased['input_digest']=='b'*64 and erased['route']==lifecycle.ROUTE
    assert 'Private original question' not in json.dumps(erased)
    assert all(not any(name in sql.lower() for name in ('update journals','delete from journals','update postings','delete from postings')) for sql,_ in conn.calls)
    assert any(sql.startswith('DELETE FROM job_events') for sql,_ in conn.calls)
    assert any(sql.startswith('DELETE FROM quarantined_results') for sql,_ in conn.calls)
    assert any(sql.startswith('UPDATE research_stages SET result_ciphertext=NULL') for sql,_ in conn.calls)
