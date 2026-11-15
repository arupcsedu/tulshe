import type {JobDraft,Capability} from '../../../sdk/typescript';
import type {CreationType} from './composer';

export interface DraftOrigin {
 parent_job_id:string;
 project_id:string;
 capability_id:string;
 model_id:string;
 confirm_model:boolean;
}
const id=(value:unknown):value is string=>typeof value==='string'&&value.length>0&&value.length<=160&&!/[\u0000-\u001f\u007f]/.test(value);
export function readDraftOrigin(value:unknown,projectID:string,group:CreationType):DraftOrigin|null {
 if(!value||typeof value!=='object'||!['text','research'].includes(group))return null;
 const entry=value as Record<string,unknown>;
 if(!['parent_job_id','project_id','capability_id','model_id'].every(key=>id(entry[key]))||entry.project_id!==projectID||typeof entry.confirm_model!=='boolean')return null;
 return {parent_job_id:entry.parent_job_id as string,project_id:entry.project_id as string,capability_id:entry.capability_id as string,model_id:entry.model_id as string,confirm_model:entry.confirm_model};
}
export function originFromDraft(value:JobDraft):DraftOrigin {
 const origin=readDraftOrigin({...value,confirm_model:true},value.project_id,value.mode_group);
 if(!origin||value.selection!=='explicit'||!['text','research_brief','deep_research'].includes(value.mode)||!value.input||typeof value.input.prompt!=='string'||!Array.isArray(value.input.asset_ids??[])||!(value.input.asset_ids??[]).every(id)||!value.parameters||typeof value.parameters!=='object'||Array.isArray(value.parameters)||value.mode_group!==(value.mode==='text'?'text':'research'))throw new Error('The source draft could not be validated. Return to its creation and try again.');
 return origin;
}
export function draftOriginError(origin:DraftOrigin|null,projectID:string,group:CreationType,selected?:Capability):string|null {
 if(!origin)return null;
 if(!['text','research'].includes(group)||origin.project_id!==projectID)return 'Keep this draft in its source project, or detach the source before creating.';
 if(origin.confirm_model&&(!selected||selected.id!==origin.capability_id||selected.model_id!==origin.model_id))return 'The source model is unavailable or changed. Choose a current model explicitly before creating.';
 return null;
}
