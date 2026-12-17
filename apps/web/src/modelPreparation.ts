import type {Capabilities,Capability,ModelPreparation} from '../../../sdk/typescript';
export interface PreparationDraft {
 user_id:string;workspace_id:string;key:string;body:{capability_id:string};profile_id:string;
 created_at_ms:number;id:string|null;state:ModelPreparation['state']|'sending'|'unknown';result:ModelPreparation|null;
}
const profiles:Record<string,string>={'text-qwen35-9b':'qwen35-9b-plain-v1','image-flux-klein-pair-edit':'flux-klein-pair-v1','text-qwen38-27b-64k-bf16':'qwen38-27b-64k-bf16-v1',
 'image-flux-klein':'flux-klein-base-v1','image-flux-klein-edit':'flux-klein-reference-v1','song-acestep15':'acestep15-song-v1','video-kandinsky6-lite':'kandinsky6-lite-video-v1','video-kandinsky-native720':'kandinsky6-native720-v1','video-wan22-performer':'wan22-performer-v1','video-ltx25-audio':'ltx25-audio-v1','video-ltx25':'ltx25-formats-v2','video-wan22':'wan22-ti2v-formats-v2'};
const states=['queued','preparing','ready','failed','uncertain','expired'];
export const preparationKey=(user:string,workspace:string)=>`tulshe:model-preparation:${user}:${workspace}`;
export function canPrepare(capability:Capability|undefined,parameters:Record<string,unknown>={}):boolean {
 if(!capability||capability.available!==false||capability.preparation?.available!==true||profiles[capability.id]!==capability.preparation.profile_id)return false;
 if(['text-qwen35-9b','text-qwen38-27b-64k-bf16'].includes(capability.id)&&Object.keys(parameters).some(key=>key!=='max_output_tokens'))return false;
 return true;
}
export function preparationPending(value:PreparationDraft|null):boolean{return !!value&&['sending','queued','preparing'].includes(value.state);}
export function preparationDeadline(value:PreparationDraft):number {
 const expires=Date.parse(value.result?.expires_at??'');
 return Number.isFinite(expires)&&expires>value.created_at_ms?expires:value.created_at_ms+900000;
}
export function preparationContinuesCreation(group:string,choice:string):boolean{return group==='video'||group==='image'||choice==='auto';}
export function mayStartPreparation(current:PreparationDraft|null,capabilityID:string):boolean {return !current||current.body.capability_id===capabilityID||['ready','failed','expired'].includes(current.state);}
export function newPreparation(capability:Capability,user:string,workspace:string,key:string):PreparationDraft {
 if(!canPrepare(capability)||!user||!workspace||!/^[a-zA-Z0-9_.:-]{16,160}$/.test(key))throw new Error('Preparation scope is unavailable.');
 return {user_id:user,workspace_id:workspace,key,body:{capability_id:capability.id},profile_id:profiles[capability.id],created_at_ms:Date.now(),id:null,state:'sending',result:null};
}
export function restorePreparation(raw:string|null,user:string,workspace:string):PreparationDraft|null {
 try{const value=JSON.parse(raw??'null') as PreparationDraft;
  if(!value||!Number.isSafeInteger(value.created_at_ms)||value.created_at_ms<=0||value.created_at_ms>Date.now()+5000||value.user_id!==user||value.workspace_id!==workspace||!/^[a-zA-Z0-9_.:-]{16,160}$/.test(value.key)||!value.body||Object.keys(value.body).join(',')!=='capability_id'||profiles[value.body.capability_id]!==value.profile_id||!['sending','unknown',...states].includes(value.state)||!(value.id===null||/^prepare_[a-f0-9]{32}$/.test(value.id)))return null;
  return {...value,state:value.state==='sending'?'unknown':value.state};
 }catch{return null;}
}
export function acceptPreparation(original:PreparationDraft,value:ModelPreparation):PreparationDraft {
 if(value.schema_version!=='1.0.0'||value.workspace_id!==original.workspace_id||value.capability_id!==original.body.capability_id||value.profile_id!==original.profile_id||!states.includes(value.state)||!/^prepare_[a-f0-9]{32}$/.test(value.id)||(original.id!==null&&original.id!==value.id)||value.generation_calls!==0||value.credits_reserved!==0)throw new Error('The original model preparation changed. Keep the original request for recovery.');
 return {...original,id:value.id,state:value.state,result:value};
}
export function preparationMessage(value:PreparationDraft|null):string {
 if(!value)return '';
 if(value.state==='queued')return 'Waiting to prepare the requested model. No credits are reserved.';
 if(value.state==='preparing'||value.state==='sending')return 'Preparing the requested model. No credits are reserved.';
 if(value.state==='ready')return 'Preparation finished. Create when the requested model is available.';
 if(value.state==='unknown')return 'The original preparation was not confirmed. Check it using the same request.';
 if(value.state==='uncertain')return 'The original preparation needs operator reconciliation. No credits were reserved.';
 return value.result?.error?.message??'Model preparation ended. Your draft is saved and no credits were reserved.';
}

// Auto and explicit image/video creation share this in-memory intent. Restoring a
// preparation never restores permission to create. Scope/revision include every
// draft edit, ordered uploads, project and the original model selection.
export interface AutoPreparationIntent {generation:number;revision:number;draft:string;choice:string;key:string;capability_id:string;profile_id:string;}
export function autoPreparationCurrent(intent:AutoPreparationIntent,context:{generation:number;revision:number;draft:string;choice:string;capability?:Capability;preparation:PreparationDraft|null;creating:boolean}):boolean {
 const explicitMode=intent.capability_id.startsWith('video-')?'video':intent.capability_id.startsWith('image-')?'image':null;
 return context.creating&&context.choice===intent.choice&&(intent.choice==='auto'||intent.choice===intent.capability_id&&explicitMode!==null&&context.capability?.mode===explicitMode)&&intent.generation===context.generation&&intent.revision===context.revision
  &&context.draft===intent.draft&&context.capability?.id===intent.capability_id
  &&context.preparation?.key===intent.key&&context.preparation.body.capability_id===intent.capability_id&&context.preparation.profile_id===intent.profile_id;
}

export async function refreshPreparationReady(value:PreparationDraft,deps:{catalog:()=>Promise<Capabilities>;current:()=>boolean;apply:(feed:Capabilities)=>void;pause:(milliseconds:number)=>Promise<unknown>}):Promise<boolean>{
 if(value.state!=='ready')return false;
 for(let attempt=0;attempt<4&&deps.current();attempt++){
  const feed=await deps.catalog();if(!deps.current())return false;deps.apply(feed);
  if(feed.capabilities.find(cap=>cap.id===value.body.capability_id)?.available===true)return true;
  if(attempt<3)await deps.pause(750);
 }
 return false;
}
