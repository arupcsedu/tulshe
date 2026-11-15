"""Native Transformers CPU retrieval with exact model-card pooling/scoring.

This module is imported only inside the pinned isolated ML image. Host API code
uses the authenticated client and never imports Torch/Transformers.
"""
import hashlib,json,math,time
from pathlib import Path
from .pins import MODELS,RELEASE,ASR_RELEASE,IMAGE,TOKENIZERS,ADAPTER_DIGEST

class RetrievalError(ValueError):
 def __init__(self,code,message):self.code=code;super().__init__(message)

def verify_snapshot(path,profile):
 path=Path(path);pin=MODELS[profile];manifest=json.loads((path/'snapshot-manifest.json').read_text())
 records=manifest.get('files',[]);actual=hashlib.sha256(json.dumps(records,sort_keys=True,separators=(',',':')).encode()).hexdigest()
 if not pin.get('checkpoint_digest') or manifest.get('model_id')!=pin['model_id'] or manifest.get('upstream_revision')!=pin['revision'] or manifest.get('checkpoint_digest')!=pin['checkpoint_digest'] or actual!=pin['checkpoint_digest']:raise RetrievalError('CHECKPOINT_MISMATCH','The exact retrieval checkpoint is not pinned')
 for row in records:
  file=path/row['file']
  if file.parent.resolve()!=path.resolve() or not file.is_file() or file.stat().st_size!=row['size_bytes']:raise RetrievalError('CHECKPOINT_MISMATCH','A pinned retrieval file is missing or changed')
  with file.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
  if sha!=row['sha256']:raise RetrievalError('CHECKPOINT_MISMATCH','A pinned retrieval file failed integrity verification')
 tokenizer_records=[row for row in records if row['file'] in {'tokenizer.json','tokenizer_config.json','special_tokens_map.json','merges.txt','vocab.json','added_tokens.json','normalizer.json'}]
 if hashlib.sha256(json.dumps(tokenizer_records,sort_keys=True,separators=(',',':')).encode()).hexdigest()!=TOKENIZERS[profile]:raise RetrievalError('TOKENIZER_MISMATCH','The exact retrieval tokenizer is not pinned')
 return manifest

TASK='Given a web search query, retrieve relevant passages that answer the query'
PREFIX='<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the Instruct provided. Note that the answer can only be "yes" or "no".<|im_end|>\n<|im_start|>user\n'
SUFFIX='<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n'

def texts(values,*,maximum=20):
 if not isinstance(values,list) or not 1<=len(values)<=maximum or any(not isinstance(x,str) or not x.strip() or len(x.encode())>12000 for x in values):raise RetrievalError('INPUT_LIMIT','Choose at most20 nonempty bounded text passages')
 return values

class RetrievalRuntime:
 def __init__(self,embedding_path,reranker_path):
  import torch
  from transformers import AutoModel,AutoModelForCausalLM,AutoTokenizer
  torch.set_num_threads(4);torch.manual_seed(0);self.torch=torch
  self.embedding_manifest=verify_snapshot(embedding_path,'embedding');self.reranker_manifest=verify_snapshot(reranker_path,'reranker')
  started=time.monotonic()
  self.embedding_tokenizer=AutoTokenizer.from_pretrained(embedding_path,local_files_only=True,trust_remote_code=False,padding_side='left')
  self.embedding=AutoModel.from_pretrained(embedding_path,local_files_only=True,trust_remote_code=False,use_safetensors=True,dtype=torch.float32,attn_implementation='eager').eval()
  self.reranker_tokenizer=AutoTokenizer.from_pretrained(reranker_path,local_files_only=True,trust_remote_code=False,padding_side='left')
  self.reranker=AutoModelForCausalLM.from_pretrained(reranker_path,local_files_only=True,trust_remote_code=False,use_safetensors=True,dtype=torch.float32,attn_implementation='eager').eval()
  self.prefix_ids=self.reranker_tokenizer.encode(PREFIX,add_special_tokens=False);self.suffix_ids=self.reranker_tokenizer.encode(SUFFIX,add_special_tokens=False)
  self.false_id=self.reranker_tokenizer.convert_tokens_to_ids('no');self.true_id=self.reranker_tokenizer.convert_tokens_to_ids('yes')
  if self.false_id==self.true_id:raise RetrievalError('TOKENIZER_MISMATCH','Reranker yes/no token IDs are invalid')
  self.load_seconds=time.monotonic()-started
 def health(self):
  import importlib.metadata as m
  return {'ready':True,'release_id':RELEASE,'adapter_digest':ADAPTER_DIGEST,'runtime_image_digest':IMAGE.split('@',1)[1],'embedding_model_id':MODELS['embedding']['model_id'],'embedding_revision':MODELS['embedding']['revision'],'embedding_digest':MODELS['embedding']['checkpoint_digest'],'embedding_tokenizer_digest':TOKENIZERS['embedding'],'reranker_model_id':MODELS['reranker']['model_id'],'reranker_revision':MODELS['reranker']['revision'],'reranker_digest':MODELS['reranker']['checkpoint_digest'],'reranker_tokenizer_digest':TOKENIZERS['reranker'],'dimensions':1024,'max_tokens_per_input':2048,'max_batch':20,'load_seconds':self.load_seconds,'runtime_versions':{key:m.version(key) for key in ['torch','transformers','safetensors']},'device':'cpu','qualified':False,'cache':'request-local-only'}
 def embed(self,values,*,query=False,cancelled=lambda:False):
  values=texts(values)
  if type(query) is not bool:raise RetrievalError('INVALID_INPUT','Query instruction flag must be boolean')
  if cancelled():raise InterruptedError('Embedding cancelled before dispatch')
  formatted=[f'Instruct: {TASK}\nQuery:{value}' for value in values] if query else values
  tokenizer=self.embedding_tokenizer;torch=self.torch;started=time.monotonic()
  all_vectors=[];lengths=[]
  for offset in range(0,len(formatted),2):
   if cancelled():raise InterruptedError('Embedding cancelled between bounded batches')
   encoded=tokenizer(formatted[offset:offset+2],padding=True,add_special_tokens=True,return_tensors='pt')
   batch_lengths=encoded['attention_mask'].sum(dim=1).tolist();lengths.extend(batch_lengths)
   if any(length>2048 for length in batch_lengths):raise RetrievalError('TOKEN_LIMIT','An embedding input exceeds the exact2048-token cap')
   with torch.no_grad():
    hidden=self.embedding(**encoded,use_cache=False).last_hidden_state
    all_vectors.append(torch.nn.functional.normalize(hidden[:,-1],p=2,dim=1))
  vectors=torch.cat(all_vectors,dim=0)
  if cancelled():raise InterruptedError('Embedding cancelled before publication')
  if vectors.shape!=(len(values),1024) or not torch.isfinite(vectors).all():raise RetrievalError('INVALID_EMBEDDING','Embedding output shape or values are invalid')
  return {'vectors':vectors.tolist(),'dimensions':1024,'usage':{'input_tokens':sum(lengths),'inputs':len(values)},'completion_seconds':time.monotonic()-started,'provenance':self.health()}
 def rerank(self,query,documents,*,cancelled=lambda:False):
  texts([query],maximum=1);documents=texts(documents);torch=self.torch;tokenizer=self.reranker_tokenizer;started=time.monotonic()
  if cancelled():raise InterruptedError('Reranker cancelled before dispatch')
  pairs=[f'<Instruct>: {TASK}\n<Query>: {query}\n<Document>: {doc}' for doc in documents]
  encoded=tokenizer(pairs,padding=False,add_special_tokens=False,return_attention_mask=False)
  encoded['input_ids']=[self.prefix_ids+row+self.suffix_ids for row in encoded['input_ids']]
  lengths=[len(row) for row in encoded['input_ids']]
  if any(length>2048 for length in lengths):raise RetrievalError('TOKEN_LIMIT','A reranker pair exceeds the exact2048-token cap')
  scores=[]
  for offset in range(0,len(documents),2):
   if cancelled():raise InterruptedError('Reranker cancelled between bounded batches')
   padded=tokenizer.pad({'input_ids':encoded['input_ids'][offset:offset+2]},padding=True,return_tensors='pt')
   with torch.no_grad():
    # Only the final-position logits are required by the model card scorer.
    # Applying the frozen head to that position avoids allocating every
    # sequence-position vocabulary logit on the isolated CPU worker.
    hidden=self.reranker.model(**padded,use_cache=False).last_hidden_state[:,-1,:]
    logits=self.reranker.lm_head(hidden)
    binary=torch.stack([logits[:,self.false_id],logits[:,self.true_id]],dim=1)
    scores.extend(torch.nn.functional.log_softmax(binary,dim=1)[:,1].exp().tolist())
  if cancelled():raise InterruptedError('Reranker cancelled before publication')
  if any(not math.isfinite(score) or not 0<=score<=1 for score in scores):raise RetrievalError('INVALID_SCORE','Reranker returned an invalid score')
  return {'scores':scores,'usage':{'input_tokens':sum(lengths),'pairs':len(documents)},'completion_seconds':time.monotonic()-started,'provenance':self.health()}

class ASRRuntime:
 def __init__(self,path):
  import torch
  from transformers import WhisperFeatureExtractor,WhisperTokenizerFast,WhisperForConditionalGeneration
  torch.set_num_threads(4);self.torch=torch;verify_snapshot(path,'asr');started=time.monotonic()
  self.features=WhisperFeatureExtractor.from_pretrained(path,local_files_only=True)
  self.tokenizer=WhisperTokenizerFast.from_pretrained(path,local_files_only=True)
  self.model=WhisperForConditionalGeneration.from_pretrained(path,local_files_only=True,trust_remote_code=False,use_safetensors=True,dtype=torch.float32).eval();self.load_seconds=time.monotonic()-started
 def health(self):return {'ready':True,'release_id':ASR_RELEASE,'adapter_digest':ADAPTER_DIGEST,'model_id':MODELS['asr']['model_id'],'upstream_revision':MODELS['asr']['revision'],'checkpoint_digest':MODELS['asr']['checkpoint_digest'],'tokenizer_digest':TOKENIZERS['asr'],'runtime_image_digest':IMAGE.split('@',1)[1],'sample_rate':16000,'language':'en','max_duration_seconds':30,'device':'cpu','qualified':False}
 def transcribe(self,samples,*,sample_rate=16000,cancelled=lambda:False):
  import numpy as np
  if sample_rate!=16000 or not isinstance(samples,list) or not 1600<=len(samples)<=480000 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) or abs(x)>1 for x in samples):raise RetrievalError('INVALID_AUDIO','ASR accepts bounded16kHz mono normalized samples only')
  if cancelled():raise InterruptedError('ASR cancelled before dispatch')
  started=time.monotonic();features=self.features(np.asarray(samples,dtype=np.float32),sampling_rate=16000,return_tensors='pt').input_features
  with self.torch.no_grad():tokens=self.model.generate(features,max_new_tokens=256,do_sample=False)
  text=self.tokenizer.batch_decode(tokens,skip_special_tokens=True)[0]
  if cancelled():raise InterruptedError('ASR cancelled before publication')
  return {'text':text,'usage':{'input_samples':len(samples),'input_duration_ms':round(len(samples)/16),'output_tokens':tokens.shape[-1]},'completion_seconds':time.monotonic()-started,'provenance':self.health()}
