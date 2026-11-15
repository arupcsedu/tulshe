"""Original procedural CC0 artwork, created for one scoped animation test."""
from PIL import Image,ImageDraw
from pathlib import Path
import hashlib,json
root=Path(__file__).parent
image=Image.new('RGB',(1024,704),(221,231,239));d=ImageDraw.Draw(image)
for y in range(704):
 shade=round(235-y*35/704);d.line((0,y,1024,y),fill=(shade-10,shade, min(255,shade+7)))
d.ellipse((235,640,790,692),fill=(167,179,190))
d.rounded_rectangle((365,365,659,755),radius=74,fill=(174,128,76),outline=(77,74,68),width=8)
d.ellipse((285,384,388,490),fill=(207,159,105),outline=(77,74,68),width=7)
d.ellipse((636,384,739,490),fill=(207,159,105),outline=(77,74,68),width=7)
d.rounded_rectangle((266,433,355,690),radius=42,fill=(184,138,86),outline=(77,74,68),width=7)
d.rounded_rectangle((669,433,758,690),radius=42,fill=(184,138,86),outline=(77,74,68),width=7)
d.rounded_rectangle((459,310,565,405),radius=24,fill=(160,114,66),outline=(77,74,68),width=7)
d.ellipse((335,61,689,387),fill=(219,173,116),outline=(77,74,68),width=9)
d.arc((357,91,667,353),20,160,fill=(162,114,64),width=5)
for x in (422,580):d.rounded_rectangle((x,197,x+26,226),radius=12,fill=(59,71,80))
d.line((512,207,501,258,524,258),fill=(133,92,53),width=7)
d.arc((450,255,574,313),15,165,fill=(85,73,61),width=7)
for x in (389,604):d.ellipse((x,251,x+29,269),fill=(200,139,91))
d.ellipse((487,432,537,482),fill=(77,88,98));d.ellipse((498,443,526,471),fill=(213,220,227))
p=root/'synthetic-mannequin.png';image.save(p,optimize=True)
rights={'schema_version':'1.0.0','subject_id':'synthetic-mannequin-v1','evidence_id':'cc0-original-mannequin-animation-v1','license':'CC0-1.0','creator':'Tulshe repository procedural fixture','original':True,'real_person_likeness':False,'biometric_or_human_consent_qualification':False,'permission':'The repository fixture creator dedicates this original fictional wooden mannequin artwork to CC0 and authorizes the bounded local animation test using this image and original synthetic tone. This is a rights record for synthetic artwork, not a claim of human consent verification.','width':1024,'height':704,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'generator':'synthetic-mannequin.py'}
(root/'synthetic-mannequin.json').write_text(json.dumps(rights,indent=2)+'\n')
print(rights['sha256'])
