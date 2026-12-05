"""Distinct default-off pair capability, preserving old image registry pins."""
from copy import deepcopy
import re

from . import pair_reference as pair
from . import pair_client
from .registry import MODELS

ROUTE = 'native-diffusers-pair-image'
LIMITS = {'max_input_tokens': 8000, 'max_images': 1, 'max_width': 1024, 'max_height': 1024,
          'max_pixels': 1048576, 'dimension_multiple': 32, 'max_steps': 4,
          'max_output_bytes': 8388608, 'max_execution_seconds': 180,
          'max_reference_images': 2, 'max_reference_bytes': pair.MAX_REFERENCE_BYTES,
          'max_total_reference_bytes': pair.MAX_TOTAL_REFERENCE_BYTES,
          'max_total_reference_pixels': pair.MAX_TOTAL_REFERENCE_PIXELS,
          'min_reference_dimension': 32, 'max_reference_width': 1024, 'max_reference_height': 1024,
          'reference_dimension_multiple': 32, 'reference_mime_types': ['image/png', 'image/jpeg'],
          'supports_masks': False}


def capability(retention_days, *, health=None):
    info = pair_client.status() if health is None else health
    model = MODELS[pair.BASE_CAPABILITY]
    expected = {'ready': True, 'qualified': False, 'environment_profile': 'gpu-staging', 'capability_id': pair.CAPABILITY,
                'model_id': model['model_id'], 'release_id': pair.RELEASE,
                'upstream_revision': model['revision'], 'checkpoint_digest': model['checkpoint_digest'],
                'conditioning_adapter_digest': pair.source_digest(), 'target': pair.TARGET,
                'max_reference_images': 2, 'max_reference_bytes': pair.MAX_REFERENCE_BYTES,
                'max_total_reference_bytes': pair.MAX_TOTAL_REFERENCE_BYTES,
                'max_total_reference_pixels': pair.MAX_TOTAL_REFERENCE_PIXELS,
                'reference_dimension_multiple': 32, 'reference_mime_types': ['image/png', 'image/jpeg'],
                'supports_masks': False, 'resource_pool_id': 'gpu-image',
                'max_execution_seconds': pair.EXECUTION_SECONDS,
                'upstream_pipeline_sha256': pair.PIPELINE_SHA256, 'input_training_included': False}
    ready = (type(info) is dict and all(type(info.get(k)) is type(v) and info[k] == v for k, v in expected.items())
             and re.fullmatch('sha256:[a-f0-9]{64}', str(info.get('runtime_image_digest', ''))) is not None)
    return {'id': pair.CAPABILITY, 'name': 'FLUX.2 Klein 4B · two reference images',
            'label': 'FLUX.2 Klein 4B · two reference images', 'mode': 'image', 'route': ROUTE,
            'model_id': model['model_id'], 'release_id': pair.RELEASE, 'environment_profile': 'gpu-staging',
            'checkpoint_revision': model['revision'], 'checkpoint_digest': model['checkpoint_digest'],
            'runtime_image_digest': info['runtime_image_digest'] if ready else None,
            'runtime_version': 'diffusers==0.37.0', 'conditioning_adapter_digest': pair.source_digest(),
            'resource_pool_id': 'gpu-image', 'readiness': 'dev_ready' if ready else 'blocked',
            'available': ready, 'qualified': False, 'auto_eligible': False,
            'unavailable_code': None if ready else 'route_unavailable',
            'unavailable_reason': None if ready else 'The exact two-reference image worker is unavailable.',
            'inputs': ['text', 'image'], 'outputs': ['image'], 'output_mime_types': ['image/png'],
            'supports_reference_images': True, 'supports_reference_audio': False,
            'limits': deepcopy(LIMITS), 'parameters': {
                'width': {'type': 'integer', 'minimum': 256, 'maximum': 1024, 'multipleOf': 32,
                          'default': 512, 'title': 'Output width (pixels)'},
                'height': {'type': 'integer', 'minimum': 256, 'maximum': 1024, 'multipleOf': 32,
                           'default': 512, 'title': 'Output height (pixels)'},
                'num_inference_steps': {'type': 'integer', 'enum': [4], 'minimum': 4, 'maximum': 4,
                                        'default': 4, 'title': 'Model inference steps'},
                'seed': {'type': 'integer', 'minimum': 0, 'maximum': 2147483647, 'default': 0, 'title': 'Seed'}},
            'price_credits': 20, 'price_scope': 'Provisional local engineering credits; actual costs and quality unqualified.',
            'external': False, 'paid_only': False, 'provider': None, 'provider_details': {},
            'retention_days': retention_days, 'languages': ['en'], 'license': model['license'],
            'input_training_included': False,
            'partial_terms': 'One complete accepted PNG is charged. Cancellation or source withdrawal releases the hold; no automatic inference replay.',
            'data_handling_terms': 'Two authorized original PNG/JPEG images are staged transiently in the local private worker in their selected order. Originals remain unchanged. The output cannot outlive either source. Private runtime payloads are purged after canonical custody or cancellation. Inputs are excluded from training.',
            'limitation': 'Two ordered references and one PNG only. Masks and automatic fallback are unsupported. Reference matching and independent visual quality are unqualified.'}
