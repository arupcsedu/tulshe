import {APIError,request} from '../api';
import type {LabExperiment,LabFeed,LabSchema,LabVersion} from './types';
const root='/v1/model-lab';
export function definiteLabRejection(error:unknown):boolean {
 return error instanceof APIError&&([400,404,422].includes(error.status)||error.status===503&&['model_lab_runtime_unavailable','model_lab_dataset_changed'].includes(error.code));
}
export const labAPI={
 schema:()=>request<LabSchema>(root+'/schema'),
 versions:()=>request<{versions:LabVersion[]}>(root+'/versions'),
 experiments:(cursor?:string|null)=>request<LabFeed>(root+'/experiments?limit=25'+(cursor?'&cursor='+encodeURIComponent(cursor):'')),
 experiment:(id:string)=>request<LabExperiment>(root+'/experiments/'+encodeURIComponent(id)),
 byRequest:(id:string)=>request<LabExperiment>(root+'/experiments/by-request/'+encodeURIComponent(id)),
 create:(body:Record<string,unknown>,key:string)=>request<LabExperiment>(root+'/experiments',{method:'POST',headers:{'Idempotency-Key':key},body:JSON.stringify(body)}),
 cancel:(id:string)=>request<LabExperiment>(root+'/experiments/'+encodeURIComponent(id)+'/cancel',{method:'POST',body:'{}'}),
 review:(id:string,body:{kind:string;decision:string;evidence_id:string;notes:string})=>request<LabExperiment>(root+'/experiments/'+encodeURIComponent(id)+'/reviews',{method:'POST',body:JSON.stringify(body)}),
};
