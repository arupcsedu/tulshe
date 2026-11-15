"""Bounded PNG integrity/pixel validation independent of Pillow/CUDA."""
import hashlib,struct,zlib
from pathlib import Path
class ImageError(ValueError):
 def __init__(self,code,message):self.code=code;super().__init__(message)
def settings(parameters,model):
 if not isinstance(parameters,dict) or set(parameters)-{'width','height','num_inference_steps','seed'}:raise ImageError('UNSUPPORTED_PARAMETER','Only declared image parameters are supported')
 values={'width':512,'height':512,'num_inference_steps':model['steps'],'seed':0,**parameters}
 for key,value in values.items():
  if isinstance(value,bool) or not isinstance(value,int):raise ImageError('INVALID_IMAGE_PARAMETER','Image settings must be integers')
 for key in ['width','height']:
  if not 256<=values[key]<=1024 or values[key]%32:raise ImageError('INVALID_IMAGE_DIMENSIONS','Image dimensions must be multiples of32 between256and1024')
 if values['width']*values['height']>1048576:raise ImageError('IMAGE_PIXEL_LIMIT','Image exceeds the admitted pixel limit')
 if values['num_inference_steps']!=model['steps']:raise ImageError('INVALID_IMAGE_STEPS','The exact distilled model step count is required')
 if not 0<=values['seed']<=2147483647:raise ImageError('INVALID_IMAGE_SEED','Seed must be a bounded nonnegative integer')
 return values

def validate_png(path,*,expected_width=None,expected_height=None,max_bytes=8388608,max_pixels=1048576):
 path=Path(path)
 if not path.is_file() or not 1<=path.stat().st_size<=max_bytes:raise ImageError('IMAGE_SIZE_LIMIT','Image file is empty or exceeds the byte cap')
 raw=path.read_bytes()
 if raw[:8]!=b'\x89PNG\r\n\x1a\n':raise ImageError('IMAGE_MIME_MISMATCH','The output is not a PNG image')
 pos=8;chunks=[];header=None;ended=False;idat_started=False;idat_ended=False
 while pos<len(raw):
  if len(raw)-pos<12:raise ImageError('CORRUPT_IMAGE','PNG chunk header is truncated')
  length=struct.unpack('>I',raw[pos:pos+4])[0];kind=raw[pos+4:pos+8]
  if length>max_bytes or pos+12+length>len(raw):raise ImageError('CORRUPT_IMAGE','PNG chunk exceeds file bounds')
  data=raw[pos+8:pos+8+length];crc=struct.unpack('>I',raw[pos+8+length:pos+12+length])[0]
  if zlib.crc32(kind+data)&0xffffffff!=crc:raise ImageError('CORRUPT_IMAGE','PNG checksum validation failed')
  if header is None and kind!=b'IHDR':raise ImageError('CORRUPT_IMAGE','PNG must start with its pixel header')
  if kind==b'IHDR':
   if header is not None or length!=13:raise ImageError('CORRUPT_IMAGE','Invalid PNG pixel header')
   width,height,depth,color,compression,filter_,interlace=struct.unpack('>IIBBBBB',data)
   if not 1<=width<=1024 or not 1<=height<=1024 or width*height>max_pixels:raise ImageError('IMAGE_PIXEL_LIMIT','Decoded image exceeds pixel caps')
   if depth!=8 or color!=2 or compression or filter_ or interlace:raise ImageError('UNSUPPORTED_IMAGE_FORMAT','Only noninterlaced8-bit RGB PNG is published')
   if expected_width is not None and width!=expected_width or expected_height is not None and height!=expected_height:raise ImageError('IMAGE_DIMENSION_MISMATCH','Decoded image dimensions differ from the accepted request')
   header=(width,height)
  elif kind==b'IDAT':
   if idat_ended:raise ImageError('CORRUPT_IMAGE','PNG image data chunks must remain contiguous')
   idat_started=True;chunks.append(data)
  elif kind==b'IEND':
   if length or not chunks:raise ImageError('CORRUPT_IMAGE','PNG has no usable image data')
   ended=True;pos+=12;break
  elif not kind[0]&32:raise ImageError('UNSUPPORTED_IMAGE_FORMAT','Unexpected critical PNG chunk')
  elif idat_started:idat_ended=True
  pos+=12+length
 if not ended or pos!=len(raw):raise ImageError('CORRUPT_IMAGE','PNG is truncated or has trailing bytes')
 width,height=header;row_bytes=width*3+1;expected=row_bytes*height
 try:
  decoder=zlib.decompressobj();pixels=decoder.decompress(b''.join(chunks),expected+1)
  if len(pixels)!=expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:raise ValueError('Invalid decoded length')
  if any(pixels[row*row_bytes]>4 for row in range(height)):raise ValueError('Invalid PNG filter')
 except (zlib.error,ValueError):raise ImageError('CORRUPT_IMAGE','PNG pixel stream failed bounded decode') from None
 return {'mime_type':'image/png','image_format':'PNG','color_mode':'RGB','width':width,'height':height,'size_bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'validation_profile':'png-crc-bounded-decode-v1'}

def synthetic_png(path,width=512,height=512):
 """Explicit test fixture only; never returned for a real model capability."""
 def chunk(kind,data):return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
 pixels=b''.join(b'\0'+bytes([32,64,96])*width for _ in range(height))
 raw=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(pixels))+chunk(b'IEND',b'')
 Path(path).parent.mkdir(parents=True,exist_ok=True);Path(path).write_bytes(raw)
 return validate_png(path,expected_width=width,expected_height=height)
