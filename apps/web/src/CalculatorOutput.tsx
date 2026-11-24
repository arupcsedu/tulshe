import {useState} from 'react';
import type {Job,CalculatorToolResult} from '../../../sdk/typescript';

export const CALCULATOR_PRESET='calculator-v1';
export const CALCULATOR_SCHEMA='cae1923eb8475938c1ace2485aae1871f74c65ecabb8e8928ab10c21882f4944';
export const CALCULATOR_FINAL_SCHEMA='832d3b25e0af27be2cc20b8ba8a24aede35ff9934b470b7cd608be3a260d2431';
export const CALCULATOR_BUDGET='cb12e61db63e1bd9d7f006c69b1ad12149976b30c9de5297980ceb4139b69d88';
const digest=(value:unknown):value is string=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
function keys(value:unknown,expected:string):boolean{
 return !!value&&typeof value==='object'&&!Array.isArray(value)&&Object.keys(value).sort().join(',')===expected;
}
function gcd(a:bigint,b:bigint):bigint{a=a<0n?-a:a;while(b){const rest=a%b;a=b;b=rest;}return a;}
export function hasCalculatorOutput(job:Job):boolean{return !!(job.tool_profile||job.tool_profile_sha256||job.result?.tool_result);}

export function completedCalculatorOutput(job:Job):{answer:string;tool_result:CalculatorToolResult}|null{
 if(job.state!=='completed'||job.result?.structured_output||job.output_profile)return null;
 const profile=job.tool_profile,receipt=job.result?.tool_result,answer=job.result?.text;
 if(!profile||!receipt||!digest(job.tool_profile_sha256)||receipt.tool_profile_sha256!==job.tool_profile_sha256)return null;
 if(profile.version!==1||typeof profile.synthetic!=='boolean'||profile.preset_id!==CALCULATOR_PRESET
  ||profile.tool_name!=='calculate_integer_v1'||profile.tool_schema_sha256!==CALCULATOR_SCHEMA
  ||profile.final_schema_sha256!==CALCULATOR_FINAL_SCHEMA||profile.budget_policy_sha256!==CALCULATOR_BUDGET
  ||profile.model_id!==job.model_id||profile.release_id!==job.release_id)return null;
 if(profile.protocol!==(profile.synthetic?'fixed-calculator-fixture-v1':'fixed-calculator-roundtrip-v1')
  ||profile.tokenizer_protocol!==(profile.synthetic?'fixed-calculator-fixture-v1':'fixed-calculator-request-v1'))return null;
 if(!keys(receipt,'arguments,preset_id,result,tool_name,tool_profile_sha256,tool_schema_sha256')
  ||receipt.preset_id!==CALCULATOR_PRESET||receipt.tool_name!==profile.tool_name||receipt.tool_schema_sha256!==CALCULATOR_SCHEMA
  ||!keys(receipt.arguments,'left,operation,right')||!keys(receipt.result,'denominator,numerator'))return null;
 const {operation,left,right}=receipt.arguments,{numerator,denominator}=receipt.result;
 if(!['add','subtract','multiply','divide'].includes(operation)
  ||![left,right].every(value=>Number.isInteger(value)&&Math.abs(value)<=1000000000))return null;
 if(typeof numerator!=='string'||numerator.length>20||!/^(0|-?[1-9][0-9]*)$/.test(numerator)
  ||typeof denominator!=='string'||denominator.length>10||!/^[1-9][0-9]*$/.test(denominator))return null;
 const l=BigInt(left),r=BigInt(right);let n:bigint,d=1n;
 if(operation==='add')n=l+r;else if(operation==='subtract')n=l-r;else if(operation==='multiply')n=l*r;
 else{if(!r)return null;n=l;d=r;if(d<0n){n=-n;d=-d;}}
 const divisor=gcd(n,d);n/=divisor;d/=divisor;
 if(numerator!==String(n)||denominator!==String(d))return null;
 if(typeof answer!=='string'||!answer.trim()||Array.from(answer).length>4096
  ||Array.from(answer).some(point=>{const code=point.codePointAt(0)!;return code>=0xd800&&code<=0xdfff;})
  ||job.output_text!==answer)return null;
 return {answer,tool_result:receipt};
}

export function calculatorOutputText(output:{answer:string;tool_result:CalculatorToolResult}):string{return JSON.stringify(output,null,2);}

export default function CalculatorOutput({job}:{job:Job}){
 const [message,setMessage]=useState(''),output=completedCalculatorOutput(job);
 if(!output)return job.state==='completed'?<p role="alert">The calculator result could not be verified for display. Refresh this creation.</p>:null;
 const receipt=output.tool_result;
 return <section className="text-output" aria-label="Calculator response"><h3>Calculator response</h3>
  {job.tool_profile?.synthetic&&<p>Local synthetic fixture · no model inference.</p>}
  <p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{output.answer}</p>
  <dl><dt>Operation</dt><dd>{receipt.arguments.operation}</dd><dt>Operands</dt><dd>{receipt.arguments.left}, {receipt.arguments.right}</dd>
   <dt>Exact result</dt><dd>{receipt.result.numerator}{receipt.result.denominator==='1'?'':`/${receipt.result.denominator}`}</dd></dl>
  <button className="text-button" onClick={async()=>{try{await navigator.clipboard.writeText(calculatorOutputText(output));setMessage('Calculator result copied.');}catch{setMessage('Clipboard access failed. Select the result to copy it.');}}}>Copy calculator result</button>
  {message&&<p role="status">{message}</p>}
 </section>;
}
