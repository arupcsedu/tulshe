import json
from pathlib import Path
import pytest
from observability.alerts import alerts
from .fleet_replay import replay
from .render_staging import render

def test_incident_rules_page_money_security_and_multiwindow_burn():
    critical=alerts({'wallet_projection_drift':1,'terminal_unsettled':2,'security_rejections':1,'api_error_fraction_5m':.02,'api_error_fraction_1h':.02,'api_requests_1h':500})
    assert {row['name'] for row in critical}=={'BillingIntegrity','TerminalSettlement','SecurityFailure','ApiFastBurn'}
    assert all(row['severity']=='critical' for row in critical)
    assert alerts({'api_error_fraction_5m':.9,'api_error_fraction_1h':0,'api_requests_1h':500})==[]
    assert alerts({'api_error_fraction_5m':.9,'api_error_fraction_1h':.9,'api_requests_1h':2})==[]

def test_synthetic_safety_deletion_provider_and_queue_incidents_are_isolated():
    rows=alerts({'safety_pending':1,'safety_pending_age_seconds':700,'deletion_backlog':1,'deletion_backlog_age_seconds':2000,'provider_unknown_seconds':400,'queues':[{'queue':'interactive','oldest_seconds':8}]})
    assert {row['name'] for row in rows}=={'SafetyReview','DeletionBacklog','ProviderReconciliation','QueueAge'}
    assert all(row['severity']=='warning' for row in rows)

def test_rendered_staging_has_pins_identities_private_admin_tmpfs_and_no_secret_values():
    value=render(image='registry.example/tulshe@sha256:'+'a'*64,namespace='tulshe-staging',region='us-east-1',storage_class='approved-kms-storage',writer_cell='cell-a',writer_epoch=2,vault_address='https://vault.internal:8200')
    deployments=[item for item in value['items'] if item['kind']=='Deployment'];assert len(deployments)==9
    accounts=set()
    for item in deployments:
        spec=item['spec']['template']['spec'];accounts.add(spec['serviceAccountName']);assert spec['automountServiceAccountToken'] is False
        assert spec['securityContext']['runAsNonRoot'] is True
        container=spec['containers'][0];assert '@sha256:' in container['image'] and container['securityContext']['readOnlyRootFilesystem']
        assert container['securityContext']['capabilities']['drop']==['ALL']
        assert container['resources']['limits']['memory']=='2Gi'
        assert any(volume.get('emptyDir',{}).get('medium')=='Memory' for volume in spec['volumes'])
    assert len(accounts)==9
    api=next(item for item in deployments if item['metadata']['name']=='tulshe-api')
    assert 'readiness' in api['spec']['template']['spec']['containers'][0]['readinessProbe']['exec']['command'][-1]
    assert any(item['kind']=='NetworkPolicy' and item['metadata']['name']=='default-deny' for item in value['items'])
    assert any(item['kind']=='PeerAuthentication' and item['spec']['mtls']['mode']=='STRICT' for item in value['items'])
    text=json.dumps(value);assert 'cpu-dev-signing-key' not in text and 'Bearer ' not in text and 'tulshe_dev_only' not in text
    assert all(item['spec']['type']=='ClusterIP' for item in value['items'] if item['kind']=='Service')

def test_staging_refuses_mutable_images_or_unbounded_deployment_ids():
    arguments={'image':'registry.example/tulshe:latest','namespace':'tulshe','region':'us-east-1','storage_class':'encrypted','writer_cell':'a','writer_epoch':1,'vault_address':'https://vault.internal'}
    with pytest.raises(ValueError):render(**arguments)

def test_replay_is_reproducible_blocks_unmeasured_lanes_and_models_drain():
    measured={'text':{'samples_seconds':[1,2],'qualified':False},'image':{'samples_seconds':[1],'qualified':False},'song':{'samples_seconds':[2],'qualified':False},'speech':{'samples_seconds':[3],'qualified':False}}
    arguments={'paid_accounts':100,'free_accounts':1500,'free_redemption':.35,'fleet_gpus':4,'horizon_seconds':3600,'seed':31}
    first=replay(measured,**arguments);second=replay(measured,**arguments);drained=replay(measured,**arguments,drain=True)
    assert first==second and first['fleet_qualified'] is False and first['blocked_unmeasured_or_drained']>0
    assert first['offered_events']==first['profile_covered_events']+first['blocked_unmeasured_or_drained']
    assert drained['worker_drains']==1 and drained['blocked_unmeasured_or_drained']>=first['blocked_unmeasured_or_drained']
    assert first['modeled_gpu_cost_usd'] is None

def test_alert_rule_and_dashboard_artifacts_are_valid_and_tenant_free():
    root=Path(__file__).resolve().parents[1]
    rules=json.loads((root/'observability/config/alerts.rules.json').read_text());dashboard=json.loads((root/'observability/config/dashboard.json').read_text())
    assert len(rules['groups'][0]['rules'])==11 and len(dashboard['panels'])>=8
    for rule in rules['groups'][0]['rules']:assert rule['expr'] and rule['for'] and rule['annotations']['runbook_url']
    text=json.dumps([{'expr':rule['expr'],'labels':rule['labels']} for rule in rules['groups'][0]['rules']])+json.dumps([panel['targets'] for panel in dashboard['panels']])
    for forbidden in ('workspace_id','user_id','job_id','receipt','signed_url'):assert forbidden not in text

def test_runtime_purge_incident_waits_for_actual_age_and_pending_state():
    assert alerts({'runtime_purge_pending':1,'runtime_purge_age_seconds':901})[0]['name']=='RuntimePurge'
    assert alerts({'runtime_purge_pending':1,'runtime_purge_age_seconds':10})==[]
