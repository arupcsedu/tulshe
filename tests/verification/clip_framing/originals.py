"""New synthetic CC0 asymmetric originals, generated only after release."""
from array import array
from pathlib import Path
import sys
import wave

from .support import file_hash, released

RATE, FRAMES = 48000, 192000
PALETTE = [(220, 42, 35), (25, 83, 215), (35, 190, 68), (215, 165, 28),
           (135, 42, 180), (25, 180, 190), (205, 75, 150)]


def make_originals(directory):
    released()
    from PIL import Image, ImageDraw
    directory = Path(directory)
    directory.mkdir(mode=0o700)
    stills = []
    for kind, size in [('wide', (3072, 1024)), ('tall', (1024, 3072)),
                       ('odd-wide', (1281, 1024)), ('odd-tall', (1024, 1281))]:
        image = Image.new('RGB', size)
        draw = ImageDraw.Draw(image)
        vertical = kind in {'wide', 'odd-wide'}
        edges = [0, 1024, 2048, 3072] if kind in {'wide','tall'} else [0,71,203,367,581,839,1127,1281]
        for index, (start, end) in enumerate(zip(edges, edges[1:])):
            box = (start, 0, end - 1, size[1] - 1) if vertical else (0, start, size[0] - 1, end - 1)
            draw.rectangle(box, fill=PALETTE[index])
        if kind.startswith('odd-'):
            # A bounded luminance barcode separates adjacent source coordinates
            # after chroma subsampling; geometry is still independent of worker.
            for start in range(400,720,8):
                shade=238 if (start//8)%2 else 16
                box=(start,384,start+7,639) if vertical else (384,start,639,start+7)
                draw.rectangle(box,fill=(shade,shade,shade))
        # Distinct fiducials make corners/axis swaps and old-center substitutions visible.
        for index, (x,y) in enumerate([(12,12),(size[0]-68,12),(12,size[1]-68),(size[0]-68,size[1]-68)]):
            draw.rectangle((x,y,x+55,y+55), fill=(245,245,245) if index%2 else (12,12,12))
            draw.rectangle((x+16,y+16,x+39,y+39), fill=PALETTE[(index+3)%len(PALETTE)])
        path = directory / ('framing-' + kind + '.png')
        image.save(path)
        path.chmod(0o400)
        stills.append({'filename':path.name,'path':str(path),'mime_type':'image/png',
            'size_bytes':path.stat().st_size,'sha256':file_hash(path),'kind':kind,'width':size[0],'height':size[1]})
    path = directory / 'framing-original-stereo-s16.wav'
    samples = array('h')
    for i in range(FRAMES):samples.extend((((i*101+17)%60001)-30000,((i*197+113)%58001)-29000))
    if sys.byteorder != 'little':samples.byteswap()
    with wave.open(str(path),'wb') as stream:
        stream.setparams((2,2,RATE,FRAMES,'NONE','not compressed'))
        stream.writeframes(samples.tobytes())
    path.chmod(0o400)
    master={'filename':path.name,'path':str(path),'mime_type':'audio/wav','size_bytes':path.stat().st_size,
        'sha256':file_hash(path),'sample_rate':RATE,'channels':2,'sample_width':2,'frames':FRAMES}
    return {'rights':'New original synthetic CC0 geometry/PCM fixtures; no generated content/model quality claim.',
            'stills':stills,'master':master}
