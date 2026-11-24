import {useEffect,useRef,useState} from 'react';
import type {AdminActionDTO,ExecutionReportExport,ExecutionReportPage} from '../../../../sdk/typescript';
import {APIError,request} from '../api';

export function allocationEstimate(summary:ExecutionReportPage['summary']){
 if(summary.estimate_status==='not_applicable')return 'Not applicable to recorded CPU leases';
 if(summary.estimate_status!=='available'||summary.estimated_usd===null)return 'Unknown; rate or interval coverage is incomplete';
 return `USD ${summary.estimated_usd}`;
}

export function ExecutionReportDetails({report}:{report:ExecutionReportPage}){
 const summary=report.summary;
 return <>
  <p>Captured <time dateTime={report.as_of}>{new Date(report.as_of).toLocaleString()}</time> · expires <time dateTime={report.expires_at}>{new Date(report.expires_at).toLocaleString()}</time></p>
  <p>Recorded lease rows: {report.row_count}. Distinct completed jobs: {summary.completed_job_count}.</p>
  <p>Declared-rate allocation estimate: {allocationEstimate(summary)}</p>
  <p>Allocation estimate per completed job: {summary.estimated_usd_per_completed_job===null?'Unknown':`USD ${summary.estimated_usd_per_completed_job}`}</p>
  <p>This ratio uses all distinct completed jobs in the selected cohort, including CPU jobs when unfiltered.</p>
  <p>Native kernel time: Unknown · Actual fiat cost: Unknown</p>
  <p>Open leases: {summary.open_lease_count} · Expired leases: {summary.expired_lease_count} · Missing history: {summary.missing_history_job_count} jobs · Clock anomalies: {summary.anomalous_lease_count}</p>
  <p>Jobs at capture: {summary.active_job_count} active · {summary.held_job_count} held for safety · {summary.never_dispatched_job_count} never dispatched · {summary.partial_job_count} partial · {summary.failed_job_count} failed · {summary.cancelled_job_count} cancelled.</p>
  {summary.missing_history_job_count>0&&<p role="status">Earlier claim intervals are missing. Their allocation time and cost remain unknown.</p>}
  {summary.devices.map(device=><p key={device.physical_device}>A100 {device.physical_device}: {device.allocation_seconds.toFixed(3)} recorded allocation seconds · {device.estimated_usd===null?'Estimate unknown':`USD ${device.estimated_usd}`} · rate coverage {device.rate_status}</p>)}
  <div className="staff-table" role="region" aria-label="Recorded execution leases">
   {report.items.length===0?<p>No recorded lease intervals intersect this snapshot.</p>:report.items.map(row=><article className="staff-action" key={row.id}>
    <strong>{row.job_id} · claim {row.claim_ordinal}</strong>
    <p>{row.route} · {row.pool_id} · {row.physical_device===null?(row.placement_status==='cpu'?'CPU':'Device unknown'):`A100 ${row.physical_device}`}</p>
    <p>Job {row.job_state} · lease {row.close_reason??'open'} · {row.allocation_seconds===null?'Duration unknown':`${row.allocation_seconds.toFixed(3)} allocation seconds`}</p>
    <p><time dateTime={row.interval_start}>{new Date(row.interval_start).toLocaleString()}</time> to <time dateTime={row.interval_end}>{new Date(row.interval_end).toLocaleString()}</time> · rate {row.rate_status}</p>
   </article>)}
  </div>
 </>;
}

export default function ExecutionReport({actions,disabled,onCapture,onFailure}:{actions:AdminActionDTO[];disabled:boolean;onCapture:(parameters:Record<string,unknown>)=>Promise<void>;onFailure:(error:unknown)=>void}){
 const [hours,setHours]=useState(24),[workspace,setWorkspace]=useState(''),[pool,setPool]=useState('');
 const [selected,setSelected]=useState(''),[page,setPage]=useState<ExecutionReportPage|null>(null),[limit,setLimit]=useState(25),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [cursors,setCursors]=useState<(string|null)[]>([null]),[index,setIndex]=useState(0);
 const epoch=useRef(0),locked=useRef(false);
 useEffect(()=>()=>{epoch.current++;},[]);
 const reports=actions.filter(action=>action.kind==='operations.execution_report');
 const completed=reports.filter(action=>action.state==='completed');
 const active=reports.some(action=>action.state==='queued'||action.state==='running');
 const actionID=selected||completed[0]?.id||'';
 function failure(value:unknown){
  if(value instanceof APIError&&[401,403,410].includes(value.status))setPage(null);
  setError(value instanceof Error?value.message:'The execution report could not be read.');onFailure(value);
 }
 async function operation(task:()=>Promise<void>){
  if(locked.current)return;locked.current=true;setBusy(true);setError('');const generation=epoch.current;
  try{await task();}catch(value){if(generation===epoch.current)failure(value);}finally{locked.current=false;if(generation===epoch.current)setBusy(false);}
 }
 async function open(ident:string,cursor:string|null,at:number,size=limit,nextCursors=cursors){
  await operation(async()=>{
   const generation=epoch.current;
   const value=await request<ExecutionReportPage>(`/v1/admin/actions/${encodeURIComponent(ident)}/execution-report?limit=${size}${cursor?'&cursor='+encodeURIComponent(cursor):''}`);
   if(generation!==epoch.current)return;
   if(value.action_id!==ident)throw new Error('The report identity changed. Open the recorded report again.');
   if(at>0&&page&&value.snapshot_id!==page.snapshot_id)throw new Error('The report snapshot changed. Open the recorded report again.');
   setPage(value);setSelected(ident);setCursors(nextCursors);setIndex(at);setLimit(size);
  });
 }
 async function download(){
  if(!page)return;
  await operation(async()=>{
   const generation=epoch.current;
   const value=await request<ExecutionReportExport>(`/v1/admin/actions/${encodeURIComponent(page.action_id)}/execution-report/export`);
   if(generation!==epoch.current)return;
   if(value.snapshot_id!==page.snapshot_id||value.action_id!==page.action_id)throw new Error('The exported report identity changed. Open the recorded report again.');
   const url=URL.createObjectURL(new Blob([JSON.stringify(value,null,2)+'\n'],{type:'application/json'}));
   try{const link=document.createElement('a');link.href=url;link.download=`execution-report-${value.action_id}.json`;link.click();}finally{setTimeout(()=>URL.revokeObjectURL(url),0);}
  });
 }
 return <section className="panel" aria-label="Execution allocation"><h2>Execution allocation</h2>
  <p>Control-plane lease allocation only. Shared-device intervals count once. Native kernel time and actual fiat cost remain unknown. Customer credits are unchanged by this report.</p>
  <label>Report lookback hours<input type="number" min={1} max={168} value={hours} disabled={disabled||busy} onChange={event=>setHours(Number(event.target.value))}/></label>
  <details><summary>Optional report scope</summary><div className="settings-grid">
   <label>Report workspace ID<input maxLength={160} value={workspace} disabled={disabled||busy} onChange={event=>setWorkspace(event.target.value)}/></label>
   <label>Report pool ID<input maxLength={160} value={pool} disabled={disabled||busy} onChange={event=>setPool(event.target.value)}/></label>
  </div></details>
  <button className="secondary-button" disabled={disabled||busy||active||!Number.isInteger(hours)||hours<1||hours>168} onClick={()=>onCapture({lookback_hours:hours,...(workspace.trim()?{workspace_id:workspace.trim()}:{}),...(pool.trim()?{pool_id:pool.trim()}:{})})}>Capture execution report</button>
  {active&&<p role="status">Execution report capture is queued or running. Its saved snapshot will remain fixed.</p>}
  {reports[0]?.state==='failed'&&<p role="alert">The last report capture failed: {reports[0].error_code??'capture unavailable'}. No partial aggregate was published.</p>}
  <div className="settings-grid"><label>Saved execution report<select value={actionID} disabled={disabled||busy||!completed.length} onChange={event=>{epoch.current++;setSelected(event.target.value);setPage(null);setCursors([null]);setIndex(0);}}>
   {!completed.length&&<option value="">No completed reports</option>}{completed.map(action=><option key={action.id} value={action.id}>{action.id} · {new Date(action.updated_at).toLocaleString()}</option>)}
  </select></label><label>Rows per page<select value={limit} disabled={disabled||busy} onChange={event=>{const size=Number(event.target.value);if(page)void open(page.action_id,null,0,size,[null]);else setLimit(size);}}>{[5,25,100].map(size=><option key={size} value={size}>{size}</option>)}</select></label></div>
  <button className="secondary-button" disabled={disabled||busy||!actionID} onClick={()=>void open(actionID,null,0,limit,[null])}>Open report</button>
  {error&&<p role="alert">{error}</p>}
  {page&&<><ExecutionReportDetails report={page}/><p>Page {index+1} · snapshot {page.snapshot_id.slice(0,12)}</p>
   <div className="button-row"><button className="secondary-button" disabled={disabled||busy||index===0} onClick={()=>void open(page.action_id,cursors[index-1],index-1)}>Previous page</button>
   <button className="secondary-button" disabled={disabled||busy||!page.next_cursor} onClick={()=>{if(page.next_cursor)void open(page.action_id,page.next_cursor,index+1,limit,[...cursors.slice(0,index+1),page.next_cursor]);}}>Next page</button>
   <button className="secondary-button" disabled={disabled||busy} onClick={()=>void download()}>Download report JSON</button></div>
  </>}
 </section>;
}
