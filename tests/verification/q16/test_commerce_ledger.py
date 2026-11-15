"""Canonical purchase reducers on PostgreSQL; official transports remain mocked."""
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import hashlib
from uuid import uuid4
from fastapi import HTTPException
import psycopg
from psycopg.rows import dict_row
import pytest
from services.api import commerce
from services.api.payment_channels import CanonicalPurchase,owner_token
from q0.test_ledger_integration import reconcile


@pytest.fixture(autouse=True)
def configured_postgres(verification_dsn,monkeypatch):
    from services.api import config
    monkeypatch.setattr(config,'DATABASE_URL',verification_dsn)


def canonical(owner,product='pack_1000',**changes):
    current=datetime.now(timezone.utc)
    fields={'channel':'stripe','transaction_id':'qa-channel-'+uuid4().hex,'subscription_id':None,'product_id':product,'owner_token':owner_token(owner.user_id,owner.workspace_id),'state':'verified','amount_minor':1000 if product=='pack_1000' else 1999,'currency':'USD'}
    if product.startswith('plan_'):fields.update(subscription_id='qa-subscription-'+uuid4().hex,period_start=(current-timedelta(days=1)).isoformat(),period_end=(current+timedelta(days=29)).isoformat())
    return CanonicalPurchase(**{**fields,**changes})


def apply(owner,dsn,value,reference_hash=None):
    with psycopg.connect(dsn,row_factory=dict_row) as conn:
        workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s FOR UPDATE',(owner.workspace_id,)).fetchone()
        return commerce.apply_canonical(conn,workspace,{'user_id':owner.user_id},value,reference_hash)


def balance(owner):
    response=owner.request('GET','/v1/billing/credits');assert response.status_code==200,response.text
    return response.json()


def test_verified_grace_verified_cycle_accepts_repeated_snapshot_once_per_transition(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=0,paid=0);value=canonical(owner,'plan_creator')
    for state in ['verified','grace','verified']:
        assert apply(owner,verification_dsn,replace(value,state=state))['status']==state
    assert apply(owner,verification_dsn,value)['status']=='verified'
    assert balance(owner)['allowance_credits']==4000
    with psycopg.connect(verification_dsn) as conn:
        assert conn.execute('SELECT version FROM purchases WHERE transaction_id=%s',('stripe:'+value.transaction_id,)).fetchone()[0]==3
        assert conn.execute('SELECT count(*) FROM channel_observations WHERE transaction_id=%s',('stripe:'+value.transaction_id,)).fetchone()[0]==3
        assert conn.execute('SELECT count(*) FROM credit_lots WHERE origin=%s',('purchase:stripe:'+value.transaction_id,)).fetchone()[0]==1
    reconcile(verification_dsn,owner.workspace_id)


def test_repeated_partial_refund_restore_refund_cycle_has_matching_new_postings(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=0,paid=0);value=canonical(owner)
    apply(owner,verification_dsn,value);assert balance(owner)['paid_credits']==1000
    for refund,wanted in [(250,750),(0,1000),(250,750),(500,500),(0,1000)]:
        changed=replace(value,refunded_minor=refund,revocation_milli_percent=refund*100)
        apply(owner,verification_dsn,changed)
        assert balance(owner)['paid_credits']==wanted
        reconcile(verification_dsn,owner.workspace_id)
    with psycopg.connect(verification_dsn) as conn:
        assert conn.execute('SELECT sum(amount_minor) FROM fiat_events WHERE transaction_id=%s',('stripe:'+value.transaction_id,)).fetchone()[0]==1000


def test_full_refund_then_canonical_reversal_restores_only_unconsumed_original_credits(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=0,paid=0);value=canonical(owner);apply(owner,verification_dsn,value)
    # A real public fixture job consumes20 original paid credits before refund.
    cap=next(c for c in owner.capabilities() if c['id']=='text-standard')
    quote=owner.quote(owner.create_project(),cap);sent=owner.submit(quote);assert sent.status_code==202,sent.text
    from q13.test_editor import wait_terminal
    assert wait_terminal(owner,sent.json()['id'])['state']=='completed'
    assert balance(owner)['paid_credits']==980
    refunded=replace(value,state='refunded',refunded_minor=1000,revocation_milli_percent=100000)
    apply(owner,verification_dsn,refunded);assert balance(owner)['paid_credits']==0
    apply(owner,verification_dsn,value);assert balance(owner)['paid_credits']==980
    reconcile(verification_dsn,owner.workspace_id)
    with psycopg.connect(verification_dsn) as conn:
        assert conn.execute('SELECT sum(amount_minor) FROM fiat_events WHERE transaction_id=%s',('stripe:'+value.transaction_id,)).fetchone()[0]==1000


def test_same_product_subscription_references_remain_independently_bound_and_encrypted(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=0,paid=0);refs=['cs_test_qa_'+uuid4().hex for _ in range(2)];links=[]
    with psycopg.connect(verification_dsn,row_factory=dict_row) as conn:
        workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s FOR UPDATE',(owner.workspace_id,)).fetchone()
        for ref in refs:links.append(commerce.bind(conn,'stripe',ref,workspace,{'user_id':owner.user_id},'plan_creator'))
    values=[canonical(owner,'plan_creator') for _ in refs]
    apply(owner,verification_dsn,values[0],links[0]['reference_hash'])
    with psycopg.connect(verification_dsn) as conn:
        assert conn.execute('SELECT subscription_id FROM channel_links WHERE reference_hash=%s',(links[1]['reference_hash'],)).fetchone()[0] is None
    apply(owner,verification_dsn,values[1],links[1]['reference_hash'])
    with psycopg.connect(verification_dsn,row_factory=dict_row) as conn:
        for ref,link,value in zip(refs,links,values):
            row=conn.execute('SELECT * FROM channel_links WHERE reference_hash=%s',(link['reference_hash'],)).fetchone()
            assert row['subscription_id']==value.subscription_id
            assert row['reference_hash']==hashlib.sha256(ref.encode()).hexdigest() and ref not in row['reference_ciphertext']
            assert commerce.cipher().decrypt(row['reference_ciphertext'].encode()).decode()==ref


def test_canonical_owner_token_and_reference_cannot_transfer_between_accounts(wallet_factory,verification_dsn):
    owner,other=wallet_factory(allowance=0),wallet_factory(allowance=1);value=canonical(owner)
    with pytest.raises(HTTPException) as error:apply(other,verification_dsn,value)
    assert error.value.status_code==409
    apply(owner,verification_dsn,value)
    with pytest.raises(HTTPException) as error:apply(other,verification_dsn,replace(value,owner_token=owner_token(other.user_id,other.workspace_id)))
    assert error.value.status_code==409
    assert balance(other)['available_credits']==1
    reconcile(verification_dsn,owner.workspace_id);reconcile(verification_dsn,other.workspace_id)


def test_unknown_play_fiat_grants_verified_entitlement_without_fabricated_sales(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=0,paid=0);value=canonical(owner,channel='google',amount_minor=None,currency=None,fiat_verified=False)
    result=apply(owner,verification_dsn,value)
    assert result['fiat_verified'] is False and result['status']=='verified'
    assert balance(owner)['paid_credits']==1000
    with psycopg.connect(verification_dsn) as conn:
        assert conn.execute('SELECT count(*) FROM fiat_events WHERE transaction_id=%s',('google:'+value.transaction_id,)).fetchone()[0]==0
    reconcile(verification_dsn,owner.workspace_id)


def test_cancel_at_period_end_preserves_plan_until_expiry_then_downgrades(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=0,paid=0);value=canonical(owner,'plan_creator',cancel_at_period_end=True)
    result=apply(owner,verification_dsn,value);assert result['cancel_at_period_end'] is True
    assert balance(owner)['plan']=='creator'
    with psycopg.connect(verification_dsn) as conn:
        conn.execute("UPDATE purchases SET period_end=now()-interval '1 second' WHERE transaction_id=%s",('stripe:'+value.transaction_id,))
        conn.execute("UPDATE credit_lots SET expires_at=now()-interval '1 second' WHERE origin=%s",('purchase:stripe:'+value.transaction_id,))
    current=balance(owner);assert current['plan']=='free' and current['allowance_credits']==0
    reconcile(verification_dsn,owner.workspace_id)
