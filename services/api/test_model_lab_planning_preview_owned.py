"""Owned PG proofs of planning arithmetic, authentication and zero admission.

All source records are explicit synthetic fixtures. No real media or GPU is used.
"""
import pytest
from . import db, model_lab_planning_preview as preview
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned, owned_boundary
from .test_model_lab_campaigns_owned import campaign


@pytest.fixture
def current(campaign, monkeypatch):
    env, row = campaign
    from . import model_lab_campaign_evidence as evidence
    monkeypatch.setattr(evidence, '_authority', lambda: ({}, 'a'*64))
    val = {'status':'verified','dataset_digest':'b'*64,'official_split':'validation',
        'group_ids':[f'scn{i:05d}' for i in range(200)],'manifest_digest':'c'*64,
        'source_fingerprints':{f'scn{i:05d}':f'{i+1:064x}'for i in range(200)}}
    final = {'status':'verified','dataset_digest':'b'*64,'official_split':'test','metadata_only':True,
        'validation_import':{'digest':db.digest(val)},
        'publisher_inventory':{'group_ids':[f'scn{i:05d}' for i in range(200,400)]}}
    with db.transaction() as conn:
        for kind, content in [('official_evaluation_import', val), ('official_evaluation_inventory', final)]:
            conn.execute('INSERT INTO model_lab_scientific_records(id,campaign_id,workspace_id,head_epoch,kind,slot,authority_sha256,envelope_sha256,content,content_sha256,operator_id) VALUES(%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s)',
                (db.uid('fixture'),row['id'],'workspaceA',kind,kind,'a'*64,'b'*64,db.jsonb(content),db.digest(content),'operator'))
    body = {'expected_head_epoch':1,'validation_groups':200,'final_groups':200,'cameras':1,'seeds':1,
        'reliability_pairs':368,'safety_cases':300,'assumed_scene_variance':None,'target_power':.8,'quote_credit_ceiling':None}
    return env, row, body


def url(row):
    return '/v1/model-lab/curriculum/campaigns/'+row['id']+'/planning-preview'


def test_both_http_routes_are_actual_readonly_and_cannot_admit_anything(current, monkeypatch):
    env, row, body = current; observed = []
    original = preview.inventory
    def checked(conn, campaign):
        observed.append(conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'])
        return original(conn, campaign)
    monkeypatch.setattr(preview, 'inventory', checked)
    get = env['client'].get(url(row)+'/schema', headers=env['headers']('operator'))
    assert get.status_code == 200 and get.json()['available'] is True
    post = env['client'].post(url(row), headers=env['headers']('operator'), json=body)
    assert post.status_code == 200, post.text
    value = post.json()
    assert observed == ['on','on'] and value['quote_credit_floor'] == 4089260
    assert all(value[k] is False for k in ['admission_granted','freeze_allowed','budget_approved','groups_frozen','sealed_media_accessed'])
    assert value['actual_operating_cost_usd'] is value['complete_campaign_wall_seconds'] is None
    with db.transaction() as conn:
        for table in ['jobs','model_lab_experiments','model_lab_native_actions','model_lab_campaign_runs','model_lab_final_cohorts']:
            assert conn.execute('SELECT count(*)n FROM '+table).fetchone()['n'] == 0


def test_real_cookie_csrf_and_membership_are_enforced(current):
    env,row,body = current; session = env['sessions']['operator']
    env['client'].cookies.set('tulshe_session', session['token'])
    headers = {'X-Workspace-ID':'workspaceA'}
    assert env['client'].post(url(row), headers=headers, json=body).status_code == 403
    assert env['client'].post(url(row), headers={**headers,'X-CSRF-Token':session['csrf_token']}, json=body).status_code == 200
    assert env['client'].post(url(row), headers=env['headers']('other','workspaceB'), json=body).status_code == 404


def test_purchase_history_does_not_update_plan_or_create_entitlements(current):
    env,row,body = current
    with db.transaction() as conn:
        conn.execute("INSERT INTO purchases(transaction_id,workspace_id,user_id,channel,sku,status,credits,effective_plan)VALUES('planning-history','workspaceA','owner','fixture','creator','verified',10,'creator')")
        conn.execute("UPDATE workspaces SET plan='free' WHERE id='workspaceA'")
    assert env['client'].post(url(row), headers=env['headers']('owner'), json=body).status_code == 200
    with db.transaction() as conn:
        assert conn.execute("SELECT plan FROM workspaces WHERE id='workspaceA'").fetchone()['plan'] == 'free'
        assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n'] == 0


def test_missing_or_stale_inventory_and_untrusted_admission_fields_cannot_calculate(campaign, monkeypatch):
    env,row = campaign
    from . import model_lab_campaign_evidence as evidence
    monkeypatch.setattr(evidence, '_authority', lambda: ({}, 'a'*64))
    assert env['client'].get(url(row)+'/schema', headers=env['headers']('operator')).json()['available'] is False
    body = {'expected_head_epoch':1,'validation_groups':2,'final_groups':2,'cameras':1,'seeds':1,
        'reliability_pairs':0,'safety_cases':300,'assumed_scene_variance':None,'target_power':.8,'quote_credit_ceiling':None}
    assert env['client'].post(url(row), headers=env['headers']('operator'), json=body).status_code == 409
    for change in [{'funded':True},{'manifest_path':'/private'}, {'budget_approved':True}]:
        assert env['client'].post(url(row), headers=env['headers']('operator'), json={**body,**change}).status_code == 422


def test_current_head_and_inventory_limit_remain_explicit(current):
    env,row,body = current
    stale = {**body,'expected_head_epoch':2}
    assert env['client'].post(url(row), headers=env['headers']('operator'), json=stale).status_code == 409
    assumed = {**body,'assumed_scene_variance':.09,'quote_credit_ceiling':50000}
    response = env['client'].post(url(row), headers=env['headers']('operator'), json=assumed)
    assert response.status_code == 200, response.text
    p = response.json()['primary_power']
    assert p['conditional_normal_required_independent_groups'] == 283
    assert p['planned_group_count_meets_conditional_primary_requirement'] is False
    assert response.json()['quote_ceiling_status'] == 'below_enumerated_quote_floor'
