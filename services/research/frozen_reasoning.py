"""Explicit original synthetic evidence + one genuine local model stage.

This separate default-off route grants no live source approval. Reserved .test
URLs identify original records; no URL is fetched and no source policy is loaded.
"""
from copy import deepcopy
import hashlib,json,os,stat,time
from pathlib import Path
from .engine import ResearchError,run_research,verify_report
from . import web_reasoning as core
from .report import attach_sections

ROUTE='original-corpus-qwen38-reasoning'
RELEASE='original-corpus-native-reasoning-v1'
FLAG='TULSHE_RESEARCH_FROZEN_REASONING_ENABLED'
CORPUS_PATH=Path(__file__).with_name('fixtures')/'web_reasoning_original.json'
CORPUS_SHA256='0b68aa0840ae6e063e7dcf6b1e3583d03b2b1ffec17e9dadfc2e89358a069420'
ORIGIN={'kind':'original_synthetic_corpus','id':'tulshe-original-amber-archive-v1','license':'CC0-1.0',
 'sha256':CORPUS_SHA256,'label':'Original fictional Amber Archive records','external_fetches':0}
HOSTS={'evidence.example.test','mirror.example.test'}
LIMITS={'max_searches':1,'max_pages':2,'max_tokens':512,'max_model_calls':1,
 'max_model_input_tokens':4000,'max_model_output_tokens':1024,'max_output_tokens':2500}
PARTIAL_TERMS=('The maximum includes original fictional source capture and at most one local model stage. '
 'A usable exact-source partial report may be charged up to20 credits even if the interpretation is unavailable or rejected. '
 'No usable source findings means zero charge. Uncertain model stages are never automatically repeated.')


def load_corpus():
 try:
  # Public package data can be group writable in a shared checkout. Its
  # exact content hash is the authority; private profile permissions differ.
  descriptor=os.open(CORPUS_PATH,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
  try:
   st=os.fstat(descriptor)
   core.need(stat.S_ISREG(st.st_mode)and not st.st_mode&0o002 and st.st_size<=16384,'SOURCE_POLICY')
   with os.fdopen(descriptor,'rb',closefd=False)as stream:raw=stream.read(16385)
  finally:os.close(descriptor)
  core.need(len(raw)==st.st_size and len(raw)<=16384 and hashlib.sha256(raw).hexdigest()==CORPUS_SHA256,'SOURCE_POLICY')
  value=json.loads(raw);core.need(isinstance(value,list)and len(value)==2,'SOURCE_POLICY')
  return value
 except (OSError,ValueError,UnicodeError):raise ResearchError('SOURCE_POLICY','The original fictional corpus is unavailable or changed')from None


def component_pins(cfg):
 from services.workers.sglang_text import MODEL_PIN
 return {'pipeline_release_id':RELEASE,'pipeline_digest':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
  'shared_core_sha256':hashlib.sha256(Path(core.__file__).read_bytes()).hexdigest(),
  'shared_dependencies_sha256':{name:hashlib.sha256(Path(core.__file__).with_name(name).read_bytes()).hexdigest()
   for name in ('curated.py','source_selection.py','source_focus.py','evidence_selection.py')},
  'source_origin':deepcopy(ORIGIN),'language_model':dict(MODEL_PIN),'text_profile_sha256':cfg['text_profile_sha256'],
  'stage_limits':dict(core.STAGE_LIMITS),'max_model_calls':1,'reasoning_schema_sha256':core.digest(core.SCHEMA),
  'semantic_policy':'citation-bound-unreviewed-v1'}


def assert_current(expected):
 core.need(os.getenv(FLAG)=='1'and isinstance(expected,dict),'PROFILE_CHANGED')
 load_corpus();cfg=core.model_configuration(expected.get('text_profile_sha256'))
 core.need(component_pins(cfg)==expected,'PROFILE_CHANGED');return cfg


def verify_sources(report):
 """Exact original bytes, immutable ownership label and supported quotations."""
 originals={row['id']:row for row in load_corpus()}
 core.need(report.get('source_origin')==ORIGIN,'REPORT_POLICY')
 qualification=report.get('qualification',{})
 core.need(qualification.get('synthetic_corpus')is True and qualification.get('live_search')is False,'REPORT_POLICY')
 verify_report(report,allowed_hosts=HOSTS)
 for source in report['sources']:
  original=originals.get(source['id']);core.need(original is not None,'REPORT_POLICY')
  core.need(all(source.get(k)==original[k]for k in ('id','title','url','passage'))
   and source.get('canonical_url')==original['url']
   and source.get('digest')==hashlib.sha256(original['passage'].encode()).hexdigest()
   and source.get('license')==ORIGIN['license'],'REPORT_POLICY')
 core.need(len(report['sources'])<=2 and len(report['claims'])==len(report['sources']),'REPORT_POLICY')
 for ordinal,(claim,captured)in enumerate(zip(report['claims'],report['sources']),1):
  core.need(claim.get('id')=='claim_'+str(ordinal)and claim.get('supported')is True
   and claim.get('source_ids')==[captured['id']]and claim.get('text')==originals[captured['id']]['passage'],'REPORT_POLICY')


def capabilities(plan,retention_days):
 if os.getenv(FLAG)!='1':return []
 try:
  from services.workers.sglang_text import capability
  load_corpus();cfg=core.model_configuration();native=capability(retention_days)
  if not native['available']:return []
  pins=component_pins(cfg);label='Original fictional corpus · local AI'
  return [{'id':'research-original-reasoning','name':label,'label':label,'mode':'research_brief',
   'model_id':pins['language_model']['model_id'],'route':ROUTE,'release_id':RELEASE,'price_credits':20,
   **{key:pins['language_model'][key]for key in('checkpoint_digest','runtime_image_digest','tokenizer_digest','template_digest','upstream_revision')},
   'readiness':'dev_ready','qualified':False,'available':True,'unavailable_reason':None,
   'environment_profile':'research-original-staging','languages':['en'],'inputs':['text'],'outputs':['report'],
   'supports_reference_images':False,'limits':dict(LIMITS),'parameters':{},'research_model_pins':pins,
   'external':False,'paid_only':False,'retention_days':retention_days,'provider':None,'provider_details':{},
   'auto_eligible':False,'source_scope':'Original fictional records only; no live web search',
   'license':'Original fictional corpus: CC0-1.0; local model: Apache-2.0','partial_terms':PARTIAL_TERMS,
   'price_scope':'Provisional20-credit maximum for one local model stage; no measured cost or release-quality qualification.',
   'data_handling_terms':'Your question is processed locally against two original fictional records. No external service is contacted. '+core.DISCLOSURE}]
 except (ResearchError,OSError,ValueError,TypeError,KeyError):return []


def run_frozen_reasoning(question,mode,limits,*,expected_pins,job_id,workspace_id,model_intent,model_result,
                         cancelled=lambda:False,_generate=None):
 core.need(mode=='research_brief'and callable(model_intent)and callable(model_result),'CHECKPOINT_REQUIRED')
 core.need(isinstance(limits,dict)and all(type(limits.get(k))is int and limits[k]==v for k,v in LIMITS.items()),'INVALID_BUDGET')
 assert_current(expected_pins);deadline=time.monotonic()+240
 halted=lambda:cancelled()or time.monotonic()>=deadline
 capture=run_research(question,mode,{'max_searches':1,'max_pages':2,'max_tokens':512},corpus=load_corpus(),cancelled=halted)
 capture['source_origin']=deepcopy(ORIGIN)
 for source in capture['sources']:source.update(license=ORIGIN['license'])
 verify_sources(capture)
 if _generate is None:
  from services.workers.text_client import generate_text
  _generate=generate_text
 report=core.synthesize_capture(question,capture,pins=expected_pins,job_id=job_id,workspace_id=workspace_id,
  intent=model_intent,complete=model_result,generate=_generate,cancelled=halted,
  guard=lambda:assert_current(expected_pins),allowed_hosts=HOSTS,live_source=False)
 report['qualification']['profile']=RELEASE
 report['component_pins']=deepcopy(expected_pins)
 report['plan']['corpus_version']=ORIGIN['id']
 report['unresolved_questions'].append('These are original fictional records, not evidence about the real world or live web.')
 attach_sections(report);verify_sources(report)
 core.need(len(json.dumps(report,ensure_ascii=False,allow_nan=False).encode())<=core.MAX_REPORT_BYTES,'REPORT_TOO_LARGE')
 return report
