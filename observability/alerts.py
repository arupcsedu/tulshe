"""Executable alert decisions mirror exported Prometheus rules for incident drills."""
def alerts(snapshot):
    result=[]
    def add(name,severity,reason):result.append({'name':name,'severity':severity,'reason':reason,'runbook':'docs/dev/runbooks/platform-operations.md#'+name.lower()})
    if snapshot.get('unbalanced_journals',0) or snapshot.get('wallet_projection_drift',0):add('BillingIntegrity','critical','A monetary invariant is violated; fence affected paid admissions and investigate.')
    if snapshot.get('terminal_unsettled',0):add('TerminalSettlement','critical','Terminal jobs still hold reservations; reconcile before retrying financial writes.')
    if snapshot.get('provider_unknown_seconds',0)>300:add('ProviderReconciliation','warning','Preserve original attempt identity and reconcile unknown provider spend.')
    if snapshot.get('deletion_backlog',0)>0 and snapshot.get('deletion_backlog_age_seconds',0)>1800:add('DeletionBacklog','warning','Revoked or expired objects exceed the cleanup window.')
    if snapshot.get('safety_pending',0)>0 and snapshot.get('safety_pending_age_seconds',0)>600:add('SafetyReview','warning','Private results await review; never bypass the publication gate.')
    if snapshot.get('runtime_purge_pending',0)>0 and snapshot.get('runtime_purge_age_seconds',0)>900:add('RuntimePurge','warning','A private inference receipt or cached result still awaits deletion.')
    for queue in snapshot.get('queues',[]):
        limit=5 if queue.get('queue')=='interactive' else 300
        if queue.get('oldest_seconds',0)>limit:add('QueueAge','warning','An admitted lane exceeds its queue-wait budget; shed new work on that lane.')
    fast=snapshot.get('api_error_fraction_5m',0);hour=snapshot.get('api_error_fraction_1h',0);slow=snapshot.get('api_error_fraction_30m',0);six=snapshot.get('api_error_fraction_6h',0)
    if snapshot.get('api_requests_1h',0)>=100 and fast>.0144 and hour>.0144:add('ApiFastBurn','critical','Both short/long windows exceed14.4times the99.9percent error budget.')
    elif snapshot.get('api_requests_6h',0)>=100 and slow>.006 and six>.006:add('ApiSlowBurn','warning','Both windows exceed6times the99.9percent error budget.')
    if snapshot.get('security_rejections',0)>0:add('SecurityFailure','critical','A signature, tenant, egress or safety failure requires security review.')
    return result
