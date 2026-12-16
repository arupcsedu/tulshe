import {sha256UTF8} from './registeredJSON';
import {parseVideoOutputFormat,type VideoOutputFormat} from './videoFormats';
import {videoPromptSuggestionError} from './videoPromptGuidance';

export type VideoPlanningContext={kind:'factual'|'creative';entities:string[];research_queries:string[];user_constraints:string[];explicit_alternate_history:boolean;uncertainties:string[]};
export type VideoPlanningSource={id:string;url:string;title:string;captured_at:string;expires_at:string;license:string;source_kind:'primary'|'encyclopedia'};
export type VideoPlanningFact={id:string;source_id:string;quote:string;quote_sha256:string};
export type VideoPlanningScene={index:number;duration_seconds:number;description:string;fact_ids:string[];creative_choice_ids:string[]};
export type GroundedVideoProposal={
 schema_version:'video-grounded-proposal-v1';original_prompt:string;context:VideoPlanningContext;
 verified_facts:VideoPlanningFact[];sources:VideoPlanningSource[];
 corrections:{original_text:string;replacement_fact_id:string;explanation:string}[];
 creative_choices:{id:string;text:string}[];scenes:VideoPlanningScene[];compiled_prompt:string;
 grounding_sha256:string;proposal_sha256:string;requires_user_approval:true;quality_qualified:false;unresolved_questions:string[];
};
export type VideoPlanState='queued'|'resolving'|'researching'|'planning'|'critiquing'|'repairing'|'ready'|'blocked'|'failed'|'uncertain'|'approved'|'expired'|'cancelled';
export type VideoPlanningCritic={verdict:'pass'|'revise'|'block';issues:{code:string;message:string;scene_index?:number}[];checked_fact_ids:string[]};
export type VideoPlan={
 schema_version:'video-plan-v1';id:string;workspace_id:string;project_id:string|null;capability_id:string;duration_seconds:number;output_format?:VideoOutputFormat;
 original_prompt:string;draft_sha256:string;created_at:string;expires_at:string;state:VideoPlanState;
 proposal:GroundedVideoProposal|null;critic:VideoPlanningCritic|null;
 stages:{id:string;agent:string;label:string;status:'pending'|'running'|'completed'|'failed'|'blocked';summary:string}[];
 budget:{max_model_calls:6;model_calls_used:number;max_credits:120;charged_credits:number;reserved_credits:number;source_pages_limit:3};
 error:{code:string;message:string}|null;approved_prompt:string|null;approval_id:string|null;approved_at:string|null;quality_qualified:false;
};
const states:VideoPlanState[]=['queued','resolving','researching','planning','critiquing','repairing','ready','blocked','failed','uncertain','approved','expired','cancelled'];
const record=(v:unknown):v is Record<string,unknown>=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const has=(v:Record<string,unknown>,keys:string[])=>keys.every(key=>Object.hasOwn(v,key));
const exact=(v:Record<string,unknown>,keys:string[])=>Object.keys(v).length===keys.length&&has(v,keys);
const unicode=(v:string)=>Array.from(v).every(c=>{const n=c.codePointAt(0)!;return n<0xd800||n>0xdfff;});
const text=(v:unknown,min:number,max:number):v is string=>typeof v==='string'&&v.length<=max*2&&unicode(v)&&!v.includes('\0')&&Array.from(v).length>=min&&Array.from(v).length<=max;
const strings=(v:unknown,count:number,max:number):v is string[]=>Array.isArray(v)&&v.length<=count&&v.every(s=>text(s,1,max));
const integer=(v:unknown,min:number,max:number):v is number=>typeof v==='number'&&Number.isSafeInteger(v)&&v>=min&&v<=max;
const id=(v:unknown,max=160):v is string=>typeof v==='string'&&v.length<=max&&/^[a-zA-Z0-9][a-zA-Z0-9_.:-]*$/.test(v);
const hash=(v:unknown):v is string=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const timestamp=(v:unknown):v is string=>typeof v==='string'&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$/.test(v)&&Number.isFinite(Date.parse(v));
const unique=(v:string[])=>new Set(v).size===v.length;
const enumeration=(value:unknown,values:readonly string[]):value is string=>typeof value==='string'&&values.includes(value);
const publicURL=(v:unknown):v is string=>{
 if(!text(v,1,2048))return false;
 try{const u=new URL(v),h=u.hostname.toLowerCase();return u.protocol==='https:'&&!u.username&&!u.password&&(!u.port||u.port==='443')&&h.includes('.')&&!h.includes(':')&&!/^\d+(?:\.\d+){3}$/.test(h)&&!/(?:^|\.)(?:localhost|local|internal|test|invalid|example)$/.test(h);}
 catch{return false;}
};
/** Mirrors the protocol's sorted UTF-8 JSON hash; does not infer source truth. */
export function videoPlanningDigest(value:unknown):string{
 const stable=(v:unknown):unknown=>Array.isArray(v)?v.map(stable):record(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,stable(v[k])])):v;
 return sha256UTF8(JSON.stringify(stable(value)));
}
export function parseGroundedVideoProposal(value:unknown):GroundedVideoProposal|null{
 if(!record(value)||!exact(value,['schema_version','original_prompt','context','verified_facts','sources','corrections','creative_choices','scenes','compiled_prompt','grounding_sha256','proposal_sha256','requires_user_approval','quality_qualified','unresolved_questions'])||
  value.schema_version!=='video-grounded-proposal-v1'||!text(value.original_prompt,1,32000)||!text(value.compiled_prompt,1,2000)||
  value.requires_user_approval!==true||value.quality_qualified!==false||!hash(value.grounding_sha256)||!hash(value.proposal_sha256)||!strings(value.unresolved_questions,6,240))return null;
 const originalPrompt=value.original_prompt;
 const c=value.context;
 if(!record(c)||!exact(c,['kind','entities','research_queries','user_constraints','explicit_alternate_history','uncertainties'])||!enumeration(c.kind,['factual','creative'])||
  !strings(c.entities,8,160)||!strings(c.research_queries,4,240)||!strings(c.user_constraints,12,400)||typeof c.explicit_alternate_history!=='boolean'||!strings(c.uncertainties,6,240)||
  [c.entities,c.research_queries,c.user_constraints,c.uncertainties].some(v=>!unique(v))||c.user_constraints.some(s=>!originalPrompt.includes(s)))return null;
 if(!Array.isArray(value.sources)||value.sources.length>3||!Array.isArray(value.verified_facts)||value.verified_facts.length>8||
  !Array.isArray(value.creative_choices)||value.creative_choices.length>8||!Array.isArray(value.corrections)||value.corrections.length>4||
  !Array.isArray(value.scenes)||value.scenes.length<1||value.scenes.length>6)return null;
 const sources:VideoPlanningSource[]=[],facts:VideoPlanningFact[]=[],choices:GroundedVideoProposal['creative_choices']=[],corrections:GroundedVideoProposal['corrections']=[],scenes:VideoPlanningScene[]=[];
 for(const row of value.sources){
  if(!record(row)||!exact(row,['id','url','title','captured_at','expires_at','license','source_kind'])||!id(row.id,160)||!publicURL(row.url)||!text(row.title,1,400)||
   !text(row.license,1,400)||!enumeration(row.source_kind,['primary','encyclopedia'])||!timestamp(row.captured_at)||!timestamp(row.expires_at)||Date.parse(row.captured_at)>=Date.parse(row.expires_at))return null;
  sources.push({id:row.id,url:row.url,title:row.title,captured_at:row.captured_at,expires_at:row.expires_at,license:row.license,source_kind:row.source_kind as VideoPlanningSource['source_kind']});
 }
 if(!unique(sources.map(s=>s.id)))return null;
 for(const row of value.verified_facts){
  if(!record(row)||!exact(row,['id','source_id','quote','quote_sha256'])||!id(row.id,160)||!id(row.source_id,160)||!text(row.quote,1,1200)||!hash(row.quote_sha256)||
   row.quote_sha256!==sha256UTF8(row.quote)||!sources.some(s=>s.id===row.source_id))return null;
  facts.push({id:row.id,source_id:row.source_id,quote:row.quote,quote_sha256:row.quote_sha256});
 }
 if(!unique(facts.map(f=>f.id)))return null;
 for(const row of value.creative_choices){
  if(!record(row)||!exact(row,['id','text'])||!id(row.id,64)||!text(row.text,1,240))return null;
  choices.push({id:row.id,text:row.text});
 }
 if(!unique(choices.map(c=>c.id)))return null;
 for(const row of value.corrections){
  if(!record(row)||!exact(row,['original_text','replacement_fact_id','explanation'])||!text(row.original_text,1,400)||!value.original_prompt.includes(row.original_text)||
   !id(row.replacement_fact_id,160)||!facts.some(f=>f.id===row.replacement_fact_id)||!text(row.explanation,1,300))return null;
  corrections.push({original_text:row.original_text,replacement_fact_id:row.replacement_fact_id,explanation:row.explanation});
 }
 for(const [index,row]of value.scenes.entries()){
  if(!record(row)||!exact(row,['index','duration_seconds','description','fact_ids','creative_choice_ids'])||row.index!==index||!integer(row.duration_seconds,1,5)||!text(row.description,1,700)||
   !strings(row.fact_ids,8,160)||!unique(row.fact_ids)||row.fact_ids.some(v=>!facts.some(f=>f.id===v))||
   !strings(row.creative_choice_ids,8,160)||!unique(row.creative_choice_ids)||row.creative_choice_ids.some(v=>!choices.some(c=>c.id===v)))return null;
  if(c.kind==='factual'&&row.fact_ids.length===0)return null;
  scenes.push({index,duration_seconds:row.duration_seconds,description:row.description,fact_ids:[...row.fact_ids],creative_choice_ids:[...row.creative_choice_ids]});
 }
 const totalSeconds=scenes.reduce((n,s)=>n+s.duration_seconds,0);
 if(scenes.length!==Math.ceil(totalSeconds/5)||scenes.some((s,i)=>s.duration_seconds!==Math.min(5,totalSeconds-i*5))||c.explicit_alternate_history&&corrections.length>0)return null;
 if(facts.some(f=>!scenes.some(s=>s.fact_ids.includes(f.id))&&!corrections.some(c=>c.replacement_fact_id===f.id)))return null;
 const proposal:GroundedVideoProposal={schema_version:'video-grounded-proposal-v1',original_prompt:value.original_prompt,
  context:{kind:c.kind as VideoPlanningContext['kind'],entities:[...c.entities],research_queries:[...c.research_queries],user_constraints:[...c.user_constraints],explicit_alternate_history:c.explicit_alternate_history,uncertainties:[...c.uncertainties]},
  verified_facts:facts,sources,corrections,creative_choices:choices,scenes,compiled_prompt:value.compiled_prompt,grounding_sha256:value.grounding_sha256,proposal_sha256:value.proposal_sha256,requires_user_approval:true,quality_qualified:false,unresolved_questions:[...value.unresolved_questions]};
 const {proposal_sha256,...unsigned}=proposal;
 if(videoPlanningDigest(unsigned)!==proposal_sha256)return null;
 return proposal;
}

/** Validates bounded display/approval data. The parent also binds the current draft. */
export function parseVideoPlan(value:unknown):VideoPlan|null{
 const keys=['schema_version','id','workspace_id','project_id','capability_id','duration_seconds','original_prompt','draft_sha256','created_at','expires_at','state','proposal','critic','stages','budget','error','approved_prompt','approval_id','approved_at','quality_qualified'];
 if(!record(value)||!has(value,keys)||value.schema_version!=='video-plan-v1'||!id(value.id)||!id(value.workspace_id)||!(value.project_id===null||id(value.project_id))||!id(value.capability_id)||
  !integer(value.duration_seconds,1,30)||!text(value.original_prompt,1,32000)||!hash(value.draft_sha256)||!timestamp(value.created_at)||!timestamp(value.expires_at)||Date.parse(value.created_at)>=Date.parse(value.expires_at)||
  !states.includes(value.state as VideoPlanState)||value.quality_qualified!==false)return null;
 const outputFormat=value.output_format===undefined?undefined:parseVideoOutputFormat(value.output_format);
 if(value.output_format!==undefined&&!outputFormat)return null;
 const proposal=value.proposal===null?null:parseGroundedVideoProposal(value.proposal);
 if(value.proposal!==null&&!proposal||proposal&&(proposal.original_prompt!==value.original_prompt||proposal.scenes.reduce((n,s)=>n+s.duration_seconds,0)!==value.duration_seconds))return null;
 const b=value.budget;
 if(!record(b)||!exact(b,['max_model_calls','model_calls_used','max_credits','charged_credits','reserved_credits','source_pages_limit'])||b.max_model_calls!==6||b.max_credits!==120||b.source_pages_limit!==3||
  !integer(b.model_calls_used,0,6)||!integer(b.charged_credits,0,120)||!integer(b.reserved_credits,0,120)||b.charged_credits+b.reserved_credits>120)return null;
 if(!Array.isArray(value.stages)||value.stages.length>12)return null;
 const stages:VideoPlan['stages']=[];
 for(const row of value.stages){
  if(!record(row)||!exact(row,['id','agent','label','status','summary'])||!id(row.id,80)||!text(row.agent,1,100)||!text(row.label,1,160)||!enumeration(row.status,['pending','running','completed','failed','blocked'])||!text(row.summary,0,600))return null;
  stages.push({id:row.id,agent:row.agent,label:row.label,status:row.status as VideoPlan['stages'][number]['status'],summary:row.summary});
 }
 if(!unique(stages.map(s=>s.id)))return null;
 let critic:VideoPlanningCritic|null=null;
 if(value.critic!==null){
  const row=value.critic;
  if(!record(row)||!exact(row,['verdict','issues','checked_fact_ids'])||!enumeration(row.verdict,['pass','revise','block'])||!Array.isArray(row.issues)||row.issues.length>8||!strings(row.checked_fact_ids,8,160)||!unique(row.checked_fact_ids)||
   row.checked_fact_ids.some(v=>!proposal?.verified_facts.some(f=>f.id===v)))return null;
  const issues:VideoPlanningCritic['issues']=[];
  for(const item of row.issues){
   if(!record(item)||!has(item,['code','message'])||Object.keys(item).some(k=>!['code','message','scene_index'].includes(k))||!id(item.code,80)||!text(item.message,1,400)||
    Object.hasOwn(item,'scene_index')&&!integer(item.scene_index,0,(proposal?.scenes.length??1)-1))return null;
   issues.push({code:item.code,message:item.message,...(Object.hasOwn(item,'scene_index')?{scene_index:item.scene_index as number}:{})});
  }
  const checked=row.checked_fact_ids;
  if(row.verdict==='pass'&&proposal&&(checked.length!==proposal.verified_facts.length||proposal.verified_facts.some(f=>!checked.includes(f.id))))return null;
  critic={verdict:row.verdict as VideoPlanningCritic['verdict'],issues,checked_fact_ids:[...row.checked_fact_ids]};
 }
 let error:VideoPlan['error']=null;
 if(value.error!==null){if(!record(value.error)||!exact(value.error,['code','message'])||!id(value.error.code,80)||!text(value.error.message,1,600))return null;error={code:value.error.code,message:value.error.message};}
 if(!(value.approved_prompt===null||text(value.approved_prompt,1,2000))||!(value.approval_id===null||id(value.approval_id))||!(value.approved_at===null||timestamp(value.approved_at)))return null;
 const bindings=[value.approved_prompt,value.approval_id,value.approved_at],completeBindings=bindings.every(v=>v!==null),anyBindings=bindings.some(v=>v!==null);
 if(value.state==='approved'?!completeBindings:anyBindings&&!(value.state==='expired'&&completeBindings))return null;
 if(['ready','approved'].includes(String(value.state))&&(!proposal||proposal.unresolved_questions.length>0||critic?.verdict!=='pass'||critic.issues.length>0||error!==null||proposal.context.kind==='factual'&&(!proposal.verified_facts.length||!proposal.sources.length)))return null;
 return {schema_version:'video-plan-v1',id:value.id,workspace_id:value.workspace_id,project_id:value.project_id,capability_id:value.capability_id,duration_seconds:value.duration_seconds,original_prompt:value.original_prompt,draft_sha256:value.draft_sha256,created_at:value.created_at,expires_at:value.expires_at,state:value.state as VideoPlanState,
  ...(outputFormat?{output_format:outputFormat}:{}),proposal,critic,stages,budget:{max_model_calls:6,model_calls_used:b.model_calls_used,max_credits:120,charged_credits:b.charged_credits,reserved_credits:b.reserved_credits,source_pages_limit:3},error,approved_prompt:value.approved_prompt,approval_id:value.approval_id,approved_at:value.approved_at,quality_qualified:false};
}

export function videoPlanMatchesFormat(plan:VideoPlan,parameters:Record<string,unknown>,expected?:VideoOutputFormat|null):boolean{
 const requested=parameters.resolution!==undefined||parameters.aspect_ratio!==undefined;
 if(!requested)return plan.output_format===undefined;
 const format=plan.output_format;if(!format)return false;
 if(format.resolution!==parameters.resolution||format.aspect_ratio!==parameters.aspect_ratio
  ||parameters.width!==undefined&&format.width!==parameters.width||parameters.height!==undefined&&format.height!==parameters.height)return false;
 return !expected||Object.keys(expected).every(key=>format[key as keyof VideoOutputFormat]===expected[key as keyof VideoOutputFormat]);
}

export const videoPlanPending=(plan:VideoPlan)=>['queued','resolving','researching','planning','critiquing','repairing'].includes(plan.state);
export function videoPlanApprovalError(plan:VideoPlan,value:string,{maxLength,now=Date.now(),stale=false}:{maxLength:number;now?:number;stale?:boolean}):string|null{
 if(stale)return 'Your request or settings changed. Prepare a new proposal before approving.';
 if(!Number.isFinite(now)||!timestamp(plan.expires_at)||Date.parse(plan.expires_at)<=now||plan.state==='expired')return 'This proposal expired. Prepare a new proposal before approving.';
 if(!['ready','approved'].includes(plan.state))return videoPlanPending(plan)?'Wait for the scene plan and critic check to finish.':'This plan is not ready for approval. Edit your request and prepare a new proposal.';
 if(plan.state==='approved'&&(!plan.approval_id||!plan.approved_prompt||!timestamp(plan.approved_at)||Date.parse(plan.approved_at)>now+5000||value!==plan.approved_prompt))return 'Continue creation must use the exact approved prompt. Reload the original plan before continuing.';
 if(!plan.proposal||plan.proposal.unresolved_questions.length>0||plan.critic?.verdict!=='pass'||plan.critic.issues.length)return 'The critic check has not passed. Edit your request before creating.';
 if(plan.proposal.context.kind==='factual'&&(!plan.proposal.verified_facts.length||!plan.proposal.sources.length))return 'Approved evidence is unavailable for this factual request. Edit your request before creating.';
 if(plan.proposal.sources.some(s=>!timestamp(s.expires_at)||!timestamp(s.captured_at)||Date.parse(s.expires_at)<=now||Date.parse(s.captured_at)>now+5000))return 'The source evidence expired or could not be verified. Prepare a new proposal before approving.';
 return videoPromptSuggestionError(value,maxLength);
}
