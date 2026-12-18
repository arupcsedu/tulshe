"""Whole-operation affordability before any agents; nonce-owned ledger only."""
import pytest
from . import billing,db
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary
from .test_model_lab_production_owned import approved,create


def ceiling(value):
 with db.transaction()as conn:
  conn.execute("UPDATE memberships SET daily_spend_ceiling=%s WHERE workspace_id='workspaceA'AND user_id='operator'",(value,))


def financial_job(maximum,*,charged=None,age_days=0,user='operator'):
 """Real hold/settlement fixture, explicitly no model or inference receipt."""
 ident=db.uid('finance_fixture');quote=db.uid('finance_quote')
 with db.transaction()as conn:
  conn.execute("SELECT id FROM workspaces WHERE id='workspaceA'FOR UPDATE")
  conn.execute("INSERT INTO projects(id,workspace_id,name)VALUES('funding-fixture','workspaceA','Owned financial receipt fixture')ON CONFLICT DO NOTHING")
  payload={'internal_purpose':'owned_financial_fixture','route':'fixture-financial-record','mode':'text'}
  conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at)VALUES(%s,'workspaceA',%s,'funding-fixture',%s,now()+interval '1 hour')",(quote,user,db.jsonb(payload)))
  row=conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits,created_at)VALUES(%s,'workspaceA',%s,'funding-fixture',%s,%s,%s,%s,'queued','reserved',%s,now()-%s*interval '1 day')RETURNING *",
   (ident,user,quote,ident,'a'*64,db.jsonb(payload),maximum,age_days)).fetchone()
  billing.reserve(conn,'workspaceA',ident,maximum)
  if charged is not None:
   billing.settle(conn,row,charged);conn.execute("UPDATE jobs SET state='completed'WHERE id=%s",(ident,))
 return ident


def snapshot():
 with db.transaction()as conn:
  tables=['model_lab_experiments','model_lab_tasks','jobs','quotes','reservations','journals','postings','job_capacity']
  return {'tables':{table:conn.execute('SELECT count(*)n FROM '+table).fetchone()['n']for table in tables},
   'lots':conn.execute('SELECT id,available,held,frozen,expires_at FROM credit_lots ORDER BY id').fetchall()}


def refused(fixture,status,code):
 before=snapshot();response=create(fixture)
 assert response.status_code==status,response.text
 assert response.json()['detail']['code']==code
 assert snapshot()==before,'Refusal created a parent, job, quote, reservation, journal or hold'
 return response


@pytest.mark.parametrize('approved',[{'budget':630}],indirect=True)
def test_member_cannot_begin_when_full_frozen_budget_exceeds_ceiling(approved):
 ceiling(629);refused(approved,429,'member_spend_ceiling')


@pytest.mark.parametrize('approved',[{'budget':630}],indirect=True)
@pytest.mark.parametrize('kind',['settled','held'])
def test_member_remaining_budget_counts_prior_charges_and_active_holds(approved,kind):
 financial_job(100,charged=100 if kind=='settled'else None)
 ceiling(729);refused(approved,429,'member_spend_ceiling')


@pytest.mark.parametrize('approved',[{'budget':630}],indirect=True)
@pytest.mark.parametrize('kind',['refunded','previous_day','other_member'])
def test_member_budget_excludes_refunds_old_day_and_another_member(approved,kind):
 financial_job(100,charged=0 if kind=='refunded'else 100,age_days=2 if kind=='previous_day'else 0,user='owner'if kind=='other_member'else'operator')
 ceiling(630);response=create(approved);assert response.status_code==201,response.text


@pytest.mark.parametrize('approved',[{'budget':630,'credits':629}],indirect=True)
def test_wallet_shortfall_refuses_before_parent_or_first_agent(approved):
 refused(approved,402,'insufficient_credits')


@pytest.mark.parametrize('approved',[{'budget':630}],indirect=True)
@pytest.mark.parametrize('kind',['expired','frozen'])
def test_ineligible_credit_lots_cannot_fund_operation(approved,kind):
 with db.transaction()as conn:
  if kind=='expired':conn.execute("UPDATE credit_lots SET expires_at=now()-interval '1 second'WHERE workspace_id='workspaceA'")
  else:conn.execute("UPDATE credit_lots SET frozen=true WHERE workspace_id='workspaceA'")
 refused(approved,402,'insufficient_credits')


@pytest.mark.parametrize('approved',[{'budget':630,'credits':1000}],indirect=True)
def test_exact_available_balance_does_not_subtract_existing_holds_twice(approved):
 financial_job(370);ceiling(1000)
 with db.transaction()as conn:
  conn.execute("UPDATE workspaces SET per_job_spend_ceiling=500 WHERE id='workspaceA'")
  assert billing.credits(conn,'workspaceA','creator')['available_credits']==630
 response=create(approved);assert response.status_code==201,response.text
 with db.transaction()as conn:
  assert conn.execute("SELECT coalesce(sum(held),0)n FROM credit_lots WHERE workspace_id='workspaceA'").fetchone()['n']==370
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==1,'Metadata admission must not create extra jobs or reserve parent escrow'


@pytest.mark.parametrize('approved',[{'budget':630}],indirect=True)
@pytest.mark.parametrize('kind',['daily','monthly','per_child'])
def test_workspace_spending_controls_are_checked_before_agent_work(approved,kind):
 with db.transaction()as conn:
  field={'daily':'spend_ceiling','monthly':'monthly_spend_ceiling','per_child':'per_job_spend_ceiling'}[kind]
  conn.execute('UPDATE workspaces SET '+field+"=%s WHERE id='workspaceA'",(224 if kind=='per_child'else 629,))
 refused(approved,429,'spend_ceiling')


@pytest.mark.parametrize('approved',[{'budget':630,'credits':630}],indirect=True)
def test_lost_ack_recovers_original_parent_even_after_balance_changes(approved):
 first=create(approved);assert first.status_code==201
 financial_job(630,charged=630)
 before=snapshot();replay=create(approved)
 assert replay.status_code==201 and replay.json()['id']==first.json()['id']
 assert snapshot()==before
 response=create(approved,key='fresh-unfunded-request')
 assert response.status_code==402 and response.json()['detail']['code']=='insufficient_credits'
