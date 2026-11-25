"""Narrow, source-bound comparisons of explicit English date/value statements.

These are possible discrepancies, never semantic contradiction or independent
corroboration judgments. Missing patterns mean unassessed, not agreement.
"""
import hashlib,json,re

VERSION='explicit-source-facts-v1'
MAX_SOURCES=20
MAX_FACTS_PER_SOURCE=12
MAX_RELATIONS=32
ENTITY=r"(?P<entity>[A-Z][\w &'’()\-]{1,80}?)"
START=r"(?:^|(?<=[.!?])\s+)"
PATTERNS=[
 re.compile(START+ENTITY+r" (?:was|is) (?P<attribute>founded|established|opened|launched|born) in (?P<value>[12][0-9]{3})(?=[.,;\s]|$)"),
 re.compile(START+ENTITY+r" has (?:a )?(?P<attribute>population|capacity|length|height) of (?P<value>[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]{1,6})?|[0-9]{1,12}(?:\.[0-9]{1,6})?) (?P<unit>people|residents|metres|meters|kilometres|kilometers|seats|megawatts)(?: (?:in|as of) (?P<as_of>[12][0-9]{3}))?(?=[.,;\s]|$)"),
]

def _number(value):
 from decimal import Decimal
 return format(Decimal(value.replace(',','')).normalize(),'f')

def facts(source):
 passage=source['passage']
 if hashlib.sha256(passage.encode()).hexdigest()!=source['digest']:return []
 result=[]
 for pattern in PATTERNS:
  for match in pattern.finditer(passage):
   data=match.groupdict();quote=match.group(0).lstrip()
   unit=data.get('unit') or 'year'
   unit={'residents':'people','meters':'metres','kilometers':'kilometres'}.get(unit,unit)
   result.append({'source_id':source['id'],'source_digest':source['digest'],'quote':quote,
      'entity':' '.join(data['entity'].casefold().split()),'attribute':data['attribute'],'unit':unit,
      'as_of':data.get('as_of'),'value':_number(data['value'])})
   if len(result)>=MAX_FACTS_PER_SOURCE:return result
 return result

def analyze(sources):
 groups={}
 for source in sources[:MAX_SOURCES]:
  for fact in facts(source):
   key=tuple(fact[name] for name in ('entity','attribute','unit','as_of'))
   groups.setdefault(key,[]).append(fact)
 relations=[];seen=set()
 for key,items in sorted(groups.items(),key=lambda item:repr(item[0])):
  for i,left in enumerate(items):
   for right in items[i+1:]:
    # Identical mirrors and repetitions cannot establish corroboration.
    if left['source_id']==right['source_id'] or left['source_digest']==right['source_digest']:continue
    evidence=sorted([left,right],key=lambda row:(row['source_id'],row['quote']))
    identity=tuple((row['source_id'],row['quote']) for row in evidence)
    if identity in seen:continue
    seen.add(identity)
    record={'kind':'possible_conflict' if left['value']!=right['value'] else 'source_agreement',
       'method':VERSION,'entity':key[0],'attribute':key[1],'unit':key[2],'as_of':key[3],
       'evidence':evidence,'independent':False,'status':'unresolved' if left['value']!=right['value'] else 'same-publisher-only'}
    record['id']='relation_'+hashlib.sha256(json.dumps(record,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()[:20]
    relations.append(record)
    if len(relations)>=MAX_RELATIONS:return relations
 return relations

def annotate(sources,claims):
 relations=analyze(sources)
 conflicting=[fact for row in relations if row['kind']=='possible_conflict' for fact in row['evidence']]
 for source in sources:
  source['conflict']=any(fact['source_id']==source['id'] for fact in conflicting)
 for claim in claims:
  claim['conflict']=any(fact['source_id'] in claim['source_ids'] and fact['quote'] in claim['text'] for fact in conflicting)
 return relations

def verify(report,*,expected_policy=None):
 pins=report.get('component_pins',{});plan=report.get('plan',{});audit=report.get('audit',{})
 markers=[part.get(key) for part,key in [(pins,'source_relation_policy'),(plan,'source_relation_policy'),(audit,'source_relation_method')] if isinstance(part,dict)]
 required=expected_policy is not None or any(value is not None for value in markers) or isinstance(pins,dict) and pins.get('pipeline_release_id') in {'wikipedia-qwen38-verified-quotes-v2','wikipedia-qwen38-verified-quotes-v3'}
 if expected_policy is not None and expected_policy!=VERSION or any(value is not None and value!=VERSION for value in markers):return False
 if 'evidence_relations' not in report:return not required
 if report['evidence_relations']!=analyze(report['sources']):return False
 sources=[dict(row) for row in report['sources']];claims=[dict(row) for row in report['claims']]
 annotate(sources,claims)
 return all(a.get('conflict')==b.get('conflict') for a,b in zip(sources,report['sources'])) and all(a.get('conflict')==b.get('conflict') for a,b in zip(claims,report['claims']))
