export type BootstrapKind='comparison'|'critical'|'qualification';
export type BootstrapProfile={id:string;campaign_id:string;head_epoch:number;limits:{max_credits:number;max_wall_seconds:number;max_storage_bytes:number};preflight_only:true;profile_is_not_admission:true;planned_pairs?:number;planned_cases?:number;coverage_mode?:'partial'|'full'};
export type BootstrapCatalog={schema_version:'ltx-engineering-bootstrap-ui-v1';execution_enabled:boolean;paths:Record<BootstrapKind,{profiles:BootstrapProfile[];scientific_training_admitted:false;quality_qualified:false;release_qualified:false}>;scientific_training_admitted:false;quality_qualified:false;release_qualified:false;limitations:string[]};
export type BootstrapOriginal={userID:string;workspaceID:string;campaignID:string;kind:BootstrapKind;requestID:string;headEpoch:number};
export type BootstrapStatus={id:string;campaign_id:string;head_epoch:number;request_id:string;config_sha256:string;status:string;cancel_requested:boolean;scientific_training_admitted:false;quality_qualified:false;release_qualified:false;observed_coverage?:Record<string,unknown>};
const ID=/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$/,SHA=/^[a-f0-9]{64}$/;
const integer=(v:unknown,min=1,max=2*1024**4)=>typeof v==='number'&&Number.isSafeInteger(v)&&v>=min&&v<=max;
const flags=(v:{scientific_training_admitted:unknown;quality_qualified:unknown;release_qualified:unknown})=>v&&v.scientific_training_admitted===false&&v.quality_qualified===false&&v.release_qualified===false;
export const bootstrapKey=(u:string,w:string,c:string)=>`tulshe:submission:${u}:${w}:engineering-bootstrap:${c}`;
export function restoreBootstrap(raw:string|null,u:string,w:string,c:string):BootstrapOriginal|null{
 try{const v=JSON.parse(raw??'null') as BootstrapOriginal;
  return v&&Object.keys(v).sort().join(',')==='campaignID,headEpoch,kind,requestID,userID,workspaceID'&&v.userID===u&&v.workspaceID===w&&v.campaignID===c&&['comparison','critical','qualification'].includes(v.kind)&&ID.test(v.requestID)&&integer(v.headEpoch)?v:null;
 }catch{return null;}
}
export function validateBootstrapCatalog(v:BootstrapCatalog):BootstrapCatalog{
 if(!v||v.schema_version!=='ltx-engineering-bootstrap-ui-v1'||!flags(v)||typeof v.execution_enabled!=='boolean'||!Array.isArray(v.limitations)||!v.limitations.length||v.limitations.some(s=>typeof s!=='string'||s.length>2000))throw Error('The engineering catalog cannot be verified.');
 for(const k of ['comparison','critical','qualification']as BootstrapKind[]){const path=v.paths?.[k];
  if(!path||!flags(path)||!Array.isArray(path.profiles)||path.profiles.length>32||new Set(path.profiles.map(p=>p.id)).size!==path.profiles.length)throw Error('The engineering catalog cannot be verified.');
  for(const p of path.profiles)if(!p||!ID.test(p.id)||!ID.test(p.campaign_id)||!integer(p.head_epoch)||p.preflight_only!==true||p.profile_is_not_admission!==true||!p.limits||!integer(p.limits.max_credits,1,100000000)||!integer(p.limits.max_wall_seconds,1,604800)||!integer(p.limits.max_storage_bytes)||k==='comparison'&&(!integer(p.planned_pairs,1,9600)||!['partial','full'].includes(p.coverage_mode??''))||k==='critical'&&p.planned_cases!==1||k==='qualification'&&!integer(p.planned_pairs,1,2000))throw Error('An engineering profile cannot be verified.');
 }
 return v;
}
export function validateBootstrapStatus(v:BootstrapStatus,o:BootstrapOriginal):BootstrapStatus{
 const states=o.kind!=='critical'?['queued','running','completed','incomplete','uncertain','cancelled']:['pending','claimed','scanning','input_allowed','preparing','running','completed','input_blocked','failed','unknown'];
 const expected=o.kind==='comparison'?'ltx-comparison-engineering-bootstrap-v1-status':o.kind==='qualification'?'ltx-qualification-native-enrollment-v1-status':'ltx-whole-critical-engineering-v1-status';
 if(!v||(v as BootstrapStatus&{schema_version:string}).schema_version!==expected||!flags(v)||!ID.test(v.id)||!SHA.test(v.config_sha256)||v.campaign_id!==o.campaignID||v.head_epoch!==o.headEpoch||v.request_id!==o.requestID||!states.includes(v.status)||typeof v.cancel_requested!=='boolean'||o.kind==='qualification'&&(v as BootstrapStatus&{qualified_metric_issued:boolean}).qualified_metric_issued!==false)throw Error('The engineering response does not match the original request. Another submission remains blocked.');
 return v;
}
export function bootstrapActive(v:BootstrapStatus){return ['queued','running','pending','claimed','scanning','input_allowed','preparing'].includes(v.status)&&!v.cancel_requested;}
export function canChooseNextBootstrap(v:BootstrapStatus){return ['completed','cancelled','input_blocked'].includes(v.status);}
