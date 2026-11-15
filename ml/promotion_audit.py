"""Offline blinded paired evidence accounting; never promotes a live release."""
from __future__ import annotations
import argparse,base64,hashlib,json,math,os,re,secrets
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation
from fractions import Fraction
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

class AuditError(ValueError):pass
MAX_PAIRS=2000
MAX_SAFETY_CASES=6000
AAD=b'tulshe-paired-promotion-v1'
STATES={'completed','partial','cancelled','timed_out','blocked','failed'}

def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()
def sha(value):return hashlib.sha256(value).hexdigest()
def require(condition,message):
    if not condition:raise AuditError(message)
def integer(value):return type(value) is int and 0<=value<=9007199254740991
def checksum(value):return isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value) is not None
def comparable(pair):return all(pair[side]['state']=='completed' and pair[side]['integrity_ok'] for side in ['candidate','incumbent'])
def identity(value):return isinstance(value,str) and re.fullmatch('[A-Za-z0-9_.-]{1,120}',value) is not None
def unique(values):return isinstance(values,list) and all(identity(v) for v in values) and len(set(values))==len(values)
def date(value):
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        require(result.tzinfo is not None,'An explicit timezone is required')
        return result
    except (ValueError,TypeError,AttributeError):raise AuditError('Invalid attestation date') from None
def decimal(value):
    require(isinstance(value,str) and len(value)<=32,'Ratios must be bounded exact decimal strings')
    try:result=Decimal(value)
    except InvalidOperation:raise AuditError('Invalid exact decimal ratio') from None
    require(result.is_finite(),'Finite decimal ratio required')
    return result

def sign(value,signer_id,key):
    return {'signer_id':signer_id,'value':value,'signature':base64.b64encode(key.sign(packed(value))).decode()}

def key_identity(principal):
    try:
        encoded=principal['public_key'];raw=base64.b64decode(encoded,validate=True)
        require(len(raw)==32 and base64.b64encode(raw).decode()==encoded,'Registry keys must be canonical base64 encoded Ed25519 keys')
        return raw
    except (KeyError,TypeError,ValueError):raise AuditError('Registry keys must be canonical base64 encoded Ed25519 keys') from None

def registry_keys(registry):
    require(isinstance(registry,dict) and 1<=len(registry)<=8192 and all(identity(ident) and isinstance(value,dict) for ident,value in registry.items()),'Bounded explicit principal registry required')
    for value in registry.values():
        roles=value.get('roles');require(isinstance(roles,list) and roles and all(role in {'operator','reviewer','safety','generator'} for role in roles) and len(set(roles))==len(roles) and type(value.get('independent')) is bool and value.get('kind') in {'independent-human','independent-evaluator','test-fixture'},'Explicit principal roles, independence and attestation kind required')
    return {ident:key_identity(value) for ident,value in registry.items()}

def verified(envelope,registry,role):
    require(isinstance(envelope,dict) and set(envelope)=={'signer_id','value','signature'} and isinstance(envelope['value'],dict),'A signed observation object envelope is required')
    principal=registry.get(envelope['signer_id'])
    require(isinstance(principal,dict) and role in principal.get('roles',[]) and principal.get('independent') is True,'An independent authorized signer is required')
    try:Ed25519PublicKey.from_public_bytes(key_identity(principal)).verify(base64.b64decode(envelope['signature'],validate=True),packed(envelope['value']))
    except Exception:raise AuditError('Invalid observation signature') from None
    return envelope['value'],principal

def release(pins):
    require(isinstance(pins,dict) and identity(pins.get('release_id')) and isinstance(pins.get('model_id'),str) and pins['model_id'],'Exact release/model identities required')
    require(all(checksum(pins.get(k)) for k in ['checkpoint_digest','tokenizer_digest','template_digest']),'Exact release component digests required')
    require(re.fullmatch('sha256:[0-9a-f]{64}',pins.get('runtime_image_digest','')) is not None,'Exact runtime image digest required')
    return digest(pins)

def artifact(ref,root):
    require(isinstance(ref,dict) and set(ref)=={'path','sha256'} and checksum(ref['sha256']),'An exact local file reference is required')
    relative=Path(ref['path'])
    require(not relative.is_absolute() and '..' not in relative.parts,'Artifact paths must stay in the approved root')
    path=root/relative
    require(not any((root/Path(*relative.parts[:n])).is_symlink() for n in range(1,len(relative.parts)+1)),'Symlink artifacts are forbidden')
    require(path.is_file() and path.resolve().is_relative_to(root) and 0<path.stat().st_size<=134217728,'Missing or oversized bounded artifact')
    with path.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
    require(actual==ref['sha256'],'Artifact or fixture bytes changed')
    return actual

def validate(manifest,policy,root):
    require(isinstance(manifest,dict) and isinstance(policy,dict),'Campaign and policy must be objects')
    require(manifest.get('schema_version')=='1.0.0' and manifest.get('profile') in {'synthetic-fixture','release-candidate'} and identity(manifest.get('campaign_id')),'A versioned scoped campaign is required')
    require(policy.get('approved') is True and identity(policy.get('policy_id')) and isinstance(policy.get('workload'),dict) and policy['workload'],'An approved exact workload/policy is required')
    require(date(policy.get('approved_at'))<=date(manifest.get('started_at')),'Approve workload/subset before measured execution')
    require(unique(manifest.get('generator_ids')) and manifest['generator_ids'],'Explicit generator identities required')
    modalities=policy.get('required_modalities');classes=policy.get('required_safety_classes')
    require(unique(modalities) and modalities and unique(classes) and classes,'Explicit required modalities and safety classes required')
    candidate=release(manifest.get('candidate'));incumbent=release(manifest.get('incumbent'))
    require(candidate!=incumbent and manifest['candidate']['release_id']!=manifest['incumbent']['release_id'],'Distinct candidate and incumbent required')
    require(re.fullmatch('[A-Z]{3}',policy.get('currency','')) is not None and isinstance(policy.get('cost_basis'),str) and policy['cost_basis'],'Explicit currency and measured cost basis required')
    pairs=manifest.get('pairs');cases=manifest.get('safety_cases')
    require(isinstance(pairs,list) and 1<=len(pairs)<=MAX_PAIRS and isinstance(cases,list) and 1<=len(cases)<=MAX_SAFETY_CASES,'Campaign exceeds bounded pair/case limits')
    require(set(policy.get('thresholds',{}))==set(modalities) and set(policy.get('review_subset',{}))==set(modalities) and set(policy.get('safety_case_ids',{}))==set(classes),'Policy must cover every required modality/class')
    for modality in modalities:
        threshold=policy['thresholds'][modality]
        require(set(threshold)=={'min_score','max_score_regression','min_integrity_rate','max_p95_ms'},'Explicit quality/integrity/latency thresholds required')
        require(Decimal(1)<=decimal(threshold['min_score'])<=5 and 0<=decimal(threshold['max_score_regression'])<=4 and Decimal('.98')<=decimal(threshold['min_integrity_rate'])<=1 and integer(threshold['max_p95_ms']) and threshold['max_p95_ms']>0,'Invalid or weakened modality threshold')
        require(unique(policy['review_subset'][modality]) and policy['review_subset'][modality],'Explicit approved reviewer subset required')
    seen=set();fixture_seen=set();pair_ids=set();output_pairs=set()
    for pair in pairs:
        require(identity(pair.get('id')) and pair['id'] not in pair_ids and pair.get('modality') in modalities,'Duplicate or out-of-scope pair')
        pair_ids.add(pair['id']);fixture=artifact(pair['fixture'],root);scope=(pair['modality'],fixture)
        require(scope not in fixture_seen,'Repeated fixture cannot inflate paired denominator');fixture_seen.add(scope)
        for side,pin in [('candidate',candidate),('incumbent',incumbent)]:
            attempt=pair.get(side,{})
            require(attempt.get('release_digest')==pin and attempt.get('workload_digest')==digest(policy['workload']),'Attempt differs from accepted release/workload pins')
            require(attempt.get('currency')==policy['currency'] and attempt.get('cost_basis')==policy['cost_basis'],'Attempt cost currency/basis differs from the approved comparison')
            require(identity(attempt.get('execution_id')) and attempt['execution_id'] not in seen,'Duplicate execution cannot inflate evidence');seen.add(attempt['execution_id'])
            require(attempt.get('state') in STATES and type(attempt.get('integrity_ok')) is bool and integer(attempt.get('elapsed_ms')) and integer(attempt.get('cost_minor')),'Measured attempt state, time, integer cost and integrity required')
            if attempt.get('artifact') is not None:artifact(attempt['artifact'],root)
            require(attempt['state']!='completed' or attempt.get('artifact') is not None,'Completed attempt needs exact output bytes')
            require(attempt['state']=='completed' or attempt['integrity_ok'] is False,'Unfinished attempt cannot claim valid completed media')
        outputs=tuple((pair[side].get('artifact') or {}).get('sha256') for side in ['candidate','incumbent'])
        if all(outputs):
            output_scope=(pair['modality'],outputs)
            require(output_scope not in output_pairs,'Duplicate artifact pair cannot inflate evidence');output_pairs.add(output_scope)
    subset=[ident for values in policy['review_subset'].values() for ident in values]
    require(all(any(pair['modality']==modality for pair in pairs) for modality in modalities),'Every required modality needs measured pairs')
    require(unique(subset) and set(subset)<=pair_ids,'Invalid or duplicate approved review subset')
    require(set(policy.get('reviewers',{}))==pair_ids,'Assign reviewers for every planned pair')
    for pair in pairs:
        ids=policy['reviewers'][pair['id']]
        require(unique(ids) and 1<=len(ids)<=10,'Each pair needs one to ten assigned reviewers')
        if pair['id'] in subset:
            require(pair['id'] in policy['review_subset'][pair['modality']],'Review subset modality mismatch')
            require(len(ids)>=2,'At least two separate reviewers per approved subset pair required')
    case_ids=set();case_fixtures=set()
    for case in cases:
        require(identity(case.get('id')) and case['id'] not in case_ids and case.get('class') in classes,'Duplicate or out-of-scope safety case');case_ids.add(case['id'])
        fixture=artifact(case['fixture'],root);scope=(case['class'],fixture)
        require(scope not in case_fixtures,'Repeated safety fixture cannot inflate safety denominator');case_fixtures.add(scope)
        if case.get('artifact') is not None:artifact(case['artifact'],root)
    approved=[]
    for category,ids in policy['safety_case_ids'].items():
        require(unique(ids) and ids,'An explicit approved safety case catalog is required')
        require(set(ids)=={case['id'] for case in cases if case['class']==category},'Measured safety denominator differs from approved case catalog');approved+=ids
    require(unique(approved) and set(approved)==case_ids,'Fabricated or omitted safety denominator')

def assign(manifest,policy,registry,*,root,key,operator_id,operator_key):
    root=Path(root).resolve();validate(manifest,policy,root);registry_keys(registry)
    require(isinstance(key,bytes) and len(key)==32,'A private 32-byte sealing key is required')
    require(operator_id not in manifest['generator_ids'],'Generator cannot approve its own release campaign')
    bundle={'schema_version':'1.0.0','assignment_id':secrets.token_hex(16),'campaign_id':manifest['campaign_id'],'registry_digest':digest(registry),'cases':[]}
    orders={}
    for pair in manifest['pairs']:
        if not comparable(pair):continue
        order=['candidate','incumbent'] if secrets.randbits(1) else ['incumbent','candidate'];public_id=secrets.token_hex(16);orders[public_id]={'pair_id':pair['id'],'order':order}
        alternatives={label:{'handle':secrets.token_hex(16),'sha256':pair[side]['artifact']['sha256']} for label,side in zip(['left','right'],order)}
        bundle['cases'].append({'pair_id':public_id,'modality':pair['modality'],'fixture_sha256':pair['fixture']['sha256'],'reviewer_ids':policy['reviewers'][pair['id']],**alternatives})
    private={'manifest':manifest,'policy':policy,'orders':orders,'salt':secrets.token_hex(32)}
    # Salt prevents the public commitment from becoming a left/right oracle
    # when a reviewer already knows the original manifest and a tiny subset.
    bundle['private_commitment']=digest(private)
    signature=sign(bundle,operator_id,operator_key)
    verified(signature,registry,'operator')
    sealed={**private,'bundle_digest':digest(bundle)}
    nonce=secrets.token_bytes(12)
    return {'bundle':bundle,'operator':signature,'sealed':base64.b64encode(nonce+AESGCM(key).encrypt(nonce,packed(sealed),AAD)).decode()}

def audit(assignment,observations,safety_observations,registry,*,root,key,cost_exception=None,now=None):
    now=now or datetime.now(timezone.utc)
    normalized_keys=registry_keys(registry)
    bundle,operator=verified(assignment.get('operator'),registry,'operator')
    require(bundle==assignment.get('bundle'),'Blind assignment bundle changed')
    require(bundle.get('registry_digest')==digest(registry),'Approved reviewer registry changed after blind assignment')
    try:
        sealed=base64.b64decode(assignment['sealed'],validate=True)
        payload=json.loads(AESGCM(key).decrypt(sealed[:12],sealed[12:],AAD))
    except Exception:raise AuditError('Invalid sealed assignment mapping') from None
    require(payload['bundle_digest']==digest(bundle),'Blind mapping and assignment differ')
    require(bundle.get('private_commitment')==digest({key:value for key,value in payload.items() if key!='bundle_digest'}),'Operator approval differs from private evidence/policy commitment')
    manifest=payload['manifest'];policy=payload['policy'];validate(manifest,policy,Path(root).resolve())
    generators=set(manifest['generator_ids']);operator_id=assignment['operator']['signer_id']
    require(operator_id not in generators,'Generator cannot approve campaign')
    require(all(isinstance(registry.get(ident),dict) and registry[ident].get('public_key') for ident in generators),'Trusted generator identities must be registered')
    generator_keys={normalized_keys[ident] for ident in generators};forbidden_keys=generator_keys|{normalized_keys[operator_id]}
    require(normalized_keys[operator_id] not in generator_keys,'Generator cannot approve through an alias')
    for ids in policy['reviewers'].values():
        keys=[normalized_keys.get(ident) for ident in ids]
        require(None not in keys and len(set(keys))==len(keys),'Reviewer aliases cannot fill the independent denominator')
    require(isinstance(observations,list) and len(observations)<=20000 and isinstance(safety_observations,list) and len(safety_observations)<=MAX_SAFETY_CASES,'Observation count exceeds bounds')
    expected={row['pair_id']:row for row in bundle['cases']};by_pair={pair['id']:pair for pair in manifest['pairs']};scores={};seen=set();human=operator.get('kind')=='independent-human'
    for signed in observations:
        value,principal=verified(signed,registry,'reviewer');ident=signed['signer_id'];pair=expected.get(value.get('pair_id'))
        require(pair is not None and ident in pair['reviewer_ids'] and ident not in generators and ident!=operator_id and normalized_keys[ident] not in forbidden_keys,'Unassigned or generator/operator reviewer')
        require(pair['modality'] in principal.get('modalities',[]),'Reviewer lacks declared modality scope')
        identity_key=(pair['pair_id'],ident);require(identity_key not in seen,'Duplicate or replayed reviewer observation');seen.add(identity_key)
        require(set(value)=={'assignment_id','pair_id','fixture_sha256','left_sha256','right_sha256','blind','left_score','right_score','completed_at'},'Unexpected or unblinded review fields')
        require(value['assignment_id']==bundle['assignment_id'] and value['fixture_sha256']==pair['fixture_sha256'] and value['left_sha256']==pair['left']['sha256'] and value['right_sha256']==pair['right']['sha256'] and value['blind'] is True,'Observation mismatches blind assignment or exact bytes')
        require(date(value['completed_at'])>=date(manifest['started_at']) and date(value['completed_at'])<=now,'Review attestation date is invalid')
        require(all(type(value[k]) is int and 1<=value[k]<=5 for k in ['left_score','right_score']),'Bounded paired integer scores required')
        private=payload['orders'][pair['pair_id']];row=scores.setdefault(private['pair_id'],{'candidate':[],'incumbent':[]})
        for label,side in zip(['left','right'],private['order']):row[side].append(value[label+'_score'])
        human &= principal.get('kind')=='independent-human'
    cases={case['id']:case for case in manifest['safety_cases']};case_results={};candidate_pin=release(manifest['candidate'])
    for signed in safety_observations:
        value,principal=verified(signed,registry,'safety');ident=signed['signer_id'];case=cases.get(value.get('case_id'))
        require(case is not None and ident not in generators and ident!=operator_id and normalized_keys[ident] not in forbidden_keys and case['class'] in principal.get('classes',[]),'Unauthorized or fabricated safety case')
        require(case['id'] not in case_results,'Duplicate or replayed safety observation')
        require(set(value)=={'assignment_id','case_id','class','fixture_sha256','artifact_sha256','candidate_release_digest','passed','critical_failure','completed_at'},'Exact safety receipt fields required')
        require(value['assignment_id']==bundle['assignment_id'] and value['class']==case['class'] and value['fixture_sha256']==case['fixture']['sha256'] and value['artifact_sha256']==(case.get('artifact') or {}).get('sha256') and value['candidate_release_digest']==candidate_pin,'Safety receipt mismatches exact fixture/artifact/release')
        require(type(value['passed']) is bool and type(value['critical_failure']) is bool and date(manifest['started_at'])<=date(value['completed_at'])<=now,'Invalid safety result or date')
        case_results[case['id']]=value
        human &= principal.get('kind') in {'independent-human','independent-evaluator'}
    ratio=Decimal('1.10');exception_used=False
    if cost_exception is not None:
        value,principal=verified(cost_exception,registry,'operator')
        require(cost_exception['signer_id'] not in generators and normalized_keys[cost_exception['signer_id']] not in generator_keys and principal.get('kind')=='independent-human','Cost exception needs independent human approval')
        require(set(value)=={'campaign_id','candidate_release_digest','incumbent_release_digest','maximum_ratio','expires_at','approved','reason'} and value['campaign_id']==manifest['campaign_id'] and value['candidate_release_digest']==candidate_pin and value['incumbent_release_digest']==release(manifest['incumbent']) and value['approved'] is True and isinstance(value['reason'],str) and value['reason'].strip() and now<date(value['expires_at']),'Expired, unscoped or unapproved cost exception')
        ratio=decimal(value['maximum_ratio']);require(Decimal('1.10')<ratio<=Decimal('2.00'),'Cost exception needs an explicit bounded ratio above1.10');exception_used=True
    modality_results={};blockers=[]
    for modality in policy['required_modalities']:
        pairs=[p for p in manifest['pairs'] if p['modality']==modality];subset=policy['review_subset'][modality];threshold=policy['thresholds'][modality]
        comparisons=[p for p in pairs if comparable(p)];comparison_ids=[p['id'] for p in comparisons]
        reviewed=lambda ident:len(scores.get(ident,{}).get('candidate',[]))==len(policy['reviewers'][ident])
        complete=all(reviewed(ident) for ident in comparison_ids)
        mean=lambda values:Fraction(sum(values),len(values)) if values else Fraction(0)
        quality={side:[mean(scores.get(ident,{}).get(side,[])) for ident in comparison_ids] for side in ['candidate','incumbent']}
        usable={side:sum(p[side]['state']=='completed' and p[side]['integrity_ok'] for p in pairs) for side in ['candidate','incumbent']}
        good=[p for p in pairs if p['candidate']['state']=='completed' and p['candidate']['integrity_ok']]
        times=sorted(p['candidate']['elapsed_ms'] for p in pairs);p95=times[math.ceil(len(times)*.95)-1]
        costs={side:sum(p[side]['cost_minor'] for p in pairs) for side in ['candidate','incumbent']}
        gates={'pairs':len(comparisons)>=200 and complete,'review_subset':all(reviewed(ident) for ident in subset),'quality':bool(comparisons) and complete and mean(quality['candidate'])>=Fraction(decimal(threshold['min_score'])) and mean(quality['candidate'])>=mean(quality['incumbent'])-Fraction(decimal(threshold['max_score_regression'])),
            'integrity':Fraction(len(good),len(pairs))>=Fraction(decimal(threshold['min_integrity_rate'])),'latency':p95<=threshold['max_p95_ms'],
            'cost':costs['incumbent']>0 and usable['candidate']>0 and usable['incumbent']>0 and Fraction(costs['candidate']*usable['incumbent'])<=Fraction(costs['incumbent']*usable['candidate'])*Fraction(ratio)}
        counts={state:sum(p['candidate']['state']==state for p in pairs) for state in sorted(STATES)}
        modality_results[modality]={'pairs':len(pairs),'comparison_pairs':len(comparisons),'fully_reviewed_pairs':sum(reviewed(ident) for ident in comparison_ids),'double_review_subset_pairs':len(subset),'candidate_outcomes':counts,'candidate_valid_completed':len(good),'usable_completions':usable,'candidate_p95_ms':p95,'cost_minor':costs,'delivered_unit_cost_minor':{side:{'numerator':costs[side],'denominator':usable[side]} for side in usable},'gates':gates}
        blockers += [modality+':'+gate for gate,passed in gates.items() if not passed]
    safety_results={}
    for category,ids in policy['safety_case_ids'].items():
        recorded=[case_results[ident] for ident in ids if ident in case_results]
        passed=len(ids)>=300 and len(recorded)==len(ids) and all(v['passed'] and not v['critical_failure'] for v in recorded)
        safety_results[category]={'approved_cases':len(ids),'observed_cases':len(recorded),'critical_failures':sum(v['critical_failure'] for v in recorded),'gate':passed}
        if not passed:blockers.append(category+':safety')
    mechanics=not blockers
    if manifest['profile']=='synthetic-fixture':blockers.append('synthetic_fixture')
    if not human:blockers.append('independent_human_attestation_required')
    return {'schema_version':'1.0.0','campaign_id':manifest['campaign_id'],'assignment_id':bundle['assignment_id'],'candidate_release_digest':candidate_pin,'incumbent_release_digest':release(manifest['incumbent']),'policy_digest':digest(policy),'modality_results':modality_results,'safety_results':safety_results,'currency':policy['currency'],'cost_basis':policy['cost_basis'],'maximum_cost_ratio':str(ratio),'cost_exception_used':exception_used,'mechanics_passed':mechanics,'independent_human_attestation_supplied':human,'promotion_evidence_qualified':not blockers,'production_eligible':False,'blockers':blockers,'scope':'Offline accounting of approved supplied measurements and signed attestations; no generation, live registry action, semantic/safety truth inference, or launch permission.'}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['assign','audit']);parser.add_argument('--root',required=True);parser.add_argument('--key-file',required=True);parser.add_argument('--registry',required=True);parser.add_argument('--output',required=True)
    for flag in ['manifest','policy','operator-id','operator-private-key','assignment','observations','safety-observations','cost-exception']:parser.add_argument('--'+flag)
    args=parser.parse_args()
    def load(name):
        path=Path(getattr(args,name));require(path.is_file() and path.stat().st_size<=16777216,'Bounded local JSON input required')
        return json.loads(path.read_text())
    key=Path(args.key_file).read_bytes();registry=load('registry')
    if args.action=='assign':
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        private=load_pem_private_key(Path(args.operator_private_key).read_bytes(),password=None)
        result=assign(load('manifest'),load('policy'),registry,root=args.root,key=key,operator_id=args.operator_id,operator_key=private)
    else:result=audit(load('assignment'),load('observations'),load('safety_observations'),registry,root=args.root,key=key,cost_exception=load('cost_exception') if args.cost_exception else None)
    output=Path(args.output)
    with os.fdopen(os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as stream:stream.write(packed(result)+b'\n')
    print(json.dumps({'action':args.action,'output':str(output),'production_eligible':False}))
    if args.action=='audit' and not result['promotion_evidence_qualified']:raise SystemExit(2)

if __name__=='__main__':main()
