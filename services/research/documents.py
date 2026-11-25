"""Local exact-excerpt research over explicitly selected workspace UTF-8 files.

No search, model, provider, network fetch or filesystem authority is supplied by
document text. API callers load authorized original bytes separately.
"""
from __future__ import annotations
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re

from .engine import ResearchError,verify_report
from .report import DOCUMENT_RELEASE,DOCUMENT_ROUTE,attach_sections
from .relations import annotate,VERSION as RELATION_VERSION

MODEL = 'workspace-text-extractive'
RELEASE = DOCUMENT_RELEASE
ROUTE = DOCUMENT_ROUTE
MAX_DOCUMENTS = 8
MAX_DOCUMENT_BYTES = 256*1024
MAX_INPUT_BYTES = 1024*1024
MAX_QUESTION_BYTES = 7872
MAX_PASSAGE_CHARS = 1600
VERIFIER = 'workspace-text-byte-range-sha256-v1'
SOURCE_SCOPE = 'selected-workspace-text-v1'
SOURCE_FIELDS = {'id','title','url','retrieved_at','passage','digest','source_kind',
                 'asset_id','full_asset_sha256','start_byte','end_byte','filename','expires_at','conflict'}
_SOURCE_RECORDS=[{'file':name,'sha256':hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()}
                 for name in ['documents.py','engine.py','report.py','relations.py']]
_PIPELINE_DIGEST=hashlib.sha256(json.dumps(_SOURCE_RECORDS,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def component_pins():
    # Bind loaded code, never re-advertise edited mounted source from an old process.
    return {'version':1,'pipeline_release_id':RELEASE,'pipeline_digest':_PIPELINE_DIGEST,
            'verifier':VERIFIER,'source_scope':SOURCE_SCOPE}


def _require(condition,code='DOCUMENT_SOURCE_INVALID'):
    if not condition:raise ResearchError(code,'The selected workspace text evidence is unavailable or invalid.')


def _text(value,maximum=None):
    _require(isinstance(value,str) and '\x00' not in value)
    try:raw=value.encode('utf-8')
    except UnicodeError:_require(False)
    _require(maximum is None or len(raw)<=maximum)
    return raw


def checked_question(question):
    _text(question,MAX_QUESTION_BYTES)
    _require(bool(question.strip()),'INVALID_INPUT')
    return question


def source_identity(asset_id,checksum,start,end):
    raw=json.dumps({'asset_id':asset_id,'full_asset_sha256':checksum,'start_byte':start,'end_byte':end},sort_keys=True,separators=(',',':')).encode()
    return 'document_'+hashlib.sha256(raw).hexdigest()


def _date(value):
    _require(isinstance(value,str))
    try:instant=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError:_require(False)
    _require(instant.tzinfo is not None)
    return instant


def verify_source(source):
    """Validate local metadata and captured-slice identity without any fetch."""
    _require(isinstance(source,dict) and set(source)==SOURCE_FIELDS)
    _require(source['source_kind']=='workspace_text')
    asset=source['asset_id'];checksum=source['full_asset_sha256']
    _require(isinstance(asset,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}',asset))
    _require(isinstance(checksum,str) and re.fullmatch(r'[a-f0-9]{64}',checksum))
    start=source['start_byte'];end=source['end_byte']
    _require(type(start) is int and type(end) is int and 0<=start<end<=MAX_DOCUMENT_BYTES)
    passage=source['passage'];raw=_text(passage)
    _require(bool(passage.strip()) and len(passage)<=MAX_PASSAGE_CHARS and len(raw)==end-start)
    _require(source['digest']==hashlib.sha256(raw).hexdigest())
    _require(source['id']==source_identity(asset,checksum,start,end))
    _require(source['url']==f'workspace-text:{asset}#bytes={start}-{end}')
    _text(source['filename']);_text(source['title'])
    _require(bool(source['filename']) and len(source['filename'])<=255 and source['title']==source['filename'])
    _require(type(source['conflict']) is bool)
    _require(_date(source['expires_at'])>_date(source['retrieved_at']))


def _checked_documents(documents,instant):
    _require(isinstance(documents,list) and 1<=len(documents)<=MAX_DOCUMENTS,'DOCUMENT_LIMIT_EXCEEDED')
    checked=[];ids=set();total=0
    for document in documents:
        _require(isinstance(document,dict) and set(document)=={'id','checksum','size_bytes','mime_type','expires_at','filename','content'})
        ident=document['id'];raw=document['content']
        _require(isinstance(ident,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}',ident) and ident not in ids)
        _require(isinstance(raw,bytes) and type(document['size_bytes']) is int
                 and 1<=document['size_bytes']==len(raw)<=MAX_DOCUMENT_BYTES,'DOCUMENT_LIMIT_EXCEEDED')
        total+=len(raw);_require(total<=MAX_INPUT_BYTES,'DOCUMENT_LIMIT_EXCEEDED')
        _require(document['mime_type']=='text/plain' and document['checksum']==hashlib.sha256(raw).hexdigest())
        _text(document['filename']);_require(bool(document['filename']) and len(document['filename'])<=255)
        _require(_date(document['expires_at'])>instant,'DOCUMENT_SOURCE_UNAVAILABLE')
        try:text=raw.decode('utf-8')
        except UnicodeError:_require(False,'DOCUMENT_TEXT_INVALID')
        _require('\x00' not in text,'DOCUMENT_TEXT_INVALID')
        ids.add(ident);checked.append((document,text))
    return checked,total


def _passages(text):
    position=0;byte_position=0
    while position<len(text):
        end=min(position+MAX_PASSAGE_CHARS,len(text))
        if end<len(text):
            # Prefer a nearby line/word boundary, preserving every original byte.
            floor=position+MAX_PASSAGE_CHARS//2
            boundary=text.rfind('\n',floor,end)
            if boundary<0:boundary=text.rfind(' ',floor,end)
            if boundary>=0:end=boundary+1
        passage=text[position:end];size=len(passage.encode('utf-8'))
        if passage.strip():yield byte_position,byte_position+size,passage
        byte_position+=size;position=end


def run_document_research(question,mode,documents,*,cancelled=lambda:False,now=lambda:datetime.now(timezone.utc)):
    """Return verified lexical excerpts with honest local byte/character usage."""
    checked_question(question)
    _require(mode in {'research_brief','deep_research'},'UNSUPPORTED_MODE')
    instant=now();_require(isinstance(instant,datetime) and instant.tzinfo is not None)
    checked,total=_checked_documents(documents,instant)
    maximum=24 if mode=='deep_research' else 12
    ignored={'a','an','the','and','or','of','in','to','for','is','are','what','how','which','from','with','please','research','document','documents'}
    terms=set(re.findall(r'\w+',question.casefold()))-ignored
    candidates=[];reason='local_excerpts';unresolved=[]
    for index,(document,text) in enumerate(checked):
        if cancelled():reason='cancelled';break
        for start,end,passage in _passages(text):
            if cancelled():reason='cancelled';break
            score=len(terms & set(re.findall(r'\w+',passage.casefold())))
            if score:candidates.append((score,index,start,end,passage,document))
        if reason=='cancelled':break
    ranked=sorted(candidates,key=lambda row:(-row[0],row[1],row[2]))
    # Give every matching selected document its best excerpt before filling
    # remaining slots; this is lexical coverage, never semantic corroboration.
    selected=[];represented=set();used=set();passages=set()
    for row in ranked:
        if row[1] not in represented and row[4] not in passages:
            selected.append(row);represented.add(row[1]);used.add((row[1],row[2]));passages.add(row[4])
            if len(selected)==maximum:break
    for row in ranked:
        if len(selected)==maximum:break
        if (row[1],row[2]) not in used and row[4] not in passages:
            selected.append(row);used.add((row[1],row[2]));passages.add(row[4])
    if cancelled():reason='cancelled'
    sources=[];claims=[]
    retrieved=instant.astimezone(timezone.utc).isoformat()
    for _score,_index,start,end,passage,document in selected:
        source={'id':source_identity(document['id'],document['checksum'],start,end),
            'title':document['filename'],'filename':document['filename'],
            'url':f"workspace-text:{document['id']}#bytes={start}-{end}",
            'retrieved_at':retrieved,'passage':passage,'digest':hashlib.sha256(passage.encode('utf-8')).hexdigest(),
            'source_kind':'workspace_text','asset_id':document['id'],'full_asset_sha256':document['checksum'],
            'start_byte':start,'end_byte':end,'expires_at':document['expires_at'],'conflict':False}
        verify_source(source);sources.append(source)
        claims.append({'id':'claim_'+str(len(claims)+1),'text':passage,'source_ids':[source['id']],'supported':True,'conflict':False})
    if not claims and reason!='cancelled':reason='no_matching_excerpts'
    unresolved.append('Only lexical matches in the selected workspace text files were checked; this report uses no model, web search, or independent corroboration.')
    if reason=='cancelled':unresolved.append('Local document research stopped before all matching passages were checked.')
    elif not claims:unresolved.append('No usable exact excerpt matched the question in the selected documents.')
    elif len(ranked)>maximum:unresolved.append('Additional matching passages were omitted under the admitted excerpt limit.')
    relations=annotate(sources,claims)
    if any(row['kind']=='possible_conflict' for row in relations):
        unresolved.append('Captured explicit date/value statements may disagree. These bounded syntactic flags need human interpretation; no semantic contradiction was established.')
    report={'title':question.strip()[:160],'summary':'\n\n'.join(claim['text'] for claim in claims) or 'No verified matching workspace-document excerpts were available.',
        'claims':claims,'sources':sources,'coverage':'partial' if claims else 'none','completion_reason':reason,
        'unresolved_questions':unresolved,'budget':{'kind':'workspace_text','documents_used':len(checked),'documents_limit':MAX_DOCUMENTS,
            'input_bytes_used':total,'input_bytes_limit':MAX_INPUT_BYTES,'captured_passages_used':len(sources),'captured_passages_limit':maximum,
            'captured_chars_used':sum(len(source['passage']) for source in sources),'captured_chars_limit':maximum*MAX_PASSAGE_CHARS},
        'component_pins':component_pins(),'evidence_relations':relations,
        'plan':{'question':question,'mode':mode,'read_only':True,'synthesis':'local-lexical-exact-excerpts',
                'source_scope':SOURCE_SCOPE,'source_relation_policy':RELATION_VERSION},
        'qualification':{'profile':'workspace-text-read-only','synthetic_corpus':False,'live_search':False,'llm_synthesis':False,
            'independent_corroboration':False,'human_audited':False,'qualified':False,'paid_upstream_calls':False,'source_scope':SOURCE_SCOPE},
        'audit':{'verified_claims':len(claims),'retained_sources':len(sources),'claim_support_method':VERIFIER,
                 'source_relation_method':RELATION_VERSION,'model_calls':0,'search_calls':0,'provider_calls':0}}
    attach_sections(report)
    verify_report(report,allow_workspace_sources=True,source_relation_policy=RELATION_VERSION)
    return report
