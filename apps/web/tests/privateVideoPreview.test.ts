import {afterEach,expect,it,vi} from 'vitest';
import {APIError,setSession,setWorkspace} from '../src/api';
import type {Session} from '../src/types';
import session from '../../../contracts/fixtures/session.json' with {type:'json'};
import {matchesPrivatePreviewAdmission,privatePreviewCredits,privatePreviewDraftError,privatePreviewPendingKey,privatePreviewScope,restorePrivatePreviewPending,validatePrivatePreviewSchema} from '../src/modelLab/privateVideoPreview';
import {definitePrivatePreviewRejection,privateVideoPreviewAPI} from '../src/modelLab/privateVideoPreviewAPI';
import {productionPendingKey} from '../src/modelLab/productionEvaluation';
import {privatePreviewExperiment,privatePreviewSchema} from './privateVideoPreviewFixture';

afterEach(()=>{vi.unstubAllGlobals();vi.restoreAllMocks();setSession(null);setWorkspace('');});
it('keeps prompt-free uncertain receipts separate from fixed private comparisons and other workspaces',()=>{
 const pending={requestID:'custom-request-one',userID:'alice',workspaceID:'alpha'},raw=JSON.stringify(pending);
 expect(privatePreviewPendingKey('alice','alpha')).not.toBe(productionPendingKey('alice','alpha'));
 expect(restorePrivatePreviewPending(raw,'alice','alpha')).toEqual(pending);
 for(const value of [null,'{',JSON.stringify({...pending,prompt:'Private scene'}),JSON.stringify({...pending,duration:30}),JSON.stringify({...pending,userID:'bob'}),JSON.stringify({...pending,workspaceID:'beta'}),JSON.stringify({...pending,requestID:'../request'})])expect(restorePrivatePreviewPending(value,'alice','alpha')).toBeNull();
});
it('accepts the current unqualified schema and no-profile state with bounded execution/pricing',()=>{
 const schema=privatePreviewSchema();expect(validatePrivatePreviewSchema(schema)).toBe(schema);expect(validatePrivatePreviewSchema(privatePreviewSchema(false)).profiles).toEqual([]);
 const profile=schema.profiles[0];for(const duration of [20,21,25,30])expect(privatePreviewCredits(profile,duration)).toBe(630);
 for(const duration of [0,19,20.5,31,NaN,Infinity])expect(privatePreviewCredits(profile,duration)).toBeNull();
});
it.each([{quality_qualified:true},{head_epoch:0},{profile_digest:'unknown'},{adapter_sha256:'unknown'},{id:'../private'}])('rejects changed profile authority %j',change=>{
 const value=privatePreviewSchema();Object.assign(value.profiles[0],change);expect(()=>validatePrivatePreviewSchema(value)).toThrow();
});
it('rejects unsupported controls, rates and nonfinite limits',()=>{
 for(const change of [{min_duration_seconds:5},{max_duration_seconds:31},{max_prompt_characters:3000},{max_execution_seconds:Infinity},{max_execution_seconds:18001},{max_execution_seconds:0},{max_storage_bytes:1}]){
  const value=privatePreviewSchema();Object.assign(value.profiles[0].limits,change);expect(()=>validatePrivatePreviewSchema(value)).toThrow();
 }
 for(const change of [{credits_per_video:0},{credits_per_video:250},{agent_credits:0}]){const value=privatePreviewSchema();Object.assign(value.profiles[0].pricing,change);expect(()=>validatePrivatePreviewSchema(value)).toThrow();}
 const duplicate=privatePreviewSchema();duplicate.profiles.push(structuredClone(duplicate.profiles[0]));expect(()=>validatePrivatePreviewSchema(duplicate)).toThrow();
});
it('requires a nonempty bounded valid prompt and the current valid integer duration draft',()=>{
 const profile=privatePreviewSchema().profiles[0];expect(privatePreviewDraftError(profile,'A camera orbits the tower.',20)).toBeNull();
 for(const prompt of ['','   ','bad\0input','x'.repeat(2001),'\ud800'])expect(privatePreviewDraftError(profile,prompt,20)).not.toBeNull();
 for(const duration of [19,20.5,31,NaN])expect(privatePreviewDraftError(profile,'Scene',duration)).not.toBeNull();
 expect(privatePreviewDraftError(profile,'Scene',20,false)).not.toBeNull();
});
it('catches a 30-second shot requested with a 25-second comparison duration',()=>{
 const profile=privatePreviewSchema().profiles[0];
 const prompt='A continuous, epic 30-second cinematic documentary tracking shot.\n[0:00–0:25] Track the landscape.';
 expect(privatePreviewDraftError(profile,prompt,25)).toMatch(/requests 30 seconds/);
 expect(privatePreviewDraftError(profile,prompt,30)).toBeNull();
 expect(privatePreviewDraftError(profile,'The camera pauses for 5 seconds.',25)).toBeNull();
});
it('binds long previews to original request, source, settings and exact private scope while excluding scientific controls',()=>{
 const original=privatePreviewExperiment();expect(privatePreviewScope(original)).not.toBeNull();
 for(const name of ['campaign_pair','campaign_safety','engineering_comparison','engineering_critical','engineering_qualification']){
  const value=structuredClone(original);value.config[name]={};expect(privatePreviewScope(value)).toBeNull();
 }
 for(const change of [{request_id:'different'},{profile_sha256:'0'.repeat(64)},{profile_id:'other'},{duration_seconds:5},{prompt_digest:'0'.repeat(64)},{extra:true}]){
  const value=structuredClone(original),pair=value.config.production as Record<string,unknown>;Object.assign(pair.preview_scope as object,change);expect(privatePreviewScope(value)).toBeNull();
 }
 const missing=structuredClone(original);delete missing.config.private_video_preview;expect(privatePreviewScope(missing)).toBeNull();
});
it('sends the unmodified custom prompt and same original key in one workspace-scoped paired admission',async()=>{
 setSession(session as Session);setWorkspace('workspace_alpha');const profile=privatePreviewSchema().profiles[0],pending={requestID:'custom-request-one',userID:session.user.id,workspaceID:'workspace_alpha'},prompt='Shot 1: circle the tower.\nShot 2: pan slowly to the sea.';
 const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify(privatePreviewExperiment(pending.requestID,30,prompt)),{status:201}));vi.stubGlobal('fetch',fetch);
 const response=await privateVideoPreviewAPI.create(profile,pending,prompt,30);expect(response.request_id).toBe(pending.requestID);expect(fetch).toHaveBeenCalledTimes(1);
 const [url,options]=fetch.mock.calls[0]as [string,RequestInit];expect(url).toBe('/v1/model-lab/private-video-previews');expect(options.method).toBe('POST');expect(JSON.parse(options.body as string)).toEqual({request_id:pending.requestID,profile_id:profile.id,expected_head_epoch:1,expected_profile_sha256:profile.profile_digest,prompt,duration_seconds:30});
 const headers=new Headers(options.headers);expect(headers.get('Idempotency-Key')).toBe(pending.requestID);expect(headers.get('X-Workspace-ID')).toBe('workspace_alpha');expect(headers.get('X-CSRF-Token')).toBe(session.csrf_token);
});
it('keeps a mismatched accepted prompt, duration or profile acknowledgment uncertain',()=>{
 const profile=privatePreviewSchema().profiles[0],pending={requestID:'custom-request-one',userID:session.user.id,workspaceID:'workspace_alpha'},prompt='An original camera scene.',value=privatePreviewExperiment(pending.requestID,30,prompt);
 expect(matchesPrivatePreviewAdmission(value,profile,pending,prompt,30)).toBe(true);
 expect(matchesPrivatePreviewAdmission(value,profile,pending,prompt+' changed',30)).toBe(false);
 expect(matchesPrivatePreviewAdmission(value,profile,pending,prompt,20)).toBe(false);
 expect(matchesPrivatePreviewAdmission(value,{...profile,profile_digest:'0'.repeat(64)},pending,prompt,30)).toBe(false);
 expect(matchesPrivatePreviewAdmission(value,{...profile,id:'another'},pending,prompt,30)).toBe(false);
 expect(matchesPrivatePreviewAdmission(value,profile,{...pending,requestID:'another'},prompt,30)).toBe(false);
});
it('posts and acknowledges the outer-trimmed prompt while preserving every inner scene character',async()=>{
 setSession(session as Session);setWorkspace('workspace_alpha');const profile=privatePreviewSchema().profiles[0],pending={requestID:'custom-trimmed-original',userID:session.user.id,workspaceID:'workspace_alpha'};
 const draft=' \n  Shot 1: orbit the tower.  \nShot 2: pan toward the sea.\n  ',acceptedPrompt=draft.trim();
 const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify(privatePreviewExperiment(pending.requestID,30,acceptedPrompt)),{status:201}));vi.stubGlobal('fetch',fetch);
 const value=await privateVideoPreviewAPI.create(profile,pending,acceptedPrompt,30),body=JSON.parse((fetch.mock.calls[0]as [string,RequestInit])[1].body as string);
 expect(body.prompt).toBe('Shot 1: orbit the tower.  \nShot 2: pan toward the sea.');expect(draft).toMatch(/^ \n  Shot/);
 expect(matchesPrivatePreviewAdmission(value,profile,pending,acceptedPrompt,30)).toBe(true);expect(matchesPrivatePreviewAdmission(value,profile,pending,draft,30)).toBe(false);
});
it('clears only known pre-admission refusals, retaining unknown acknowledgements for original recovery',()=>{
 for(const [status,code]of [[404,'model_lab_private_preview_profile_unavailable'],[404,'model_lab_private_preview_unavailable'],[409,'model_lab_private_preview_profile_changed'],[402,'model_lab_private_preview_budget'],[503,'model_lab_private_preview_unavailable'],[403,'step_up_required'],[403,'model_lab_private_preview_session_short'],[429,'member_spend_ceiling']]as const)expect(definitePrivatePreviewRejection(new APIError(status,code,'Not admitted'))).toBe(true);
 for(const error of [new Error('Lost ACK'),new APIError(500,'unknown','Unknown'),new APIError(409,'idempotency_conflict','Unknown'),new APIError(503,'gateway_error','Unknown')])expect(definitePrivatePreviewRejection(error)).toBe(false);
});
