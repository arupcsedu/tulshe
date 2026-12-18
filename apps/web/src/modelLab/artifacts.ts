import {APIError,apiURL,requestContext,requestEpoch,scopedTransfer} from '../api';
import {readArtifact} from '../artifacts';
import type {LabArtifact} from './types';
export const MAX_LAB_ARTIFACT_BYTES=64*1024*1024;
export function artifactPath(experimentID:string,artifact:LabArtifact):string|null {
 if(!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,159}$/.test(artifact.filename)||!/^[a-f0-9]{64}$/.test(artifact.sha256)||!Number.isSafeInteger(artifact.size_bytes)||artifact.size_bytes<1||artifact.size_bytes>MAX_LAB_ARTIFACT_BYTES||!['image/gif','video/mp4','application/json','application/octet-stream'].includes(artifact.mime_type))return null;
 const path=`/v1/model-lab/experiments/${encodeURIComponent(experimentID)}/artifacts/${encodeURIComponent(artifact.filename)}`;
 return artifact.url===path?path:null;
}
export function pairedArtifacts(artifacts:LabArtifact[]){
 const groups=new Map<string,{sampleID:string;seed:number;baseline?:LabArtifact;candidate?:LabArtifact;ambiguous?:boolean}>();
 for(const artifact of artifacts){
  if(!['image/gif','video/mp4'].includes(artifact.mime_type)||!artifact.sample_id||!Number.isSafeInteger(artifact.seed)||!['baseline','candidate'].includes(artifact.variant??''))continue;
  const key=JSON.stringify([artifact.sample_id,artifact.seed,artifact.mime_type]),group=groups.get(key)??{sampleID:artifact.sample_id,seed:artifact.seed!};
  if(artifact.variant==='baseline'){if(group.baseline)group.ambiguous=true;else group.baseline=artifact;}
  if(artifact.variant==='candidate'){if(group.candidate)group.ambiguous=true;else group.candidate=artifact;}
  groups.set(key,group);
 }
 return [...groups.values()].filter(group=>group.baseline&&group.candidate&&!group.ambiguous) as Array<{sampleID:string;seed:number;baseline:LabArtifact;candidate:LabArtifact}>;
}
export async function fetchArtifact(experimentID:string,artifact:LabArtifact,scope:{userID:string;workspaceID:string},signal:AbortSignal):Promise<Blob>{
 const path=artifactPath(experimentID,artifact),epoch=requestEpoch(),transfer=scopedTransfer(signal);
 const check=()=>{transfer.controller.signal.throwIfAborted();const context=requestContext();if(context.userID!==scope.userID||context.workspaceID!==scope.workspaceID||requestEpoch()!==epoch)throw new APIError(409,'scope_changed','The account or workspace changed during download.');};
 const deadline=setTimeout(()=>transfer.controller.abort(new Error('The artifact download timed out. Refresh status before trying again.')),150000);
 try{
  check();if(!path)throw new Error('This artifact has no valid bounded download identity.');
  if(!crypto.subtle)throw new Error('Use HTTPS or a localhost connection to verify artifact checksums.');
  const response=await fetch(apiURL(path),{headers:{'X-Workspace-ID':scope.workspaceID},credentials:'include',cache:'no-store',signal:transfer.controller.signal});check();
  const blob=await readArtifact(response,artifact,transfer.controller.signal);check();return blob;
 }finally{clearTimeout(deadline);transfer.close();}
}
