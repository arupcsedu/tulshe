"""Actual native Diffusers pipelines over a verified, read-only local snapshot."""
import hashlib,importlib.metadata,inspect,json,os,threading,time
from pathlib import Path
from contextlib import ExitStack
from .device import gpu_serial,device_fenced
from .registry import MODELS
from .validation import ImageError,settings,validate_png
from . import reference as edit

def digest(path):
 with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
class NativeImageGenerator:
 def __init__(self,model_path,*,capability_id='image-flux-klein',runtime_image_digest,device='cuda:0',pipeline=None,torch_module=None):
  if device_fenced():raise ImageError('GPU_DEVICE_FENCED','The physical GPU requires an operator reset')
  if capability_id==edit.CAPABILITY:raise ImageError('IMAGE_PROFILE','Load the pinned base worker to serve explicit reference edits.')
  self.model=MODELS[capability_id];self.capability_id=capability_id;self.runtime_image_digest=runtime_image_digest;self.device=device;self.lock=threading.Lock();started=time.monotonic()
  self.path=Path(model_path);self.snapshot=json.loads((self.path/'tulshe-snapshot.json').read_text())
  if self.snapshot['model_id']!=self.model['model_id'] or self.snapshot['upstream_revision']!=self.model['revision'] or self.snapshot.get('gated') is not False:raise ImageError('MODEL_PIN_MISMATCH','The exact public image snapshot is required')
  calculated=hashlib.sha256(json.dumps(self.snapshot['files'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
  if calculated!=self.snapshot['checkpoint_digest'] or self.model.get('checkpoint_digest') and calculated!=self.model['checkpoint_digest']:raise ImageError('CHECKPOINT_CORRUPT','Snapshot manifest digest does not match its files')
  for row in self.snapshot['files']:
   file=(self.path/row['file']).resolve()
   if not file.is_relative_to(self.path.resolve()) or digest(file)!=row['sha256']:raise ImageError('CHECKPOINT_CORRUPT','Image checkpoint file integrity failed')
  self.versions={}
  for package in ['torch','transformers','diffusers','accelerate','Pillow']:
   try:self.versions[package]=importlib.metadata.version(package)
   except importlib.metadata.PackageNotFoundError:pass
  if pipeline is None:
   import torch,diffusers
   self.torch=torch
   if self.versions.get('diffusers')!='0.37.0':raise ImageError('RUNTIME_PIN_MISMATCH','The image pipeline requires the pinned Diffusers runtime')
   with gpu_serial(synchronize=lambda:torch.cuda.synchronize(device) if torch.cuda.is_initialized() else None):
    factory=getattr(diffusers,self.model['pipeline'])
    self.pipeline=factory.from_pretrained(self.path,torch_dtype=torch.bfloat16,local_files_only=True,use_safetensors=True)
    self.pipeline.to(device);self.pipeline.set_progress_bar_config(disable=True)
  else:self.pipeline=pipeline;self.torch=torch_module
  try:self.reference_edit_supported=self.capability_id=='image-flux-klein' and 'image' in inspect.signature(self.pipeline.__call__).parameters
  except (TypeError,ValueError):self.reference_edit_supported=False
  self.load_seconds=time.monotonic()-started
 def health(self):
  value={'ready':not device_fenced(),'device_fenced':device_fenced(),'capability_id':self.capability_id,'model_id':self.model['model_id'],'release_id':self.model['release_id'],'upstream_revision':self.model['revision'],'checkpoint_digest':self.snapshot['checkpoint_digest'],'runtime_image_digest':self.runtime_image_digest,'runtime_versions':self.versions,'pipeline':self.model['pipeline'],'precision':'bfloat16','load_seconds':self.load_seconds,'environment_profile':'gpu-staging','qualified':False,'supports_reference_images':False,'output_mime_types':['image/png']}
  if self.reference_edit_supported:value['reference_edit_profile']=edit.profile(value)
  return value
 def generate(self,prompt,parameters,output_path,*,cancelled=lambda:False,capability_id=None,reference=None,conditioning_refs=None):
  capability_id=capability_id or self.capability_id;is_edit=capability_id==edit.CAPABILITY
  if capability_id!=self.capability_id and not(is_edit and self.reference_edit_supported):raise ImageError('IMAGE_PROFILE','This worker does not support the accepted image profile.')
  if not is_edit and (reference is not None or conditioning_refs is not None):raise ImageError('UNSUPPORTED_CONDITIONING','The text-only image profile accepts no references.')
  model=MODELS[capability_id];values=settings(parameters,model)
  if not isinstance(prompt,str) or not prompt.strip() or len(prompt.encode())>8000:raise ImageError('INVALID_IMAGE_PROMPT','Enter a bounded text prompt for the image')
  if cancelled():raise InterruptedError('Image job cancelled before dispatch')
  ref=edit.validate_refs(conditioning_refs,getattr(reference,'workspace_id',''))if is_edit else None
  if not self.lock.acquire(blocking=False):raise ImageError('IMAGE_WORKER_BUSY','Image worker already has an admitted generation')
  reference_pixels=None
  output=Path(output_path);temporary=output.with_name(output.name+'.quarantine.png');started=time.monotonic();guard=ExitStack()
  try:
   guard.enter_context(gpu_serial(cancelled,synchronize=(lambda:self.torch.cuda.synchronize(self.device)) if self.torch is not None else None))
   if self.torch is not None:self.torch.cuda.reset_peak_memory_stats()
   reference_pixels=edit.pixels(reference,conditioning_refs,ref['workspace_id'])if is_edit else None
   if cancelled():raise InterruptedError('Image cancelled before native reference dispatch')
   def callback(pipe,step,timestep,callback_kwargs):
    if cancelled():raise InterruptedError('Image job cancelled during denoising')
    if is_edit:edit.live(ref)
    return callback_kwargs
   kwargs={'prompt':prompt,'width':values['width'],'height':values['height'],'num_inference_steps':values['num_inference_steps'],'guidance_scale':self.model['guidance'],'num_images_per_prompt':1,'callback_on_step_end':callback}
   if is_edit:kwargs['image']=reference_pixels
   if self.torch is not None:kwargs['generator']=self.torch.Generator(device=self.device).manual_seed(values['seed'])
   result=self.pipeline(**kwargs)
   if cancelled():raise InterruptedError('Image job cancelled before output validation')
   if is_edit:edit.local_bytes(reference,conditioning_refs,ref['workspace_id'])
   if len(result.images)!=1:raise ImageError('IMAGE_COUNT_MISMATCH','The admitted result is exactly one image')
   output.parent.mkdir(parents=True,exist_ok=True)
   result.images[0].convert('RGB').save(temporary,format='PNG')
   metadata=validate_png(temporary,expected_width=values['width'],expected_height=values['height'])
   if cancelled():raise InterruptedError('Image job cancelled before publication')
   os.replace(temporary,output)
   elapsed=time.monotonic()-started
   metadata.update(model_id=self.model['model_id'],release_id=model['release_id'],engine='native-diffusers',upstream_revision=self.model['revision'],checkpoint_digest=self.snapshot['checkpoint_digest'],runtime_image_digest=self.runtime_image_digest,runtime_versions=self.versions,num_inference_steps=values['num_inference_steps'],seed=values['seed'],license=self.model['license'],synthetic=False,environment_profile='gpu-staging',qualified=False,generation_seconds=elapsed,allocated_gpu_seconds=elapsed,peak_allocated_vram_bytes=self.torch.cuda.max_memory_allocated() if self.torch is not None else None)
   if is_edit:metadata.update(edit.manifest(ref))
   return metadata
  finally:
   if reference_pixels is not None:reference_pixels.close()
   temporary.unlink(missing_ok=True)
   try:guard.close()
   finally:self.lock.release()
