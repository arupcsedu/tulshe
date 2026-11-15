"""Bind native-speaker observations to exact fixtures, artifacts and model pins."""
import argparse,base64,hashlib,json,re
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

class AuditError(ValueError):pass

def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
def sha(value):return hashlib.sha256(value).hexdigest()
def read_manifest(path):
    value=json.loads(Path(path).read_text());fixtures=value.get('fixtures')
    if value.get('schema_version')!='1.0.0' or not isinstance(fixtures,list) or not 1<=len(fixtures)<=1000:raise AuditError('A bounded versioned fixture manifest is required')
    ids=set()
    for item in fixtures:
        if item.get('id') in ids or not re.fullmatch(r'[a-z0-9_-]{1,80}',item.get('id','')):raise AuditError('Fixture identities must be unique and stable')
        ids.add(item['id']);rights=item.get('rights',{})
        if item.get('locale') not in {'en-US','bn-BD'} or item.get('task') not in {'speech','song','performer'} or not isinstance(item.get('text'),str) or not 1<=len(item['text'])<=4096 or sha(item['text'].encode())!=item.get('text_sha256'):raise AuditError('Fixture text, digest, locale or task is invalid')
        if rights.get('license')!='CC0-1.0' or rights.get('purpose')!='evaluation' or rights.get('rights_approved') is not True or not rights.get('provenance') or rights.get('revoked') or rights.get('consent_required') is not False:raise AuditError('Only approved synthetic evaluation rights are accepted')
    return value

def ticket(manifest,fixture_id,artifact,pins):
    fixture=next((v for v in manifest['fixtures'] if v['id']==fixture_id),None)
    if fixture is None:raise AuditError('Unknown fixture')
    if fixture['locale'].split('-')[0] not in pins.get('languages',[]):raise AuditError('The model has no approved declared capability for this locale')
    for key in ('checkpoint_digest','tokenizer_digest','template_digest'):
        if not re.fullmatch('[0-9a-f]{64}',pins.get(key,'')):raise AuditError('Exact model component digests are required')
    if not pins.get('model_id') or not pins.get('release_id') or not re.fullmatch('sha256:[0-9a-f]{64}',pins.get('runtime_image_digest','')):raise AuditError('Exact model/release/runtime pins are required')
    artifact=Path(artifact)
    if not artifact.is_file() or not 1<=artifact.stat().st_size<=134217728:raise AuditError('A bounded local artifact is required')
    from services.api.assets import probe
    metadata=probe(artifact)  # Bounded full codec decode, not a header-only assertion.
    return {'schema_version':'1.0.0','fixture_id':fixture_id,'fixture_text_sha256':fixture['text_sha256'],'manifest_sha256':sha(packed(manifest)),'locale':fixture['locale'],'task':fixture['task'],'artifact_sha256':sha(artifact.read_bytes()),'artifact_size_bytes':artifact.stat().st_size,'model_pins':pins,'decode':metadata}

def audit(manifest,tickets,observations,registry,policy):
    if not isinstance(tickets,list) or not 1<=len(tickets)<=1000 or not isinstance(observations,list) or len(observations)>20000:raise AuditError('Bounded tickets and observations are required')
    if type(policy.get('minimum_reviewers_per_artifact')) is not int or not 2<=policy['minimum_reviewers_per_artifact']<=10 or type(policy.get('minimum_artifacts_per_locale')) is not int or not 1<=policy['minimum_artifacts_per_locale']<=1000:raise AuditError('An explicit independent sample/reviewer policy is required')
    thresholds=policy.get('minimum_mean_scores')
    if not isinstance(thresholds,dict) or set(thresholds)!={'intelligibility','pronunciation','lyric_order','naturalness'} or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not 1<=v<=5 for v in thresholds.values()):raise AuditError('Explicit score thresholds must cover all declared dimensions')
    fixtures={v['id']:v for v in manifest['fixtures']};by_digest={};scores={};seen=set();synthetic=False
    for item in tickets:
        fixture=fixtures.get(item.get('fixture_id'))
        if not fixture or item.get('manifest_sha256')!=sha(packed(manifest)) or item.get('fixture_text_sha256')!=fixture['text_sha256'] or item.get('locale')!=fixture['locale'] or not re.fullmatch('[0-9a-f]{64}',item.get('artifact_sha256','')):raise AuditError('Ticket does not match this immutable fixture manifest')
        digest=sha(packed(item))
        if digest in by_digest:raise AuditError('Duplicate review ticket')
        by_digest[digest]=item;scores[digest]=[]
    for signed in observations:
        value=signed.get('observation');reviewer=registry.get(signed.get('reviewer_id'))
        if not isinstance(value,dict) or not isinstance(reviewer,dict):raise AuditError('An independently configured reviewer is required')
        try:Ed25519PublicKey.from_public_bytes(base64.b64decode(reviewer['public_key'],validate=True)).verify(base64.b64decode(signed['signature'],validate=True),packed(value))
        except Exception:raise AuditError('Observation signature is invalid') from None
        target=value.get('ticket_sha256');item=by_digest.get(target)
        if item is None or value.get('artifact_sha256')!=item['artifact_sha256'] or value.get('locale')!=item['locale'] or value.get('native_speaker') is not True or value.get('text_approved') is not True or item['locale'] not in reviewer.get('native_locales',[]):raise AuditError('Observation does not bind a qualified native reviewer and exact artifact')
        identity=(target,signed['reviewer_id'])
        if identity in seen:raise AuditError('Duplicate reviewer observation')
        seen.add(identity);rating=value.get('scores')
        if not isinstance(rating,dict) or set(rating)!=set(thresholds) or any(type(v) is not int or not 1<=v<=5 for v in rating.values()):raise AuditError('Every dimension needs a one-to-five human rating')
        synthetic|=reviewer.get('kind')!='independent-human'
        scores[target].append(rating)
    locales={};complete=True
    for digest,item in by_digest.items():
        ratings=scores[digest];means={key:sum(r[key] for r in ratings)/len(ratings) if ratings else None for key in thresholds}
        passed=len(ratings)>=policy['minimum_reviewers_per_artifact'] and all(means[k] is not None and means[k]>=v for k,v in thresholds.items())
        complete&=passed
        bucket=locales.setdefault(item['locale'],{'artifacts':0,'passing_artifacts':0,'observations':0});bucket['artifacts']+=1;bucket['passing_artifacts']+=int(passed);bucket['observations']+=len(ratings)
    complete&=all(v['artifacts']>=policy['minimum_artifacts_per_locale'] for v in locales.values())
    required=policy.get('required_locales')
    if not isinstance(required,list) or not required or any(v not in {'en-US','bn-BD'} for v in required):raise AuditError('An explicit required locale set is required')
    complete&=all(locale in locales for locale in required)
    return {'schema_version':'1.0.0','manifest_sha256':sha(packed(manifest)),'policy':policy,'locales':locales,'signed_observations':len(observations),'synthetic_reviewer_present':synthetic,'quality_qualified':bool(complete and not synthetic and policy.get('approved') is True),'scope':'Signed human listening observations under the supplied policy; no automatic language, lipsync, safety or production-load qualification.'}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--manifest',required=True);parser.add_argument('--tickets',required=True);parser.add_argument('--observations',required=True);parser.add_argument('--reviewers',required=True);parser.add_argument('--policy',required=True);parser.add_argument('--output',required=True);args=parser.parse_args()
    result=audit(read_manifest(args.manifest),*[json.loads(Path(getattr(args,key)).read_text()) for key in ('tickets','observations','reviewers','policy')]);Path(args.output).write_bytes(packed(result)+b'\n');print(json.dumps(result,indent=2))
