"""Isolated real-pretrained train/resume/rights/hash regression experiment."""
import json,shutil
from pathlib import Path
from .pipeline import TrainingError,file_digest,write_json
from .pretrained import train,MODEL,REVISION,BASE_DIGEST

def run(dataset,snapshot,output):
    output=Path(output);output.mkdir(parents=True,exist_ok=True);checks=[]
    full=train(dataset,snapshot,output/'full',steps=8)
    first=train(dataset,snapshot,output/'split',steps=4)
    resumed=train(dataset,snapshot,output/'resumed',steps=4,resume=output/'split/checkpoint.json')
    assert full['adapter_sha256']==resumed['adapter_sha256']
    assert full['after']==resumed['after'] and resumed['total_steps']==8
    checks.append('Exact 8-step uninterrupted versus 4+4 resumed adapter hash and evaluation')
    for name,update in [('rights',{'rights_approved':False}),('consent',{'consent_required':True,'consent_granted':False}),('private',{'workspace_namespace':'private-production'}),('leakage',{'evaluation':json.loads(Path(dataset).read_text())['train']})]:
        value={**json.loads(Path(dataset).read_text()),**update};path=output/(name+'.json');write_json(path,value)
        try:train(path,snapshot,output/name,steps=1)
        except TrainingError:checks.append(name+' denied before model loading')
        else:raise AssertionError(name+'mustfail')
    corrupt=output/'corrupt';corrupt.mkdir(exist_ok=True)
    shutil.copyfile(output/'split/checkpoint.json',corrupt/'checkpoint.json')
    shutil.copyfile(output/'split/checkpoint.safetensors',corrupt/'checkpoint.safetensors')
    with (corrupt/'checkpoint.safetensors').open('r+b') as file:file.seek(128);file.write(b'corrupt')
    try:train(dataset,snapshot,output/'corrupt-resume',steps=1,resume=corrupt/'checkpoint.json')
    except TrainingError as error:
        assert error.code=='CORRUPT_ARTIFACT';checks.append('Corrupted checkpoint denied')
    else:raise AssertionError('Corruptcheckpointmustfail')
    cancelled=train(dataset,snapshot,output/'cancelled',steps=8,cancelled=lambda:True)
    assert cancelled['state']=='cancelled' and cancelled['steps']==0;checks.append('Cancellation before step zero')
    evidence={'schema_version':'1.0.0','model_id':MODEL,'upstream_revision':REVISION,'base_checkpoint_digest':BASE_DIGEST,'profile':'cpu-pretrained-lora','checks':checks,'checks_passed':len(checks),'full':full,'resumed':resumed,'network':'none','gpu_visible':False,'production_data_mounts':False,'model_mount':'read-only','quality_qualified':False}
    write_json(output/'verification.json',evidence);return evidence
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--dataset',required=True);parser.add_argument('--snapshot',required=True);parser.add_argument('--output',required=True);args=parser.parse_args()
    print(json.dumps(run(args.dataset,args.snapshot,args.output),indent=2))
