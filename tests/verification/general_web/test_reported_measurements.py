"""Narrow reported-measurement controls; these fixtures are not live quality data."""
import copy,hashlib
from services.research import relations


def source(text):
 return {'id':'control','title':'Synthetic measurement control','url':'https://evidence.example.test/measurements','passage':text,'digest':hashlib.sha256(text.encode()).hexdigest()}


def positive():
 return ('The two measurements do not agree. Space telescope measurements find a Hubble Constant of around 70-76 kilometers per second per megaparsec. '
         'But measurements derived from the CMB provide a Hubble Constant of about 67-68 kilometers per second per megaparsec. '
         'Scientists call this discrepancy the Hubble Tension. The cause remains unresolved.')


def test_source_reported_ranges_are_bound_to_original_quotes_without_choosing_truth():
 s=source(positive());claim={'id':'claim','text':s['passage'],'source_ids':[s['id']],'supported':True}
 rows=relations.annotate([s],[claim]);assert len(rows)==1;row=rows[0]
 assert row['status']=='source-reported-measurement-tension'and row['independent']is False
 assert row['evidence'][0]['lower']=='70'and row['evidence'][1]['upper']=='68'
 assert all(f['quote']in s['passage']and f['source_digest']==s['digest']for f in row['evidence'])
 report={'sources':[s],'claims':[claim],'evidence_relations':rows,'plan':{'source_relation_policy':relations.VERSION}}
 assert relations.verify(report)
 for field,value in [('quote','A source never said this.'),('lower','75'),('source_digest','0'*64)]:
  changed=copy.deepcopy(report);changed['evidence_relations'][0]['evidence'][0][field]=value;assert not relations.verify(changed)


def test_no_tension_resolved_overlapping_units_and_missing_marker_stay_unassessed():
 for text in [positive().replace('The two measurements do not agree. ','').replace('Scientists call this discrepancy the Hubble Tension.','There is no tension.'),
              positive()+' The tension has been resolved.',
              positive().replace('67-68','72-77'),
              positive().replace('kilometers per second per megaparsec','kilometers'),
              positive().replace('The two measurements do not agree. ','').replace('Scientists call this discrepancy the Hubble Tension.','No comparison is made.')]:
  assert relations.analyze([source(text)])==[]


def test_v1_saved_rows_remain_verifiable_without_upgrading_their_meaning():
 a=source('Control Hall was founded in 1901. First source.');b=source('Control Hall was founded in 1902. Second source.');b['id']='second'
 claims=[{'id':'claim','text':a['passage'],'source_ids':[a['id']],'supported':True}]
 rows=relations.annotate([a,b],claims,policy=relations.LEGACY_VERSION)
 report={'sources':[a,b],'claims':claims,'evidence_relations':rows,'plan':{'source_relation_policy':relations.LEGACY_VERSION}}
 assert relations.verify(report)and rows[0]['method']==relations.LEGACY_VERSION
 bad=copy.deepcopy(report);bad['plan']['source_relation_policy']=relations.VERSION;assert not relations.verify(bad)
 assert relations.analyze([source(positive())],policy=relations.LEGACY_VERSION)==[]
