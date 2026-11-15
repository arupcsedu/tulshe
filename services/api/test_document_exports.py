import hashlib,subprocess
from pathlib import Path
import pytest
from .test_publication_safety import actor
from . import safety,worker
from .db import transaction
from services.workers.media.documents import export

@pytest.mark.parametrize('fmt',['md','pdf'])
def test_complete_document_preserves_sources_and_inert_untrusted_text(tmp_path,fmt):
    report={'title':'Synthetic <img src="https://blocked.invalid/secret">','summary':'Original exact evidence <script>alert(1)</script>.','coverage':'partial','completion_reason':'scope_limited','claims':[{'text':'Original exact evidence.','source_ids':['s1']}],'sources':[{'id':'s1','title':'Original source','url':'https://example.test/evidence','version_url':'https://example.test/evidence?oldid=42','retrieved_at':'2026-11-15T00:00:00Z','license':'CC0-1.0','passage':'Original exact evidence.','digest':hashlib.sha256(b'Original exact evidence.').hexdigest()}]}
    path=tmp_path/('report.'+fmt);mime,metadata=export(report,fmt,path)
    assert metadata['sha256']==hashlib.sha256(path.read_bytes()).hexdigest() and metadata['complete_provenance']
    if fmt=='md':
        text=path.read_text();assert '&lt;script&gt;' in text and '<script>' not in text and 'Complete report and provenance' in text
    else:
        assert path.read_bytes().startswith(b'%PDF-')
        text=subprocess.run(['pdftotext',str(path),'-'],capture_output=True,text=True,check=True,timeout=15).stdout
    assert 'Original exact evidence' in text and report['sources'][0]['digest'] in text and 'CC0' in text

@pytest.mark.parametrize('fmt',['md','pdf'])
def test_report_quote_job_and_download_use_normal_single_settlement(actor,monkeypatch,fmt):
    client,_,_=actor
    monkeypatch.setattr(safety,'scan',lambda *args,**kwargs:safety.Decision('allow','allowed','synthetic-doc-v1','synthetic-scanner-v1',True))
    project=client.post('/v1/projects',json={'name':'Document export'}).json()
    q=client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':'research-brief','input':{'prompt':'solar power'},'parameters':{}});assert q.status_code==201,q.text
    accepted=client.post('/v1/jobs',json={'quote_id':q.json()['id']},headers={'Idempotency-Key':'research-document-'+fmt});assert accepted.status_code==202,accepted.text
    ident=accepted.json()['id']
    with transaction() as conn:conn.execute("UPDATE outbox SET task_queue='qa-documents' WHERE job_id=%s",(ident,))
    worker.execute(worker.claim(queue='qa-documents',job_id=ident))
    quoted=client.post('/v1/projects/'+project['id']+'/exports/quote',json={'format':fmt,'report_job_id':ident});assert quoted.status_code==201,quoted.text
    response=client.post('/v1/jobs',json={'quote_id':quoted.json()['id']},headers={'Idempotency-Key':'document-'+fmt});assert response.status_code==202,response.text
    export_id=response.json()['id']
    with transaction() as conn:conn.execute("UPDATE outbox SET task_queue='qa-documents' WHERE job_id=%s",(export_id,))
    worker.execute(worker.claim(queue='qa-documents',job_id=export_id))
    result=client.get('/v1/jobs/'+export_id).json();assert result['state']=='completed',result
    assert result['charged_credits']==5
    asset=result['result']['assets'][0];link=client.get('/v1/assets/'+asset['asset_id']+'/download').json()['url'];delivered=client.get(link)
    assert delivered.status_code==200 and hashlib.sha256(delivered.content).hexdigest()==asset['sha256']
    assert delivered.content.startswith(b'%PDF-') if fmt=='pdf' else b'Complete report and provenance' in delivered.content
    with transaction() as conn:assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+export_id,)).fetchone()['n']==1
