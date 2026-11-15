"""Actual CPU low-rank supervised training and signed local release mechanics.

The model is a deliberately tiny frozen bigram text model plus a trainable rank-4
adapter. This is real optimization, not a simulated training state transition.
It qualifies mechanics only, not a customer-facing model or language capability.
"""
from __future__ import annotations
import argparse
import hashlib
import hmac
import json
import math
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

class TrainingError(ValueError):
    def __init__(self,code,message):self.code=code;super().__init__(message)
def packed(value):return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()
def file_digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def _now():return datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
def write_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+".tmp");temp.write_bytes(packed(value)+b"\n");os.replace(temp,path)
def tuple_tree(value):return tuple(tuple_tree(x) for x in value) if isinstance(value,list) else value

def check_dataset(manifest):
    for key in ["dataset_id","version","license","provenance","purpose","rights_approved","consent_required","region","retention","workspace_namespace","train","evaluation"]:
        if key not in manifest:raise TrainingError("DATA_MANIFEST","Missing required training manifest field")
    if manifest["purpose"]!="training" or manifest["rights_approved"] is not True or manifest.get("revoked") is True or not manifest["license"]:raise TrainingError("RIGHTS_DENIED","Dataset rights or training purpose is not approved")
    if manifest["consent_required"] and manifest.get("consent_granted") is not True:raise TrainingError("CONSENT_REQUIRED","Purpose-specific training consent is required")
    train=manifest["train"];evaluation=manifest["evaluation"]
    if not isinstance(train,list) or not isinstance(evaluation,list) or not train or not evaluation or any(not isinstance(x,str) or not x for x in train+evaluation):raise TrainingError("EMPTY_DATASET","Nonempty text splits are required")
    train_sequences=[tuple(tokens(text)) for text in train]
    eval_sequences=[tuple(tokens(text)) for text in evaluation]
    if len(set(train_sequences))!=len(train) or len(set(eval_sequences))!=len(evaluation) or set(train_sequences)&set(eval_sequences):raise TrainingError("SPLIT_LEAKAGE","Dataset must be deduplicated and evaluation must be disjoint")
    if manifest["workspace_namespace"]!="public-synthetic":raise TrainingError("UNQUALIFIED_PRIVATE_DATA","CPU fixture training accepts public synthetic data only")

def tokens(text):return re.findall(r"[\w]+|[^\w\s]",text.lower())
def _softmax(values):
    maximum=max(values);exps=[math.exp(value-maximum) for value in values];total=sum(exps);return [value/total for value in exps]

class TinyLoRA:
    model_id="tulshe-tiny-bigram-v1"
    def __init__(self,vocab:list[str],rank:int=4,seed:int=17):
        if not 1<=rank<=8 or len(vocab)>128:raise TrainingError("ADAPTER_LIMIT","Tiny adapter shape exceeds fixture limits")
        self.vocab=vocab;self.index={word:i for i,word in enumerate(vocab)};self.rank=rank
        rng=random.Random(seed);n=len(vocab)
        self.base=[[rng.uniform(-0.05,0.05) for _ in range(n)] for _ in range(n)]
        self.a=[[rng.uniform(-0.1,0.1) for _ in range(rank)] for _ in range(n)]
        self.b=[[0.0 for _ in range(n)] for _ in range(rank)]
    def pairs(self,texts):
        out=[]
        for text in texts:
            encoded=[self.index[word] for word in tokens(text)]
            out.extend(zip(encoded,encoded[1:]))
        return out
    def probabilities(self,x):return _softmax([self.base[x][y]+sum(self.a[x][k]*self.b[k][y] for k in range(self.rank)) for y in range(len(self.vocab))])
    def update(self,x,y,learning_rate):
        grad=self.probabilities(x);grad[y]-=1.0
        # Gradients use the same pre-update weights for both low-rank factors.
        da=[sum(grad[j]*self.b[k][j] for j in range(len(self.vocab))) for k in range(self.rank)]
        for k in range(self.rank):
            for j in range(len(self.vocab)):self.b[k][j]-=learning_rate*self.a[x][k]*grad[j]
        for k in range(self.rank):self.a[x][k]-=learning_rate*da[k]
    def evaluate(self,pairs):
        losses=[];correct=0
        for x,y in pairs:
            probs=self.probabilities(x);losses.append(-math.log(max(probs[y],1e-15)));correct+=max(range(len(probs)),key=probs.__getitem__)==y
        loss=sum(losses)/len(losses)
        return {"loss":loss,"perplexity":math.exp(loss),"next_token_accuracy":correct/len(pairs),"samples":len(pairs)}
    def dump(self):return {"model_id":self.model_id,"vocab":self.vocab,"rank":self.rank,"base":self.base,"a":self.a,"b":self.b}
    @classmethod
    def load(cls,payload):
        if payload.get("model_id")!=cls.model_id:raise TrainingError("BASE_INCOMPATIBLE","Adapter base model is incompatible")
        model=cls(payload["vocab"],payload["rank"])
        n=len(model.vocab)
        if len(payload["base"])!=n or any(len(row)!=n for row in payload["base"]) or len(payload["a"])!=n or any(len(row)!=model.rank for row in payload["a"]) or len(payload["b"])!=model.rank or any(len(row)!=n for row in payload["b"]):raise TrainingError("CORRUPT_ARTIFACT","Checkpoint tensor dimensions are invalid")
        if payload["base"] != model.base:
            raise TrainingError("BASE_INCOMPATIBLE","The frozen base checkpoint was modified")
        for key in ["base","a","b"]:
            if any(not isinstance(x,(int,float)) or not math.isfinite(x) for row in payload[key] for x in row):raise TrainingError("CORRUPT_ARTIFACT","Checkpoint contains nonfinite weights")
            setattr(model,key,payload[key])
        return model

def train(manifest_path:Path|str,output_dir:Path|str,*,steps:int=1200,resume:Path|str|None=None,seed:int=31,learning_rate:float=0.15,max_wall_seconds:float=10.0,cancelled:Callable[[],bool]=lambda:False):
    manifest=json.loads(Path(manifest_path).read_text());check_dataset(manifest)
    if isinstance(steps,bool) or not isinstance(steps,int) or not 0<=steps<=10000:raise TrainingError("TRAINING_BUDGET","Steps exceed the admitted CPU fixture budget")
    if not 0<learning_rate<=1 or not 0<max_wall_seconds<=60:raise TrainingError("TRAINING_BUDGET","Learning-rate or time cap is invalid")
    output_dir=Path(output_dir);output_dir.mkdir(parents=True,exist_ok=True)
    fingerprint=digest(manifest);rng=random.Random(seed);cursor=0
    if resume:
        checkpoint=json.loads(Path(resume).read_text())
        if checkpoint.get("dataset_digest")!=fingerprint:raise TrainingError("DATASET_CHANGED","Resume requires the same rights-approved dataset")
        if checkpoint.get("checkpoint_digest")!=digest({k:v for k,v in checkpoint.items() if k!="checkpoint_digest"}):raise TrainingError("CORRUPT_ARTIFACT","Checkpoint integrity check failed")
        model=TinyLoRA.load(checkpoint["model"]);rng.setstate(tuple_tree(checkpoint["rng_state"]));cursor=checkpoint["data_cursor"]
        if checkpoint["optimizer"]["learning_rate"]!=learning_rate:raise TrainingError("OPTIMIZER_CHANGED","Exact resume requires the same optimizer")
    else:
        vocab=sorted({word for text in manifest["train"]+manifest["evaluation"] for word in tokens(text)})
        model=TinyLoRA(vocab)
    train_pairs=model.pairs(manifest["train"]);eval_pairs=model.pairs(manifest["evaluation"])
    before=model.evaluate(eval_pairs);started=time.monotonic();state="completed";executed=0
    for _ in range(steps):
        if cancelled():state="cancelled";break
        if time.monotonic()-started>=max_wall_seconds:state="stopped_budget";break
        x,y=train_pairs[rng.randrange(len(train_pairs))];model.update(x,y,learning_rate);cursor+=1;executed+=1
    checkpoint={"schema_version":"1.0.0","model":model.dump(),"dataset_id":manifest["dataset_id"],"dataset_digest":fingerprint,"dataset_manifest":manifest,"optimizer":{"name":"sgd","learning_rate":learning_rate,"step":cursor},"rng_state":rng.getstate(),"data_cursor":cursor,"state":state,"environment_profile":"cpu-training","gpu_seconds":0,"money_minor":0}
    checkpoint["checkpoint_digest"]=digest(checkpoint)
    checkpoint_path=output_dir/"checkpoint.json";write_json(checkpoint_path,checkpoint)
    metrics={"schema_version":"1.0.0","state":state,"model_id":model.model_id,"dataset_digest":fingerprint,"checkpoint_digest":checkpoint["checkpoint_digest"],"artifact_sha256":file_digest(checkpoint_path),"before":before,"after":model.evaluate(eval_pairs),"steps":executed,"total_steps":cursor,"wall_seconds":time.monotonic()-started,"gpu_seconds":0,"money_minor":0,"profile":"cpu-training","production_quality_qualified":False}
    write_json(output_dir/"metrics.json",metrics)
    return {"checkpoint_path":str(checkpoint_path),"metrics_path":str(output_dir/"metrics.json"),"metrics":metrics}

class Registry:
    """Signed immutable local artifacts; routing and job pins are separate values."""
    def __init__(self,root:Path|str):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
        key=self.root/".signing-key"
        try:
            fd=os.open(key,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"wb") as file:file.write(os.urandom(32))
        except FileExistsError:pass
        self.key=key.read_bytes()
        if len(self.key)!=32:raise TrainingError("SIGNING_KEY","Registry signing key is invalid")
    def _sign(self,payload):return hmac.new(self.key,packed(payload),hashlib.sha256).hexdigest()
    def state(self):
        path=self.root/"routing.json"
        return json.loads(path.read_text()) if path.exists() else {"current":None,"previous":None,"canary":None,"percentage":0,"paused":False,"retired":[]}
    def _release_path(self,release_id):
        if not isinstance(release_id,str) or not re.fullmatch(r"tiny-release-[0-9a-f]{16}",release_id):raise TrainingError("INVALID_RELEASE","Release identifier is invalid")
        return self.root/"releases"/release_id
    def register(self,checkpoint_path:Path|str,metrics_path:Path|str,*,license_name:str="CC0-1.0"):
        checkpoint=json.loads(Path(checkpoint_path).read_text());metrics=json.loads(Path(metrics_path).read_text())
        model=TinyLoRA.load(checkpoint["model"])
        data=checkpoint.get("dataset_manifest",{})
        check_dataset(data)
        if checkpoint.get("dataset_digest")!=digest(data) or license_name!=data["license"]:
            raise TrainingError("RIGHTS_DENIED","Candidate must match its original approved data manifest and license")
        evaluated=model.evaluate(model.pairs(data["evaluation"]))
        if any(not math.isclose(metrics.get("after",{}).get(key,float("nan")),value,rel_tol=1e-12,abs_tol=1e-12) for key,value in evaluated.items()):
            raise TrainingError("EVAL_MISMATCH","Candidate metrics do not match independently recomputed evaluation")
        actual=digest({k:v for k,v in checkpoint.items() if k!="checkpoint_digest"})
        if actual!=checkpoint.get("checkpoint_digest") or metrics.get("checkpoint_digest")!=actual or metrics.get("artifact_sha256")!=file_digest(checkpoint_path):raise TrainingError("CORRUPT_ARTIFACT","Candidate hashes do not match the evaluated checkpoint")
        if checkpoint["state"]!="completed" or metrics["state"]!="completed":raise TrainingError("INCOMPLETE_TRAINING","Only a completed candidate may register")
        if not license_name:raise TrainingError("RIGHTS_DENIED","A named license is required")
        release_id="tiny-release-"+actual[:16];target=self._release_path(release_id)
        if target.exists():self.load(release_id);return release_id
        target.mkdir(parents=True)
        write_json(target/"checkpoint.json",checkpoint);write_json(target/"evaluation.json",metrics)
        manifest={"schema_version":"1.0.0","release_id":release_id,"model_id":TinyLoRA.model_id,"checkpoint_digest":file_digest(target/"checkpoint.json"),"tokenizer_digest":digest(checkpoint["model"]["vocab"]),"template_digest":digest("lowercase-word-punctuation-bigram-v1"),"engine":"tiny-python-reference","engine_image_digest":"local-source:"+file_digest(__file__),"precision":"float64","capabilities":["synthetic-next-token"],"regions":["us"],"license":license_name,"license_reviewed":True,"runtime_qualified":False,"quality_qualified":False,"tenant_namespace":"public-synthetic","adapter_digest":digest({"a":checkpoint["model"]["a"],"b":checkpoint["model"]["b"]}),"evaluation_digest":file_digest(target/"evaluation.json"),"rollback_release_id":self.state()["current"],"created_at":_now(),"profile":"cpu-training","production_eligible":False}
        manifest["signature"]=self._sign(manifest);write_json(target/"manifest.json",manifest)
        return release_id
    def load(self,release_id,*,workspace_namespace="public-synthetic",allow_retired=False):
        target=self._release_path(release_id)
        try:manifest=json.loads((target/"manifest.json").read_text())
        except FileNotFoundError:raise TrainingError("MISSING_RELEASE","Release is not registered")
        signature=manifest.get("signature","");unsigned={k:v for k,v in manifest.items() if k!="signature"}
        if not hmac.compare_digest(self._sign(unsigned),signature):raise TrainingError("UNSIGNED_ARTIFACT","Release signature is invalid")
        if manifest["tenant_namespace"] not in ["public-synthetic",workspace_namespace]:raise TrainingError("TENANT_DENIED","Private adapter belongs to another workspace")
        if not allow_retired and release_id in self.state()["retired"]:raise TrainingError("RELEASE_RETIRED","Rights-withdrawn release cannot serve new or pinned work")
        if manifest["checkpoint_digest"]!=file_digest(target/"checkpoint.json") or manifest["evaluation_digest"]!=file_digest(target/"evaluation.json"):raise TrainingError("CORRUPT_ARTIFACT","Registered immutable artifact was changed")
        return {"manifest":manifest,"model":TinyLoRA.load(json.loads((target/"checkpoint.json").read_text())["model"]),"evaluation":json.loads((target/"evaluation.json").read_text())}
    def promote(self,release_id,*,percentage:int=100,approved:bool=False,warm:bool=False):
        if percentage not in [1,5,25,50,100] or approved is not True or warm is not True:raise TrainingError("PROMOTION_DENIED","Approved warmed candidate and allowed canary stage are required")
        candidate=self.load(release_id);evaluation=candidate["evaluation"];state=self.state()
        if state["paused"]:raise TrainingError("ROLLOUT_PAUSED","Rollout must be resumed explicitly")
        after=evaluation["after"]
        if after["samples"]<8 or after["next_token_accuracy"]<0.50 or not math.isfinite(after["loss"]):raise TrainingError("EVAL_REGRESSION","Candidate fails the tiny held-out quality gate")
        if state["current"]:
            incumbent=self.load(state["current"])
            if after["loss"]>incumbent["evaluation"]["after"]["loss"]+0.02:raise TrainingError("EVAL_REGRESSION","Candidate loses to the pinned incumbent")
        if percentage<100:
            stages=[0,1,5,25,50,100];prior=state["percentage"] if state["canary"]==release_id else 0
            if stages.index(percentage)!=stages.index(prior)+1:raise TrainingError("CANARY_ORDER","Canary stages must advance in order")
            state.update(canary=release_id,percentage=percentage)
        else:
            if state["current"] and (state["canary"]!=release_id or state["percentage"]!=50):raise TrainingError("CANARY_ORDER","Existing routes require a complete staged canary")
            state.update(previous=state["current"],current=release_id,canary=None,percentage=0)
        write_json(self.root/"routing.json",state);return state
    def pin(self,*,workspace_namespace="public-synthetic"):
        release_id=self.state()["current"]
        if not release_id:raise TrainingError("NO_RELEASE","No active local release")
        self.load(release_id,workspace_namespace=workspace_namespace);return {"release_id":release_id,"profile":"cpu-training"}
    def rollback(self,*,approved:bool=False):
        state=self.state()
        if approved is not True or not state["previous"]:raise TrainingError("ROLLBACK_DENIED","An approved previous release is required")
        self.load(state["previous"]);state.update(current=state["previous"],previous=state["current"],canary=None,percentage=0,paused=False)
        write_json(self.root/"routing.json",state);return state
    def pause(self,paused=True):
        state=self.state();state["paused"]=bool(paused);write_json(self.root/"routing.json",state);return state
    def retire(self,release_id):
        self.load(release_id,allow_retired=True);state=self.state();state["retired"]=sorted(set(state["retired"]+[release_id]));write_json(self.root/"routing.json",state)


def smoke(root:Path):
    data=Path(__file__).with_name("fixtures")/"dataset.json"
    first=train(data,root/"first",steps=1800)
    resumed_a=train(data,root/"resume-a",steps=80)
    resumed_b=train(data,root/"resume-b",steps=1720,resume=resumed_a["checkpoint_path"])
    model_a=json.loads(Path(first["checkpoint_path"]).read_text())["model"]
    model_b=json.loads(Path(resumed_b["checkpoint_path"]).read_text())["model"]
    if model_a!=model_b:raise TrainingError("RESUME_MISMATCH","Exact resume produced different weights")
    registry=Registry(root/"registry");initial=registry.register(first["checkpoint_path"],first["metrics_path"])
    registry.promote(initial,approved=True,warm=True);pin=registry.pin()
    candidate=train(data,root/"candidate",steps=1000,resume=first["checkpoint_path"])
    release=registry.register(candidate["checkpoint_path"],candidate["metrics_path"])
    for pct in [1,5,25,50,100]:registry.promote(release,percentage=pct,approved=True,warm=True)
    registry.rollback(approved=True)
    assert pin["release_id"]==initial and registry.pin()["release_id"]==initial
    result={"status":"pass","profile":"cpu-training","real_optimization":True,"resume_equal":True,"first_release":initial,"candidate_release":release,"rollback_release":registry.pin()["release_id"],"training_metrics":first["metrics"],"production_eligible":False}
    write_json(root/"smoke-result.json",result);return result

def main():
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest="command",required=True)
    s=sub.add_parser("smoke");s.add_argument("--root",type=Path,required=True)
    t=sub.add_parser("train");t.add_argument("--dataset",type=Path,default=Path(__file__).with_name("fixtures")/"dataset.json");t.add_argument("--output",type=Path,required=True);t.add_argument("--steps",type=int,default=1200);t.add_argument("--resume",type=Path)
    args=parser.parse_args();result=smoke(args.root) if args.command=="smoke" else train(args.dataset,args.output,steps=args.steps,resume=args.resume)
    print(json.dumps(result,indent=2))
if __name__=="__main__":main()
