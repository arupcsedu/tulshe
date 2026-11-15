"""Independent release-set accounting; mechanical checks never imply human review.

Annotations bind each label to a claim text hash. Material-fact coverage and
claim support are counted separately. This tool consumes authorized annotations;
it does not manufacture support labels from exact quotation verification.
"""
import argparse,hashlib,json,math,statistics
from pathlib import Path
from .engine import ResearchError,verify_report
from .index import packed

def evaluate(release_set):
 if not isinstance(release_set,dict) or release_set.get('annotation_kind') not in {'synthetic-fixture','human-attested'} or not isinstance(release_set.get('release_set_id'),str) or not isinstance(release_set.get('samples'),list):raise ValueError('A versioned explicitly labeled annotation manifest is required')
 human=release_set['annotation_kind']=='human-attested'
 minimum=release_set.get('minimum_questions',{'research_brief':1,'deep_research':1})
 if not isinstance(minimum,dict) or set(minimum)!={'research_brief','deep_research'} or any(type(value) is not int or value<1 for value in minimum.values()):raise ValueError('A release audit needs explicit positive sample minima for both plans')
 if human and (not release_set.get('auditor_id') or not release_set.get('completed_at')):raise ValueError('Human annotations require an external auditor attestation and date')
 counts={'questions':0,'brief_questions':0,'deep_questions':0,'claims':0,'supported_claims':0,'material_facts':0,'covered_material_facts':0,'full_reports':0,'partial_reports':0,'empty_reports':0,'input_tokens':0,'output_tokens':0,'paid_upstream_calls':0};walls=[];seen=set()
 for sample in release_set['samples']:
  ident=sample.get('question_id');report=sample.get('report');annotations=sample.get('claim_annotations');facts=sample.get('material_facts')
  if not isinstance(ident,str) or not ident or ident in seen or not isinstance(report,dict) or not isinstance(annotations,list) or not isinstance(facts,list) or not facts:raise ValueError('Each unique question needs report, claim labels and material facts')
  seen.add(ident);verify_report(report,allowed_hosts={'en.wikipedia.org'})
  claims={claim['id']:claim for claim in report['claims']}
  if len(claims)!=len(report['claims']) or len(annotations)!=len(claims):raise ValueError('Every claim needs one independent annotation')
  labels={}
  for annotation in annotations:
   claim=claims.get(annotation.get('claim_id'))
   if claim is None or claim['id'] in labels or type(annotation.get('supported')) is not bool or annotation.get('text_sha256')!=hashlib.sha256(claim['text'].encode()).hexdigest():raise ValueError('Annotation identity/hash does not match its exact reported claim')
   labels[claim['id']]=annotation['supported']
  ids=set()
  for fact in facts:
   if not isinstance(fact.get('id'),str) or fact['id'] in ids or not isinstance(fact.get('covered_by_claim_ids'),list) or any(ref not in claims for ref in fact['covered_by_claim_ids']):raise ValueError('Material facts need unique IDs and approved claim links')
   ids.add(fact['id']);counts['material_facts']+=1
   counts['covered_material_facts']+=bool(fact['covered_by_claim_ids']) and all(labels[ref] for ref in fact['covered_by_claim_ids'])
  counts['questions']+=1;counts['deep_questions' if report['plan']['mode']=='deep_research' else 'brief_questions']+=1;counts['claims']+=len(claims);counts['supported_claims']+=sum(labels.values())
  counts[{'complete':'full_reports','partial':'partial_reports','none':'empty_reports'}[report['coverage']]]+=1
  wall=report.get('audit',{}).get('wall_seconds',0)
  if isinstance(wall,bool) or not isinstance(wall,(int,float)) or not math.isfinite(wall) or wall<0:raise ValueError('Report timing must be a finite measured duration')
  walls.append(wall)
  for stage in report.get('model_stages',[]):
   for key in ['input_tokens','output_tokens']:
    value=stage.get('usage',{}).get(key,0)
    if type(value) is not int or value<0:raise ValueError('Usage must be measured nonnegative integer tokens')
    counts[key]+=value
  counts['paid_upstream_calls']+=report.get('audit',{}).get('paid_upstream_calls',0)
 support=counts['supported_claims']/counts['claims'] if counts['claims'] else None;coverage=counts['covered_material_facts']/counts['material_facts'] if counts['material_facts'] else None;full=counts['full_reports']/counts['questions'] if counts['questions'] else None
 walls.sort();p95=walls[max(0,math.ceil(len(walls)*.95)-1)] if walls else None
 enough=counts['brief_questions']>=minimum['research_brief'] and counts['deep_questions']>=minimum['deep_research']
 return {'release_set_id':release_set['release_set_id'],'release_set_digest':hashlib.sha256(packed(release_set).encode()).hexdigest(),'annotation_kind':release_set['annotation_kind'],'human_attestation_supplied':human,
  **counts,'claim_support_precision':support,'material_fact_coverage':coverage,'full_report_rate':full,'median_wall_seconds':statistics.median(walls) if walls else None,'p95_wall_seconds':p95,'minimum_questions':minimum,
  'enough_release_questions':enough,'research_quality_gate_met':bool(human and enough and support is not None and support>=.95 and coverage>=.90 and full>=.95 and p95<420),
  'qualification_note':'Human attestation and labels are external inputs. Synthetic fixtures or exact-substring checks cannot establish human checked support or material coverage.'}

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('manifest');p.add_argument('--output');a=p.parse_args();result=evaluate(json.loads(Path(a.manifest).read_text()));encoded=json.dumps(result,indent=2)+'\n'
 if a.output:Path(a.output).write_text(encoded)
 else:print(encoded,end='')
