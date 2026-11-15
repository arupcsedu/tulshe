import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {api,downloadAccountArchive,MAX_ACCOUNT_ARCHIVE_BYTES,setSession,setWorkspace} from '../src/api';
import session from '../../../contracts/fixtures/session.json' with {type:'json'};
const bytes=(text:string)=>new TextEncoder().encode(text);
beforeEach(()=>{setSession(session);setWorkspace('workspace_alpha');});
afterEach(()=>{setSession(null);setWorkspace('');vi.unstubAllGlobals();vi.useRealTimers();});
it('reads an authenticated ZIP with chunked signature and originating workspace',async()=>{
 const fetch=vi.fn(async()=>new Response(new ReadableStream({start(controller){controller.enqueue(bytes('PK'));controller.enqueue(bytes('\x03\x04archive'));controller.close();}}),{headers:{'Content-Type':'application/zip'}}));vi.stubGlobal('fetch',fetch);
 const blob=await downloadAccountArchive();expect(blob.type).toBe('application/zip');expect(await blob.text()).toBe('PK\x03\x04archive');expect(fetch.mock.calls[0][1]).toMatchObject({credentials:'include',cache:'no-store',headers:{'X-Workspace-ID':'workspace_alpha'}});
});
it.each([413,409,503])('surfaces canonical HTTP%s errors instead of returning a ZIP',async status=>{
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({error:{code:'archive_unavailable',message:'Export cannot complete. Retry safely.'}}),{status,headers:{'Content-Type':'application/json'}})));
 await expect(downloadAccountArchive()).rejects.toMatchObject({status,code:'archive_unavailable',message:'Export cannot complete. Retry safely.'});
});
it('rejects successful JSON and a JSON body incorrectly labelled as ZIP',async()=>{
 for(const type of ['application/json','application/zip']){vi.stubGlobal('fetch',vi.fn(async()=>new Response('{"error":"not an archive"}',{headers:{'Content-Type':type}})));await expect(downloadAccountArchive()).rejects.toMatchObject({code:'invalid_archive'});}
});
it('rejects an oversized declared archive without consuming it',async()=>{
 let cancelled=false;vi.stubGlobal('fetch',vi.fn(async()=>new Response(new ReadableStream({cancel(){cancelled=true;}}),{headers:{'Content-Type':'application/zip','Content-Length':String(MAX_ACCOUNT_ARCHIVE_BYTES+1)}})));
 await expect(downloadAccountArchive()).rejects.toMatchObject({status:413,code:'data_export_too_large'});expect(cancelled).toBe(true);
});
it('enforces the512MiB streamed-body cap without trusting a missing size header',async()=>{
 // Reuse one immutable1MiB block to cross the real byte counter without a513MiB fixture.
 const chunk=new Uint8Array(1024*1024);chunk.set(bytes('PK\x03\x04'));let cancelled=false;
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(new ReadableStream({pull(controller){controller.enqueue(chunk);},cancel(){cancelled=true;}}),{headers:{'Content-Type':'application/zip'}})));
 await expect(downloadAccountArchive()).rejects.toMatchObject({status:413});expect(cancelled).toBe(true);
});
it('bounds error parsing to64KiB and cancels the remainder',async()=>{
 const payload=bytes(JSON.stringify({error:{code:'bounded_error',message:'Try a smaller export.'}})+' '.repeat(131072));let cancelled=false;
 vi.stubGlobal('fetch',vi.fn(async()=>new Response(new ReadableStream({start(controller){controller.enqueue(payload);},cancel(){cancelled=true;}}),{status:413,headers:{'Content-Type':'application/json'}})));
 await expect(downloadAccountArchive()).rejects.toMatchObject({status:413,code:'bounded_error'});expect(cancelled).toBe(true);
});
it('cancels a pending private body across workspace changes even when switching back',async()=>{
 let cancelled=false;const fetch=vi.fn(async()=>new Response(new ReadableStream({start(controller){controller.enqueue(bytes('PK\x03\x04'));},cancel(){cancelled=true;}}),{headers:{'Content-Type':'application/zip'}}));vi.stubGlobal('fetch',fetch);
 const pending=downloadAccountArchive();const assertion=expect(pending).rejects.toMatchObject({code:'scope_changed'});await vi.waitFor(()=>expect(fetch).toHaveBeenCalledOnce());await Promise.resolve();setWorkspace('workspace_beta');setWorkspace('workspace_alpha');await assertion;expect(cancelled).toBe(true);
});
it('cancels a pending private body on logout',async()=>{
 let cancelled=false;vi.stubGlobal('fetch',vi.fn(async()=>new Response(new ReadableStream({start(controller){controller.enqueue(bytes('PK\x03\x04'));},cancel(){cancelled=true;}}),{headers:{'Content-Type':'application/zip'}})));
 const pending=downloadAccountArchive();const assertion=expect(pending).rejects.toMatchObject({code:'scope_changed'});await Promise.resolve();await Promise.resolve();setSession(null);await assertion;expect(cancelled).toBe(true);
});
it('honors component cancellation and the150second body deadline',async()=>{
 vi.useFakeTimers();const body=()=>new Response(new ReadableStream({start(controller){controller.enqueue(bytes('PK\x03\x04'));}}),{headers:{'Content-Type':'application/zip'}});vi.stubGlobal('fetch',vi.fn(async()=>body()));
 const controller=new AbortController(),pending=downloadAccountArchive(controller.signal);const aborted=expect(pending).rejects.toMatchObject({name:'AbortError'});await Promise.resolve();controller.abort();await aborted;
 const timed=expect(downloadAccountArchive()).rejects.toMatchObject({status:408,code:'account_export_timeout'});await vi.advanceTimersByTimeAsync(150000);await timed;
});

it('cancels an archive as soon as logout starts before the session response finishes',async()=>{
 let cancelled=false,finishLogout!:()=>void;const gate=new Promise<void>(resolve=>finishLogout=resolve);
 vi.stubGlobal('fetch',vi.fn(async(path:string)=>{if(path.endsWith('/v1/auth/logout')){await gate;return new Response(null,{status:204});}return new Response(new ReadableStream({start(controller){controller.enqueue(bytes('PK\x03\x04'));},cancel(){cancelled=true;}}),{headers:{'Content-Type':'application/zip'}});}));
 const pending=downloadAccountArchive();const assertion=expect(pending).rejects.toMatchObject({code:'scope_changed'});await Promise.resolve();await Promise.resolve();const logout=api.logout();await assertion;expect(cancelled).toBe(true);finishLogout();await logout;
});
