import copy,json,unittest
import httpx
from .engine import ResearchError,verify_report
from .live import run_live_research
from .model import run_model_research,component_pins,verify_selections
from services.workers.retrieval.runtime import RetrievalError

PASSAGE='Solar panels convert sunlight into electricity. They use photovoltaic cells.'
class ModelResearchTests(unittest.TestCase):
 def fixture(self,outputs=None):
  calls=[];requests=[];vectors=[1.]+[0.]*1023
  def handle(req):
   requests.append(req)
   if req.url.path=='/w/api.php':return httpx.Response(200,json={'query':{'search':[{'pageid':1,'title':'Solar panel'}]}})
   return httpx.Response(200,json={'pageid':1,'revision':42,'extract':PASSAGE,'content_urls':{'desktop':{'page':'https://en.wikipedia.org/wiki/Solar_panel'}}})
  def retrieve(*args,**kwargs):return run_live_research(*args,**kwargs,_transport=httpx.MockTransport(handle),_resolver=lambda h:None)
  def generate(prompt,parameters,**kwargs):
   calls.append(kwargs['request_id']);stage='plan' if kwargs['request_id'].endswith(':plan') else 'synthesis'
   value={'queries':['photovoltaic cell']} if stage=='plan' else {'findings':[{'source_id':'wiki_en_1','quote':'Solar panels convert sunlight into electricity.'}]}
   if outputs and stage in outputs:value=outputs[stage]
   return {'text':json.dumps(value) if not isinstance(value,str) else value,'usage':{'input_tokens':100,'output_tokens':40,'authoritative':True},'completion_seconds':.1}
  def embed(values,**kwargs):return {'vectors':[vectors for _ in values],'usage':{'input_tokens':len(values)*10,'inputs':len(values)}}
  def rerank(query,docs,**kwargs):return {'scores':[.9]*len(docs),'usage':{'input_tokens':len(docs)*20,'pairs':len(docs)}}
  return {'_generate':generate,'_retrieve':retrieve,'_embed':embed,'_rerank':rerank},calls,requests
 def run_report(self,**kwargs):
  fixture,calls,requests=self.fixture();return run_model_research('solar panels',job_id='test-job',workspace_id='a',**fixture,**kwargs),calls,requests
 def test_verified_models_are_scoped_partial_with_actual_stage_usage(self):
  report,calls,requests=self.run_report();verify_report(report,allowed_hosts={'en.wikipedia.org'})
  self.assertEqual(len(calls),2);self.assertEqual(report['coverage'],'partial');self.assertEqual(report['claims'][0]['text'],'Solar panels convert sunlight into electricity.')
  self.assertTrue(report['qualification']['llm_synthesis']);self.assertFalse(report['qualification']['human_audited']);self.assertEqual(report['budget']['searches_used'],2)
  self.assertEqual(report['model_stages'][0]['usage']['total_tokens'],140)
  self.assertEqual(report['component_pins'],component_pins());self.assertEqual(len(report['retrieval_usage']),3)
 def test_unknown_citations_and_paraphrases_are_omitted(self):
  outputs={'synthesis':{'findings':[{'source_id':'wiki_en_999','quote':'A fabricated solar quotation.'},{'source_id':'wiki_en_1','quote':'Photovoltaic panels power every city.'}]}}
  fixture,calls,_=self.fixture(outputs);report=run_model_research('solar',job_id='bad-selection',workspace_id='a',**fixture)
  self.assertEqual(report['audit']['rejected_model_findings'],2);self.assertFalse(report['qualification']['llm_synthesis']);self.assertEqual(report['claims'][0]['text'],PASSAGE)
  verify_report(report,allowed_hosts={'en.wikipedia.org'})
 def test_untrusted_query_cannot_send_urls_or_gain_tools(self):
  fixture,calls,requests=self.fixture({'plan':{'queries':['https://169.254.169.254/latest/meta-data/']}})
  report=run_model_research('solar',job_id='bad-plan',workspace_id='a',**fixture)
  self.assertEqual(report['plan']['search_queries'],['solar']);self.assertEqual(report['model_stages'][0]['state'],'rejected')
  self.assertTrue(all(req.url.host=='en.wikipedia.org' and req.method=='GET' for req in requests))
 def test_completed_checkpoint_recovers_without_model_reinference(self):
  fixture,calls,_=self.fixture();saved={}
  def intent(stage,request_hash,pins):return {'state':'completed',**saved[stage]} if stage in saved else {'state':'new'}
  def complete(stage,request_hash,pins,result,usage):saved[stage]={'result':result,'usage':usage}
  for _ in range(2):report=run_model_research('solar',job_id='durable',workspace_id='a',model_intent=intent,model_result=complete,**fixture)
  self.assertEqual(len(calls),2);self.assertTrue(all(row['state']=='checkpoint_recovered' for row in report['model_stages']))
 def test_uncertain_does_not_retry_and_conflicts_abort(self):
  class Uncertain(RuntimeError):code='STAGE_UNCERTAIN'
  fixture,calls,_=self.fixture()
  def intent(*args):raise Uncertain()
  report=run_model_research('solar',job_id='uncertain',workspace_id='a',model_intent=intent,model_result=lambda *a:None,**fixture)
  self.assertEqual(calls,[]);self.assertEqual(report['coverage'],'partial');self.assertTrue(report['claims'])
  def conflict(*args):raise RuntimeError('changed accepted pins')
  with self.assertRaises(RuntimeError):run_model_research('solar',job_id='conflict',workspace_id='a',model_intent=conflict,model_result=lambda *a:None,**fixture)
 def test_durable_tool_budget_counts_failed_attempts(self):
  counts={};caps={'search':1,'page':1,'evidence_unit':100,'embedding_input':0,'rerank_pair':0}
  def reserve(kind,units=1):
   if counts.get(kind,0)+units>caps[kind]:return False
   counts[kind]=counts.get(kind,0)+units;return True
  report,_,requests=self.run_report(tool_reserve=reserve)
  self.assertEqual(counts['search'],1);self.assertEqual(counts['page'],1);self.assertEqual(len(requests),2);self.assertEqual(report['plan']['ranking'],'bounded-lexical-evidence-fallback')
 def test_cancel_and_empty_evidence_return_no_findings(self):
  report,calls,requests=self.run_report(cancelled=lambda:True)
  self.assertEqual(calls,[]);self.assertEqual(requests,[]);self.assertEqual(report['coverage'],'none');self.assertEqual(report['claims'],[])
  report,calls,requests=self.run_report(limits={'pages':0})
  self.assertEqual(calls,[]);self.assertEqual(requests,[]);self.assertEqual(report['coverage'],'none')
 def test_retrieval_service_failure_preserves_verified_evidence(self):
  fixture,calls,_=self.fixture()
  def fail(*args,**kwargs):raise RetrievalError('SERVICE_DOWN','unavailable')
  fixture['_embed']=fail
  report=run_model_research('solar',job_id='rank-failure',workspace_id='a',**fixture)
  self.assertEqual(report['coverage'],'partial');self.assertEqual(report['plan']['ranking'],'bounded-lexical-evidence-fallback');verify_report(report,allowed_hosts={'en.wikipedia.org'})
if __name__=='__main__':unittest.main()
