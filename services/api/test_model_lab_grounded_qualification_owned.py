"""Prepared disposable owned-PostgreSQL metadata tests, never real evidence.

Root alone runs these through owned_postgres after source review. No generated
media, genuine issuer/human keys, annotation labels or metric certification.
"""
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import psycopg
import pytest

from . import db, model_lab_grounded_qualification as q
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned, owned_boundary, create


@pytest.fixture
def ledger(owned):
    result=create(owned); assert result.status_code==201,result.text
    with db.transaction() as conn:
        row=conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s',(result.json()['id'],)).fetchone()
        content={'schema_version':'synthetic-ledger-only','source_fingerprints':{'synthetic-old-name':'c'*64},
            'protocol':{'calibration_groups':['synthetic-old-name'],'assessment_groups':[]}}
        earlier=db.now()-timedelta(days=10)
        entry=conn.execute('''INSERT INTO model_lab_metric_preregistrations
            (id,workspace_id,campaign_id,head_epoch,operator_id,dataset_digest,protocol_sha256,issuer_profile_sha256,content,content_sha256,created_at)
            VALUES ('synthetic-prereg','workspaceA',%s,%s,'operator',%s,%s,%s,%s,%s,%s) RETURNING *''',
            (row['id'],row['head_epoch'],'a'*64,'d'*64,'e'*64,db.jsonb(content),db.digest(content),earlier)).fetchone()
        conn.execute('''INSERT INTO model_lab_metric_reserved_groups
            (preregistration_id,workspace_id,dataset_digest,source_fingerprint,group_id,split)
            VALUES ('synthetic-prereg','workspaceA',%s,%s,'synthetic-old-name','calibration')''',('a'*64,'c'*64))
    return {'row':row,'entry':entry,'earlier':earlier}


def test_owned_server_clock_cannot_be_backdated_by_a_signed_or_caller_timestamp(ledger):
    assert ledger['entry']['created_at']>ledger['earlier']+timedelta(days=9)
    assert ledger['entry']['content_sha256']==db.digest(ledger['entry']['content'])


@pytest.mark.parametrize('sql',[
    "UPDATE model_lab_metric_preregistrations SET head_epoch=head_epoch+1 WHERE id='synthetic-prereg'",
    "UPDATE model_lab_metric_preregistrations SET created_at=now()-interval '1 year' WHERE id='synthetic-prereg'",
    "DELETE FROM model_lab_metric_preregistrations WHERE id='synthetic-prereg'",
    "UPDATE model_lab_metric_reserved_groups SET group_id='renamed' WHERE preregistration_id='synthetic-prereg'",
    "DELETE FROM model_lab_metric_reserved_groups WHERE preregistration_id='synthetic-prereg'"])
def test_owned_immutable_protocol_time_and_source_reservations(ledger,sql):
    with pytest.raises(psycopg.errors.RaiseException,match='immutable'):
        with db.transaction() as conn: conn.execute(sql)


def test_owned_renamed_group_and_new_import_cannot_reenter_tuning(ledger):
    imported={'official_split':'validation','dataset_digest':'a'*64,'manifest_digest':'f'*64,
        'group_ids':['synthetic-new-name'],'source_fingerprints':{'synthetic-new-name':'c'*64}}
    with db.transaction() as conn:
        with pytest.raises(ValueError,match='SOURCE_RESERVED_NOT_TUNING'):
            q.require_unreserved_groups(conn,ledger['row'],imported,['synthetic-new-name'])
        imported['source_fingerprints']['synthetic-new-name']='b'*64
        assert q.require_unreserved_groups(conn,ledger['row'],imported,['synthetic-new-name'])=={'synthetic-new-name':'b'*64}


def test_owned_unique_source_reservation_is_independent_of_manifest_or_group_name(ledger):
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.transaction() as conn:
            conn.execute('''INSERT INTO model_lab_metric_reserved_groups
                (preregistration_id,workspace_id,dataset_digest,source_fingerprint,group_id,split)
                VALUES ('synthetic-prereg','workspaceA',%s,%s,'renamed-source','assessment')''',('a'*64,'c'*64))
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) AS n FROM model_lab_metric_preregistrations').fetchone()['n']==1
        assert conn.execute('SELECT count(*) AS n FROM model_lab_scientific_records').fetchone()['n']==0
        assert conn.execute('SELECT count(*) AS n FROM model_lab_campaign_runs').fetchone()['n']==0


@pytest.mark.parametrize('admission',['preregistration','scientific_registration'])
def test_owned_actual_admission_waits_for_workspace_lock_before_campaign_or_proof_reads(ledger,monkeypatch,admission):
    from . import model_lab_campaign_evidence as evidence
    entered=Event(); finished=Event()
    class SyntheticStop(Exception): pass
    def stop(*_): raise SyntheticStop('synthetic proof boundary; no approval')
    monkeypatch.setattr(q,'issuer_profile',stop);monkeypatch.setattr(evidence,'_authority',stop)
    def contender():
        entered.set()
        try:
            with db.transaction() as conn:
                if admission=='preregistration':q.preregister(conn,ledger['row'],{}, {})
                else:evidence.register_from_file(conn,ledger['row']['id'],'/nonexistent-synthetic-proof',
                    workspace_id='workspaceA',operator_id='operator',expected_sha256='a'*64)
        except SyntheticStop: return 'stopped_at_synthetic_proof_boundary'
        finally: finished.set()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with db.transaction() as conn:
            conn.execute("SELECT id FROM workspaces WHERE id='workspaceA' FOR UPDATE")
            future=pool.submit(contender)
            assert entered.wait(2)
            assert not finished.wait(.1), 'Admission bypassed existing workspace reservation lock'
        assert future.result(timeout=5)=='stopped_at_synthetic_proof_boundary'
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) AS n FROM model_lab_scientific_records').fetchone()['n']==0
