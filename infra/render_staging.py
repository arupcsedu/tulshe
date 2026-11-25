"""Render a private staging control plane; does not apply/publish infrastructure."""
import argparse,json,re
from pathlib import Path
from urllib.parse import urlsplit

COLLECTOR='otel/opentelemetry-collector-contrib:0.165.0@sha256:e40d61f10c9a617cca1ffd1be4d7e2b3a4b0f0001798ff07e58cabe82e618cea'
PROMETHEUS='prom/prometheus:v3.7.3@sha256:49214755b6153f90a597adcbff0252cc61069f8ab69ce8411285cd4a560e8038'
_DNS_LABEL=r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'

def _validate_vault_address(address):
    message='An approved HTTPS secret-manager origin is required'
    if not isinstance(address,str) or not address or any(ord(char)<33 or ord(char)==127 or char.isspace() for char in address) or '\\' in address:
        raise ValueError(message)
    try:
        vault=urlsplit(address)
        host=vault.hostname
        port=vault.port  # urlsplit alone does not validate the port.
    except ValueError:
        raise ValueError(message) from None
    if (vault.scheme!='https' or not host or vault.username is not None or vault.password is not None
            or vault.path not in {'','/'} or '?' in address or '#' in address):
        raise ValueError(message)
    if vault.netloc.startswith('['):
        # urlsplit validates bracketed literals; keep valid IPv6 authorities.
        suffix=vault.netloc[vault.netloc.index(']')+1:]
    else:
        _,separator,raw_port=vault.netloc.partition(':')
        suffix=':'+raw_port if separator else ''
    if (suffix and not re.fullmatch(r':[0-9]+',suffix)) or (port is not None and not 1<=port<=65535):
        raise ValueError(message)

def render(*,image,namespace,region,storage_class,writer_cell,writer_epoch,vault_address):
    if not re.fullmatch(r'[a-zA-Z0-9./_:-]+@sha256:[0-9a-f]{64}',image):raise ValueError('The application image must be immutable and digest-pinned')
    if not isinstance(namespace,str) or not re.fullmatch(_DNS_LABEL,namespace):
        raise ValueError('The Kubernetes namespace must be a DNS label of 1 to 63 characters')
    if not isinstance(region,str) or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]{0,61}[a-z0-9])?',region):
        raise ValueError('Invalid staging region label')
    if not isinstance(storage_class,str) or not 1<=len(storage_class)<=63 or not re.fullmatch(_DNS_LABEL+r'(?:\.'+_DNS_LABEL+r')*',storage_class):
        raise ValueError('Invalid staging storage class')
    if not re.fullmatch('[a-z0-9][a-z0-9.-]{0,62}',writer_cell):raise ValueError('Invalid staging deployment identity')
    if not isinstance(writer_epoch,int) or isinstance(writer_epoch,bool) or writer_epoch<1:raise ValueError('A positive writer epoch is required')
    _validate_vault_address(vault_address)
    objects=[]
    def add(kind,name,spec=None,**extra):
        value={'apiVersion':'apps/v1' if kind=='Deployment' else 'networking.k8s.io/v1' if kind=='NetworkPolicy' else 'secrets-store.csi.x-k8s.io/v1' if kind=='SecretProviderClass' else 'v1','kind':kind,'metadata':{'name':name,'namespace':namespace},**extra}
        if spec is not None:value['spec']=spec
        objects.append(value);return value
    objects.append({'apiVersion':'v1','kind':'Namespace','metadata':{'name':namespace,'labels':{'pod-security.kubernetes.io/enforce':'restricted','tulshe-region':region}}})
    add('PersistentVolumeClaim','tulshe-encrypted-artifacts',{'accessModes':['ReadWriteMany'],'storageClassName':storage_class,'resources':{'requests':{'storage':'100Gi'}}})
    profiles=[('api',None),('worker-interactive','interactive'),('worker-research','research'),('worker-image','image'),('worker-short-media','short-media'),('worker-long-media','long-media'),('worker-media','media'),('worker-provider','provider'),('worker-encoding','encoding')]
    # Mount the bounded tmpfs parent so crypto/export can create their own
    # mode0700 scratch child instead of trusting a pre-existing volume root.
    base_env=[{'name':'TULSHE_PROFILE','value':'staging'},{'name':'TULSHE_DATA_ROOT','value':'/data'},{'name':'TULSHE_PLAINTEXT_TMPDIR','value':'/dev/shm/tulshe-plaintext'},{'name':'TULSHE_OBJECT_ENCRYPTION','value':'1'},{'name':'TULSHE_CRYPTO_KEYRING_FILE','value':'/run/secrets/crypto-keyring'},{'name':'TULSHE_SIGNING_KEY_FILE','value':'/run/secrets/signing-key'},{'name':'TULSHE_SAFETY_MODE','value':'required'},{'name':'TULSHE_SAFETY_URL','value':'http://safety-worker.internal:18106'},{'name':'TULSHE_SAFETY_TOKEN_FILE','value':'/run/secrets/safety-token'},{'name':'TULSHE_SAFETY_POLICY_VERSION','value':'reviewed-policy-required'},{'name':'TULSHE_SAFETY_SCANNER_RELEASE','value':'qualified-scanner-required'},{'name':'TULSHE_WRITER_FENCE_REQUIRED','value':'1'},{'name':'TULSHE_WRITER_CELL','value':writer_cell},{'name':'TULSHE_WRITER_EPOCH','value':str(writer_epoch)},{'name':'TULSHE_DATABASE_ENCRYPTION_AT_REST','value':'verification-required'},{'name':'TULSHE_OTEL_ENABLED','value':'1'},{'name':'TULSHE_OTEL_COLLECTOR_ORIGIN','value':'https://otel-collector.internal:4318'},{'name':'TULSHE_OTEL_CA_FILE','value':'/run/secrets/otel-ca'},{'name':'TULSHE_OTEL_CLIENT_CERT_FILE','value':'/run/secrets/otel-cert'},{'name':'TULSHE_OTEL_CLIENT_KEY_FILE','value':'/run/secrets/otel-key'},{'name':'DATABASE_URL','valueFrom':{'secretKeyRef':{'name':'tulshe-database-url','key':'url'}}}]
    security={'allowPrivilegeEscalation':False,'readOnlyRootFilesystem':True,'capabilities':{'drop':['ALL']},'seccompProfile':{'type':'RuntimeDefault'}}
    for component,queue in profiles:
        name='tulshe-'+component;labels={'app.kubernetes.io/name':'tulshe','app.kubernetes.io/component':component}
        add('ServiceAccount',name,automountServiceAccountToken=False)
        add('SecretProviderClass',name,{'provider':'vault','parameters':{'vaultAddress':vault_address,'roleName':name+'-'+region,'objects':'- objectName: crypto-keyring\n  secretPath: tulshe/'+region+'/'+component+'\n  secretKey: crypto-keyring\n- objectName: signing-key\n  secretPath: tulshe/'+region+'/'+component+'\n  secretKey: signing-key\n- objectName: safety-token\n  secretPath: tulshe/'+region+'/'+component+'\n  secretKey: safety-token\n- objectName: otel-ca\n  secretPath: tulshe/'+region+'/'+component+'\n  secretKey: otel-ca\n- objectName: otel-cert\n  secretPath: tulshe/'+region+'/'+component+'\n  secretKey: otel-cert\n- objectName: otel-key\n  secretPath: tulshe/'+region+'/'+component+'\n  secretKey: otel-key\n'}})
        container={'name':component,'image':image,'imagePullPolicy':'IfNotPresent','securityContext':security,'env':base_env,'resources':{'requests':{'cpu':'250m','memory':'256Mi'},'limits':{'cpu':'2','memory':'2Gi'}},'volumeMounts':[{'name':'artifacts','mountPath':'/data'},{'name':'plaintext','mountPath':'/dev/shm'},{'name':'tmp','mountPath':'/tmp'},{'name':'secrets','mountPath':'/run/secrets','readOnly':True}]}
        if queue:
            container['command']=['python','-m','services.api.worker','--queue',queue]
            container['env']=[*base_env,{'name':'TULSHE_ORCHESTRATOR_ENABLED','value':'1'}]
        else:
            container['ports']=[{'name':'http','containerPort':8000}];container['readinessProbe']={'exec':{'command':['python','-c','from services.api.operations import readiness; raise SystemExit(0 if readiness()["ready"] else 1)']},'periodSeconds':10,'timeoutSeconds':5};container['livenessProbe']={'httpGet':{'path':'/healthz','port':8000},'periodSeconds':15,'timeoutSeconds':3}
        add('Deployment',name,{'replicas':2 if component=='api' else 1,'selector':{'matchLabels':labels},'template':{'metadata':{'labels':labels,'annotations':{'sidecar.istio.io/inject':'true'}},'spec':{'serviceAccountName':name,'automountServiceAccountToken':False,'terminationGracePeriodSeconds':60,'securityContext':{'runAsNonRoot':True,'runAsUser':10001,'runAsGroup':10001,'fsGroup':10001},'containers':[container],'volumes':[{'name':'artifacts','persistentVolumeClaim':{'claimName':'tulshe-encrypted-artifacts'}},{'name':'plaintext','emptyDir':{'medium':'Memory','sizeLimit':'1Gi'}},{'name':'tmp','emptyDir':{'medium':'Memory','sizeLimit':'128Mi'}},{'name':'secrets','csi':{'driver':'secrets-store.csi.k8s.io','readOnly':True,'volumeAttributes':{'secretProviderClass':name}}}]}}})
    add('Service','tulshe-api',{'type':'ClusterIP','selector':{'app.kubernetes.io/component':'api'},'ports':[{'name':'http','port':8000,'targetPort':8000}]})
    add('NetworkPolicy','default-deny',{'podSelector':{},'policyTypes':['Ingress','Egress']})
    add('NetworkPolicy','private-control-ingress',{'podSelector':{'matchLabels':{'app.kubernetes.io/component':'api'}},'policyTypes':['Ingress'],'ingress':[{'from':[{'podSelector':{'matchLabels':{'app.kubernetes.io/component':'gateway'}}},{'podSelector':{'matchLabels':{'app.kubernetes.io/component':'operations'}}}],'ports':[{'protocol':'TCP','port':8000}]}]})
    add('NetworkPolicy','control-private-egress',{'podSelector':{'matchLabels':{'app.kubernetes.io/name':'tulshe'}},'policyTypes':['Egress'],'egress':[{'to':[{'namespaceSelector':{'matchLabels':{'kubernetes.io/metadata.name':'kube-system'}}}],'ports':[{'protocol':'UDP','port':53},{'protocol':'TCP','port':53}]},{'to':[{'podSelector':{'matchLabels':{'tulshe-private-dependency':'true'}}}],'ports':[{'protocol':'TCP','port':5432},{'protocol':'TCP','port':7233},{'protocol':'TCP','port':8333},{'protocol':'TCP','port':4318},{'protocol':'TCP','port':18000},{'protocol':'TCP','port':18101},{'protocol':'TCP','port':18104},{'protocol':'TCP','port':18106}]}]})
    for component in ('worker-research','worker-provider'):
        add('NetworkPolicy',component+'-approved-egress',{'podSelector':{'matchLabels':{'app.kubernetes.io/component':component}},'policyTypes':['Egress'],'egress':[{'to':[{'podSelector':{'matchLabels':{'app.kubernetes.io/component':'egress-proxy'}}}],'ports':[{'protocol':'TCP','port':8443}]}]})
    objects.append({'apiVersion':'security.istio.io/v1','kind':'PeerAuthentication','metadata':{'name':'strict-workload-mtls','namespace':namespace},'spec':{'mtls':{'mode':'STRICT'}}})
    return {'apiVersion':'v1','kind':'List','items':objects,'metadata':{'annotations':{'tulshe.qualification':'Template only. Requires approved KMS storage, database TLS, safety release, private dependencies, secret-manager policy, signed image and egress-proxy policy before readiness.'}}}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--image',required=True);parser.add_argument('--namespace',default='tulshe-staging');parser.add_argument('--region',default='us-east-1');parser.add_argument('--storage-class',required=True);parser.add_argument('--writer-cell',required=True);parser.add_argument('--writer-epoch',type=int,required=True);parser.add_argument('--vault-address',required=True);parser.add_argument('--output',required=True)
    args=parser.parse_args();target=Path(args.output);target.write_text(json.dumps(render(image=args.image,namespace=args.namespace,region=args.region,storage_class=args.storage_class,writer_cell=args.writer_cell,writer_epoch=args.writer_epoch,vault_address=args.vault_address),indent=2)+'\n');print(str(target))
