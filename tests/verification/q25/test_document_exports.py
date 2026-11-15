"""Source provenance survives inert Markdown/PDF and normal job publication."""
import hashlib,json,socket,subprocess
from pathlib import Path
from uuid import uuid4
import pytest
from services.workers.media import documents
from services.api import worker
from q0.test_ledger_integration import reconcile


def report():
    passage='Independent exact evidence used to verify inert document provenance.'
    return {'title':'Synthetic <img src="https://blocked.invalid/private"> title',
      'summary':'<script>fetch("https://blocked.invalid/private")</script> [open](javascript:alert(1)) ```',
      'coverage':'partial','completion_reason':'bounded-source-scope',
      'claims':[{'id':'qa-claim','text':passage,'source_ids':['qa-source'],'conflict':True}],
      'sources':[{'id':'qa-source','title':'Independent original source','url':'https://example.test/approved','version_url':'https://example.test/approved?oldid=42','revision':'42','retrieved_at':'2026-11-15T00:00:00Z','license':'CC0-1.0','passage':passage,'digest':hashlib.sha256(passage.encode()).hexdigest()}],
      'qualification':{'qualified':False,'human_audited':False},'unresolved_questions':['A complete answer is not established.']}


@pytest.mark.parametrize('fmt',['md','pdf'])
def test_inert_document_preserves_complete_source_digest_revision_status_and_license(tmp_path,monkeypatch,fmt):
    value=report();calls=[]
    def forbidden(*args,**kwargs):calls.append(args);raise AssertionError('Document rendered a remote resource')
    monkeypatch.setattr(socket,'create_connection',forbidden)
    target=tmp_path/('report.'+fmt);mime,metadata=documents.export(value,fmt,target)
    raw=target.read_bytes();assert hashlib.sha256(raw).hexdigest()==metadata['sha256'] and metadata['complete_provenance'] is True
    assert metadata['size_bytes']==len(raw) and calls==[]
    if fmt=='md':
        assert mime=='text/markdown';text=raw.decode()
        assert '<script>' not in text and '<img' not in text and '&lt;script&gt;' in text
        assert '\\[open\\]\\(javascript:alert\\(1\\)\\)' in text
        assert text.count('```')==2,'Untrusted backticks escaped the complete-provenance fence'
        appendix=text.split('```json\n',1)[1].rsplit('\n```',1)[0];assert json.loads(appendix)==value
    else:
        assert mime=='application/pdf' and raw.startswith(b'%PDF-')
        text=subprocess.run(['pdftotext',str(target),'-'],capture_output=True,text=True,check=True,timeout=15).stdout
        for action in [b'/JavaScript',b'/OpenAction',b'/Launch',b'/URI']:assert action not in raw
    for marker in ['Independent exact evidence','CC0','bounded-source-scope','Retrieved' if fmt=='md' else 'retrieved_at',value['sources'][0]['digest']]:assert marker in text


def test_document_size_limit_and_cancel_remove_unpublishable_pdf(tmp_path):
    too_large={**report(),'summary':'A'*(1024*1024)}
    for fmt in ['md','pdf']:
        target=tmp_path/('over-budget.'+fmt)
        with pytest.raises(ValueError):documents.export(too_large,fmt,target)
        assert not target.exists()
    target=tmp_path/'cancelled.pdf'
    with pytest.raises(InterruptedError):documents.export(report(),'pdf',target,cancelled=lambda:True)
    assert not target.exists()


def submit_fixture(harness,quote):
    key='q25-'+uuid4().hex;body={'quote_id':quote['id']}
    first=harness.client.post('/v1/jobs',json=body,headers={'Idempotency-Key':key})
    repeated=harness.client.post('/v1/jobs',json=body,headers={'Idempotency-Key':key})
    assert first.status_code==repeated.status_code==202 and first.json()['id']==repeated.json()['id']
    job=worker.claim(job_id=first.json()['id']);assert job;worker.execute(job)
    return harness.client.get('/v1/jobs/'+job['id']).json()


@pytest.mark.parametrize('fmt',['md','pdf'])
def test_public_report_document_has_pinned_source_lineage_one_charge_and_scoped_download(isolated,fmt):
    h=isolated;project=h.project();quote=h.quote(project,capability='research-brief',prompt='solar power',parameters={'max_searches':1,'max_pages':2})
    assert quote.status_code==201,quote.text
    research=submit_fixture(h,quote.json());assert research['state']=='partial' and research['result']['report']['sources']
    quoted=h.client.post('/v1/projects/'+project['id']+'/exports/quote',json={'format':fmt,'report_job_id':research['id']})
    assert quoted.status_code==201,quoted.text
    current=submit_fixture(h,quoted.json());assert current['state']=='completed',current
    manifest=current['result']['assets'][0]
    assert manifest['source_job_id']==research['id'] and manifest['complete_provenance'] is True
    assert current['charged_credits']==quoted.json()['max_credits']==5
    link=h.client.get('/v1/assets/'+manifest['asset_id']+'/download').json()['url'];response=h.client.get(link)
    assert response.status_code==200 and hashlib.sha256(response.content).hexdigest()==manifest['sha256']
    assert response.content.startswith(b'%PDF-') if fmt=='pdf' else b'Complete report and provenance' in response.content
    _,_,foreign=h.new_actor();assert h.client.get('/v1/assets/'+manifest['asset_id']+'/download',headers=foreign).status_code==404
    with h.db() as conn:assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+current['id'],)).fetchone()['n']==1
    reconcile(h.dsn,h.workspace_id)
