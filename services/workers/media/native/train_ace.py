"""Bounded isolated upstream ACE Turbo LoRA mechanics on original CC0 fixtures.

No ordinary user data, serving promotion or music-quality approval is implied.
The upstream basic trainer saves adapters but has no full-state resume path;
that limitation is explicit rather than a claimed optimizer-resume pass.
"""
import argparse,hashlib,json,math,os,signal,time,wave
from pathlib import Path
from .music import MODEL,REVISION,CHECKPOINT,SOURCE,NativeMusicGenerator
from .pins import gpu_serial
from .validation import MediaError

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def make_fixture(root):
 import array,sys
 root=Path(root);root.mkdir(parents=True,exist_ok=True);rows=[]
 for ident,frequency,split in [('train_a',220,'train'),('train_b',330,'train'),('eval_c',550,'eval')]:
  path=root/(ident+'.wav');rate=48000;seconds=5;values=array.array('h')
  for n in range(rate*seconds):
   envelope=min(1,n/2400,(rate*seconds-n)/2400);value=round(6000*envelope*math.sin(2*math.pi*(frequency+40*(n//24000)%3)*n/rate));values.extend([value,value])
  if sys.byteorder!='little':values.byteswap()
  with wave.open(str(path),'wb') as stream:stream.setnchannels(2);stream.setsampwidth(2);stream.setframerate(rate);stream.writeframes(values.tobytes())
  rows.append({'id':ident,'path':path.name,'sha256':sha(path),'split':split,'caption':f'Original synthetic {frequency}Hz instrumental tone pattern.','duration_seconds':5,'license':'CC0-1.0','purpose':'adapter-training-mechanics','synthetic':True,'consent_required':False,'region':'local','retention':'delete-after-experiment'})
 manifest={'schema_version':'1.0.0','dataset_id':'ace-original-cc0-tones-v1','production_data':False,'rows':rows};(root/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n');return manifest

def check_fixture(root,manifest):
 root=Path(root).resolve()
 if manifest.get('schema_version')!='1.0.0' or manifest.get('production_data') is not False or len(manifest.get('rows',[]))!=3:raise MediaError('DATASET_DENIED','Only the exact synthetic three-object experiment is approved')
 seen=set();splits={'train':0,'eval':0}
 for row in manifest['rows']:
  path=(root/row['path']).resolve()
  if not path.is_relative_to(root) or not path.is_file() or row['license']!='CC0-1.0' or row['purpose']!='adapter-training-mechanics' or row['synthetic'] is not True or row['consent_required'] is not False or row['split'] not in splits or row['sha256']!=sha(path) or row['sha256'] in seen:raise MediaError('DATASET_DENIED','Rights, purpose, immutable content and held-out split isolation are required')
  seen.add(row['sha256']);splits[row['split']]+=1
 if splits!={'train':2,'eval':1}:raise MediaError('SPLIT_DENIED','Two training objects and one distinct held-out object are required')
 return manifest

def load_pcm_fixture(path,target_sample_rate,max_duration):
 # The serving image intentionally omits TorchCodec. This narrow PCM boundary
 # replaces only file decode; native VAE/condition tensors/trainer stay upstream.
 import numpy as np,torch
 with wave.open(str(path),'rb') as stream:
  if (stream.getframerate(),stream.getnchannels(),stream.getsampwidth(),stream.getnframes())!=(48000,2,2,240000) or target_sample_rate!=48000 or max_duration!=5:raise MediaError('DATASET_DENIED','Only complete five-second48kHz stereo PCM fixtures are allowed')
  raw=stream.readframes(240000)
 if len(raw)!=960000:raise MediaError('DATASET_DENIED','Synthetic PCM fixture is truncated')
 samples=np.frombuffer(raw,dtype='<i2').reshape(-1,2).astype(np.float32).T.copy()/32768.
 return torch.from_numpy(samples),48000

def evaluate(module,batch):
 import torch
 state=torch.random.get_rng_state();cuda=torch.cuda.get_rng_state();was_training=module.model.decoder.training
 try:
  module.model.decoder.eval();torch.manual_seed(98765);torch.cuda.manual_seed_all(98765)
  with torch.no_grad():loss=float(module.training_step(batch).float().item())
  if not math.isfinite(loss):raise MediaError('NONFINITE_EVAL','Held-out latent loss is not finite')
  return loss
 finally:
  module.model.decoder.train(was_training);torch.random.set_rng_state(state);torch.cuda.set_rng_state(cuda)

def run(model_path,work_root,runtime_digest,*,max_steps=2,cancelled=lambda:False):
 if max_steps!=2 or os.getenv('HF_HUB_OFFLINE')!='1' or os.getenv('TRANSFORMERS_OFFLINE')!='1' or os.getenv('TULSHE_TRAINING_ISOLATED')!='1':raise MediaError('TRAINING_DENIED','Only the approved isolated offline two-step experiment is enabled')
 if os.getenv('TULSHE_RUNTIME_IMAGE_DIGEST')!=runtime_digest:raise MediaError('RUNTIME_MISMATCH','Training must use its asserted exact immutable container')
 root=Path(work_root);root.mkdir(parents=True,exist_ok=True);started=time.monotonic();result={'schema_version':'1.0.0','model_id':MODEL,'upstream_revision':REVISION,'checkpoint_digest':CHECKPOINT,'source_revision':SOURCE,'runtime_image_digest':runtime_digest,'environment_profile':'gpu-training-mechanics','qualified':False,'promotion_allowed':False,'max_optimizer_steps':2,'wall_seconds_cap':300,'money_minor_cap':0,'state':'starting','full_state_resume_supported':False,'adapter_source_sha256':sha(__file__),'pcm_reader':'bounded-standard-library-PCM16; upstream native VAE and conditioning encoder unchanged'}
 def stopped():return cancelled() or time.monotonic()-started>290
 try:
  import torch
  from loguru import logger
  from acestep.training.dataset_builder import DatasetBuilder,AudioSample
  from acestep.training.configs import LoRAConfig,TrainingConfig
  from acestep.training.trainer import LoRATrainer,LIGHTNING_AVAILABLE
  from acestep.training.data_module import PreprocessedDataModule
  logger.disable('acestep')
  if LIGHTNING_AVAILABLE:raise MediaError('TRAINER_CHANGED','This measured profile pins the upstream basic trainer; Fabric requires separate qualification')
  manifest=make_fixture(root/'dataset');check_fixture(root/'dataset',manifest);result['dataset_manifest_sha256']=sha(root/'dataset/manifest.json')
  with gpu_serial(stopped):
   torch.cuda.reset_peak_memory_stats();generator=NativeMusicGenerator(model_path,runtime_digest,root/'overlay');handler=generator.handler
   import acestep.training.dataset_builder_modules.preprocess as preprocessing
   original_decoder=preprocessing.load_audio_stereo;preprocessing.load_audio_stereo=load_pcm_fixture
   for split in ['train','eval']:
    builder=DatasetBuilder();builder.samples=[AudioSample(id=row['id'],audio_path=str(root/'dataset'/row['path']),filename=row['path'],caption=row['caption'],lyrics='[Instrumental]',duration=5,language='en',is_instrumental=True,labeled=True,bpm=120) for row in manifest['rows'] if row['split']==split]
    progress=[];paths,status=builder.preprocess_to_tensors(handler,str(root/'tensors'/split),max_duration=5,preprocess_mode='lora',progress_callback=lambda value:progress.append(str(value)[:1000]))
    result.setdefault('preprocessing',{})[split]={'status':status,'progress':progress}
    if len(paths)!=(2 if split=='train' else 1):raise MediaError('PREPROCESS_FAILED','Exact original audio did not produce all required native VAE/condition tensors')
    if stopped():raise InterruptedError('Training cancelled during preprocessing')
   preprocessing.load_audio_stereo=original_decoder
   # Preprocessing is complete; the trainer consumes only cached tensors.
   handler.vae.to('cpu');handler.text_encoder.to('cpu');torch.cuda.empty_cache()
   config=TrainingConfig(max_epochs=1,batch_size=1,gradient_accumulation_steps=1,learning_rate=1e-4,output_dir=str(root/'adapter'),save_every_n_epochs=1,log_every_n_steps=1,num_workers=0,persistent_workers=False,pin_memory=False,gradient_checkpointing=True,seed=42)
   trainer=LoRATrainer(handler,LoRAConfig(r=2,alpha=4,dropout=0.),config);state={'should_stop':False};history=[];baseline=None;before={};eval_batch=None
   for step,loss,_ in trainer.train_from_preprocessed(str(root/'tensors/train'),state):
    if trainer.module is not None and baseline is None:
     # Freeze every non-adapter parameter even if an upstream wrapper leaves a
     # cached condition encoder trainable. Only PEFT LoRA tensors may update.
     for name,param in trainer.module.model.named_parameters():
      param.requires_grad_('lora_' in name)
      if param.requires_grad:before[name]=param.detach().cpu().clone()
     if not before:raise MediaError('LORA_MISSING','No actual PEFT adapter parameters were injected')
     evaluation=PreprocessedDataModule(str(root/'tensors/eval'),batch_size=1,num_workers=0,persistent_workers=False,pin_memory=False);evaluation.setup('fit');eval_batch=next(iter(evaluation.train_dataloader()));baseline=evaluate(trainer.module,eval_batch)
    if step>2:raise MediaError('STEP_CAP','Upstream trainer exceeded the accepted two optimizer steps')
    if step>0 and math.isfinite(float(loss)) and (not history or step!=history[-1]['step']):history.append({'step':step,'loss':float(loss)})
    if stopped():state['should_stop']=True;raise InterruptedError('Training cancelled or reached its wall budget')
   if len(history)!=2 or trainer.module is None:raise MediaError('TRAINING_FAILED','Upstream trainer did not complete exactly two finite optimizer steps')
   after={name:param.detach().cpu() for name,param in trainer.module.model.named_parameters() if param.requires_grad};delta=sum(float((after[name].float()-tensor.float()).square().sum()) for name,tensor in before.items())
   if not math.isfinite(delta) or delta<=0:raise MediaError('NO_UPDATE','Actual LoRA weights did not change after optimization')
   candidate=evaluate(trainer.module,eval_batch);artifacts=[{'path':str(path.relative_to(root)),'sha256':sha(path),'size_bytes':path.stat().st_size} for path in sorted((root/'adapter/final').rglob('*')) if path.is_file()]
   if not any(row['path'].endswith('.safetensors') for row in artifacts):raise MediaError('NO_ADAPTER','No actual native adapter checkpoint was saved')
   result.update(state='completed',history=history,heldout_latent_loss_before=baseline,heldout_latent_loss_after=candidate,adapter_delta_squared=delta,trainable_parameters=sum(t.numel() for t in before.values()),adapter_artifacts=artifacts,peak_allocated_bytes=torch.cuda.max_memory_allocated(),hardware=torch.cuda.get_device_name(),torch_version=torch.__version__,runtime_versions={name:__import__('importlib.metadata',fromlist=['version']).version(name) for name in ['peft','transformers']},quality_qualification='Only two-step synthetic latent-loss and artifact mechanics; no listening quality, generalization, resume or serving qualification.')
 except BaseException as error:
  result.update(state='cancelled' if isinstance(error,InterruptedError) else 'failed',error_code=getattr(error,'code',type(error).__name__))
  raise
 finally:
  result['completion_seconds']=time.monotonic()-started;result['gpu_seconds_upper_bound']=result['completion_seconds'];(root/'result.json').write_text(json.dumps(result,indent=2)+'\n')
 return result

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--model-path',type=Path,required=True);parser.add_argument('--work-root',type=Path,required=True);parser.add_argument('--runtime-digest',required=True);args=parser.parse_args()
 def stop(signum,frame):raise InterruptedError('Training process received a stop signal')
 signal.signal(signal.SIGTERM,stop);run(args.model_path,args.work_root,args.runtime_digest)
if __name__=='__main__':main()
