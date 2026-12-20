"""Paired per-sample model evaluation. Missing evidence never becomes a score."""
from copy import deepcopy
import re
import math
import statistics
from .db import digest

DEFINITIONS = [
 {'id':'identity_similarity','label':'Identity similarity','unit':'score','direction':'higher','requires_qualified_method':True},
 {'id':'reference_similarity','label':'Reference similarity','unit':'score','direction':'higher','requires_qualified_method':True},
 {'id':'synthetic_pixel_similarity','label':'Synthetic pixel proxy (not identity)','unit':'score','direction':'higher','proxy':True},
 {'id':'heldout_denoising_loss','label':'Held-out denoising loss (engineering only)','unit':'loss','direction':'lower','proxy':True},
 {'id':'motion_compliance','label':'Motion compliance','unit':'score','direction':'higher','requires_qualified_method':True},
 {'id':'camera_compliance','label':'Camera compliance','unit':'score','direction':'higher','requires_qualified_method':True},
 {'id':'perceived_camera_adherence','label':'Perceived camera adherence','unit':'score','direction':'higher','requires_qualified_method':True},
 {'id':'temporal_consistency','label':'Temporal consistency','unit':'score','direction':'higher','requires_qualified_method':True},
 {'id':'prompt_adherence','label':'Prompt adherence','unit':'score','direction':'higher','requires_qualified_method':True},
 {'id':'latency_seconds','label':'End-to-end latency','unit':'seconds','direction':'lower'},
 {'id':'synchronized_denoising_seconds','label':'Synchronized denoising wall time','unit':'seconds','direction':'lower'},
 {'id':'reliability','label':'Completed attempts','unit':'fraction','direction':'higher'},
 {'id':'peak_vram_bytes','label':'Peak GPU memory','unit':'bytes','direction':'lower'},
 {'id':'gpu_seconds','label':'Measured GPU time','unit':'seconds','direction':'lower'},
 {'id':'credits_charged','label':'Credits charged (not operating cost)','unit':'credits','direction':'lower'},
 {'id':'operating_cost_usd','label':'Actual operating cost','unit':'USD','direction':'lower','requires_qualified_method':True},
 {'id':'human_quality','label':'Independent human quality','unit':'score','direction':'higher','human':True},
 {'id':'lip_sync','label':'Independent lip-sync assessment','unit':'score','direction':'higher','human':True},
]
BY_ID = {row['id']:row for row in DEFINITIONS}
_EXPLANATIONS={
 'identity_similarity':'Paired identity-embedding score from a separately qualified method; pixel similarity does not establish identity.',
 'reference_similarity':'Paired reference-embedding similarity from a separately qualified method on the same reference and held-out samples.',
 'synthetic_pixel_similarity':'Analytic pixel similarity for the original geometric fixture only; not an identity or perceptual quality assessment.',
 'heldout_denoising_loss':'Mean held-out denoising objective on the same noise and timestep samples; engineering evidence, not generated-video quality.',
 'motion_compliance':'Qualified evaluation of whether the generated action follows the held-out scene motion instruction.',
 'camera_compliance':'Qualified evaluation of whether the generated camera movement follows the held-out camera instruction.',
 'perceived_camera_adherence':'Independent annotation-assisted evaluation of apparent cinematic effects and phase order; does not establish physical camera pose.',
 'temporal_consistency':'Qualified evaluation of continuity across generated frames, using the same method for base and candidate.',
 'prompt_adherence':'Qualified evaluation of requested scene details on the same prompts, seeds and settings.',
 'latency_seconds':'Per-sample measured end-to-end elapsed time in seconds; baseline and candidate use the same timing scope.',
 'synchronized_denoising_seconds':'Per-sample synchronized GPU wall time for warmed-cache held-out loss and eight-step preview sampling; excludes loading and decoding, and does not measure kernel busy time.',
 'reliability':'Per-sample completed attempt indicator; failed admitted attempts must remain in the fixed cohort.',
 'peak_vram_bytes':'Per-sample measured peak GPU memory in bytes; scopes and reset methods must match.',
 'gpu_seconds':'Per-sample measured allocated GPU execution time; not inferred from a host wall-clock estimate.',
 'credits_charged':'Actual canonical ledger credits charged; does not represent hardware, energy or cloud operating cost.',
 'operating_cost_usd':'Actual measured usage priced against a current approved operating-cost source; unavailable without that source.',
 'human_quality':'Independent recorded human assessment of the exact candidate and baseline artifacts; not an automated agent opinion.',
 'lip_sync':'Independent assessment of exact audio/video timing and mouth motion; unavailable for this silent synthetic fixture.',
}
for _row in DEFINITIONS:_row['definition']=_EXPLANATIONS[_row['id']]
SCORE_IDS={row['id'] for row in DEFINITIONS if row['unit'] in {'score','fraction'}}
KEYS={'sample_id','variant','metric_id','value','status','reason','cohort_digest','prompt_digest','seed','settings_digest','version_id','method_id','qualified','raw'}

def validate(record, config, candidate_version_id):
 if type(record) is not dict or set(record)!=KEYS:raise ValueError('MODEL_LAB_MEASUREMENT_SCHEMA')
 samples={r['id']:r for r in config['evaluation']['samples']}
 sample=samples.get(record['sample_id']);metric=BY_ID.get(record['metric_id'])
 if not sample or not metric or record['variant'] not in {'baseline','candidate'}:raise ValueError('MODEL_LAB_MEASUREMENT_SCOPE')
 expected_version=config['baseline_version_id'] if record['variant']=='baseline' else candidate_version_id
 bindings={'cohort_digest':config['evaluation']['cohort_digest'],'prompt_digest':sample['prompt_digest'],'seed':sample['seed'],'settings_digest':config['evaluation']['settings_digest'],'version_id':expected_version}
 if any(type(record[k])is not type(v) or record[k]!=v for k,v in bindings.items()):raise ValueError('MODEL_LAB_UNPAIRED_MEASUREMENT')
 if record['status'] not in {'measured','unavailable'} or type(record['qualified'])is not bool:raise ValueError('MODEL_LAB_MEASUREMENT_STATUS')
 if not isinstance(record['method_id'],str) or not 1<=len(record['method_id'])<=128:raise ValueError('MODEL_LAB_MEASUREMENT_METHOD')
 if not isinstance(record['reason'],str) or len(record['reason'])>500:raise ValueError('MODEL_LAB_MEASUREMENT_REASON')
 if type(record['raw'])is not dict or len(record['raw'])>24:raise ValueError('MODEL_LAB_MEASUREMENT_RAW')
 for key,value in record['raw'].items():
  if key=='perceived_execution_proof_sha256':
   from ml.ltx_lab.perceived_camera import METHOD
   endpoints={'perceived_camera_adherence':'perceived_camera_adherence','prompt_adherence':'prompt_adherence','temporal_consistency':'temporal_stability'}
   if (record['metric_id']not in endpoints or record['method_id']!=METHOD+':'+endpoints[record['metric_id']]
       or type(value)is not str or not re.fullmatch('[0-9a-f]{64}',value)):
    raise ValueError('MODEL_LAB_MEASUREMENT_RAW')
   continue
  if key=='grounded_execution_proof_sha256':
   from ml.ltx_lab.grounded_scoring import METHOD
   endpoints={'camera_compliance':'primary','prompt_adherence':'prompt_adherence','temporal_consistency':'temporal_stability'}
   if (record['metric_id']not in endpoints or record['method_id']!=METHOD+':'+endpoints[record['metric_id']]
       or type(value)is not str or not re.fullmatch('[0-9a-f]{64}',value)):
    raise ValueError('MODEL_LAB_MEASUREMENT_RAW')
   continue
  if key=='pricing_source_sha256'and record['metric_id']=='operating_cost_usd':
   if type(value)is not str or not re.fullmatch('[0-9a-f]{64}',value):raise ValueError('MODEL_LAB_MEASUREMENT_RAW')
   continue
  if not isinstance(key,str) or not 1<=len(key)<=80 or type(value)not in {int,float,bool,type(None)} or type(value)in {int,float} and not math.isfinite(value):raise ValueError('MODEL_LAB_MEASUREMENT_RAW')
 value=record['value']
 if record['status']=='unavailable':
  if value is not None or not record['reason'] or record['qualified']:raise ValueError('MODEL_LAB_UNAVAILABLE_MEASUREMENT')
 elif type(value)not in {int,float} or not math.isfinite(value) or value<0 or record['metric_id']in SCORE_IDS and value>1:raise ValueError('MODEL_LAB_MEASUREMENT_VALUE')
 if metric.get('proxy') and record['qualified']:raise ValueError('MODEL_LAB_PROXY_IS_NOT_QUALIFIED')
 if metric.get('requires_qualified_method')and record['qualified']and config['evaluation'].get('qualified_methods',{}).get(record['metric_id'])!=record['method_id']:raise ValueError('MODEL_LAB_METHOD_NOT_QUALIFIED')
 if metric.get('human') and record['status']=='measured':raise ValueError('MODEL_LAB_HUMAN_METRIC_REQUIRES_REVIEW')
 return deepcopy(record)

def interval(values):
 """Two-sided 95% paired Student-t interval; n=1 has no estimable CI."""
 n=len(values)
 if n<2:return None
 # Admissions allow <=8 samples. These conservative values are for df1..7.
 t=(12.706,4.303,3.182,2.776,2.571,2.447,2.365)[min(n-2,6)]
 mean=statistics.fmean(values);half=t*statistics.stdev(values)/math.sqrt(n)
 return [mean-half,mean+half]

def aggregate(config, records, candidate_version_id):
 rows={}
 for raw in records:
  record=validate(raw,config,candidate_version_id)
  key=(record['sample_id'],record['variant'],record['metric_id'])
  if key in rows and digest(rows[key])!=digest(record):raise ValueError('MODEL_LAB_DUPLICATE_MEASUREMENT')
  rows[key]=record
 result=[]
 for definition in DEFINITIONS:
  pairs=[];methods=set();qualified=True;reasons=[]
  for sample in config['evaluation']['samples']:
   a=rows.get((sample['id'],'baseline',definition['id']));b=rows.get((sample['id'],'candidate',definition['id']))
   if not a or not b:continue
   if a['status']!='measured' or b['status']!='measured':
    reasons.extend(r['reason']for r in(a,b)if r['reason']);continue
   if a['method_id']!=b['method_id']:raise ValueError('MODEL_LAB_UNPAIRED_METHOD')
   methods.add(a['method_id']);qualified=qualified and a['qualified'] and b['qualified'];pairs.append((a['value'],b['value']))
  if len(methods)>1:raise ValueError('MODEL_LAB_MIXED_METHODS')
  n=len(pairs);baseline=statistics.fmean(a for a,b in pairs)if n else None;candidate=statistics.fmean(b for a,b in pairs)if n else None
  deltas=[b-a for a,b in pairs]
  status='unavailable'if not n else'proxy'if definition.get('proxy')else'measured'if qualified else'unqualified'
  result.append({**deepcopy(definition),'value':candidate,'baseline':baseline,'candidate':candidate,'delta':statistics.fmean(deltas)if n else None,'n':n,'expected_n':len(config['evaluation']['samples']),'paired':bool(n),'ci95':interval(deltas),'ci95_method':'paired Student-t, candidate minus baseline'if n>=2 else None,'status':status,'qualified':bool(n and qualified and not definition.get('proxy')),'reason':'; '.join(dict.fromkeys(reasons))if reasons else'No paired measurements recorded.'if not n else'','baseline_version_id':config['baseline_version_id'],'candidate_version_id':candidate_version_id,'cohort_digest':config['evaluation']['cohort_digest'],'method_id':next(iter(methods),None)})
 return result
