"""Owned PostgreSQL checks: authentic read-only GET and no job/admission writes."""
from . import db, model_lab_dependency_intake as intake
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned, owned_boundary
from .test_model_lab_campaigns_owned import campaign


def url(row):
    return '/v1/model-lab/curriculum/campaigns/'+row['id']+'/dependencies'


def test_intake_is_readonly_under_real_auth_and_never_admits_native(campaign, monkeypatch):
    env,row = campaign; observed=[]
    def headers(campaign, protocol, dataset):
        return {}
    original_get = intake.get
    def checked_get(conn, *args, **kwargs):
        observed.append(conn.execute('SHOW transaction_read_only').fetchone()['transaction_read_only'])
        return original_get(conn,*args,**kwargs)
    monkeypatch.setattr(intake,'get',checked_get)
    monkeypatch.setattr(intake,'profile_headers',headers)
    result=env['client'].get(url(row),headers=env['headers']('operator'))
    assert result.status_code == 200, result.text
    assert observed == ['on']
    value=result.json()
    assert value['admission_granted'] is False and value['scope']['campaign_id']==row['id']
    with db.transaction() as conn:
        for table in ['jobs','model_lab_experiments','model_lab_campaign_runs','model_lab_final_cohorts','model_lab_metric_preregistrations']:
            assert conn.execute('SELECT count(*) n FROM '+table).fetchone()['n'] == 0


def test_protocol_and_workspace_are_not_caller_authority(campaign, monkeypatch):
    env,row=campaign
    monkeypatch.setattr(intake,'profile_headers',lambda *args:{})
    assert env['client'].get(url(row)+'?method_protocol=arbitrary',headers=env['headers']('operator')).status_code==400
    assert env['client'].get(url(row),headers=env['headers']('other','workspaceB')).status_code==404
    assert env['client'].get(url(row)).status_code==401
    result=env['client'].get(url(row)+'?method_protocol=perceived_camera_v1',headers=env['headers']('operator'))
    assert result.status_code==200 and result.json()['scope']['proposed_primary_endpoint']=='perceived_camera_adherence'
