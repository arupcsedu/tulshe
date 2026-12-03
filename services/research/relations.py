"""Narrow, source-bound comparisons of explicit English date/value statements.

These are possible discrepancies, never semantic contradiction or independent
corroboration judgments. Missing patterns mean unassessed, not agreement.
"""
import hashlib,json,re

LEGACY_VERSION='explicit-source-facts-v1'
VERSION='explicit-source-facts-v2'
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

def _legacy_analyze(sources):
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
       'method':LEGACY_VERSION,'entity':key[0],'attribute':key[1],'unit':key[2],'as_of':key[3],
       'evidence':evidence,'independent':False,'status':'unresolved' if left['value']!=right['value'] else 'same-publisher-only'}
    record['id']='relation_'+hashlib.sha256(json.dumps(record,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()[:20]
    relations.append(record)
    if len(relations)>=MAX_RELATIONS:return relations
 return relations


# A deliberately narrow additional family: source-reported, disjoint Hubble
# measurement ranges. It records the source's stated tension, not an adjudication
# of which cosmological model or measurement is correct. Other prose is unassessed.
_HUBBLE = re.compile(
 r"Hubble\s+[Cc]onstant[^.!?]{0,180}?\b(?:about|around|of|is|=)\s*"
 r"(?P<lower>[0-9]{1,3}(?:\.[0-9]{1,6})?)"
 r"(?:\s*(?:[-–−]|to)\s*(?P<upper>[0-9]{1,3}(?:\.[0-9]{1,6})?))?\s*"
 r"(?:kilometers|kilometres)\s+per\s+second\s+per\s+megaparsec", re.I)
_DISAGREEMENT = re.compile(r'\bmeasurements?\b[^.!?]{0,300}\bdo(?:es)? not agree\b|\b(?:scientists|researchers|astronomers) call\b[^.!?]{0,140}\b(?:discrepancy|tension)\b', re.I)
_NEGATED_DISAGREEMENT = re.compile(r'\b(?:no|without) (?:evidence of |sign of )?(?:tension|disagreement|discrepancy)\b|\b(?:tension|disagreement|discrepancy) (?:is |has been |was )?(?:resolved|explained away)\b', re.I)


def _identity(record):
 return 'relation_'+hashlib.sha256(json.dumps(record,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()[:20]


def _reported_measurements(source):
 from decimal import Decimal
 passage=source['passage']
 if hashlib.sha256(passage.encode()).hexdigest()!=source['digest']:return []
 found=[]
 for match in _HUBBLE.finditer(passage):
  lower=Decimal(match['lower']);upper=Decimal(match['upper'] or match['lower'])
  if not 1<=lower<=upper<=200:continue
  # Include the exact surrounding sentence, avoiding decimal/full-stop confusion.
  starts=[m.end() for m in re.finditer(r'[.!?]\s+(?=[A-Z])',passage[:match.start()])]
  start=starts[-1] if starts else 0
  ending=re.search(r'[.!?](?:\s+(?=[A-Z])|$)',passage[match.end():])
  end=match.end()+ending.start()+1 if ending else min(len(passage),match.end()+160)
  if end-start>700:start=match.start();end=match.end()
  quote=passage[start:end].strip()
  fact={'source_id':source['id'],'source_digest':source['digest'],'quote':quote,
        'entity':'hubble constant','attribute':'reported_expansion_rate','unit':'km/s/Mpc',
        'as_of':None,'value':str(lower) if lower==upper else str(lower)+'–'+str(upper),
        'lower':str(lower),'upper':str(upper)}
  found.append((match.start(),match.end(),fact))
  if len(found)>=MAX_FACTS_PER_SOURCE:break
 relations=[]
 for i,(a_start,a_end,left) in enumerate(found):
  for b_start,b_end,right in found[i+1:]:
   if b_start-a_end>1800:continue
   context=passage[max(0,a_start-400):min(len(passage),b_end+400)]
   if not _DISAGREEMENT.search(context) or _NEGATED_DISAGREEMENT.search(context):continue
   if not (Decimal(left['upper'])<Decimal(right['lower']) or Decimal(right['upper'])<Decimal(left['lower'])):continue
   record={'kind':'possible_conflict','method':VERSION,'entity':'hubble constant',
           'attribute':'reported_expansion_rate','unit':'km/s/Mpc','as_of':None,
           'evidence':[left,right],'independent':False,'status':'source-reported-measurement-tension'}
   record['id']=_identity(record);relations.append(record)
   if len(relations)>=MAX_RELATIONS:return relations
 return relations


def analyze(sources,*,policy=VERSION):
 if policy not in {LEGACY_VERSION,VERSION}:raise ValueError('Unknown source relation policy')
 rows=_legacy_analyze(sources)
 if policy==LEGACY_VERSION:return rows
 for row in rows:
  row.pop('id');row['method']=VERSION;row['id']=_identity(row)
 for source in sources[:MAX_SOURCES]:
  for row in _reported_measurements(source):
   if len(rows)>=MAX_RELATIONS:return rows
   if not any(existing['id']==row['id'] for existing in rows):rows.append(row)
 return rows


def annotate(sources,claims,*,policy=VERSION):
 relations=analyze(sources,policy=policy)
 conflicting=[fact for row in relations if row['kind']=='possible_conflict' for fact in row['evidence']]
 for source in sources:
  source['conflict']=any(fact['source_id']==source['id'] for fact in conflicting)
 for claim in claims:
  claim['conflict']=any(fact['source_id'] in claim['source_ids'] and fact['quote'] in claim['text'] for fact in conflicting)
 return relations


def verify(report,*,expected_policy=None):
 pins=report.get('component_pins',{});plan=report.get('plan',{});audit=report.get('audit',{})
 markers=[part.get(key) for part,key in [(pins,'source_relation_policy'),(plan,'source_relation_policy'),(audit,'source_relation_method')] if isinstance(part,dict)]
 markers=[value for value in markers if value is not None]
 required=expected_policy is not None or bool(markers) or isinstance(pins,dict) and pins.get('pipeline_release_id') in {'wikipedia-qwen38-verified-quotes-v2','wikipedia-qwen38-verified-quotes-v3'}
 if expected_policy is not None:markers.append(expected_policy)
 if any(value not in {LEGACY_VERSION,VERSION} for value in markers) or len(set(markers))>1:return False
 if 'evidence_relations' not in report:return not required
 rows=report['evidence_relations']
 if not isinstance(rows,list):return False
 methods={row.get('method') for row in rows if isinstance(row,dict)}
 if len(methods)>1 or any(method not in {LEGACY_VERSION,VERSION} for method in methods):return False
 policy=markers[0] if markers else next(iter(methods),VERSION)
 if methods and methods!={policy}:return False
 if rows!=analyze(report['sources'],policy=policy):return False
 sources=[dict(row) for row in report['sources']];claims=[dict(row) for row in report['claims']]
 annotate(sources,claims,policy=policy)
 return all(a.get('conflict')==b.get('conflict') for a,b in zip(sources,report['sources'])) and all(a.get('conflict')==b.get('conflict') for a,b in zip(claims,report['claims']))
