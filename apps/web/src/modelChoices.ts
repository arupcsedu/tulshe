import type {Capabilities,Capability} from '../../../sdk/typescript';
import {creationTask,creationType,type CreationType} from './composer';
import {canPrepare} from './modelPreparation';

export function nativeModelList(feed:Capabilities|null):boolean {
 return feed?.deployment_profile==='two-a100';
}
function developmentFixture(capability:Capability):boolean {
 return capability.environment_profile.startsWith('cpu-dev')||capability.route.includes('fixture')
  ||capability.route.startsWith('trained-');
}
export function modelChoices(feed:Capabilities|null,type:CreationType):Capability[] {
 const compatible=(feed?.capabilities??[]).filter(capability=>creationTask(capability.mode)!==undefined&&creationType(capability.mode)===type);
 if(!nativeModelList(feed))return compatible;
 // Eligibility here controls presentation only. An accepted quote keeps its
 // original identity/key even if a model later disappears from this list.
 return compatible.filter(capability=>!developmentFixture(capability)
  &&(capability.available===true&&capability.readiness!=='blocked'||canPrepare(capability)))
  .sort((left,right)=>Number(canPrepare(left))-Number(canPrepare(right)));
}
