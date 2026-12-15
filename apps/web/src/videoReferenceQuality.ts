import type {Asset,Capability} from './types';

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
export function ltxReferenceQuality(capability:Capability|null|undefined,asset:Asset|null|undefined):LTXReferenceQuality|null {
 if(capability?.id!=='video-ltx25'||capability.route!=='native-story-video'||capability.mode!=='video'
  ||!asset||!['image/png','image/jpeg'].includes(asset.mime_type))return null;
 const width=asset.technical?.width??asset.manifest?.width,height=asset.technical?.height??asset.manifest?.height;
 const target=outputDimensions(capability);
 if(!dimension(width)||!dimension(height)||!target)return null;
 const sourceRatio=width/height,targetRatio=target.width/target.height;
 const cropWidth=sourceRatio>targetRatio?height*targetRatio:width;
 const cropHeight=sourceRatio>targetRatio?height:width/targetRatio;
 const retainedFraction=Math.min(1,cropWidth*cropHeight/(width*height));
 // Uploaded JPEG dimensions omit EXIF. Native LTX rotates some EXIF values
 // before cropping; a browser can also mirror orientations the native loader
 // does not mirror. Do not present raw-metadata geometry as an exact preview.
 const orientationUnverified=asset.mime_type==='image/jpeg';
 return {width,height,targetWidth:target.width,targetHeight:target.height,retainedFraction,orientationUnverified,
  crop:{x:(width-cropWidth)/2,y:(height-cropHeight)/2,width:cropWidth,height:cropHeight},
  needsReviewFor:duration=>Number.isSafeInteger(duration)&&duration>5&&(orientationUnverified||retainedFraction<.8)};
}
