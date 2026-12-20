import {expect,it} from 'vitest';
import {bootstrapActive,canChooseNextBootstrap,restoreBootstrap,validateBootstrapCatalog,validateBootstrapStatus} from '../src/modelLab/engineeringBootstrap';
import {engineeringCatalog,engineeringOriginal as original,engineeringStatus} from './engineeringBootstrapFixture';
it('accepts only an opaque original receipt for the same account and campaign',()=>{
 const raw=JSON.stringify(original);expect(restoreBootstrap(raw,original.userID,original.workspaceID,original.campaignID)).toEqual(original);
 for(const change of [{userID:'other'},{campaignID:'other'},{requestID:'../secret'},{headEpoch:0},{path:'/private'},{prompt:'private'}])expect(restoreBootstrap(JSON.stringify({...original,...change}),original.userID,original.workspaceID,original.campaignID)).toBeNull();
});
it('refuses invalid grant limits and catalog authority claims',()=>{
 expect(validateBootstrapCatalog(engineeringCatalog(false)).execution_enabled).toBe(false);
 const v=engineeringCatalog();v.paths.comparison.profiles[0].limits.max_wall_seconds=604801;expect(()=>validateBootstrapCatalog(v)).toThrow();
 expect(()=>validateBootstrapCatalog({...engineeringCatalog(),quality_qualified:true} as never)).toThrow();
});
it('binds status to the exact original and never offers to restart unknown or terminal work',()=>{
 const v=engineeringStatus();expect(validateBootstrapStatus(v,original)).toBe(v);expect(bootstrapActive(v)).toBe(true);
 for(const change of [{request_id:'other'},{head_epoch:2},{schema_version:'other'},{quality_qualified:true},{config_sha256:'changed'}])expect(()=>validateBootstrapStatus({...v,...change} as never,original)).toThrow();
 for(const status of ['completed','incomplete','uncertain','cancelled','unknown','failed'])expect(bootstrapActive({...v,status})).toBe(false);
 for(const status of ['completed','cancelled','input_blocked'])expect(canChooseNextBootstrap({...v,status})).toBe(true);
 for(const status of ['running','queued','unknown','uncertain','incomplete','failed'])expect(canChooseNextBootstrap({...v,status})).toBe(false);
});
it('keeps qualification cohort generation distinct from a qualified metric',()=>{
 const o={...original,kind:'qualification' as const},v={...engineeringStatus(o),schema_version:'ltx-qualification-native-enrollment-v1-status',qualified_metric_issued:false};
 expect(validateBootstrapStatus(v,o).status).toBe('queued');
 expect(()=>validateBootstrapStatus({...v,qualified_metric_issued:true},o)).toThrow();
 expect(()=>validateBootstrapStatus({...v,qualified_metric_issued:undefined},o)).toThrow();
});
