import {DATASET_ORDER,type Curriculum} from '../src/modelLab/curriculum';

export function curriculumFixture():Curriculum{
 const labels=['Kubric-5D Tiny','Multiface subset','Selected DL3DV scenes','FineVideo subset'];
 return {schema_version:'ltx-model-lab-curriculum-v1',authorization:{can_setup:true,reason:null},policy:{devices:[0,4]},stages:DATASET_ORDER.map((id,index)=>({id,order:index+1,label:labels[index],status:'planned',locked:index>0,lock_reason:index>0?'The preceding dataset has not completed all techniques and its release decision.':null,campaign:null,prerequisites:[{id:'dataset_import',label:'Verified dataset import',status:'pending',reason:'The dataset has not been imported.'}],techniques:Array.from({length:10},(_,i)=>({id:`T${i}`,label:`Technique ${i}`,status:'pending'}))}))};
}
