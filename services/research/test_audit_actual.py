"""Synthetic evaluator fixtures only; these do not authenticate live captures.

The new actual-source manifest shape is deliberately exercised with original
fixture bytes. No test result is an actual-source or model-quality acceptance.
"""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import hashlib,json,unittest

from services.research.audit import evaluate
from services.research.engine import ResearchError
from services.research.relations import VERSION,annotate


def text_hash(value):return hashlib.sha256(value.encode()).hexdigest()
def digest(value):return text_hash(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False))


def manifest():
 now=datetime.now(timezone.utc)-timedelta(minutes=1);captured=now-timedelta(hours=1);expiry=now+timedelta(days=1)
 source=[];claim=[]
 for index,year in enumerate((1900,1901)):
  passage='Sample Institute was founded in '+str(year)+'. The second unquoted fact is a missing detail.'
  source.append({'id':'source_'+str(index),'title':'Original evaluator fixture','url':'https://'+('one.example'if index==0 else'two.example')+'/science/founded','canonical_url':'https://'+('one.example'if index==0 else'two.example')+'/science/founded','passage':passage,'digest':text_hash(passage),'response_sha256':text_hash('original body'+str(index)),'retrieved_at':captured.isoformat(),'expires_at':expiry.isoformat(),'conflict':False})
  claim.append({'id':'claim_'+str(index),'text':'Sample Institute was founded in '+str(year)+'.','source_ids':[source[-1]['id']],'supported':True,'conflict':False})
 relations=annotate(source,claim)
 report={'title':'Original fixture question','summary':'Original synthetic source comparison','sources':source,'claims':claim,'coverage':'partial','completion_reason':'controlled_fixture_only','unresolved_questions':['No actual network capture or model was used.'],'component_pins':{'source_relation_policy':VERSION},'evidence_relations':relations,'plan':{'mode':'research_brief','source_relation_policy':VERSION},'qualification':{'synthetic_corpus':False,'live_search':False,'live_capture':True,'llm_synthesis':True,'human_audited':False,'qualified':False},'reasoning':{'status':'completed','value':{'sections':[{'kind':'comparison','paragraphs':[{'text':'The two captured founding years differ.','claim_ids':['claim_0','claim_1']}]}],'open_questions':[]}}}
 refs=[{**row,'capture_kind':'actual-live-web','capture_receipt_sha256':text_hash('declared fixture receipt'+row['id'])}for row in source]
 def evidence(index,quote=None):
  quote=quote or claim[index]['text'];return {'reference_source_id':source[index]['id'],'quote':quote,'quote_sha256':text_hash(quote)}
 sample={'question_id':'brief-original-fixture','capture_kind':'actual-live-web','report':report,'report_sha256':digest(report),'reference_sources':refs,'claim_annotations':[{'claim_id':row['id'],'text_sha256':text_hash(row['text']),'supported':True,'assessment':'source-quote'}for row in claim],'material_facts':[{'id':'year0','evidence':evidence(0)},{'id':'year1','evidence':evidence(1)}],'paragraph_annotations':[{'paragraph_index':0,'text_sha256':text_hash('The two captured founding years differ.'),'claim_ids':['claim_0','claim_1'],'fact_ids':['year0','year1'],'supported':True,'assessment':'bounded-gold-rule'}],'comparison_annotations':[{'id':'fixture-years','gold_label':'possible_conflict','evidence':[evidence(0,claim[0]['text'].rstrip('.')),evidence(1,claim[1]['text'].rstrip('.'))],'reported_relation_ids':[row['id']for row in relations]}],'quality_rubric':{key:{'score':3,'assessment':'bounded-gold-rule','note':'Original synthetic evaluation mechanics only.'}for key in('relevance','completeness','clarity','source_context','uncertainty')},'measured_wall_seconds':1.5}
 deep=deepcopy(sample);deep['question_id']='deep-original-fixture';deep['report']['plan']['mode']='deep_research';deep['report_sha256']=digest(deep['report'])
 return {'schema_version':'captured-source-quality-v1','release_set_id':'original-evaluator-fixture','annotation_kind':'actual-source-automated','annotation_provenance':{'evaluator_id':'original-unit-test-fixture','method':'captured-source-gold-rules-v1','dataset_id':'original-test-not-live','dataset_sha256':text_hash('original fixture dataset'),'completed_at':now.isoformat()},'source_scope':{'profile_id':'synthetic-test-scope','profile_sha256':'a'*64,'policy_receipt_sha256':'b'*64,'hosts':['one.example','two.example']},'minimum_questions':{'research_brief':1,'deep_research':1},'samples':[sample,deep]}


class ActualAuditMechanics(unittest.TestCase):
 def test_distinct_denominators_and_no_human_release_qualification(self):
  result=evaluate(manifest())
  self.assertEqual(result['questions'],2);self.assertEqual(result['claims'],4)
  self.assertEqual(result['claim_support_precision'],1);self.assertEqual(result['exact_quote_binding_precision'],1)
  self.assertEqual(result['material_fact_coverage'],1);self.assertEqual(result['interpretation_support_precision'],1)
  self.assertEqual(result['contradiction_precision'],1);self.assertEqual(result['contradiction_recall'],1)
  self.assertTrue(result['bounded_dataset_target_met']);self.assertFalse(result['research_quality_gate_met']);self.assertFalse(result['human_attestation_supplied'])
  self.assertEqual(result['partial_reports'],2);self.assertEqual(result['full_report_rate'],0)

 def test_uncaptured_material_fact_lowers_coverage_even_when_quotations_pass(self):
  value=manifest();sample=value['samples'][0];quote='The second unquoted fact is a missing detail.'
  sample['material_facts'].append({'id':'missing','evidence':{'reference_source_id':'source_0','quote':quote,'quote_sha256':text_hash(quote)}})
  result=evaluate(value);self.assertEqual(result['claim_support_precision'],1);self.assertEqual(result['material_fact_coverage'],.8)
  self.assertFalse(result['bounded_dataset_targets']['material_fact_coverage_at_least_90_percent'])

 def test_existing_citation_ids_do_not_manufacture_interpretation_support(self):
  value=manifest();row=value['samples'][0]['paragraph_annotations'][0];row.update(assessment='unassessed',supported=None,fact_ids=[])
  result=evaluate(value);self.assertEqual(result['interpretation_paragraphs_unassessed'],1);self.assertEqual(result['interpretation_support_precision'],1)
  self.assertEqual(result['interpretation_assessment_coverage'],.5);self.assertFalse(result['bounded_dataset_targets']['interpretation_support_at_least_95_percent'])

 def test_supported_paragraph_cannot_cite_a_different_true_gold_fact(self):
  value=manifest();sample=value['samples'][0];sample['report']['reasoning']['value']['sections'][0]['paragraphs'][0]['claim_ids']=['claim_0'];sample['report_sha256']=digest(sample['report']);sample['paragraph_annotations'][0].update(claim_ids=['claim_0'],fact_ids=['year1'])
  with self.assertRaisesRegex(ValueError,'cite the claims'):evaluate(value)

 def test_changed_report_or_claim_annotation_is_refused(self):
  for mutate in('report','claim'):
   value=manifest()
   if mutate=='report':value['samples'][0]['report']['summary']='unsealed mutation'
   else:value['samples'][0]['claim_annotations'][0]['text_sha256']='0'*64
   with self.subTest(mutate=mutate),self.assertRaises(ValueError):evaluate(value)

 def test_expired_or_future_reference_capture_is_refused(self):
  for mutate in('expiry','retrieval'):
   value=manifest();reference=value['samples'][0]['reference_sources'][0]
   reference['expires_at'if mutate=='expiry'else'retrieved_at']=value['annotation_provenance']['completed_at']if mutate=='expiry'else(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
   with self.subTest(mutate=mutate),self.assertRaises(ValueError):evaluate(value)

 def test_hash_matched_quote_must_still_exist_in_reference(self):
  value=manifest();evidence=value['samples'][0]['material_facts'][0]['evidence'];evidence.update(quote='A fact that was never captured.',quote_sha256=text_hash('A fact that was never captured.'))
  with self.assertRaisesRegex(ValueError,'not contained'):evaluate(value)

 def test_unmapped_extra_prediction_cannot_disappear_from_precision(self):
  value=manifest();value['samples'][0]['comparison_annotations']=[]
  with self.assertRaisesRegex(ValueError,'Every reported comparison'):evaluate(value)

 def test_undetected_positive_is_a_false_negative_and_unassessed(self):
  value=manifest();sample=value['samples'][0];sample['report'].pop('evidence_relations');sample['report'].pop('component_pins');sample['report']['plan'].pop('source_relation_policy');sample['report_sha256']=digest(sample['report']);sample['comparison_annotations'][0]['reported_relation_ids']=[]
  result=evaluate(value);self.assertEqual(result['comparison_false_negative'],1);self.assertEqual(result['comparison_unassessed'],1);self.assertEqual(result['contradiction_recall'],.5)

 def test_false_positive_is_counted_separately_from_unassessed(self):
  value=manifest();value['samples'][0]['comparison_annotations'][0]['gold_label']='not_comparable'
  result=evaluate(value);self.assertEqual(result['comparison_false_positive'],1);self.assertEqual(result['contradiction_precision'],.5)

 def test_frozen_capture_cannot_be_relabelled_by_annotation_kind(self):
  value=manifest();sample=value['samples'][0];sample['report']['qualification']['synthetic_corpus']=True;sample['report_sha256']=digest(sample['report'])
  with self.assertRaisesRegex(ValueError,'cannot relabel'):evaluate(value)

 def test_reviewed_host_scope_is_explicit_and_literal_addresses_forbidden(self):
  for hosts in(['one.example'],['8.8.8.8']):
   value=manifest();value['source_scope']['hosts']=hosts
   with self.subTest(hosts=hosts),self.assertRaises((ResearchError,ValueError)):evaluate(value)

 def test_unassessed_rubric_does_not_pass_quality_target(self):
  value=manifest();value['samples'][0]['quality_rubric']['relevance'].update(score=None,assessment='unassessed')
  result=evaluate(value);self.assertEqual(result['report_quality_rubric']['relevance']['unassessed'],1);self.assertFalse(result['bounded_dataset_target_met'])

 def test_duplicate_gold_evidence_cannot_inflate_denominators(self):
  for target in('material_facts','comparison_annotations'):
   value=manifest();rows=value['samples'][0][target];extra=deepcopy(rows[0]);extra['id']='duplicated-evidence';rows.append(extra)
   with self.subTest(target=target),self.assertRaises(ValueError):evaluate(value)

 def test_legacy_synthetic_contract_remains_unchanged(self):
  from services.research.test_audit import AuditTests
  result=evaluate(AuditTests().manifest());self.assertEqual(result['annotation_kind'],'synthetic-fixture');self.assertFalse(result['research_quality_gate_met'])


if __name__=='__main__':unittest.main()
