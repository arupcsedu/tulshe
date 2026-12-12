/** Synthetic response records for UI boundary tests; never live source evidence. */
import {sha256UTF8} from '../src/registeredJSON';
import {videoPlanningDigest,type GroundedVideoProposal,type VideoPlan} from '../src/videoPlanning';
export const VIDEO_PLANNING_NOW=Date.parse('2026-12-12T18:00:00Z');
export const originalVideoRequest='Create a video of D-Day fighting at Omaha Beach in 1945. No text.';
export const videoPlanFixture=():VideoPlan=>{
 const quote='The Normandy landings at Omaha Beach took place on June 6, 1944.';
 const proposal:GroundedVideoProposal={schema_version:'video-grounded-proposal-v1',original_prompt:originalVideoRequest,
  context:{kind:'factual',entities:['D-Day','Omaha Beach'],research_queries:['D-Day Omaha Beach date'],user_constraints:['No text.'],explicit_alternate_history:false,uncertainties:[]},
  verified_facts:[{id:'fact_date',source_id:'source_history',quote,quote_sha256:sha256UTF8(quote)}],
  sources:[{id:'source_history',url:'https://www.army.mil/article/247137/first_army_played_key_role_on_d_day',title:'Synthetic historical UI fixture',license:'Synthetic UI fixture; no live source evidence.',source_kind:'primary',captured_at:'2026-12-12T17:59:00Z',expires_at:'2026-12-12T19:00:00Z'}],
  corrections:[{original_text:'1945',replacement_fact_id:'fact_date',explanation:'D-Day at Omaha Beach was on June 6, 1944; approve this historical correction or edit your request.'}],
  creative_choices:[{id:'choice_camera',text:'Follow a small group from beside the water in one continuous shot.'}],
  scenes:[{index:0,duration_seconds:5,description:'A historical reenactment at Omaha Beach on June 6, 1944: a small group of American infantry moves through the surf toward the beach under defensive fire.',fact_ids:['fact_date'],creative_choice_ids:['choice_camera']}],
  compiled_prompt:'A historical reenactment at Omaha Beach, Normandy, on June 6, 1944. A small group of American infantry in period clothing moves through the surf toward the beach under defensive fire. Follow them from beside the water in one continuous shot. No text.',
  grounding_sha256:'a'.repeat(64),proposal_sha256:'',requires_user_approval:true,quality_qualified:false,unresolved_questions:[]};
 const {proposal_sha256:_,...unsigned}=proposal;proposal.proposal_sha256=videoPlanningDigest(unsigned);
 return {schema_version:'video-plan-v1',id:'vplan_'+'1'.repeat(32),workspace_id:'workspace_alpha',project_id:'project_video_grounding',capability_id:'video-wan22',duration_seconds:5,
  original_prompt:originalVideoRequest,draft_sha256:'b'.repeat(64),created_at:'2026-12-12T17:59:00Z',expires_at:'2026-12-12T19:00:00Z',state:'ready',proposal,
  critic:{verdict:'pass',issues:[],checked_fact_ids:['fact_date']},stages:[
   {id:'context',agent:'Context resolver',label:'Understand the request',status:'completed',summary:'Identified the historical event and requested action.'},
   {id:'research',agent:'Source researcher',label:'Check approved source passages',status:'completed',summary:'Captured source evidence for the date and place.'},
   {id:'planner',agent:'Scene director',label:'Prepare visible scene actions',status:'completed',summary:'Separated source-backed facts from proposed camera choices.'},
   {id:'critic',agent:'Scene critic',label:'Check evidence and scene consistency',status:'completed',summary:'Checked every selected source passage and the proposed scene.'}],
  budget:{max_model_calls:6,model_calls_used:3,max_credits:120,charged_credits:60,reserved_credits:0,source_pages_limit:3},error:null,approved_prompt:null,approval_id:null,approved_at:null,quality_qualified:false};
};
export function resignVideoProposal(plan:VideoPlan):VideoPlan{
 if(plan.proposal){const {proposal_sha256:_,...unsigned}=plan.proposal;plan.proposal.proposal_sha256=videoPlanningDigest(unsigned);}
 return plan;
}
export function creativeVideoPlanFixture():VideoPlan{
 const plan=videoPlanFixture(),proposal=plan.proposal!;
 plan.original_prompt=proposal.original_prompt='A blue cube slowly rotates. No text.';
 proposal.context={kind:'creative',entities:['blue cube'],research_queries:[],user_constraints:['No text.'],explicit_alternate_history:false,uncertainties:[]};
 proposal.verified_facts=[];proposal.sources=[];proposal.corrections=[];proposal.creative_choices=[{id:'choice_camera',text:'Use a static studio camera.'}];
 proposal.scenes=[{index:0,duration_seconds:5,description:'A blue cube slowly rotates in a plain studio.',fact_ids:[],creative_choice_ids:['choice_camera']}];
 proposal.compiled_prompt='A blue cube slowly rotates in a plain studio. Use a static camera. No text.';plan.critic!.checked_fact_ids=[];
 return resignVideoProposal(plan);
}
