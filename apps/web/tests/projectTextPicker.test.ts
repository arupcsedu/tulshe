import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest';
import type {Asset,Capability} from '../../../sdk/typescript';
import catalog from '../../../contracts/fixtures/capabilities.json';
import {setWorkspace} from '../src/api';
import ProjectTextPicker,{freshProjectTextAsset,projectTextAssetError,type ProjectTextSelection} from '../src/ProjectTextPicker';

const now=Date.parse('2026-11-25T00:00:00Z');
const asset=(id='asset_a',patch:Partial<Asset>={}):Asset=>({id,workspace_id:'workspace_alpha',project_id:'project_a',filename:id+'.txt',mime_type:'text/plain',size_bytes:100,sha256:'a'.repeat(64),state:'ready',expires_at:'2099-01-01T00:00:00Z',...patch});
const selection=(attachments:Asset[]=[]):ProjectTextSelection=>({workspaceID:'workspace_alpha',projectID:'project_a',capability:catalog.capabilities.find(value=>value.id==='research-documents-brief') as unknown as Capability,attachments});
beforeEach(()=>setWorkspace('workspace_alpha'));
afterEach(()=>{vi.unstubAllGlobals();setWorkspace('');});

describe('saved project text selection',()=>{
 it('uses the same accepted file and aggregate bounds for existing files',()=>{
  const four=Array.from({length:4},(_,index)=>asset('full_'+index,{size_bytes:262144}));
  expect(projectTextAssetError(four[3],selection(four.slice(0,3)),now)).toBeNull();
  expect(projectTextAssetError(asset('over'),selection(four),now)).toMatch(/1 MiB/);
  expect(projectTextAssetError(asset(),selection(Array.from({length:8},(_,index)=>asset('saved_'+index))),now)).toMatch(/eight/);
  for(const size of [0,262145,1.5])expect(projectTextAssetError(asset('size',{size_bytes:size}),selection(),now)).toMatch(/256 KiB/);
 });
 it('rejects duplicates, foreign files and incompatible retained attachments',()=>{
  expect(projectTextAssetError(asset(),selection([asset()]),now)).toMatch(/already attached/);
  for(const patch of [{workspace_id:'workspace_beta'},{project_id:'project_b'}])expect(projectTextAssetError(asset('foreign',patch),selection(),now)).toMatch(/current project/);
  expect(projectTextAssetError(asset(),selection([asset('old',{project_id:'project_b'})]),now)).toMatch(/another project/);
 });
 it('rejects nonready, wrong-type, expired and malformed-expiry metadata',()=>{
  for(const state of ['uploading','scanning','rejected'] as const)expect(projectTextAssetError(asset('unready',{state}),selection(),now)).toMatch(/ready/);
  expect(projectTextAssetError(asset('pdf',{mime_type:'application/pdf'}),selection(),now)).toMatch(/UTF-8/);
  for(const expires_at of [undefined,'invalid','2026-11-25T00:00:00Z'])expect(projectTextAssetError(asset('expired',{expires_at}),selection(),now)).toMatch(/expired/);
 });
 it('requires an available explicit workspace-document capability',()=>{
  for(const patch of [{route:'wikipedia-readonly'},{available:false},{readiness:'blocked'}]){
   const context=selection();context.capability={...context.capability,...patch} as Capability;
   expect(projectTextAssetError(asset(),context,now)).toMatch(/unavailable/);
  }
 });
 it('fetches the original asset afresh without creating an upload, quote or job',async()=>{
  const fresh=asset('existing',{sha256:'b'.repeat(64)}),fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify(fresh)));
  vi.stubGlobal('fetch',fetch);
  expect(await freshProjectTextAsset('existing','workspace_alpha','project_a')).toEqual(fresh);
  expect(fetch).toHaveBeenCalledTimes(1);expect(fetch.mock.calls[0][0]).toBe('/v1/assets/existing');
  expect(fetch.mock.calls[0][1].method).toBeUndefined();
 });
 it('rejects an authoritative lookup that no longer identifies the selected project file',async()=>{
  for(const patch of [{id:'another'},{workspace_id:'workspace_beta'},{project_id:'project_b'}]){
   vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify(asset('existing',patch)))));
   await expect(freshProjectTextAsset('existing','workspace_alpha','project_a')).rejects.toMatchObject({code:'project_text_unavailable'});
  }
 });
 it('does not request another workspace and discards a response after JSON decoding changes context',async()=>{
  const fetch=vi.fn();vi.stubGlobal('fetch',fetch);
  await expect(freshProjectTextAsset('existing','workspace_beta','project_a')).rejects.toMatchObject({code:'scope_changed'});expect(fetch).not.toHaveBeenCalled();
  let release!:(value:Asset)=>void;const body=new Promise<Asset>(resolve=>{release=resolve;});
  fetch.mockResolvedValue({ok:true,status:200,json:()=>body});
  const loading=freshProjectTextAsset('existing','workspace_alpha','project_a');await Promise.resolve();await Promise.resolve();
  setWorkspace('workspace_beta');release(asset('existing'));
  await expect(loading).rejects.toMatchObject({code:'scope_changed'});
 });
 it('does not use an abandoned project lookup after its component aborts',async()=>{
  const abort=new AbortController();let release!:(value:Asset)=>void;const body=new Promise<Asset>(resolve=>{release=resolve;});
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:true,status:200,json:()=>body}));
  const loading=freshProjectTextAsset('existing','workspace_alpha','project_a',abort.signal);await Promise.resolve();await Promise.resolve();
  abort.abort();release(asset('existing'));
  await expect(loading).rejects.toMatchObject({name:'AbortError'});
 });
 it('starts as a compact locked disclosure without loading or revealing file metadata',()=>{
  const fetch=vi.fn();vi.stubGlobal('fetch',fetch);
  const markup=renderToStaticMarkup(createElement(ProjectTextPicker,{...selection([asset('private')]),disabled:true,onAdd:()=>null,onError:()=>{}}));
  expect(markup).toContain('Choose project text files');expect(markup).toContain('aria-expanded="false"');expect(markup).toContain('disabled=""');
  expect(markup).not.toContain('private.txt');expect(markup).not.toContain('Project text files</');expect(fetch).not.toHaveBeenCalled();
 });
});
