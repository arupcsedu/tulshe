"""Opaque engineering inputs, authenticated explicit admission and recovery.

Catalog/status reads are metadata-only. The fixed admission adapters own their
transactions after HTTP authentication has released all its database resources.
"""
import re
from . import model_lab_pipeline as pipeline
from .db import transaction
from .errors import fail
from services.model_lab import bootstrap_worker as worker

SCHEMA = 'ltx-engineering-bootstrap-ui-v1'
ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$')


def _backend(kind):
    if kind not in worker.KINDS:
        fail(404,'model_lab_engineering_kind','This engineering operation is unavailable.')
    return worker.backend(kind)


def _identifier(value):
    if type(value) is not str or not ID.fullmatch(value):
        fail(422,'model_lab_engineering_identifier','Use the original opaque request or collection ID.')
    return value


def _operator(conn, request, *, mutate=False):
    user, workspace = pipeline.readonly_scope(conn,request)
    if mutate:
        if not user.get('is_staff') or workspace['role'] not in {'owner','admin','editor'}:
            fail(403,'permission_denied','A current staff role and workspace editing permission are required.')
        from .teams import require_stepup
        require_stepup(conn,user)
    return user,workspace


def _blocked(error):
    # Only a bounded non-sensitive diagnostic code is public. Never return a
    # raw provider error, local path, scanner response or profile contents.
    code = str(error)
    if not re.fullmatch(r'[A-Z][A-Z0-9_]{0,159}',code):
        code = 'ENGINEERING_INPUT_UNAVAILABLE'
    fail(409,'model_lab_engineering_blocked','Engineering admission is blocked: '+code+'.')


def catalog(conn,request):
    user,workspace = _operator(conn,request)
    paths = {}
    for kind in worker.KINDS:
        try:
            paths[kind] = _backend(kind).catalog_status(conn,workspace['id'],user['user_id'])
        except (OSError,ValueError,KeyError,TypeError):
            paths[kind] = {'profiles':[],'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False}
    return {'schema_version':SCHEMA,'execution_enabled':worker.enabled(),'paths':paths,
        'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False,
        'limitations':['Engineering grants measure original work; they do not fund or freeze a scientific cohort.',
            'Only an approved server-side profile can be selected. No profile paths or credentials are accepted in the browser.',
            'Interrupted and uncertain originals have status recovery only; no replacement execution is automatic.']}


def admit(request,kind,body):
    api = _backend(kind)
    if (type(body) is not dict or set(body) != {'request_id','profile_id','expected_head_epoch'}
        or type(body.get('expected_head_epoch')) is not int or body['expected_head_epoch'] < 1):
        fail(422,'model_lab_engineering_body','Use one catalog profile, the current head and an original request ID.')
    for key in ['request_id','profile_id']:
        _identifier(body[key])
    if request.headers.get('Idempotency-Key') != body['request_id']:
        fail(422,'model_lab_engineering_idempotency','The idempotency key must match the original request ID.')
    # No workspace mutation lock remains held when the adapter opens its own
    # atomic admission transaction. It rechecks identity, head and all inputs.
    with transaction() as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        user,workspace = _operator(conn,request,mutate=True)
    if not worker.enabled():
        fail(409,'model_lab_engineering_disabled','The explicit engineering consumer has not been enabled.')
    try:
        return api.admit_catalog(None,user,workspace,body)
    except (OSError,ValueError,KeyError,TypeError) as error:
        _blocked(error)


def status(conn,request,kind,*,collection_id=None,request_id=None):
    user,workspace = _operator(conn,request)
    _identifier(collection_id if collection_id is not None else request_id)
    try:
        return _backend(kind).status(conn,workspace['id'],user['user_id'],collection_id=collection_id,request_id=request_id)
    except (OSError,ValueError,KeyError,TypeError) as error:
        _blocked(error)


def cancel(conn,request,kind,collection_id,body):
    _identifier(collection_id)
    if body != {}:
        fail(422,'model_lab_engineering_body','Cancellation accepts no new configuration.')
    from . import model_lab
    user,workspace = model_lab.scope(conn,request,write=True)
    from .teams import require_stepup
    require_stepup(conn,user)
    try:
        return _backend(kind).cancel(conn,workspace['id'],user['user_id'],collection_id)
    except (OSError,ValueError,KeyError,TypeError) as error:
        _blocked(error)
