"""Owned-PG worker publication checks; one synthetic JSON fixture, no native AI."""
import json

import pytest

# Reuse the activity suite's explicit opt-in, DSN rejection and root custody
# guard before importing an actor that can create a disposable SQL schema.
from .test_job_activity_owned import owned_custody,parse_events
from .test_publication_safety import actor
from .test_safety_recovery import recovery
from . import billing,data_export,db


@pytest.fixture(autouse=True)
def require_root_owned_custody(owned_custody):
    pass


def exported(env,ident):
    user=env['login']['user']
    with db.transaction()as conn:
        value,_=data_export.snapshot(conn,{'user_id':user['id'],'email':user['email'],'name':user['name']})
    return next(j for j in value['jobs']if j['id']==ident),[e for e in value['job_events']if e['job_id']==ident]


def activity_rows(ident):
    with db.transaction()as conn:
        return [r['data']['activity']for r in conn.execute("SELECT data FROM job_events WHERE job_id=%s AND type='activity' ORDER BY sequence",(ident,)).fetchall()]


def test_owned_worker_held_summary_stays_private_until_original_output_is_released(recovery):
    e=recovery;job,case,_cipher,original=e['prepare']()
    held=e['client'].get('/v1/jobs/'+job['id']).json()
    assert held['agent_activity']==[]
    before=activity_rows(job['id'])
    assert before and all(r['status']!='completed'for r in before)
    assert not[r for r in parse_events(e['client'].get('/v1/jobs/'+job['id']+'/events?follow=false'))if r['type']=='activity']
    exp,events=exported(e,job['id'])
    assert exp['agent_activity']==[]and not[r for r in events if r['type']=='activity']
    e['ready']();response=e['recheck'](case['id']);assert response.status_code==200,response.text
    public=e['client'].get('/v1/jobs/'+job['id']).json()
    assert public['state']=='completed'and public['error']is None
    assert public['output_text']==original['text']and e['state']['generations']==1
    ids={r['id']:r for r in public['agent_activity']}
    assert ids['text-generation']['status']==ids['result-validation']['status']=='completed'
    assert 'Return one original short answer.'not in json.dumps(public['agent_activity'])
    exp,events=exported(e,job['id'])
    assert exp['agent_activity']==public['agent_activity']and any(r['type']=='activity'for r in events)
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1


@pytest.mark.parametrize('decision',['block','cancel'])
def test_owned_worker_denied_or_cancelled_held_original_never_exposes_completion_summaries(recovery,decision):
    e=recovery;job,case,_cipher,_original=e['prepare']()
    if decision=='block':
        e['state'].update(status='block',reason='safety_block',qualified=True)
        response=e['recheck'](case['id'])
    else:response=e['client'].post('/v1/jobs/'+job['id']+'/cancel')
    assert response.status_code==200,response.text
    public=e['client'].get('/v1/jobs/'+job['id']).json()
    assert public['state']in{'failed','cancelled'}and public['charged_credits']==0 and public['released_credits']==20
    assert public['agent_activity']==[]and e['state']['generations']==1
    assert not[r for r in activity_rows(job['id'])if r['status']=='completed']
    assert not[r for r in parse_events(e['client'].get('/v1/jobs/'+job['id']+'/events?follow=false'))if r['type']=='activity']
    exp,events=exported(e,job['id'])
    assert exp['agent_activity']==[]and not[r for r in events if r['type']=='activity']


def test_owned_late_safety_rotation_rolls_back_completion_activity_with_publication_and_settlement(recovery,monkeypatch):
    e=recovery;job,case,_cipher,_original=e['prepare']();e['ready']()
    settle=billing.settle;changed={'value':False}
    def rotate_after_activity(conn,current,charged):
        if current['id']==job['id']and charged>0 and not changed['value']:
            changed['value']=True
            monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-recovery-policy-v2')
        return settle(conn,current,charged)
    monkeypatch.setattr(billing,'settle',rotate_after_activity)
    response=e['recheck'](case['id'])
    assert changed['value']and response.status_code==409,response.text
    assert response.json()['error']['code']=='safety_policy_changed'
    public=e['client'].get('/v1/jobs/'+job['id']).json()
    assert public['state']=='validating'and public['charge_state']=='reserved'and public['agent_activity']==[]
    assert not[r for r in activity_rows(job['id'])if r['status']=='completed']
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==0
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type IN('token','result')",(job['id'],)).fetchone()['n']==0
    response=e['recheck'](case['id']);assert response.status_code==200,response.text
    final=e['client'].get('/v1/jobs/'+job['id']).json()
    assert final['state']=='completed'and final['error']is None and final['agent_activity']
    assert e['state']['generations']==1
