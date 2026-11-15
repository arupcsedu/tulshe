"""Recheck original GPU smoke files with an independent PNG decoder/hash/CRC path."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import zlib
from PIL import Image

ROOT=Path(__file__).resolve().parents[3]

def inspect_png(path,manifest):
    raw=path.read_bytes()
    assert raw[:8]==b'\x89PNG\r\n\x1a\n'
    assert hashlib.sha256(raw).hexdigest()==manifest['sha256']
    assert len(raw)==manifest['size_bytes']
    offset=8;types=[]
    while offset<len(raw):
        length,kind=struct.unpack('>I4s',raw[offset:offset+8])
        end=offset+8+length
        payload=raw[offset+8:end]
        crc=struct.unpack('>I',raw[end:end+4])[0]
        assert zlib.crc32(kind+payload)&0xffffffff==crc
        types.append(kind.decode('ascii'));offset=end+4
    assert offset==len(raw) and types[0]=='IHDR' and types[-1]=='IEND'
    with Image.open(path) as image:
        image.load()
        assert image.format=='PNG' and image.mode==manifest['color_mode']=='RGB'
        assert image.size==(manifest['width'],manifest['height'])
        extrema=image.getextrema()
        assert any(high>low for low,high in extrema),'A solid test-pattern image would not establish model inference'
        return {'path':str(path.relative_to(ROOT)),'size_bytes':len(raw),'sha256':manifest['sha256'],'width':image.width,'height':image.height,'format':image.format,'color_mode':image.mode,'png_chunks':types,'channel_extrema':extrema,'full_pillow_decode':'PASS','all_chunk_crc':'PASS'}

def main():
    source=ROOT/'services/workers/image/evidence/gpu-smoke.json'
    evidence=json.loads(source.read_text());records=[]
    assert evidence['admitted']==evidence['successful']==3 and evidence['failed']==0
    assert evidence['quality_qualified'] is False and evidence['production_eligible'] is False
    health=evidence['model']
    assert health['model_id']=='black-forest-labs/FLUX.2-klein-4B'
    assert health['upstream_revision']=='e7b7dc27f91deacad38e78976d1f2b499d76a294'
    assert health['checkpoint_digest']=='d84b269db35a50f33bfd2abeedd6c2beebef7f84f04420a98940eafc2d2cf3f6'
    digest=subprocess.check_output(['docker','image','inspect','tulshe-image:flux-klein-diffusers037','--format','{{.Id}}'],text=True).strip()
    assert health['runtime_image_digest']==evidence['runtime_image_digest']==digest
    for record in evidence['records']:
        manifest=record['manifest'];dimension=record['dimension']
        for key in ['model_id','release_id','upstream_revision','checkpoint_digest','runtime_image_digest']:
            assert manifest[key]==health[key],key
        assert record['state']=='completed' and manifest['synthetic'] is False
        assert manifest['environment_profile']=='gpu-staging' and manifest['qualified'] is False
        assert manifest['num_inference_steps']==4 and manifest['seed']==42
        records.append(inspect_png(ROOT/f'.data/image-runtime/smoke/image-{dimension}.png',manifest))
    source_hashes={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==expected for name,expected in evidence['source_sha256'].items()}
    report={'packet':'Q10 independent GPU image evidence review','reviewed_head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'owner_evidence_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'owner_candidate_sha':evidence['candidate_sha'],'owner_dirty_source':evidence['dirty_source'],'source_hash_matches_now':source_hashes,'runtime_image_digest_matches_local_docker':True,'hardware_record':evidence['hardware'],'records':records,'result':'PASS','limits':['Three synthetic prompts/dimensions at concurrency1 establish a bounded real-inference smoke only.','No release quality, safety, language, throughput, price or production-SLO qualification is claimed.','Owner evidence was captured from dirty source; exact file hashes are preserved and compared above.','Image references are unsupported, and the second compatible model remains unavailable.']}
    target=ROOT/'artifacts/verification/q10/gpu-review.json';target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'result':report['result'],'original_pngs_decoded':len(records),'source_hashes_matching':sum(source_hashes.values()),'source_hashes_total':len(source_hashes),'artifact':str(target)},indent=2))

if __name__=='__main__':main()
