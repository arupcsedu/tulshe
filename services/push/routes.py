"""Factory keeps shared API/session ownership with the coordinator."""
import json
from fastapi import APIRouter,Request,Response
from .models import PushError,Registration,uuid_string

async def body(request,allowed):
    raw=bytearray()
    async for chunk in request.stream():
        if len(raw)+len(chunk)>20000:raise PushError('push_request_too_large','The notification request is too large.',413)
        raw.extend(chunk)
    try:
        value=json.loads(raw)
        if not isinstance(value,dict) or set(value)-set(allowed):raise ValueError()
        return value
    except (ValueError,TypeError):raise PushError('invalid_push_request','The notification request is invalid.') from None

def create_router(service,authenticate,transaction,fail):
    router=APIRouter()
    def problem(error):fail(error.status,error.code,error.message)

    @router.get('/v1/push/config')
    def configuration():return service.policy.public()

    @router.post('/v1/push/installations')
    async def register(request:Request):
        try:
            value=await body(request,Registration.__dataclass_fields__)
            if not isinstance(value.get('workspace_ids'),list):raise ValueError()
            value['workspace_ids']=tuple(value['workspace_ids'])
            item=Registration(**value)
            with transaction() as conn:
                session=authenticate(conn,request)
                return service.register(conn,item,session['user_id'],session['token_hash'])
        except PushError as error:problem(error)
        except (TypeError,KeyError,ValueError):problem(PushError('invalid_push_request','The notification request is invalid.'))

    @router.post('/v1/push/installations/{ident}/revoke',status_code=204)
    async def revoke(ident:str,request:Request):
        try:
            value=await body(request,{'binding_id','revocation_secret','client_revision','workspace_id'})
            with transaction() as conn:service.revoke(conn,ident,value['binding_id'],value['revocation_secret'],value['client_revision'],value.get('workspace_id'))
            return Response(status_code=204)
        except PushError as error:problem(error)
        except (TypeError,KeyError,ValueError):problem(PushError('invalid_push_request','The notification request is invalid.'))

    @router.delete('/v1/push/installations/{ident}',status_code=204)
    def revoke_owned(ident:str,request:Request):
        try:
            ident=uuid_string(ident)
            with transaction() as conn:
                session=authenticate(conn,request);service.store.revoke_owned(conn,ident,session['user_id'])
            return Response(status_code=204)
        except PushError as error:problem(error)
    return router
