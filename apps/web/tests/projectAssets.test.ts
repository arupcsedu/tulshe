import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest';
import {setWorkspace} from '../src/api';
import {hydrateProjectAssets,mergeProjectAssets,projectAssetPage} from '../src/project/assets';
import type {Asset} from '../../../sdk/typescript';

const asset=(id:string,patch:Partial<Asset>={}):Asset=>({id,workspace_id:'workspace_alpha',project_id:'project_a',filename:id+'.wav',mime_type:'audio/wav',size_bytes:16,sha256:'a'.repeat(64),state:'ready',created_at:'2026-11-23T00:00:00.000001Z',expires_at:'2026-12-23T00:00:00Z',...patch});

beforeEach(()=>setWorkspace('workspace_alpha'));
afterEach(()=>{vi.unstubAllGlobals();setWorkspace('');});

describe('project file pagination and retained timeline sources',()=>{
 it('merges overlapping pages and newer metadata without duplicating sources or losing timestamp precision',()=>{
  const oldest=asset('a',{created_at:'2026-11-23T00:00:00.000001Z'});
  const newer=asset('z',{created_at:'2026-11-23T00:00:00.000002Z'});
  const tied=asset('b',{created_at:oldest.created_at});
  const refreshed={...oldest,filename:'renamed.wav'};
  expect(mergeProjectAssets([oldest,newer],[tied,refreshed])).toEqual([newer,refreshed,tied]);
 });

 it('retains an empty filtered page cursor so the user can reach older visible files',async()=>{
  const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[],next_cursor:'older.position'})));
  vi.stubGlobal('fetch',fetch);
  expect(await projectAssetPage('project_a','first.position')).toEqual({items:[],next_cursor:'older.position'});
  const url=new URL(fetch.mock.calls[0][0],'http://example.test');
  expect(url.searchParams.get('cursor')).toBe('first.position');
  expect(url.searchParams.get('limit')).toBe('100');
 });

 it('rejects a nonadvancing cursor instead of presenting an endless older-files loop',async()=>{
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({items:[],next_cursor:'same.position'}))));
  await expect(projectAssetPage('project_a','same.position')).rejects.toMatchObject({code:'invalid_cursor'});
 });

 it('hydrates older master and clip metadata directly, tolerating revoked references and rejecting another project',async()=>{
  const master=asset('old-master'),clip=asset('old-clip'),foreign=asset('foreign',{project_id:'project_b'});
  const fetch=vi.fn(async(url:string)=>{
   const value=[master,clip,foreign].find(item=>url.endsWith('/'+item.id));
   return value?new Response(JSON.stringify(value)):new Response(JSON.stringify({error:{code:'not_found',message:'Unavailable'}}),{status:404});
  });
  vi.stubGlobal('fetch',fetch);
  const result=await hydrateProjectAssets('project_a',[asset('new-file')],['old-master','old-clip','old-master','removed','foreign','new-file']);
  expect(result.map(item=>item.id)).toEqual(['new-file','old-clip','old-master']);
  expect(fetch).toHaveBeenCalledTimes(4);
 });

 it('does not treat a server failure as a missing source',async()=>{
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({error:{code:'temporary_failure',message:'Retry'}}),{status:500})));
  await expect(hydrateProjectAssets('project_a',[],['master'])).rejects.toMatchObject({status:500});
 });

 it('discards a file page if the workspace changes while JSON is being read',async()=>{
  let release!:(value:unknown)=>void;
  const body=new Promise(resolve=>{release=resolve;});
  const response={ok:true,status:200,json:()=>body};
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue(response));
  const page=projectAssetPage('project_a');
  await Promise.resolve();await Promise.resolve();
  setWorkspace('workspace_beta');
  release({items:[asset('private')],next_cursor:null});
  await expect(page).rejects.toMatchObject({code:'scope_changed'});
 });

 it('discards hydrated source metadata after a workspace switch during body decoding',async()=>{
  let release!:(value:unknown)=>void;
  const body=new Promise(resolve=>{release=resolve;});
  vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:true,status:200,json:()=>body}));
  const result=hydrateProjectAssets('project_a',[],['old-master']);
  await Promise.resolve();await Promise.resolve();
  setWorkspace('workspace_beta');
  release(asset('old-master'));
  await expect(result).rejects.toMatchObject({code:'scope_changed'});
 });
});
