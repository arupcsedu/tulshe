"""Independent release-set accounting; mechanical checks never imply human review.

Annotations bind each label to a claim text hash. Material-fact coverage and
claim support are counted separately. This tool consumes authorized annotations;
it does not manufacture support labels from exact quotation verification.
"""
import argparse,hashlib,ipaddress,json,math,re,statistics
from datetime import datetime,timezone
from pathlib import Path
from .engine import ResearchError,canonical_url,verify_report
from .index import packed

def _legacy_evaluate(release_set):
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


ACTUAL_KIND='actual-source-automated'
ACTUAL_VERSION='captured-source-quality-v1'
RUBRIC=('relevance','completeness','clarity','source_context','uncertainty')
ASSESSMENTS={'source-quote','bounded-gold-rule','unassessed'}
LABELS={'possible_conflict','source_agreement','not_comparable','unassessed'}


def _need(value,message):
 if not value:raise ValueError(message)


def _digest(value):
 return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def _hash(value):return isinstance(value,str)and re.fullmatch('[a-f0-9]{64}',value)is not None


def _text(value,maximum):
 return isinstance(value,str)and bool(value.strip())and len(value)<=maximum and all(ord(c)>=32 and ord(c)!=127 for c in value)


def _time(value):
 _need(isinstance(value,str),'Capture/evaluation time must be an explicit aware timestamp')
 try:result=datetime.fromisoformat(value.replace('Z','+00:00'))
 except ValueError:raise ValueError('Capture/evaluation time must be an explicit aware timestamp')from None
 _need(result.tzinfo is not None,'Capture/evaluation time must include a timezone');return result


def _fraction(numerator,denominator):return numerator/denominator if denominator else None


def _scope(manifest):
 scope=manifest.get('source_scope');_need(isinstance(scope,dict),'Actual-source evaluation needs its exact reviewed source scope')
 _need(set(scope)=={'profile_id','profile_sha256','policy_receipt_sha256','hosts'},'Reviewed source scope fields are explicit')
 _need(_text(scope['profile_id'],100)and _hash(scope['profile_sha256'])and _hash(scope['policy_receipt_sha256']),'Reviewed source policy/hash identity is required')
 hosts=scope['hosts'];_need(isinstance(hosts,list)and 1<=len(hosts)<=64 and len(hosts)==len(set(hosts)),'One to64 unique explicit source hosts are required')
 for host in hosts:
  _need(isinstance(host,str)and re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?',host)is not None and '.'in host and '..'not in host,'Exact lowercase source host required')
  try:ipaddress.ip_address(host)
  except ValueError:pass
  else:raise ValueError('Literal IPs are not reviewed source hostnames')
  _need(canonical_url('https://'+host+'/',set(hosts))=='https://'+host+'/','Unsafe approved source hostname')
 return set(hosts),scope


def _references(sample,hosts,completed_at):
 rows=sample.get('reference_sources');_need(isinstance(rows,list)and 1<=len(rows)<=32,'Actual-source gold requires bounded captured reference sources')
 result={}
 for row in rows:
  _need(isinstance(row,dict)and _text(row.get('id'),160)and row['id']not in result,'Unique reference-source identity required')
  _need(row.get('capture_kind')=='actual-live-web'and _hash(row.get('capture_receipt_sha256')),'A source-bound actual capture receipt must be supplied, never manufactured by the evaluator')
  url=row.get('url');_need(isinstance(url,str)and canonical_url(url,hosts)==url,'Reference URL must be within the reviewed host scope')
  passage=row.get('passage');_need(_text(passage,24000)and _hash(row.get('digest'))and hashlib.sha256(passage.encode()).hexdigest()==row['digest'],'Reference capture digest differs from retained passage')
  _need(_hash(row.get('response_sha256')),'Actual reference response hash required')
  captured=_time(row.get('retrieved_at'));expiry=_time(row.get('expires_at'))
  _need(captured<=completed_at<expiry and expiry>captured,'Reference evidence is future-dated or expired at evaluation')
  result[row['id']]=row
 return result


def _evidence(value,references):
 _need(isinstance(value,dict)and set(value)=={'reference_source_id','quote','quote_sha256'},'Gold evidence requires one exact captured source/quote/hash binding')
 source=references.get(value['reference_source_id']);quote=value['quote']
 _need(source is not None and _text(quote,2000)and quote in source['passage']and hashlib.sha256(quote.encode()).hexdigest()==value['quote_sha256'],'Gold quote is not contained in the actual reference capture')
 return source['url'],quote


def _quality_actual(manifest):
 """Account source-bound automated labels without upgrading them to human truth.

 The caller captures references and supplies independent, hash-bound gold labels.
 This pure evaluator never fetches pages or invents semantic support annotations.
 Exact source strings, gold-rule judgments, missing assessments and human release
 qualification have separate denominators. A reference's receipt is an input;
 this tool cannot authenticate the original network connection from a JSON file.
 """
 _need(manifest.get('schema_version')==ACTUAL_VERSION,'Actual-source audit schema version required')
 _need(_text(manifest.get('release_set_id'),160),'Bounded release-set identity required')
 provenance=manifest.get('annotation_provenance')
 _need(isinstance(provenance,dict)and set(provenance)=={'evaluator_id','method','dataset_id','dataset_sha256','completed_at'},'Explicit automated annotation provenance required')
 _need(_text(provenance['evaluator_id'],160)and provenance['method']=='captured-source-gold-rules-v1'and _text(provenance['dataset_id'],160)and _hash(provenance['dataset_sha256']),'Automated annotations require a predeclared gold dataset identity/hash')
 completed=_time(provenance['completed_at']);_need(completed<=datetime.now(timezone.utc),'Evaluation completion cannot be in the future')
 hosts,scope=_scope(manifest)
 minimum=manifest.get('minimum_questions',{'research_brief':4,'deep_research':4})
 _need(isinstance(minimum,dict)and set(minimum)=={'research_brief','deep_research'}and all(type(n)is int and 1<=n<=128 for n in minimum.values()),'Positive finite sample minima for both research plans are required')
 samples=manifest.get('samples');_need(isinstance(samples,list)and 1<=len(samples)<=128,'Actual-source audit requires one to128 explicit samples')
 counts={name:0 for name in('questions','brief_questions','deep_questions','claims','claims_assessed','supported_claims','claims_unassessed','quote_bound_claims','material_facts','covered_material_facts','full_reports','partial_reports','empty_reports','interpretation_paragraphs','interpretation_paragraphs_assessed','supported_interpretation_paragraphs','interpretation_paragraphs_unassessed','comparison_gold_positive','comparison_gold_negative','comparison_gold_unassessed','comparison_predictions_positive','comparison_true_positive','comparison_false_positive','comparison_false_negative','comparison_true_negative','comparison_unassessed','input_tokens','output_tokens','paid_upstream_calls')}
 rubric={key:{'sum':0,'assessed':0,'unassessed':0}for key in RUBRIC};walls=[];seen=set();rows=[]
 for sample in samples:
  _need(isinstance(sample,dict),'Actual source sample must be an object');ident=sample.get('question_id');report=sample.get('report')
  _need(_text(ident,160)and ident not in seen and isinstance(report,dict),'Every actual question needs a unique ID and retained report');seen.add(ident)
  _need(_hash(sample.get('report_sha256'))and _digest(report)==sample['report_sha256'],'Actual report bytes differ from the independently annotated report')
  qualification=report.get('qualification',{})
  _need(sample.get('capture_kind')=='actual-live-web'and qualification.get('synthetic_corpus')is False and(qualification.get('live_search')is True or qualification.get('live_capture')is True),'Actual-source audit cannot relabel a frozen or synthetic report')
  verify_report(report,allowed_hosts=hosts)
  mode=report.get('plan',{}).get('mode');_need(mode in minimum,'A bounded research plan must be explicit')
  _need(report.get('qualification',{}).get('qualified')is False and report.get('qualification',{}).get('human_audited')is False,'Automated evaluation does not promote publication/model qualification')
  refs=_references(sample,hosts,completed);sources={r['id']:r for r in report['sources']};claims={r['id']:r for r in report['claims']}
  _need(len(claims)==len(report['claims'])and len(sources)==len(report['sources']),'Duplicate source/claim identity')
  _need(all(s.get('source_kind')!='workspace_text'and canonical_url(s['url'],hosts)==s['url'] for s in sources.values()),'Only actual approved public sources belong in this evaluation')
  for source in sources.values():
   _need(_hash(source.get('response_sha256'))and _time(source.get('retrieved_at'))<=completed<_time(source.get('expires_at')),'Actual published capture lacks a live bounded response/time binding')
  annotations=sample.get('claim_annotations');_need(isinstance(annotations,list)and len(annotations)==len(claims),'Every reported claim needs one independent annotation')
  labels={};quote_bound=0
  for annotation in annotations:
   _need(isinstance(annotation,dict),'Claim annotation must be an object');claim=claims.get(annotation.get('claim_id'));assessment=annotation.get('assessment');label=annotation.get('supported')
   _need(claim is not None and claim['id']not in labels and annotation.get('text_sha256')==hashlib.sha256(claim['text'].encode()).hexdigest(),'Claim annotation identity/hash differs from the actual claim')
   _need(assessment in ASSESSMENTS and ((assessment=='unassessed'and label is None)or(assessment!='unassessed'and type(label)is bool)),'Support must be explicitly assessed or null/unassessed')
   bound=any(claim['text']in sources[sid]['passage']for sid in claim['source_ids']);quote_bound+=bound
   if label is True:_need(bound,'A supported exact-source claim must have captured quotation support')
   labels[claim['id']]=label
  facts=sample.get('material_facts');_need(isinstance(facts,list)and 1<=len(facts)<=64,'Predeclared material facts must be bounded and nonempty')
  fact_hits={};fact_ids=set();fact_evidence=set()
  for fact in facts:
   _need(isinstance(fact,dict)and _text(fact.get('id'),160)and fact['id']not in fact_ids,'Every material fact needs one unique gold identity');fact_ids.add(fact['id'])
   url,quote=_evidence(fact.get('evidence'),refs);_need((url,quote)not in fact_evidence,'The same gold fact evidence cannot inflate coverage twice');fact_evidence.add((url,quote))
   hits=[cid for cid,claim in claims.items()if labels[cid]is True and quote in claim['text']and any(sources[sid]['url']==url for sid in claim['source_ids'])]
   fact_hits[fact['id']]=set(hits)
  # Citation IDs alone do not prove interpretation support. Every paragraph is
  # independently hash-bound and either gold-rule assessed or explicitly null.
  reasoning=report.get('reasoning',{});paragraphs=[]
  if reasoning.get('status')=='completed':
   for section in reasoning.get('value',{}).get('sections',[]):paragraphs.extend(section.get('paragraphs',[]))
  paragraph_labels=sample.get('paragraph_annotations',[])
  _need(isinstance(paragraph_labels,list)and len(paragraph_labels)==len(paragraphs),'Every emitted interpretation paragraph needs a support assessment, including unassessed')
  paragraph_seen=set();paragraph_supported=0;paragraph_assessed=0
  for annotation in paragraph_labels:
   _need(isinstance(annotation,dict)and type(annotation.get('paragraph_index'))is int and 0<=annotation['paragraph_index']<len(paragraphs),'Exact paragraph index required')
   index=annotation['paragraph_index'];_need(index not in paragraph_seen,'Duplicate interpretation annotation');paragraph_seen.add(index);paragraph=paragraphs[index]
   _need(annotation.get('text_sha256')==hashlib.sha256(paragraph['text'].encode()).hexdigest()and annotation.get('claim_ids')==paragraph['claim_ids'],'Interpretation annotation differs from the actual text/citations')
   assessment=annotation.get('assessment');label=annotation.get('supported');bound_facts=annotation.get('fact_ids')
   _need(assessment in{'bounded-gold-rule','unassessed'}and((assessment=='unassessed'and label is None)or(assessment!='unassessed'and type(label)is bool)),'Interpretation support cannot be inferred from citation existence')
   _need(isinstance(bound_facts,list)and len(bound_facts)==len(set(bound_facts))and all(fid in fact_hits for fid in bound_facts),'Interpretation annotation references unknown/duplicate gold facts')
   if label is True:_need(bound_facts and all(fact_hits[fid]&set(paragraph['claim_ids'])for fid in bound_facts),'Supported interpretation must cite the claims covering its declared gold facts')
   paragraph_assessed+=label is not None;paragraph_supported+=label is True
  # Compare predicted flags with separately declared source-bound gold pairs.
  relations={row['id']:row for row in report.get('evidence_relations',[])};comparisons=sample.get('comparison_annotations',[])
  _need(isinstance(comparisons,list)and len(comparisons)<=64,'Bounded gold comparison annotations required');mapped=set();comparison_rows=[];comparison_ids=set();comparison_evidence=set()
  for annotation in comparisons:
   _need(isinstance(annotation,dict)and _text(annotation.get('id'),160)and annotation.get('gold_label')in LABELS and annotation['id']not in comparison_ids,'Explicit unique gold comparison identity/label required');comparison_ids.add(annotation['id'])
   evidence=annotation.get('evidence');_need(isinstance(evidence,list)and 2<=len(evidence)<=4,'Gold comparison requires two tofour actual quote bindings')
   gold=[_evidence(row,refs)for row in evidence];identity=_digest(sorted(gold));_need(identity not in comparison_evidence,'The same gold comparison cannot inflate precision/recall twice');comparison_evidence.add(identity);ids=annotation.get('reported_relation_ids')
   _need(isinstance(ids,list)and len(ids)<=4 and len(ids)==len(set(ids))and all(rid in relations and rid not in mapped for rid in ids),'Actual report comparison IDs must be exact and mapped once');mapped.update(ids)
   kinds={relations[rid]['kind']for rid in ids};_need(len(kinds)<=1 and kinds<={'possible_conflict','source_agreement'},'One bounded comparison cannot mix conflict and agreement predictions')
   prediction=next(iter(kinds),'unassessed')
   if ids:
    for url,quote in gold:
     _need(any(any(sources.get(piece.get('source_id'),{}).get('url')==url and quote in piece.get('quote','')for piece in relations[rid].get('evidence',[]))for rid in ids),'Reported comparison does not contain its independently bound gold evidence')
   expected=annotation['gold_label'];positive=expected=='possible_conflict';predicted=prediction=='possible_conflict'
   if expected=='unassessed':counts['comparison_gold_unassessed']+=1
   else:
    counts['comparison_gold_positive'if positive else'comparison_gold_negative']+=1
    if positive:counts['comparison_true_positive'if predicted else'comparison_false_negative']+=1
    elif predicted:counts['comparison_false_positive']+=1
    elif prediction!='unassessed':counts['comparison_true_negative']+=1
   counts['comparison_predictions_positive']+=predicted;counts['comparison_unassessed']+=prediction=='unassessed'
   comparison_rows.append({'id':annotation['id'],'gold_label':expected,'prediction':prediction})
  _need(mapped==set(relations),'Every reported comparison must be independently annotated; extra predictions cannot disappear from precision')
  quality=sample.get('quality_rubric');_need(isinstance(quality,dict)and set(quality)==set(RUBRIC),'Every report needs the fixed relevance/completeness/clarity/context/uncertainty rubric')
  for key in RUBRIC:
   row=quality[key];_need(isinstance(row,dict)and set(row)=={'score','assessment','note'},'Rubric score, assessment and bounded rationale required')
   score=row['score'];assessment=row['assessment'];_need(_text(row['note'],500)and((assessment=='unassessed'and score is None)or(assessment=='bounded-gold-rule'and type(score)is int and 0<=score<=4)),'Rubric is scored0to4 or explicitly unassessed')
   rubric[key]['unassessed'if score is None else'assessed']+=1
   if score is not None:rubric[key]['sum']+=score
  wall=sample.get('measured_wall_seconds');_need(type(wall)in(int,float)and math.isfinite(wall)and wall>0,'Actual complete-job wall duration must be supplied as a positive measurement');walls.append(wall)
  counts['questions']+=1;counts['brief_questions'if mode=='research_brief'else'deep_questions']+=1
  counts['claims']+=len(claims);counts['claims_assessed']+=sum(label is not None for label in labels.values());counts['supported_claims']+=sum(label is True for label in labels.values());counts['claims_unassessed']+=sum(label is None for label in labels.values());counts['quote_bound_claims']+=quote_bound
  counts['material_facts']+=len(facts);counts['covered_material_facts']+=sum(bool(hits)for hits in fact_hits.values())
  _need(report.get('coverage')in{'complete','partial','none'},'Explicit report coverage status required');counts[{'complete':'full_reports','partial':'partial_reports','none':'empty_reports'}[report['coverage']]]+=1
  counts['interpretation_paragraphs']+=len(paragraphs);counts['interpretation_paragraphs_assessed']+=paragraph_assessed;counts['supported_interpretation_paragraphs']+=paragraph_supported;counts['interpretation_paragraphs_unassessed']+=len(paragraphs)-paragraph_assessed
  for stage in report.get('model_stages',[]):
   for key in('input_tokens','output_tokens'):
    n=stage.get('usage',{}).get(key,0);_need(type(n)is int and n>=0,'Native usage must contain measured nonnegative integer tokens');counts[key]+=n
  paid=report.get('audit',{}).get('paid_upstream_calls',0);_need(type(paid)is int and paid>=0,'Measured paid-upstream count must be an integer');counts['paid_upstream_calls']+=paid
  rows.append({'question_id':ident,'report_sha256':sample['report_sha256'],'claims':len(claims),'material_facts':len(facts),'covered_material_facts':sum(bool(hits)for hits in fact_hits.values()),'interpretation_paragraphs':len(paragraphs),'supported_interpretation_paragraphs':paragraph_supported,'comparisons':comparison_rows})
 support=_fraction(counts['supported_claims'],counts['claims_assessed']);coverage=_fraction(counts['covered_material_facts'],counts['material_facts']);full=_fraction(counts['full_reports'],counts['questions'])
 paragraph_support=_fraction(counts['supported_interpretation_paragraphs'],counts['interpretation_paragraphs_assessed'])
 precision=_fraction(counts['comparison_true_positive'],counts['comparison_true_positive']+counts['comparison_false_positive']);recall=_fraction(counts['comparison_true_positive'],counts['comparison_gold_positive'])
 walls.sort();p95=walls[max(0,math.ceil(len(walls)*.95)-1)];enough=counts['brief_questions']>=minimum['research_brief']and counts['deep_questions']>=minimum['deep_research']
 quality={key:{'mean':_fraction(value['sum'],value['assessed']),'assessed':value['assessed'],'unassessed':value['unassessed'],'maximum':4}for key,value in rubric.items()}
 targets={'enough_bounded_questions':enough,'claim_support_at_least_95_percent':support is not None and support>=.95 and counts['claims_unassessed']==0,'material_fact_coverage_at_least_90_percent':coverage is not None and coverage>=.90,'all_sources_quote_bound':counts['quote_bound_claims']==counts['claims'],'interpretation_support_at_least_95_percent':paragraph_support is not None and paragraph_support>=.95 and counts['interpretation_paragraphs_unassessed']==0,'comparison_precision_at_least_95_percent':precision is not None and precision>=.95,'comparison_recall_at_least_90_percent':recall is not None and recall>=.90,'all_gold_comparisons_assessed':counts['comparison_unassessed']==counts['comparison_gold_unassessed']==0,'rubric_at_least_3_of_4':all(row['mean']is not None and row['mean']>=3 and row['unassessed']==0 for row in quality.values())}
 return {'schema_version':ACTUAL_VERSION,'release_set_id':manifest['release_set_id'],'release_set_digest':_digest(manifest),'annotation_kind':ACTUAL_KIND,'annotation_provenance':dict(provenance),'source_scope':dict(scope),'human_attestation_supplied':False,**counts,
  'claim_support_precision':support,'claim_assessment_coverage':_fraction(counts['claims_assessed'],counts['claims']),'exact_quote_binding_precision':_fraction(counts['quote_bound_claims'],counts['claims']),'material_fact_coverage':coverage,'interpretation_support_precision':paragraph_support,'interpretation_assessment_coverage':_fraction(counts['interpretation_paragraphs_assessed'],counts['interpretation_paragraphs']),'contradiction_precision':precision,'contradiction_recall':recall,'report_quality_rubric':quality,'full_report_rate':full,'median_wall_seconds':statistics.median(walls),'p95_wall_seconds':p95,'minimum_questions':minimum,'enough_release_questions':enough,'bounded_dataset_targets':targets,'bounded_dataset_target_met':all(targets.values()),'research_quality_gate_met':False,'samples':rows,
  'qualification_note':'Actual-source receipt/automated gold-rule annotations are declared source-bound inputs, not authenticated network capture or human review. Quote integrity, limited gold-rule support, interpretation support, unassessed comparisons, coverage, rubric and wall timings have separate denominators. Possible conflicts do not prove a source false. This bounded set cannot establish production research quality or an SLO.'}


def evaluate(release_set):
 if isinstance(release_set,dict)and release_set.get('annotation_kind')==ACTUAL_KIND:return _quality_actual(release_set)
 return _legacy_evaluate(release_set)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('manifest');p.add_argument('--output');a=p.parse_args();result=evaluate(json.loads(Path(a.manifest).read_text()));encoded=json.dumps(result,indent=2)+'\n'
 if a.output:Path(a.output).write_text(encoded)
 else:print(encoded,end='')
