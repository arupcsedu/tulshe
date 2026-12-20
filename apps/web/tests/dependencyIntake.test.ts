import {expect,it} from 'vitest';
import fixture from './dependencyIntakeFixture.json';
import {validateDependencyIntake} from '../src/modelLab/dependencyIntake';
const validate=(v:unknown)=>validateDependencyIntake(v,'campaign_synthetic','workspace_alpha','physical_v1',1);
it('keeps canonical backend missing inputs unsigned and human identities unasserted',()=>{
 const v=validate(fixture);expect(v.admission_granted).toBe(false);expect(v.accounts_are_independent_people).toBe(false);
 expect(v.requirements.every(r=>r.state==='missing')).toBe(true);expect(v.unsigned_request.registration_payload).toBe(false);
});
it('rejects different campaign, account scope, method, grant claims and malformed counts',()=>{
 const changes=[{scope:{...fixture.scope,campaign_id:'other'}},{scope:{...fixture.scope,workspace_id:'other'}},{scope:{...fixture.scope,proposed_method_protocol:'perceived_camera_v1'}},{scope:{...fixture.scope,head_epoch:0}},{scope:{...fixture.scope,head_epoch:2},unsigned_request:{...fixture.unsigned_request,scope:{...fixture.scope,head_epoch:2}}},
  ...['admission_granted','providers_probed','dataset_media_read','resources_observed','accounts_are_independent_people'].map(key=>({[key]:true})),
  {source_reviews:{approve:Infinity,reject:0,needs_correction:0}},{eligible_other_accounts:-1},
  {unsigned_request:{...fixture.unsigned_request,approval_granted:true}},{unsigned_request:{...fixture.unsigned_request,scope:{...fixture.scope,head_epoch:2}}},
  {profiles:{issuer:{state:'qualified'}}},{requirements:[{...fixture.requirements[0],state:'approved'}]},
 ];
 for(const change of changes)expect(()=>validate({...fixture,...change})).toThrow();
});
