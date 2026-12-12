import {afterEach,it,expect,vi} from 'vitest';
import {streamJob} from '../src/api';
import type {JobEvent} from '../../../sdk/typescript';
afterEach(()=>vi.unstubAllGlobals());
it('replays the original cursor and parses fragmented UTF8 activity without exposing reasoning fields',async()=>{
 const value={id:'retriever',sequence:3,agent:'Research agent',label:'Source lookup',status:'running',summary:'বাংলা source status'};
 const bytes=new TextEncoder().encode(`id: job_fixture:3\r\nevent: activity\r\ndata: ${JSON.stringify({activity:value})}\r\n\r\n`);
 const fetch=vi.fn(async()=>new Response(new ReadableStream({start(controller){for(let index=0;index<bytes.length;index+=3)controller.enqueue(bytes.slice(index,index+3));controller.close();}}),{headers:{'Content-Type':'text/event-stream'}}));vi.stubGlobal('fetch',fetch);
 const events:JobEvent[]=[],opened=vi.fn();await streamJob('job_fixture','job_fixture:2',event=>events.push(event),new AbortController().signal,opened);
 expect(opened).toHaveBeenCalledOnce();expect(events).toHaveLength(1);expect(events[0].data.activity).toEqual(value);expect(new Headers(fetch.mock.calls[0][1]?.headers).get('Last-Event-ID')).toBe('job_fixture:2');
});
it('closes an oversized live response so recovery can use the canonical job without another admission',async()=>{
 let cancelled=false;const fetch=vi.fn(async()=>new Response(new ReadableStream({start(controller){controller.enqueue(new TextEncoder().encode('x'.repeat(1048577)));},cancel(){cancelled=true;}})));vi.stubGlobal('fetch',fetch);
 const received=vi.fn();await expect(streamJob('job_fixture','job_fixture:2',received,new AbortController().signal)).rejects.toThrow('Recovering from job status');
 expect(cancelled).toBe(true);expect(received).not.toHaveBeenCalled();expect(fetch).toHaveBeenCalledOnce();expect(fetch.mock.calls[0][1]).not.toHaveProperty('method','POST');
});
