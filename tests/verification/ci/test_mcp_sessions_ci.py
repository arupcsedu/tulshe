"""Fail hosted MCP acceptance when recovery, accounting or cleanup proof is lost."""
from copy import deepcopy
from types import SimpleNamespace
import json

import pytest

from tools.ci import run as ci
from tools.ci.mcp_sessions import CHECKS,validate


@pytest.fixture
def receipt():
    jobs=[];operations=[];effects=[]
    for n,state in enumerate(('completed','cancelled')):
        ident='job_mcp_'+str(n);remote=f'12345678-1234-4234-8234-123456789ab{n}'
        jobs.append({'id':ident,'quote_id':'quote_mcp_'+str(n),'state':state,
            'charged_credits':124 if n==0 else 0,'released_credits':0 if n==0 else 124,
            'result':{'asset_id':'asset_fixture'} if n==0 else None,
            'provider_profile_id':'mcp-recovery-runway-fixture-v1','provider_profile_digest':'a'*64})
        operations.append({'job_id':ident,'request_id':ident+'_provider','attempt_id':ident+'_attempt1',
            'original_remote_id':remote,'recovered_remote_id':remote,'cancel_remote_id':remote if n else None,
            'original_session_sha256':'b'*64,'recovery_session_sha256':'c'*64,
            'mock_vendor_submit_calls':1,'mock_vendor_poll_calls':1,'mock_vendor_cancel_calls':n,'supplier_fiat_minor':None})
        effects.append({'job_id':ident,'mock_vendor_submit_delta':0,'mock_vendor_cancel_delta':0,'customer_settlement_delta':0})
    counters=('slots','reserved','registered','closing','http_active','logical_active','close_tasks',
        'sweeper_tasks','async_tasks','request_streams','fd_count','rss_bytes')
    resources=[]
    for phase in ('baseline','logical-active-after-disconnect','idle-before-expiry','after-expiry','after-recovery','after-shutdown'):
        row={'phase':phase,'monotonic_seconds':float(len(resources)),**dict.fromkeys(counters,0)}
        if phase=='logical-active-after-disconnect':row.update(slots=1,logical_active=1,sweeper_tasks=1)
        resources.append(row)
    return {'checks':[{'id':ident,'passed':True} for ident in CHECKS],
        'canonical':{'jobs':jobs,'completed_jobs':1,'cancelled_jobs':1,'total_charge':124,'total_released':124,
            'held_credits':0,'inference_intents':2,'settlements':2,'result_events':1,'token_events':0,
            'output_assets':1,'mock_vendor_submit_calls':2,'real_vendor_http_calls':0,'paid_calls':0,
            'model_starts':0,'gpu_calls':0,'temporal_calls':0,'unexpected_commands':0,
            'mcp':{'used':True,'sdk_version':'1.21.0','transport':'streamable-http','factory':'live-mcp',
                'policy':{'max_sessions':2,'idle_timeout_seconds':1.0,'sweep_interval_seconds':0.25},
                'session_initializations':4,'session_expirations':2,'session_limit_rejections':0,
                'new_sessions_after_expiry':2,'active_disconnects':1,'local_journal_fallback_reads':0,
                'http_counts':{'initialize':4,'delete':2,'post':10,'get':0},
                'tool_counts':{'model.capabilities.v1':0,'generation.submit.v1':2,'generation.status.v1':2,
                    'generation.cancel.v1':1,'usage.reconcile.v1':1},
                'operations':operations,'expiry_effects':effects,'resource_samples':resources,
                'final':dict.fromkeys(('slots','reserved','registered','closing','http_active','logical_active',
                    'close_tasks','sweeper_tasks','close_faults'),0)},
            'cpu_media':{'fixture':'predetermined2s1280x72024fpsH264blueMP4','model_generated':False,
                'full_decode':True,'canonical_sanitized':True,'sandbox_network':'none',
                'fixture_sha256':'d'*64,'published_asset_sha256':'e'*64,'fixture_codec_commands':1,'decoder_commands':1}}}


def test_complete_mcp_recovery_receipt_is_accepted(receipt):
    validate(receipt)


@pytest.mark.parametrize('key,value',[
    ('total_charge',0),('total_released',0),('held_credits',124),('inference_intents',3),
    ('settlements',3),('token_events',1),('output_assets',2),('mock_vendor_submit_calls',3),
    ('real_vendor_http_calls',1),('paid_calls',1),('model_starts',1),('gpu_calls',1),
    ('temporal_calls',1),('unexpected_commands',1),('held_credits',False),
])
def test_mcp_receipt_rejects_duplicate_finance_and_boundary_escape(receipt,key,value):
    receipt['canonical'][key]=value
    with pytest.raises(RuntimeError):validate(receipt)


@pytest.mark.parametrize('change',['missing','failed','duplicate','reordered'])
def test_every_mcp_milestone_is_required(receipt,change):
    rows=receipt['checks']
    if change=='missing':rows.pop()
    elif change=='failed':rows[2]['passed']=False
    elif change=='duplicate':rows[2]=deepcopy(rows[1])
    else:rows.reverse()
    with pytest.raises(RuntimeError):validate(receipt)


@pytest.mark.parametrize('change',[
    'direct-call','wrong-sdk','no-expiry','no-reconnect','no-disconnect','policy-bool',
    'extra-submit','no-cancel','no-poll','fake-http-count','changed-remote','reused-session',
    'wrong-attempt','wrong-cancel','invented-fiat','expiry-submit','expiry-cancel','expiry-settle',
    'missing-active','above-cap','no-sweeper','missing-raw-rss','invalid-clock','retained-slot',
    'retained-close-task','close-fault','no-decode','generated-model','decoder-network','no-decoder-command',
    'wrong-profile','duplicate-quote','cancelled-output',
])
def test_mcp_receipt_cannot_substitute_claims_for_actual_recovery(receipt,change):
    value=receipt['canonical'];mcp=value['mcp'];op=mcp['operations'][1];media=value['cpu_media']
    if change=='direct-call':mcp['transport']='in-process'
    elif change=='wrong-sdk':mcp['sdk_version']='other'
    elif change=='no-expiry':mcp['session_expirations']=0
    elif change=='no-reconnect':mcp['new_sessions_after_expiry']=0
    elif change=='no-disconnect':mcp['active_disconnects']=0
    elif change=='policy-bool':mcp['policy']['idle_timeout_seconds']=True
    elif change=='extra-submit':mcp['tool_counts']['generation.submit.v1']=3
    elif change=='no-cancel':mcp['tool_counts']['generation.cancel.v1']=0
    elif change=='no-poll':mcp['tool_counts']['usage.reconcile.v1']=0
    elif change=='fake-http-count':mcp['http_counts']['initialize']=3
    elif change=='changed-remote':op['recovered_remote_id']='12345678-1234-4234-8234-123456789aff'
    elif change=='reused-session':op['recovery_session_sha256']=op['original_session_sha256']
    elif change=='wrong-attempt':op['attempt_id']='new-attempt'
    elif change=='wrong-cancel':op['cancel_remote_id']='other'
    elif change=='invented-fiat':op['supplier_fiat_minor']=0
    elif change.startswith('expiry-'):mcp['expiry_effects'][0][{'expiry-submit':'mock_vendor_submit_delta',
        'expiry-cancel':'mock_vendor_cancel_delta','expiry-settle':'customer_settlement_delta'}[change]]=1
    elif change=='missing-active':mcp['resource_samples']=[row for row in mcp['resource_samples'] if row['phase']!='logical-active-after-disconnect']
    elif change=='above-cap':mcp['resource_samples'][1]['slots']=3
    elif change=='no-sweeper':mcp['resource_samples'][1]['sweeper_tasks']=0
    elif change=='missing-raw-rss':del mcp['resource_samples'][1]['rss_bytes']
    elif change=='invalid-clock':mcp['resource_samples'][1]['monotonic_seconds']=float('nan')
    elif change=='retained-slot':mcp['final']['slots']=1
    elif change=='retained-close-task':mcp['final']['close_tasks']=1
    elif change=='close-fault':mcp['final']['close_faults']=1
    elif change=='no-decode':media['full_decode']=False
    elif change=='generated-model':media['model_generated']=True
    elif change=='decoder-network':media['sandbox_network']='host'
    elif change=='no-decoder-command':media['decoder_commands']=0
    elif change=='wrong-profile':value['jobs'][0]['provider_profile_id']='other'
    elif change=='duplicate-quote':value['jobs'][1]['quote_id']=value['jobs'][0]['quote_id']
    else:value['jobs'][1]['result']={'asset_id':'unwanted'}
    with pytest.raises(RuntimeError):validate(receipt)


@pytest.mark.parametrize('receipt',[
    {'schema':'public','ports':{'api':40001,'web':40002,'gateway':40003}},
    {'schema':'qa_mcp_sessions_browser_'+'a'*24,'ports':{'api':40001,'web':40002}},
    {'schema':'qa_mcp_sessions_browser_'+'a'*24,'ports':{'api':40001,'web':40002,'gateway':8000}},
    {'schema':'qa_mcp_sessions_browser_'+'a'*24,'ports':{'api':40001,'web':40001,'gateway':40003}},
])
def test_mcp_cleanup_rejects_foreign_resource_before_connect(monkeypatch,receipt):
    import psycopg
    monkeypatch.setattr(psycopg,'connect',lambda *a,**k:pytest.fail('Foreign resources must reject before connect'))
    with pytest.raises(ValueError):ci.confirm_mcp_sessions_cleanup(receipt,{'DATABASE_URL':'guarded'})


@pytest.mark.parametrize('key',['gateway_shutdown_verified','owned_clients_reaped'])
def test_mcp_cleanup_requires_completed_gateway_and_clients(monkeypatch,key):
    monkeypatch.setattr(ci,'_confirm_browser_cleanup',lambda *a,**k:{'schema_absent':True,'owned_ports_released':True})
    receipt={'gateway_shutdown_verified':True,'owned_clients_reaped':True};receipt[key]=False
    with pytest.raises(RuntimeError):ci.confirm_mcp_sessions_cleanup(receipt,{})


def test_mcp_wrapper_uses_owned_campaign_and_real_validator(monkeypatch,receipt):
    seen=[]
    def campaign(env,config,**kwargs):
        seen.append(kwargs);kwargs['validate_result'](receipt)
        return {'name':kwargs['name']}
    monkeypatch.setattr(ci,'_verified_browser_campaign',campaign)
    assert ci.mcp_sessions_browser({},object())=={'name':'mcp-sessions-browser'}
    assert seen[0]['script']=='mcp_sessions' and seen[0]['directory']=='mcp-sessions'
    assert seen[0]['confirm_cleanup'] is ci.confirm_mcp_sessions_cleanup
