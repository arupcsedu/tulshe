import {useState} from 'react';
import type {Job,StructuredOutput as JSONOutput} from '../../../sdk/typescript';

export const ANSWER_JSON_PRESET='answer-json-v1';
export const ANSWER_JSON_SCHEMA='3d2d881ceee329e1ebde091027eb7aecd874f2446b5fc7e3bc822d21377d15cc';

function canonical(value:unknown):unknown{
 if(Array.isArray(value))return value.map(canonical);
 if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).sort(([a],[b])=>a<b?-1:a>b?1:0).map(([key,item])=>[key,canonical(item)]));
 return value;
}

export function hasJSONOutput(job:Job):boolean{return !!(job.output_profile||job.result?.structured_output);}

export function completedJSONOutput(job:Job):JSONOutput|null{
 if(job.state!=='completed')return null;
 const output=job.result?.structured_output;
 if(!output||!output.value||typeof output.value!=='object'||Array.isArray(output.value)
  ||Object.keys(output.value).length!==1||typeof output.value.answer!=='string'
  ||Array.from(output.value.answer).length>4096||output.output_profile?.preset_id!==ANSWER_JSON_PRESET
  ||output.output_profile.schema_sha256!==ANSWER_JSON_SCHEMA||typeof output.output_profile.synthetic!=='boolean')return null;
 if(output.output_profile.model_id!==job.model_id||output.output_profile.release_id!==job.release_id)return null;
 if(job.output_profile&&JSON.stringify(canonical(job.output_profile))!==JSON.stringify(canonical(output.output_profile)))return null;
 return output;
}

export function jsonOutputText(output:JSONOutput):string{return JSON.stringify(output.value,null,2);}

export default function StructuredOutput({job}:{job:Job}){
 const [message,setMessage]=useState(''),output=completedJSONOutput(job);
 if(!output)return job.state==='completed'?<p role="alert">The complete JSON response could not be verified for display. Refresh this creation.</p>:null;
 return <section className="text-output" aria-label="JSON response"><h3>JSON response</h3>
  {output.output_profile.synthetic&&<p>Local synthetic fixture · no model inference.</p>}
  <pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{jsonOutputText(output)}</pre>
  <button className="text-button" onClick={async()=>{try{await navigator.clipboard.writeText(jsonOutputText(output));setMessage('JSON copied.');}catch{setMessage('Clipboard access failed. Select the JSON text to copy it.');}}}>Copy JSON</button>
  {message&&<p role="status">{message}</p>}
 </section>;
}
