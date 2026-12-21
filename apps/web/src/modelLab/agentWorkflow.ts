import {sha256UTF8} from '../registeredJSON';
import {privatePreviewScope} from './privateVideoPreview';
import type {LabExperiment,LabSchema} from './types';

const SHA=/^[a-f0-9]{64}$/;
const kinds:Record<string,string>={data_developer:'developer',training_developer:'developer',evaluation_developer:'developer',data_verifier:'verifier',training_verifier:'verifier',evaluation_verifier:'verifier',master:'master'};
const fields=['id','kind','label','responsibility','skill_file','skill_sha256'].sort().join(',');
const record=(value:unknown):Record<string,unknown>|null=>value!==null&&typeof value==='object'&&!Array.isArray(value)?value as Record<string,unknown>:null;
const text=(value:unknown,max:number):value is string=>typeof value==='string'&&value.trim().length>0&&value.length<=max&&!value.includes('\0')&&Array.from(value).every(char=>{const n=char.codePointAt(0)!;return n<0xd800||n>0xdfff;});

/** Display the original preview manifest without changing its recorded task IDs. */
export function agentWorkflowRoles(experiment:LabExperiment,schema:LabSchema):LabSchema['roles']{
 const fallback=schema.roles,agents=record(experiment.config.agents),pair=record(experiment.config.production);
 if(!privatePreviewScope(experiment)||!agents||!pair||agents.scope!=='private-preview-v1'||pair.agent_scope!==agents.scope
  ||Object.keys(agents).sort().join(',')!=='digest,manifest,scope'||typeof agents.digest!=='string'||!SHA.test(agents.digest)
  ||pair.agent_manifest_digest!==agents.digest||typeof experiment.config_sha256!=='string'||!SHA.test(experiment.config_sha256)
  ||!Array.isArray(agents.manifest)||agents.manifest.length!==7)return fallback;
 const roles:LabSchema['roles']=[],canonical:Record<string,string>[]=[];const ids=new Set<string>();
 for(const value of agents.manifest){
  const role=record(value);
  if(!role||Object.keys(role).sort().join(',')!==fields||typeof role.id!=='string'||!Object.hasOwn(kinds,role.id)||ids.has(role.id)
   ||role.kind!==kinds[role.id]||!text(role.label,160)||!text(role.responsibility,2000)
   ||role.skill_file!==`agents/model_lab_private_preview_v1/${role.id}/SKILL.md`||typeof role.skill_sha256!=='string'||!SHA.test(role.skill_sha256))return fallback;
  ids.add(role.id);
  const accepted={id:role.id,kind:role.kind as string,label:role.label,responsibility:role.responsibility,skill_file:role.skill_file as string,skill_sha256:role.skill_sha256};
  roles.push(accepted);canonical.push(Object.fromEntries(Object.keys(accepted).sort().map(key=>[key,accepted[key as keyof typeof accepted]])));
 }
 // The manifest contains only bounded strings, matching the server's sorted
 // UTF-8 JSON serialization without numeric canonicalization or Node imports.
 return ids.size===7&&sha256UTF8(JSON.stringify(canonical))===agents.digest?roles:fallback;
}
