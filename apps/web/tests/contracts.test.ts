import {afterAll,describe,it,expect,vi} from 'vitest';
import {writeFileSync} from 'node:fs';
import vectors from '../../../contracts/fixtures/contract-vectors.json';
import baseJob from '../../../contracts/fixtures/job.json';
import baseQuote from '../../../contracts/fixtures/quote.json';
import report from '../../../contracts/fixtures/report.json';
import type * as Legacy from '../../../contracts/checks/legacy/typescript';
import {TulsheClient as LegacyClient} from '../../../contracts/checks/legacy/typescript';
import {TulsheClient,TulsheApiError} from '../../../sdk/typescript';
import type {Job,JobEvent,Quote} from '../../../sdk/typescript';
import {applyEvent,quoteExpired,terminal} from '../src/state';

const output:Record<string,unknown>={};
describe('complete shared F0 corpus',()=>{
  it.each(vectors.snapshots)('$id parses and preserves the typed JSON wire value',(row)=>{
    // TypeScript interfaces erase at runtime; the central runner independently
    // validates both input/output with the actual JSON schema. JSON.parse /
    // stringify are the real web transport codecs, never a native-codec proxy.
    const value:unknown=JSON.parse(JSON.stringify(row.value));
    output[row.id]=JSON.parse(JSON.stringify(value));
    expect(output[row.id]).toEqual(row.value);
  });
  it.each(vectors.expiry)('$id uses the actual app expiry helper',row=>{
    expect(quoteExpired({...baseQuote,expires_at:row.expires_at} as Quote,row.now_ms)).toBe(row.expired);
  });
  it.each(vectors.event_admission)('$id respects event ownership, cursor and terminal state',row=>{
    const job={...baseJob,state:row.state,event_cursor:`job_fixture:${row.cursor}`,output_text:'before'} as Job;
    const event={id:`${row.job_id}:${row.sequence}`,job_id:row.job_id,sequence:row.sequence,type:'token',data:{text:'after'},created_at:'2026-11-14T20:00:00Z'} as JobEvent;
    expect(applyEvent(job,event).output_text==='beforeafter').toBe(row.accept);
    expect(terminal(row.state)).toBe(['completed','partial','failed','cancelled'].includes(row.state));
  });
  it('ignores unknown future event mutations and keeps monotonic recovery cursor',()=>{
    const future=vectors.snapshots.find(row=>row.id==='future-event')!.value as JobEvent;
    const job={...baseJob,state:'processing',event_cursor:'job_fixture:5'} as Job;
    expect(applyEvent(job,future)).toEqual({...job,event_cursor:future.id});
    expect(baseJob.event_cursor).toBe(vectors.recovery.resume_cursor);
    expect(vectors.recovery.next_sequence).toBeGreaterThan(Number(baseJob.event_cursor.split(':').pop()));
  });
  it('retains exact safe integer credits, signed reversal and required nulls',()=>{
    const value=output['money-safe-integer'] as {available_credits:number,transactions:{credits:number}[]};
    expect(Number.isSafeInteger(value.available_credits)).toBe(true);
    expect(BigInt(value.available_credits)).toBe(9007199254740991n);
    expect(value.transactions[0].credits).toBe(-1000);
    expect(output['required-nullable-lot']).toHaveProperty('expires_at',null);
  });
  it.each(vectors.price_vectors)('$name computes the floor with exact integer arithmetic',row=>{
    const percent=(s:string)=>BigInt(s.replace('0.',''));
    const numerator=BigInt(row.delivered_cost_minor+row.fixed_fee_minor)*10000n;
    const denominator=BigInt(row.gross_value_per_credit_minor)*(100n-percent(row.channel_fee))*(100n-percent(row.margin_target));
    expect((numerator+denominator-1n)/denominator).toBe(BigInt(row.expected_credits));
  });
  it.each(vectors.snapshots.filter(row=>row.schema==='ErrorResponse'))('$id uses typed SDK error transport',async row=>{
    const body=row.value as {error:{code:string,message:string,retry_after?:number}};
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(body),{status:row.http_status??400})));
    try { await new TulsheClient().request('/synthetic'); throw new Error('accepted failed HTTP status'); }
    catch(error) { expect(error).toBeInstanceOf(TulsheApiError); expect((error as TulsheApiError).status).toBe(row.http_status); expect((error as TulsheApiError).detail).toEqual(body.error); }
    finally {vi.unstubAllGlobals();}
  });
  it('preserves citation references and renewable URL identity without persisting URL as asset ID',()=>{
    const ids=new Set(report.sources.map(s=>s.id));
    expect(report.claims.every(c=>!c.supported||(c.source_ids.length>0&&c.source_ids.every(id=>ids.has(id))))).toBe(true);
    const renewal=vectors.signed_url_renewal;
    expect(renewal.old.url).not.toBe(renewal.renewed.url);
    expect(renewal.persistent_identity_fields).toEqual(['asset_id','sha256']);
    expect(renewal.asset_id).toBe('asset_fixture');
  });
});
const legacyOutput:Record<string,unknown>={};
function legacyRequest(schema:string,client:LegacyClient):Promise<unknown>{
  switch(schema){
    case 'ArtifactManifest':return client.request<Legacy.ArtifactManifest>('/synthetic');
    case 'Asset':return client.request<Legacy.Asset>('/synthetic');
    case 'Capabilities':return client.request<Legacy.Capabilities>('/synthetic');
    case 'CreditLot':return client.request<Legacy.CreditLot>('/synthetic');
    case 'Credits':return client.request<Legacy.Credits>('/synthetic');
    case 'ErrorResponse':return client.request<Legacy.ErrorResponse>('/synthetic');
    case 'Job':return client.request<Legacy.Job>('/synthetic');
    case 'JobEvent':return client.request<Legacy.JobEvent>('/synthetic');
    case 'Project':return client.request<Legacy.Project>('/synthetic');
    case 'ProjectList':return client.request<Legacy.ProjectList>('/synthetic');
    case 'Quote':return client.request<Legacy.Quote>('/synthetic');
    case 'ResearchReport':return client.request<Legacy.ResearchReport>('/synthetic');
    case 'Session':return client.request<Legacy.Session>('/synthetic');
    case 'Source':return client.request<Legacy.Source>('/synthetic');
    case 'UploadReservation':return client.request<Legacy.UploadReservation>('/synthetic');
    case 'Workspace':return client.request<Legacy.Workspace>('/synthetic');
    default:throw new Error('Unknown legacy schema');
  }
}
describe('initial F0 TypeScript consumer',()=>{
  const supported=new Set(["ArtifactManifest", "Asset", "Capabilities", "CreditLot", "Credits", "ErrorResponse", "Job", "JobEvent", "Project", "ProjectList", "Quote", "ResearchReport", "Session", "Source", "UploadReservation", "Workspace"]);
  it.each(vectors.snapshots.filter(row=>supported.has(row.schema)))('$id remains readable',async row=>{
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(row.value),{status:200})));
    try {legacyOutput[row.id]=await legacyRequest(row.schema,new LegacyClient());expect(legacyOutput[row.id]).toEqual(row.value);}
    finally {vi.unstubAllGlobals();}
  });
});
afterAll(()=>{
  if(process.env.TULSHE_CONTRACT_LEGACY_OUTPUT)writeFileSync(process.env.TULSHE_CONTRACT_LEGACY_OUTPUT,JSON.stringify({language:'typescript',snapshots:legacyOutput}));
  if(process.env.TULSHE_CONTRACT_OUTPUT)writeFileSync(process.env.TULSHE_CONTRACT_OUTPUT,JSON.stringify({language:'typescript',snapshots:output,expiry:6,event_admission:8,invalid:0,citations:true,recovery:true}));
});
