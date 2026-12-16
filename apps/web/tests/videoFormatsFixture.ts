import type {Capability} from '../src/types';
import type {VideoOutputFormat} from '../src/videoFormats';
import {readFileSync} from 'node:fs';

const feed=JSON.parse(readFileSync(new URL('../../../contracts/fixtures/capabilities.json',import.meta.url),'utf8'));

export const videoFormatFixture:VideoOutputFormat[]=[
 {resolution:'480p',aspect_ratio:'16:9',width:854,height:480,native_width:896,native_height:512,crop_x:20,crop_y:16},
 {resolution:'480p',aspect_ratio:'9:16',width:480,height:854,native_width:512,native_height:896,crop_x:16,crop_y:20},
 {resolution:'720p',aspect_ratio:'16:9',width:1280,height:720,native_width:1280,native_height:768,crop_x:0,crop_y:24},
 {resolution:'720p',aspect_ratio:'9:16',width:720,height:1280,native_width:768,native_height:1280,crop_x:24,crop_y:0},
 {resolution:'1080p',aspect_ratio:'16:9',width:1920,height:1080,native_width:1920,native_height:1088,crop_x:0,crop_y:4},
 {resolution:'1080p',aspect_ratio:'9:16',width:1080,height:1920,native_width:1088,native_height:1920,crop_x:4,crop_y:0},
];
export const formatParameters={
 resolution:{type:'string',enum:['480p','720p','1080p'],default:'480p',title:'Video resolution'},
 aspect_ratio:{type:'string',enum:['16:9','9:16'],default:'16:9',title:'Video aspect ratio'},
 width:{type:'integer',enum:[480,720,854,1080,1280,1920],default:854},
 height:{type:'integer',enum:[480,720,854,1080,1280,1920],default:480},
};
export const videoFormatCapability={...feed.capabilities[0],id:'video-ltx25',mode:'video',route:'native-story-video',
 inputs:['text','reference_image','master_audio'],outputs:['video','audio'],environment_profile:'gpu-staging',
 parameters:{...formatParameters,duration_seconds:{type:'integer',minimum:1,maximum:30,default:5}},
 limits:{width:854,height:480,output_formats:videoFormatFixture}}as Capability;
