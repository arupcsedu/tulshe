import {describe,it,expect} from 'vitest';
import {applyEvent,parseSSE,quoteExpired,safeSourceURL} from '../src/state';
import jobFixture from '../../../contracts/fixtures/job.json';
import quoteFixture from '../../../contracts/fixtures/quote.json';
import type {Job,Quote,JobEvent} from '../src/types';
const event=(sequence:number,data:Record<string,unknown>):JobEvent=>({id:`job_fixture:${sequence}`,job_id:'job_fixture',sequence,type:'token',data,created_at:'2026-11-14T20:00:00Z'});
describe('shared client state',()=>{
 it('ignores duplicate and foreign-job tokens',()=>{const job={...jobFixture,state:'processing',output_text:'hello',event_cursor:'job_fixture:1'} as Job;const next=applyEvent(job,event(2,{token:' world'}));expect(next.output_text).toBe('hello world');expect(applyEvent(next,event(2,{token:'duplicate'}))).toEqual(next);expect(applyEvent(job,{...event(4,{token:'foreign'}),job_id:'other'})).toEqual(job);});
 it('never reopens a terminal job on delayed state delivery',()=>{const next=applyEvent(jobFixture as Job,{...event(7,{state:'processing'}),type:'state'});expect(next.state).toBe('completed');});
 it('expires quotes exactly at the boundary',()=>{const quote=quoteFixture as Quote;expect(quoteExpired(quote,Date.parse(quote.expires_at)-1)).toBe(false);expect(quoteExpired(quote,Date.parse(quote.expires_at))).toBe(true);});
 it('parses monotonic composite SSE cursor and inert multiline data',()=>{expect(parseSSE('id: job_fixture:8\nevent: token\ndata: {"token":"বাংলা"}')).toMatchObject({id:'job_fixture:8',sequence:8,data:{token:'বাংলা'}});expect(parseSSE(': heartbeat')).toBeNull();expect(parseSSE('id: job_fixture:2\ndata: bad')).toBeNull();});
 it('allows only web source URLs without embedded credentials',()=>{for(const url of ['javascript:alert(1)','data:text/html,bad','https://secret:password@example.com','/relative','file:///etc/passwd'])expect(safeSourceURL(url)).toBeNull();expect(safeSourceURL('https://evidence.example.test/source')).toBe('https://evidence.example.test/source');});
});
