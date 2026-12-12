"""Private durable LTX HTTP service; no public credentials or model egress."""
import argparse,fcntl,json,os,shutil,stat
from pathlib import Path
from . import conditioned_ltx_profile as spec
from .conditioned import ConditionedProfile
from .conditioned_ltx_runtime import NativeLTXGenerator
from .conditioned_server import create_app
from .validation import MediaError

def prune_abandoned_payloads(store):
    if store.cancels:raise MediaError('STORE_ACTIVE','Cannot prune an active LTX attempt')
    rootfd=os.open(store.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        actual=os.fstat(store.owner.fileno());expected=os.stat('.owner.lock',dir_fd=rootfd,follow_symlinks=False)
        if not stat.S_ISREG(actual.st_mode)or(actual.st_dev,actual.st_ino)!=(expected.st_dev,expected.st_ino):raise MediaError('STORE_OWNED','Exact durable LTX store ownership is required')
        fcntl.flock(store.owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not shutil.rmtree.avoids_symlink_attacks:raise MediaError('RUNTIME_MISMATCH','Descriptor-safe payload cleanup is required')
        removed=0
        with os.scandir(rootfd)as entries:
            for entry in entries:
                if entry.name.startswith('conditioned-')and entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.name,dir_fd=rootfd);removed+=1
        return removed
    finally:os.close(rootfd)

def startup_app(generator,root,token):
    app=create_app(generator,root,token)
    app.state.abandoned_payloads_removed=prune_abandoned_payloads(app.state.store)
    return app

def main():
    import uvicorn
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--profile-file',required=True);parser.add_argument('--root',required=True);parser.add_argument('--port',type=int,default=spec.PORT);args=parser.parse_args()
    config=json.loads(Path(args.profile_file).read_text())
    if args.port!=spec.PORT:raise MediaError('RUNTIME_MISMATCH','The exact private LTX port is required')
    profile=ConditionedProfile(target=config['target'],model_path=Path(config['model_path']),source_path=Path(config['source_path']),
        checkpoint_digest=config['checkpoint_digest'],runtime_image_digest=os.environ['TULSHE_RUNTIME_IMAGE_DIGEST'],
        enabled=config.get('enabled')is True,license_approved=config.get('license_approved')is True,
        isolated_offline_runtime=True,gpu_profile_approved=config.get('execution_approved')is True,
        component_files=config.get('component_files',{}),python_path='/opt/ltx/bin/python')
    generator=NativeLTXGenerator(profile,root=Path(args.root)/'inputs')
    secret=Path(os.environ['TULSHE_CONDITIONED_TOKEN_FILE']).read_text().strip()
    uvicorn.run(startup_app(generator,Path(args.root)/'attempts',secret),host='0.0.0.0',port=args.port,access_log=False,log_level='warning')

if __name__=='__main__':main()
