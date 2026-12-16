import type {Capability} from './types';

export type VideoResolution='480p'|'720p'|'1080p';
export type VideoAspectRatio='16:9'|'9:16';
export interface VideoOutputFormat {
 resolution:VideoResolution;
 aspect_ratio:VideoAspectRatio;
 width:number;
 height:number;
 native_width:number;
 native_height:number;
 crop_x:number;
 crop_y:number;
}
const dimensions:Record<VideoResolution,readonly[number,number]>={'480p':[854,480],'720p':[1280,720],'1080p':[1920,1080]};
const integer=(value:unknown,min=1,max=4096):value is number=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=min&&value<=max;
export const hasVideoFormats=(capability:Capability|undefined|null):boolean=>capability?.mode==='video'&&capability.limits?.output_formats!==undefined;

const formatKeys=['resolution','aspect_ratio','width','height','native_width','native_height','crop_x','crop_y'];
export function parseVideoOutputFormat(value:unknown):VideoOutputFormat|null{
 if(!value||typeof value!=='object'||Array.isArray(value))return null;
 const row=value as Record<string,unknown>,resolution=row.resolution,aspect=row.aspect_ratio;
 if(Object.keys(row).length!==formatKeys.length||formatKeys.some(key=>!Object.hasOwn(row,key))
  ||typeof resolution!=='string'||!Object.hasOwn(dimensions,resolution)||typeof aspect!=='string'||!['16:9','9:16'].includes(aspect))return null;
 const [long,short]=dimensions[resolution as VideoResolution],width=aspect==='16:9'?long:short,height=aspect==='16:9'?short:long;
 if(row.width!==width||row.height!==height||!integer(row.native_width)||!integer(row.native_height)
  ||row.native_width%64||row.native_height%64||!integer(row.crop_x,0)||!integer(row.crop_y,0)
  ||row.crop_x%2||row.crop_y%2||row.crop_x+width>row.native_width||row.crop_y+height>row.native_height)return null;
 return {resolution:resolution as VideoResolution,aspect_ratio:aspect as VideoAspectRatio,width,height,
  native_width:row.native_width,native_height:row.native_height,crop_x:row.crop_x,crop_y:row.crop_y};
}
/** Only the server's published, bounded resolution/aspect pairs can be selected. */
export function videoFormats(capability:Capability|undefined|null):VideoOutputFormat[]{
 if(!hasVideoFormats(capability))return [];
 const raw=capability!.limits!.output_formats;
 if(!Array.isArray(raw)||raw.length<1||raw.length>6)return [];
 const result:VideoOutputFormat[]=[],seen=new Set<string>();
 for(const value of raw){
  const row=parseVideoOutputFormat(value);if(!row)return [];
  const key=`${row.resolution}:${row.aspect_ratio}`;if(seen.has(key))return [];seen.add(key);result.push(row);
 }
 return result;
}
function initial(capability:Capability,key:'resolution'|'aspect_ratio',fallback:string):unknown {
 const spec=capability.parameters?.[key];
 if(!spec||typeof spec!=='object')return fallback;
 const value=spec as Record<string,unknown>;
 return value.default??(Array.isArray(value.enum)?value.enum[0]:fallback);
}
export function selectedVideoFormat(capability:Capability|undefined|null,parameters:Record<string,unknown>={}):VideoOutputFormat|null{
 const rows=videoFormats(capability);if(!rows.length||!capability)return null;
 const resolution=parameters.resolution??initial(capability,'resolution',rows[0].resolution);
 const aspect=parameters.aspect_ratio??initial(capability,'aspect_ratio',rows[0].aspect_ratio);
 return rows.find(row=>row.resolution===resolution&&row.aspect_ratio===aspect)??null;
}
export function videoFormatError(capability:Capability|undefined,parameters:Record<string,unknown>):string|null{
 if(!hasVideoFormats(capability))return null;
 if(!videoFormats(capability).length)return 'The selected model’s video formats are unavailable. Refresh models before creating.';
 const format=selectedVideoFormat(capability,parameters);
 if(!format)return 'Choose an available video resolution and aspect ratio.';
 if(parameters.width!==undefined&&parameters.width!==format.width||parameters.height!==undefined&&parameters.height!==format.height)
  return 'The video dimensions do not match the selected resolution and aspect ratio. Select the format again.';
 return null;
}
export function videoFormatParameters(capability:Capability|undefined,parameters:Record<string,unknown>):Record<string,unknown>{
 const format=selectedVideoFormat(capability,parameters);if(!format)return parameters;
 return {...parameters,resolution:parameters.resolution??format.resolution,aspect_ratio:parameters.aspect_ratio??format.aspect_ratio,
  width:parameters.width??format.width,height:parameters.height??format.height};
}
export const videoFormatLabel=(format:VideoOutputFormat):string=>`${format.resolution} · ${format.aspect_ratio} · ${format.width} × ${format.height}`;
