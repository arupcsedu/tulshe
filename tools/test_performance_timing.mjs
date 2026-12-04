import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';
import {createSnapshotGate,createDispatchJournal,observeExchange} from './performance_timing.mjs';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const source=fs.readFileSync(path.join(root,'tools/performance_web.mjs'),'utf8');

test('full snapshots coalesce while any measured batch is active',()=>{
  let writes=0;const gate=createSnapshotGate(()=>writes++);
  gate.request();assert.equal(writes,1);gate.begin();
  for(let i=0;i<1000;i++)gate.request();
  assert.equal(writes,1);gate.end();assert.equal(writes,2);
  assert.throws(()=>gate.end(),/SNAPSHOT_BATCH_NOT_ACTIVE/);
});

test('failed snapshot does not silently discard pending evidence',()=>{
  let fail=true,writes=0;const gate=createSnapshotGate(()=>{writes++;if(fail)throw Error('disk');});
  gate.begin();gate.request();assert.throws(()=>gate.end(),/disk/);
  fail=false;gate.request();assert.equal(writes,2);
});

test('quote response return and text receipt have distinct host boundaries',async()=>{
  let ticks=10,fetches=0;const clock=()=>++ticks,timing={};
  const result=await observeExchange(timing,async()=>{fetches++;return {text:async()=>'{"id":"observed"}'};},clock);
  assert.equal(fetches,1);assert.equal(result.text,'{"id":"observed"}');
  assert.deepEqual(timing,{request_started_at:11,response_returned_at:12,response_text_received_at:13});
});

test('ambiguous exchange retains failure and cannot reuse its dispatch clock',async()=>{
  let fetches=0,ticks=0;const timing={},clock=()=>++ticks;
  await assert.rejects(observeExchange(timing,async()=>{fetches++;throw Error('lost ACK');},clock),/lost ACK/);
  assert.equal(fetches,1);assert.equal(timing.response_returned_at,undefined);assert.equal(timing.exchange_failed_at,2);
  await assert.rejects(observeExchange(timing,async()=>{fetches++;},clock),/DISPATCH_CLOCK_REUSED/);
  assert.equal(fetches,1);
});

test('text-read failure preserves observed response without fabricating ACK classification',async()=>{
  let ticks=0;const timing={};
  await assert.rejects(observeExchange(timing,async()=>({text:async()=>{throw Error('truncated');}}),()=>++ticks),/truncated/);
  assert.equal(timing.response_returned_at,2);assert.equal(timing.response_text_received_at,undefined);
  assert.equal(timing.classified_at,undefined);assert.equal(timing.exchange_failed_at,3);
});

test('compact private journal persists one-shot intents and measured fsync intervals',()=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'tulshe-timing-'));let journal;
  try{
    let ticks=0;const filename=path.join(dir,'journal.ndjson');journal=createDispatchJournal(filename,()=>++ticks);
    const before=journal.append({case_id:'original-case',phase:'job',event:'before_send',request_sha256:'a'.repeat(64)});
    const ack=journal.append({case_id:'original-case',phase:'job',event:'classified_response',request_sha256:'a'.repeat(64),classification:'unknown'});
    assert.deepEqual(before,{sequence:1,started_at:1,durable_at:2,seconds:1});assert.equal(ack.sequence,2);
    const receipt=journal.close();assert.equal(receipt.records,2);assert.match(receipt.sha256,/^[a-f0-9]{64}$/);
    assert.equal(fs.statSync(filename).mode&0o777,0o600);
    const rows=fs.readFileSync(filename,'utf8').trim().split('\n').map(JSON.parse);
    assert.deepEqual(rows.map(x=>x.event),['before_send','classified_response']);
    assert.equal(rows[1].classification,'unknown');assert.equal(rows.some(x=>Object.hasOwn(x,'prompt')),false);
    assert.throws(()=>createDispatchJournal(filename),/EEXIST/);
  }finally{journal?.close();fs.rmSync(dir,{recursive:true});}
});

test('journal rejects payload leakage and the campaign event bound',()=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'tulshe-journal-'));let journal;
  try{
    journal=createDispatchJournal(path.join(dir,'journal'));
    assert.throws(()=>journal.append({case_id:'x',phase:'quote',event:'before_send',request_sha256:'a'.repeat(64),prompt:'private'}),/DISPATCH_JOURNAL_FIELDS/);
    for(let i=0;i<160;i++)journal.append({case_id:'x',phase:'quote',event:'before_send',request_sha256:'a'.repeat(64)});
    assert.throws(()=>journal.append({case_id:'x',phase:'quote',event:'before_send',request_sha256:'a'.repeat(64)}),/DISPATCH_JOURNAL_BOUND/);
  }finally{journal?.close();fs.rmSync(dir,{recursive:true});}
});

test('durable intents precede all batch intervals and snapshots/screenshots follow all settlements',()=>{
  const batch=source.slice(source.indexOf('const ready=prepared.filter'),source.indexOf('if(raw.unexpected_origins.length||raw.blocked_mutations.length)halt=true;'));
  assert.ok(batch.indexOf('prepareIntent(d,state)')<batch.indexOf('snapshots.begin()'));
  assert.ok(batch.indexOf('snapshots.begin()')<batch.indexOf('Promise.allSettled'));
  assert.ok(batch.indexOf('Promise.allSettled')<batch.indexOf('snapshots.end()'));
  assert.ok(batch.indexOf('snapshots.end()')<batch.indexOf('state.page.screenshot'));
  const run=source.slice(source.indexOf('async function run('),source.indexOf("const require=createRequire"));
  assert.equal(run.includes('writeNew('),false);assert.equal(run.includes('state.page.screenshot('),false);
  assert.ok(run.includes("need(state.intentPrepared,'DURABLE_INTENT_REQUIRED')"));
});

test('both one-shot POSTs journal before send and classify before response journaling',()=>{
  for(const phase of ['quote','job']){
    const begin=source.indexOf(phase==='quote'?"if(url.pathname==='/v1/quotes')":"if(url.pathname==='/v1/jobs')");
    const end=source.indexOf('timing.browser_fulfilled_at=now();return;',begin),handler=source.slice(begin,end);
    assert.ok(handler.indexOf('before_send_journal=journal.append')<handler.indexOf('await observeExchange'));
    assert.ok(handler.indexOf('classified_at=now()')<handler.indexOf('response_journal=journal.append'));
    assert.ok(handler.includes('maxRedirects:0,maxRetries:0'));
  }
  assert.ok(source.includes('item.job_posts===0&&item.quote_posts===1'));
  assert.ok(source.includes('count<=40'));assert.ok(source.includes('TRACKED_SOURCE_DIRTY'));
});

test('input case schema stays compatible and HTTP phases live only in raw records',()=>{
  const shape=source.slice(source.indexOf('function emptyCase('),source.indexOf('function canonical('));
  assert.ok(shape.includes('offered_at:null,submitted_at:null,first_output_at:null'));
  assert.equal(shape.includes('timing:'),false);assert.ok(source.includes('r.timing={schema_version:'));
  assert.ok(source.includes('not server timing or TTFB'));
});

test('missing explicit native flag exits before Git/browser/network/output creation',()=>{
  const env={...process.env};delete env.TULSHE_NATIVE_WEB_LOAD;
  const result=spawnSync(process.execPath,[path.join(root,'tools/performance_web.mjs'),'--plan','unused','--output','unused',
    '--web','http://127.0.0.1:18555','--expected-head','a'.repeat(40)],{env,encoding:'utf8',timeout:10000});
  assert.notEqual(result.status,0);assert.match(result.stderr,/EXPLICIT_NATIVE_WEB_LOAD_REQUIRED/);
});
