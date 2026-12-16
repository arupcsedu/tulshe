import type {Asset,Capability} from './types';
import {hasVideoFormats,selectedVideoFormat} from './videoFormats';

export interface LTXReferenceQuality {
 width:number;
 height:number;
 targetWidth:number;
 targetHeight:number;
 retainedFraction:number;
 orientationUnverified:boolean;
 crop:{x:number;y:number;width:number;height:number};
 needsReviewFor:(duration:number)=>boolean;
}

const dimension=(value:unknown):value is number=>typeof value==='number'&&Number.isSafeInteger(value)&&value>0&&value<=32768;
function outputDimensions(capability:Capability):{width:number;height:number}|null {
 const limits=capability.limits??{};
 if(limits.width!==undefined||limits.height!==undefined){
  return dimension(limits.width)&&dimension(limits.height)?{width:limits.width,height:limits.height}:null;
 }
 const width=(capability.parameters?.width as {default?:unknown}|undefined)?.default;
 const height=(capability.parameters?.height as {default?:unknown}|undefined)?.default;
 if(width!==undefined||height!==undefined)return dimension(width)&&dimension(height)?{width,height}:null;
 return {width:768,height:512};
}

/** Geometry only: this never detects a face or judges identity/model quality. */
export function ltxReferenceQuality(capability:Capability|null|undefined,asset:Asset|null|undefined,parameters:Record<string,unknown>={}):LTXReferenceQuality|null {
 if(capability?.id!=='video-ltx25'||capability.route!=='native-story-video'||capability.mode!=='video'
  ||!asset||!['image/png','image/jpeg'].includes(asset.mime_type))return null;
 const width=asset.technical?.width??asset.manifest?.width,height=asset.technical?.height??asset.manifest?.height;
 const format=selectedVideoFormat(capability,parameters);
 if(hasVideoFormats(capability)&&!format)return null;
 const target=format?{width:format.width,height:format.height}:outputDimensions(capability);
 if(!dimension(width)||!dimension(height)||!target)return null;
 const nativeWidth=format?.native_width??target.width,nativeHeight=format?.native_height??target.height;
 const scale=Math.max(nativeWidth/width,nativeHeight/height);
 const cropWidth=target.width/scale,cropHeight=target.height/scale;
 const cropX=(width-nativeWidth/scale)/2+(format?.crop_x??0)/scale;
 const cropY=(height-nativeHeight/scale)/2+(format?.crop_y??0)/scale;
 const retainedFraction=Math.min(1,cropWidth*cropHeight/(width*height));
 // Uploaded JPEG dimensions omit EXIF. Native LTX rotates some EXIF values
 // before cropping; a browser can also mirror orientations the native loader
 // does not mirror. Do not present raw-metadata geometry as an exact preview.
 const orientationUnverified=asset.mime_type==='image/jpeg';
 return {width,height,targetWidth:target.width,targetHeight:target.height,retainedFraction,orientationUnverified,
  crop:{x:cropX,y:cropY,width:cropWidth,height:cropHeight},
  needsReviewFor:duration=>Number.isSafeInteger(duration)&&duration>5&&(orientationUnverified||retainedFraction<.8)};
}
