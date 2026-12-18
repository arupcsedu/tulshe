"""Authenticated, encrypted human source reviews; no qualification side effects."""
from copy import deepcopy
import io
import json
import re
from zipfile import ZipFile, BadZipFile
from fastapi import HTTPException

from . import crypto, identity, model_lab_curriculum as curriculum
from .db import audit, digest, jsonb, uid
from .errors import fail
from .teams import require_stepup
from services.model_lab import review_packets

SCHEMA='ltx-source-review-summary-v1'
PURPOSE='Human source camera/caption/timing review; not model-quality, metric or release approval.'
ID=re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$')
SHA=re.compile(r'^[0-9a-f]{64}$')
SAMPLE=re.compile(r'^scn\d{5}-cam\d{2}$')
ASSESSMENTS={'source_accessible','caption_supported','camera_label_supported','timing_policy_understood','object_motion_confounded'}
ITEM_FIELDS={'sample_id','frames','reviewer_id','factual_corrections','notes','decision'}|ASSESSMENTS
DECISIONS={'approve','reject','needs-correction'}


def _packet(conn,campaign):
    imported=next((r['content']for r in curriculum._receipts(conn,campaign['id'])if r['kind']=='dataset_import'
        and r['source']=='importer'and r['content'].get('status')=='verified'),None)
    if not imported:fail(404,'model_lab_source_packet_unavailable','A verified source-review packet is required.')
    try:
        entry,raw=curriculum.read_campaign_packet(conn,campaign)
        with ZipFile(io.BytesIO(raw))as zipped:
            packet=json.loads(zipped.read('packet.json'));form=json.loads(zipped.read('review-blank.json'))
        selected=packet.get('selected_sample_ids')
        if (packet.get('examples')!=12 or packet.get('review_windows')!=24
            or type(selected)is not list or len(selected)!=12
            or any(type(item)is not str or not SAMPLE.fullmatch(item)for item in selected)
            or len(set(selected))!=12 or type(form)is not dict or form.get('schema_version')!='kubric-camera-caption-review-v1'
            or form.get('dataset_manifest_digest')!=imported['manifest_digest']
            or type(form.get('items'))is not list or len(form['items'])!=24):
            raise ValueError('SOURCE_REVIEW_FORM')
        expected={(sample,frames)for sample in selected for frames in [17,49]}
        observed=[]
        for item in form['items']:
            if (type(item)is not dict or set(item)!=ITEM_FIELDS or type(item.get('frames'))is not int
                or type(item.get('sample_id'))is not str or item.get('decision')not in (None,'')
                or any(item.get(key)!=''for key in ASSESSMENTS|{'reviewer_id','notes','factual_corrections'})):
                raise ValueError('SOURCE_REVIEW_FORM')
            observed.append((item['sample_id'],item['frames']))
        if len(set(observed))!=24 or set(observed)!=expected:raise ValueError('SOURCE_REVIEW_FORM')
        return {'packet_digest':entry['packet_digest'],'zip_sha256':entry['sha256'],
            'dataset_manifest_digest':imported['manifest_digest'],'membership':expected}
    except (OSError,ValueError,KeyError,TypeError,BadZipFile):
        fail(404,'model_lab_source_packet_unavailable','The current source-review packet cannot be verified.')


def _authorization(conn,user,workspace,campaign,own):
    reason=None;code=None
    if not campaign.get('is_current'):
        reason='This source review belongs to an archived campaign. Use the current revision.';code='campaign_superseded'
    elif workspace['role']not in {'owner','admin','editor'}:
        reason='Workspace editing permission is required to submit a source review.';code='permission_denied'
    elif user['user_id']==campaign['operator_id']:
        reason='An independent human account must review this packet; the campaign operator cannot review their own work.';code='independent_source_reviewer_required'
    elif own:
        reason='Your immutable review of this packet is already recorded.';code='source_review_exists'
    else:
        try:require_stepup(conn,user)
        except HTTPException:
            reason='Verify your identity before submitting your own source review.';code='step_up_required'
    return {'can_submit':reason is None,'reason':reason,'reason_code':code}


def _summary(conn,user,workspace,campaign,packet):
    rows=conn.execute('SELECT id,reviewer_id,request_id,packet_digest,decision,created_at FROM model_lab_source_reviews WHERE workspace_id=%s AND campaign_id=%s AND packet_digest=%s ORDER BY created_at,id',
        (workspace['id'],campaign['id'],packet['packet_digest'])).fetchall()
    own=next((row for row in rows if row['reviewer_id']==user['user_id']),None)
    counts={'total':len(rows),'approve':0,'reject':0,'needs_correction':0}
    for row in rows:counts[row['decision'].replace('-','_')]+=1
    own_public=({'id':own['id'],'request_id':own['request_id'],'packet_digest':own['packet_digest'],
                 'decision':own['decision'],'submitted_at':own['created_at']}if own else None)
    return {'schema_version':SCHEMA,'campaign_id':campaign['id'],'packet_digest':packet['packet_digest'],
        'dataset_manifest_digest':packet['dataset_manifest_digest'],'counts':counts,'own_review':own_public,
        'authorization':_authorization(conn,user,workspace,campaign,own),
        'purpose':PURPOSE,'automatic_qualification':False}


def summary(conn,request,campaign_id):
    user,workspace=identity.scoped(conn,request)
    campaign=curriculum._find(conn,campaign_id,workspace['id'])
    try:packet=_packet(conn,campaign)
    except HTTPException:
        bound=campaign.get('bound_packet_entry')
        if campaign.get('is_current')or not bound:raise
        imported=next(r['content']for r in curriculum._receipts(conn,campaign['id'])if r['kind']=='dataset_import')
        packet={'packet_digest':bound['packet_digest'],'dataset_manifest_digest':imported['manifest_digest']}
    return _summary(conn,user,workspace,campaign,packet)


def _text(value,maximum,*,minimum=0):
    if type(value)is not str or not minimum<=len(value.strip())or len(value)>maximum or '\0'in value:return False
    try:value.encode('utf-8',errors='strict')
    except UnicodeError:return False
    return True


def _body(body,user_id):
    if (type(body)is not dict or set(body)!={'request_id','packet_digest','reviewer_attestation','overall_decision','items'}
        or type(body['request_id'])is not str or not ID.fullmatch(body['request_id'])
        or type(body['packet_digest'])is not str or not SHA.fullmatch(body['packet_digest'])
        or not _text(body['reviewer_attestation'],2000,minimum=20)
        or type(body['overall_decision'])is not str or body['overall_decision']not in DECISIONS
        or type(body['items'])is not list or len(body['items'])!=24):
        fail(422,'model_lab_source_review_invalid','Complete your own bounded attestation and every row of the current JSON review form.')
    result=deepcopy(body);seen=set()
    for item in result['items']:
        if (type(item)is not dict or set(item)!=ITEM_FIELDS
            or type(item['sample_id'])is not str or not SAMPLE.fullmatch(item['sample_id'])
            or type(item['frames'])is not int or item['frames']not in {17,49}
            or item['reviewer_id']not in (None,'',user_id)
            or any(type(item[key])is not str or item[key]not in {'yes','no','uncertain',''}for key in ASSESSMENTS)
            or not _text(item['factual_corrections'],2000)or not _text(item['notes'],4000)
            or type(item['decision'])is not str or item['decision']not in DECISIONS):
            fail(422,'model_lab_source_review_invalid','Each row needs the selected window, your own account ID and bounded assessments/notes.')
        pair=(item['sample_id'],item['frames'])
        if pair in seen:fail(422,'model_lab_source_review_invalid','Each source window must occur exactly once.')
        seen.add(pair);item['reviewer_id']=user_id
        if any(item[key]==''for key in ASSESSMENTS)and len(item['notes'].strip())<10:
            fail(422,'model_lab_source_review_invalid','Explain unavailable assessments in the row notes.')
    if result['overall_decision']=='approve'and any(item['decision']!='approve'for item in result['items']):
        fail(422,'model_lab_source_review_invalid','Overall approval requires an approval decision for every window.')
    result['items'].sort(key=lambda item:(item['sample_id'],item['frames']))
    if len(json.dumps(result,ensure_ascii=False).encode())>256*1024:
        fail(422,'model_lab_source_review_invalid','The metadata review exceeds its bounded size.')
    return result,seen


def submit(conn,request,campaign_id,body):
    user,workspace=identity.scoped(conn,request,write=True)
    require_stepup(conn,user)
    campaign=curriculum._find(conn,campaign_id,workspace['id'])
    curriculum.require_current(conn,campaign)
    if user['user_id']==campaign['operator_id']:
        fail(403,'independent_source_reviewer_required','The campaign operator cannot submit their own independent source review.')
    value,membership=_body(body,user['user_id'])
    key=request.headers.get('idempotency-key','')
    if not ID.fullmatch(key):fail(422,'idempotency_key_required','Use a stable bounded Idempotency-Key.')
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('source-review:'+user['user_id']+':'+key,))
    expected=digest({'workspace_id':workspace['id'],'campaign_id':campaign['id'],'reviewer_id':user['user_id'],'assessment':value})
    prior=conn.execute('SELECT * FROM model_lab_source_reviews WHERE (reviewer_id=%s AND idempotency_key=%s) OR (campaign_id=%s AND reviewer_id=%s AND request_id=%s) FOR UPDATE',
        (user['user_id'],key,campaign['id'],user['user_id'],value['request_id'])).fetchall()
    if prior and (len(prior)!=1 or prior[0]['workspace_id']!=workspace['id']or prior[0]['campaign_id']!=campaign['id']
        or prior[0]['request_hash']!=expected or prior[0]['idempotency_key']!=key):
        fail(409,'idempotency_conflict','This submission identity belongs to a different immutable source review.')
    packet=_packet(conn,campaign)
    if value['packet_digest']!=packet['packet_digest']or membership!=packet['membership']:
        fail(409,'model_lab_source_packet_changed','The review must match every window of the current source-review packet.')
    if prior:return _summary(conn,user,workspace,campaign,packet)
    previous=conn.execute('SELECT id FROM model_lab_source_reviews WHERE campaign_id=%s AND reviewer_id=%s AND packet_digest=%s',
        (campaign['id'],user['user_id'],packet['packet_digest'])).fetchone()
    if previous:fail(409,'model_lab_source_review_exists','Your immutable review of this packet is already recorded.')
    curriculum.pin_review_packet(conn,campaign)
    ident=uid('source_review');assessment={**value,'reviewer_id':user['user_id'],'dataset_manifest_digest':packet['dataset_manifest_digest']}
    encrypted=crypto.seal_json(assessment,context='model-lab-source-review:'+ident)
    conn.execute('INSERT INTO model_lab_source_reviews(id,campaign_id,workspace_id,reviewer_id,request_id,idempotency_key,request_hash,dataset_manifest_digest,packet_digest,packet_zip_sha256,decision,item_count,assessment_ciphertext) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,24,%s)',
        (ident,campaign['id'],workspace['id'],user['user_id'],value['request_id'],key,expected,packet['dataset_manifest_digest'],packet['packet_digest'],packet['zip_sha256'],value['overall_decision'],jsonb(encrypted)))
    audit(conn,workspace['id'],user['user_id'],'model_lab.source_review_recorded',ident,
        {'campaign_id':campaign['id'],'packet_digest':packet['packet_digest'],'decision':value['overall_decision'],'item_count':24,'automatic_qualification':False})
    return _summary(conn,user,workspace,campaign,packet)
