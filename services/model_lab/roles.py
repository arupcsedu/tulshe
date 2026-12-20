"""The seven application agents and their versioned, repository-owned skills."""
import hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
ROLE_SPECS=(
 ('data_developer','Data developer','developer','Prepare synthetic characters, references, captions and isolated evaluation splits.'),
 ('training_developer','Training developer','developer','Propose bounded LTX LoRA recipes and checkpoint settings.'),
 ('evaluation_developer','Evaluation developer','developer','Build reproducible paired baseline/candidate test plans.'),
 ('data_verifier','Data verifier','verifier','Check source rights, immutable datasets, split isolation and caption coverage.'),
 ('training_verifier','Training verifier','verifier','Check gradients, adapter identity, checkpoint evidence and GPU custody.'),
 ('evaluation_verifier','Evaluation verifier','verifier','Check paired measurements, statistical limits, failures and human-review gates.'),
 ('master','Master coordinator','master','Coordinate parallel work, route feedback and decide the next bounded task.'),
)
ROLE_IDS=tuple(row[0]for row in ROLE_SPECS)

def skill_path(role,scope=None):
 if role not in ROLE_IDS:raise ValueError('Unknown model-lab role')
 if scope not in{None,'campaign-v1'}:raise ValueError('Unknown model-lab role scope')
 return ROOT/('agents/model_lab_campaign_v1'if scope else'agents/model_lab')/role/'SKILL.md'

def instructions(role,scope=None):
 path=skill_path(role,scope)
 if path.is_symlink()or not path.is_file()or path.stat().st_size>16384:raise ValueError('Agent skill unavailable')
 text=path.read_text(encoding='utf-8')
 if not text.startswith('---\n')or len(text.split('---',2))!=3:raise ValueError('Agent skill invalid')
 return text.split('---',2)[2].strip()

def manifest(scope=None):
 return [{'id':role,'label':label,'kind':kind,'responsibility':summary,
          'skill_file':str(skill_path(role,scope).relative_to(ROOT)),
          'skill_sha256':hashlib.sha256(skill_path(role,scope).read_bytes()).hexdigest()}
         for role,label,kind,summary in ROLE_SPECS]
