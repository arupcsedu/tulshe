"""Validate the isolated MCP recovery browser's accounting and transport proof."""
import math
import re

CHECKS=(
    'private-provider-profile-and-explicit-consent',
    'first-admission-holds-once',
    'disconnected-active-post-is-protected',
    'lost-mcp-reply-preserves-reconciling-hold',
    'idle-session-expires-without-provider-effects',
    'reload-keeps-original-job-and-reservation',
    'new-session-recovers-original-supplier-operation',
    'complete-output-is-decoded-and-published-once',
    'completed-history-and-media-custody-stay-stable',
    'second-admission-retains-one-original-operation',
    'cancel-reconnect-targets-original-operation',
    'cancelled-job-refunds-once-without-output',
    'foreign-workspace-cannot-read-job-or-media',
    'canonical-ledger-and-transport-reconcile',
)


def sha(value):
    return isinstance(value,str) and re.fullmatch('[a-f0-9]{64}',value) is not None


def integer(value,minimum=0):
    return type(value) is int and value>=minimum


def validate(receipt):
    checks=receipt.get('checks',[])
    if (len(checks)!=len(CHECKS) or [check.get('id') for check in checks]!=list(CHECKS)
            or any(check.get('passed') is not True for check in checks)):
        raise RuntimeError('MCP browser must prove every recovery milestone')
    value=receipt['canonical']
    expected={'completed_jobs':1,'cancelled_jobs':1,'total_charge':124,'total_released':124,
        'held_credits':0,'inference_intents':2,'settlements':2,'result_events':1,'token_events':0,
        'output_assets':1,'mock_vendor_submit_calls':2,'real_vendor_http_calls':0,'paid_calls':0,
        'model_starts':0,'gpu_calls':0,'temporal_calls':0,'unexpected_commands':0}
    if any(type(value.get(key)) is not int or value[key]!=number for key,number in expected.items()):
        raise RuntimeError('MCP browser canonical accounting or CPU boundary failed')
    jobs=value.get('jobs',[])
    if (len(jobs)!=2 or len({job.get('id') for job in jobs})!=2
            or len({job.get('quote_id') for job in jobs})!=2
            or {job.get('state') for job in jobs}!={'completed','cancelled'}):
        raise RuntimeError('MCP browser requires two distinct accepted jobs')
    for job in jobs:
        completed=job['state']=='completed'
        if (not isinstance(job.get('id'),str) or not isinstance(job.get('quote_id'),str)
                or not job['id'] or not job['quote_id']
                or job.get('charged_credits')!=(124 if completed else 0)
                or job.get('released_credits')!=(0 if completed else 124)
                or not integer(job.get('charged_credits')) or not integer(job.get('released_credits'))
                or job.get('provider_profile_id')!='mcp-recovery-runway-fixture-v1'
                or not sha(job.get('provider_profile_digest'))
                or (not completed and job.get('result') is not None)):
            raise RuntimeError('MCP browser job profile or settlement mismatch')
    mcp=value.get('mcp',{})
    if (mcp.get('used') is not True or mcp.get('sdk_version')!='1.21.0'
            or mcp.get('transport')!='streamable-http' or mcp.get('factory')!='live-mcp'
            or mcp.get('policy')!={'max_sessions':2,'idle_timeout_seconds':1.0,'sweep_interval_seconds':0.25}):
        raise RuntimeError('MCP browser must use the actual pinned HTTP session boundary')
    if any(type(number) not in (int,float) for number in mcp['policy'].values()):
        raise RuntimeError('MCP browser policy must use exact numeric measurements')
    minima={'session_initializations':4,'session_expirations':2,'session_limit_rejections':0,
        'new_sessions_after_expiry':2,'active_disconnects':1,'local_journal_fallback_reads':0}
    if any(not integer(mcp.get(key),number) for key,number in minima.items()):
        raise RuntimeError('MCP browser did not measure actual session loss and recovery')
    http=mcp.get('http_counts',{});tools=mcp.get('tool_counts',{})
    if (set(http)!={'initialize','delete','post','get'}
            or any(not integer(count) for count in http.values())
            or http['initialize']!=mcp['session_initializations'] or http['post']<http['initialize']
            or set(tools)!={'model.capabilities.v1','generation.submit.v1','generation.status.v1',
                'generation.cancel.v1','usage.reconcile.v1'}
            or any(not integer(count) for count in tools.values())
            or tools['generation.submit.v1']!=2 or tools['generation.cancel.v1']<1
            or tools['usage.reconcile.v1']<1):
        raise RuntimeError('MCP HTTP/tool measurements are missing or repeated submits occurred')
    operations=mcp.get('operations',[])
    if (len(operations)!=2 or {row.get('job_id') for row in operations}!={job['id'] for job in jobs}
            or len({row.get('original_remote_id') for row in operations})!=2):
        raise RuntimeError('MCP original operations do not match accepted jobs')
    states={job['id']:job['state'] for job in jobs}
    for row in operations:
        ident=row['job_id'];remote=row.get('original_remote_id')
        if (not isinstance(remote,str) or not re.fullmatch('[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',remote)
                or row.get('recovered_remote_id')!=remote
                or row.get('request_id')!=ident+'_provider' or row.get('attempt_id')!=ident+'_attempt1'
                or row.get('mock_vendor_submit_calls')!=1 or row.get('supplier_fiat_minor') is not None
                or not sha(row.get('original_session_sha256')) or not sha(row.get('recovery_session_sha256'))
                or row['original_session_sha256']==row['recovery_session_sha256']
                or any(not integer(row.get(key)) for key in ('mock_vendor_poll_calls','mock_vendor_cancel_calls'))
                or (states[ident]=='cancelled' and (row.get('cancel_remote_id')!=remote or row['mock_vendor_cancel_calls']<1))
                or (states[ident]=='completed' and row.get('cancel_remote_id') is not None)):
            raise RuntimeError('MCP recovery changed the original operation or reused an expired session')
    effects=mcp.get('expiry_effects',[])
    if (len(effects)!=2 or {row.get('job_id') for row in effects}!=set(states)
            or any(type(row.get(key)) is not int or row[key]!=0 for row in effects
                for key in ('mock_vendor_submit_delta','mock_vendor_cancel_delta','customer_settlement_delta'))):
        raise RuntimeError('MCP expiry must not dispatch supplier actions or settle credits')
    resources=mcp.get('resource_samples',[])
    phases={'baseline','logical-active-after-disconnect','idle-before-expiry','after-expiry','after-recovery','after-shutdown'}
    counters=('slots','reserved','registered','closing','http_active','logical_active','close_tasks',
        'sweeper_tasks','async_tasks','request_streams','fd_count','rss_bytes')
    if (not resources or not phases.issubset({row.get('phase') for row in resources})
            or any(not integer(row.get(key)) for row in resources for key in counters)
            or any(type(row.get('monotonic_seconds')) not in (int,float)
                or not math.isfinite(row['monotonic_seconds']) or row['monotonic_seconds']<0 for row in resources)
            or any(row['slots']>2 for row in resources)
            or not any(row['phase']=='logical-active-after-disconnect' and row['logical_active']>0
                and row['sweeper_tasks']==1 for row in resources)):
        raise RuntimeError('MCP browser lacks bounded session and active-disconnect measurements')
    final=mcp.get('final',{})
    final_keys=('slots','reserved','registered','closing','http_active','logical_active','close_tasks','sweeper_tasks','close_faults')
    if any(type(final.get(key)) is not int or final[key]!=0 for key in final_keys):
        raise RuntimeError('MCP gateway retained owned session resources after shutdown')
    media=value.get('cpu_media',{})
    if (media.get('fixture')!='predetermined2s1280x72024fpsH264blueMP4'
            or media.get('model_generated') is not False or media.get('full_decode') is not True
            or media.get('canonical_sanitized') is not True or media.get('sandbox_network')!='none'
            or any(not sha(media.get(key)) for key in ('fixture_sha256','published_asset_sha256'))
            or any(not integer(media.get(key),1) for key in ('fixture_codec_commands','decoder_commands'))):
        raise RuntimeError('MCP browser requires actual CPU media custody and full decode')
