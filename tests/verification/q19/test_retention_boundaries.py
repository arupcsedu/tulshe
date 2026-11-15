"""Private content deletion retains exact accounting and immutable release pins."""
import hashlib
from datetime import timedelta
import pytest
from services.api import assets,worker,retention,rekey_assets
from services.api.db import jsonb
from q19.test_publication_controls import upload


def test_expired_and_deleted_content_is_scrubbed_but_recent_archive_and_financial_rows_survive(isolated,monkeypatch):
    from services.api import jobs
    from services.api.db import now
    h=isolated
    with monkeypatch.context() as historical:
        historical.setattr(jobs,'now',lambda:now()-timedelta(days=200))
        expired=h.queued();worker.execute(expired)
    archived=h.queued();worker.execute(archived)
    deleted=h.queued();worker.execute(deleted)
    with h.db() as conn:
        conn.execute("UPDATE jobs SET created_at=now()-interval '200 days' WHERE id=%s",(expired['id'],))
        conn.execute('UPDATE projects SET is_archived=true WHERE id=%s',(archived['project_id'],))
        before=conn.execute('SELECT * FROM journals ORDER BY id').fetchall();posts=conn.execute('SELECT * FROM postings ORDER BY id').fetchall()
        conn.execute("INSERT INTO research_stages(job_id,stage_id,workspace_id,request_hash,pins,state,result_ciphertext,usage) VALUES(%s,'plan',%s,%s,'{}','completed',%s,'{}')",(expired['id'],h.workspace_id,'a'*64,jsonb({'synthetic_encrypted_fixture':'discard-me'})))
    masked=h.client.get('/v1/jobs/'+expired['id']).json()
    assert masked['output_text']=='' and masked['result'] is None and masked['error']['code']=='job_content_expired'
    assert h.client.get('/v1/jobs/'+expired['id']+'/events?follow=false').status_code==410
    assert h.client.delete('/v1/projects/'+deleted['project_id']).status_code==200
    assert retention.cleanup()['jobs']==2 and retention.cleanup()['jobs']==0
    with h.db() as conn:
        for old in [expired,deleted]:
            row=conn.execute('SELECT * FROM jobs WHERE id=%s',(old['id'],)).fetchone()
            quoted=conn.execute('SELECT payload FROM quotes WHERE id=%s',(row['quote_id'],)).fetchone()['payload']
            assert row['output_text']=='' and row['result'] is None and row['payload']['input']=={'prompt':'','asset_ids':[]}
            assert quoted['input']=={'prompt':'','asset_ids':[]} and quoted['release_id']==old['payload']['release_id']
            assert row['charged_credits']==20 and row['payload']['release_id']==old['payload']['release_id']
            assert not conn.execute('SELECT 1 FROM job_events WHERE job_id=%s',(old['id'],)).fetchone()
        assert conn.execute('SELECT result_ciphertext FROM research_stages WHERE job_id=%s',(expired['id'],)).fetchone()['result_ciphertext'] is None
        assert conn.execute('SELECT * FROM journals ORDER BY id').fetchall()==before
        assert conn.execute('SELECT * FROM postings ORDER BY id').fetchall()==posts
        assert conn.execute('SELECT output_text FROM jobs WHERE id=%s',(archived['id'],)).fetchone()['output_text']


def test_plaintext_envelope_conversion_rejects_changed_source_then_retries_without_losing_original(isolated,monkeypatch):
    h=isolated;payload=b'Independent historical plaintext conversion boundary.'
    with monkeypatch.context() as plain:
        plain.setenv('TULSHE_OBJECT_ENCRYPTION','0');asset=upload(h,payload)
    with h.db() as conn:old=conn.execute('SELECT * FROM assets WHERE id=%s',(asset['id'],)).fetchone()
    old_path=assets.path_for(old);assert old_path.read_bytes()==payload and not old['metadata'].get('encryption')
    old_path.write_bytes(b'Changed bytes cannot become the accepted immutable object.')
    failed=rekey_assets.convert(1)
    assert failed['converted']==0 and failed['failed']==1 and failed['failures']==[{'asset_id':asset['id'],'error_class':'ValueError'}]
    with h.db() as conn:
        unchanged=conn.execute('SELECT * FROM assets WHERE id=%s',(asset['id'],)).fetchone()
        assert unchanged['object_key']==old['object_key'] and unchanged['metadata']==old['metadata']
    assert old_path.exists()
    old_path.write_bytes(payload);assert rekey_assets.convert(1)['converted']==1 and rekey_assets.convert(1)['converted']==0
    with h.db() as conn:converted=conn.execute('SELECT * FROM assets WHERE id=%s',(asset['id'],)).fetchone()
    assert converted['object_key']!=old['object_key'] and not old_path.exists()
    assert assets.path_for(converted).read_bytes().startswith(b'TULSHEE1')
    with assets.plaintext(converted) as clear:assert clear.read_bytes()==payload
    link=h.client.get('/v1/assets/'+asset['id']+'/download').json()['url'];assert h.client.get(link).content==payload
    assert list(h.clear_root.iterdir())==[]
