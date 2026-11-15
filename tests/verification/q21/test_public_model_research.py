"""One explicit bounded Wikipedia/local-model staging job; no paid calls."""
import hashlib,json,os,time
from pathlib import Path
from urllib.parse import urlsplit
import psycopg
from psycopg.rows import dict_row
import pytest
from services.research.model import component_pins,verify_selections
from q0.test_ledger_integration import reconcile

pytestmark=pytest.mark.skipif(os.getenv('TULSHE_VERIFY_LIVE_RESEARCH')!='1',reason='Explicit bounded approved public Wikipedia/local-model execution required')


def test_public_model_research_retains_exact_sources_pins_usage_and_durable_attempt_budget(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=1000);cap=next(row for row in owner.capabilities() if row['id']=='research-model-brief')
    assert cap['available'] and cap['qualified'] is False and cap['research_model_pins']==component_pins()
    body={'project_id':owner.create_project()['id'],'capability_id':cap['id'],'mode_group':'research','task_type':'research','selection':'explicit','difficulty':'standard','input':{'prompt':'How do solar panels generate electricity?'},'parameters':{'max_searches':1,'max_pages':2}}
    quoted=owner.request('POST','/v1/quotes',json=body);assert quoted.status_code==201,quoted.text
    quote=quoted.json();assert quote['research_model_pins']==component_pins() and quote['data_handling_terms']==cap['data_handling_terms'] and quote['partial_terms']==cap['partial_terms']
    key='q21-research-'+quote['id'];one=owner.submit(quote,key);two=owner.submit(quote,key)
    assert one.status_code==two.status_code==202 and one.json()['id']==two.json()['id']
    ident=one.json()['id'];started=time.monotonic();deadline=started+180
    while time.monotonic()<deadline:
        response=owner.request('GET','/v1/jobs/'+ident);assert response.status_code==200,response.text
        job=response.json()
        if job['state'] in {'completed','partial','failed','cancelled'}:break
        time.sleep(.2)
    assert job['state']=='partial',job
    result=job['result'];report=result['report'];usage=result['usage']
    assert report['coverage']=='partial' and report['qualification']['qualified'] is False and report['qualification']['human_audited'] is False
    assert report['component_pins']==quote['research_model_pins']
    assert report['claims'] and report['sources'] and report['budget']['searches_used']<=1 and report['budget']['pages_used']<=2
    assert report['audit']['paid_upstream_calls']==0
    for source in report['sources']:
        assert urlsplit(source['url']).hostname=='en.wikipedia.org' and urlsplit(source['version_url']).hostname=='en.wikipedia.org'
        assert source['revision'].isdigit() and source['digest']==hashlib.sha256(source['passage'].encode()).hexdigest()
    checked,rejected=verify_selections([{'source_id':claim['source_ids'][0],'quote':claim['text']} for claim in report['claims']],report['sources'])
    assert rejected==0 and len(checked)==len(report['claims'])
    assert len(report['model_stages'])==2 and all(stage['state']=='completed' for stage in report['model_stages'])
    assert usage['authoritative'] is True and usage['total_tokens']==usage['input_tokens']+usage['output_tokens']
    assert usage['input_tokens']==sum(stage['usage']['input_tokens'] for stage in report['model_stages'])
    with psycopg.connect(verification_dsn,row_factory=dict_row) as conn:
        stages=conn.execute('SELECT * FROM research_stages WHERE job_id=%s',(ident,)).fetchall();assert len(stages)==2
        assert all(stage['state']=='completed' and stage['pins']==quote['research_model_pins'] for stage in stages)
        assert all('solar' not in str(stage['result_ciphertext']).lower() for stage in stages)
        attempts=conn.execute('SELECT * FROM research_tool_budgets WHERE job_id=%s',(ident,)).fetchall()
        assert all(0<=row['used']<=row['ceiling'] for row in attempts)
        assert next(row['used'] for row in attempts if row['kind']=='search')==1
    assert job['charged_credits']==quote['max_credits']==80 and job['released_credits']==0
    other=wallet_factory();assert other.request('GET','/v1/jobs/'+ident).status_code==404
    reconcile(verification_dsn,owner.workspace_id)
    folder=os.getenv('TULSHE_VERIFY_EVIDENCE_DIR')
    if folder:
        out=Path(folder);out.mkdir(parents=True,exist_ok=True)
        (out/'public-model-research.json').write_text(json.dumps({'synthetic_public_question':True,'quote':quote,'job_id':ident,'report':report,'usage':usage,'charged_credits':job['charged_credits'],'wall_seconds':time.monotonic()-started,'independent_exact_source_verification':True,'scope':'One narrow Wikipedia partial report; no human support/material-coverage,full-web,entailment,quality,SLO or load qualification.'},indent=2)+'\n')
