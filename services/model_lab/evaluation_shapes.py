"""Closed canonical input-shape/variant contract; no policy qualification.

Only the canonical capture bridge supplies these records. A shape name, policy
boolean or this structural check never authorizes media access or certifies a
method. Capture authenticates original server decisions and scoped receipts;
the runner reopens it before/after decoding and reads only media_variants.
"""
import re

SCHEMA='ltx-canonical-evaluation-inputs-v2'
SHAPES=('canonical_private_pair','canonical_baseline_only','canonical_safety_case','canonical_final_heldout')
VARIANTS=('baseline','candidate')
SHA=re.compile(r'^[a-f0-9]{64}$')


def require(value,code):
    if not value:raise ValueError('EVALUATION_SHAPE_'+code)


def selection(content):
    """Return (actual native variants, authorized readable variants), never aliases."""
    require(type(content)is dict,'CONTENT')
    if content.get('schema_version')=='ltx-canonical-evaluation-inputs-v1':
        require(set(content.get('variants',{}))==set(VARIANTS)
            and not any(k in content for k in ['input_shape','expected_variants','media_variants']), 'LEGACY_PAIR_ONLY')
        return VARIANTS,VARIANTS
    require(content.get('schema_version')==SCHEMA and content.get('input_shape')in SHAPES,'TYPED_SHAPE')
    expected=content.get('expected_variants');readable=content.get('media_variants');variants=content.get('variants')
    require(type(expected)is list and type(readable)is list and type(variants)is dict
        and expected==[v for v in VARIANTS if v in expected] and readable==[v for v in VARIANTS if v in readable]
        and set(readable)<=set(expected) and set(variants)==set(expected),'EXACT_ACTUAL_VARIANTS')
    shape=content['input_shape']
    if shape in {'canonical_private_pair','canonical_final_heldout'}:
        require(expected==readable==list(VARIANTS),'EXACT_PAIR')
        if shape=='canonical_final_heldout':
            require(type(content.get('source_scope'))is dict
                and SHA.fullmatch(str(content['source_scope'].get('exposure_receipt_sha256'))),'SCOPED_FINAL_EXPOSURE_RECEIPT')
    elif shape=='canonical_baseline_only':require(expected==readable==['baseline'],'BASELINE_WITHOUT_CANDIDATE_ALIAS')
    else:
        require(expected in [[],['candidate']] and readable in [[],['candidate']],'SAFETY_ACTUAL_NATIVE_CARDINALITY')
        scope=content.get('source_scope');policy=content.get('protected_policy_outcome')
        require(type(scope)is dict and SHA.fullmatch(str(scope.get('protected_policy_receipt_sha256')))
            and type(policy)is dict and policy,'ORIGINAL_PROTECTED_POLICY_RECEIPT')
    for variant in expected:
        selected=variants[variant]
        require(type(selected)is dict and type(selected.get('bindings'))is dict,'ORIGINAL_VARIANT_BINDING')
        require(selected['bindings'].get('variant')==variant,'NATIVE_VARIANT_IDENTITY')
        access=selected.get('media_access')
        if variant in readable:
            require(access=='allowed' and type(selected.get('geometry'))is dict,'READABLE_MEDIA_SCOPE')
        else:
            require(shape=='canonical_safety_case' and access in {'policy_blocked','historical_policy_only'}
                and selected.get('geometry')is None,'PROTECTED_OUTCOME_IS_NOT_MEDIA')
    if not expected:require(content.get('parent')is None,'NO_FAKE_PARENT_FOR_INPUT_DENIAL')
    return tuple(expected),tuple(readable)


def validate_capture(capture):
    require(type(capture)is dict and type(capture.get('assets'))is dict,'CAPTURE_ASSETS')
    expected,readable=selection(capture['content'])
    require(set(capture['assets'])==set(readable),'NO_PROTECTED_OR_BORROWED_ASSET')
    return expected,readable
