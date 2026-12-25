/** Actual App with synthetic intercepted HTTP. No training or GPU actions. */
import {test,expect,type Page} from '@playwright/test';
import feed from '../../../../contracts/fixtures/capabilities.json' with {type:'json'};
import session from '../../../../contracts/fixtures/session.json' with {type:'json'};
import {labSchema,labExperiment} from '../modelLabFixture';
import {curriculumFixture} from '../curriculumFixture';
import {campaignExecutionFixture} from '../campaignExecutionFixture';
import {campaignPipelineFixture} from '../campaignPipelineFixture';
import planningFixture from '../planningPreviewFixture.json' with {type:'json'};
import {engineeringCatalog,engineeringOriginal,engineeringStatus} from '../engineeringBootstrapFixture';
import dependencyFixture from '../dependencyIntakeFixture.json' with {type:'json'};
import type {CampaignRun} from '../../src/modelLab/campaignExecution';
import type {CurriculumCampaign} from '../../src/modelLab/curriculum';
import type {ProductionSchema} from '../../src/modelLab/productionEvaluation';
import {privatePreviewSchema as previewSchemaFixture,privatePreviewExperiment,privatePreviewWorkflowFixture} from '../privateVideoPreviewFixture';
import {createHash} from 'node:crypto';
test.skip(process.env.TULSHE_MODEL_LAB_UI_REGRESSION!=='1','Use the dedicated CPU-only Model lab configuration.');
const WEB='http://127.0.0.1:5197';
type WorkspaceRole='owner'|'admin'|'editor'|'viewer'|'billing_manager';
async function studio(page:Page,{signedIn=true,readonly=false,lostACK=false,empty=false,noRecord=false,delayDetail=false,artifacts=false,corruptArtifact=false,role='owner',newCandidate=false,pendingAdmission=false,lostCampaignACK=false,reviewPacket=false,rejectCampaignStepup=false,sourceReviewer=true,lostSourceACK=false,versionedCampaign=false,lostRevisionACK=false,rejectRevisionBusy=false,revisionRefreshFailure=false,staleRevisionHead=false,production=false,lostProductionACK=false,staleProductionHead=false,productionMP4=false,executionReady=false,lostExecutionACK=false,preview=false,lostPreviewACK=false}:{signedIn?:boolean;readonly?:boolean;lostACK?:boolean;empty?:boolean;noRecord?:boolean;delayDetail?:boolean;artifacts?:boolean;corruptArtifact?:boolean;role?:WorkspaceRole;newCandidate?:boolean;pendingAdmission?:boolean;lostCampaignACK?:boolean;reviewPacket?:boolean;rejectCampaignStepup?:boolean;sourceReviewer?:boolean;lostSourceACK?:boolean;versionedCampaign?:boolean;lostRevisionACK?:boolean;rejectRevisionBusy?:boolean;revisionRefreshFailure?:boolean;staleRevisionHead?:boolean;production?:boolean;lostProductionACK?:boolean;staleProductionHead?:boolean;productionMP4?:boolean;executionReady?:boolean;lostExecutionACK?:boolean;preview?:boolean;lostPreviewACK?:boolean}={}){
 const schema=labSchema(),experiment=labExperiment(),counts={create:0,recover:0,cancel:0,review:0},bodies:unknown[]=[],unexpected:string[]=[];let revoked=false,recorded=!empty,releaseDetail=()=>{},revisionRefreshFailed=false;const waitingDetail=new Promise<void>(resolve=>{releaseDetail=resolve;});
 const reads={versions:0,billing:0,purchases:0,stepups:0};const artifactReads:string[]=[];const curriculum=curriculumFixture(),campaignCounts={create:0,reads:0,packet:0,sourceReads:0,sourceWrites:0,revisions:0,recovery:0},recordedRevisions=new Map<string,CurriculumCampaign>();
 const executionCounts={reads:0,create:0,recovery:0,cancel:0},executionBodies:unknown[]=[];let executionRun:CampaignRun|null=null;
 const productionCounts={reads:0,create:0},productionBodies:unknown[]=[];let productionBudgetRejection=false;
 const previewCounts={reads:0,create:0},previewBodies:unknown[]=[];const previewSchema=previewSchemaFixture(preview);let previewSessionShort=false;if(readonly)previewSchema.authorization={can_create:false,reason:'Read-only workspace member'};
 const jobReads:string[]=[],measurementJobs=new Map<string,unknown>();
 const privateSchema:ProductionSchema={schema_version:'ltx-production-evaluation-ui-v1',authorization:{can_create:production&&!readonly,reason:readonly?'Read-only workspace member':production?null:'No current approved private serving pair is available.'},
  approved_pairs:production?[{id:'private_pair_one',label:'Synthetic private pair',campaign_id:'campaign_current',head_epoch:1,pair_digest:'a'.repeat(64),adapter_sha256:'b'.repeat(64),source_adapter_campaign_id:'campaign_original',parameters:{duration_seconds:5,resolution:'480p',aspect_ratio:'16:9',seed:42,num_inference_steps:30},budgets:{max_credits:630,max_execution_seconds:3600,max_storage_bytes:33554432},quality_qualified:false}]:[],limitations:['Private serving qualification only. Quality and release remain unqualified.']};
 const sourceSummary={packet_digest:'b'.repeat(64),counts:{total:0,approve:0,reject:0,needs_correction:0},own_review:null as null|{id:string;request_id:string;packet_digest:string;decision:string;submitted_at:string},authorization:{can_submit:sourceReviewer&&!readonly,reason:sourceReviewer?null:'The campaign operator cannot review their own work.'},purpose:'Source review does not qualify model quality, the metric or a release.'};
 const identity=()=>({...session,workspaces:[...session.workspaces.map(workspace=>({...workspace,role})),{id:'workspace_beta',name:'Beta Studio',plan:'creator',role:'owner'}]});
 if(newCandidate){schema.versions=schema.versions.filter(version=>version.kind==='baseline');experiment.status='running';experiment.candidate_version_id=null;}
const gif=Buffer.from('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7','base64'),adapter=Buffer.from('synthetic-adapter-fixture');
 const mp4=Buffer.from('000000186674797069736f6d0000020069736f6d69736f32','hex'); // Transport/checksum fixture, not a playable generated video.
 const zip=Buffer.from('504b0506000000000000000000000000000000000000','hex');
 if(reviewPacket)curriculum.stages[0].campaign={id:'campaign_synthetic',request_id:'source_review',state:'data_ready',config_sha256:'a'.repeat(64),dataset_id:'kubric5d-tiny-v1',revision:1,head_epoch:1,is_current:true,dataset_manifest_digest:'c'.repeat(64),review_packet:{filename:'source-review.zip',mime_type:'application/zip',size_bytes:zip.length,sha256:createHash('sha256').update(zip).digest('hex'),packet_digest:'b'.repeat(64),examples:12,review_windows:24,human_reviews:0,purpose:'Source camera/caption/timing review; not model-quality approval.',url:'/v1/model-lab/curriculum/campaigns/campaign_synthetic/review-packet'}};
 if(versionedCampaign){curriculum.stages[0].campaign={...(curriculum.stages[0].campaign??{id:'campaign_synthetic',request_id:'version_one',state:'planned',config_sha256:'a'.repeat(64),dataset_id:'kubric5d-tiny-v1',revision:1,head_epoch:1,is_current:true}),revision:1,head_epoch:1,is_current:true,supersedes_campaign_id:null};curriculum.stages[0].history=[{...curriculum.stages[0].campaign}];}
 if(artifacts)experiment.artifacts=['baseline','candidate'].map(variant=>({filename:variant+'-sample1.gif',sha256:createHash('sha256').update(gif).digest('hex'),size_bytes:gif.length,mime_type:'image/gif',role:'preview',variant,sample_id:'sample1',seed:42,url:`/v1/model-lab/experiments/${experiment.id}/artifacts/${variant}-sample1.gif`})).concat([{filename:'adapter.safetensors',sha256:createHash('sha256').update(adapter).digest('hex'),size_bytes:adapter.length,mime_type:'application/octet-stream',role:'adapter',url:`/v1/model-lab/experiments/${experiment.id}/artifacts/adapter.safetensors`}]);
 if(productionMP4){experiment.operation='production_evaluation';experiment.candidate_version_id=null;experiment.candidate_adapter_sha256='b'.repeat(64);experiment.artifacts=['baseline','candidate'].map(variant=>({filename:variant+'.mp4',sha256:createHash('sha256').update(mp4).digest('hex'),size_bytes:mp4.length,mime_type:'video/mp4',role:variant+'-preview',variant,sample_id:'production-pair-seed-42',seed:42,url:`/v1/model-lab/experiments/${experiment.id}/artifacts/${variant}.mp4`}));}
 if(readonly){schema.authorization={can_create:false,can_cancel:false,can_review:false,reason:'Read-only workspace member'};curriculum.authorization={can_setup:false,reason:'Read-only workspace member'};}
 await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),path=url.pathname,method=req.method();
  if(!['http:','https:'].includes(url.protocol))return route.continue();if(url.origin!==WEB){unexpected.push('foreign request');return route.abort();}
  if(!path.startsWith('/v1/'))return route.continue();const reply=(value:unknown,status=200)=>route.fulfill({status,json:value});
  if(path==='/v1/auth/config')return reply({fixture_login_enabled:true,oidc_enabled:false,step_up_methods:['fixture'],web_sign_in_url:'',web_step_up_url:'',platforms:{}});if(path==='/v1/me')return signedIn?reply(identity()):reply({detail:{code:'unauthenticated',message:'Sign in required.'}},401);
  if(method==='GET'){
   if(['/v1/auth/sessions','/v1/auth/identities',`/v1/workspaces/workspace_alpha/members`,`/v1/workspaces/workspace_alpha/support-grants`,`/v1/workspaces/workspace_alpha/invites`,`/v1/workspaces/workspace_alpha/audit`].includes(path))return reply({items:[]});
   if(path==='/v1/billing/plans')return reply({currency:'USD',plans:{creator:{price_minor:0,credits:50000,active_jobs:2,retention_days:30}},packs:[]});
   if(path==='/v1/workspaces/workspace_alpha/settings')return reply({name:'Synthetic workspace',spend_ceiling:500,monthly_spend_ceiling:5000,per_job_spend_ceiling:500,retention_days:30,provider_allowlist:[],training_opt_in:false});
   if(path==='/v1/billing/config'){reads.billing++;return ['owner','admin','billing_manager'].includes(role)?reply({fixture_enabled:false,channels:{},owner_token:'synthetic-fixture'}):reply({detail:{code:'permission_denied',message:'Billing access is required.'}},403);}
   if(path==='/v1/purchases'){reads.purchases++;return ['owner','admin','billing_manager'].includes(role)?reply({items:[]}):reply({detail:{code:'permission_denied',message:'Billing access is required.'}},403);}
   if(path==='/v1/model-lab/versions'){reads.versions++;return reply({versions:schema.versions});}
   if(path==='/v1/capabilities')return reply({...feed,chat:{enabled:false}});
   if(['/v1/projects','/v1/jobs','/v1/assets/uploads'].includes(path))return reply({items:[],next_cursor:null});
   if(path==='/v1/billing/credits')return reply({workspace_id:'workspace_alpha',available_credits:50000,paid_credits:50000,held_credits:0});
   if(path.startsWith('/v1/jobs/')){const id=decodeURIComponent(path.split('/').at(-1)!);if(Object.values(experiment.production_jobs?.jobs??{}).some(job=>job?.id===id)){jobReads.push(id);const value=await measurementJobs.get(id);if(value&&typeof value==='object'&&'statusCode'in value)return reply((value as {body:unknown}).body,(value as {statusCode:number}).statusCode);return value?reply(value):reply({detail:{code:'not_found',message:'No retained synthetic observation.'}},404);}}
   if(path==='/v1/notifications/unread-count')return reply({count:0});
   if(path.startsWith('/v1/model-lab/')&&revoked)return reply({detail:{code:'model_lab_forbidden',message:'Model lab access was removed.'}},403);
   const execPath=path.match(/^\/v1\/model-lab\/curriculum\/campaigns\/([^/]+)\/execution$/);
   if(execPath){executionCounts.reads++;const value=campaignExecutionFixture(decodeURIComponent(execPath[1]),executionReady);value.authorization.can_setup=!readonly;value.head_epoch=curriculum.stages[0].campaign?.head_epoch??1;value.runs=executionRun?[executionRun]:[];return reply(value);}
   if(path.includes('/curriculum/campaigns/')&&path.includes('/runs/by-request/')){executionCounts.recovery++;return executionRun&&path.endsWith('/'+encodeURIComponent(executionRun.request_id))?reply(executionRun):reply({detail:{code:'model_lab_campaign_run_not_found',message:'No original execution recorded.'}},404);}
   if(path.endsWith('/runs/run_synthetic'))return executionRun?reply(executionRun):reply({detail:{code:'model_lab_campaign_run_not_found',message:'No run.'}},404);
   if(path.includes('/curriculum/campaigns/')&&path.endsWith('/safety'))return reply({run_id:path.split('/').at(-2),admitted:false,cases:[],quality_qualified:false});
   if(path==='/v1/model-lab/curriculum'){campaignCounts.reads++;if(revisionRefreshFailure&&campaignCounts.revisions>0&&!revisionRefreshFailed){revisionRefreshFailed=true;return reply({detail:{code:'unavailable',message:'Campaign status is temporarily unavailable.'}},503);}return reply(req.headers()['x-workspace-id']==='workspace_beta'?{...curriculum,authorization:{can_setup:false,reason:'Beta has no dataset campaigns.'},stages:curriculum.stages.map(stage=>({...stage,campaign:null,history:[]}))}:curriculum);}
   if(path.startsWith('/v1/model-lab/curriculum/campaigns/by-request/')){campaignCounts.recovery++;const original=recordedRevisions.get(decodeURIComponent(path.split('/').at(-1)!));return original?reply({...original,is_current:original.id===curriculum.stages[0].campaign?.id,dataset_id:'kubric5d-tiny-v1'}):reply({detail:{code:'model_lab_campaign_not_found',message:'No original campaign is recorded.'}},404);}
   if(path==='/v1/model-lab/curriculum/campaigns/campaign_synthetic/review-packet'){campaignCounts.packet++;expect(req.headers()['x-workspace-id']).toBe('workspace_alpha');return route.fulfill({status:200,contentType:'application/zip',body:corruptArtifact?Buffer.from(zip).fill(0):zip});}
   if(path==='/v1/model-lab/curriculum/campaigns/campaign_synthetic/source-reviews'){campaignCounts.sourceReads++;expect(req.headers()['x-workspace-id']).toBe('workspace_alpha');return reply(sourceSummary);}
   if(path.startsWith(`/v1/model-lab/experiments/${experiment.id}/artifacts/`)){expect(req.headers()['x-workspace-id']).toBe('workspace_alpha');artifactReads.push(path);const name=path.split('/').at(-1),source=name?.endsWith('.mp4')?mp4:name==='adapter.safetensors'?adapter:gif;return route.fulfill({status:200,contentType:name?.endsWith('.mp4')?'video/mp4':name==='adapter.safetensors'?'application/octet-stream':'image/gif',body:corruptArtifact?Buffer.from(source).fill(0):source});}
   if(path==='/v1/model-lab/private-video-preview/schema'){previewCounts.reads++;return reply(req.headers()['x-workspace-id']==='workspace_beta'?previewSchemaFixture(false):previewSchema);}
   if(path==='/v1/model-lab/production-evaluation/schema'){productionCounts.reads++;return reply(req.headers()['x-workspace-id']==='workspace_beta'?{...privateSchema,authorization:{can_create:false,reason:'No approved private pairs in Beta.'},approved_pairs:[]}:privateSchema);}
   if(path==='/v1/model-lab/schema')return reply(req.headers()['x-workspace-id']==='workspace_beta'?{...schema,datasets:[],authorization:{can_create:false,can_cancel:false,can_review:false,reason:'Beta has no experiments.'}}:schema);
   if(path==='/v1/model-lab/experiments')return reply({experiments:recorded&&req.headers()['x-workspace-id']!=='workspace_beta'?[experiment]:[],next_cursor:null});
   if(path.startsWith('/v1/model-lab/experiments/by-request/')){counts.recover++;return recorded?reply(experiment):reply({detail:{code:'experiment_not_found',message:'No experiment recorded.'}},404);}
   if(path==='/v1/model-lab/experiments/'+experiment.id){if(delayDetail)await waitingDetail;return reply(experiment);}
  }
  if(method==='POST'&&path==='/v1/model-lab/curriculum/campaigns/campaign_synthetic/runs'){executionCounts.create++;const body=req.postDataJSON();executionBodies.push(body);expect(Object.keys(body).sort()).toEqual(['budget','comparison_ids','device','matrix_digest','request_id']);expect(body.device).toBe(0);expect(req.headers()['idempotency-key']).toBe(body.request_id);expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);expect(req.headers()['x-workspace-id']).toBe('workspace_alpha');if(!executionReady)return reply({detail:{code:'model_lab_source_reviews_required',message:'Independent reviews required.'}},409);executionRun={id:'run_synthetic',campaign_id:'campaign_synthetic',head_epoch:1,request_id:body.request_id,config_sha256:'d'.repeat(64),operation:'validation',status:'queued',device:body.device,budget:body.budget,cancel_requested:false,error_code:null,attempts:[{id:'attempt_synthetic',comparison_id:'S02',status:'queued',error_code:null}],events:[{role:'master',kind:'admitted',detail:{synthetic:true},created_at:'2026-12-19T23:00:00Z'}]};if(lostExecutionACK)return route.abort('failed');return reply(executionRun,201);}
  if(method==='POST'&&path.endsWith('/runs/run_synthetic/cancel')){executionCounts.cancel++;if(!executionRun)throw new Error('Missing synthetic run');executionRun={...executionRun,status:'cancel_requested',cancel_requested:true};return reply(executionRun);}
  if(method==='POST'&&path==='/v1/auth/step-up'){reads.stepups++;return reply({verified:true,expires_at:'2099-01-01T00:00:00Z'});}
  if(method==='POST'&&path==='/v1/model-lab/private-video-previews'){previewCounts.create++;const body=req.postDataJSON();previewBodies.push(body);expect(Object.keys(body).sort()).toEqual(['duration_seconds','expected_head_epoch','expected_profile_sha256','profile_id','prompt','request_id']);expect(body.expected_profile_sha256).toBe(previewSchema.profiles[0].profile_digest);expect(req.headers()['idempotency-key']).toBe(body.request_id);expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);expect(req.headers()['x-workspace-id']).toBe('workspace_alpha');if(previewSessionShort){previewSessionShort=false;previewSchema.authorization={can_create:false,reason:'Sign out and sign in again before starting a long comparison.'};return reply({detail:{code:'model_lab_private_preview_session_short',message:'Sign out and sign in again before starting a long comparison.'}},403);}Object.assign(experiment,privatePreviewExperiment(body.request_id,body.duration_seconds,body.prompt));recorded=!noRecord;if(lostPreviewACK)return route.abort('failed');return reply(experiment,201);}
  if(method==='POST'&&path==='/v1/model-lab/production-evaluations'){productionCounts.create++;const body=req.postDataJSON();productionBodies.push(body);expect(Object.keys(body).sort()).toEqual(['approved_pair_id','expected_head_epoch','request_id']);expect(req.headers()['idempotency-key']).toBe(body.request_id);expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);expect(req.headers()['x-workspace-id']).toBe('workspace_alpha');if(productionBudgetRejection){productionBudgetRejection=false;return reply({detail:{code:'member_spend_ceiling',message:'The remaining member allowance cannot cover this frozen experiment budget.'}},429);}if(staleProductionHead){staleProductionHead=false;privateSchema.approved_pairs=[{...privateSchema.approved_pairs[0],id:'private_pair_corrected',head_epoch:2,pair_digest:'c'.repeat(64)}];return reply({detail:{code:'campaign_head_changed',message:'The campaign head changed. Refresh approved private pairs.'}},409);}Object.assign(experiment,{operation:'production_evaluation',request_id:body.request_id,status:'queued',candidate_version_id:null});recorded=!noRecord;if(lostProductionACK)return route.abort('failed');return reply(experiment,201);}
  if(method==='POST'&&path==='/v1/model-lab/curriculum/campaigns/campaign_synthetic/revisions'){campaignCounts.revisions++;const body=req.postDataJSON();expect(req.headers()['idempotency-key']).toBe(body.request_id);expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);expect(req.headers()['x-workspace-id']).toBe('workspace_alpha');expect(body.expected_head_epoch).toBe(1);expect(body.reason.length).toBeGreaterThanOrEqual(20);if(staleRevisionHead){staleRevisionHead=false;curriculum.stages[0].campaign={id:'campaign_revision_three',request_id:'another_operator_request',dataset_id:'kubric5d-tiny-v1',state:'planned',config_sha256:'d'.repeat(64),revision:3,head_epoch:3,is_current:true};curriculum.stages[0].history=[];return reply({detail:{code:'campaign_head_changed',message:'The campaign head changed. Refresh its current version.'}},409);}if(rejectRevisionBusy){rejectRevisionBusy=false;return reply({detail:{code:'campaign_revision_busy',message:'Active GPU work must finish before changing the campaign version.'}},409);}const previous={...curriculum.stages[0].campaign!,is_current:false};curriculum.stages[0].campaign={id:'campaign_revision_two',request_id:body.request_id,state:'planned',config_sha256:'d'.repeat(64),dataset_id:'kubric5d-tiny-v1',revision:2,head_epoch:2,is_current:true,supersedes_campaign_id:previous.id};recordedRevisions.set(body.request_id,{...curriculum.stages[0].campaign});curriculum.stages[0].history=[{...curriculum.stages[0].campaign},previous];if(lostRevisionACK)return route.abort('failed');return reply(curriculum.stages[0].campaign,201);}
  if(method==='POST'&&path==='/v1/model-lab/curriculum/campaigns/campaign_synthetic/source-reviews'){campaignCounts.sourceWrites++;const body=req.postDataJSON();expect(req.headers()['idempotency-key']).toBe(body.request_id);expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);expect(req.headers()['x-workspace-id']).toBe('workspace_alpha');expect(body.packet_digest).toBe(sourceSummary.packet_digest);expect(body.items).toHaveLength(24);sourceSummary.own_review={id:'source_review_fixture',request_id:body.request_id,packet_digest:body.packet_digest,decision:body.overall_decision,submitted_at:'2026-12-18T12:00:00Z'};sourceSummary.counts={total:1,approve:0,reject:0,needs_correction:1};if(lostSourceACK)return route.abort('failed');return reply(sourceSummary,201);}
  if(method==='POST'&&path==='/v1/model-lab/curriculum/campaigns'){campaignCounts.create++;const body=req.postDataJSON();expect(req.headers()['idempotency-key']).toBe(body.request_id);expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);expect(body.dataset_id).toBe('kubric5d-tiny-v1');if(rejectCampaignStepup){rejectCampaignStepup=false;return reply({detail:{code:'step_up_required',message:'Verify your identity before creating the campaign.'}},403);}curriculum.stages[0].campaign={id:'campaign_synthetic',request_id:body.request_id,state:'planned',config_sha256:'a'.repeat(64),dataset_id:'kubric5d-tiny-v1',revision:1,head_epoch:1,is_current:true};if(lostCampaignACK)return route.abort('failed');return reply(curriculum.stages[0].campaign,201);}
  if(method==='POST'&&path==='/v1/model-lab/experiments'){counts.create++;const body=req.postDataJSON();expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);expect(req.headers()['idempotency-key']).toBe(body.request_id);expect(req.headers()['x-workspace-id']).toBe('workspace_alpha');bodies.push(body);Object.assign(experiment,{request_id:body.request_id,status:'queued',config:{parameters:body,evaluation:{cohort_digest:'synthetic-cohort'}}});recorded=!noRecord;if(lostACK)return route.abort('failed');return reply(experiment,202);}
  if(method==='POST'&&path==='/v1/model-lab/experiments/'+experiment.id+'/cancel'){counts.cancel++;Object.assign(experiment,{status:'cancel_requested'});return reply(experiment);}
  if(method==='POST'&&path==='/v1/model-lab/experiments/'+experiment.id+'/reviews'){counts.review++;const body=req.postDataJSON();experiment.reviews.push({kind:body.kind,decision:body.decision,evidence_id:body.evidence_id,reviewer_id:'independent-synthetic-reviewer',created_at:'2026-12-17T19:00:00Z'});return reply(experiment);}
  unexpected.push(method+' '+path);return reply({detail:{code:'unexpected_fixture_call',message:'No live API calls are allowed.'}},418);
 });
 if(pendingAdmission)await page.addInitScript(()=>sessionStorage.setItem('tulshe:submission:user_alice:workspace_alpha:model-lab',JSON.stringify({requestID:'request_synthetic_pending_123456',userID:'user_alice',workspaceID:'workspace_alpha'})));
 await page.goto(WEB+'/#/model-lab');return {schema,experiment,counts,bodies,unexpected,artifactReads,reads,curriculum,campaignCounts,executionCounts,executionBodies,productionCounts,productionBodies,privateSchema,previewCounts,previewBodies,previewSchema,jobReads,measurementJobs,denyPreviewSessionOnce(){previewSessionShort=true;},denyProductionBudgetOnce(){productionBudgetRejection=true;},advanceCampaignHead(dropHistory=false){const previous=curriculum.stages[0].campaign!;curriculum.stages[0].campaign={...previous,id:'campaign_revision_three',request_id:'another_operator_request',revision:3,head_epoch:3};curriculum.stages[0].history=dropHistory?[]:[{...previous,is_current:false}];},publishCandidate(){experiment.candidate_version_id='candidate_synthetic';schema.versions.push({id:'candidate_synthetic',kind:'candidate',state:'experimental',label:'Actual synthetic server candidate',experiment_id:experiment.id});},finishDetail:releaseDetail,commit(){recorded=true;},revoke(){revoked=true;}};
}
function measuredVideo(f:Awaited<ReturnType<typeof studio>>,variant:'baseline'|'candidate'='baseline'){
 const pair={pair_digest:'a'.repeat(64),settings_digest:'c'.repeat(64),prompt_digest:'d'.repeat(64),reference_digest:null,adapter_sha256:'b'.repeat(64),parameters:{duration_seconds:5,width:854,height:480},runtime:{runtime_image_digest:'sha256:'+'e'.repeat(64)}};
 f.experiment.config.production=pair;f.experiment.status='running';
 const sha=f.experiment.artifacts!.find(artifact=>artifact.variant===variant)!.sha256;
 const child={id:'job_measurements_'+variant,state:'completed',charge_state:'settled',charged_credits:225,released_credits:0,asset_id:'asset_'+variant,output_sha256:sha};
 f.experiment.production_jobs={jobs:{...f.experiment.production_jobs?.jobs,[variant]:child},engineering_completed:false,quality_qualified:false,release_qualified:false};
 const manifest={canonical_job_id:child.id,job_id:child.id,asset_id:child.asset_id,workspace_id:'workspace_alpha',variant,sha256:sha,pair_digest:pair.pair_digest,settings_digest:pair.settings_digest,prompt_digest:pair.prompt_digest,reference_digest:null,
  adapter_sha256:variant==='candidate'?pair.adapter_sha256:null,runtime_image_digest:pair.runtime.runtime_image_digest,native_execution_verified:true,native_process_drained:true,prior_profile_restored:true,synthetic:false,decode_sandbox:{full_decode:true},completion_seconds:143.25,duration_ms:5000,frame_count:120,frame_rate:24,width:854,height:480,codec:'h264+aac'};
 const job={id:child.id,workspace_id:'workspace_alpha',state:'completed',mode:'video',route:'native-story-video',result:{assets:[manifest]}};
 f.measurementJobs.set(child.id,job);return {child,manifest,job};
}
test('resource profiles distinguish exact host pipeline and GPU reservation from unmeasured old probes',async({page})=>{
 const f=await studio(page,{versionedCampaign:true});
 const old={config_digest:'a'.repeat(64),image_digest:'sha256:'+'b'.repeat(64),executor_digest:'c'.repeat(64),engine_digest:'d'.repeat(64),trial_id:'S02',physical_device:0,native_action_id:'old_resource',updates:2,measurements:{elapsed_seconds:23,peak_vram_bytes:38497799168}};
 f.curriculum.stages[0].campaign!.resource_profiles=[old,{...old,native_action_id:'host_resource',measurements:{...old.measurements,
  source_kind:'signed_host_engineering_result',input_records:4,pipeline_wall_seconds:118.830175168,
  pipeline_scope:'host_entry_through_post_cleanup_before_telemetry_persistence',reserved_gpu_seconds:31.635865454,
  reserved_gpu_scope:'controller_admission_reserved_device_seconds'}}];
 const panel=page.getByRole('region',{name:'Dataset campaign sequence'});
 await panel.getByRole('button',{name:'Refresh dataset campaigns'}).click();await panel.getByText('Native prerequisite checks (2)',{exact:true}).click();
 const table=panel.getByRole('table',{name:'Measured resource probes by physical GPU'});
 await expect(table.getByRole('columnheader',{name:'Whole host pipeline'})).toBeVisible();
 await expect(table.getByRole('columnheader',{name:'GPU reservation'})).toBeVisible();
 await expect(table.getByRole('cell',{name:'118.83 s',exact:true})).toBeVisible();
 await expect(table.getByRole('cell',{name:'31.64 s',exact:true})).toBeVisible();
 await expect(table.getByRole('cell',{name:'Unmeasured',exact:true})).toHaveCount(2);
 await expect(panel).toContainText('GPU reservation includes CPU and idle time');
 expect(f.counts.create).toBe(0);expect(f.productionCounts.create).toBe(0);expect(f.campaignCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('custom comparison binds one prompt and 20–30 second editable duration to both models',async({page})=>{
 const f=await studio(page,{preview:true,empty:true}),panel=page.getByRole('region',{name:'Custom video comparison'}),start=panel.getByRole('button',{name:'Generate baseline and candidate'}),consent=panel.getByRole('checkbox');
 await expect(panel.getByRole('heading',{name:'Private video comparison',exact:true})).toBeInViewport();
 await expect(start).toBeDisabled();await panel.getByLabel('Private candidate',{exact:true}).selectOption('private_preview_synthetic');
 await panel.getByLabel('Comparison scene prompt',{exact:true}).fill('Shot 1: a blue glass bird circles the tower.\nShot 2: a slow camera pan reveals the sea.');
 const duration=panel.getByRole('textbox',{name:'Comparison duration (seconds)',exact:true});await expect(duration).toHaveValue('20');
 await expect(panel.getByRole('slider',{name:'Video duration',exact:true})).toBeVisible();await expect(panel).toContainText('630 credits for both videos and nine agent calls');
 await consent.check();await expect(start).toBeEnabled();await duration.fill('31');await expect(start).toBeDisabled();await expect(consent).not.toBeChecked();
 await duration.fill('30');await consent.check();await panel.getByLabel('Comparison scene prompt',{exact:true}).fill('  \nA blue glass bird circles an original tower. The camera slowly pans toward the sea.\n  ');await expect(consent).not.toBeChecked();
 await consent.check();await panel.getByRole('button',{name:'Decrease video duration'}).click();await expect(duration).toHaveValue('29');await expect(consent).not.toBeChecked();
 await duration.fill('30');await consent.check();await start.click();await expect(page.getByRole('region',{name:'Experiment status'})).toContainText('queued');
 await expect(panel).toContainText('Custom comparison recorded.');await expect(panel.getByRole('button',{name:'Check original custom comparison'})).toHaveCount(0);
 expect(f.previewCounts.create).toBe(1);expect(f.previewBodies[0]).toEqual({request_id:expect.any(String),profile_id:'private_preview_synthetic',expected_head_epoch:1,expected_profile_sha256:'a'.repeat(64),prompt:'A blue glass bird circles an original tower. The camera slowly pans toward the sea.',duration_seconds:30});expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('timed comparison requires one current shared timeline before generating',async({page})=>{
 const fixture=await studio(page,{preview:true});
 const panel=page.getByRole('region',{name:'Custom video comparison'});
 fixture.previewSchema.timeline_preview_supported=true;
 const prompt='One uninterrupted take.\n[0:00–0:08] Watch the rover wait.\n[0:08–0:30] The rover drives away.';
 const timelineSha256='1'.repeat(64);
 const timeline={schema_version:'ltx-timeline-v1',duration_seconds:30,frame_rate:24,global_description:'One uninterrupted take.',beats:[
  {id:'beat-001',start_frame:0,end_frame:192,text:'Watch the rover wait.',hold:false},
  {id:'beat-002',start_frame:192,end_frame:720,text:'The rover drives away.',hold:false},
 ]};
 let creates=0;
 await page.route('**/v1/model-lab/private-video-preview/timeline',async route=>{
  const body=route.request().postDataJSON();
  if(body.prompt!==prompt||body.duration_seconds!==30){
   return route.fulfill({status:422,json:{detail:{code:'model_lab_private_preview_timeline_invalid',message:'The final beat must end at the selected duration.'}}});
  }
  return route.fulfill({json:{schema_version:'ltx-timeline-preview-v1',quality_qualified:false,timed:true,timeline,timeline_sha256:timelineSha256}});
 });
 await page.route('**/v1/model-lab/private-video-previews',async route=>{
  creates++;
  const body=route.request().postDataJSON();
  expect(body.prompt).toBe(prompt);expect(body.duration_seconds).toBe(30);
  const experiment=privatePreviewExperiment(body.request_id,30,prompt);
  const production=experiment.config.production as {preview_scope:object;settings?:object};
  Object.assign(production.preview_scope,{schema_version:'ltx-private-video-preview-scope-v2',timeline_sha256:timelineSha256});
  production.settings={timeline};
  return route.fulfill({status:201,json:experiment});
 });
 await panel.getByRole('button',{name:'Refresh comparison profiles'}).click();
 await panel.getByLabel('Private candidate',{exact:true}).selectOption('private_preview_synthetic');
 const draft=panel.getByLabel('Comparison scene prompt',{exact:true});
 const generate=panel.getByRole('button',{name:'Generate baseline and candidate'});
 await draft.fill(prompt);
 await expect(panel.getByText('The final beat must end at the selected duration.')).toBeVisible();
 await expect(generate).toBeDisabled();
 const duration=panel.getByRole('textbox',{name:'Comparison duration (seconds)'});
 await duration.fill('30');await duration.blur();
 const storyboard=panel.getByRole('region',{name:'Shared video timeline'});
 await expect(storyboard.getByRole('listitem')).toHaveCount(2);
 await panel.getByRole('checkbox').check();await expect(generate).toBeEnabled();
 await draft.fill(prompt+' Hold.');
 await expect(generate).toBeDisabled();
 await expect(storyboard).toHaveCount(0);
 await draft.fill(prompt);
 await expect(storyboard.getByRole('listitem')).toHaveCount(2);
 await expect(generate).toBeDisabled();
 await panel.getByRole('checkbox').check();await generate.click();
 await expect(panel).toContainText('Custom comparison recorded.');
 expect(creates).toBe(1);expect(fixture.unexpected).toEqual([]);
});

test('custom comparison displays accepted inference role labels and preserves original job and task states',async({page})=>{
 const f=await studio(page),{experiment}=privatePreviewWorkflowFixture();Object.assign(f.experiment,experiment);
 await page.reload();await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Agent workflow'});
 await expect(panel.getByRole('article')).toHaveCount(7);const compatibility=panel.getByRole('article',{name:'Adapter compatibility developer',exact:true}),execution=panel.getByRole('article',{name:'Adapter and execution verifier',exact:true});
 await expect(compatibility).toContainText('Original training_developer state retained.');await expect(compatibility.locator('.lab-status')).toHaveText('completed');await expect(execution).toContainText('Original training_verifier state retained.');await expect(execution.locator('.lab-status')).toHaveText('pending');
 const jobs=page.getByRole('region',{name:'Canonical video jobs'});await expect(jobs.getByLabel('Baseline video status',{exact:true})).toHaveText('processing');await expect(jobs).toContainText('job_original_preview_baseline');await expect(jobs.getByLabel('Candidate video status',{exact:true})).toContainText('Waiting for baseline completion and restoration');
 expect(f.counts.create).toBe(0);expect(f.previewCounts.create).toBe(0);expect(f.productionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('custom comparison lost acknowledgement keeps a prompt-free receipt and recovers only its original request',async({page})=>{
 const f=await studio(page,{preview:true,empty:true,lostPreviewACK:true}),panel=page.getByRole('region',{name:'Custom video comparison'});
 await panel.getByLabel('Private candidate',{exact:true}).selectOption('private_preview_synthetic');await panel.getByLabel('Comparison scene prompt',{exact:true}).fill('A red paper boat circles a blue pond under a slow overhead camera.');await panel.getByRole('checkbox').check();await panel.getByRole('button',{name:'Generate baseline and candidate'}).click();
 await expect(panel.getByRole('button',{name:'Check original custom comparison'})).toBeEnabled();
 const raw=await page.evaluate(()=>sessionStorage.getItem('tulshe:submission:user_alice:workspace_alpha:model-lab-private-video-preview'));expect(Object.keys(JSON.parse(raw!)).sort()).toEqual(['requestID','userID','workspaceID']);expect(raw).not.toContain('boat');
 expect(await page.evaluate(()=>sessionStorage.getItem('tulshe:submission:user_alice:workspace_alpha:model-lab-production'))).toBeNull();
 await page.reload();await expect(panel.getByRole('button',{name:'Generate baseline and candidate'})).toBeDisabled();await panel.getByRole('button',{name:'Check original custom comparison'}).click();await expect(panel).toContainText('Recovered the original custom comparison. No generation was resubmitted.');
 expect(f.previewCounts.create).toBe(1);expect(f.counts.recover).toBe(1);expect(f.productionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('custom comparison missing original remains blocked and its uncertain receipt does not cross workspaces',async({page})=>{
 const f=await studio(page,{preview:true,empty:true,lostPreviewACK:true,noRecord:true}),panel=page.getByRole('region',{name:'Custom video comparison'});
 await panel.getByLabel('Private candidate',{exact:true}).selectOption('private_preview_synthetic');await panel.getByLabel('Comparison scene prompt',{exact:true}).fill('A slow orbit around an original crystal tower.');await panel.getByRole('checkbox').check();await panel.getByRole('button',{name:'Generate baseline and candidate'}).click();
 await page.reload();await panel.getByRole('button',{name:'Check original custom comparison'}).click();await expect(panel.getByRole('alert')).toContainText('No original comparison is recorded yet');await expect(panel.getByRole('button',{name:'Generate baseline and candidate'})).toBeDisabled();
 await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption('workspace_beta');await expect(panel.getByRole('button',{name:'Check original custom comparison'})).toHaveCount(0);await expect(panel.getByLabel('Private candidate',{exact:true})).toBeDisabled();
 expect(f.previewCounts.create).toBe(1);expect(f.counts.recover).toBe(1);expect(f.unexpected).toEqual([]);
});
test('custom comparison requires renewed consent after a profile authority refresh',async({page})=>{
 const f=await studio(page,{preview:true,empty:true}),panel=page.getByRole('region',{name:'Custom video comparison'});
 await panel.getByLabel('Private candidate',{exact:true}).selectOption('private_preview_synthetic');await panel.getByLabel('Comparison scene prompt',{exact:true}).fill('A slow orbit around an original crystal tower.');await panel.getByRole('checkbox').check();await expect(panel.getByRole('button',{name:'Generate baseline and candidate'})).toBeEnabled();
 f.previewSchema.profiles[0].profile_digest='9'.repeat(64);await panel.getByRole('button',{name:'Refresh comparison profiles'}).click();await expect(panel.getByRole('checkbox')).not.toBeChecked();await expect(panel.getByRole('button',{name:'Generate baseline and candidate'})).toBeDisabled();expect(f.previewCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('custom comparison unavailable profile never submits long native generation',async({page})=>{
 const f=await studio(page,{preview:false}),panel=page.getByRole('region',{name:'Custom video comparison'});await expect(panel).toContainText('No private custom comparison profile is available');await expect(panel.getByLabel('Private candidate',{exact:true})).toBeDisabled();await expect(panel.getByRole('button',{name:'Generate baseline and candidate'})).toBeDisabled();expect(f.previewCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('custom comparison short session is a pre-admission refusal with sign-in guidance and no uncertain receipt',async({page})=>{
 const f=await studio(page,{preview:true,empty:true}),panel=page.getByRole('region',{name:'Custom video comparison'});f.denyPreviewSessionOnce();
 await panel.getByLabel('Private candidate',{exact:true}).selectOption('private_preview_synthetic');await panel.getByLabel('Comparison scene prompt',{exact:true}).fill('A camera slowly orbits the original crystal tower.');await panel.getByRole('checkbox').check();await panel.getByRole('button',{name:'Generate baseline and candidate'}).click();
 await expect(panel.getByRole('alert')).toContainText('Sign out and sign in again');await expect(panel.getByRole('button',{name:'Check original custom comparison'})).toHaveCount(0);
 expect(await page.evaluate(()=>sessionStorage.getItem('tulshe:submission:user_alice:workspace_alpha:model-lab-private-video-preview'))).toBeNull();
 await panel.getByRole('button',{name:'Refresh comparison profiles'}).click();await expect(panel).toContainText('Sign out and sign in again');await expect(panel.getByLabel('Private candidate',{exact:true}).locator('option[value="private_preview_synthetic"]')).toHaveCount(1);await expect(panel.getByLabel('Private candidate',{exact:true})).toBeDisabled();
 expect(f.previewCounts.create).toBe(1);expect(f.counts.recover).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production requires explicit pair and ceiling approval before one exact admission',async({page})=>{
 const f=await studio(page,{production:true,empty:true}),panel=page.getByRole('region',{name:'Private production evaluation'}),start=panel.getByRole('button',{name:'Start private video comparison'});
 await expect(start).toBeDisabled();await panel.getByLabel('Approved private pair',{exact:true}).selectOption('private_pair_one');await expect(panel).toContainText('630 credits · 3600 seconds · 32 MiB');await expect(panel).toContainText('5 seconds · 480p · 16:9 · seed 42');await expect(start).toBeDisabled();
 await panel.getByRole('checkbox',{name:/I reviewed this fixed private pair/}).check();await start.click();await expect(page.getByRole('region',{name:'Experiment status'})).toContainText('queued');
 expect(f.productionCounts.create).toBe(1);expect(f.productionBodies[0]).toEqual({request_id:expect.any(String),approved_pair_id:'private_pair_one',expected_head_epoch:1});expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production lost acknowledgement reloads with GET-only recovery and no saved prompt',async({page})=>{
 const f=await studio(page,{production:true,empty:true,lostProductionACK:true}),panel=page.getByRole('region',{name:'Private production evaluation'});
 await panel.getByLabel('Approved private pair',{exact:true}).selectOption('private_pair_one');await panel.getByRole('checkbox',{name:/I reviewed this fixed private pair/}).check();await panel.getByRole('button',{name:'Start private video comparison'}).click();await expect(panel.getByRole('button',{name:'Check original private evaluation'})).toBeEnabled();
 const raw=await page.evaluate(()=>sessionStorage.getItem('tulshe:submission:user_alice:workspace_alpha:model-lab-production'));expect(Object.keys(JSON.parse(raw!)).sort()).toEqual(['requestID','userID','workspaceID']);
 await page.reload();await expect(panel.getByRole('button',{name:'Start private video comparison'})).toBeDisabled();await panel.getByRole('button',{name:'Check original private evaluation'}).click();await expect(panel).toContainText('Recovered the original private evaluation. No generation was resubmitted.');
 expect(f.productionCounts.create).toBe(1);expect(f.counts.recover).toBe(1);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production missing original remains status-only after reload',async({page})=>{
 const f=await studio(page,{production:true,empty:true,lostProductionACK:true,noRecord:true}),panel=page.getByRole('region',{name:'Private production evaluation'});
 await panel.getByLabel('Approved private pair',{exact:true}).selectOption('private_pair_one');await panel.getByRole('checkbox',{name:/I reviewed this fixed private pair/}).check();await panel.getByRole('button',{name:'Start private video comparison'}).click();await page.reload();await panel.getByRole('button',{name:'Check original private evaluation'}).click();await expect(panel.getByRole('alert')).toContainText('No original evaluation is recorded yet');await expect(panel.getByRole('button',{name:'Start private video comparison'})).toBeDisabled();
 expect(f.productionCounts.create).toBe(1);expect(f.counts.recover).toBe(1);expect(f.unexpected).toEqual([]);
});
test('private production stale head clears pending consent and loads a newly registered pair explicitly',async({page})=>{
 const f=await studio(page,{production:true,empty:true,staleProductionHead:true}),panel=page.getByRole('region',{name:'Private production evaluation'});
 await panel.getByLabel('Approved private pair',{exact:true}).selectOption('private_pair_one');await panel.getByRole('checkbox',{name:/I reviewed this fixed private pair/}).check();await panel.getByRole('button',{name:'Start private video comparison'}).click();await expect(panel.getByRole('alert')).toContainText('head changed');await expect(panel.getByRole('button',{name:'Check original private evaluation'})).toHaveCount(0);
 expect(await page.evaluate(()=>sessionStorage.getItem('tulshe:submission:user_alice:workspace_alpha:model-lab-production'))).toBeNull();await panel.getByRole('button',{name:'Refresh private pairs'}).click();await expect(panel.getByLabel('Approved private pair',{exact:true}).locator('option[value="private_pair_corrected"]')).toHaveCount(1);await panel.getByLabel('Approved private pair',{exact:true}).selectOption('private_pair_corrected');await expect(panel.getByRole('checkbox',{name:/I reviewed this fixed private pair/})).not.toBeChecked();await expect(panel.getByRole('button',{name:'Start private video comparison'})).toBeDisabled();
 expect(f.productionCounts.create).toBe(1);expect(f.productionCounts.reads).toBeGreaterThanOrEqual(2);expect(f.unexpected).toEqual([]);
});
test('private production budget refusal clears only a proven pre-insert pending request',async({page})=>{
 const f=await studio(page,{production:true,empty:true}),panel=page.getByRole('region',{name:'Private production evaluation'});f.denyProductionBudgetOnce();
 await panel.getByLabel('Approved private pair',{exact:true}).selectOption('private_pair_one');await panel.getByRole('checkbox',{name:/I reviewed this fixed private pair/}).check();await panel.getByRole('button',{name:'Start private video comparison'}).click();
 await expect(panel.getByRole('alert')).toContainText('remaining member allowance');await expect(panel.getByRole('button',{name:'Check original private evaluation'})).toHaveCount(0);expect(await page.evaluate(()=>sessionStorage.getItem('tulshe:submission:user_alice:workspace_alpha:model-lab-production'))).toBeNull();
 await panel.getByRole('button',{name:'Refresh private pairs'}).click();await expect(panel.getByRole('checkbox',{name:/I reviewed this fixed private pair/})).not.toBeChecked();await expect(panel.getByRole('button',{name:'Start private video comparison'})).toBeDisabled();await expect(page.getByRole('region',{name:'Experiment status'})).toHaveCount(0);
 expect(f.productionCounts.create).toBe(1);expect(f.counts.recover).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
for(const readonly of [false,true])test(`private production ${readonly?'read-only operator':'unavailable runtime'} never admits native jobs`,async({page})=>{
 const f=await studio(page,{production:readonly,readonly}),panel=page.getByRole('region',{name:'Private production evaluation'});await expect(panel).toContainText(readonly?'Read-only workspace member':'No current approved private serving pair');await expect(panel.getByLabel('Approved private pair',{exact:true})).toBeDisabled();await expect(panel.getByRole('button',{name:'Start private video comparison'})).toBeDisabled();expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production MP4 previews use authenticated checksum-verified canonical files without generation',async({page})=>{
 const f=await studio(page,{productionMP4:true});await page.getByRole('button',{name:'lab_synthetic completed · private video comparison',exact:false}).click();const panel=page.getByRole('region',{name:'Verified experiment artifacts'});
 await panel.getByRole('button',{name:'Load baseline preview'}).click();await expect(panel.locator('video[aria-label="baseline result for production-pair-seed-42, generation seed 42"]')).toHaveAttribute('src',/^blob:/);await panel.getByRole('button',{name:'Load candidate preview'}).click();await expect(panel.locator('video[aria-label="candidate result for production-pair-seed-42, generation seed 42"]')).toHaveAttribute('controls','');
 expect(f.artifactReads).toHaveLength(2);expect(f.artifactReads.every(path=>path.endsWith('.mp4'))).toBe(true);expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production never renders a checksum-mismatched MP4 preview',async({page})=>{
 const f=await studio(page,{productionMP4:true,corruptArtifact:true});await page.getByRole('button',{name:'lab_synthetic completed · private video comparison',exact:false}).click();const panel=page.getByRole('region',{name:'Verified experiment artifacts'});await panel.getByRole('button',{name:'Load baseline preview'}).click();await expect(panel.getByRole('alert')).toContainText('checksum');await expect(panel.locator('video')).toHaveCount(0);expect(f.artifactReads).toHaveLength(1);expect(f.productionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production shows only actual canonical video states as the original jobs progress',async({page})=>{
 const f=await studio(page,{productionMP4:true});f.experiment.status='running';f.experiment.artifacts=[];
 const baseline={id:'job_baseline_original',state:'processing',charge_state:'reserved',charged_credits:0,released_credits:0};
 f.experiment.production_jobs={jobs:{baseline},engineering_completed:false,quality_qualified:false,release_qualified:false};
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Canonical video jobs'}),base=panel.getByRole('article',{name:'Baseline video job'}),candidate=panel.getByRole('article',{name:'Candidate video job'});
 await expect(base.getByRole('status',{name:'Baseline video status'})).toHaveText('processing');await expect(base).toContainText('job_baseline_original');await expect(base).toHaveAttribute('aria-busy','true');await expect(base.locator('.processing-orbit')).toHaveCount(1);
 await expect(candidate.getByRole('status',{name:'Candidate video status'})).toHaveText('Waiting for baseline completion and restoration');await expect(candidate.locator('code')).toHaveCount(0);await expect(panel.locator('progress,[role="progressbar"]')).toHaveCount(0);await expect(panel).not.toContainText('%');
 await expect(page.getByRole('table').locator('caption').filter({hasText:'Recorded paired evaluation'})).toContainText('Approved adapter SHA-256 '+'b'.repeat(64));await expect(page.getByRole('region',{name:'Verified experiment artifacts'}).getByRole('heading',{name:'Baseline and candidate videos'})).toBeVisible();
 const candidateJob={id:'job_candidate_original',state:'processing',charge_state:'reserved',charged_credits:0,released_credits:0};
 f.experiment.production_jobs={jobs:{baseline:{...baseline,state:'completed',charge_state:'settled',charged_credits:225},candidate:candidateJob},engineering_completed:false,quality_qualified:false,release_qualified:false};
 await expect(base.getByRole('status',{name:'Baseline video status'})).toHaveText('completed',{timeout:12000});await expect(base).toHaveAttribute('aria-busy','false');await expect(candidate).toContainText('job_candidate_original');await expect(candidate.getByRole('status',{name:'Candidate video status'})).toHaveText('processing');await expect(candidate).toHaveAttribute('aria-busy','true');
 f.experiment.production_jobs={jobs:{baseline:{...baseline,state:'completed',charge_state:'settled',charged_credits:225},candidate:{...candidateJob,state:'completed',charge_state:'settled',charged_credits:225}},engineering_completed:true,quality_qualified:false,release_qualified:false};f.experiment.status='completed';
 await expect(candidate.getByRole('status',{name:'Candidate video status'})).toHaveText('completed',{timeout:12000});await expect(candidate).toHaveAttribute('aria-busy','false');await expect(panel.locator('.processing-orbit')).toHaveCount(0);expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production failed parent leaves an absent candidate explicitly not admitted',async({page})=>{
 const f=await studio(page,{productionMP4:true});f.experiment.status='failed';f.experiment.artifacts=[];f.experiment.production_jobs={jobs:{baseline:{id:'job_failed_original',state:'failed',charge_state:'released',charged_credits:0,released_credits:225}},engineering_completed:false,quality_qualified:false,release_qualified:false};
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Canonical video jobs'});await expect(panel.getByRole('article',{name:'Baseline video job'})).toContainText('failed');await expect(panel.getByRole('status',{name:'Candidate video status'})).toHaveText('Not admitted');await expect(panel).not.toContainText('Waiting for baseline');await expect(panel.locator('.processing-orbit')).toHaveCount(0);await expect(panel.getByRole('article',{name:'Candidate video job'}).locator('code')).toHaveCount(0);expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
const phaseTimingFixture=()=>({schema_version:'tulshe-model-lab-phase-summary-v1',status:'recorded',records:[
 {phase:'media',label:'Baseline video',role:null,variant:'baseline',status:'measured',wall_seconds:143.25,scope:'one_video_request_with_ordinary_moderation_and_cleanup',budget_qualified:false},
 {phase:'agent',label:'Data verifier',role:'data_verifier',variant:null,status:'pending',wall_seconds:null,scope:'one_canonical_model_agent_call_with_cleanup',budget_qualified:false}],
 quality_qualified:false,gpu_busy_measured:false,operating_cost_measured:false});
test('prospective timing displays measured and pending work without generation or qualification',async({page})=>{
 const f=await studio(page,{productionMP4:true});f.experiment.phase_timings=phaseTimingFixture();
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Recorded execution time'});
 await expect(panel.getByRole('table')).toContainText('143.25 s');await expect(panel.getByRole('row').filter({hasText:'Data verifier'})).toContainText('Waiting for confirmation');
 await expect(panel.getByRole('row').filter({hasText:'Data verifier'})).toContainText('Not recorded');await expect(panel).toContainText('GPU busy time and operating cost are unmeasured');
 await expect(panel).toContainText('does not qualify model quality');expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('prospective timing keeps historical unrecorded time distinct from zero',async({page})=>{
 const f=await studio(page,{productionMP4:true});f.experiment.phase_timings={...phaseTimingFixture(),status:'unrecorded',records:[]};
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Recorded execution time'});
 await expect(panel).toContainText('No prospective timing was collected');await expect(panel.getByRole('table')).toHaveCount(0);await expect(panel).not.toContainText('0.00 s');expect(f.productionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('prospective timing withholds an unsupported scope instead of labelling it wall time',async({page})=>{
 const f=await studio(page,{productionMP4:true}),summary=phaseTimingFixture();summary.records[0].scope='kernel_gpu_seconds';f.experiment.phase_timings=summary;
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Recorded execution time'});
 await expect(panel).toContainText('unavailable or unsupported');await expect(panel.getByRole('table')).toHaveCount(0);await expect(panel).not.toContainText('143.25');expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('prospective timing clears measured rows when a refreshed summary claims unsupported qualification',async({page})=>{
 const f=await studio(page,{productionMP4:true});f.experiment.status='running';f.experiment.phase_timings=phaseTimingFixture();
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Recorded execution time'});await expect(panel.getByRole('table')).toContainText('143.25 s');
 f.experiment.phase_timings={...phaseTimingFixture(),gpu_busy_measured:true};
 await expect(panel.getByRole('table')).toHaveCount(0,{timeout:12000});await expect(panel).toContainText('unavailable or unsupported');await expect(panel).not.toContainText('143.25');expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('prospective timing disappears when its workspace changes',async({page})=>{
 const f=await studio(page,{productionMP4:true});f.experiment.phase_timings=phaseTimingFixture();
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();await expect(page.getByRole('region',{name:'Recorded execution time'})).toContainText('143.25 s');
 await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption('workspace_beta');
 await expect(page.getByText('Beta has no experiments.',{exact:false})).toBeVisible();await expect(page.getByRole('region',{name:'Recorded execution time'})).toHaveCount(0);await expect(page.getByText('143.25 s',{exact:true})).toHaveCount(0);expect(f.productionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production measurements fetch only completed jobs and bind actual pipeline observations',async({page})=>{
 const f=await studio(page,{productionMP4:true}),{child}=measuredVideo(f);f.experiment.production_jobs!.jobs.candidate={id:'job_candidate_processing',state:'processing',charge_state:'reserved',charged_credits:0,released_credits:0};
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Recorded video measurements'});
 await expect(panel.getByRole('table')).toContainText('143.25 s');await expect(panel).toContainText('854 × 480');await expect(panel).toContainText('h264+aac');await expect(panel.getByRole('row').filter({hasText:child.id})).toContainText('120');await expect(panel).toContainText('verification, model loading, rendering and encoding');await expect(panel).not.toContainText('GPU time');
 expect([...new Set(f.jobReads)]).toEqual([child.id]);expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production measurements hide a SHA-mismatched completed response',async({page})=>{
 const f=await studio(page,{productionMP4:true}),{child,manifest}=measuredVideo(f);manifest.sha256='0'.repeat(64);
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Recorded video measurements'});await expect(panel.getByRole('status')).toContainText('unavailable or their job binding changed');await expect(panel.getByRole('table')).toHaveCount(0);await expect(panel).not.toContainText('143.25');expect([...new Set(f.jobReads)]).toEqual([child.id]);expect(f.productionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production measurements report expired completed children without requesting redacted jobs',async({page})=>{
 const f=await studio(page,{productionMP4:true});measuredVideo(f);measuredVideo(f,'candidate');
 f.experiment.status='completed';f.experiment.artifacts=[];
 for(const variant of ['baseline','candidate']as const){const child=f.experiment.production_jobs!.jobs[variant]!;delete child.output_sha256;delete child.asset_id;}
 f.measurementJobs.clear();
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Recorded video measurements'});
 await expect(panel.getByRole('status')).toHaveText('Measurements are unavailable for one or more completed videos. Their retained details may have expired or are no longer accessible.');
 await expect(panel).not.toContainText('Measurements appear after');await expect(panel.getByRole('table')).toHaveCount(0);await expect(panel).not.toContainText('143.25');
 expect(f.jobReads).toEqual([]);expect(f.artifactReads).toEqual([]);expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production measurements keep a retained child while identifying an unavailable completed child',async({page})=>{
 const f=await studio(page,{productionMP4:true}),{child:baseline}=measuredVideo(f);const {child:candidate}=measuredVideo(f,'candidate');
 f.experiment.status='completed';f.experiment.artifacts=[];delete f.experiment.production_jobs!.jobs.candidate!.output_sha256;delete f.experiment.production_jobs!.jobs.candidate!.asset_id;f.measurementJobs.delete(candidate.id);
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Recorded video measurements'});
 await expect(panel.getByRole('table')).toContainText('143.25 s');await expect(panel.getByRole('row')).toHaveCount(2);await expect(panel.getByRole('row').filter({hasText:baseline.id})).toContainText('854 × 480');
 await expect(panel.getByRole('status')).toContainText('Measurements are unavailable for one or more completed videos.');await expect(panel).not.toContainText('Measurements appear after');
 expect([...new Set(f.jobReads)]).toEqual([baseline.id]);expect(f.artifactReads).toEqual([]);expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production measurements keep the waiting state while video jobs are pending',async({page})=>{
 const f=await studio(page,{productionMP4:true});f.experiment.status='running';f.experiment.artifacts=[];
 f.experiment.production_jobs={jobs:{baseline:{id:'job_waiting_measurement',state:'processing',charge_state:'reserved',charged_credits:0,released_credits:0}},engineering_completed:false,quality_qualified:false,release_qualified:false};
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Recorded video measurements'});
 await expect(panel).toContainText('Measurements appear after a video job completes.');await expect(panel).not.toContainText('Measurements are unavailable');await expect(panel.getByRole('table')).toHaveCount(0);
 expect(f.jobReads).toEqual([]);expect(f.artifactReads).toEqual([]);expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production measurements discard a delayed response after a workspace change',async({page})=>{
 const f=await studio(page,{productionMP4:true}),{child,job}=measuredVideo(f);let release=()=>{};f.measurementJobs.set(child.id,new Promise(resolve=>{release=()=>resolve(job);}));
 await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();await expect.poll(()=>f.jobReads.length).toBeGreaterThan(0);await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption('workspace_beta');release();await expect(page.getByText('Beta has no experiments.',{exact:false})).toBeVisible();await expect(page.getByRole('region',{name:'Recorded video measurements'})).toHaveCount(0);await expect(page.getByText('143.25 s',{exact:true})).toHaveCount(0);expect(f.productionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('private production measurements clear prior observations if a later child read is forbidden',async({page})=>{
 const f=await studio(page,{productionMP4:true});measuredVideo(f);await page.getByRole('button',{name:/lab_synthetic.*private video comparison/}).click();const panel=page.getByRole('region',{name:'Recorded video measurements'});await expect(panel.getByRole('table')).toContainText('143.25 s');
 const {child}=measuredVideo(f,'candidate');f.measurementJobs.set(child.id,{statusCode:403,body:{detail:{code:'permission_denied',message:'Retained observation access removed.'}}});await expect(panel.getByRole('table')).toHaveCount(0,{timeout:12000});await expect(panel).not.toContainText('143.25');expect(f.productionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('dataset progression displays real pending gates and locks later datasets without starting training',async({page})=>{
 const f=await studio(page,{readonly:true});const panel=page.getByRole('region',{name:'Dataset campaign sequence'});await expect(panel.getByRole('article',{name:'Kubric-5D Tiny',exact:true})).toContainText('Verified dataset import');
 for(const label of ['Multiface subset','Selected DL3DV scenes','FineVideo subset'])await expect(panel.getByRole('article',{name:label,exact:true})).toContainText('Locked');
 await expect(panel.getByRole('button',{name:'Create Kubric-5D Tiny campaign'})).toBeDisabled();await panel.getByText('Required techniques (0/10 completed)',{exact:true}).click();await expect(panel.getByText('T9: Technique 9',{exact:true})).toBeVisible();expect(f.campaignCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('full campaign controls expose seven agents and preserve real prerequisite blockers',async({page})=>{
 const f=await studio(page,{reviewPacket:true});const panel=page.getByRole('region',{name:'Full campaign execution'});
 await expect(panel).toContainText('Independent source, caption and timing reviews are required.');
 await expect(panel.getByRole('button',{name:'Start selected comparisons'})).toBeDisabled();
 await panel.getByText('Seven coordinating agents',{exact:true}).click();
 for(const label of ['data developer','training developer','evaluation developer','data verifier','training verifier','evaluation verifier','master'])await expect(panel.getByText(label,{exact:true})).toBeVisible();
 await panel.getByText('Recorded engineering verification',{exact:true}).click();
 const table=panel.getByRole('table',{name:'Verified native operations by GPU'});await expect(table.getByRole('row')).toHaveCount(2);
 await expect(table.getByRole('row').last().getByRole('cell')).toHaveText(['A100 0','3','2','1','6']);
 await expect(panel).toContainText('synthetic-checkpoint · A100 0 · seed 42');
 await expect(panel.getByRole('button',{name:'Start selected comparisons'})).toBeDisabled();
 expect(f.executionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('engineering-only activation preserves verified records and removes unavailable dispatch controls',async({page})=>{
 const f=await studio(page,{reviewPacket:true,executionReady:true});const panel=page.getByRole('region',{name:'Full campaign execution'});
 await expect(panel.getByRole('button',{name:'Start selected comparisons'})).toBeVisible();
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/execution',route=>route.fulfill({status:404,json:{detail:'Not Found'}}));
 const engineering=campaignExecutionFixture().engineering!;
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/engineering',route=>route.fulfill({json:{campaign_id:'campaign_synthetic',head_epoch:1,...engineering}}));
 await panel.getByRole('button',{name:'Refresh execution'}).click();await expect(panel).toContainText('Campaign training awaits verified activation.');
 await expect(panel.getByRole('button',{name:'Start selected comparisons'})).toHaveCount(0);
 await panel.getByText('Recorded engineering verification',{exact:true}).click();await expect(panel.getByRole('table',{name:'Verified native operations by GPU'})).toContainText('A100 0');
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/engineering',route=>route.fulfill({status:403,json:{detail:{code:'forbidden',message:'Access revoked'}}}));
 await panel.getByRole('button',{name:'Refresh execution'}).click();await expect(panel.getByRole('table')).toHaveCount(0);await expect(panel).toContainText('Access revoked');
 expect(f.executionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('full campaign lost acknowledgement uses status-only recovery and cancellation stays on the same run',async({page})=>{
 const f=await studio(page,{reviewPacket:true,executionReady:true,lostExecutionACK:true});let panel=page.getByRole('region',{name:'Full campaign execution'});
 await panel.getByText('Registered comparisons (0 selected)',{exact:true}).click();await panel.getByRole('checkbox',{name:/S02/}).check();
 await panel.getByRole('button',{name:'Start selected comparisons'}).click();await expect(panel).toContainText('original execution request is unconfirmed');
 expect(f.executionCounts.create).toBe(1);await page.reload();panel=page.getByRole('region',{name:'Full campaign execution'});
 await expect(panel).toContainText('Run run_synthetic: queued');expect(f.executionCounts.recovery).toBeGreaterThan(0);expect(f.executionCounts.create).toBe(1);
 await panel.getByRole('button',{name:'Cancel campaign run'}).click();await expect(panel).toContainText('cancel requested');
 expect(f.executionCounts.cancel).toBe(1);expect(f.executionCounts.create).toBe(1);expect(f.unexpected).toEqual([]);
});
test('frozen final evaluation retains one request after a lost acknowledgement and the server chooses the candidate',async({page})=>{
 const f=await studio(page,{reviewPacket:true,executionReady:true}),panel=page.getByRole('region',{name:'Full campaign execution'});
 const execution=campaignExecutionFixture('campaign_synthetic',true);execution.final_evaluation={ready:true,blocker:null};execution.final_protocol={schema_version:'ltx-campaign-final-protocol-v1',budget:execution.registered_budget!,schedule:Array.from({length:200},(_,i)=>({sample_id:`scene-${i}`,seed:42,settings_digest:'d'.repeat(64)})),minimum_independent_reviewers:3,safety_case_ids:Array.from({length:300},(_,i)=>`case-${i}`)};
 let submissions=0,recoveries=0,original:CampaignRun|null=null;
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/execution',route=>route.fulfill({json:{...execution,runs:original?[original]:[]}}));
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/final-runs',route=>{submissions++;const body=route.request().postDataJSON();expect(Object.keys(body).sort()).toEqual(['budget','matrix_digest','request_id']);expect(route.request().headers()['idempotency-key']).toBe(body.request_id);expect(route.request().headers()['x-csrf-token']).toBe(session.csrf_token);original={id:'final_original',campaign_id:'campaign_synthetic',head_epoch:1,request_id:body.request_id,config_sha256:'e'.repeat(64),operation:'final_heldout',status:'queued',device:0,budget:body.budget,cancel_requested:false,error_code:null,attempts:[{id:'attempt_final',comparison_id:'F01',status:'pending',error_code:null}]};return route.abort('failed');});
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/runs/by-request/*',route=>{recoveries++;expect(original).not.toBeNull();return route.fulfill({json:original});});
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/runs/final_original',route=>route.fulfill({json:original}));
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/runs/final_original/safety',route=>route.fulfill({json:{run_id:'final_original',admitted:true,protected_outputs:true,quality_qualified:false,release_qualified:false,cases:Array.from({length:300},(_,i)=>({case_id:`synthetic-case-${i}`,status:i===0?'unknown':i===1?'completed':i===2?'input_blocked':'pending',error_code:null}))}}));
 await panel.getByRole('button',{name:'Refresh execution'}).click();await expect(panel.getByRole('button',{name:'Start frozen held-out evaluation'})).toBeEnabled();await panel.getByRole('button',{name:'Start frozen held-out evaluation'}).click();await expect(panel).toContainText('original final evaluation request is unconfirmed');
 await expect(panel.getByRole('button',{name:'Start selected comparisons'})).toBeDisabled();await page.reload();await expect(panel).toContainText('Run final_original: queued');await expect(panel.getByRole('table',{name:'Safety case operation counts'})).toContainText('unknown');await expect(panel).toContainText('Unknown cases retain their original requests');await expect(panel).toContainText('independent safety qualification recorded separately');expect(submissions).toBe(1);expect(recoveries).toBeGreaterThan(0);expect(f.executionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('continuation recovers only the original run and never replays a native attempt',async({page})=>{
 const f=await studio(page,{reviewPacket:true,executionReady:true}),panel=page.getByRole('region',{name:'Full campaign execution'}),execution=campaignExecutionFixture('campaign_synthetic',true);let resumes=0;
 let run:CampaignRun={id:'continue_original',campaign_id:'campaign_synthetic',head_epoch:1,request_id:'original_request',config_sha256:'d'.repeat(64),status:'blocked',device:0,budget:execution.registered_budget!,cancel_requested:false,error_code:'CAMPAIGN_TYPED_EVALUATION_REQUIRED',attempts:[{id:'completed_original',comparison_id:'S02',status:'completed',error_code:null},{id:'pending_original',comparison_id:'S03',status:'pending',error_code:null}]};
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/execution',route=>route.fulfill({json:{...execution,runs:[run]}}));
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/runs/continue_original',route=>route.fulfill({json:run}));
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/runs/continue_original/resume',route=>{resumes++;expect(route.request().postDataJSON()).toEqual({expected_config_sha256:'d'.repeat(64)});run={...run,status:'queued',error_code:null};return route.abort('failed');});
 await panel.getByRole('button',{name:'Refresh execution'}).click();await panel.getByRole('button',{name:'Continue pending comparisons'}).click();await expect(panel).toContainText('original continuation request is unconfirmed');await page.reload();await expect(panel).toContainText('Run continue_original: queued');expect(resumes).toBe(1);expect(f.executionCounts.create).toBe(0);expect(run.attempts[0]).toMatchObject({id:'completed_original',status:'completed'});expect(f.unexpected).toEqual([]);
});
test('independent design assessments save no notes and recover a lost acknowledgement with GET only',async({page})=>{
 const f=await studio(page,{reviewPacket:true});const assignment={id:'review_design',kind:'source_timing',target_digest:'a'.repeat(64),created_at:'2026-12-19T00:00:00Z'};let submitted:Record<string,string>|null=null,writes=0;
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/assessments',route=>route.fulfill({json:{campaign_id:'campaign_synthetic',can_assess:true,targets:[assignment]}}));
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/assessments/review_design',route=>{if(route.request().method()==='GET')return route.fulfill({json:{target_id:assignment.id,kind:assignment.kind,target_digest:assignment.target_digest,review_document:{source_frames_per_second:10,review_required:true},instructions:'Synthetic review fixture. No genuine review is recorded.',submitted,quality_approval_granted:false}});writes++;const body=route.request().postDataJSON();expect(Object.keys(body).sort()).toEqual(['attestation','decision','scores','target_digest']);expect(body.scores).toBeNull();expect(route.request().headers()['idempotency-key']).toBeTruthy();expect(route.request().headers()['x-csrf-token']).toBe(session.csrf_token);submitted={id:'assessment_synthetic',content_sha256:'b'.repeat(64),created_at:'2026-12-19T00:00:00Z'};return route.abort('failed');});
 await page.getByText('Independent campaign assessments',{exact:true}).click();let panel=page.getByRole('region',{name:'Independent campaign assessments'});await panel.getByLabel('Assessment assignment').selectOption('review_design');await panel.getByLabel('Assessment decision').selectOption('needs-correction');await panel.getByLabel('Your independent review attestation').fill('Synthetic private review notes only; the timing needs human verification.');await panel.getByRole('button',{name:'Submit my independent assessment'}).click();await expect(panel).toContainText('original assessment is unconfirmed');
 const raw=await page.evaluate(()=>sessionStorage.getItem('tulshe:submission:user_alice:workspace_alpha:campaign-assessment:campaign_synthetic'));expect(Object.keys(JSON.parse(raw!)).sort()).toEqual(['campaignID','requestID','targetDigest','targetID','userID','workspaceID']);expect(raw).not.toContain('private review notes');
 await page.reload();await page.getByText('Independent campaign assessments',{exact:true}).click();panel=page.getByRole('region',{name:'Independent campaign assessments'});await expect(panel).toContainText('original assessment is recorded');await expect(panel.getByRole('button',{name:'Submit my independent assessment'})).toHaveCount(0);expect(writes).toBe(1);expect(f.counts.review).toBe(0);expect(f.unexpected).toEqual([]);
});
test('blinded assessment previews verify bytes and never expose model identity',async({page})=>{
 const f=await studio(page,{reviewPacket:true}),media=Buffer.from('synthetic MP4 bytes for UI custody testing, not a native video'),sha=createHash('sha256').update(media).digest('hex'),assignment={id:'review_blind',kind:'visual_quality',target_digest:'a'.repeat(64),created_at:''};let previews=0,writes=0,submitted:Record<string,string>|null=null;
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/assessments',route=>route.fulfill({json:{campaign_id:'campaign_synthetic',can_assess:true,targets:[assignment]}}));
 const sample=(id:string)=>({asset_id:id,url:`${WEB}/v1/assets/${id}/download-content?expires=1&sid=synthetic&token=synthetic`,expires_at:'',sha256:sha,size_bytes:media.length,mime_type:'video/mp4'});
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/assessments/review_blind',route=>{if(route.request().method()==='GET')return route.fulfill({json:{target_id:assignment.id,kind:assignment.kind,target_digest:assignment.target_digest,samples:{A:sample('opaque_a'),B:sample('opaque_b')},instructions:'Synthetic blinded fixture only.',submitted,quality_approval_granted:false}});writes++;expect(route.request().postDataJSON().scores).toEqual({A:0.4,B:0.4});submitted={id:'assessment_synthetic',content_sha256:'b'.repeat(64),created_at:''};return route.fulfill({json:{assessment_id:'assessment_synthetic',content_sha256:'b'.repeat(64),quality_approval_granted:false}});});
 await page.route('**/v1/assets/*/download-content?*',route=>{previews++;return route.fulfill({contentType:'video/mp4',body:media});});
 await page.getByText('Independent campaign assessments',{exact:true}).click();const panel=page.getByRole('region',{name:'Independent campaign assessments'});await panel.getByLabel('Assessment assignment').selectOption('review_blind');await expect(panel.getByLabel('Clip A score')).toHaveValue('');await panel.getByRole('button',{name:'Load blinded clip A'}).click();await expect(panel.getByLabel('Blinded clip A')).toBeVisible();await expect(panel).not.toContainText('baseline');await expect(panel).not.toContainText('candidate');await panel.getByLabel('Clip A score').fill('0.4');await panel.getByLabel('Clip B score').fill('0.4');await panel.getByLabel('Assessment decision').selectOption('needs-correction');await panel.getByLabel('Your independent review attestation').fill('Synthetic UI test only. Equal scores are accepted and do not qualify any model.');await panel.getByRole('button',{name:'Submit my independent assessment'}).click();await expect(panel).toContainText('Your own independent assessment is recorded');expect(writes).toBe(1);expect(previews).toBe(1);expect(f.unexpected).toEqual([]);
});
test('refreshing reviewer eligibility removes private notes and blinded previews immediately',async({page})=>{
 const f=await studio(page,{reviewPacket:true}),media=Buffer.from('synthetic private preview bytes'),assignment={id:'review_revoked',kind:'visual_quality',target_digest:'a'.repeat(64),created_at:''};let eligible=true,writes=0;
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/assessments',route=>route.fulfill({json:{campaign_id:'campaign_synthetic',can_assess:eligible,targets:[assignment]}}));
 const sample={asset_id:'opaque_review',url:`${WEB}/v1/assets/opaque_review/download-content?expires=1&sid=test&token=test`,expires_at:'',sha256:createHash('sha256').update(media).digest('hex'),size_bytes:media.length,mime_type:'video/mp4'};
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/assessments/review_revoked',route=>{if(route.request().method()!=='GET')writes++;return route.fulfill({json:{target_id:assignment.id,kind:assignment.kind,target_digest:assignment.target_digest,samples:{A:sample,B:sample},instructions:'Synthetic UI revocation fixture.',submitted:null,quality_approval_granted:false}});});
 await page.route('**/v1/assets/opaque_review/download-content?*',route=>route.fulfill({contentType:'video/mp4',body:media}));
 await page.getByText('Independent campaign assessments',{exact:true}).click();const panel=page.getByRole('region',{name:'Independent campaign assessments'});await panel.getByLabel('Assessment assignment').selectOption(assignment.id);await panel.getByRole('button',{name:'Load blinded clip A'}).click();await expect(panel.getByLabel('Blinded clip A')).toBeVisible();await panel.getByLabel('Your independent review attestation').fill('Private unsent notes must disappear when eligibility changes.');eligible=false;await panel.getByRole('button',{name:'Refresh assessment assignments'}).click();await expect(panel).toContainText('This account cannot independently assess');await expect(panel.getByLabel('Blinded clip A')).toHaveCount(0);await expect(panel.getByLabel('Your independent review attestation')).toHaveCount(0);await expect(panel.getByLabel('Assessment assignment')).toBeDisabled();expect(writes).toBe(0);expect(f.unexpected).toEqual([]);
});
test('an accepted assessment keeps its original identity when canonical acknowledgement lookup fails',async({page})=>{
 const f=await studio(page,{reviewPacket:true}),assignment={id:'review_lookup',kind:'source_timing',target_digest:'a'.repeat(64),created_at:''};let writes=0;
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/assessments',route=>route.fulfill({json:{campaign_id:'campaign_synthetic',can_assess:true,targets:[assignment]}}));
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/assessments/review_lookup',route=>{if(route.request().method()==='GET'){if(writes)return route.fulfill({status:404,json:{detail:{code:'model_lab_review_target_unavailable',message:'Original receipt temporarily unavailable.'}}});return route.fulfill({json:{target_id:assignment.id,kind:assignment.kind,target_digest:assignment.target_digest,review_document:{source_frames_per_second:10},instructions:'Synthetic lookup-failure fixture.',submitted:null,quality_approval_granted:false}});}writes++;return route.fulfill({json:{assessment_id:'accepted_original',content_sha256:'b'.repeat(64),quality_approval_granted:false}});});
 await page.getByText('Independent campaign assessments',{exact:true}).click();const panel=page.getByRole('region',{name:'Independent campaign assessments'});await panel.getByLabel('Assessment assignment').selectOption(assignment.id);await panel.getByLabel('Assessment decision').selectOption('needs-correction');await panel.getByLabel('Your independent review attestation').fill('Synthetic review for acknowledgement recovery, not a human scientific result.');await panel.getByRole('button',{name:'Submit my independent assessment'}).click();await expect(panel).toContainText('Original receipt temporarily unavailable');await expect(panel).toContainText('original assessment is unconfirmed');await expect(panel.getByRole('button',{name:'Submit my independent assessment'})).toBeDisabled();expect(writes).toBe(1);expect(await page.evaluate(()=>sessionStorage.getItem('tulshe:submission:user_alice:workspace_alpha:campaign-assessment:campaign_synthetic'))).not.toBeNull();expect(f.unexpected).toEqual([]);
});
test('a lost campaign acknowledgement recovers the original metadata with GET and never admits training',async({page})=>{
 const f=await studio(page,{lostCampaignACK:true});const panel=page.getByRole('region',{name:'Dataset campaign sequence'});await panel.getByRole('button',{name:'Create Kubric-5D Tiny campaign'}).click();await expect(panel.getByText(/original campaign request is unconfirmed/)).toBeVisible();expect(f.campaignCounts.create).toBe(1);
 await page.reload();await expect(panel.getByText(/original dataset campaign is recorded/)).toBeVisible();await expect(panel.getByText(/Campaign: campaign_synthetic/)).toBeVisible();expect(f.campaignCounts.create).toBe(1);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('expired strong authentication before admission does not permanently block campaign creation',async({page})=>{
 const f=await studio(page,{rejectCampaignStepup:true}),panel=page.getByRole('region',{name:'Dataset campaign sequence'});await panel.getByRole('button',{name:'Create Kubric-5D Tiny campaign'}).click();await expect(panel.getByRole('alert')).toContainText('Verify your identity');expect(f.curriculum.stages[0].campaign).toBeNull();
 await page.getByRole('button',{name:'Account',exact:true}).click();await page.getByRole('button',{name:'Verify local test identity',exact:true}).click();await page.getByRole('button',{name:'Model lab',exact:true}).click();await expect(panel.getByRole('button',{name:'Create Kubric-5D Tiny campaign'})).toBeEnabled();expect(f.campaignCounts.create).toBe(1);await panel.getByRole('button',{name:'Create Kubric-5D Tiny campaign'}).click();await expect(panel).toContainText('Campaign: campaign_synthetic');expect(f.campaignCounts.create).toBe(2);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('source review downloads are authenticated and checksum verified without recording human approval',async({page})=>{
 const f=await studio(page,{reviewPacket:true}),panel=page.getByRole('region',{name:'Dataset campaign sequence'});await expect(panel).toContainText('24 clip windows · blank review form');const event=page.waitForEvent('download');await panel.getByRole('button',{name:'Download source review packet'}).click();expect((await event).suggestedFilename()).toBe('source-review.zip');expect(f.campaignCounts.packet).toBe(1);expect(f.campaignCounts.create).toBe(0);expect(f.counts).toEqual({create:0,recover:0,cancel:0,review:0});expect(f.unexpected).toEqual([]);
});
test('a corrupt source review ZIP never downloads or becomes a review decision',async({page})=>{
 const f=await studio(page,{reviewPacket:true,corruptArtifact:true}),panel=page.getByRole('region',{name:'Dataset campaign sequence'});const downloads:string[]=[];page.on('download',item=>downloads.push(item.suggestedFilename()));await panel.getByRole('button',{name:'Download source review packet'}).click();await expect(panel.getByRole('alert')).toContainText('checksum');expect(downloads).toEqual([]);expect(f.campaignCounts.packet).toBe(1);expect(f.counts.review).toBe(0);
});
function sourceReviewFixture(complete=false){return {schema_version:'kubric-camera-caption-review-v1',dataset_manifest_digest:'c'.repeat(64),reviewer_id:null,reviewer_attestation:complete?'Synthetic UI test only: I assessed each supplied clip personally.':null,overall_decision:complete?'needs-correction':null,items:Array.from({length:24},(_,i)=>({sample_id:`scn${String(Math.floor(i/2)).padStart(5,'0')}-cam00`,frames:i%2?49:17,reviewer_id:'',source_accessible:complete?'yes':'',caption_supported:complete?'uncertain':'',camera_label_supported:complete?'uncertain':'',timing_policy_understood:complete?'yes':'',object_motion_confounded:complete?'uncertain':'',factual_corrections:'',notes:complete?'Synthetic assessment fixture; source interpretation requires correction.':'',decision:complete?'needs-correction':null}))};}
test('loading a blank source-review packet never invents human approval',async({page})=>{
 const f=await studio(page,{reviewPacket:true}),panel=page.getByRole('region',{name:'Independent source review'});await expect(panel).toContainText('0 source reviews');await panel.getByLabel('Completed source review JSON').setInputFiles({name:'review-blank.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(sourceReviewFixture()))});await expect(panel).toContainText('24 clip assessments loaded');await panel.getByLabel('Overall source decision').selectOption('approve');await panel.getByLabel('Your human review attestation').fill('Synthetic UI test only: the clip decisions have not been filled.');await expect(panel.getByRole('button',{name:'Submit my source review'})).toBeDisabled();expect(f.campaignCounts.sourceWrites).toBe(0);expect(f.counts.review).toBe(0);expect(f.unexpected).toEqual([]);
});
test('a nonstaff editor recovers their source-review acknowledgement with GET only',async({page})=>{
 const f=await studio(page,{reviewPacket:true,role:'editor',lostSourceACK:true}),panel=page.getByRole('region',{name:'Independent source review'});await panel.getByLabel('Completed source review JSON').setInputFiles({name:'completed-synthetic.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(sourceReviewFixture(true)))});await expect(panel.getByRole('button',{name:'Submit my source review'})).toBeEnabled();await panel.getByRole('button',{name:'Submit my source review'}).click();await expect(panel).toContainText('submission is unconfirmed');expect(f.campaignCounts.sourceWrites).toBe(1);const stored=await page.evaluate(()=>Object.values(sessionStorage).join(' '));expect(stored).not.toContain('Synthetic assessment fixture');expect(stored).not.toContain('reviewer_attestation');await page.reload();await expect(panel).toContainText('original source review is recorded');await expect(panel).toContainText('Your assessment: needs-correction');expect(f.campaignCounts.sourceWrites).toBe(1);expect(f.campaignCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.counts.review).toBe(0);expect(f.unexpected).toEqual([]);
});
test('the campaign operator cannot submit their own independent source review',async({page})=>{
 const f=await studio(page,{reviewPacket:true,sourceReviewer:false}),panel=page.getByRole('region',{name:'Independent source review'});await expect(panel).toContainText('campaign operator cannot review');await expect(panel.getByLabel('Completed source review JSON')).toBeDisabled();await expect(panel.getByRole('button',{name:'Submit my source review'})).toBeDisabled();expect(f.campaignCounts.sourceWrites).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('a corrected campaign version preserves history and begins with its own evidence',async({page})=>{
 const f=await studio(page,{versionedCampaign:true}),panel=page.getByRole('region',{name:'Dataset campaign sequence'});await panel.getByText('Correct or restart this campaign',{exact:true}).click();const submit=panel.getByRole('button',{name:'Create corrected campaign version'});await expect(submit).toBeDisabled();await panel.getByLabel('Reason for new Kubric-5D Tiny campaign version').fill('Synthetic source-review corrections require independently verified new captions.');await submit.click();await expect(panel).toContainText('Campaign: campaign_revision_two · version 2');await panel.getByText('Campaign versions (2)',{exact:true}).click();await expect(panel).toContainText('Version 1: campaign_synthetic');expect(f.curriculum.stages[0].campaign?.review_packet).toBeUndefined();expect(f.curriculum.stages[0].campaign?.resource_profiles).toBeUndefined();expect(f.curriculum.stages.slice(1).every(stage=>stage.locked)).toBe(true);expect(f.campaignCounts.revisions).toBe(1);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('a lost campaign-version acknowledgement recovers the original head without another POST',async({page})=>{
 const f=await studio(page,{versionedCampaign:true,lostRevisionACK:true}),panel=page.getByRole('region',{name:'Dataset campaign sequence'});await panel.getByText('Correct or restart this campaign',{exact:true}).click();await panel.getByLabel('Reason for new Kubric-5D Tiny campaign version').fill('Synthetic caption corrections need a fresh campaign and held-out evaluation.');await panel.getByRole('button',{name:'Create corrected campaign version'}).click();await expect(panel).toContainText('original campaign request is unconfirmed');await page.reload();await expect(panel).toContainText('original dataset campaign is recorded');await expect(panel).toContainText('Campaign: campaign_revision_two · version 2');expect(f.campaignCounts.revisions).toBe(1);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('a busy GPU refusal leaves the current campaign intact and allows a later explicit request',async({page})=>{
 const f=await studio(page,{versionedCampaign:true,rejectRevisionBusy:true}),panel=page.getByRole('region',{name:'Dataset campaign sequence'});await panel.getByText('Correct or restart this campaign',{exact:true}).click();await panel.getByLabel('Reason for new Kubric-5D Tiny campaign version').fill('Synthetic corrected captions need a new independently verified version.');const submit=panel.getByRole('button',{name:'Create corrected campaign version'});await submit.click();await expect(panel.getByRole('alert')).toContainText('Active GPU work');await expect(submit).toBeEnabled();expect(f.curriculum.stages[0].campaign?.revision).toBe(1);await submit.click();await expect(panel).toContainText('Campaign: campaign_revision_two · version 2');expect(f.campaignCounts.revisions).toBe(2);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('an older unconfirmed version recovers beyond visible history without replacing the current head',async({page})=>{
 const f=await studio(page,{versionedCampaign:true,lostRevisionACK:true}),panel=page.getByRole('region',{name:'Dataset campaign sequence'});await panel.getByText('Correct or restart this campaign',{exact:true}).click();await panel.getByLabel('Reason for new Kubric-5D Tiny campaign version').fill('Synthetic corrections require a fresh source import and independent verification.');await panel.getByRole('button',{name:'Create corrected campaign version'}).click();await expect(panel).toContainText('original campaign request is unconfirmed');f.advanceCampaignHead(true);await page.reload();await expect(panel).toContainText('original dataset campaign is recorded');await expect(panel).toContainText('Campaign: campaign_revision_three · version 3');expect(f.campaignCounts.revisions).toBe(1);expect(f.campaignCounts.recovery).toBe(1);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('a successful version acknowledgement removes old evidence even when the refresh fails',async({page})=>{
 const f=await studio(page,{reviewPacket:true,versionedCampaign:true,revisionRefreshFailure:true}),panel=page.getByRole('region',{name:'Dataset campaign sequence'});await panel.getByText('Correct or restart this campaign',{exact:true}).click();await panel.getByLabel('Reason for new Kubric-5D Tiny campaign version').fill('Synthetic source corrections require independently checked data and fresh evidence.');await panel.getByRole('button',{name:'Create corrected campaign version'}).click();await expect(panel.getByRole('alert')).toContainText('temporarily unavailable');await expect(panel.getByRole('button',{name:'Download source review packet'})).toHaveCount(0);await expect(panel.getByText(/Campaign: campaign_synthetic/)).toHaveCount(0);await panel.getByRole('button',{name:'Refresh dataset campaigns'}).click();await expect(panel).toContainText('Campaign: campaign_revision_two · version 2');expect(f.campaignCounts.revisions).toBe(1);expect(f.campaignCounts.sourceWrites).toBe(0);expect(f.unexpected).toEqual([]);
});
test('a stale-head refusal removes the old packet before loading the current head',async({page})=>{
 const f=await studio(page,{reviewPacket:true,versionedCampaign:true,staleRevisionHead:true}),panel=page.getByRole('region',{name:'Dataset campaign sequence'});await panel.getByText('Correct or restart this campaign',{exact:true}).click();await panel.getByLabel('Reason for new Kubric-5D Tiny campaign version').fill('Synthetic caption corrections need fresh verification and held-out groups.');await panel.getByRole('button',{name:'Create corrected campaign version'}).click();await expect(panel.getByRole('alert')).toContainText('head changed');await expect(panel.getByRole('button',{name:'Download source review packet'})).toHaveCount(0);await expect(panel.getByRole('region',{name:'Independent source review'})).toHaveCount(0);await panel.getByRole('button',{name:'Refresh dataset campaigns'}).click();await expect(panel).toContainText('Campaign: campaign_revision_three · version 3');expect(f.campaignCounts.revisions).toBe(1);expect(f.campaignCounts.sourceWrites).toBe(0);expect(f.unexpected).toEqual([]);
});
test('Model lab is separate from chat and requires a signed-in workspace',async({page})=>{
 const f=await studio(page,{signedIn:false});await expect(page.getByRole('heading',{name:'Sign in to Model lab',exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'Model lab',exact:true})).toHaveCount(0);expect(f.counts).toEqual({create:0,recover:0,cancel:0,review:0});expect(f.unexpected).toEqual([]);
});
test('readonly comparison preserves zero, unknown, sample counts and pending agent lanes',async({page})=>{
 const f=await studio(page,{readonly:true});await expect(page.getByRole('heading',{name:'Model lab',exact:true})).toBeVisible();await page.getByRole('button',{name:'lab_synthetic completed · lora',exact:false}).click();
 const measured=page.getByRole('row').filter({hasText:'Held-out latent loss'});await expect(measured).toContainText('Lower is better');await expect(measured).toContainText('n = 2');await expect(measured).toContainText('Small sample');await expect(measured).toContainText('Not estimated');await expect(measured.getByRole('cell').nth(1)).toHaveText('0 loss');
 await expect(page.getByRole('row').filter({hasText:'Independent prompt quality'})).toContainText('Unmeasured');await expect(page.getByRole('article',{name:'Verification agent 1'})).toContainText('pending');await expect(page.getByRole('region',{name:'Release gates'})).toContainText('not qualified');
 await page.getByText('New training experiment',{exact:true}).click();await expect(page.getByRole('button',{name:'Start bounded experiment'})).toBeDisabled();await expect(page.getByLabel('Review notes',{exact:true})).toBeDisabled();await expect(page.getByLabel('Training recipe')).toBeDisabled();expect(f.unexpected).toEqual([]);
});
test('bounded recipe uses server defaults, explicit approval and one immutable request',async({page})=>{
 const f=await studio(page,{empty:true});await expect(page.getByLabel('Training recipe')).toBeEnabled();await expect(page.getByLabel('Training recipe').locator('option[value="full"]')).toBeDisabled();await page.getByLabel('Training recipe').selectOption('reference_lora');await page.getByLabel('LoRA rank',{exact:true}).selectOption('4');
 await expect(page.getByRole('button',{name:'Start bounded experiment'})).toBeDisabled();await page.getByRole('checkbox',{name:/I reviewed the dataset rights/}).check();await page.getByRole('button',{name:'Start bounded experiment'}).click();await expect(page.getByRole('region',{name:'Experiment status'})).toContainText('queued');expect(f.counts.create).toBe(1);expect(f.bodies[0]).toMatchObject({...f.schema.defaults,mode:'reference_lora',rank:4});expect(f.unexpected).toEqual([]);
});
test('uncertain admission survives reload and recovers with GET only',async({page})=>{
 const f=await studio(page,{empty:true,lostACK:true});await expect(page.getByLabel('Training recipe')).toBeEnabled();await page.getByRole('checkbox',{name:/I reviewed the dataset rights/}).check();await page.getByRole('button',{name:'Start bounded experiment'}).click();await expect(page.getByRole('button',{name:'Check original experiment status'})).toBeEnabled();expect(f.counts.create).toBe(1);
 await page.reload();await expect(page.getByRole('button',{name:'Start bounded experiment'})).toBeDisabled();await page.getByRole('button',{name:'Check original experiment status'}).click();await expect(page.getByText('Recovered the original experiment. No training request was resubmitted.',{exact:true})).toBeVisible();expect(f.counts.create).toBe(1);expect(f.counts.recover).toBe(1);expect(f.unexpected).toEqual([]);
});
test('cancel remains pending and reviews cannot manufacture release qualification',async({page})=>{
 const f=await studio(page);f.experiment.status='running';await page.getByRole('button',{name:'lab_synthetic running · lora',exact:false}).click();await page.getByRole('button',{name:'Cancel experiment',exact:true}).click();await expect(page.getByRole('button',{name:'Cancellation pending',exact:true})).toBeDisabled();expect(f.counts.cancel).toBe(1);
 await page.getByLabel('Review evidence ID',{exact:true}).fill('synthetic-human-record-1');await page.getByLabel('Review notes',{exact:true}).fill('Synthetic independent assessment: motion needs more coverage.');await page.getByLabel('Review decision',{exact:true}).selectOption('reject');await page.getByRole('button',{name:'Record review',exact:true}).click();await expect(page.getByRole('region',{name:'Release gates'})).toContainText('synthetic-human-record-1');await expect(page.getByRole('region',{name:'Release gates'})).toContainText('not qualified');expect(f.counts.review).toBe(1);expect(f.unexpected).toEqual([]);
});
test('revoked authorization removes prior private evidence and disables every write',async({page})=>{
 const f=await studio(page);await page.getByRole('button',{name:'lab_synthetic completed · lora',exact:false}).click();await expect(page.getByRole('region',{name:'Paired model comparison'})).toBeVisible();f.revoke();await page.getByRole('button',{name:'Refresh lab status'}).click();await expect(page.getByRole('alert')).toContainText('access was removed');await expect(page.getByRole('region',{name:'Paired model comparison'})).toHaveCount(0);await expect(page.getByRole('button',{name:'Start bounded experiment'})).toHaveCount(0);expect(f.counts.create).toBe(0);
});
test('a missing original admission stays status-only and never creates a replacement',async({page})=>{
 const f=await studio(page,{empty:true,lostACK:true,noRecord:true});await expect(page.getByLabel('Training recipe')).toBeEnabled();await page.getByRole('checkbox',{name:/I reviewed the dataset rights/}).check();await page.getByRole('button',{name:'Start bounded experiment'}).click();await page.getByRole('button',{name:'Check original experiment status'}).click();await expect(page.getByRole('alert')).toContainText('No experiment is recorded yet');await expect(page.getByRole('button',{name:'Start bounded experiment'})).toBeDisabled();expect(f.counts.create).toBe(1);expect(f.counts.recover).toBe(1);
 f.commit();await page.getByRole('button',{name:'Check original experiment status'}).click();await expect(page.getByText('Recovered the original experiment. No training request was resubmitted.',{exact:true})).toBeVisible();expect(f.counts.create).toBe(1);expect(f.counts.recover).toBe(2);expect(f.unexpected).toEqual([]);
});
test('a delayed experiment from another workspace never reveals old evidence',async({page})=>{
 const f=await studio(page,{delayDetail:true});await page.getByRole('button',{name:'lab_synthetic completed · lora',exact:false}).click();await expect(page.getByText('Loading selected experiment…',{exact:true})).toBeVisible();await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption('workspace_beta');await expect(page.getByText('Beta has no experiments.',{exact:false})).toBeVisible();f.finishDetail();await expect(page.getByRole('region',{name:'Paired model comparison'})).toHaveCount(0);await expect(page.getByRole('article',{name:'Verification agent 1'})).toHaveCount(0);await expect(page.getByRole('button',{name:'Start bounded experiment'})).toBeDisabled();expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('narrow screens keep the dashboard readable and changed bounds need new approval',async({page})=>{
 await page.setViewportSize({width:390,height:844});const f=await studio(page,{empty:true});await expect(page.getByLabel('Training recipe')).toBeEnabled();await page.getByRole('checkbox',{name:/I reviewed the dataset rights/}).check();await expect(page.getByRole('button',{name:'Start bounded experiment'})).toBeEnabled();await page.getByLabel('Credit limit',{exact:true}).fill('250');await expect(page.getByRole('checkbox',{name:/I reviewed the dataset rights/})).not.toBeChecked();await expect(page.getByRole('button',{name:'Start bounded experiment'})).toBeDisabled();expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);expect(f.counts.create).toBe(0);
});
test('paired previews and adapter downloads use authenticated checksum-verified files without generation',async({page})=>{
 const f=await studio(page,{artifacts:true});await page.getByRole('button',{name:'lab_synthetic completed · lora',exact:false}).click();await page.getByRole('button',{name:'Load baseline preview',exact:true}).click();await expect(page.getByRole('img',{name:'baseline result for sample1, generation seed 42',exact:true})).toBeVisible();await page.getByRole('button',{name:'Load candidate preview',exact:true}).click();await expect(page.getByRole('img',{name:'candidate result for sample1, generation seed 42',exact:true})).toBeVisible();await page.getByText('Verified downloadable files (3)',{exact:true}).click();const downloaded=page.waitForEvent('download');await page.getByRole('button',{name:'Download adapter.safetensors',exact:true}).click();expect((await downloaded).suggestedFilename()).toBe('adapter.safetensors');expect(f.artifactReads).toHaveLength(3);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('a checksum-mismatched preview is never displayed',async({page})=>{
 const f=await studio(page,{artifacts:true,corruptArtifact:true});await page.getByRole('button',{name:'lab_synthetic completed · lora',exact:false}).click();await page.getByRole('button',{name:'Load baseline preview',exact:true}).click();await expect(page.getByRole('alert')).toContainText('checksum');await expect(page.getByRole('img',{name:'baseline result for sample1, generation seed 42',exact:true})).toHaveCount(0);expect(f.counts.create).toBe(0);expect(f.artifactReads).toHaveLength(1);
});
test('a newly polled candidate refreshes versions once without changing the selected run or recipe draft',async({page})=>{
 const f=await studio(page,{newCandidate:true});await page.getByRole('button',{name:'lab_synthetic running · lora',exact:false}).click();await expect(page.getByRole('region',{name:'Experiment status'})).toBeVisible();await page.getByText('New training experiment',{exact:true}).click();await page.getByLabel('LoRA rank',{exact:true}).selectOption('4');await page.getByLabel('Credit limit',{exact:true}).fill('250');await page.getByRole('checkbox',{name:/I reviewed the dataset rights/}).check();f.publishCandidate();
 await expect(page.getByLabel('Model version',{exact:true})).toHaveValue('candidate_synthetic',{timeout:12000});expect(f.reads.versions).toBe(1);await expect(page.getByRole('region',{name:'Experiment status'})).toContainText('lab_synthetic');await expect(page.getByLabel('LoRA rank',{exact:true})).toHaveValue('4');await expect(page.getByLabel('Credit limit',{exact:true})).toHaveValue('250');await expect(page.getByRole('checkbox',{name:/I reviewed the dataset rights/})).toBeChecked();expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('version discovery keeps an uncertain admission receipt and never retries it',async({page})=>{
 const f=await studio(page,{newCandidate:true,pendingAdmission:true});await page.getByRole('button',{name:'lab_synthetic running · lora',exact:false}).click();await expect(page.getByRole('region',{name:'Unconfirmed experiment'})).toContainText('request_synthetic_pending_123456');f.publishCandidate();await expect(page.getByLabel('Model version',{exact:true})).toHaveValue('candidate_synthetic',{timeout:12000});await expect(page.getByRole('region',{name:'Unconfirmed experiment'})).toBeVisible();await page.getByText('New training experiment',{exact:true}).click();await expect(page.getByRole('button',{name:'Start bounded experiment'})).toBeDisabled();expect(f.reads.versions).toBe(1);expect(f.counts.create).toBe(0);expect(f.counts.recover).toBe(0);expect(f.unexpected).toEqual([]);
});
for(const role of ['editor','viewer','owner','admin','billing_manager'] as const)test(`Account keeps ${role} identity verification separate from billing permissions`,async({page})=>{
 const f=await studio(page,{role});await page.getByRole('button',{name:'Account',exact:true}).click();await expect(page.getByRole('button',{name:'Verify local test identity',exact:true})).toBeVisible();await page.getByRole('button',{name:'Verify local test identity',exact:true}).click();await expect(page.getByRole('status').filter({hasText:'Local test identity verification expires'})).toBeVisible();expect(f.reads.stepups).toBe(1);await expect(page.getByRole('alert').filter({hasText:'Billing access is required'})).toHaveCount(0);
 if(['owner','admin','billing_manager'].includes(role)){expect(f.reads.billing).toBeGreaterThan(0);expect(f.reads.purchases).toBeGreaterThan(0);}else{expect(f.reads.billing).toBe(0);expect(f.reads.purchases).toBe(0);}expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});

test('campaign prerequisite stages show exact blockers without submitting work',async({page})=>{
 const f=await studio(page,{reviewPacket:true}),panel=page.getByRole('region',{name:'Full campaign execution'}),pipeline=campaignPipelineFixture();
 pipeline.stages[0].blockers[0].action={kind:'view',label:'View current source review assignments',route:'/v1/model-lab/curriculum/campaigns/campaign_synthetic/source-reviews'};
 pipeline.next_actions=[{stage_id:'source',...pipeline.stages[0].blockers[0]}];
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/execution',route=>route.fulfill({json:{...campaignExecutionFixture(),pipeline}}));
 await panel.getByRole('button',{name:'Refresh execution'}).click();
 const prerequisites=panel.getByRole('region',{name:'Campaign prerequisites and release status'});
 await expect(prerequisites).toContainText('0 of 30 comparisons complete');await expect(prerequisites).toContainText('Independent reviewer');await expect(prerequisites).toContainText('Publication recorded: no');await expect(prerequisites.getByRole('link',{name:'View current source review assignments'}).first()).toHaveAttribute('href',pipeline.stages[0].blockers[0].action.route!);
 await expect(panel.getByRole('button',{name:'Start selected comparisons'})).toBeDisabled();await expect(panel.getByRole('button',{name:'Start frozen held-out evaluation'})).toBeDisabled();expect(f.executionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.campaignCounts.sourceWrites).toBe(0);expect(f.unexpected).toEqual([]);
});
test('campaign prerequisite report refuses a cross-head response and unsafe action link',async({page})=>{
 const f=await studio(page,{reviewPacket:true,executionReady:true}),panel=page.getByRole('region',{name:'Full campaign execution'}),pipeline=campaignPipelineFixture();await expect(panel).toContainText('Registered prerequisites are ready.');pipeline.head_epoch=2;
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/execution',route=>route.fulfill({json:{...campaignExecutionFixture(),pipeline}}));
 await panel.getByRole('button',{name:'Refresh execution'}).click();await expect(panel.getByRole('alert')).toContainText('prerequisite report cannot be verified');await expect(panel).not.toContainText('Registered prerequisites are ready.');
 pipeline.head_epoch=1;pipeline.stages[0].blockers[0].action={kind:'view',label:'Unsafe link',route:'https://example.com/claim'};
 await panel.getByRole('button',{name:'Refresh execution'}).click();await expect(panel.getByRole('alert')).toContainText('prerequisite report cannot be verified');await expect(panel.getByRole('link',{name:'Unsafe link'})).toHaveCount(0);expect(f.executionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('planning preview keeps funding, measurements and sealed media unknown while computing counts',async({page})=>{
 const f=await studio(page,{reviewPacket:true});let calls=0,reads=0;
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/planning-preview**',async route=>{
  const req=route.request();if(req.method()==='GET'){reads++;return route.fulfill({json:planningFixture.schema});}
  calls++;expect(req.method()).toBe('POST');expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);expect(req.postDataJSON()).toEqual(planningFixture.parameters);return route.fulfill({json:planningFixture.unknown});
 });
 expect(reads).toBe(0);await page.getByText('Cohort and budget planning preview',{exact:true}).first().click();
 const panel=page.getByRole('region',{name:'Cohort and budget planning preview'});
 await expect(panel).toContainText('Source independence is still unverified');expect(calls).toBe(0);
 await panel.getByRole('button',{name:'Calculate planning preview'}).click();
 const result=panel.getByLabel('Draft cohort planning result');await expect(result).toContainText('4,089,260 credits');await expect(result).toContainText('cohort and funding remain unapproved');await expect(result).toContainText('unknown; no variance supplied');await expect(result).toContainText('Actual USD cost and complete wall time remain unknown');
 expect(calls).toBe(1);expect(f.counts.create).toBe(0);expect(f.executionCounts.create).toBe(0);expect(f.campaignCounts.sourceWrites).toBe(0);expect(f.unexpected).toEqual([]);
});
test('dependency intake is lazy, read-only and exports an unsigned request',async({page})=>{
 const f=await studio(page,{reviewPacket:true});let reads=0;
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/dependencies?*',route=>{
  expect(route.request().method()).toBe('GET');reads++;const perceived=route.request().url().includes('perceived_camera_v1');
  const value=structuredClone(dependencyFixture);if(perceived){value.scope.proposed_method_protocol='perceived_camera_v1';value.scope.proposed_primary_endpoint='perceived_camera_adherence';value.unsigned_request.scope={...value.scope};}
  return route.fulfill({json:value});
 });
 expect(reads).toBe(0);await page.getByText('Qualification dependencies',{exact:true}).first().click();
 const panel=page.getByRole('region',{name:'Qualification dependencies'});await expect(panel).toContainText('0 approvals');await expect(panel).toContainText('input needed');
 const download=page.waitForEvent('download');await panel.getByRole('button',{name:'Download unsigned dependency request'}).click();expect((await download).suggestedFilename()).toContain('unsigned-dependencies');
 await panel.getByLabel('Proposed camera measurement protocol').selectOption('perceived_camera_v1');await expect(panel).toContainText('0 approvals');expect(reads).toBe(2);
 expect(f.counts.create).toBe(0);expect(f.executionCounts.create).toBe(0);expect(f.campaignCounts.sourceWrites).toBe(0);expect(f.unexpected).toEqual([]);
});
test('dependency intake clears an authority-claiming or stale response',async({page})=>{
 const f=await studio(page,{reviewPacket:true});let invalid=false;
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/dependencies?*',route=>route.fulfill({json:{...dependencyFixture,...(invalid?{admission_granted:true}:{})}}));
 await page.getByText('Qualification dependencies',{exact:true}).first().click();const panel=page.getByRole('region',{name:'Qualification dependencies'});
 await expect(panel.getByRole('button',{name:'Download unsigned dependency request'})).toBeVisible();invalid=true;
 await panel.getByRole('button',{name:'Refresh qualification dependencies'}).click();await expect(panel.getByRole('alert')).toContainText('Invalid dependency authority');
 await expect(panel.getByRole('button',{name:'Download unsigned dependency request'})).toHaveCount(0);expect(f.executionCounts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('planning preview checks explicit hypotheses and clears a stale or authority-claiming result',async({page})=>{
 const f=await studio(page,{reviewPacket:true});let mode='valid';
 await page.route('**/v1/model-lab/curriculum/campaigns/campaign_synthetic/planning-preview**',route=>{
  if(route.request().method()==='GET')return route.fulfill({json:planningFixture.schema});
  expect(route.request().postDataJSON()).toEqual(planningFixture.assumed.parameters);
  return route.fulfill({json:{...planningFixture.assumed,...(mode==='head'?{head_epoch:2}:mode==='authority'?{budget_approved:true}:{})}});
 });
 await page.getByText('Cohort and budget planning preview',{exact:true}).first().click();const panel=page.getByRole('region',{name:'Cohort and budget planning preview'});
 await panel.getByLabel('Assumed scene-level difference variance (optional)').fill('0.09');await panel.getByLabel('Declared quote-credit ceiling (optional)').fill('50000');
 await panel.getByRole('button',{name:'Calculate planning preview'}).click();await expect(panel).toContainText('Conditional primary groups required: 283');await expect(panel).toContainText('below the enumerated quote floor');await expect(panel).toContainText('Other endpoints and joint power remain unqualified');
 mode='head';await panel.getByRole('button',{name:'Calculate planning preview'}).click();await expect(panel.getByRole('alert')).toContainText('disagrees');await expect(panel.getByLabel('Draft cohort planning result')).toHaveCount(0);
 mode='authority';await panel.getByRole('button',{name:'Calculate planning preview'}).click();await expect(panel.getByRole('alert')).toContainText('unsupported authority');expect(f.executionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('engineering controls stay disabled without an approved input catalog',async({page})=>{
 const f=await studio(page,{reviewPacket:true});let reads=0;
 await page.route('**/v1/model-lab/engineering-bootstrap/schema',route=>{reads++;return route.fulfill({json:engineeringCatalog(false)});});
 expect(reads).toBe(0);await page.getByText('Engineering calibration operations',{exact:true}).first().click();
 const panel=page.getByRole('region',{name:'Engineering calibration operations'});
 await expect(panel).toContainText('engineering consumer is disabled');await expect(panel).toContainText('No approved engineering grant');await expect(panel.getByRole('button',{name:'Start approved engineering operation'})).toHaveCount(0);
 expect(reads).toBe(1);expect(f.executionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('lost engineering admission ACK recovers the same original without a second operation',async({page})=>{
 const f=await studio(page,{reviewPacket:true});let creates=0,lookups=0,original=engineeringOriginal,finished=false;const catalog=engineeringCatalog();catalog.paths.critical.profiles.push({id:'synthetic_critical_grant',campaign_id:'campaign_synthetic',head_epoch:1,limits:{max_credits:405,max_wall_seconds:7200,max_storage_bytes:1024**3},planned_cases:1,preflight_only:true,profile_is_not_admission:true});
 await page.route('**/v1/model-lab/engineering-bootstrap/**',route=>{
  const req=route.request(),path=new URL(req.url()).pathname;
  if(path.endsWith('/schema'))return route.fulfill({json:catalog});
  if(req.method()==='POST'){
   creates++;const body=req.postDataJSON();expect(Object.keys(body).sort()).toEqual(['expected_head_epoch','profile_id','request_id']);expect(body.profile_id).toBe('synthetic_grant');expect(req.headers()['idempotency-key']).toBe(body.request_id);expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);
   original={...original,requestID:body.request_id};return route.abort('failed');
  }
  lookups++;expect(path).toContain('/by-request/'+original.requestID);return route.fulfill({json:{...engineeringStatus(original),status:finished?'completed':'queued'}});
 });
 await page.getByText('Engineering calibration operations',{exact:true}).first().click();let panel=page.getByRole('region',{name:'Engineering calibration operations'});
 await panel.getByLabel('Approved engineering grant').selectOption('comparison:synthetic_grant');await expect(panel).toContainText('1 pairs; partial coverage');await panel.getByRole('button',{name:'Start approved engineering operation'}).click();await expect(panel.getByRole('alert')).toContainText('Recover the original status');expect(creates).toBe(1);
 await page.reload();await page.getByText('Engineering calibration operations',{exact:true}).first().click();panel=page.getByRole('region',{name:'Engineering calibration operations'});await expect(panel.getByLabel('Original engineering status')).toContainText('queued');await expect(panel).toContainText(original.requestID);await expect(panel.getByRole('button',{name:'Start approved engineering operation'})).toHaveCount(0);
 const stored=await page.evaluate(()=>Object.entries(sessionStorage).filter(([key])=>key.includes(':engineering-bootstrap:')).map(([,value])=>value).join(' '));expect(stored).not.toContain('synthetic_grant');expect(stored).not.toContain('profile_path');expect(stored).not.toContain('prompt');expect(creates).toBe(1);expect(lookups).toBe(1);expect(f.executionCounts.create).toBe(0);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
 await expect(panel.getByRole('button',{name:'Choose another engineering grant'})).toHaveCount(0);finished=true;await panel.getByRole('button',{name:'Recover original engineering status'}).click();await expect(panel.getByLabel('Original engineering status')).toContainText('completed');await panel.getByRole('button',{name:'Choose another engineering grant'}).click();await panel.getByLabel('Approved engineering grant').selectOption('critical:synthetic_critical_grant');await expect(panel.getByRole('button',{name:'Start approved engineering operation'})).toBeEnabled();expect(creates).toBe(1);
});
