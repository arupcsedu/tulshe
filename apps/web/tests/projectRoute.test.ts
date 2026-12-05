import {describe,expect,it} from 'vitest';
import {composerProjectAfterLoad,resolveProjectRoute} from '../src/project/route';
import type {Project} from '../src/types';

const project=(id:string,workspace_id='workspace_a',extra:Partial<Project>={}):Project=>({
 id,workspace_id,name:id,created_at:'2026-12-04T00:00:00Z',updated_at:'2026-12-04T00:00:00Z',revision:1,...extra,
});
const projects=[project('first'),project('requested')];

describe('project article routing and independent composer identity',()=>{
 it('waits for the current workspace list instead of mounting the remembered/default project',()=>{
  expect(resolveProjectRoute('#/projects/requested',projects,'workspace_a',false)).toEqual({kind:'loading'});
  expect(resolveProjectRoute('#/projects/requested',[],'workspace_a',false)).toEqual({kind:'loading'});
  expect(resolveProjectRoute('#/projects/requested',projects,'workspace_a',true)).toEqual({kind:'project',project:projects[1]});
 });
 it('direct reload selects the exact second project before any default-project effect',()=>{
  const id=composerProjectAfterLoad(projects,'workspace_a','first','#/projects/requested');
  expect(id).toBe('requested');
  expect(resolveProjectRoute('#/projects/requested',projects,'workspace_a',true)).toEqual({kind:'project',project:projects[1]});
 });
 it.each(['#/projects/missing','#/projects/%E0%A4%A','#/projects/first%2Fother'])('never falls back to another article for unavailable URL %s',hash=>{
  expect(resolveProjectRoute(hash,projects,'workspace_a',true)).toEqual({kind:'unavailable'});
 });
 it('waits after a workspace switch and rejects a stale/foreign workspace list',()=>{
  expect(resolveProjectRoute('#/projects/requested',projects,'workspace_b',false)).toEqual({kind:'loading'});
  expect(resolveProjectRoute('#/projects/requested',projects,'workspace_b',true)).toEqual({kind:'unavailable'});
 });
 it('preserves nested source-review routes and exact encoded project IDs',()=>{
  expect(resolveProjectRoute('#/projects/requested/assets/source/review',projects,'workspace_a',true)).toEqual({kind:'project',project:projects[1]});
  const encoded=project('requested:one');
  expect(resolveProjectRoute('#/projects/requested%3Aone',[encoded],'workspace_a',true)).toEqual({kind:'project',project:encoded});
 });
 it.each(['ready','submitting','uncertain'])('viewing another article keeps prepared %s submission on its original project',_phase=>{
  expect(composerProjectAfterLoad(projects,'workspace_a','requested','#/projects/requested','first')).toBe('first');
  expect(resolveProjectRoute('#/projects/requested',projects,'workspace_a',true)).toEqual({kind:'project',project:projects[1]});
 });
 it('keeps an in-flight composer/upload project while the visible URL remains independent',()=>{
  expect(composerProjectAfterLoad(projects,'workspace_a','first','#/projects/requested',undefined,true)).toBe('first');
  expect(composerProjectAfterLoad(projects,'workspace_a','first','#/projects/requested',undefined,false)).toBe('requested');
 });
 it('does not replace an immutable recovery identity even when its project was withdrawn',()=>{
  expect(composerProjectAfterLoad(projects,'workspace_a','first','#/projects/requested','withdrawn')).toBe('withdrawn');
  expect(resolveProjectRoute('#/projects/withdrawn',projects,'workspace_a',true)).toEqual({kind:'unavailable'});
 });
 it('retains ordinary project-list/composer fallback and archived read access',()=>{
  expect(resolveProjectRoute('#/projects',projects,'workspace_a',false)).toEqual({kind:'list'});
  expect(composerProjectAfterLoad(projects,'workspace_a','requested','#/create')).toBe('requested');
  expect(composerProjectAfterLoad([project('archived','workspace_a',{is_archived:true}),...projects],'workspace_a','','#/create')).toBe('first');
  const archived=project('archived','workspace_a',{is_archived:true});
  expect(resolveProjectRoute('#/projects/archived',[archived],'workspace_a',true)).toEqual({kind:'project',project:archived});
 });
});
