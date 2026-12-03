import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it,vi} from 'vitest';
import NativeTraining,{NativeTrainingRunEvidence,canResumeNativeTraining,completedNativeTrainingSteps,nativeTrainingAction,nativeTrainingPendingKey,restoreNativeTrainingPending,type NativeTrainingRun} from '../src/NativeTraining';
import {clearAccountStorage,storeAccountValue} from '../src/localPrivacy';

const run=(change:Partial<NativeTrainingRun>={}):NativeTrainingRun=>({id:'nrun_fixture',profile_id:'qwen35-9b-lora',state:'completed',checkpoint_id:'checkpoint_fixture',metrics:{total_steps:2,loss:1.2},can_resume:true,...change});
const pending={key:'original-action-key-123456',kind:'native_training.train',parameters:{profile_id:'qwen35-9b-lora',dataset_id:'ndat_fixture',steps:2,seed:42},workspaceID:'alpha',userID:'alice'};

describe('native training requests and recovery',()=>{
 it('sends original fixture identity without caller rights, namespace, paths or owner claims',()=>{
  expect(nativeTrainingAction('native_training.dataset_fixture',{profile_id:'flux2-klein4b-lora'})).toEqual({kind:'native_training.dataset_fixture',parameters:{profile_id:'flux2-klein4b-lora'}});
  expect(nativeTrainingAction('native_training.train',pending.parameters)).toEqual({kind:'native_training.train',parameters:pending.parameters});
  expect(()=>nativeTrainingAction('native_training.train',{...pending.parameters,workspace_id:'foreign'})).toThrow('declared');
  expect(()=>nativeTrainingAction('native_training.deploy',{release_id:'/tmp/model'})).toThrow('recorded');
  expect(()=>nativeTrainingAction('native_training.deploy',{release_id:'nrel_fixture\n'})).toThrow('recorded');
 });
 it('restores exactly the original key/body only for the same account and workspace',()=>{
  const raw=JSON.stringify(pending),restored=restoreNativeTrainingPending(raw,'alice','alpha');
  expect(restored).toEqual(pending);expect(JSON.stringify(restored)).toBe(raw);
  expect(restoreNativeTrainingPending(raw,'alice','beta')).toBeNull();
  expect(restoreNativeTrainingPending(raw,'bob','alpha')).toBeNull();
  for(const extra of [{key:''},{key:pending.key+'\n'},{kind:'training.verify'},{kind:'toString',parameters:{}},{parameters:{...pending.parameters,seed:41}},{parameters:{...pending.parameters,credentials:'secret'}},{parameters:[]}])expect(restoreNativeTrainingPending(JSON.stringify({...pending,...extra}),'alice','alpha')).toBeNull();
  expect(restoreNativeTrainingPending('{broken','alice','alpha')).toBeNull();
 });
 it('erases native recovery with its account and fences late writes without touching another account',()=>{
  const user='native_training_privacy_owner',key=nativeTrainingPendingKey(user,'alpha'),other=nativeTrainingPendingKey('native_training_other','alpha');
  const values:Record<string,string>={};Object.defineProperties(values,{setItem:{value:(name:string,value:string)=>{values[name]=value;}},getItem:{value:(name:string)=>values[name]??null},removeItem:{value:(name:string)=>{delete values[name];}}});vi.stubGlobal('sessionStorage',values);
  try{
   expect(key).not.toBe(`tulshe:submission:${user}:alpha`);
   expect(key).not.toBe(nativeTrainingPendingKey(user,'beta'));
   storeAccountValue(user,key,JSON.stringify(pending));storeAccountValue('native_training_other',other,'other recorded identity');
   clearAccountStorage(user);storeAccountValue(user,key,'delayed old action');
   expect(Object.keys(values)).toEqual([other]);
  }finally{vi.unstubAllGlobals();}
 });
 it('preserves additional resume steps and explicit pause booleans',()=>{
  expect(nativeTrainingAction('native_training.resume',{run_id:'nrun_fixture',steps:3})).toEqual({kind:'native_training.resume',parameters:{run_id:'nrun_fixture',steps:3}});
  expect(nativeTrainingAction('native_training.pause',{paused:false}).parameters).toEqual({paused:false});
  expect(()=>nativeTrainingAction('native_training.pause',{paused:1})).toThrow('explicit');
 });
});

describe('saved checkpoint evidence',()=>{
 it('adds resume work to the actual prior cursor and refuses overflow, missing proof or an active run',()=>{
  expect(canResumeNativeTraining(run(),2)).toBe(true);expect(canResumeNativeTraining(run(),3)).toBe(false);
  expect(canResumeNativeTraining(run({total_steps:1}),3)).toBe(true);
  for(const change of [{checkpoint_id:null},{can_resume:false},{state:'running'},{metrics:{}},{total_steps:4}])expect(canResumeNativeTraining(run(change),2)).toBe(false);
  expect(completedNativeTrainingSteps(run({metrics:{steps:2}}))).toBe(2);
  expect(completedNativeTrainingSteps(run({metrics:{total_steps:true}}))).toBeNull();
 });
 it('renders actual prior steps, metrics and independent evaluation separately',()=>{
  const html=renderToStaticMarkup(createElement(NativeTrainingRunEvidence,{run:run({evaluation:{independently_recomputed:true,passed:false}})}));
  expect(html).toContain('checkpoint_fixture');expect(html).toContain('Completed optimizer steps: 2');
  expect(html).toContain('Independent evaluation evidence');expect(html).toContain('&quot;passed&quot;: false');
  const unknown=renderToStaticMarkup(createElement(NativeTrainingRunEvidence,{run:run({metrics:{}})}));
  expect(unknown).toContain('Completed optimizer steps: Unknown');expect(unknown).toContain('No independent evaluation is recorded');
 });
 it('keeps the initial operator panel inert and makes fixture and quality limits explicit',()=>{
  const html=renderToStaticMarkup(createElement(NativeTraining,{workspaceID:'alpha',canOperate:false,onError(){}}));
  expect(html).toContain('original CC0 fixtures');expect(html).toContain('A100 devices 0 and 4');expect(html).toContain('excluded');
  expect(html).toContain('Verify current staff identity');expect(html).not.toContain('>Review<');
  expect(html).not.toContain('name="password"');expect(html).not.toContain('type="file"');
 });
});
