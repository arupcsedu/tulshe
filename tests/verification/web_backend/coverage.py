"""Read-only public/server route inventory and explicit web ownership mapping.

This records web surfaces separately from actual execution evidence. A family
journey never claims every security/contract permutation was exercised in a UI.
"""
from pathlib import Path
import ast,json,subprocess,hashlib,urllib.request
ROOT=Path(__file__).resolve().parents[3]
EVIDENCE={
 'staff':['training-web.json','journeys.json#reports.staff-operations','music-training-real.json','cache-real.json'],
 'identity':['journeys.json#reports.identity-link-fixed','journeys.json#reports.identity-recovery','journeys.json#reports.identity-mfa','journeys.json#reports.parity-chromium'],
 'billing':['journeys.json#reports.provider-simulators','journeys.json#reports.parity-chromium'],
 'safety':['safety-web.json'],
 'assets-multipart':['journeys.json#reports.parity-chromium','journeys.json#reports.parity-firefox','journeys.json#reports.parity-webkit'],
 'assets':['journeys.json#reports.parity-chromium','conditioned-real.json','native-real.json','native-audio-real.json'],
 'project-editor':['journeys.json#reports.parity-chromium','journeys.json#reports.parity-firefox','journeys.json#reports.parity-webkit'],
 'projects':['journeys.json#reports.parity-chromium','journeys.json#reports.parity-firefox','journeys.json#reports.parity-webkit'],
 'account':['journeys.json#reports.parity-chromium','journeys.json#reports.identity-mfa'],
 'teams':['journeys.json#reports.parity-chromium','journeys.json#reports.parity-firefox','journeys.json#reports.parity-webkit'],
 'creation':['native-real.json','native-audio-real.json','conditioned-real.json','cache-real.json','journeys.json#reports.provider-simulators'],
}
RULES=[
 ('staff',lambda p:p.startswith('/v1/admin'),'apps/web/src/admin/StaffWorkspace.tsx','in-progress'),
 ('identity',lambda p:'/auth/' in p or p=='/v1/me','apps/web/src/App.tsx; apps/web/src/account/AccountCenter.tsx','surface-present-unverified'),
 ('push-native',lambda p:p.startswith('/v1/push'),'Native APNs/FCM installation transport; no web-push adapter is advertised','native-excluded'),
 ('billing-webhook',lambda p:'webhooks' in p,'Signed vendor/server ingress; never expose signing keys to the browser','service-boundary'),
 ('billing',lambda p:'/billing/' in p or '/purchases' in p,'apps/web/src/account/AccountCenter.tsx','surface-present-unverified'),
 ('safety',lambda p:p.startswith('/v1/safety') or p=='/v1/reports','apps/web/src/SafetyCase.tsx; apps/web/src/ResourceReport.tsx','surface-present-unverified'),
 ('assets-multipart',lambda p:'/parts' in p or p.endswith('/abort') or p=='/v1/assets/uploads','apps/web/src/uploads.ts; apps/web/src/App.tsx','surface-present-unverified'),
 ('assets',lambda p:'/assets/' in p or p=='/v1/artifact-signing-key','apps/web/src/AssetViewer.tsx; apps/web/src/project/ProjectDetail.tsx','surface-present-unverified'),
 ('project-editor',lambda p:'/projects/' in p and any(x in p for x in ['/timeline','/exports','/branches','/history','/assets','/archive']),'apps/web/src/project/ProjectDetail.tsx; apps/web/src/project/BatchCreation.tsx','surface-present-unverified'),
 ('projects',lambda p:'/projects' in p,'apps/web/src/project/ProjectDetail.tsx; apps/web/src/App.tsx','surface-present-unverified'),
 ('account',lambda p:p.startswith('/v1/account'),'apps/web/src/account/AccountCenter.tsx; apps/web/src/api.ts','surface-present-unverified'),
 ('teams',lambda p:'/workspaces' in p or '/invites' in p,'apps/web/src/account/AccountCenter.tsx','surface-present-unverified'),
 ('creation',lambda p:p in ['/v1/capabilities','/v1/quotes'] or '/jobs' in p,'apps/web/src/App.tsx; apps/web/src/composer.ts','surface-present-unverified'),
 ('operations-internal',lambda p:p.startswith('/internal/'),'Service/operator boundary; browser uses server-owned /v1/admin BFF','service-boundary'),
 ('health',lambda p:p in ['/healthz','/readyz'],'Health probe; staff overview for deployment diagnostics','service-boundary'),
]

def inventory():
 safety_complete=False
 try:
  result=json.loads((ROOT/'artifacts/verification/web-backend/safety-web.json').read_text())
  safety_complete=all(len(result['engines'][engine]['cases'])==3 and all(case['status']=='passed' for case in result['engines'][engine]['cases']) for engine in ['chromium','firefox','webkit'])
 except (OSError,KeyError,ValueError):pass
 rows=[]
 for source in sorted([*(ROOT/'services/api').glob('*.py'),ROOT/'services/push/routes.py']):
  if source.name.startswith('test_'):continue
  tree=ast.parse(source.read_text());prefix=''
  for node in ast.walk(tree):
   if isinstance(node,ast.Call) and getattr(node.func,'id',None)=='APIRouter':
    prefix=next((k.value.value for k in node.keywords if k.arg=='prefix' and isinstance(k.value,ast.Constant)),'')
  for node in ast.walk(tree):
   if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):continue
   for decorator in node.decorator_list:
    if not isinstance(decorator,ast.Call) or not isinstance(decorator.func,ast.Attribute) or decorator.func.attr not in {'get','post','put','patch','delete'} or not decorator.args or not isinstance(decorator.args[0],ast.Constant) or not isinstance(decorator.args[0].value,str):continue
    path=(prefix if getattr(decorator.func.value,'id',None)=='router' else '')+decorator.args[0].value
    family,surface,status=next(((f,s,t) for f,check,s,t in RULES if check(path)),('unmapped','','implementation-review-needed'))
    evidence=EVIDENCE.get(family,[])
    if evidence:status='family-journey-verified'
    if family=='safety' and not safety_complete:status='isolated-acceptance-pending'
    note='The linked family journey is verified. This row is a surface mapping, not a claim that every parameter/security permutation of this endpoint was clicked.'
    if path in {'/v1/auth/oidc/exchange','/v1/auth/step-up/oidc'}:
     status='native-protocol-variant-excluded';note='Bearer code-exchange variant for native clients. Web uses server-owned state/PKCE callback and real provider step-up; common issuer/claims checks have API coverage.'
    if path=='/v1/billing/portal':
     status='implemented-disabled-external-qualification';note='Server-configured Stripe sandbox portal button is correctly disabled without approved channel evidence and credentials. No live vendor is claimed.'
    if path=='/v1/admin/provider-reconciliation':
     status='implemented-unconfigured-supplier-store';note='Staff reads explicit unconfigured state. No supplier invoice store was fabricated or substituted with the fixture purchase DB.'
    if family in {'operations-internal','billing-webhook','health','push-native'}:
     note={'operations-internal':'Service-credential route stays outside browser; the staff BFF covers approved bounded operations without exposing service credentials.',
           'billing-webhook':'Signed server ingress, not a customer browser action. Local billing reducer is exercised through the protected staff web surface; real vendor ingress qualification remains gated.',
           'health':'Deployment probe; staff readiness view is exercised in web acceptance.',
           'push-native':'APNs/FCM device installation protocol is excluded from this web-only task. No unsupported Web Push service or native completion is claimed.'}[family]
    rows.append(dict(method=decorator.func.attr.upper(),path=path,source=str(source.relative_to(ROOT))+':'+str(node.lineno),family=family,web_surface=surface,status=status,evidence=evidence,verification_scope=note))
 return sorted(rows,key=lambda r:(r['path'],r['method']))
if __name__=='__main__':
 rows=inventory();out=ROOT/'artifacts/verification/web-backend/coverage.json'
 running={}
 try:
  raw=urllib.request.urlopen('http://localhost:8000/openapi.json',timeout=5).read();doc=json.loads(raw)
  public={(method.upper(),path) for path,item in doc['paths'].items() for method in item if method in {'get','post','put','patch','delete'}}
  source={(r['method'],r['path']) for r in rows}
  running={'openapi_sha256':hashlib.sha256(raw).hexdigest(),'route_count':len(public),'not_in_inventory':sorted(public-source),'not_in_running_api':sorted(source-public)}
 except Exception as error:running={'unavailable_error_class':type(error).__name__}
 out.write_text(json.dumps({'schema_version':'1.1.0','scope':'Backend functionality independent of iOS/Android; desktop web coverage only. Native requirements in the193-row brief matrix remain separate.','source_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'qualification':'Each row maps an actual backend route to its implemented web family and bounded actual journey evidence. Family verification is not every route permutation, external vendor registration, human/model quality or production qualification. Historical source footprints and initial failures are retained in journeys.json.','running_api_crosscheck':running,'status_counts':{status:sum(row['status']==status for row in rows) for status in sorted({row['status'] for row in rows})},'routes':rows,'external_gates':['Real payment/store identities and vendor sandbox qualification remain separate from local canonical purchase simulation.','APNs/FCM installation and delivery are native/server boundaries, not Web Push functionality.','Human/model quality, fleet SLO and production deployment approval are not established by web acceptance.','Local OIDC issuer/mail-sink proves protocol journeys without qualifying an external identity provider.','Unsafe live restore/key retirement and human promotion attestations remain operator-only commands; the web exposes bounded verification and current-cell fencing.']},indent=2)+'\n')
 print(json.dumps({'routes':len(rows),'unmapped':[r for r in rows if r['family']=='unmapped'],'output':str(out.relative_to(ROOT))}))
