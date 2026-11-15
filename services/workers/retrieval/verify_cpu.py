"""Small reproducible actual CPU model smoke; not human quality qualification."""
import argparse,hashlib,json,re,subprocess,time
from pathlib import Path
from . import client
from .pins import MODELS,RELEASE,ASR_RELEASE,IMAGE,TOKENIZERS

def normalized(value):return re.findall(r"[a-z]+",value.casefold())
def word_error_rate(reference,hypothesis):
 a=normalized(reference);b=normalized(hypothesis);row=list(range(len(b)+1))
 for i,x in enumerate(a,1):
  following=[i]
  for j,y in enumerate(b,1):following.append(min(following[-1]+1,row[j]+1,row[j-1]+(x!=y)))
  row=following
 return row[-1]/max(len(a),1)
def main(output):
 root=Path(__file__).resolve().parents[3];dest=Path(output);dest.mkdir(parents=True,exist_ok=True);records=[]
 examples=[('What is the capital of France?',['Paris is the capital and most populous city of France.','Whales are marine mammals living in the ocean.']),('How do solar panels generate electricity?',['Photovoltaic cells convert light into electricity.','The polar bear lives in the Arctic region.'])]
 for i,(query,docs) in enumerate(examples):
  before=time.monotonic();q=client.embed([query],query=True,workspace_id='research-qualification',request_id=f'retrieval-cpu-query-{i}')
  d=client.embed(docs,workspace_id='research-qualification',request_id=f'retrieval-cpu-docs-{i}')
  r=client.rerank(query,docs,workspace_id='research-qualification',request_id=f'retrieval-cpu-rerank-{i}')
  cosines=[sum(a*b for a,b in zip(q['vectors'][0],v)) for v in d['vectors']]
  records.append({'fixture_id':'public-fact-'+str(i),'expected_relevant_index':0,'embedding_cosines':cosines,'reranker_scores':r['scores'],'passed':cosines[0]>cosines[1] and r['scores'][0]>r['scores'][1],
    'usage':{'query':q['usage'],'documents':d['usage'],'reranker':r['usage']},'wall_seconds':time.monotonic()-before})
 asr=[];ffmpeg=root/'.tools/ffmpeg-7.0.2-amd64-static/ffmpeg'
 samples=[(root/'.data/speech-runtime/smoke-0.wav','Welcome to Tulshe. This original speech is generated locally.'),(root/'.data/speech-runtime/smoke-1.wav','The library opens at nine. Please return your books on Friday.')]
 music=root/'services/workers/media/native/evidence/music/gpu-smoke.json'
 if music.is_file():
  record=json.loads(music.read_text())['records'][1];lyrics=' '.join(re.sub(r'\[[^]]+\]','',record['lyrics']).split())
  samples.append((root/'.data/music-runtime/smoke-1.wav',lyrics))
 for i,(path,reference) in enumerate(samples):
  if not path.is_file():continue
  converted=subprocess.run([str(ffmpeg),'-v','error','-i',str(path),'-t','30','-ar','16000','-ac','1','-c:a','pcm_s16le','-f','wav','pipe:1'],check=True,capture_output=True).stdout
  # FFmpeg streaming WAV uses unknown frame length. Canonicalize the actual
  # bounded PCM payload with Python's WAV writer before sending the service.
  import io,wave
  with wave.open(io.BytesIO(converted),'rb') as wav:raw=wav.readframes(480000)
  buffer=io.BytesIO()
  with wave.open(buffer,'wb') as wav:wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000);wav.writeframes(raw)
  result=client.transcribe(buffer.getvalue(),workspace_id='research-qualification',request_id=f'asr-cpu-smoke-{i}')
  asr.append({'fixture_id':'synthetic-tts-'+str(i) if i<2 else 'synthetic-original-song','input_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'reference':reference,'transcript':result['text'],
    'normalized_word_error_rate':word_error_rate(reference,result['text']),'usage':result['usage'],'completion_seconds':result['completion_seconds'],'provenance':result['provenance']})
 result={'profile':'isolated-cpu-staging','models':MODELS,'tokenizer_digests':TOKENIZERS,'retrieval_release_id':RELEASE,'asr_release_id':ASR_RELEASE,'runtime_image':IMAGE,'runtime':client.status(),
  'retrieval_records':records,'retrieval_passed':sum(row['passed'] for row in records),'asr_records':asr,'paid_upstream_calls':0,'qualified':False,
  'limits':'Two hand-authored relevance pairs and synthetic native TTS/music samples. Automatic transcript comparison only; no human, native-speaker, general-domain or production qualification.'}
 (dest/'cpu-smoke.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'retrieval_passed':result['retrieval_passed'],'retrieval_total':len(records),'asr':[{'fixture_id':r['fixture_id'],'transcript':r['transcript'],'wer':r['normalized_word_error_rate']} for r in asr],'evidence':str(dest/'cpu-smoke.json')},indent=2))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--output',default=str(Path(__file__).with_name('evidence')));args=p.parse_args();main(args.output)
