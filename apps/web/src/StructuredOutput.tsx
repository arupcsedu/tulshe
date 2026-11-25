import {useState} from 'react';
import type {Job,StructuredOutput as JSONOutput} from '../../../sdk/typescript';
import {validRegisteredOutput} from './registeredJSON';

export const ANSWER_JSON_PRESET='answer-json-v1';
export const ANSWER_JSON_SCHEMA='3d2d881ceee329e1ebde091027eb7aecd874f2446b5fc7e3bc822d21377d15cc';
export const OUTLINE_JSON_PRESET='outline-json-v1';
export const OUTLINE_JSON_SCHEMA='52b229b960cf21b2a30f709e2ba437e3ccf83715980d6fd6b37319e548d9302a';

function boundedText(value:unknown,minimum:number,maximum:number):value is string{
 if(typeof value!=='string')return false;
 const points=Array.from(value);
 return points.length>=minimum&&points.length<=maximum&&points.every(point=>{const code=point.codePointAt(0)!;return code<0xd800||code>0xdfff;});
}

function validValue(output:JSONOutput):boolean{
 const profile=output.output_profile,value=output.value;
 if(!profile||typeof profile.preset_id!=='string'||!value||typeof value!=='object'||Array.isArray(value))return false;
 if(profile.preset_id.startsWith('registered-json-'))return validRegisteredOutput(profile,value);
 if(profile.version!==1||profile.format_sha256!==undefined||profile.schema_json!==undefined)return false;
 const keys=Object.keys(value).sort().join(',');
 if(profile.preset_id===ANSWER_JSON_PRESET)return profile.schema_sha256===ANSWER_JSON_SCHEMA&&keys==='answer'&&boundedText(value.answer,0,4096);
 if(profile.preset_id===OUTLINE_JSON_PRESET)return profile.schema_sha256===OUTLINE_JSON_SCHEMA&&keys==='answer,bullets,title'
  &&boundedText(value.answer,1,4096)&&boundedText(value.title,1,160)&&Array.isArray(value.bullets)
  &&value.bullets.length>=1&&value.bullets.length<=8&&value.bullets.every(point=>boundedText(point,1,512));
 return false;
}

function canonical(value:unknown):unknown{
 if(Array.isArray(value))return value.map(canonical);
 if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).sort(([a],[b])=>a<b?-1:a>b?1:0).map(([key,item])=>[key,canonical(item)]));
 return value;
}

export function hasJSONOutput(job:Job):boolean{return !!(job.output_profile||job.result?.structured_output);}

export function completedJSONOutput(job:Job):JSONOutput|null{
 if(job.state!=='completed')return null;
 const output=job.result?.structured_output;
 if(!output||!validValue(output)||typeof output.output_profile.synthetic!=='boolean')return null;
 if(output.output_profile.version===2&&!job.output_profile)return null;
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
