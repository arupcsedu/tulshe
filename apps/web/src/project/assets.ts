import {APIError,request,requestEpoch} from '../api';
import type {Asset,AssetList} from '../../../../sdk/typescript';

export async function projectAssetPage(projectID:string,cursor:string|null=null,signal?:AbortSignal):Promise<AssetList>{
 const epoch=requestEpoch();
 const query=new URLSearchParams({include_unready:'true',limit:'100'});
 if(cursor!==null)query.set('cursor',cursor);
 const page=await request<AssetList>(`/v1/projects/${encodeURIComponent(projectID)}/assets?${query}`,{signal});
 if(epoch!==requestEpoch())throw new APIError(409,'scope_changed','The workspace changed while loading project files.');
 if(cursor!==null&&page.next_cursor===cursor)throw new APIError(502,'invalid_cursor','The file list did not advance. Refresh the project files.');
 return {...page,next_cursor:page.next_cursor??null};
}

export function mergeProjectAssets(current:Asset[],incoming:Asset[]):Asset[]{
 const assets=new Map(current.map(asset=>[asset.id,asset]));
 for(const asset of incoming)assets.set(asset.id,asset);
 const fraction=(stamp?:string)=>(stamp?.match(/\.(\d+)(?:Z|[+-]\d\d:\d\d)$/)?.[1]??'').padEnd(9,'0');
 return [...assets.values()].sort((left,right)=>{
  const elapsed=(Date.parse(right.created_at??'')||0)-(Date.parse(left.created_at??'')||0);
  if(elapsed)return elapsed;
  const a=fraction(left.created_at),b=fraction(right.created_at);
  return a!==b?(a<b?1:-1):left.id<right.id?-1:left.id>right.id?1:0;
 });
}

export async function hydrateProjectAssets(projectID:string,assets:Asset[],ids:string[],signal?:AbortSignal):Promise<Asset[]>{
 const epoch=requestEpoch(),known=new Set(assets.map(asset=>asset.id));
 const missing=[...new Set(ids.filter(id=>id&&!known.has(id)))];
 const hydrated=await Promise.all(missing.map(async id=>{
  try{
   const asset=await request<Asset>(`/v1/assets/${encodeURIComponent(id)}`,{signal});
   return asset.project_id===projectID&&['ready','uploading','scanning','rejected'].includes(asset.state)?asset:null;
  }catch(error){
   if(error instanceof APIError&&([404,410].includes(error.status)||error.code==='route_suspended'))return null;
   throw error;
  }
 }));
 if(epoch!==requestEpoch())throw new APIError(409,'scope_changed','The workspace changed while loading project files.');
 return mergeProjectAssets(assets,hydrated.filter((asset):asset is Asset=>asset!==null));
}
