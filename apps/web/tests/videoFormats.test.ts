import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,it,expect} from 'vitest';
import type {Asset,Capability} from '../src/types';
import {creationParameters,validateCreationParameters} from '../src/composer';
import VideoFormatControl from '../src/VideoFormatControl';
import VideoPlanningProposal from '../src/VideoPlanningProposal';
import {parseVideoPlan,videoPlanMatchesFormat} from '../src/videoPlanning';
import {hasVideoFormats,parseVideoOutputFormat,selectedVideoFormat,videoFormatError,videoFormats} from '../src/videoFormats';
import {ltxReferenceQuality} from '../src/videoReferenceQuality';
import {creativeVideoPlanFixture} from './videoPlanningFixture';
import {videoFormatCapability as capability,videoFormatFixture as formats} from './videoFormatsFixture';

const source={mime_type:'image/png',technical:{width:1536,height:2048}}as Asset;
describe('published video format selection',()=>{
 it.each(formats)('binds $resolution $aspect_ratio to its exact output pixels',format=>{
  const parameters=creationParameters(capability,{resolution:format.resolution,aspect_ratio:format.aspect_ratio,duration_seconds:5});
  expect(parameters).toMatchObject({resolution:format.resolution,aspect_ratio:format.aspect_ratio,width:format.width,height:format.height});
  expect(validateCreationParameters(capability,parameters)).toBeNull();
  expect(selectedVideoFormat(capability,parameters)).toEqual(format);
 });
 it('uses the published default without carrying static landscape width into portrait',()=>{
  expect(creationParameters(capability,{})).toMatchObject({resolution:'480p',aspect_ratio:'16:9',width:854,height:480});
  expect(creationParameters(capability,{resolution:'1080p',aspect_ratio:'9:16'})).toMatchObject({width:1080,height:1920});
 });
 it('rejects mismatched explicit pixels, arbitrary dimensions and unsupported pairs',()=>{
  const parameters=creationParameters(capability,{resolution:'720p',aspect_ratio:'9:16',width:1280,height:720});
  expect(parameters.width).toBe(1280);expect(validateCreationParameters(capability,parameters)).toMatch(/dimensions do not match/);
  for(const change of[{resolution:'8K'},{aspect_ratio:'1:1'},{resolution:true},{aspect_ratio:['16:9']},{width:720.1},{height:true}]){
   expect(videoFormatError(capability,{resolution:'720p',aspect_ratio:'9:16',...change})).not.toBeNull();
  }
 });
 it('rejects malformed or duplicate published rows without advertising those choices',()=>{
  for(const rows of[[],[formats[0],formats[0]],[{...formats[0],width:856}],[{...formats[0],native_width:9999}],
   [{...formats[0],crop_x:21}],[{...formats[0],aspect_ratio:['16:9']}],[{...formats[0],extra:'unreviewed'}]]){
   const cap={...capability,limits:{output_formats:rows}}as Capability;
   expect(videoFormats(cap)).toEqual([]);expect(videoFormatError(cap,{})).toMatch(/unavailable/);
  }
 });
 it('preserves legacy models and displays only published choices',()=>{
  const legacy={...capability,parameters:{width:{type:'integer',default:768},height:{type:'integer',default:512}},limits:{width:768,height:512}}as Capability;
  expect(hasVideoFormats(legacy)).toBe(false);expect(videoFormatError(legacy,{})).toBeNull();
  expect(creationParameters(legacy,{})).toEqual({width:768,height:512});
  expect(renderToStaticMarkup(createElement(VideoFormatControl,{capability:legacy,parameters:{},onChange:()=>{}}))).toBe('');
  const subset={...capability,limits:{output_formats:[formats[0],formats[4]]}}as Capability;
  const markup=renderToStaticMarkup(createElement(VideoFormatControl,{capability:subset,parameters:{},onChange:()=>{}}));
  expect(markup).toContain('480p');expect(markup).toContain('1080p');expect(markup).not.toContain('720p');
 });
 it('shows exact output dimensions and labels rounded 480p geometry',()=>{
  const html=renderToStaticMarkup(createElement(VideoFormatControl,{capability,parameters:{},onChange:()=>{}}));
  expect(html).toContain('Video resolution');expect(html).toContain('Video aspect ratio');expect(html).toContain('854');expect(html).toContain('Rounded');
 });
});

describe('selected video geometry and frozen proposal binding',()=>{
 it('accounts for the aligned native grid and actual final crop in a 480p reference preview',()=>{
  const quality=ltxReferenceQuality(capability,source,{resolution:'480p',aspect_ratio:'16:9'})!;
  expect(quality.targetWidth).toBe(854);expect(quality.targetHeight).toBe(480);
  expect(quality.crop.x).toBeCloseTo(20*12/7);expect(quality.crop.width).toBeCloseTo(1464);
  expect(quality.crop.y).toBeCloseTo((2048-512*12/7)/2+16*12/7);
  expect(quality.retainedFraction).toBeLessThan(.4);
 });
 it('updates reference framing when portrait output is selected and rejects invalid format metadata',()=>{
  const quality=ltxReferenceQuality(capability,source,{resolution:'1080p',aspect_ratio:'9:16'})!;
  expect(quality).toMatchObject({targetWidth:1080,targetHeight:1920,crop:{y:0,width:1152,height:2048}});expect(quality.crop.x).toBeCloseTo(192);
  expect(ltxReferenceQuality(capability,source,{resolution:'bad',aspect_ratio:'16:9'})).toBeNull();
 });
 it('validates and displays the complete approved format while preserving old plan fixtures',()=>{
  const original=creativeVideoPlanFixture();expect(parseVideoPlan(original)).toEqual(original);
  const plan={...original,output_format:{...formats[3]}};
  const parsed=parseVideoPlan(plan)!;expect(parsed.output_format).toEqual(formats[3]);
  const html=renderToStaticMarkup(createElement(VideoPlanningProposal,{plan:parsed,value:parsed.proposal!.compiled_prompt,onChange:()=>{},onApprove:()=>{},onEditOriginal:()=>{},maxLength:2000}));
  expect(html).toContain('Video format:');expect(html).toContain('720p');expect(html).toContain('9:16');expect(html).toContain('1280');
  expect(parseVideoPlan({...plan,output_format:{...formats[3],height:720}})).toBeNull();
  expect(parseVideoPlan({...plan,output_format:null})).toBeNull();
 });
 it('rejects missing, changed or stale format receipts before approval/generation',()=>{
  const plan={...creativeVideoPlanFixture(),output_format:formats[3]},parameters={resolution:'720p',aspect_ratio:'9:16',width:720,height:1280};
  expect(videoPlanMatchesFormat(plan,parameters,formats[3])).toBe(true);
  expect(videoPlanMatchesFormat({...plan,output_format:undefined},parameters)).toBe(false);
  expect(videoPlanMatchesFormat(plan,{...parameters,aspect_ratio:'16:9'})).toBe(false);
  expect(videoPlanMatchesFormat(plan,parameters,{...formats[3],crop_x:0})).toBe(false);
  expect(videoPlanMatchesFormat(creativeVideoPlanFixture(),{})).toBe(true);
 });
});
