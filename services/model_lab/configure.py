"""Create private noncommercial pilot configuration after staging the executor."""
import argparse
from datetime import datetime,timezone
import os
from pathlib import Path
from ml.ltx_lab import bridge,dataset,spec
from .runtime import evaluation_digest

def write(path,value):
 fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb')as stream:stream.write(spec.packed(value));stream.flush();os.fsync(stream.fileno())

def main():
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--noncommercial-attested',action='store_true',required=True)
 parser.add_argument('--original-synthetic-approved',action='store_true',required=True)
 parser.add_argument('--directory',type=Path,default=spec.ROOT/'.data/ltx-lab/operator')
 args=parser.parse_args();area=args.directory
 if not area.is_absolute()or area.exists()or area.is_symlink():raise ValueError('Choose a new absolute private configuration directory')
 staged=bridge.stage();area.mkdir(mode=0o700,parents=True)
 license_path=area/'purpose.json';rights_path=area/'data-rights.json';path=area/'runtime.json'
 at=datetime.now(timezone.utc).isoformat()
 write(license_path,{'schema_version':'ltx-model-lab-purpose-v1','recorded_at':at,'purpose':'noncommercial_research','user_attested':True,'base_revision':spec.base.UPSTREAM_REVISION,'commercial_release_approved':False,'scope':'Private bounded research pilot only; user selected noncommercial purpose. No public or commercial derivative release approval is inferred.'})
 write(rights_path,{'schema_version':'ltx-model-lab-data-rights-v1','recorded_at':at,'dataset_digest':dataset.dataset_manifest()['digest'],'original_synthetic':True,'contains_personal_data':False,'external_assets':False,'origin':'Repository-owned procedural geometric characters and camera trajectories; user approved original synthetic clips.'})
 write(path,{'schema_version':'ltx-model-lab-config-v1','runtime_image_digest':staged['runtime_image_digest'],'executor_digest':staged['executor_digest'],'evaluation_digest':evaluation_digest(),'license_attestation':str(license_path),'rights_attestation':str(rights_path)})
 print(str(path))

if __name__=='__main__':main()
