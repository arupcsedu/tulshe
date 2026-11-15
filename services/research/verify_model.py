"""Explicit new actual model/Wikipedia qualification run on public fixtures only."""
import argparse,json,os,re,time
from pathlib import Path
from .model import run_model_research,component_pins

def main(run_id,output,deep=False):
 if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',run_id):raise ValueError('Choose a new bounded explicit qualification run ID')
 root=Path(__file__).resolve().parents[2];private=root/'.data/research-qualification';private.mkdir(parents=True,exist_ok=True)
 # This marker is never reused or automatically retried after uncertainty.
 marker=private/(run_id+'.json');fd=os.open(marker,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as file:json.dump({'run_id':run_id,'state':'admitted','pins':component_pins()},file)
 dest=Path(output);dest.mkdir(parents=True,exist_ok=True);records=[]
 examples=[('How do solar panels generate electricity?','research_brief',1,2),('What is the capital city of France and where is it located?','research_brief',1,2)]
 if deep:examples.append(('Explain photovoltaic solar power: electricity generation, storage, grid connection, environmental impacts and comparison with solar thermal energy.','deep_research',4,20))
 for i,(question,mode,searches,pages) in enumerate(examples):
  counts={};caps={'search':searches,'page':pages,'evidence_unit':32000 if mode=='deep_research' else 12000,'embedding_input':21,'rerank_pair':20};checkpoints={}
  def reserve(kind,units=1):
   if counts.get(kind,0)+units>caps[kind]:return False
   counts[kind]=counts.get(kind,0)+units;return True
  def intent(stage,request_hash,pins):
   if stage in checkpoints:raise RuntimeError('This explicit qualification never re-dispatches an existing stage')
   checkpoints[stage]={'state':'dispatching','request_hash':request_hash,'pins':pins};return {'state':'new'}
  def complete(stage,request_hash,pins,result,usage):
   checkpoints[stage].update(state='completed',usage=usage)
   marker.write_text(json.dumps({'run_id':run_id,'state':'running','fixture':i,'checkpoints':checkpoints}))
  started=time.monotonic();report=run_model_research(question,mode,limits={'max_searches':searches,'max_pages':pages},job_id=f'research-qual-{run_id}-{i}',workspace_id='research-qualification',tool_reserve=reserve,model_intent=intent,model_result=complete)
  record={'fixture_id':f'public-question-{i}','question':question,'wall_seconds':time.monotonic()-started,'tool_attempts':counts,'report':report,'checkpoint_states':{key:value['state'] for key,value in checkpoints.items()}}
  records.append(record);(dest/f'model-smoke-{i}.json').write_text(json.dumps(record,indent=2)+'\n')
  print(json.dumps({'fixture_id':record['fixture_id'],'coverage':report['coverage'],'findings':len(report['claims']),'sources':len(report['sources']),'tool_attempts':counts,'wall_seconds':record['wall_seconds']}),flush=True)
 result={'run_id':run_id,'profile':'research-staging','admitted':len(records),'successful_verified_reports':sum(bool(row['report']['claims']) for row in records),'full_reports':sum(row['report']['coverage']=='complete' for row in records),'partial_reports':sum(row['report']['coverage']=='partial' for row in records),
   'paid_upstream_calls':0,'human_audited':False,'qualified':False,'limitations':'Small public narrow Wikipedia question set, automated exact-quote checks only; no general-web, full-coverage, human support/coverage or load qualification.','records':records}
 (dest/'model-smoke.json').write_text(json.dumps(result,indent=2)+'\n');marker.write_text(json.dumps({'run_id':run_id,'state':'finished','admitted':len(records)}))

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--run-id',required=True);parser.add_argument('--output',default=str(Path(__file__).with_name('evidence')));parser.add_argument('--deep',action='store_true');args=parser.parse_args();main(args.run_id,args.output,args.deep)
