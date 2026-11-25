import {useEffect,useRef,useState} from 'react';
import type {Asset,Capability} from './types';
import {APIError,request,requestContext,requestEpoch} from './api';
import {mergeProjectAssets,projectAssetPage} from './project/assets';
import {DOCUMENT_ROUTE,documentAttachmentError} from './workspaceDocuments';

export type ProjectTextSelection={workspaceID:string;projectID:string;capability:Capability;attachments:Asset[]};

export function projectTextAssetError(asset:Asset,selection:ProjectTextSelection,now=Date.now()):string|null{
 if(selection.capability.route!==DOCUMENT_ROUTE||selection.capability.available!==true||selection.capability.readiness==='blocked')return 'Workspace text research is unavailable for this model.';
 if(!selection.projectID||asset.workspace_id!==selection.workspaceID||asset.project_id!==selection.projectID)return 'Choose a text file from the current project.';
 if(selection.attachments.some(value=>value.id===asset.id))return 'This file is already attached.';
 if(!asset.expires_at||!Number.isFinite(Date.parse(asset.expires_at))||Date.parse(asset.expires_at)<=now)return 'This text file has expired. Refresh the project files.';
 if(selection.attachments.some(value=>value.workspace_id!==selection.workspaceID||value.project_id!==selection.projectID))return 'Remove attachments from another project before adding files.';
 return documentAttachmentError(selection.capability,[...selection.attachments,asset]);
}

export async function freshProjectTextAsset(id:string,workspaceID:string,projectID:string,signal?:AbortSignal):Promise<Asset>{
 const epoch=requestEpoch();
 if(requestContext().workspaceID!==workspaceID)throw new APIError(409,'scope_changed','The workspace changed while choosing a project file.');
 const asset=await request<Asset>(`/v1/assets/${encodeURIComponent(id)}`,{signal});
 signal?.throwIfAborted();
 if(epoch!==requestEpoch())throw new APIError(409,'scope_changed','The workspace changed while choosing a project file.');
 if(asset.id!==id||asset.workspace_id!==workspaceID||asset.project_id!==projectID)throw new APIError(409,'project_text_unavailable','This text file is no longer available in the current project.');
 return asset;
}

type Props=ProjectTextSelection&{disabled:boolean;onAdd:(asset:Asset)=>string|null;onError:(error:unknown)=>void};

export default function ProjectTextPicker(props:Props){
 const {workspaceID,projectID}=props;
 const [open,setOpen]=useState(false),[assets,setAssets]=useState<Asset[]>([]),[cursor,setCursor]=useState<string|null>(null);
 const [loaded,setLoaded]=useState(false),[loading,setLoading]=useState(false),[adding,setAdding]=useState(''),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const mounted=useRef(true),operation=useRef(0),pending=useRef(false),controller=useRef<AbortController|null>(null),epoch=useRef(requestEpoch());
 const latest=useRef(props);latest.current=props;
 const current=(turn:number)=>mounted.current&&turn===operation.current&&epoch.current===requestEpoch();

 useEffect(()=>{
  mounted.current=true;
  const clear=()=>{operation.current++;controller.current?.abort();epoch.current=requestEpoch();pending.current=false;setAssets([]);setCursor(null);setLoaded(false);setLoading(false);setAdding('');setOpen(false);setError('');setNotice('');};
  window.addEventListener('tulshe:context',clear);
  return()=>{mounted.current=false;operation.current++;controller.current?.abort();window.removeEventListener('tulshe:context',clear);};
 },[workspaceID,projectID]);

 async function load(position:string|null,replace=false){
  if(pending.current||latest.current.disabled||epoch.current!==requestEpoch())return;
  pending.current=true;const turn=++operation.current,abort=new AbortController();controller.current=abort;
  setLoading(true);setError('');setNotice('');
  if(replace){setAssets([]);setCursor(null);setLoaded(false);}
  try{
   const page=await projectAssetPage(projectID,position,abort.signal);
   if(!current(turn))return;
   setAssets(values=>mergeProjectAssets(replace?[]:values,page.items.filter(asset=>asset.workspace_id===workspaceID&&asset.project_id===projectID)));
   setCursor(page.next_cursor);setLoaded(true);
  }catch(problem){if(current(turn)&&!abort.signal.aborted){setError('Project text files could not be loaded. Refresh or try older files again.');latest.current.onError(problem);}}
  finally{if(current(turn)){pending.current=false;controller.current=null;setLoading(false);}}
 }

 async function add(id:string){
  if(pending.current||latest.current.disabled||epoch.current!==requestEpoch())return;
  pending.current=true;const turn=++operation.current,abort=new AbortController();controller.current=abort;
  setAdding(id);setError('');setNotice('');
  try{
   const asset=await freshProjectTextAsset(id,workspaceID,projectID,abort.signal);
   if(!current(turn)||latest.current.disabled)return;
   const invalid=projectTextAssetError(asset,latest.current);
   if(invalid){setError(invalid);setAssets(values=>mergeProjectAssets(values,[asset]));return;}
   const rejected=latest.current.onAdd(asset);
   if(rejected){setError(rejected);return;}
   setAssets(values=>mergeProjectAssets(values,[asset]));setNotice(`Added ${asset.filename??'text file'}.`);
  }catch(problem){if(current(turn)&&!abort.signal.aborted){setError('This text file could not be added. Refresh the project files and try again.');latest.current.onError(problem);}}
  finally{if(current(turn)){pending.current=false;controller.current=null;setAdding('');}}
 }

 function toggle(){
  if(props.disabled)return;
  if(open){operation.current++;controller.current?.abort();pending.current=false;setLoading(false);setAdding('');setOpen(false);}
  else{setOpen(true);if(!loaded)void load(null,true);}
 }
 const files=assets.filter(asset=>asset.mime_type==='text/plain');
 return <div className="project-text-picker">
  <button type="button" className="text-button" aria-expanded={open} disabled={props.disabled} onClick={toggle}>Choose project text files</button>
  {open&&<section className="panel" aria-label="Project text files">
   <p>Add saved UTF-8 text files from this project. Up to eight files, 256 KiB each and 1 MiB total.</p>
   <div className="button-row"><button type="button" className="text-button" disabled={props.disabled||loading||!!adding} onClick={()=>load(null,true)}>Refresh project files</button>{cursor!==null&&<button type="button" className="secondary-button" disabled={props.disabled||loading||!!adding} onClick={()=>load(cursor)}>Load older project files</button>}</div>
   {loading&&<p role="status">Loading project text files…</p>}
   {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
   <div className="asset-shelf">{files.map(asset=>{
    const invalid=projectTextAssetError(asset,props),attached=props.attachments.some(value=>value.id===asset.id),label=asset.filename??asset.id;
    return <article key={asset.id}><strong>{label}</strong><p>{asset.size_bytes.toLocaleString()} bytes · {attached?'Already attached':asset.state}</p><button type="button" className="text-button" disabled={props.disabled||loading||!!adding||!!invalid} onClick={()=>add(asset.id)}>Add {label}</button>{invalid&&!attached&&<p>{invalid}</p>}</article>;
   })}</div>
   {loaded&&!files.length&&!loading&&<p>{cursor!==null?'No text files are loaded yet. Load older project files to continue.':'No saved text files are available. Upload a UTF-8 text file in this project.'}</p>}
  </section>}
 </div>;
}
