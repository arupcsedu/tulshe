import type {Project} from '../types';

export type ProjectRoute = {kind:'list'}|{kind:'loading'}|{kind:'unavailable'}|{kind:'project';project:Project};

/** Resolve the visible article from its URL, never from the composer draft. */
export function resolveProjectRoute(hash:string,projects:Project[],workspaceID:string,loaded:boolean):ProjectRoute {
 const route=hash.split('/');
 if(route[1]!=='projects'||!route[2])return {kind:'list'};
 let id:string;
 try{id=decodeURIComponent(route[2]);}catch{return {kind:'unavailable'};}
 if(!loaded)return {kind:'loading'};
 const project=projects.find(value=>value.id===id&&value.workspace_id===workspaceID);
 return project?{kind:'project',project}:{kind:'unavailable'};
}

/** A known route may select a draft project, but cannot retarget recovery/work. */
export function composerProjectAfterLoad(projects:Project[],workspaceID:string,current:string,hash:string,
 preparedProjectID?:string,locked=false):string {
 if(preparedProjectID)return preparedProjectID;
 if(locked)return current;
 const route=resolveProjectRoute(hash,projects,workspaceID,true);
 if(route.kind==='project')return route.project.id;
 const authorized=projects.filter(value=>value.workspace_id===workspaceID);
 return authorized.some(value=>value.id===current)?current:authorized.find(value=>!value.is_archived)?.id??'';
}
