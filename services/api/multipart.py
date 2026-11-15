"""Resumable checksum-bound upload transport; publication stays in quarantine."""
from datetime import timedelta
import hashlib
import math
import secrets
import shutil
from fastapi import APIRouter,Request
from . import assets,config,identity,object_store
from .db import transaction,now,uid,audit,jsonb
from .errors import fail

router=APIRouter()
PART_SIZE=5*1024*1024

def reserve(conn,workspace,body,base_url):
    result=assets.reserve_upload(conn,workspace,body,base_url)
    row=assets.get_asset(conn,workspace['id'],result['asset']['id'])
    backend='s3' if object_store.enabled() else 'local'
    upload_id=object_store.S3Store().multipart_reserve(row['object_key'],row['mime_type']) if backend=='s3' else uid('upload')
    count=math.ceil(row['size_bytes']/PART_SIZE)
    expires=now()+timedelta(hours=24)
    conn.execute('INSERT INTO upload_sessions(asset_id,upload_id,storage_backend,part_size_bytes,total_parts,expires_at) VALUES(%s,%s,%s,%s,%s,%s)',(row['id'],upload_id,backend,PART_SIZE,count,expires))
    result['multipart']={'upload_id':upload_id,'part_size_bytes':PART_SIZE,'total_parts':count}
    result['upload_url']=''
    result['expires_at']=expires.isoformat()
    return result

def session(conn,row,*,writable=True):
    value=conn.execute('SELECT * FROM upload_sessions WHERE asset_id=%s',(row['id'],)).fetchone()
    if not value:fail(409,'not_multipart','This asset uses a single upload.')
    if writable and (row['status']!='uploading' or value['state']!='uploading'):fail(409,'upload_unavailable','This multipart upload is no longer writable.')
    if writable and value['expires_at']<=now():fail(410,'upload_expired','This upload expired. Reserve a new upload.')
    return value

def part_path(row,number):
    return config.DATA_ROOT/'upload-parts'/row['workspace_id']/row['id']/str(number)

def expected_size(row,upload,number):
    if isinstance(number,bool) or not 1<=number<=upload['total_parts']:fail(422,'invalid_part','Choose a reserved part number.')
    return min(upload['part_size_bytes'],row['size_bytes']-(number-1)*upload['part_size_bytes'])

def remote_parts(store,row,upload):
    response=store.client.list_parts(Bucket=store.bucket,Key=row['object_key'],UploadId=upload['upload_id'])
    if response.get('IsTruncated'):fail(503,'storage_inconsistent','The object store returned an unexpected multipart page.')
    observed={}
    for part in response.get('Parts',[]):
        number=part['PartNumber'];expected_size(row,upload,number)
        current={'part_number':number,'size_bytes':part['Size'],'etag':part['ETag']}
        # Some S3-compatible stores list an identical retried part twice. Only
        # byte-identical metadata can be safely collapsed; conflicting versions
        # fail closed before composition and whole-object checksum validation.
        if number in observed and observed[number]!=current:fail(503,'storage_inconsistent','Conflicting multipart versions must be retried after storage reconciliation.')
        observed[number]=current
    return [observed[number] for number in sorted(observed)]

def pending_uploads(request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request)
        rows=conn.execute("SELECT a.*,u.upload_id,u.part_size_bytes,u.total_parts,u.expires_at upload_expires_at FROM assets a JOIN upload_sessions u ON u.asset_id=a.id WHERE a.workspace_id=%s AND a.status='uploading' AND u.state='uploading' AND u.expires_at>now() ORDER BY a.created_at DESC LIMIT 100",(workspace['id'],)).fetchall()
        return {'items':[{'asset':assets.public_asset(row),'upload_id':row['upload_id'],'part_size_bytes':row['part_size_bytes'],'total_parts':row['total_parts'],'expires_at':row['upload_expires_at']} for row in rows],'next_cursor':None}

@router.get('/v1/assets/{ident}/parts')
def parts(ident:str,request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request)
        row=assets.get_asset(conn,workspace['id'],ident);upload=session(conn,row,writable=False)
        if upload['storage_backend']=='s3' and upload['state']=='uploading':
            store=object_store.S3Store()
            try:observed=remote_parts(store,row,upload)
            except Exception as error:
                if getattr(error,'response',{}).get('Error',{}).get('Code') not in {'NoSuchUpload','404'}:raise
                # A successful remote Complete followed by a lost response is
                # reconciled by the normal authorized completion endpoint.
                observed=[]
        else:observed=conn.execute('SELECT part_number,size_bytes,sha256,etag FROM upload_parts WHERE asset_id=%s ORDER BY part_number',(ident,)).fetchall()
        return {'asset_id':ident,'upload_id':upload['upload_id'],'part_size_bytes':upload['part_size_bytes'],'total_parts':upload['total_parts'],'state':upload['state'],'expires_at':upload['expires_at'],'parts':observed}

@router.post('/v1/assets/{ident}/parts/{number}/url')
def part_url(ident:str,number:int,request:Request):
    with transaction() as conn:
        _,workspace=identity.scoped(conn,request,write=True)
        row=assets.get_asset(conn,workspace['id'],ident);upload=session(conn,row)
        size=expected_size(row,upload,number)
        expires=int(min(now()+timedelta(minutes=15),upload['expires_at']).timestamp())
        conn.execute("UPDATE upload_sessions SET last_link_expires_at=GREATEST(COALESCE(last_link_expires_at,now()),to_timestamp(%s)) WHERE asset_id=%s",(expires,ident))
        if upload['storage_backend']=='s3':
            store=object_store.S3Store()
            url=store.public.generate_presigned_url('upload_part',Params={'Bucket':store.bucket,'Key':row['object_key'],'UploadId':upload['upload_id'],'PartNumber':number,'ContentLength':size},ExpiresIn=max(1,expires-int(now().timestamp())))
            headers={}
        else:
            url=f"{str(request.base_url).rstrip('/')}/v1/assets/{ident}/parts/{number}/content?expires={expires}&token={assets.sign(f'{ident}:{number}','part',expires)}"
            headers={'Content-Type':'application/octet-stream'}
        return {'part_number':number,'url':url,'expires_at':(now()+timedelta(seconds=max(1,expires-int(now().timestamp())))).isoformat(),'method':'PUT','headers':headers}

@router.put('/v1/assets/{ident}/parts/{number}/content')
async def put_part(ident:str,number:int,request:Request,expires:int,token:str):
    assets.check_signature(f'{ident}:{number}','part',expires,token)
    with transaction() as conn:
        row=conn.execute('SELECT * FROM assets WHERE id=%s',(ident,)).fetchone()
        if not row:fail(404,'not_found','Upload is unavailable.')
        upload=session(conn,row);size=expected_size(row,upload,number)
        if upload['storage_backend']!='local':fail(409,'invalid_transport','Use the reserved object-store URL for this part.')
    target=part_path(row,number);target.parent.mkdir(parents=True,exist_ok=True)
    temporary=target.with_name(target.name+'.'+secrets.token_hex(8))
    count=0;checksum=hashlib.sha256()
    try:
        with temporary.open('xb') as output:
            async for chunk in request.stream():
                count+=len(chunk)
                if count>size:fail(413,'part_size_limit','The part exceeds its reserved size.')
                checksum.update(chunk);output.write(chunk)
        if count!=size:fail(422,'part_incomplete','Retry the incomplete part using the same upload.')
        sha=checksum.hexdigest();etag='"'+sha+'"'
        with transaction() as conn:
            locked=conn.execute('SELECT * FROM assets WHERE id=%s FOR UPDATE',(ident,)).fetchone()
            session(conn,locked)
            existing=conn.execute('SELECT * FROM upload_parts WHERE asset_id=%s AND part_number=%s',(ident,number)).fetchone()
            if existing and existing['sha256']!=sha:fail(409,'part_conflict','This part number already contains different bytes. Abort and reserve a new upload.')
            if not existing:
                temporary.replace(target)
                conn.execute('INSERT INTO upload_parts(asset_id,part_number,size_bytes,sha256,etag) VALUES(%s,%s,%s,%s,%s)',(ident,number,count,sha,etag))
        from fastapi.responses import JSONResponse
        return JSONResponse({'uploaded':True,'part_number':number,'size_bytes':count,'sha256':sha,'etag':etag},headers={'ETag':etag})
    finally:temporary.unlink(missing_ok=True)

def complete(conn,row,supplied_parts=None):
    upload=conn.execute('SELECT * FROM upload_sessions WHERE asset_id=%s FOR UPDATE',(row['id'],)).fetchone()
    if not upload:return
    if upload['state']=='completed':return
    session(conn,row)
    if upload['storage_backend']=='s3':
        store=object_store.S3Store()
        try:observed=remote_parts(store,row,upload)
        except Exception as error:
            # Completion can succeed remotely before its acknowledgement or the
            # local transaction commits. Reconcile the original object; no new
            # upload is issued. Normal quarantine verifies its exact checksum.
            if getattr(error,'response',{}).get('Error',{}).get('Code') not in {'NoSuchUpload','404'}:raise
            head=store.client.head_object(Bucket=store.bucket,Key=row['object_key'])
            if head['ContentLength']!=row['size_bytes'] or head.get('ContentType')!=row['mime_type']:fail(422,'upload_integrity','The remotely completed object differs from the reservation.')
            conn.execute("UPDATE upload_sessions SET state='completed' WHERE asset_id=%s",(row['id'],))
            return
    else:observed=conn.execute('SELECT part_number,size_bytes,sha256,etag FROM upload_parts WHERE asset_id=%s ORDER BY part_number',(row['id'],)).fetchall()
    if [part['part_number'] for part in observed]!=list(range(1,upload['total_parts']+1)):fail(409,'upload_incomplete','Upload every missing part before completing this asset.')
    for part in observed:
        if part['size_bytes']!=expected_size(row,upload,part['part_number']):fail(422,'part_size_mismatch','An uploaded part differs from its reserved size.')
    if supplied_parts is not None:
        wanted=[{'part_number':p['part_number'],'etag':p['etag']} for p in observed]
        if supplied_parts!=wanted:fail(409,'part_manifest_mismatch','Refresh the uploaded part manifest and try completion again.')
    if upload['storage_backend']=='s3':
        store.multipart_complete(row['object_key'],upload['upload_id'],[{'PartNumber':p['part_number'],'ETag':p['etag']} for p in observed])
    else:
        target=assets.path_for(row);target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('wb') as output:
            for part in observed:
                with part_path(row,part['part_number']).open('rb') as source:shutil.copyfileobj(source,output,65536)
        shutil.rmtree(part_path(row,1).parent,ignore_errors=True)
    conn.execute("UPDATE upload_sessions SET state='completed' WHERE asset_id=%s",(row['id'],))

@router.post('/v1/assets/{ident}/abort')
def abort(ident:str,request:Request):
    with transaction() as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        row=conn.execute('SELECT * FROM assets WHERE id=%s AND workspace_id=%s FOR UPDATE',(ident,workspace['id'])).fetchone()
        if not row:fail(404,'not_found','Upload is unavailable.')
        upload=conn.execute('SELECT * FROM upload_sessions WHERE asset_id=%s FOR UPDATE',(ident,)).fetchone()
        if not upload:fail(409,'not_multipart','This asset has no multipart upload.')
        if upload['state']=='completed' and row['status']=='ready':fail(409,'upload_completed','Delete the completed asset instead of aborting it.')
        if upload['state']=='uploading' and upload['storage_backend']=='s3':object_store.S3Store().multipart_abort(row['object_key'],upload['upload_id'])
        conn.execute("UPDATE upload_sessions SET state='aborted' WHERE asset_id=%s",(ident,))
        conn.execute("UPDATE assets SET status='deleted',metadata=metadata||jsonb_build_object('deleted_at',now()::text) WHERE id=%s",(ident,))
        audit(conn,workspace['id'],user['user_id'],'upload.aborted',ident)
    shutil.rmtree(part_path(row,1).parent,ignore_errors=True)
    return {'aborted':True}
