"""P1 administration through HTTP, with isolated PostgreSQL fixture identities."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import hashlib
import psycopg
import pytest
from q0.test_public_api import error_code
from q0.test_ledger_integration import reconcile


def path(owner,suffix):
    return f'/v1/workspaces/{owner.workspace_id}/{suffix}'


def stepup(owner):
    response=owner.request('POST','/v1/auth/step-up')
    assert response.status_code==200,response.text
    assert response.json()['verified'] is True


def invite(owner,role='editor',**extra):
    response=owner.request('POST',path(owner,'invites'),json={'role':role,**extra})
    assert response.status_code==201,response.text
    return response.json()


def accept(owner,invitation):
    return owner.request('POST','/v1/invites/accept',json={'token':invitation['token']})


def member(owner,person,api_factory,role='editor'):
    invitation=invite(owner,role)
    response=accept(person,invitation)
    assert response.status_code==200,response.text
    return api_factory(person.user_id,owner.workspace_id),invitation


def test_sensitive_controls_require_recent_stepup_and_refresh_preserves_auth_time(wallet_factory,verification_dsn):
    owner=wallet_factory()
    denied=owner.request('PATCH',path(owner,'settings'),json={'name':'Step-up required'})
    assert denied.status_code==403 and error_code(denied)=='step_up_required',denied.text
    token=owner.client.headers['authorization'].removeprefix('Bearer ')
    with psycopg.connect(verification_dsn) as conn:
        conn.execute("UPDATE sessions SET auth_time=now()-interval '10 minutes' WHERE token_hash=%s",(hashlib.sha256(token.encode()).hexdigest(),))
    assert owner.request('POST','/v1/auth/step-up').status_code==403
    refreshed=owner.request('POST','/v1/auth/refresh')
    assert refreshed.status_code==200,refreshed.text
    owner.client.headers['Authorization']='Bearer '+refreshed.json()['token']
    owner.client.headers['X-CSRF-Token']=refreshed.json()['csrf_token']
    still_old=owner.request('POST','/v1/auth/step-up')
    assert still_old.status_code==403 and error_code(still_old)=='reauthentication_required',still_old.text


def test_settings_and_members_cannot_be_read_across_workspaces(wallet_factory):
    owner,other=wallet_factory(),wallet_factory()
    for suffix in ['settings','members','invites','audit']:
        response=other.request('GET',path(owner,suffix))
        assert response.status_code==404,response.text
    assert owner.request('GET',path(owner,'settings')).status_code==200


def test_invite_one_use_identity_binding_and_revocation_cannot_regrant(wallet_factory,api_factory,verification_dsn):
    owner,person,outsider=wallet_factory(),wallet_factory(),wallet_factory()
    stepup(owner)
    with psycopg.connect(verification_dsn) as conn:
        email=conn.execute('SELECT email FROM users WHERE id=%s',(person.user_id,)).fetchone()[0]
    invitation=invite(owner,email=email)
    denied=accept(outsider,invitation)
    assert denied.status_code==403 and error_code(denied)=='invite_identity_mismatch',denied.text
    accepted=accept(person,invitation)
    assert accepted.status_code==200 and accepted.json()['role']=='editor',accepted.text
    assert accept(person,invitation).status_code==200
    assert owner.request('DELETE',path(owner,f'members/{person.user_id}')).status_code==200
    replay=accept(person,invitation)
    assert replay.status_code==404,replay.text
    assert owner.request('DELETE',path(owner,'invites/'+invitation['id'])).status_code==200
    assert accept(person,invitation).status_code==410
    scoped=api_factory(person.user_id,owner.workspace_id)
    assert scoped.request('GET','/v1/projects').status_code==404


def test_expired_invite_and_pending_seat_race_fail_closed(wallet_factory,verification_dsn):
    owner=wallet_factory(plan='team');person=wallet_factory();stepup(owner)
    expired=invite(owner)
    with psycopg.connect(verification_dsn) as conn:
        conn.execute("UPDATE workspace_invites SET expires_at=now()-interval '1 second' WHERE id=%s",(expired['id'],))
    assert accept(person,expired).status_code==410
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses=list(pool.map(lambda _: owner.request('POST',path(owner,'invites'),json={'role':'viewer'}),range(3)))
    assert sorted(r.status_code for r in responses)==[201,201,403],[(r.status_code,r.text) for r in responses]
    assert sum(error_code(r)=='seat_limit' for r in responses if r.status_code==403)==1


def test_free_seat_limit_cannot_be_bypassed_with_pending_invites(wallet_factory):
    owner=wallet_factory(plan='free');stepup(owner)
    response=owner.request('POST',path(owner,'invites'),json={'role':'viewer'})
    assert response.status_code==403 and error_code(response)=='seat_limit',response.text


def test_admin_cannot_promote_self_or_change_owner_and_last_owner_is_protected(wallet_factory,api_factory):
    owner,person=wallet_factory(),wallet_factory();stepup(owner)
    admin,_=member(owner,person,api_factory,'admin');stepup(admin)
    for target,role in [(owner.user_id,'editor'),(admin.user_id,'owner')]:
        denied=admin.request('PATCH',path(owner,'members/'+target),json={'role':role})
        assert denied.status_code==403,denied.text
    assert admin.request('DELETE',path(owner,'members/'+owner.user_id)).status_code==403
    for method,body in [('DELETE',None),('PATCH',{'role':'admin'})]:
        response=owner.request(method,path(owner,'members/'+owner.user_id),**({'json':body} if body else {}))
        assert response.status_code==409 and error_code(response)=='last_owner',response.text


@pytest.mark.parametrize('role',['viewer','billing_manager'])
def test_non_creative_roles_cannot_administer_or_admit(wallet_factory,api_factory,role):
    owner,person=wallet_factory(),wallet_factory();stepup(owner)
    limited,_=member(owner,person,api_factory,role);stepup(limited)
    assert limited.request('GET',path(owner,'members')).status_code==200
    for suffix in ['settings','invites','audit']:
        assert limited.request('GET',path(owner,suffix)).status_code==403
    assert limited.request('PATCH',path(owner,'settings'),json={'name':'unauthorized'}).status_code==403
    project=owner.create_project()
    response=limited.request('POST','/v1/quotes',json={'project_id':project['id'],'capability_id':'text-standard','input':{'prompt':'Private synthetic fixture'},'parameters':{}})
    assert response.status_code==403,response.text


@pytest.mark.parametrize('setting',[{'spend_ceiling':19},{'monthly_spend_ceiling':19},{'per_job_spend_ceiling':19}])
def test_workspace_limits_rechecked_after_quote_without_reservation(wallet_factory,verification_dsn,setting):
    owner=wallet_factory(allowance=100);quote=owner.quote(owner.create_project());stepup(owner)
    before=owner.request('GET','/v1/billing/credits').json()
    changed=owner.request('PATCH',path(owner,'settings'),json=setting)
    assert changed.status_code==200,changed.text
    blocked=owner.submit(quote)
    assert blocked.status_code==429 and error_code(blocked)=='spend_ceiling',blocked.text
    assert owner.request('GET','/v1/jobs').json()['items']==[]
    assert owner.request('GET','/v1/billing/credits').json()==before
    reconcile(verification_dsn,owner.workspace_id)


def test_member_spend_and_role_changes_are_rechecked_at_admission(wallet_factory,api_factory,verification_dsn):
    owner,person=wallet_factory(allowance=100),wallet_factory();stepup(owner)
    editor,_=member(owner,person,api_factory)
    quote=editor.quote(owner.create_project())
    changed=owner.request('PATCH',path(owner,'members/'+editor.user_id),json={'daily_spend_ceiling':19})
    assert changed.status_code==200,changed.text
    blocked=editor.submit(quote)
    assert blocked.status_code==429 and error_code(blocked)=='member_spend_ceiling',blocked.text
    assert owner.request('PATCH',path(owner,'members/'+editor.user_id),json={'daily_spend_ceiling':100,'role':'viewer'}).status_code==200
    assert editor.submit(quote).status_code==403
    reconcile(verification_dsn,owner.workspace_id)


def test_provider_allowlist_changes_apply_to_already_quoted_jobs(wallet_factory):
    owner=wallet_factory(allowance=0,paid=1000);stepup(owner)
    quote=owner.quote(owner.create_project(),next(c for c in owner.capabilities() if c['id']=='external-video'),consent={'provider':'fixture-provider','policy_version':'fixture-consent-v1','accepted':True,'region':'us'})
    assert owner.request('PATCH',path(owner,'settings'),json={'provider_allowlist':[]}).status_code==200
    denied=owner.submit(quote)
    assert denied.status_code==403 and error_code(denied)=='provider_not_allowed',denied.text
    assert owner.request('GET','/v1/billing/credits').json()['held_credits']==0


@pytest.mark.parametrize('body',[{'spend_ceiling':True},{'per_job_spend_ceiling':-1},{'monthly_spend_ceiling':None},{'retention_days':3650},{'name':'   '},{'provider_allowlist':['https://unapproved.test']},{'unexpected':True}])
def test_settings_malformed_or_over_plan_inputs_fail(wallet_factory,body):
    owner=wallet_factory();stepup(owner)
    response=owner.request('PATCH',path(owner,'settings'),json=body)
    assert response.status_code==422,response.text


def test_support_access_is_scoped_redacted_expires_and_does_not_grant_workspace_membership(wallet_factory,verification_dsn):
    owner,operator,outsider=wallet_factory(),wallet_factory(),wallet_factory();stepup(owner);stepup(operator);stepup(outsider)
    with psycopg.connect(verification_dsn) as conn:conn.execute('UPDATE users SET is_staff=true WHERE id=%s',(operator.user_id,))
    created=owner.request('POST',path(owner,'support-grants'),json={'operator_id':operator.user_id,'purpose':'Independent synthetic redacted diagnostics verification','minutes':1})
    assert created.status_code==201,created.text
    endpoint=f'/internal/support/{owner.workspace_id}/diagnostics'
    data=operator.request('GET',endpoint)
    assert data.status_code==200,data.text
    assert data.json()['redacted'] is True and data.json()['prompts_included'] is False and data.json()['media_included'] is False
    assert outsider.request('GET',endpoint).status_code==403
    with psycopg.connect(verification_dsn) as conn:conn.execute('UPDATE users SET is_staff=false WHERE id=%s',(operator.user_id,))
    assert operator.request('GET',endpoint).status_code==403
    with psycopg.connect(verification_dsn) as conn:conn.execute('UPDATE users SET is_staff=true WHERE id=%s',(operator.user_id,))
    assert operator.request('GET','/v1/projects',headers={'X-Workspace-ID':owner.workspace_id}).status_code==404
    with psycopg.connect(verification_dsn) as conn:conn.execute("UPDATE support_grants SET expires_at=now()-interval '1 second' WHERE id=%s",(created.json()['id'],))
    assert operator.request('GET',endpoint).status_code==403
    events=owner.request('GET',path(owner,'audit')).json()['items']
    assert {'support.access_granted','support.diagnostics_viewed'}<={row['action'] for row in events}
    assert owner.request('DELETE',path(owner,'support-grants/'+created.json()['id'])).status_code==200


def test_revoke_other_session_and_logout_all_only_affect_own_identity(wallet_factory,api_factory):
    owner=wallet_factory();other=api_factory(owner.user_id,owner.workspace_id);outsider=wallet_factory();stepup(owner)
    listing=owner.request('GET','/v1/auth/sessions')
    assert listing.status_code==200,listing.text
    foreign=[s for s in listing.json()['items'] if not s['current']]
    assert len(foreign)==1
    assert owner.request('DELETE','/v1/auth/sessions/'+foreign[0]['id']).status_code==200
    assert other.request('GET','/v1/me').status_code==401
    assert owner.request('POST','/v1/auth/logout-all').status_code==200
    assert owner.request('GET','/v1/me').status_code==401
    assert outsider.request('GET','/v1/me').status_code==200


def test_account_export_deletion_and_identity_link_require_stepup_before_external_work(wallet_factory):
    owner=wallet_factory()
    for method,endpoint,body in [('GET','/v1/account/export',None),('DELETE','/v1/account',None),('POST','/v1/auth/oidc/link',{'code':'unused-synthetic-code','code_verifier':'a'*43,'nonce':'independent-long-nonce','redirect_uri':'tulshe://callback','client_id':'unconfigured-client'})]:
        response=owner.request(method,endpoint,**({'json':body} if body else {}))
        assert response.status_code==403 and error_code(response)=='step_up_required',response.text
    assert owner.request('GET','/v1/me').status_code==200
    stepup(owner)
    export=owner.request('GET','/v1/account/export')
    assert export.status_code==200 and export.json()['user']['id']==owner.user_id,export.text
    assert owner.request('DELETE','/v1/account').status_code==200
    assert owner.request('GET','/v1/me').status_code==401


def test_shared_workspace_account_deletion_requires_transfer_then_preserves_remaining_owner(wallet_factory,api_factory):
    owner,person=wallet_factory(),wallet_factory();stepup(owner)
    editor,_=member(owner,person,api_factory)
    project=owner.create_project()
    denied=owner.request('DELETE','/v1/account')
    assert denied.status_code==409 and error_code(denied)=='ownership_transfer_required',denied.text
    assert owner.request('GET','/v1/me').status_code==200
    assert editor.request('GET',f"/v1/projects/{project['id']}").status_code==200
    promoted=owner.request('PATCH',path(owner,'members/'+editor.user_id),json={'role':'owner'})
    assert promoted.status_code==200,promoted.text
    assert owner.request('DELETE','/v1/account').status_code==200
    retained=editor.request('GET',f"/v1/projects/{project['id']}")
    assert retained.status_code==200 and retained.json()['archived'] is False,retained.text
    remaining=editor.request('GET',path(owner,'members')).json()['items']
    assert [m['user_id'] for m in remaining]==[person.user_id]
    assert remaining[0]['role']=='owner'
