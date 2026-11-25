"""Independent actual-download PCM and original-geometry raster assertions."""
from pathlib import Path
import json
import wave

from .originals import FRAMES,RATE
from .support import child_guard,file_hash,folder_guard,released,write_json


def score(actual,expected):
    from PIL import ImageChops,ImageStat
    difference=ImageChops.difference(actual.convert('RGB'),expected.convert('RGB'))
    # Fixed before execution; high-contrast wrong crops must fail this same rule.
    return max(ImageStat.Stat(difference).mean)


def compare(actual,expected):
    return score(actual,expected)<=8


def crop_failure(folder,name,index,actual,wanted,wrong,details):
    from PIL import Image
    diagnostic=Image.new('RGB',(768,256))
    for column,value in enumerate([actual,wanted,wrong]):
        image=value.copy();image.thumbnail((256,256));diagnostic.paste(image,(column*256,0))
    target=folder/('failed-'+name+'-'+str(index)+'.png');diagnostic.save(target)
    write_json(folder/'media-verification.json',{'passed':False,'failure':'independent_crop_or_alignment',
        'export':name,'clip_index':index,'details':details,'diagnostic_panels':['actual','expected','negative'],
        'diagnostic':target.name,'diagnostic_sha256':file_hash(target)})


def pcm(original,exported):
    frames=0
    with wave.open(str(original),'rb') as source,wave.open(str(exported),'rb') as output:
        for stream in [source,output]:
            assert (stream.getnchannels(),stream.getsampwidth(),stream.getframerate(),stream.getnframes(),stream.getcomptype())==(2,2,RATE,FRAMES,'NONE')
        while raw:=source.readframes(RATE):
            actual=output.readframes(len(raw)//4)
            assert actual==raw,'Actual signed16 stereo source samples changed'
            frames+=len(raw)//4
        assert output.readframes(1)==b'' and frames==FRAMES
    return {'frames_compared':frames,'samples_compared':frames*2,'pcm_bytes_compared':frames*4,
            'sample_rate':RATE,'channels':2,'sample_bits':16,'all_samples_exact':True}


def verify(folder):
    _,folder,scratch=child_guard(folder)
    from tests.verification.editor_envelope.support import DecoderCustody
    from services.asset_processing.client import configuration,probe,run_ffmpeg
    from PIL import Image,ImageDraw
    audit=folder/'media-verifier';audit.mkdir(mode=0o700)
    custody=DecoderCustody(audit,scratch,configuration()['image_id'],limit=12)
    custody.install()
    original=json.loads((folder/'original-manifest.json').read_text())
    receipt=json.loads((folder/'browser-receipt.json').read_text())
    canonical=json.loads((folder/'canonical.json').read_text())
    for row in [*original['stills'],original['master']]:assert file_hash(row['path'])==row['sha256']
    bykind={row['kind']:row for row in original['stills']}
    kinds=['wide','wide','wide','tall','tall','tall','odd-wide','odd-tall']
    # Predetermined source pixels, not a call/copy of the production crop recipe.
    legacy=[(1024,0)]*3+[(0,1024)]*3+[(128,0),(0,128)]
    framed=[(0,0),(1024,0),(2048,0),(0,0),(0,1024),(0,2048),(84,0),(0,256)]
    jobs={row['id']:row for row in canonical['jobs']};result={'passed':False,'exports':{},'raster':{}}
    montage=Image.new('RGB',(1024*4,1024*4))
    for name,offsets in [('legacy',legacy),('framed',framed)]:
        record=receipt['exports'][name];job=jobs[record['job_id']]
        assert job['state']=='completed' and job['charged_credits']==5 and job['released_credits']==0
        path=scratch/'downloads'/(name+'.mp4');asset=job['result']['assets'][0]
        assert file_hash(path)==asset['sha256']==record['sha256'] and path.stat().st_size==asset['size_bytes']
        assert job['payload']['input']['timeline']==receipt['timelines'][name]['timeline']
        assert asset['timeline_revision']==receipt['timelines'][name]['revision']
        expected=[]
        for index,clip in enumerate(job['payload']['input']['timeline']['clips']):
            row=next(v for v in receipt['sources'] if v['asset_id']==clip['asset_id'])
            item={'asset_id':row['asset_id'],'sha256':row['sha256'],'offset_ms':0,'duration_ms':500,'order':index}
            if 'framing' in clip:item['framing']=clip['framing']
            expected.append(item)
        assert asset['source_assets']==expected and asset['originals_immutable'] is True
        assert asset['master']['sha256']==original['master']['sha256'] and asset['master']['duration_ms']==4000
        decoded=probe(path,count_frames=True)
        video=next(v for v in decoded['streams'] if v['codec_type']=='video');audio=next(v for v in decoded['streams'] if v['codec_type']=='audio')
        assert (video['width'],video['height'],video['r_frame_rate'],int(video['nb_read_frames']))==(1024,1024,'24/1',96)
        assert (int(audio['sample_rate']),audio['channels'],audio['codec_name'])==(RATE,2,'aac')
        assert abs(float(decoded['format']['duration'])-4)<=.1
        selected='+'.join('eq(n\\,'+str(i*12+6)+')' for i in range(8))
        target=scratch/(name+'-frames.png')
        run_ffmpeg(['-i',str(path),'-vf','select='+selected+',tile=4x2','-frames:v','1','-threads','1',str(target)],timeout=90)
        with Image.open(target) as image:
            assert image.size==(4096,2048)
            checks=[]
            for index,(kind,(x,y)) in enumerate(zip(kinds,offsets)):
                actual=image.crop(((index%4)*1024,(index//4)*1024,(index%4+1)*1024,(index//4+1)*1024)).convert('RGB')
                with Image.open(bykind[kind]['path']) as source:
                    wanted=source.crop((x,y,x+1024,y+1024)).convert('RGB')
                    wrong=(1024,0) if kind=='wide' else (0,1024) if kind=='tall' else (128,0) if kind=='odd-wide' else (0,128)
                    if wrong==(x,y):wrong=(0,0)
                    negative=source.crop((wrong[0],wrong[1],wrong[0]+1024,wrong[1]+1024)).convert('RGB')
                    candidates=[]
                    if kind.startswith('odd-'):
                        axis=0 if kind=='odd-wide' else 1
                        expected_coordinate=(x,y)[axis]
                        travel=(source.width if axis==0 else source.height)-1024
                        for coordinate in range(max(0,expected_coordinate-4),min(travel,expected_coordinate+4)+1):
                            cx,cy=(coordinate,0) if axis==0 else (0,coordinate)
                            reference=source.crop((cx,cy,cx+1024,cy+1024)).convert('RGB')
                            candidates.append({'source_coordinate':coordinate,'max_channel_mean_error':score(actual,reference)})
                        expected_score=next(v['max_channel_mean_error'] for v in candidates if v['source_coordinate']==expected_coordinate)
                        unique_minimum=all(expected_score<v['max_channel_mean_error'] for v in candidates if v['source_coordinate']!=expected_coordinate)
                    else:unique_minimum=True
                    if not compare(actual,wanted) or compare(actual,negative) or not unique_minimum:
                        crop_failure(folder,name,index,actual,wanted,negative,{'expected_source_xy':[x,y],
                            'expected_score':score(actual,wanted),'negative_score':score(actual,negative),
                            'fixed_threshold':8,'candidate_alignment_scores':candidates})
                        raise AssertionError((name,index,'fixed crop/negative/unique-coordinate alignment failed'))
                montage.paste(actual,((index%4)*1024,((0 if name=='legacy' else 2)+index//4)*1024))
                checks.append({'kind':kind,'expected_source_xy':[x,y],'passed':True,'wrong_crop_rejected':True,
                    'candidate_alignment_scores':candidates,'unique_expected_coordinate_minimum':unique_minimum})
        result['raster'][name]=checks
        result['exports'][name]={'sha256':file_hash(path),'bytes':path.stat().st_size,'full_strict_decode':True,'frames':96,'duration_seconds':float(decoded['format']['duration']),'lineage_exact':True}
    # Persist only a small diagnostic montage after actual comparisons.
    montage.thumbnail((1024,1024));montage.save(folder/'framing-montage.png')
    wav=scratch/'downloads/framed.wav';record=receipt['exports']['wav'];job=jobs[record['job_id']]
    assert job['state']=='completed' and job['charged_credits']==5 and file_hash(wav)==record['sha256']==job['result']['assets'][0]['sha256']
    assert job['payload']['input']['timeline']==receipt['timelines']['framed']['timeline']
    decoded=probe(wav,count_frames=True)
    assert len(decoded['streams'])==1
    audio=decoded['streams'][0]
    assert (audio['codec_name'],int(audio['sample_rate']),audio['channels'])==('pcm_s16le',RATE,2)
    result['exports']['wav']={'sha256':file_hash(wav),'bytes':wav.stat().st_size,'pcm':pcm(original['master']['path'],wav)}
    result.update(passed=True,montage_sha256=file_hash(folder/'framing-montage.png'),
        scope='Known original geometry with fixed raster tolerance/negative controls and exact original S16 PCM. No model/human/production qualification.')
    write_json(folder/'media-verification.json',result)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder',required=True)
    args=parser.parse_args()
    try:verify(args.folder)
    except BaseException as error:
        try:released();owned=folder_guard(args.folder)
        except (OSError,ValueError,RuntimeError):pass
        else:
            path=owned/'media-verification.json'
            if not path.exists():write_json(path,{'passed':False,'error_class':type(error).__name__})
        raise
