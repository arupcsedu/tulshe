import {expect,it} from 'vitest';
import {agentWorkflowRoles} from '../src/modelLab/agentWorkflow';
import {labSchema} from './modelLabFixture';
import {privatePreviewWorkflowFixture} from './privateVideoPreviewFixture';

it('uses the accepted inference manifest labels without changing the original role IDs or task states',()=>{
 const {experiment,manifest}=privatePreviewWorkflowFixture(),before=structuredClone(experiment.agents),roles=agentWorkflowRoles(experiment,labSchema());
 expect(roles.map(role=>role.id)).toEqual(manifest.map(role=>role.id));expect(roles.find(role=>role.id==='training_developer')?.label).toBe('Adapter compatibility developer');expect(roles.find(role=>role.id==='training_verifier')?.label).toBe('Adapter and execution verifier');
 expect(experiment.agents).toEqual(before);expect(experiment.production_jobs?.jobs.baseline?.id).toBe('job_original_preview_baseline');
});
it('keeps legacy and unknown scopes on their original schema labels',()=>{
 const schema=labSchema();for(const scope of ['private-serving-v1','campaign-v1','unknown']){
  const {experiment}=privatePreviewWorkflowFixture();(experiment.config.agents as Record<string,unknown>).scope=scope;expect(agentWorkflowRoles(experiment,schema)).toBe(schema.roles);
 }
 const {experiment}=privatePreviewWorkflowFixture();delete experiment.config.private_video_preview;expect(agentWorkflowRoles(experiment,schema)).toBe(schema.roles);
});
it('rejects an altered or mismatched manifest commitment instead of relabelling historical states',()=>{
 const schema=labSchema();for(const field of ['digest','pair_digest','label','config_digest']){
  const {experiment,manifest}=privatePreviewWorkflowFixture(),agents=experiment.config.agents as Record<string,unknown>,pair=experiment.config.production as Record<string,unknown>;
  if(field==='digest')agents.digest='0'.repeat(64);else if(field==='pair_digest')pair.agent_manifest_digest='0'.repeat(64);else if(field==='label')manifest[1].label='Uncommitted role label';else experiment.config_sha256='invalid';
  expect(agentWorkflowRoles(experiment,schema)).toBe(schema.roles);
 }
});
it('falls back for incomplete, duplicate, unknown or unsafe role records',()=>{
 const schema=labSchema();for(const change of ['missing','duplicate','unknown','kind','path','hash','extra','unicode']){
  const {experiment,manifest}=privatePreviewWorkflowFixture();
  if(change==='missing')manifest.pop();else if(change==='duplicate')manifest[1].id=manifest[0].id;else if(change==='unknown')manifest[1].id='unrelated_role';else if(change==='kind')manifest[1].kind='master';else if(change==='path')manifest[1].skill_file='../../private/secret';else if(change==='hash')manifest[1].skill_sha256='invalid';else if(change==='extra')Object.assign(manifest[1],{private_path:'/never/render'});else manifest[1].label='bad\ud800';
  expect(agentWorkflowRoles(experiment,schema)).toBe(schema.roles);
 }
});
