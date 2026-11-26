import {describe,it,expect} from 'vitest';
import type {Capability} from '../src/types';
import {promptMaxLength,promptEnvelopeError} from '../src/promptEnvelope';
const long={id:'text-qwen38-27b-64k-bf16',route:'native-sglang-text-64k-bf16',environment_profile:'gpu-staging-64k-bf16',limits:{max_prompt_utf16_units:262144,max_prompt_utf8_bytes:262144}}as Capability;
describe('explicit long-context transport envelope',()=>{
 it('preserves every legacy or malformed capability limit',()=>{
  for(const cap of [undefined,{...long,id:'auto'},{...long,route:'native-sglang-text'},{...long,limits:{}}])expect(promptMaxLength(cap)).toBe(32000);
  expect(promptMaxLength(long)).toBe(262144);
 });
 it('admits an ordinary long ASCII textarea value only on the explicit64K model',()=>{
  const prompt='a '.repeat(63400);
  expect(promptEnvelopeError(long,prompt)).toBeNull();expect(promptEnvelopeError(undefined,prompt)).toBeTruthy();
 });
 it('counts browser UTF16 separately from server Unicode codepoints',()=>{
  expect(Array.from('🙂'.repeat(32000))).toHaveLength(32000);expect('🙂'.repeat(32000)).toHaveLength(64000);
  expect(promptEnvelopeError(undefined,'🙂'.repeat(16000))).toBeNull();expect(promptEnvelopeError(undefined,'🙂'.repeat(16001))).toBeTruthy();
  expect(promptEnvelopeError(long,'🙂'.repeat(65536))).toBeNull();expect(promptEnvelopeError(long,'🙂'.repeat(65537))).toBeTruthy();
 });
 it('does not silently replace malformed Unicode',()=>expect(promptEnvelopeError(long,'\ud800')).toBeTruthy());
});
