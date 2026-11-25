"""Bind private workspace text bytes without storing filenames in quote data."""
from contextlib import contextmanager,ExitStack
from datetime import datetime,timezone
import hashlib
import re
from fastapi import HTTPException

from services.research import documents
from services.research.engine import ResearchError,verify_report

SNAPSHOT_FIELDS={'id','checksum','size_bytes','mime_type','expires_at'}


def _require(condition,code='DOCUMENT_SOURCE_UNAVAILABLE'):
    if not condition:raise ResearchError(code,'The selected workspace document is unavailable or changed.')


def _instant(value):
    if isinstance(value,str):
        try:value=datetime.fromisoformat(value.replace('Z','+00:00'))
        except ValueError:_require(False)
    _require(isinstance(value,datetime) and value.tzinfo is not None)
    return value.astimezone(timezone.utc)


def _utcnow():return datetime.now(timezone.utc)


def _snapshot(row):
    return {'id':row['id'],'checksum':row['checksum'],'size_bytes':row['size_bytes'],
            'mime_type':row['mime_type'],'expires_at':_instant(row['expires_at']).isoformat()}


def _rows(conn,workspace_id,project_id,ids):
    _require(isinstance(ids,list) and 1<=len(ids)<=documents.MAX_DOCUMENTS,'DOCUMENT_LIMIT_EXCEEDED')
    _require(all(isinstance(ident,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,160}',ident) for ident in ids))
    _require(len(ids)==len(set(ids)))
    project=conn.execute('SELECT id FROM projects WHERE id=%s AND workspace_id=%s AND archived=false',(project_id,workspace_id)).fetchone()
    _require(bool(project))
    result=[];total=0
    for ident in ids:
        row=conn.execute('SELECT * FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s',(ident,workspace_id,project_id)).fetchone()
        _require(row is not None and row['workspace_id']==workspace_id and row['project_id']==project_id
                 and row['status']=='ready' and _instant(row['expires_at'])>_utcnow())
        _require(row['mime_type']=='text/plain' and type(row['size_bytes']) is int
                 and 1<=row['size_bytes']<=documents.MAX_DOCUMENT_BYTES,'DOCUMENT_LIMIT_EXCEEDED')
        total+=row['size_bytes'];_require(total<=documents.MAX_INPUT_BYTES,'DOCUMENT_LIMIT_EXCEEDED')
        result.append(row)
    return result


def _snapshot_rows(conn,workspace_id,project_id,snapshots):
    _require(isinstance(snapshots,list) and all(isinstance(s,dict) and set(s)==SNAPSHOT_FIELDS for s in snapshots))
    for snapshot in snapshots:
        _require(isinstance(snapshot['checksum'],str) and re.fullmatch(r'[a-f0-9]{64}',snapshot['checksum'])
                 and type(snapshot['size_bytes']) is int and snapshot['mime_type']=='text/plain')
    rows=_rows(conn,workspace_id,project_id,[s['id'] for s in snapshots])
    for snapshot,row in zip(snapshots,rows):
        actual=_snapshot(row)
        _require(all(snapshot[k]==actual[k] for k in SNAPSHOT_FIELDS-{'expires_at'})
                 and _instant(snapshot['expires_at'])==_instant(actual['expires_at']))
    return rows


@contextmanager
def load_documents(conn,workspace_id,project_id,snapshots):
    """Yield authorized original bytes; plaintext contexts close before return."""
    from . import assets
    try:rows=_snapshot_rows(conn,workspace_id,project_id,snapshots)
    except ResearchError:raise
    except (OSError,ValueError,TypeError,KeyError,AttributeError,UnicodeError):
        raise ResearchError('DOCUMENT_SOURCE_UNAVAILABLE','Workspace document metadata could not be verified') from None
    with ExitStack() as stack:
        loaded=[]
        try:
            for row in rows:
                assets.assert_safe(conn,row)
                clear=stack.enter_context(assets.plaintext(row))
                with clear.open('rb') as stream:raw=stream.read(documents.MAX_DOCUMENT_BYTES+1)
                _require(len(raw)==row['size_bytes'] and hashlib.sha256(raw).hexdigest()==row['checksum'])
                try:text=raw.decode('utf-8')
                except UnicodeError:_require(False,'DOCUMENT_TEXT_INVALID')
                _require('\x00' not in text,'DOCUMENT_TEXT_INVALID')
                loaded.append({**_snapshot(row),'filename':row['filename'],'content':raw})
            documents._checked_documents(loaded,_utcnow())
        except ResearchError:raise
        except (OSError,ValueError,TypeError,KeyError,AttributeError,UnicodeError,HTTPException):
            raise ResearchError('DOCUMENT_SOURCE_UNAVAILABLE','Workspace document bytes could not be verified') from None
        yield loaded


def bind_sources(conn,workspace_id,project_id,asset_ids):
    """Verify bytes before any hold; retain only hash/size/MIME/expiry authority."""
    try:
        snapshots=[_snapshot(row) for row in _rows(conn,workspace_id,project_id,asset_ids)]
        with load_documents(conn,workspace_id,project_id,snapshots):pass
        return snapshots
    except ResearchError:raise
    except (OSError,ValueError,TypeError,KeyError,AttributeError,UnicodeError):
        raise ResearchError('DOCUMENT_SOURCE_UNAVAILABLE','Workspace document binding could not be verified') from None


def validate_publication(conn,quote,report):
    """Recheck fresh eligibility and every retained exact original byte range."""
    try:
        from . import document_lifecycle
        _require(document_lifecycle.live(conn,quote))
        pins=documents.component_pins()
        _require(quote.get('route')==documents.ROUTE and quote.get('release_id')==documents.RELEASE
                 and quote.get('mode') in {'research_brief','deep_research'},'DOCUMENT_PROFILE_CHANGED')
        accepted=quote.get('research_document_pins');retained=report.get('component_pins')
        _require(isinstance(accepted,dict) and isinstance(retained,dict)
                 and type(accepted.get('version')) is int and type(retained.get('version')) is int
                 and accepted==pins and retained==pins,'DOCUMENT_PROFILE_CHANGED')
        documents.checked_question(quote['input']['prompt'])
        snapshots=quote['document_sources']
        _require(quote['input'].get('asset_ids')==[s['id'] for s in snapshots])
        with load_documents(conn,quote['workspace_id'],quote['project_id'],snapshots) as loaded:
            by_id={d['id']:d for d in loaded}
            verify_report(report,allow_workspace_sources=True)
            for source in report['sources']:
                _require(source.get('source_kind')=='workspace_text' and source['asset_id'] in by_id)
                original=by_id[source['asset_id']];start=source['start_byte'];end=source['end_byte']
                _require(source['full_asset_sha256']==original['checksum'] and source['filename']==original['filename']
                         and _instant(source['expires_at'])==_instant(original['expires_at'])
                         and source['passage'].encode('utf-8')==original['content'][start:end])
            maximum=24 if quote['mode']=='deep_research' else 12
            expected={'kind':'workspace_text','documents_used':len(loaded),'documents_limit':documents.MAX_DOCUMENTS,
                'input_bytes_used':sum(len(d['content']) for d in loaded),'input_bytes_limit':documents.MAX_INPUT_BYTES,
                'captured_passages_used':len(report['sources']),'captured_passages_limit':maximum,
                'captured_chars_used':sum(len(s['passage']) for s in report['sources']),'captured_chars_limit':maximum*documents.MAX_PASSAGE_CHARS}
            budget=report.get('budget')
            _require(isinstance(budget,dict) and set(budget)==set(expected)
                     and all(type(budget[key]) is int for key in expected if key!='kind')
                     and budget==expected and len(report['sources'])<=maximum
                     and report['coverage']==('partial' if report['claims'] else 'none'))
        _require(document_lifecycle.live(conn,quote))
    except ResearchError:raise
    except (OSError,ValueError,TypeError,KeyError,AttributeError,UnicodeError,OverflowError,RecursionError):
        raise ResearchError('DOCUMENT_SOURCE_UNAVAILABLE','The report differs from the selected workspace document bytes or authority') from None
