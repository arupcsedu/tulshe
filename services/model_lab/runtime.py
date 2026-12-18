"""Explicit private operator configuration; readiness never starts a model."""
import hashlib
import json
import os
from pathlib import Path

from ml.ltx_lab import bridge, dataset, spec

ROOT=Path(__file__).resolve().parents[2]

def private_json(path):
 path=Path(path)
 if (not path.is_absolute()or path.is_symlink()or not path.is_file()
     or path.stat().st_uid!=os.getuid()or path.stat().st_mode&0o077
     or not 0<path.stat().st_size<=65536):raise ValueError('MODEL_LAB_PRIVATE_CONFIG')
 value=json.loads(path.read_bytes())
 if type(value)is not dict:raise ValueError('MODEL_LAB_CONFIG_SCHEMA')
 return value

def evaluation_digest():
 files=['services/api/model_lab.py','services/api/model_lab_metrics.py','services/api/jobs.py',
        'services/api/worker.py','services/api/capacity.py','services/api/chat_access.py',
        'ml/ltx_lab/dataset.py','ml/ltx_lab/engine.py','infra/gpu/ltx_lab.py','infra/gpu/two_a100.py']
 files.extend(str(path.relative_to(ROOT))for path in sorted((ROOT/'services/model_lab').glob('*.py'))if not path.name.startswith('test_'))
 return spec.digest({name:spec.file_sha(ROOT/name)for name in files})

def readiness():
 disabled={'enabled':False,'reason':'The reviewed noncommercial model-lab runtime is not configured.','pins':{},'modes':{}}
 if os.environ.get('TULSHE_MODEL_LAB_ENABLED')!='1':return disabled
 try:
  config=private_json(os.environ['TULSHE_MODEL_LAB_CONFIG'])
  if set(config)!={'schema_version','runtime_image_digest','executor_digest','evaluation_digest','license_attestation','rights_attestation'}or config['schema_version']!='ltx-model-lab-config-v1':raise ValueError('MODEL_LAB_CONFIG_SCHEMA')
  license_record=private_json(config['license_attestation']);rights=private_json(config['rights_attestation'])
  if (license_record.get('purpose')!='noncommercial_research'or license_record.get('user_attested')is not True
      or license_record.get('base_revision')!=spec.base.UPSTREAM_REVISION
      or license_record.get('commercial_release_approved')is not False):raise ValueError('MODEL_LAB_PURPOSE')
  manifest=dataset.dataset_manifest()
  if (rights.get('dataset_digest')!=manifest['digest']or rights.get('original_synthetic')is not True
      or rights.get('contains_personal_data')is not False):raise ValueError('MODEL_LAB_DATA_RIGHTS')
  native=bridge.readiness()
  if (not native['available']or any(config[k]!=native[k]for k in ('runtime_image_digest','executor_digest'))
      or config['evaluation_digest']!=evaluation_digest()):raise ValueError('MODEL_LAB_RUNTIME_CHANGED')
  pins={key:config[key]for key in ('runtime_image_digest','executor_digest','evaluation_digest')}
  pins.update(dataset_digest=manifest['digest'],license_attestation_digest=spec.digest(license_record),rights_attestation_digest=spec.digest(rights))
  return {'enabled':True,'reason':None,'pins':pins,'modes':{'lora':True,'reference_lora':True},'purpose':'noncommercial_research','native_verified':False,'generation_calls':0,'model_starts':0}
 except (OSError,ValueError,KeyError,TypeError):return {**disabled,'reason':'The reviewed runtime, original dataset or noncommercial attestation is unavailable or changed.'}
