import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {createDispatchJournal,syncParent} from './performance_timing.mjs';

test('journal creation syncs its file and directory before any dispatch',()=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'tulshe-dispatch-dir-'));
  const original=fs.fsyncSync, observed=[];let journal;
  try{
    fs.fsyncSync=fd=>{observed.push(fs.fstatSync(fd).isDirectory()?'directory':'file');return original(fd);};
    journal=createDispatchJournal(path.join(dir,'dispatch.ndjson'));
    assert.deepEqual(observed,['file','directory']);
    assert.equal(journal.close().records,0);
  }finally{fs.fsyncSync=original;if(journal)journal.close();fs.rmSync(dir,{recursive:true});}
});

test('parent durability rejects a substituted symlink directory',()=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'tulshe-dispatch-link-'));
  try{
    fs.mkdirSync(path.join(dir,'real'));fs.symlinkSync(path.join(dir,'real'),path.join(dir,'alias'));
    assert.throws(()=>syncParent(path.join(dir,'alias','intent.json')));
  }finally{fs.rmSync(dir,{recursive:true});}
});
