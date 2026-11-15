import copy,hashlib,unittest
from .audit import evaluate
from . import test_model

class AuditTests(unittest.TestCase):
 def manifest(self):
  report,_,_=test_model.ModelResearchTests().run_report();claim=report['claims'][0]
  return {'release_set_id':'controlled-fixture-v1','annotation_kind':'synthetic-fixture','samples':[{'question_id':'q1','report':report,'claim_annotations':[{'claim_id':claim['id'],'text_sha256':hashlib.sha256(claim['text'].encode()).hexdigest(),'supported':True}],
   'material_facts':[{'id':'electricity','covered_by_claim_ids':[claim['id']]},{'id':'missing-cost','covered_by_claim_ids':[]}]}]}
 def test_support_and_material_coverage_are_independent(self):
  result=evaluate(self.manifest());self.assertEqual(result['claim_support_precision'],1.);self.assertEqual(result['material_fact_coverage'],.5)
  self.assertFalse(result['research_quality_gate_met']);self.assertFalse(result['human_attestation_supplied']);self.assertEqual(result['partial_reports'],1)
 def test_changed_claim_labels_or_unknown_fact_links_fail(self):
  manifest=self.manifest();manifest['samples'][0]['claim_annotations'][0]['text_sha256']='a'*64
  with self.assertRaises(ValueError):evaluate(manifest)
  manifest=self.manifest();manifest['samples'][0]['material_facts'][0]['covered_by_claim_ids']=['invented']
  with self.assertRaises(ValueError):evaluate(manifest)
 def test_no_automatic_human_qualification(self):
  manifest=self.manifest();manifest['annotation_kind']='human-attested'
  with self.assertRaises(ValueError):evaluate(manifest)
if __name__=='__main__':unittest.main()
