"""Availability and erasure for reports derived from private workspace TXT files.

Only the local document route and its report exports participate. Financial and
inference receipts remain intact when copied source content is withdrawn.
"""
from datetime import datetime,timedelta,timezone
import re

from .db import transaction,jsonb,audit,now
from .errors import fail

ROUTE='workspace-documents-readonly'
MAX_FILES=8
MAX_FILE_BYTES=262144
MAX_TOTAL_BYTES=1048576
_FIELDS={'id','checksum','size_bytes','mime_type','expires_at'}
_TERMINAL={'completed','partial','failed','cancelled'}


def selected(quote):
    return isinstance(quote,dict) and quote.get('route')==ROUTE


def _instant(value):
    if isinstance(value,str):value=datetime.fromisoformat(value.replace('Z','+00:00'))
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('An aware document deadline is required')
    return value.astimezone(timezone.utc)


def _binding(quote):
    if not selected(quote) or quote.get('content_removed'):return None
    try:
        if quote.get('mode') not in {'research_brief','deep_research'}:return None
        workspace=quote.get('workspace_id');project=quote.get('project_id')
        if not isinstance(workspace,str) or not workspace or not isinstance(project,str) or not project:return None
        sources=quote.get('document_sources');inputs=quote.get('input')
        if not isinstance(sources,list) or not 1<=len(sources)<=MAX_FILES or not isinstance(inputs,dict):return None
        ids=[];deadlines=[]
        for source in sources:
            if not isinstance(source,dict) or set(source)!=_FIELDS:return None
            ident=source['id'];checksum=source['checksum'];size=source['size_bytes']
            if not isinstance(ident,str) or not 1<=len(ident)<=160 or not isinstance(checksum,str) or not re.fullmatch(r'[a-f0-9]{64}',checksum):return None
            ident.encode('utf-8')
            if type(size) is not int or not 1<=size<=MAX_FILE_BYTES or source['mime_type']!='text/plain':return None
            ids.append(ident);deadlines.append(_instant(source['expires_at']))
        if len(ids)!=len(set(ids)) or inputs.get('asset_ids')!=ids or sum(source['size_bytes'] for source in sources)>MAX_TOTAL_BYTES:return None
        pins=quote.get('research_document_pins')
        if (not isinstance(pins,dict) or type(pins.get('version')) is not int or pins['version']!=1
                or not isinstance(pins.get('pipeline_release_id'),str)
                or pins['pipeline_release_id']!=quote.get('release_id')):return None
        days=quote.get('retention_days')
        if type(days) is not int or not 1<=days<=180:return None
        deadline=min([_instant(quote['created_at'])+timedelta(days=days),*deadlines])
        if _instant(quote.get('document_source_expires_at'))!=deadline:return None
        return sources,ids,deadline
    except (ValueError,TypeError,KeyError,OverflowError,UnicodeError):return None


def expiry(quote):
    """Return the exact accepted deadline, or None for unrelated/malformed data."""
    binding=_binding(quote)
    return binding[2] if binding is not None else None


def live(conn,quote):
    """An unrelated route is unchanged; document metadata fails closed."""
    if not selected(quote):return True
    binding=_binding(quote)
    if binding is None:return False
    sources,ids,deadline=binding
    if deadline<=now():return False
    rows=conn.execute("SELECT id,workspace_id,project_id,status,checksum,size_bytes,mime_type,expires_at FROM assets WHERE workspace_id=%s AND project_id=%s AND id=ANY(%s)",
        (quote['workspace_id'],quote['project_id'],ids)).fetchall()
    by_id={row['id']:row for row in rows}
    if len(rows)!=len(ids) or len(by_id)!=len(ids):return False
    try:
        for source in sources:
            row=by_id.get(source['id'])
            if (not row or row['workspace_id']!=quote['workspace_id'] or row['project_id']!=quote['project_id']
                    or row['status']!='ready' or row['checksum']!=source['checksum']
                    or row['size_bytes']!=source['size_bytes'] or row['mime_type']!=source['mime_type']
                    or _instant(row['expires_at'])<=now()
                    or _instant(row['expires_at'])!=_instant(source['expires_at'])):return False
    except (ValueError,TypeError,KeyError,OverflowError):return False
    return deadline>now()


def assert_live(conn,quote):
    if not live(conn,quote):
        fail(410,'job_content_expired','A referenced workspace document is no longer available. Charge history remains visible.')


def asset_live(conn,row):
    """Report exports and copied exports retain their original report authority."""
    manifest=(row.get('metadata') or {}).get('manifest') or {}
    document_export=manifest.get('workspace_document_export') is True
    ident=manifest.get('source_job_id')
    if not isinstance(ident,str) or not 1<=len(ident)<=160:return not document_export
    report=conn.execute('SELECT j.payload,j.created_at,p.archived FROM jobs j JOIN projects p ON p.id=j.project_id AND p.workspace_id=j.workspace_id WHERE j.id=%s AND j.workspace_id=%s',
        (ident,row['workspace_id'])).fetchone()
    # Legacy exports remain on their existing validation/retention path.
    if not report or not selected(report['payload']):return not document_export
    if report['archived'] or report['payload'].get('content_removed'):return False
    return live(conn,report['payload'])


def assert_asset_live(conn,row):
    if not asset_live(conn,row):
        fail(410,'document_source_unavailable','This document export is unavailable because a referenced source is no longer retained.')


def _erase_job(conn,job,reason):
    if job['payload'].get('content_removed'):return False
    if job['state'] not in _TERMINAL:
        from . import jobs
        jobs.terminal(conn,job['workspace_id'],job['id'],'cancelled')
    from .retention import erased_payload
    conn.execute("UPDATE jobs SET output_text='',result=NULL,payload=%s,error=%s,updated_at=now() WHERE id=%s",
        (jsonb(erased_payload(job['payload'])),jsonb({'code':'result_withdrawn','message':'Copied document content is no longer retained. Charge history remains visible.'}),job['id']))
    conn.execute('DELETE FROM job_events WHERE job_id=%s',(job['id'],))
    conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
    conn.execute('UPDATE research_stages SET result_ciphertext=NULL WHERE job_id=%s',(job['id'],))
    audit(conn,job['workspace_id'],None,'job.content_erased',job['id'],{'reason':reason})
    return True


def _report_exports(conn,workspace,report_ids):
    if not report_ids:return []
    rows=conn.execute("""WITH RECURSIVE victims(id) AS (
      SELECT id FROM assets WHERE workspace_id=%s AND metadata->'manifest'->>'source_job_id'=ANY(%s)
      UNION
      SELECT a.id FROM assets a JOIN victims v ON
        (a.metadata->'manifest'->'master'->>'asset_id'=v.id OR
         a.metadata->'manifest'->'source_assets' @> jsonb_build_array(jsonb_build_object('asset_id',v.id)))
      WHERE a.workspace_id=%s
    ) UPDATE assets SET status='deleted',metadata=metadata||jsonb_build_object('deleted_at',now()::text)
      WHERE id IN (SELECT id FROM victims) AND status<>'deleted' RETURNING id""",
        (workspace,report_ids,workspace)).fetchall()
    if rows:
        from .rights import enqueue_asset
        enqueue_asset(conn,workspace,[row['id'] for row in rows])
    return rows


def _revoke_reports(conn,workspace,reports,reason):
    report_ids=[row['id'] for row in reports]
    if not report_ids:return {'jobs':0,'exports':0,'assets':0}
    exports=conn.execute("SELECT * FROM jobs WHERE workspace_id=%s AND payload->>'route'='editor-export' AND payload->'input'->>'report_job_id'=ANY(%s) ORDER BY id FOR UPDATE",
        (workspace,report_ids)).fetchall()
    changed=sum(_erase_job(conn,row,reason) for row in [*reports,*exports])
    removed=_report_exports(conn,workspace,report_ids)
    return {'jobs':changed,'exports':len(exports),'assets':len(removed)}


def erase_report(conn,job,*,reason='document_retention_expired'):
    """Erase one expired report without withdrawing newer reports of its files."""
    if not selected(job['payload']):return {'jobs':0,'exports':0,'assets':0}
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],))
    current=conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s FOR UPDATE',(job['id'],job['workspace_id'])).fetchone()
    return _revoke_reports(conn,job['workspace_id'],[current] if current else [],reason)


def revoke(conn,workspace,source_ids):
    """Called in the source-deletion transaction after all copied victims exist."""
    ids=sorted(set(source_ids))
    if not ids:return {'jobs':0,'exports':0,'assets':0}
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
    reports=conn.execute("""SELECT * FROM jobs WHERE workspace_id=%s AND payload->>'route'=%s
      AND ((payload->'input'->'asset_ids') ?| %s OR EXISTS (
        SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(payload->'document_sources')='array'
          THEN payload->'document_sources' ELSE '[]'::jsonb END) ref WHERE ref->>'id'=ANY(%s)))
      ORDER BY id FOR UPDATE""",(workspace,ROUTE,ids,ids)).fetchall()
    return _revoke_reports(conn,workspace,reports,'document_source_removed')


def cleanup(limit=100):
    """Find unavailable document reports before generic asset bytes are removed."""
    processed=0
    with transaction() as conn:
        candidates=conn.execute("""SELECT j.id,j.workspace_id FROM jobs j
          WHERE j.payload->>'route'=%s AND COALESCE(j.payload->>'content_removed','false')<>'true'
          AND (jsonb_typeof(j.payload->'document_sources') IS DISTINCT FROM 'array'
            OR j.payload->>'document_source_expires_at' IS NULL
            OR NULLIF(j.payload->>'document_source_expires_at','')::timestamptz<=clock_timestamp()
            OR EXISTS (SELECT 1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(j.payload->'document_sources')='array'
              THEN j.payload->'document_sources' ELSE '[]'::jsonb END) ref
              LEFT JOIN assets a ON a.id=ref->>'id' AND a.workspace_id=j.workspace_id AND a.project_id=j.project_id
              WHERE a.id IS NULL OR a.status<>'ready' OR a.expires_at<=clock_timestamp()
                OR a.checksum IS DISTINCT FROM ref->>'checksum' OR to_jsonb(a.size_bytes) IS DISTINCT FROM ref->'size_bytes'
                OR a.mime_type IS DISTINCT FROM ref->>'mime_type'
                OR a.expires_at IS DISTINCT FROM (ref->>'expires_at')::timestamptz))
          ORDER BY j.workspace_id,j.id LIMIT %s""",(ROUTE,limit)).fetchall()
    for candidate in candidates:
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(candidate['workspace_id'],))
            job=conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s FOR UPDATE',(candidate['id'],candidate['workspace_id'])).fetchone()
            if not job or job['payload'].get('content_removed') or live(conn,job['payload']):continue
            processed+=_revoke_reports(conn,job['workspace_id'],[job],'document_source_unavailable')['jobs']
    return processed
