"""Build the offline decode cell from verified public tools and pin its image ID."""
import hashlib,json,shutil,subprocess,sys,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
PINS={'ffmpeg':'e7e7fb30477f717e6f55f9180a70386c62677ef8a4d4d1a5d948f4098aa3eb99','ffprobe':'4f231a1960d83e403d08f7971e271707bec278a9ae18e21b8b5b03186668450d','DejaVuSans.ttf':'ae7b7855e115a5966d8b1b3f80f254ccc117ec86f9965e202ee2940453837280','pillow-12.0.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl':'b87843e225e74576437fd5b6a4c2205d422754f84a06942cfaf1dc32243e45a8'}
def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def build():
    cache=ROOT/'.data/decode-wheel';cache.mkdir(parents=True,exist_ok=True)
    wheel=cache/next(name for name in PINS if name.endswith('.whl'))
    if not wheel.exists():subprocess.run([sys.executable,'-m','pip','download','--no-deps','--only-binary=:all:','--python-version','312','--implementation','cp','--abi','cp312','--platform','manylinux_2_28_x86_64','--dest',str(cache),'Pillow==12.0.0'],check=True)
    with tempfile.TemporaryDirectory(prefix='decode-build-',dir=ROOT/'.data') as directory:
        target=Path(directory);source=ROOT/'.tools/ffmpeg-7.0.2-amd64-static'
        for name,original in [('ffmpeg',source/'ffmpeg'),('ffprobe',source/'ffprobe'),('DejaVuSans.ttf',ROOT/'services/workers/media/fonts/DejaVuSans.ttf'),(wheel.name,wheel)]:
            if digest(original)!=PINS[name]:raise ValueError('Pinned decoder/font/wheel bytes differ')
            shutil.copyfile(original,target/name)
            (target/name).chmod(0o755 if name in {'ffmpeg','ffprobe'}else 0o644)
        for name,path in [('Dockerfile',ROOT/'infra/sandbox/Dockerfile'),('fonts.conf',ROOT/'infra/sandbox/fonts.conf'),('worker.py',ROOT/'services/asset_processing/worker.py')]:
            shutil.copyfile(path,target/name);(target/name).chmod(0o644)
        subprocess.run(['docker','build','--network','none','--tag','tulshe-decode:ffmpeg702-pillow120',str(target)],check=True)
    ident=subprocess.check_output(['docker','image','inspect','--format','{{.Id}}','tulshe-decode:ffmpeg702-pillow120'],text=True).strip()
    config={'version':1,'image_id':ident,'policy':'decode-cell-v1','source_sha256':{str(path.relative_to(ROOT)):digest(path) for path in [ROOT/'services/asset_processing/worker.py',ROOT/'infra/sandbox/Dockerfile',ROOT/'infra/sandbox/fonts.conf']},'tool_sha256':PINS,'network':'none','gpu':False}
    file=ROOT/'.data/decode-runtime.json';file.write_text(json.dumps(config,indent=2)+'\n');file.chmod(0o600)
    print(json.dumps(config,indent=2));return config
if __name__=='__main__':build()
