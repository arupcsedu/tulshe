"""Explicit, narrow no-cost retrieval profile; no arbitrary web/model claim."""
import os
DATA_HANDLING_TERMS = ('The question (up to 512 characters) is sent to English Wikipedia. No workspace files are sent. '
                       'Results are captured Wikipedia summaries, not full-web research or independent corroboration.')
def capabilities(plan,retention_days,*,enabled=None):
 if enabled is None:enabled=os.getenv('TULSHE_RESEARCH_ENABLED')=='1' and os.getenv('TULSHE_RESEARCH_PROFILE')=='wikipedia'
 result=[]
 for ident,mode,label,price,searches,pages in [('research-live-brief','research_brief','Wikipedia Brief · live read-only',80,12,10),('research-live-deep','deep_research','Wikipedia Deep · live read-only',350,60,20)]:
  entitled=plan!='free' or mode=='research_brief';available=enabled and entitled
  result.append({'id':ident,'name':label,'label':label,'mode':mode,'model_id':'wikipedia-summary-extractive','route':'wikipedia-readonly','release_id':'wikipedia-research-v1','price_credits':price,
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
