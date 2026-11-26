"""Reference-only organization of already verified research evidence.

Layout never creates a factual claim, changes evidence/coverage, or authorizes
another model call. The caller still verifies captured sources and quotations.
"""
from .engine import ResearchError

VERSION = 'verified-evidence-sections-v1'
FROZEN_RELEASE = 'fixture-research-v2'
LIVE_RELEASE = 'wikipedia-research-v2'
MODEL_RELEASE = 'wikipedia-qwen38-verified-quotes-v3'
WEB_RELEASE = 'approved-web-extractive-v2'
DOCUMENT_RELEASE = 'workspace-text-research-v1'
DOCUMENT_ROUTE = 'workspace-documents-readonly'
REPORT_RELEASES = {
    'fixture-sglang':FROZEN_RELEASE,
    'wikipedia-readonly':LIVE_RELEASE,
    'wikipedia-qwen38-research':MODEL_RELEASE,
    'approved-web-readonly':WEB_RELEASE,
    'approved-web-qwen38-research':'approved-web-grounded-reasoning-v1',
    'original-corpus-qwen38-reasoning':'original-corpus-native-reasoning-v1',
    DOCUMENT_ROUTE:DOCUMENT_RELEASE,
}
TITLES = {
    'executive_summary':'Executive findings',
    'background':'Background',
    'findings':'Findings',
    'methods':'Methods',
    'applications':'Applications',
    'timeline':'Timeline',
    'risks':'Risks and tradeoffs',
    'discrepancies':'Possible source discrepancies',
    'limitations':'Limitations and open questions',
}
THEMATIC_KINDS = ('background','findings','methods','applications','timeline','risks')
_FIELDS = {'id','kind','title','claim_ids','relation_ids','notes'}


def _require(condition):
    if not condition:
        raise ResearchError('REPORT_LAYOUT_INVALID','The research report layout does not match its verified evidence.')


def _ids(values,maximum):
    _require(isinstance(values,list) and len(values)<=maximum)
    _require(all(isinstance(value,str) and 1<=len(value)<=160 for value in values))
    for value in values:
        try:value.encode('utf-8')
        except UnicodeError:_require(False)
    _require(len(values)==len(set(values)))
    return values


def _evidence(report):
    _require(isinstance(report,dict))
    claims=report.get('claims');sources=report.get('sources');notes=report.get('unresolved_questions')
    _require(isinstance(claims,list) and len(claims)<=200)
    _require(isinstance(sources,list) and len(sources)<=128 and all(isinstance(source,dict) for source in sources))
    source_ids=_ids([source.get('id') for source in sources],128)
    _require(all(isinstance(claim,dict) and claim.get('supported') is True
                 and isinstance(claim.get('source_ids'),list) and claim['source_ids']
                 for claim in claims))
    ids=_ids([claim.get('id') for claim in claims],200)
    for claim in claims:
        refs=_ids(claim['source_ids'],128)
        _require(bool(refs) and all(ident in source_ids for ident in refs)
                 and isinstance(claim.get('text'),str) and bool(claim['text']))
        try:claim['text'].encode('utf-8')
        except UnicodeError:_require(False)
    _require(isinstance(notes,list) and len(notes)<=64
             and all(isinstance(note,str) and len(note)<=2000 for note in notes))
    for note in notes:
        try:note.encode('utf-8')
        except UnicodeError:_require(False)
    relations=report.get('evidence_relations',[])
    _require(isinstance(relations,list) and len(relations)<=128
             and all(isinstance(relation,dict) for relation in relations))
    _ids([relation.get('id') for relation in relations],128)
    conflicts=[claim['id'] for claim in claims if claim.get('conflict') is True]
    relation_ids=[relation['id'] for relation in relations if relation.get('kind')=='possible_conflict']
    return ids,conflicts,relation_ids,notes


def _section(kind,claims=(),relations=(),notes=()):
    return {'id':'section_'+kind,'kind':kind,'title':TITLES[kind],
            'claim_ids':list(claims),'relation_ids':list(relations),'notes':list(notes)}


def attach_sections(report,categories=None):
    """Attach a bounded deterministic view; category labels confer no support."""
    ids,conflicts,relations,notes=_evidence(report)
    categories={} if categories is None else categories
    _require(isinstance(categories,dict) and all(key in ids and value in THEMATIC_KINDS
                                               for key,value in categories.items()))
    sections=[]
    if ids:sections.append(_section('executive_summary',ids[:3]))
    for kind in THEMATIC_KINDS:
        selected=[ident for ident in ids if categories.get(ident,'findings')==kind]
        if selected:sections.append(_section(kind,selected))
    if conflicts or relations:sections.append(_section('discrepancies',conflicts,relations))
    sections.append(_section('limitations',notes=notes))
    report['layout_version']=VERSION;report['sections']=sections
    verify_sections(report)
    return report


def verify_sections(report):
    """Accept old reports unchanged; strictly verify every present layout."""
    _require(isinstance(report,dict))
    present=('layout_version' in report,'sections' in report)
    if present==(False,False):return
    _require(present==(True,True) and report['layout_version']==VERSION)
    ids,conflicts,relations,notes=_evidence(report)
    sections=report['sections']
    _require(isinstance(sections,list) and 1<=len(sections)<=10)
    kinds=[];seen_claims=[]
    for section in sections:
        _require(isinstance(section,dict) and set(section)==_FIELDS)
        kind=section['kind'];_require(isinstance(kind,str) and kind in TITLES)
        _require(section['id']=='section_'+kind and section['title']==TITLES[kind])
        claim_ids=_ids(section['claim_ids'],200);relation_ids=_ids(section['relation_ids'],128)
        _require(isinstance(section['notes'],list) and section['notes']==(notes if kind=='limitations' else []))
        _require(all(ident in ids for ident in claim_ids))
        if kind=='executive_summary':
            _require(bool(ids) and claim_ids==ids[:3] and not relation_ids)
        elif kind in THEMATIC_KINDS:
            _require(bool(claim_ids) and not relation_ids
                     and claim_ids==[ident for ident in ids if ident in claim_ids])
            seen_claims.extend(claim_ids)
        elif kind=='discrepancies':
            _require(bool(conflicts or relations) and claim_ids==conflicts and relation_ids==relations)
        else:_require(not claim_ids and not relation_ids)
        kinds.append(kind)
    _require(len(kinds)==len(set(kinds)) and kinds==[kind for kind in TITLES if kind in kinds])
    _require(kinds[-1]=='limitations' and ('executive_summary' in kinds)==bool(ids))
    _require(('discrepancies' in kinds)==bool(conflicts or relations))
    _require(len(seen_claims)==len(ids) and set(seen_claims)==set(ids))
