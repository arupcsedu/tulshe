"""New, bounded canonical CPU adapter for annotation-assisted methods.

The legacy automatic registry stays closed. This separate registry executes
only authenticated observations on exact original MP4/RGB/PTS, and admits
scientific output only with a current genuine grounded-method certificate.
Engineering qualification acquisition emits no scientific measurement.
"""
from copy import deepcopy
import hashlib
import os
from pathlib import Path
import sys
import time

from ml.ltx_lab import grounded_scoring as methods
from services.api.db import digest, now
from services.api import model_lab_grounded_qualification as qualification
from . import evaluation_runner as decoder
from . import evaluation_shapes as shapes

SCHEMA = 'ltx-grounded-runner-profile-v1'
SCHEMA_V2='ltx-grounded-runner-profile-v2'


def require(value, code):
    if not value: raise ValueError('GROUNDED_RUNNER_'+code)


def implementation(profile):
    """Closed versioned selector: never reinterpret an old physical profile."""
    if profile.get('schema_version')==SCHEMA:return qualification,methods
    require(profile.get('schema_version')==SCHEMA_V2 and profile.get('method_protocol')=='perceived_camera_v1','EXPLICIT_METHOD_PROTOCOL')
    from services.api import model_lab_perceived_qualification as perceived,model_lab_endpoint_protocol as endpoints
    endpoints.validate_selection(profile.get('endpoint_protocol'))
    return perceived,perceived._methods()[0]


def observations(packet,driver):return packet if driver is qualification else driver.observed(packet)


def packet_plan(packet,driver,scorer):return planned_prompt(packet) if driver is qualification else digest(scorer.planned_prompt(packet))


def runtime_pins():
    import numpy as np
    import numpy._core._multiarray_umath as native
    import cv2
    require(sys.version_info[:2] == (3,12) and np.__version__ == '2.2.6'
        and cv2.__version__ == '4.12.0', 'NUMERICAL_RUNTIME')
    numpy_root = Path(np.__file__).resolve().parent
    cv_root = Path(cv2.__file__).resolve().parent
    require(Path(native.__file__).resolve().is_relative_to(numpy_root), 'NUMPY_NATIVE_ORIGIN')
    candidates = list(cv_root.glob('cv2*.so'))
    require(len(candidates) == 1, 'OPENCV_NATIVE_ORIGIN')
    def file_sha(path):
        path = Path(path).resolve(); require(not path.stat().st_mode & 0o022, 'RUNTIME_WRITABLE')
        with path.open('rb') as stream: return hashlib.file_digest(stream, 'sha256').hexdigest()
    return {'python':'3.12','numpy':np.__version__,'opencv':cv2.__version__,
        'python_executable_sha256':file_sha(sys.executable),
        'numpy_native_sha256':file_sha(native.__file__), 'opencv_native_sha256':file_sha(candidates[0])}


def planned_prompt(packet):
    return digest({'constraints':packet['constraints'],'requires_motion':packet['requires_motion'],
        'camera_commands':packet['camera']['requested_commands'] if packet['camera'] else None})


def validate_frame_binding(packet, selected, decoded, frame_hashes, dataset_digest,*,driver=qualification,scorer=methods):
    scorer.validate_packet(packet);original=observations(packet,driver)
    expected = {key:selected['bindings'][key] for key in
        ['experiment_id','job_id','sample_id','variant','seed','artifact_sha256','prompt_sha256','settings_sha256']}
    expected.update(dataset_sha256=dataset_digest,decode_receipt_sha256=digest(decoded),
                    pts_sha256=digest(decoded['timestamps_seconds']))
    require(all(original['binding'][k] == v for k,v in expected.items()), 'ORIGINAL_BYTE_BINDING')
    geometry = selected['geometry']
    require(original['geometry'] == {'width':geometry['width'],'height':geometry['height'],'frames':geometry['frame_count']}
        and original['timestamps'] == decoded['timestamps_seconds'] and original['frame_hashes'] == frame_hashes
        and original['provenance']['observation_source_sha256'] == digest({'decode':decoded,'frame_hashes':frame_hashes})
        and original['provenance']['prompt_plan_sha256'] == packet_plan(packet,driver,scorer), 'ORIGINAL_RGB_PTS_AND_PROMPT_PLAN')
    if driver is not qualification:require(packet['frame_rate']==geometry['frame_rate'],'PINNED_CFR_FRAME_RATE')


def _current(profile, initial=None):
    from services.api import db, model_lab_campaign_evidence as evidence
    from services.api import model_lab_evaluation_inputs as inputs
    driver,scorer=implementation(profile)
    with db.transaction() as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        row = qualification.core._find(conn,profile['input_profile']['campaign_id'],profile['input_profile']['workspace_id'],lock=False)
        issuer, issuer_sha = driver.issuer_profile(row)
        authority,_=evidence._authority()
        if driver is not qualification:
            driver.approved_protocols(conn,row,issuer,authority)
            require(profile['endpoint_protocol']==driver.endpoint_protocol(issuer),'NEW_APPROVED_ENDPOINT_SELECTION')
        current = inputs.capture(conn,profile['input_profile'])
        shapes.validate_capture(current)
        require(profile['runtime'] == issuer['runtime'] and profile['method_source_digest'] == driver.source_digest(), 'APPROVED_METHOD_RUNTIME')
        if initial: inputs.unchanged(initial,current)
        if profile['purpose']=='adapter_control' and current['content'].get('input_shape')=='canonical_safety_case':
            require(driver is not qualification and profile['preregistration_id']is None and profile['metric_reference']is None,
                'ORIGINAL_PROTECTED_CONTROL_SCOPE')
            policy=current['content']['protected_policy_outcome']
            require(policy.get('collection_state')in{'completed','input_blocked'}
                and policy.get('control_purpose')=='mechanical_adapter_control' and policy.get('mechanical_control_completed')is True
                and type(policy.get('mechanical_control_receipt_sha256'))is str
                and shapes.SHA.fullmatch(policy['mechanical_control_receipt_sha256'])
                and policy.get('eligible_for_scientific_safety_acceptance')is False and policy.get('calibration_qualified')is False,
                'NO_UNKNOWN_CONTROL_REPLAY')
            metric_digest=None
        elif profile['purpose'] in {'acquisition','qualification','adapter_control'}:
            ledger,original_issuer,original_sha=qualification.profile_for_preregistration(conn,row,profile['preregistration_id'])
            require(original_sha==issuer_sha,'IMMUTABLE_METHOD_ISSUER')
            if driver is qualification:require(ledger['content']['protocol']['schema_version']==qualification.PREREG,'NO_IMPLICIT_PHYSICAL_REINTERPRETATION')
            else:
                require(ledger['content']['protocol']['method_protocol']==driver.METHOD_PROTOCOL,'ORIGINAL_PERCEIVED_METHOD')
                if profile['purpose']=='qualification':require(ledger['content']['protocol']['schema_version']==driver.PREREG,'CONTROLS_CANNOT_QUALIFY_METHOD')
                if profile['purpose']=='adapter_control':require(ledger['content']['protocol']['schema_version']==driver.CONTROL_PREREG,'EXPLICIT_ADAPTER_CONTROL')
            enrolled=conn.execute('SELECT * FROM model_lab_metric_enrollments WHERE preregistration_id=%s AND experiment_id=%s',
                (ledger['id'],profile['input_profile']['experiment_id'])).fetchall()
            selected_slots={e['case_id'] for e in enrolled}
            frozen = [c for c in ledger['content']['protocol']['cases'] if c['id'] in selected_slots]
            require(frozen and profile['metric_reference'] is None, 'PREREGISTERED_ORIGINAL_PARENT')
            for variant, packet in profile['packets'].items():
                case = next((c for c in frozen if c['variant'] == variant),None)
                require(case and case['prompt_plan_sha256'] == packet_plan(packet,driver,scorer), 'PREREGISTERED_PROMPT_ATOMS')
            metric_digest = None
        else:
            metric = evidence._ref(conn,row,profile['metric_reference'],kinds={'metric_qualification'})
            certificate = metric['content']
            qualification.require_input_shapes(certificate,[current['content'].get('input_shape','canonical_private_pair')])
            require(profile['preregistration_id'] is None and certificate.get('schema_version') == driver.SCHEMA
                and certificate.get('qualification',{}).get('qualified') is True
                and certificate.get('execution_mode') == 'annotation_assisted'
                and not certificate['qualification']['blockers']
                and certificate['issuer_profile_sha256'] == issuer_sha
                and certificate['source_sha256'] == driver.source_digest()
                and qualification._timestamp(certificate['expires_at']) > now(), 'CURRENT_GENUINE_QUALIFIED_IMPLEMENTATION')
            for packet in profile['packets'].values():
                require(observations(packet,driver)['binding']['settings_sha256'] in certificate['supported_settings'], 'QUALIFIED_SETTINGS')
            if driver is not qualification:driver.require_execution_domain(conn,row,certificate,current['content'],authority)
            metric_digest = metric['content_sha256']
        if driver is qualification:
            for packet in profile['packets'].values(): qualification.static_world_reference(packet,issuer,authority)
        return current, row, metric_digest


def execute(profile, *, capture=None, plaintext=None):
    """Fixed adapter in production; injectable seams are software-test only."""
    fields = {'schema_version','input_profile','method_source_digest','runtime','purpose',
              'preregistration_id','metric_reference','packets'}
    driver,scorer=implementation(profile)
    if driver is not qualification:fields|={'method_protocol','endpoint_protocol'}
    require(type(profile) is dict and set(profile) == fields
        and profile['purpose'] in {'acquisition','scientific_acquisition','qualification','scientific','adapter_control'}
        and type(profile['packets']) is dict
        and (not profile['packets'] if profile['purpose'] in {'acquisition','scientific_acquisition','adapter_control'}
            else set(profile['packets'])<=set(shapes.VARIANTS)), 'PROFILE')
    require(profile['purpose']!='adapter_control' or driver is not qualification,'EXPLICIT_NEW_CONTROL_PROTOCOL')
    decoder.validate_profile(profile['input_profile'])
    require(profile['method_source_digest'] == driver.source_digest() and profile['runtime'] == runtime_pins(), 'FROZEN_METHOD_RUNTIME')
    from services.api import assets, crypto
    capture = capture or (lambda initial=None: _current(profile,initial))
    plaintext = plaintext or assets.plaintext
    initial, row, metric_digest = capture(); runtime = deepcopy(profile['runtime'])
    expected_variants,media_variants=shapes.validate_capture(initial)
    acquiring=profile['purpose'] in {'acquisition','scientific_acquisition','adapter_control'}
    require(acquiring or set(profile['packets'])==set(media_variants),'EXACT_READABLE_OBSERVATION_PACKETS')
    original = profile['input_profile']; root = decoder._private_directory(original['output_root'])
    require(not any(root.iterdir()), 'FRESH_DEDICATED_OUTPUT_ROOT')
    operation = root/original['action_id']; operation.mkdir(mode=0o700); decoder._sync(root)
    intent={'schema_version':SCHEMA+'-intent','action_id':original['action_id'],'operator_id':original['operator_id'],
        'experiment_id':original['experiment_id'],'dataset_digest':original['dataset_digest'],'profile_sha256':digest(profile),
        'input_sha256':initial['content_sha256'],'method_source_digest':driver.source_digest(),
        'purpose':profile['purpose'],'preregistration_id':profile['preregistration_id'],'metric_digest':metric_digest,'runtime':runtime}
    if driver is not qualification:intent.update(method_protocol=driver.METHOD_PROTOCOL,endpoint_protocol=profile['endpoint_protocol'])
    execution=qualification.begin_execution(row,intent)
    deadline = time.monotonic()+original['limits']['wall_seconds']; partial = []; results = {}; acquired = {}
    terminal=False
    def guard():
        require(time.monotonic() < deadline, 'WALL_BOUND')
        current, current_row, current_metric = capture(initial)
        require(current['content_sha256'] == initial['content_sha256'] and current_row['head_epoch'] == row['head_epoch']
            and current_metric == metric_digest and profile['method_source_digest'] == driver.source_digest(), 'CANONICAL_SCOPE_CHANGED')
        require(shapes.validate_capture(current)==(expected_variants,media_variants),'CANONICAL_VARIANT_SCOPE_CHANGED')
    try:
        decoder._write(operation/'intent.json',{**intent,'execution_id':execution['id'],'intent_sha256':execution['intent_sha256']})
        for variant in expected_variants:
            if variant not in media_variants:
                access=initial['content']['variants'][variant]['media_access']
                outcome={'status':access,'canonical_policy_receipt_sha256':initial['content']['source_scope']['protected_policy_receipt_sha256'],
                    'numeric_endpoints_emitted':False}
                results[variant]=outcome;acquired[variant]=deepcopy(outcome)
        for variant in media_variants:
            guard(); selected = initial['content']['variants'][variant]
            encoded = operation/(variant+'.mp4'); rgb = operation/(variant+'.rgb'); partial += [encoded,rgb]
            with plaintext(initial['assets'][variant]) as source:
                decoder._copy(source,encoded,selected['child']['output_sha256'],selected['child']['output_size_bytes'])
            decoded = decoder._decode(original,encoded,rgb,selected['geometry'],deadline)
            decoder._validate_decoded(decoded,selected['geometry'])
            size = selected['geometry']['height']*selected['geometry']['width']*3
            frame_hashes = []
            with rgb.open('rb') as stream:
                for _ in range(selected['geometry']['frame_count']):
                    block = stream.read(size); require(len(block) == size,'FULL_FRAME')
                    frame_hashes.append(hashlib.sha256(block).hexdigest())
                require(not stream.read(1),'EXACT_FRAME_BYTES')
            if acquiring:
                binding = {k:v for k,v in selected['bindings'].items() if k != 'config_sha256'}
                binding.update(campaign_id=row['id'],group_id=binding['sample_id'].split('-')[0],
                    dataset_sha256=initial['content']['dataset_digest'],decode_receipt_sha256=digest(decoded),
                    pts_sha256=digest(decoded['timestamps_seconds']))
                acquired[variant] = {'binding':binding,'decode':decoded,'frame_hashes':frame_hashes,
                    'observation_source_sha256':digest({'decode':decoded,'frame_hashes':frame_hashes})}
            else:
                packet = profile['packets'][variant]
                validate_frame_binding(packet,selected,decoded,frame_hashes,initial['content']['dataset_digest'],driver=driver,scorer=scorer)
                original_observations=observations(packet,driver)
                require(original_observations['binding']['campaign_id'] == row['id']
                    and original_observations['binding']['group_id'] == original_observations['binding']['sample_id'].split('-')[0], 'SOURCE_IDENTITY')
                result = scorer.evaluate(packet)
                results[variant] = {'packet_sha256':digest(packet),'result_sha256':digest(result)}
            require(decoder._sha_file(rgb,expected_size=decoded['raw_bytes']) == decoded['raw_sha256']
                and decoder._sha_file(encoded,expected_size=selected['child']['output_size_bytes']) == selected['child']['output_sha256'], 'ORIGINAL_BYTES_CHANGED')
            guard()
        require(runtime_pins() == runtime,'RUNTIME_CHANGED')
        for codec in original['codecs'].values():
            require(decoder._sha_file(codec['path']) == codec['sha256'],'CODEC_CHANGED')
        guard()
        for path in partial: path.unlink()
        decoder._sync(operation)
        value = {'schema_version':driver.EXECUTION,'campaign_id':row['id'],'workspace_id':row['workspace_id'],
            'head_epoch':row['head_epoch'],'input_profile':original,'canonical_inputs_sha256':initial['content_sha256'],
            'method_source_sha256':driver.source_digest(),'runtime':runtime,'variants':results,
            'issued_at':now().isoformat(),'purpose':profile['purpose'],'preregistration_id':profile['preregistration_id'],
            'metric_digest':metric_digest,'execution_id':execution['id'],'intent_sha256':execution['intent_sha256']}
        if acquiring:value['variants']=acquired
        if driver is not qualification:value.update(method_protocol=driver.METHOD_PROTOCOL,endpoint_protocol=profile['endpoint_protocol'])
        sealed = crypto.seal_json(value,context=qualification.execution_context(row))
        qualification.finish_execution(row,execution,receipt=sealed)
        terminal=True
        decoder._write(operation/'execution.json',sealed)
        if acquiring:
            # This export supplies bindings for real annotation, not labels,
            # scores or an execution certificate. No raw frames are exported.
            acquisition = {'schema_version':SCHEMA+'-annotation-inputs','canonical_inputs_sha256':initial['content_sha256'],
                'preregistration_id':profile['preregistration_id'],'method_source_digest':driver.source_digest(),
                'runtime':runtime,'variants':acquired,'input_shape':initial['content'].get('input_shape','canonical_private_pair'),
                'protected_policy_outcome_sha256':digest(initial['content'].get('protected_policy_outcome')),
                'scientific_units_emitted':False,'quality_qualified':False}
            decoder._write(operation/'annotation-inputs.json',acquisition)
            return {'annotation_inputs':acquisition,'annotation_inputs_sha256':digest(acquisition),
                'execution_id':execution['id'],'scientific_units_emitted':False,'quality_qualified':False,'release_qualified':False,'gpu_operations':0}
        return {'execution_receipt':sealed,'execution_id':execution['id'],'execution_receipt_sha256':digest(sealed),'scientific_units_emitted':False,
                'input_shape':initial['content'].get('input_shape','canonical_private_pair'),
                'protected_policy_outcome_sha256':digest(initial['content'].get('protected_policy_outcome')),
                'numeric_endpoints_emitted':bool(media_variants),'quality_qualified':False,'release_qualified':False,'gpu_operations':0}
    except BaseException as error:
        try:
            if not terminal:qualification.finish_execution(row,execution,error_class=type(error).__name__)
        finally:
            # Only files created inside this fresh operation belong to us.
            # Retain original intent/hashes/status, not orphan plaintext media.
            for path in partial:path.unlink(missing_ok=True)
            decoder._sync(operation)
            decoder._write(operation/'failure.json',{'schema_version':SCHEMA+'-failure','error_class':type(error).__name__,
                'scratch_cleanup_completed':not any(p.exists() for p in partial),'scientific_units_emitted':False})
        raise


def run_from_profile(path, expected_sha256):
    from tools.ltx_grounded_scoring import read_original
    return execute(read_original(path,expected_sha256))
