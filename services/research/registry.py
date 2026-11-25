"""Explicit, narrow no-cost retrieval profile; no arbitrary web/model claim."""
import os
from .report import LIVE_RELEASE
DATA_HANDLING_TERMS = ('The question (up to 512 characters) is sent to English Wikipedia. No workspace files are sent. '
                       'Results are captured Wikipedia summaries, not full-web research or independent corroboration.')
def capabilities(plan,retention_days,*,enabled=None):
 if enabled is None:enabled=os.getenv('TULSHE_RESEARCH_ENABLED')=='1' and os.getenv('TULSHE_RESEARCH_PROFILE')=='wikipedia'
 result=[]
 for ident,mode,label,price,searches,pages in [('research-live-brief','research_brief','Wikipedia Brief · live read-only',80,12,10),('research-live-deep','deep_research','Wikipedia Deep · live read-only',350,60,20)]:
  entitled=plan!='free' or mode=='research_brief';available=enabled and entitled
  result.append({'id':ident,'name':label,'label':label,'mode':mode,'model_id':'wikipedia-summary-extractive','route':'wikipedia-readonly','release_id':LIVE_RELEASE,'price_credits':price,
                 'readiness':'dev_ready' if enabled else 'blocked','qualified':False,'environment_profile':'live-read-only','available':available,
                 'unavailable_code':None if available else 'route_unavailable' if not enabled else 'entitlement_required',
                 'unavailable_reason':None if available else 'The explicit Wikipedia read-only profile is disabled.' if not enabled else 'A paid plan is required.',
                 'languages':['en'],'inputs':['text'],'outputs':['report'],'supports_reference_images':False,
                 'limits':{'max_searches':searches,'max_pages':pages,'max_output_tokens':6000 if mode=='deep_research' else 2500},
                 'parameters':{'max_searches':{'type':'integer','minimum':1,'maximum':searches,'default':searches,'title':'Search budget'},'max_pages':{'type':'integer','minimum':1,'maximum':pages,'default':pages,'title':'Page budget'}},
                 'external':False,'paid_only':mode=='deep_research','retention_days':retention_days,'provider':None,'provider_details':{},
                 'source_scope':'English Wikipedia summaries only','data_handling_terms':DATA_HANDLING_TERMS,
                 'price_scope':'provisional local engineering price; no paid search API','license':'Captured Wikipedia text: CC-BY-SA-4.0; Wikipedia contributors'})
 return result

def model_capabilities(plan,retention_days,*,enabled=None):
 """Explicit staging options. Auto/default routing retains its current profile."""
 from .model import MODEL_PIN,PIPELINE_RELEASE,component_pins,DATA_HANDLING_TERMS as MODEL_TERMS,PARTIAL_TERMS
 from services.workers.retrieval.client import status as retrieval_status
 from services.workers import text_registry
 if enabled is None:
  enabled=os.getenv('TULSHE_RESEARCH_MODEL_ENABLED')=='1'
  if enabled:
   try:
    import httpx
    cfg=text_registry.configuration('research');secret=text_registry.token('research')
    enabled=all(cfg.get(key if key!='runtime_image_digest' else 'image_digest')==value for key,value in MODEL_PIN.items()) and len(secret)>=32 and bool(retrieval_status())
    if enabled:
     with httpx.Client(timeout=.35,trust_env=False,follow_redirects=False) as client:response=client.get(cfg['base_url']+'/v1/models',headers={'Authorization':'Bearer '+secret})
     enabled=response.status_code==200 and any(row.get('id')==MODEL_PIN['model_id'] for row in response.json().get('data',[]))
   except Exception:enabled=False
 result=[]
 for ident,mode,label,price,searches,pages in [('research-model-brief','research_brief','Wikipedia Brief · local AI',80,12,10),('research-model-deep','deep_research','Wikipedia Deep · local AI',350,60,20)]:
  entitled=plan!='free' or mode=='research_brief';available=bool(enabled and entitled)
  result.append({'id':ident,'name':label,'label':label,'mode':mode,'model_id':MODEL_PIN['model_id'],'route':'wikipedia-qwen38-research','release_id':PIPELINE_RELEASE,
   'price_credits':price,'readiness':'dev_ready' if enabled else 'blocked','qualified':False,'environment_profile':'research-staging','available':available,
   'unavailable_code':None if available else 'route_unavailable' if not enabled else 'entitlement_required',
   'unavailable_reason':None if available else 'The explicit pinned Wikipedia AI profile is disabled or unhealthy.' if not enabled else 'A paid plan is required.',
   'languages':['en'],'inputs':['text'],'outputs':['report'],'supports_reference_images':False,
   'limits':{'max_searches':searches,'max_pages':pages,'max_tokens':32000 if mode=='deep_research' else 12000,'max_model_calls':2,'max_model_input_tokens':16000,'max_model_output_tokens':1024,'max_embedding_inputs':21,'max_rerank_pairs':20,'max_output_tokens':6000 if mode=='deep_research' else 2500},
   'parameters':{'max_searches':{'type':'integer','minimum':1,'maximum':searches,'default':searches,'title':'Search budget'},'max_pages':{'type':'integer','minimum':1,'maximum':pages,'default':pages,'title':'Page budget'}},
   'research_model_pins':component_pins(),'external':False,'paid_only':mode=='deep_research','retention_days':retention_days,'provider':None,'provider_details':{},
   'source_scope':'English Wikipedia summaries only','data_handling_terms':MODEL_TERMS,'partial_terms':PARTIAL_TERMS,
   'price_scope':'provisional local engineering price; zero charge without verified usable findings; no paid search API','license':'Models: Apache-2.0; captured Wikipedia text: CC-BY-SA-4.0; Wikipedia contributors'})
 return result
