import json
from services.research import web_reasoning


def test_native_input_selects_exact_later_relevant_source_window_and_preserves_date_context():
 prefix='Unrelated editorial introduction about telescope cameras. '*30
 text=prefix+'The Hubble measurements do not agree: estimates differ by method and remain uncertain. '+('Additional neutral observations. '*20)
 excerpt=web_reasoning._question_excerpt('Why do Hubble measurements disagree?',text)
 assert excerpt in text and len(excerpt)<=640 and 'Hubble measurements'in excerpt
 report={'claims':[{'id':'c','text':text,'source_ids':['s']}],
         'sources':[{'id':'s','url':'https://science.nasa.gov/reviewed','digest':'0'*64,'title':'Historical NASA article','published_at':'2018-02-22T00:00:00+00:00','retrieved_at':'2026-12-03T10:00:00+00:00','publication_metadata':{'status':'source_declared','qualified':False}}],
         'evidence_relations':[]}
 prompt,allowed,_=web_reasoning.stage_input('Why do Hubble measurements disagree?',report)
 assert allowed=={'c'}and len(prompt.encode())<=12000
 payload=json.loads(prompt.split('\n',1)[1]);assert payload['source_context'][0]['published_at'].startswith('2018-')
 assert 'retrieval time is not publication time'in prompt


def test_capture_timestamps_do_not_change_a_completed_model_request_identity():
 report={'claims':[{'id':'c','text':'A stable captured source finding.','source_ids':['s']}],
         'sources':[{'id':'s','url':'https://science.nasa.gov/reviewed','digest':'0'*64,'title':'Stable public source','retrieved_at':'2026-12-03T01:00:00Z'}]}
 first=web_reasoning.request_hash('Describe the stable source finding.',report,{'scope':'synthetic-unit'})
 report['sources'][0]['retrieved_at']='2026-12-03T02:00:00Z'
 assert web_reasoning.request_hash('Describe the stable source finding.',report,{'scope':'synthetic-unit'})==first


def test_fixed_native_evidence_envelope_keeps_later_source_groups_visible():
 claims=[{'id':'c_'+str(i),'text':'Hubble source evidence '+str(i)+'.','source_ids':['s_'+str(i//8)]}for i in range(24)]
 report={'claims':claims,'sources':[{'id':'s_'+str(i)}for i in range(3)]}
 selected=web_reasoning._selected_claims('Hubble source evidence comparison',report)
 assert len(selected)==8 and len({c['id']for c in selected})==8
 assert all(sum(c['source_ids']==['s_'+str(i)]for c in selected)>=2 for i in range(3))
