import ast
import json
from pathlib import Path
import subprocess
import sys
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

def _staging(**overrides):
    arguments={'image':'registry.example/tulshe@sha256:'+'a'*64,'namespace':'tulshe-staging','region':'us-east-1','storage_class':'encrypted','writer_cell':'cell-a','writer_epoch':1,'vault_address':'https://vault.internal'}
    return render(**{**arguments,**overrides})

def test_staging_plaintext_scratch_is_a_private_application_created_shm_child():
    deployments=[item for item in _staging()['items'] if item['kind']=='Deployment']
    assert len(deployments)==9
    for deployment in deployments:
        spec=deployment['spec']['template']['spec'];container=spec['containers'][0]
        scratch=Path(next(row['value'] for row in container['env'] if row['name']=='TULSHE_PLAINTEXT_TMPDIR'))
        mount=next(row for row in container['volumeMounts'] if row['name']=='plaintext')
        assert scratch==Path('/dev/shm/tulshe-plaintext')
        assert scratch.is_relative_to(Path('/dev/shm'))
        # Existing crypto/export mkdir(mode0700) must create a child; mounting
        # an existing group-accessible volume root at this leaf is insufficient.
        assert scratch.parent==Path(mount['mountPath']) and scratch!=Path(mount['mountPath'])
        assert not mount.get('readOnly',False)
        volume=next(row for row in spec['volumes'] if row['name']=='plaintext')
        assert volume['emptyDir']=={'medium':'Memory','sizeLimit':'1Gi'}


def test_staging_plaintext_holds_one_bounded_export_inside_unchanged_memory_limits():
    source=Path(__file__).resolve().parents[1]
    def declared_bytes(relative,name):
        # Read closed numeric byte bounds without importing application config,
        # starting services, or needing a database for this renderer contract.
        assignments=(node for node in ast.parse((source/relative).read_text()).body if isinstance(node,ast.Assign))
        value=next(node.value for node in assignments if any(isinstance(target,ast.Name) and target.id==name for target in node.targets))
        def integer(node):
            if isinstance(node,ast.Constant):
                assert type(node.value) is int
                return node.value
            assert isinstance(node,ast.BinOp) and isinstance(node.op,ast.Mult)
            return integer(node.left)*integer(node.right)
        return integer(value)
    archive=declared_bytes('services/api/data_export.py','MAX_BYTES')
    metadata=declared_bytes('services/api/data_export.py','MAX_JSON')
    upload=declared_bytes('services/api/limits.py','MAX_UPLOAD_BYTES')
    generated=declared_bytes('services/asset_processing/client.py','MAX_OUTPUT')
    plaintext_limit=1024**3;tmp_limit=128*1024**2;container_limit=2*1024**3
    assert archive+max(upload,generated)+metadata<plaintext_limit
    for deployment in (item for item in _staging()['items'] if item['kind']=='Deployment'):
        spec=deployment['spec']['template']['spec'];container=spec['containers'][0]
        volumes={row['name']:row for row in spec['volumes']}
        assert volumes['plaintext']['emptyDir']=={'medium':'Memory','sizeLimit':'1Gi'}
        assert volumes['tmp']['emptyDir']=={'medium':'Memory','sizeLimit':'128Mi'}
        assert container['resources']['limits']['memory']=='2Gi'
        assert plaintext_limit+tmp_limit<container_limit


@pytest.mark.parametrize('namespace',['a','0','9-staging','a'*63,'a'+'-'*61+'z'])
def test_staging_accepts_complete_dns_namespace_label_boundaries(namespace):
    value=_staging(namespace=namespace)
    assert value['items'][0]['metadata']['name']==namespace
    assert all(item['metadata']['namespace']==namespace for item in value['items'][1:])

@pytest.mark.parametrize('namespace',['','a'*64,'-a','a-','a.','a.b','a_b','A','a\n',None,1])
def test_staging_rejects_invalid_namespace_labels(namespace):
    with pytest.raises(ValueError,match='Kubernetes namespace'):
        _staging(namespace=namespace)

def test_namespace_rules_do_not_restrict_other_dotted_deployment_identities():
    value=_staging(region='us.east-1',storage_class='encrypted.storage',writer_cell='cell.a')
    assert value['items'][0]['metadata']['labels']['tulshe-region']=='us.east-1'
    claim=next(item for item in value['items'] if item['kind']=='PersistentVolumeClaim')
    assert claim['spec']['storageClassName']=='encrypted.storage'
    for item in value['items']:
        if item['kind']=='Deployment':
            env=item['spec']['template']['spec']['containers'][0]['env']
            assert next(row['value'] for row in env if row['name']=='TULSHE_WRITER_CELL')=='cell.a'

@pytest.mark.parametrize('region',['a','9','us.east-1','a'*63,'us..east'])
def test_staging_preserves_valid_region_label_values(region):
    assert _staging(region=region)['items'][0]['metadata']['labels']['tulshe-region']==region

@pytest.mark.parametrize('region',['us-east-','us-east.','','a'*64])
def test_staging_rejects_invalid_region_label_ends_and_length(region):
    with pytest.raises(ValueError,match='region label'):
        _staging(region=region)

@pytest.mark.parametrize('storage_class',['a','0','fast.ssd','a'*63,'a'*31+'.'+'b'*31])
def test_staging_preserves_valid_storage_class_dns_subdomains(storage_class):
    value=_staging(storage_class=storage_class)
    claim=next(item for item in value['items'] if item['kind']=='PersistentVolumeClaim')
    assert claim['spec']['storageClassName']==storage_class

@pytest.mark.parametrize('storage_class',[
    'encrypted-','fast..ssd','fast.','.fast','-fast.ssd','fast.-ssd','fast.ssd-','','a'*64,
])
def test_staging_rejects_malformed_storage_class_dns_subdomains(storage_class):
    with pytest.raises(ValueError,match='storage class'):
        _staging(storage_class=storage_class)

@pytest.mark.parametrize('writer_cell',['cell.','cell-'])
def test_writer_cell_retains_its_existing_environment_id_grammar(writer_cell):
    value=_staging(writer_cell=writer_cell)
    api=next(item for item in value['items'] if item['kind']=='Deployment' and item['metadata']['name']=='tulshe-api')
    env=api['spec']['template']['spec']['containers'][0]['env']
    assert next(row['value'] for row in env if row['name']=='TULSHE_WRITER_CELL')==writer_cell

@pytest.mark.parametrize('address',[
    'https://vault.internal','https://vault.internal/','https://vault.internal:8200',
    'https://vault.internal:1','https://vault.internal:65535/','https://vault.internal:08200',
    'https://localhost:8200','HTTPS://VAULT.INTERNAL:8200','https://[::1]',
    'https://[2001:db8::1]:8200/','https://[fe80::1%25eth0]:8200',
])
def test_staging_preserves_valid_https_vault_origins_and_ipv6(address):
    value=_staging(vault_address=address)
    providers=[item for item in value['items'] if item['kind']=='SecretProviderClass']
    assert len(providers)==9
    assert all(item['spec']['parameters']['vaultAddress']==address for item in providers)

@pytest.mark.parametrize('address',[
    'http://vault.internal','https://','https://:8200','https://vault.internal:',
    'https://vault.internal:not-a-port','https://vault.internal:-1','https://vault.internal:0',
    'https://vault.internal:65536','https://vault.internal:8200:443',
    'https://[::1]extra','https://[::1]:','https://[::1]:no','https://[::1]:0',
    'https://[::1]:65536','https://[::1','https://user:password@vault.internal',
    'https://@vault.internal','https://:@vault.internal','https://vault.internal/path',
    'https://vault.internal?query=1','https://vault.internal?','https://vault.internal#fragment',
    'https://vault.internal#','https://vault.internal\\other',' https://vault.internal',
    'https://vault.internal ','https://va\nult.internal','https://\tvault.internal',
    '\x00https://vault.internal','https://vault.internal\x7f',None,1,
])
def test_staging_rejects_malformed_or_nonorigin_vault_authorities(address):
    with pytest.raises(ValueError,match='HTTPS secret-manager origin'):
        _staging(vault_address=address)

@pytest.mark.parametrize('option,value',[
    ('--namespace','tulshe-'),('--vault-address','https://vault.internal:not-a-port'),
])
@pytest.mark.parametrize('existing_output',[False,True])
def test_staging_cli_rejects_invalid_inputs_before_output_write(tmp_path,option,value,existing_output):
    target=tmp_path/'rendered.json'
    if existing_output:target.write_text('preserve existing deployment\n')
    before=target.read_bytes() if existing_output else None
    command=[sys.executable,str(Path(__file__).with_name('render_staging.py')),
        '--image','registry.example/tulshe@sha256:'+'a'*64,'--storage-class','encrypted',
        '--writer-cell','cell-a','--writer-epoch','1','--vault-address','https://vault.internal',
        '--output',str(target),option,value]
    result=subprocess.run(command,capture_output=True,text=True,timeout=5)
    assert result.returncode!=0 and 'ValueError' in result.stderr
    assert target.read_bytes()==before if existing_output else not target.exists()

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
