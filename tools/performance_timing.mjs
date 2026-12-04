// Host callback measurements; no network, browser or model dispatch on import.
import fs from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';

const check=(value,code)=>{if(!value){const error=new Error(code);error.name=code;throw error;}};
export const hostNow=()=>Number(process.hrtime.bigint())/1e9;

export function syncParent(filename){
  const fd=fs.openSync(path.dirname(filename),fs.constants.O_RDONLY|fs.constants.O_DIRECTORY|fs.constants.O_NOFOLLOW);
  try{fs.fsyncSync(fd);}finally{fs.closeSync(fd);}
}

export function createSnapshotGate(write){
  let active=false,dirty=false;
  const flush=()=>{if(dirty&&!active){write();dirty=false;}};
  return {
    request(){dirty=true;flush();},
    begin(){check(!active,'SNAPSHOT_BATCH_ALREADY_ACTIVE');active=true;},
    end(){check(active,'SNAPSHOT_BATCH_NOT_ACTIVE');active=false;flush();},
    get active(){return active;},
  };
}

export async function observeExchange(timing,fetchResponse,clock=hostNow){
  check(timing&&typeof timing==='object'&&timing.request_started_at===undefined,'DISPATCH_CLOCK_REUSED');
  timing.request_started_at=clock();
  try{
    const response=await fetchResponse();timing.response_returned_at=clock();
    const text=await response.text();timing.response_text_received_at=clock();
    return {response,text};
  }catch(error){timing.exchange_failed_at=clock();throw error;}
}

export function createDispatchJournal(filename,clock=hostNow){
  const fd=fs.openSync(filename,fs.constants.O_WRONLY|fs.constants.O_APPEND|fs.constants.O_CREAT|fs.constants.O_EXCL|fs.constants.O_NOFOLLOW,0o600);
  try{fs.fsyncSync(fd);syncParent(filename);}catch(error){fs.closeSync(fd);throw error;}
  let records=0,closed=false,final=null;
  return {
    append(value){
      check(!closed&&records<160,'DISPATCH_JOURNAL_BOUND');
      const keys=['case_id','phase','event','request_sha256','classification','identity_sha256'];
      check(value&&Object.keys(value).every(key=>keys.includes(key))&&
        /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$/.test(value.case_id??'')&&['quote','job'].includes(value.phase)&&
        ['before_send','classified_response'].includes(value.event)&&/^[a-f0-9]{64}$/.test(value.request_sha256??'')&&
        (value.classification===undefined||['accepted','rejected','unknown'].includes(value.classification))&&
        (value.identity_sha256===undefined||value.identity_sha256===null||/^[a-f0-9]{64}$/.test(value.identity_sha256)),
        'DISPATCH_JOURNAL_FIELDS');
      const started=clock(),line=Buffer.from(JSON.stringify({sequence:records+1,observed_at:started,...value})+'\n');
      check(line.length<=1024,'DISPATCH_JOURNAL_RECORD_BOUND');
      let offset=0;while(offset<line.length){const n=fs.writeSync(fd,line,offset,line.length-offset);check(n>0,'DISPATCH_JOURNAL_WRITE');offset+=n;}
      fs.fsyncSync(fd);records++;const finished=clock();
      return {sequence:records,started_at:started,durable_at:finished,seconds:finished-started};
    },
    close(){
      if(!closed){fs.closeSync(fd);closed=true;const bytes=fs.readFileSync(filename);
        final={filename:path.basename(filename),records,bytes:bytes.length,sha256:createHash('sha256').update(bytes).digest('hex')};}
      return final;
    },
  };
}
