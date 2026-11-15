"""Loopback TLS OIDC and a network-isolated recovery mailbox for web acceptance."""
import argparse,json,os,secrets,subprocess,time,socket,sys,signal
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[1]
IDENTITY_ROOT=ROOT/'.data/local-identity'
KEYCLOAK='quay.io/keycloak/keycloak@sha256:0f198be292568439d700cdbfb893e69a6009bb43a94a06a945b1d3d506c76b13'
LOCAL_KEYCLOAK='tulshe/local-identity:26.7.0'
MAILPIT='axllent/mailpit@sha256:aef2aacc11f075ec0fb6874275ee4a421e688e11a96ebb296134d1735c7761ce'
ISSUER='https://localhost:18443/realms/tulshe-local'
LABEL='com.tulshe.local-identity'

def run(args,**kwargs):
    return subprocess.run(args,check=True,stdout=subprocess.DEVNULL,**kwargs)

def private(path,value):
    path.write_text(value);path.chmod(0o600)

def initialize():
    IDENTITY_ROOT.mkdir(parents=True,exist_ok=True);IDENTITY_ROOT.chmod(0o700)
    if not (IDENTITY_ROOT/'server.pem').exists():
        run(['openssl','req','-x509','-newkey','rsa:3072','-nodes','-days','365','-keyout',str(IDENTITY_ROOT/'ca.key'),'-out',str(IDENTITY_ROOT/'ca.pem'),'-subj','/CN=Tulshe local acceptance CA'],stderr=subprocess.DEVNULL)
        run(['openssl','req','-newkey','rsa:3072','-nodes','-keyout',str(IDENTITY_ROOT/'server.key'),'-out',str(IDENTITY_ROOT/'server.csr'),'-subj','/CN=localhost'],stderr=subprocess.DEVNULL)
        private(IDENTITY_ROOT/'server.ext','subjectAltName=DNS:localhost,IP:127.0.0.1\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n')
        run(['openssl','x509','-req','-in',str(IDENTITY_ROOT/'server.csr'),'-CA',str(IDENTITY_ROOT/'ca.pem'),'-CAkey',str(IDENTITY_ROOT/'ca.key'),'-CAcreateserial','-out',str(IDENTITY_ROOT/'server.pem'),'-days','365','-extfile',str(IDENTITY_ROOT/'server.ext')],stderr=subprocess.DEVNULL)
    for path in IDENTITY_ROOT.iterdir():
        if path.is_file():path.chmod(0o600)
    credentials=IDENTITY_ROOT/'credentials.json'
    if not credentials.exists():private(credentials,json.dumps({'username':'creator@example.test','password':secrets.token_urlsafe(24)},indent=2)+'\n')
    user=json.loads(credentials.read_text())
    secondary=IDENTITY_ROOT/'credentials-secondary.json'
    if not secondary.exists():private(secondary,json.dumps({'username':'linked.creator@example.test','password':secrets.token_urlsafe(24)},indent=2)+'\n')
    second=json.loads(secondary.read_text())
    bootstrap=IDENTITY_ROOT/'bootstrap.env'
    if not bootstrap.exists():private(bootstrap,'KC_BOOTSTRAP_ADMIN_USERNAME=local-acceptance-admin\nKC_BOOTSTRAP_ADMIN_PASSWORD='+secrets.token_urlsafe(32)+'\n')
    realm={'realm':'tulshe-local','enabled':True,'sslRequired':'all','resetPasswordAllowed':True,'registrationAllowed':False,'loginWithEmailAllowed':True,'duplicateEmailsAllowed':False,'bruteForceProtected':True,'smtpServer':{'host':'tulshe-local-mail','port':'1025','from':'identity@example.test','fromDisplayName':'Tulshe local recovery','auth':'false','ssl':'false','starttls':'false'},'clients':[{'clientId':'tulshe-web','enabled':True,'publicClient':True,'standardFlowEnabled':True,'directAccessGrantsEnabled':False,'redirectUris':['http://localhost:5173/v1/auth/oidc/callback'],'webOrigins':['http://localhost:5173'],'attributes':{'pkce.code.challenge.method':'S256'}}],'users':[{'username':user['username'],'email':user['username'],'emailVerified':True,'enabled':True,'firstName':'Local','lastName':'Creator','credentials':[{'type':'password','value':user['password'],'temporary':False}]}]}
    imports=IDENTITY_ROOT/'import';imports.mkdir(exist_ok=True);imports.chmod(0o700)
    realm['users'].append({'username':second['username'],'email':second['username'],'emailVerified':True,'enabled':True,'firstName':'Linked','lastName':'Creator','credentials':[{'type':'password','value':second['password'],'temporary':False}]})
    private(imports/'tulshe-local-realm.json',json.dumps(realm))
    data=IDENTITY_ROOT/'data';data.mkdir(exist_ok=True);data.chmod(0o700)

def container(name,image,args):
    found=subprocess.run(['docker','container','inspect',name],capture_output=True,text=True)
    if found.returncode==0:
        row=json.loads(found.stdout)[0]
        if row['Config'].get('Labels',{}).get(LABEL)!='true':raise ValueError('Container name belongs to another owner')
        if not row['State']['Running']:run(['docker','start',name])
        return
    run(['docker','run','-d','--name',name,'--label',LABEL+'=true','--network','tulshe-local-identity','--cpus','2','--memory','2g','--pids-limit','256','--cap-drop','ALL','--security-opt','no-new-privileges',*args,image,*(['start','--optimized','--db=dev-file','--http-enabled=false','--https-port=18443','--https-certificate-file=/tls/server.pem','--https-certificate-key-file=/tls/server.key','--hostname=https://localhost:18443','--import-realm'] if name=='tulshe-local-identity' else [])])

def proxy(name,port):
    row=json.loads(subprocess.run(['docker','container','inspect',name],capture_output=True,text=True,check=True).stdout)[0]
    network=json.loads(subprocess.run(['docker','network','inspect','tulshe-local-identity'],capture_output=True,text=True,check=True).stdout)[0]
    if not network['Internal'] or row['Config']['Labels'].get(LABEL)!='true':raise ValueError('Identity proxy requires the owned isolated network')
    address=row['NetworkSettings']['Networks']['tulshe-local-identity']['IPAddress'];subnet=network['IPAM']['Config'][0]['Subnet']
    record=IDENTITY_ROOT/(name+'.proxy.json')
    try:
        old=json.loads(record.read_text());fields=Path(f"/proc/{old['pid']}/stat").read_text().split()
        owned=fields[2]!='Z' and fields[21]==old['start_ticks']
    except (OSError,KeyError,ValueError):old={};owned=False
    with socket.socket() as probe:listening=probe.connect_ex(('127.0.0.1',port))==0
    if listening and owned and old.get('address')==address and old.get('port')==port:return
    if owned:
        os.killpg(old['pid'],signal.SIGTERM)
        for _ in range(20):
            with socket.socket() as probe:
                if probe.connect_ex(('127.0.0.1',port))!=0:break
            time.sleep(.05)
    elif listening:raise ValueError('A local identity port belongs to another process')
    with (IDENTITY_ROOT/(name+'.proxy.log')).open('ab') as log:
        child=subprocess.Popen([sys.executable,'-m','ml.cell_proxy','--address',address,'--port',str(port),'--subnet',subnet],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    private(record,json.dumps({'pid':child.pid,'start_ticks':Path(f'/proc/{child.pid}/stat').read_text().split()[21],'address':address,'port':port}))

def configure_mfa(client):
    """Provision one isolated synthetic OTP subject; never mint a false AMR."""
    import base64
    credentials=dict(line.split('=',1) for line in (IDENTITY_ROOT/'bootstrap.env').read_text().splitlines())
    response=client.post('https://localhost:18443/realms/master/protocol/openid-connect/token',data={'client_id':'admin-cli','grant_type':'password','username':credentials['KC_BOOTSTRAP_ADMIN_USERNAME'],'password':credentials['KC_BOOTSTRAP_ADMIN_PASSWORD']})
    response.raise_for_status();headers={'Authorization':'Bearer '+response.json()['access_token']}
    origin='https://localhost:18443/admin/realms/tulshe-local'
    def call(method,path,**kwargs):
        result=client.request(method,origin+path,headers=headers,**kwargs);result.raise_for_status();return result
    path=IDENTITY_ROOT/'credentials-mfa.json'
    if not path.exists():private(path,json.dumps({'username':'mfa.creator@example.test','password':secrets.token_urlsafe(24),'totp_secret':base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')},indent=2)+'\n')
    user=json.loads(path.read_text())
    existing=call('GET','/users',params={'username':user['username'],'exact':'true'}).json()
    if existing:
        credentials=call('GET','/users/'+existing[0]['id']+'/credentials').json()
        otp=next((item for item in credentials if item['type']=='otp'),None)
        if otp and json.loads(otp['credentialData']).get('secretEncoding') is None and not user.get('legacy_utf8_key_wrapped'):
            # The initial local fixture omitted Keycloak's encoding field. Keep
            # its actual credential unchanged and express that UTF-8 key as a
            # standard Base32 seed for authenticators and the acceptance test.
            user['totp_secret']=base64.b32encode(user['totp_secret'].encode()).decode().rstrip('=')
            user['legacy_utf8_key_wrapped']=True
            private(path,json.dumps(user,indent=2)+'\n')
    if not existing:
        call('POST','/users',json={'username':user['username'],'email':user['username'],'emailVerified':True,'enabled':True,'firstName':'MFA','lastName':'Creator','credentials':[{'type':'password','value':user['password'],'temporary':False},{'type':'otp','userLabel':'Local acceptance TOTP','secretData':json.dumps({'value':user['totp_secret']}),'credentialData':json.dumps({'subType':'totp','digits':6,'counter':0,'period':30,'algorithm':'HmacSHA1','secretEncoding':'BASE32'})}]})
    client_id=call('GET','/clients',params={'clientId':'tulshe-web'}).json()[0]['id']
    mappers=call('GET',f'/clients/{client_id}/protocol-mappers/models').json()
    if not any(item['protocolMapper']=='oidc-amr-mapper' for item in mappers):call('POST',f'/clients/{client_id}/protocol-mappers/models',json={'name':'Real completed authenticator AMR','protocol':'openid-connect','protocolMapper':'oidc-amr-mapper','config':{'id.token.claim':'true','access.token.claim':'true'}})
    for execution in call('GET','/authentication/flows/browser/executions').json():
        reference={'auth-username-password-form':'pwd','auth-otp-form':'otp'}.get(execution.get('providerId'))
        if not reference:continue
        value={'alias':'local-acceptance-amr-'+reference,'config':{'default.reference.value':reference,'default.reference.maxAge':'300'}}
        if execution.get('authenticationConfig'):
            old=call('GET','/authentication/config/'+execution['authenticationConfig']).json();value.update(id=old['id'],config={**old.get('config',{}),**value['config']})
            call('PUT','/authentication/config/'+old['id'],json=value)
        else:call('POST','/authentication/executions/'+execution['id']+'/config',json=value)

def start():
    initialize()
    for image in [KEYCLOAK,MAILPIT]:run(['docker','image','inspect',image],stderr=subprocess.DEVNULL)
    if subprocess.run(['docker','image','inspect',LOCAL_KEYCLOAK],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:
        run(['docker','build','-t',LOCAL_KEYCLOAK,'-f',str(ROOT/'infra/local_identity.Dockerfile'),str(ROOT/'infra')],stderr=subprocess.DEVNULL)
    if subprocess.run(['docker','network','inspect','tulshe-local-identity'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:run(['docker','network','create','--internal','--label',LABEL+'=true','tulshe-local-identity'])
    container('tulshe-local-mail',MAILPIT,['--read-only','--tmpfs','/tmp:rw,size=64m','-e','MP_UI_BIND_ADDR=0.0.0.0:18025','-e','MP_DISABLE_VERSION_CHECK=true','-e','MP_BLOCK_REMOTE_CSS_AND_FONTS=true','-e','MP_MAX_MESSAGES=100','-e','MP_MAX_AGE=1h'])
    container('tulshe-local-identity',LOCAL_KEYCLOAK,['--read-only','--tmpfs','/tmp:rw,size=128m','--user',f'{os.getuid()}:{os.getgid()}','--env-file',str(IDENTITY_ROOT/'bootstrap.env'),'-v',str(IDENTITY_ROOT)+'/server.pem:/tls/server.pem:ro','-v',str(IDENTITY_ROOT)+'/server.key:/tls/server.key:ro','-v',str(IDENTITY_ROOT)+'/import:/opt/keycloak/data/import:ro','-v',str(IDENTITY_ROOT)+'/data:/opt/keycloak/data','-e','JAVA_OPTS_KC_HEAP=-Xms128m -Xmx768m'])
    proxy('tulshe-local-mail',18025);proxy('tulshe-local-identity',18443)
    import ssl
    with httpx.Client(verify=ssl.create_default_context(cafile=str(IDENTITY_ROOT/'ca.pem')),trust_env=False,timeout=2) as client:
        for _ in range(120):
            try:
                response=client.get(ISSUER+'/.well-known/openid-configuration')
                if response.status_code==200 and response.json()['issuer']==ISSUER:break
            except httpx.HTTPError:pass
            time.sleep(.5)
        else:raise RuntimeError('Local TLS issuer did not become ready; inspect its Docker log')
        configure_mfa(client)
    endpoint=ISSUER+'/protocol/openid-connect'
    runtime=ROOT/'.data/runtime-env.json';env=json.loads(runtime.read_text()) if runtime.exists() else {}
    env.update(OIDC_ISSUER=ISSUER,OIDC_TOKEN_ENDPOINT=endpoint+'/token',OIDC_JWKS_URL=endpoint+'/certs',OIDC_AUTHORIZATION_ENDPOINT=endpoint+'/auth',OIDC_ENDPOINT_HOSTS='localhost',OIDC_CLIENTS_JSON=json.dumps({'tulshe-web':['http://localhost:5173/v1/auth/oidc/callback']}),OIDC_WEB_CLIENT_ID='tulshe-web',OIDC_WEB_REDIRECT_URI='http://localhost:5173/v1/auth/oidc/callback',OIDC_CA_BUNDLE_FILE=str(IDENTITY_ROOT/'ca.pem'),OIDC_RECOVERY_URL=ISSUER+'/account')
    private(runtime,json.dumps(env,indent=2)+'\n')
    return {'ready':True,'issuer':ISSUER,'mailbox':'http://localhost:18025','credentials_file':str(IDENTITY_ROOT/'credentials.json'),'ca_file':str(IDENTITY_ROOT/'ca.pem'),'api_restart_required':True,'production_eligible':False}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['start']);parser.parse_args()
    print(json.dumps(start(),indent=2))
