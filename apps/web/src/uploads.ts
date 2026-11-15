import {request,requestContext,apiURL,APIError} from './api';
import {storeAccountValue} from './localPrivacy';
import type {Asset,Capabilities,UploadReservation,UploadParts,PartURL,PendingUploadList} from '../../../sdk/typescript';
export interface PendingLocalUpload {userID:string;workspaceID:string;reservation:UploadReservation}
const prefix='tulshe:upload:';
const activeTransfers=new Map<string,AbortController>();const cancelled=new Set<string>();const paused=new Set<string>();
const aborted=()=>new APIError(410,'upload_aborted','Upload cancelled. Your prompt is preserved.');
function storageKey(value:PendingLocalUpload){return `${prefix}${value.userID}:${value.workspaceID}:${value.reservation.asset.id}`;}
function signalChange(){window.dispatchEvent(new Event('tulshe:uploads'));}
export function activeUploadIDs(){return [...activeTransfers.keys()];}
export function pauseUpload(id:string){if(activeTransfers.has(id)){paused.add(id);activeTransfers.get(id)?.abort();signalChange();}}
if(typeof window!=='undefined'){window.addEventListener('offline',()=>{for(const id of activeTransfers.keys())pauseUpload(id);});window.addEventListener('tulshe:context',()=>{for(const id of activeTransfers.keys())pauseUpload(id);});}
function store(value:PendingLocalUpload){storeAccountValue(value.userID,storageKey(value),JSON.stringify(value),{workspaceID:value.workspaceID,projectID:value.reservation.asset.project_id});signalChange();}
function remove(value:PendingLocalUpload){sessionStorage.removeItem(storageKey(value));signalChange();}
function sameContext(expected:ReturnType<typeof requestContext>){const current=requestContext();return !!expected.userID&&current.userID===expected.userID&&current.workspaceID===expected.workspaceID;}
function assertContext(expected:ReturnType<typeof requestContext>){if(!sameContext(expected))throw new APIError(409,'upload_scope_changed','Upload paused after the account or workspace changed. Return to its workspace to resume.');}
export function pendingUploads():PendingLocalUpload[]{
 const current=requestContext();const values:PendingLocalUpload[]=[];
 for(const key of Object.keys(sessionStorage)){if(!key.startsWith(prefix))continue;try{const value=JSON.parse(sessionStorage.getItem(key)??'null') as PendingLocalUpload;if(value.userID===current.userID&&value.workspaceID===current.workspaceID&&value.reservation.asset.state==='uploading')values.push(value);}catch{}}
 return values;
}
export async function synchronizePendingUploads():Promise<PendingLocalUpload[]>{
 const context=requestContext();const feed=await request<PendingUploadList>('/v1/assets/uploads');assertContext(context);
 if(!Array.isArray(feed.items))return pendingUploads();
 const valid=new Set(feed.items.map(item=>item.asset.id));for(const value of pendingUploads())if(!valid.has(value.reservation.asset.id))remove(value);
 for(const item of feed.items)store({...context,reservation:{asset:item.asset,multipart:{upload_id:item.upload_id,part_size_bytes:item.part_size_bytes,total_parts:item.total_parts},upload_url:'',expires_at:item.expires_at,method:'PUT'}});
 return pendingUploads();
}
export async function abortUpload(value:PendingLocalUpload):Promise<void>{const context=requestContext();assertContext(value);const id=value.reservation.asset.id;cancelled.add(id);activeTransfers.get(id)?.abort();await request(`/v1/assets/${encodeURIComponent(value.reservation.asset.id)}/abort`,{method:'POST',body:'{}'});assertContext(context);remove(value);}
export function partRanges(size:number,partSize:number){
 if(!Number.isSafeInteger(size)||size<1||!Number.isSafeInteger(partSize)||partSize<1)throw new Error('Invalid upload envelope.');
 return Array.from({length:Math.ceil(size/partSize)},(_,index)=>({part_number:index+1,start:index*partSize,end:Math.min(size,(index+1)*partSize)}));
}
export function canonicalMime(file:Pick<File,'type'|'name'>):string{
 const aliases:Record<string,string>={'audio/x-wav':'audio/wav','audio/wave':'audio/wav','audio/vnd.wave':'audio/wav'};
 if(file.type)return aliases[file.type]??file.type;
 const ext=file.name.split('.').pop()?.toLowerCase();return ({png:'image/png',jpg:'image/jpeg',jpeg:'image/jpeg',wav:'audio/wav',mp3:'audio/mpeg',mp4:'video/mp4',txt:'text/plain'} as Record<string,string>)[ext??'']??'application/octet-stream';
}
export async function uploadFile(file:File,projectID:string,onStatus:(status:string)=>void,limits?:Capabilities['uploads'],chosen?:PendingLocalUpload):Promise<Asset>{
 const context=requestContext();const mime=canonicalMime(file);
 if(!limits)throw new Error('Upload settings are loading. Try again shortly.');
 if(file.size<1||file.size>limits.max_size_bytes)throw new Error(`Choose a file between1 byte and ${limits.max_size_bytes/1024/1024} MiB.`);
 if(!limits.allowed_mime_types.includes(mime))throw new Error('This file type is unavailable in the current upload service.');
 onStatus('Checking file');
 const sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()))).map(byte=>byte.toString(16).padStart(2,'0')).join('');assertContext(context);
 let pending=chosen??pendingUploads().find(item=>item.reservation.asset.sha256===sha256&&item.reservation.asset.project_id===projectID&&item.reservation.asset.mime_type===mime);
 if(pending){assertContext(pending);const asset=pending.reservation.asset;if(asset.sha256!==sha256||asset.size_bytes!==file.size||asset.project_id!==projectID||asset.mime_type!==mime)throw new Error('Choose the original file for this upload. Its checksum, type and size must match.');}
 if(!pending){
  const reservation=await request<UploadReservation>('/v1/assets/uploads',{method:'POST',body:JSON.stringify({project_id:projectID,filename:file.name,mime_type:mime,size_bytes:file.size,sha256,multipart:true})});assertContext(context);
  if(!reservation.multipart)throw new Error('This server did not reserve a resumable upload.');pending={...context,reservation};store(pending);
 }
 const assetID=pending.reservation.asset.id;const transfer=new AbortController();paused.delete(assetID);activeTransfers.set(assetID,transfer);signalChange();
 const checkTransfer=()=>{assertContext(context);if(cancelled.has(assetID))throw aborted();if(paused.has(assetID))throw new APIError(409,'upload_paused','Upload paused. Choose the original file to resume its confirmed parts.');};
 try{
 let manifest=await request<UploadParts>(`/v1/assets/${encodeURIComponent(assetID)}/parts`);assertContext(context);
 if(manifest.state==='completed'){const asset=await request<Asset>(`/v1/assets/${encodeURIComponent(assetID)}`);assertContext(context);remove(pending);return asset;}
 if(Date.parse(manifest.expires_at)<=Date.now())throw new Error('This upload expired. Cancel it, then add the file again.');
 const ranges=partRanges(file.size,manifest.part_size_bytes);
 for(const range of ranges){
  checkTransfer();const observed=manifest.parts.find(part=>part.part_number===range.part_number);
  if(observed){if(observed.size_bytes!==range.end-range.start)throw new Error('An existing upload part has a different size. Cancel this upload and start again.');continue;}
  onStatus(`Uploading ${file.name}: part ${range.part_number} of ${ranges.length}`);
  let uploaded=false;
  for(let attempt=0;attempt<2&&!uploaded;attempt++){
   checkTransfer();const part=await request<PartURL>(`/v1/assets/${encodeURIComponent(assetID)}/parts/${range.part_number}/url`,{method:'POST',body:'{}'});checkTransfer();
   try{const headers=new Headers();for(const [key,value] of Object.entries(part.headers))headers.set(key,String(value));const response=await fetch(apiURL(part.url),{method:'PUT',headers,body:file.slice(range.start,range.end),credentials:'omit',signal:AbortSignal.any([transfer.signal,AbortSignal.timeout(120000)])});if(!response.ok&&![401,403,408,429,500,502,503,504].includes(response.status))throw new APIError(response.status,'upload_part_failed','An upload part was rejected. Your upload can be retried.');}catch(error){checkTransfer();if(error instanceof APIError)throw error;}
   checkTransfer();manifest=await request<UploadParts>(`/v1/assets/${encodeURIComponent(assetID)}/parts`);checkTransfer();uploaded=manifest.parts.some(value=>value.part_number===range.part_number&&value.size_bytes===range.end-range.start);
  }
  if(!uploaded)throw new Error('Upload paused. Choose the original file to resume the confirmed parts.');
 }
 checkTransfer();onStatus('Scanning and validating file');
 const asset=await request<Asset>(`/v1/assets/${encodeURIComponent(assetID)}/complete`,{method:'POST',body:JSON.stringify({sha256,parts:manifest.parts.sort((a,b)=>a.part_number-b.part_number).map(part=>({part_number:part.part_number,etag:part.etag}))})});assertContext(context);remove(pending);
 return asset;
 }finally{activeTransfers.delete(assetID);cancelled.delete(assetID);paused.delete(assetID);signalChange();}
}
