export type CutoverPhase='prepared'|'cutover'|'rolled_back';
export interface CutoverStatus {schema_version:'local-asset-key-cutover-v1';operation_id:string;state:CutoverPhase|'not_prepared';retained_originals:true;retirement_ready:false;managed_kms_qualified:false;production_eligible:false;historical_status_only?:boolean;recovered_commit?:boolean;rollback_request_key?:string}
export interface CutoverIntent {version:1;userID:string;workspaceID:string;operationID:string;phase:CutoverPhase;key:string}
const identifier=/^[A-Za-z0-9_-]{1,64}$/;
const uuid4=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
export const operationID=(value:string)=>identifier.test(value);
export const storageKey=(userID:string,workspaceID:string)=>`tulshe:key-cutover:${userID}:${workspaceID}`;
export function pendingIntent(raw:string|null,userID:string,workspaceID:string):CutoverIntent|null{
 if(raw===null)return null;
 const value:unknown=JSON.parse(raw);
 if(!value||typeof value!=='object')throw new Error('The saved key operation identity is invalid. Preserve it for reconciliation.');
 const p=value as Record<string,unknown>;
 if(Object.keys(p).sort().join(',')!=='key,operationID,phase,userID,version,workspaceID'||p.version!==1||p.userID!==userID||p.workspaceID!==workspaceID||typeof p.operationID!=='string'||!operationID(p.operationID)||typeof p.key!=='string'||!uuid4.test(p.key)||!['prepared','cutover','rolled_back'].includes(String(p.phase)))throw new Error('The saved key operation identity is invalid. Preserve it for reconciliation.');
 return p as unknown as CutoverIntent;
}
export function statusFor(value:CutoverStatus,id:string):CutoverStatus{
 if(value.schema_version!=='local-asset-key-cutover-v1'||value.operation_id!==id||!['not_prepared','prepared','cutover','rolled_back'].includes(value.state)||value.retained_originals!==true||value.retirement_ready!==false||value.managed_kms_qualified!==false||value.production_eligible!==false||(value.rollback_request_key!==undefined&&!uuid4.test(value.rollback_request_key)))throw new Error('The key operation response changed identity or qualification. Keep the original request.');
 return value;
}
export function nextPhase(state:CutoverStatus['state']):CutoverPhase|null{return state==='not_prepared'?'prepared':state==='prepared'?'cutover':state==='cutover'?'rolled_back':null;}
export function createIntent(userID:string,workspaceID:string,id:string,phase:CutoverPhase,status:CutoverStatus|null,random:()=>string):CutoverIntent{
 if(!operationID(id))throw new Error('Choose a configured operation ID.');
 const key=phase==='rolled_back'&&status?.rollback_request_key?statusFor(status,id).rollback_request_key!:random();
 if(!uuid4.test(key))throw new Error('The original request identity is invalid.');
 return{version:1,userID,workspaceID,operationID:id,phase,key};
}
export async function dispatchIntent(intent:CutoverIntent,dependencies:{persist:(value:CutoverIntent)=>void;read:()=>CutoverIntent|null;current:()=>boolean;send:(value:CutoverIntent)=>Promise<CutoverStatus>;clear:()=>void}):Promise<CutoverStatus|null>{
 if(!dependencies.current())return null;
 dependencies.persist(intent);
 const stored=dependencies.read();
 if(!stored||JSON.stringify(stored)!==JSON.stringify(intent))throw new Error('The original key operation could not be saved. No request was sent.');
 if(!dependencies.current())return null;
 const result=statusFor(await dependencies.send(intent),intent.operationID);
 if(result.state!==intent.phase)throw new Error('The key operation phase is unconfirmed. Keep the original request.');
 if(!dependencies.current())return null;
 dependencies.clear();return result;
}
