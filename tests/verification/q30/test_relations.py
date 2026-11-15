"""Independent bounded source comparisons and follow-ups; injected HTTP/models only."""
from copy import deepcopy
import hashlib,json
import httpx
import pytest
from services.research import model,relations
from services.research.engine import ResearchError,verify_report
from services.research.live import run_live_research


def source(ident,text):return {'id':'wiki_en_'+str(ident),'url':'https://en.wikipedia.org/wiki/Independent_'+str(ident),'passage':text,'digest':hashlib.sha256(text.encode()).hexdigest(),'conflict':False}

def report():
    sources=[source(1,'Boreal Hall was founded in 1900. This separate passage is not about the founding date.'),source(2,'Boreal Hall was founded in 1901. Another independently captured synthetic passage.')]
    claims=[{'id':'c1','source_ids':[sources[0]['id']],'text':sources[0]['passage'],'supported':True,'conflict':False}]
    return {'sources':sources,'claims':claims,'component_pins':model.component_pins(),'evidence_relations':relations.annotate(sources,claims)}

@pytest.mark.parametrize('tamper',['source_id','source_digest','quote','value','kind','independent','claim_flag','source_flag','missing_comparisons'])
def test_v2_source_pair_or_display_flag_tampering_cannot_downgrade_to_legacy(tamper):
    value=report();verify_report(value,allowed_hosts={'en.wikipedia.org'})
    if tamper=='missing_comparisons':del value['evidence_relations'];value['claims'][0]['conflict']=False
    elif tamper=='claim_flag':value['claims'][0]['conflict']=False
    elif tamper=='source_flag':value['sources'][0]['conflict']=False
    elif tamper in {'kind','independent'}:value['evidence_relations'][0][tamper]='source_agreement' if tamper=='kind' else True
    else:value['evidence_relations'][0]['evidence'][0][tamper]='fabricated'
    with pytest.raises(ResearchError) as error:verify_report(value,allowed_hosts={'en.wikipedia.org'})
    assert error.value.code=='EVIDENCE_RELATION_INTEGRITY'


def test_true_legacy_report_is_accepted_but_trusted_v2_policy_requires_comparisons():
    value=report();del value['component_pins'];del value['evidence_relations']
    verify_report(value,allowed_hosts={'en.wikipedia.org'})
    with pytest.raises(ResearchError):verify_report(value,allowed_hosts={'en.wikipedia.org'},source_relation_policy=relations.VERSION)

@pytest.mark.parametrize('other',[
    'Boreal Hall has a capacity of 2000 seats as of 2021. Changed date.',
    'Other Hall has a capacity of 2000 seats as of 2020. Changed entity.',
    'Boreal Hall has a capacity of 2000 people as of 2020. Changed units.',
])
def test_different_dates_entities_or_units_are_not_synthetic_conflicts(other):
    one=source(1,'Boreal Hall has a capacity of 1,000 seats as of 2020. Initial record.')
    assert relations.analyze([one,source(2,other)])==[]


def test_numeric_format_agreement_mirrors_and_unrelated_selected_text_never_manufacture_independence():
    one=source(1,'Boreal Hall has a capacity of 1,000.00 seats as of 2020. First page.')
    two=source(2,'Boreal Hall has a capacity of 1000 seats as of 2020. Second page.')
    pair=relations.analyze([one,two]);assert len(pair)==1 and pair[0]['kind']=='source_agreement'
    assert pair[0]['independent'] is False and pair[0]['status']=='same-publisher-only'
    assert relations.analyze([one,source(3,one['passage'])])==[]
    value=report();value['claims'][0]['text']='This separate passage is not about the founding date.'
    value['evidence_relations']=relations.annotate(value['sources'],value['claims'])
    assert value['sources'][0]['conflict'] is True and value['claims'][0]['conflict'] is False
    verify_report(value,allowed_hosts={'en.wikipedia.org'})


def test_source_fact_and_pair_work_are_bounded_and_corrupt_bytes_are_excluded():
    rows=[source(i,f'Boreal Hall was founded in {1900+i}. Synthetic distinct page {i}.') for i in range(40)]
    pairs=relations.analyze(rows);assert len(pairs)==32
    assert all(int(fact['source_id'].rsplit('_',1)[1])<20 for pair in pairs for fact in pair['evidence'])
    many=source(1,' '.join(f'Boreal Hall was founded in {1900+i}.' for i in range(40)))
    assert len(relations.facts(many))==12
    many['digest']='0'*64;assert relations.facts(many)==[]


def workflow(*,mode='research_brief',limits=None,cancel_after_first=False,monkeypatch=None,cancel_at_prepared=False):
    stopped=[False];requests=[];model_calls=[];searches=[0]
    def handle(request):
        requests.append(request)
        if request.url.path=='/w/api.php':
            searches[0]+=1;ids=[1,2] if searches[0]==1 else [searches[0]+1]
            return httpx.Response(200,json={'query':{'search':[{'pageid':i,'title':'Independent_'+str(i)} for i in ids]}})
        ident=int(request.url.path.rsplit('_',1)[1]);year=1901 if ident==2 else 1900
        return httpx.Response(200,json={'pageid':ident,'revision':ident+100,'extract':f'Boreal Hall was founded in {year}. Independent synthetic evidence page {ident}.','content_urls':{'desktop':{'page':'https://en.wikipedia.org/wiki/Independent_'+str(ident)}}})
    def retrieve(*args,**kwargs):
        result=run_live_research(*args,**kwargs,_transport=httpx.MockTransport(handle),_resolver=lambda host:None)
        if cancel_after_first:stopped[0]=True
        return result
    def generate(prompt,parameters,**kwargs):
        model_calls.append(kwargs['request_id'])
        value={'queries':['Boreal Hall archive','Boreal Hall building','Boreal Hall chronology'][:4 if mode=='deep_research' else 2]} if kwargs['request_id'].endswith(':plan') else {'findings':[{'source_id':'wiki_en_1','quote':'Boreal Hall was founded in 1900.'},{'source_id':'wiki_en_2','quote':'Boreal Hall was founded in 1901.'}]}
        return {'text':json.dumps(value),'usage':{'authoritative':True,'input_tokens':7,'output_tokens':5}}
    if cancel_at_prepared:
        original=model.checked_plan
        def validate(value,maximum):
            result=original(value,maximum)
            if maximum==1:stopped[0]=True
            return result
        monkeypatch.setattr(model,'checked_plan',validate)
    def embed(values,**kwargs):return {'vectors':[[1.]+[0.]*1023 for _ in values],'usage':{'input_tokens':len(values),'inputs':len(values)}}
    def rerank(query,docs,**kwargs):return {'scores':[.5]*len(docs),'usage':{'input_tokens':len(docs),'pairs':len(docs)}}
    value=model.run_model_research('Boreal Hall founding year',mode,limits,job_id='independent-source-relations',workspace_id='synthetic-isolated',cancelled=lambda:stopped[0],_retrieve=retrieve,_generate=generate,_embed=embed,_rerank=rerank)
    return value,requests,model_calls

@pytest.mark.parametrize('mode,count',[('research_brief',2),('deep_research',4)])
def test_evidence_triggered_rounds_stop_at_route_ceiling_with_no_third_model_stage(mode,count):
    value,requests,calls=workflow(mode=mode)
    executed=[request.url.params['srsearch'] for request in requests if request.url.path=='/w/api.php']
    assert value['plan']['search_queries']==executed and len(executed)==count
    assert len(value['plan']['followups'])==count-1 and len(calls)==2
    assert value['plan']['followups'][0]['trigger']=='possible_source_discrepancy'
    assert value['plan']['followups'][0]['trigger_relation_ids']
    assert value['qualification']['independent_corroboration'] is False and value['coverage']=='partial'
    assert all(request.method=='GET' and request.url.host=='en.wikipedia.org' for request in requests)
    verify_report(value,allowed_hosts={'en.wikipedia.org'},source_relation_policy=relations.VERSION)

@pytest.mark.parametrize('limits',[{'searches':1},{'pages':2}])
def test_exhausted_search_or_page_budget_prevents_a_followup(limits):
    value,requests,calls=workflow(limits=limits)
    assert len([r for r in requests if r.url.path=='/w/api.php'])==1
    assert value['plan']['followups']==[] and value['budget']['searches_used']==1 and len(calls)==2


def test_cancellation_after_capture_stops_downstream_calls():
    value,requests,calls=workflow(cancel_after_first=True)
    assert len(calls)==1 and value['plan']['followups']==[] and value['retrieval_usage']==[]
    assert len([r for r in requests if r.url.path=='/w/api.php'])==1


def test_cancelled_prepared_followup_is_not_reported_as_an_executed_search(monkeypatch):
    value,requests,calls=workflow(cancel_at_prepared=True,monkeypatch=monkeypatch)
    executed=[r.url.params['srsearch'] for r in requests if r.url.path=='/w/api.php']
    assert len(executed)==1 and len(calls)==1
    assert value['plan']['search_queries']==executed
