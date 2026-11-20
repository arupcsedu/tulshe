import {describe,it,expect} from 'vitest';
import {APIError,definiteAdmissionRejection} from '../src/api';

describe('authoritative admission rejection and uncertain delivery',()=>{
 it('clears known pre-admission unavailability while preserving the editable draft',()=>{
  for(const code of ['route_unavailable','capacity_unavailable','tokenizer_unavailable','release_retired','route_suspended'])
   expect(definiteAdmissionRejection(new APIError(503,code,'Unavailable before admission'))).toBe(true);
  for(const code of ['release_retired','route_suspended','private_namespace_denied'])
   expect(definiteAdmissionRejection(new APIError(403,code,'Rejected before admission'))).toBe(true);
  for(const status of [402,409,422,429])
   expect(definiteAdmissionRejection(new APIError(status,'typed_rejection','No accepted job'))).toBe(true);
 });
 it('keeps the original key for gateway, transport, authorization and unknown server failures',()=>{
  for(const status of [401,403,408,500,502,503,504])
   expect(definiteAdmissionRejection(new APIError(status,'request_failed','Outcome unknown'))).toBe(false);
  expect(definiteAdmissionRejection(new Error('Connection lost'))).toBe(false);
  expect(definiteAdmissionRejection({status:503,code:'route_unavailable'})).toBe(false);
 });
});
