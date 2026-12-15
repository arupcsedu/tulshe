import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {afterEach,describe,expect,it,vi} from 'vitest';
import type {Asset,Capability} from '../src/types';
import VideoReferenceQuality from '../src/VideoReferenceQuality';
import {ltxReferenceQuality} from '../src/videoReferenceQuality';
import {api} from '../src/api';

const capability={id:'video-ltx25',route:'native-story-video',mode:'video',limits:{width:768,height:512}}as Capability;
const reference={id:'asset_reference',workspace_id:'workspace_alpha',project_id:'project_a',sha256:'a'.repeat(64),
 state:'ready',filename:'reference.png',mime_type:'image/png',size_bytes:1000,technical:{width:1536,height:2048}}as Asset;
const geometry=(width:unknown,height:unknown)=>({...reference,technical:{width,height}}as Asset);
afterEach(()=>vi.restoreAllMocks());

describe('LTX first-frame reference geometry',()=>{
 it('computes the actual portrait-to-landscape source crop and retained area',()=>{
  const result=ltxReferenceQuality(capability,reference)!;
  expect(result).toMatchObject({width:1536,height:2048,targetWidth:768,targetHeight:512,
   crop:{x:0,y:512,width:1536,height:1024},retainedFraction:.5});
  expect(result.needsReviewFor(30)).toBe(true);
 });
 it('crops a wide source at the sides and keeps matching shapes intact',()=>{
  expect(ltxReferenceQuality(capability,geometry(3072,1024))).toMatchObject({
   crop:{x:768,y:0,width:1536,height:1024},retainedFraction:.5});
  const aligned=ltxReferenceQuality(capability,geometry(1536,1024))!;
  expect(aligned).toMatchObject({crop:{x:0,y:0,width:1536,height:1024},retainedFraction:1});
  expect(aligned.needsReviewFor(30)).toBe(false);
 });
 it('requires review only for a longer strongly cropped request',()=>{
  const result=ltxReferenceQuality(capability,reference)!;
  for(const duration of[1,3,5,0,-1,1.5,NaN,Infinity])expect(result.needsReviewFor(duration)).toBe(false);
  for(const duration of[6,10,30])expect(result.needsReviewFor(duration)).toBe(true);
  const boundary=ltxReferenceQuality(capability,geometry(1536,1280))!;
  expect(boundary.retainedFraction).toBeCloseTo(.8);expect(boundary.needsReviewFor(30)).toBe(false);
 });
 it('uses published parameter defaults or the exact known fixed profile when limits are absent',()=>{
  const defaults={...capability,limits:{},parameters:{width:{default:1024},height:{default:1024}}}as Capability;
  expect(ltxReferenceQuality(defaults,reference)).toMatchObject({targetWidth:1024,targetHeight:1024,retainedFraction:.75});
  expect(ltxReferenceQuality({...capability,limits:{},parameters:{}}as Capability,reference)).toMatchObject({targetWidth:768,targetHeight:512});
 });
 it('does not replace explicitly malformed target geometry with a fallback',()=>{
  for(const limits of[{width:0,height:512},{width:768},{width:'768',height:512},{width:768,height:Infinity}])
   expect(ltxReferenceQuality({...capability,limits}as Capability,reference)).toBeNull();
  expect(ltxReferenceQuality({...capability,limits:{},parameters:{width:{default:768}}}as Capability,reference)).toBeNull();
 });
 it('uses generated manifest dimensions when uploaded technical dimensions are absent',()=>{
  const generated={...reference,technical:undefined,manifest:{width:1536,height:2048}}as Asset;
  expect(ltxReferenceQuality(capability,generated)).toMatchObject({retainedFraction:.5});
  expect(ltxReferenceQuality(capability,{...generated,technical:{width:0,height:2048}})).toBeNull();
 });
 it.each([undefined,null,0,-1,'1536',NaN,Infinity,32769,1536.5])('rejects unusable source dimensions %s',value=>{
  expect(ltxReferenceQuality(capability,geometry(value,2048))).toBeNull();
  expect(ltxReferenceQuality(capability,geometry(1536,value))).toBeNull();
 });
 it('treats JPEG orientation as unverified even when raw dimensions appear aligned',()=>{
  const jpeg={...geometry(1536,1024),mime_type:'image/jpeg'};
  const result=ltxReferenceQuality(capability,jpeg)!;
  expect(result.orientationUnverified).toBe(true);expect(result.retainedFraction).toBe(1);
  expect(result.needsReviewFor(30)).toBe(true);expect(result.needsReviewFor(5)).toBe(false);
  expect(ltxReferenceQuality(capability,reference)?.orientationUnverified).toBe(false);
 });
 it('keeps unrelated or unknown model routes outside this exact framing policy',()=>{
  for(const patch of[{id:'video-wan22'},{route:'native-other-video'},{mode:'image'},{id:'video-ltx25-audio'}])
   expect(ltxReferenceQuality({...capability,...patch}as Capability,reference)).toBeNull();
  expect(ltxReferenceQuality(undefined,reference)).toBeNull();
  expect(ltxReferenceQuality(capability,undefined)).toBeNull();
  expect(ltxReferenceQuality(capability,{...reference,mime_type:'image/webp'})).toBeNull();
 });
});

describe('reference quality presentation',()=>{
 const props={asset:reference,capability,durationSeconds:30,disabled:false,scopeKey:'account-workspace-source',
  approved:false,onApprove:()=>{},onShortTest:()=>{}};
 it('requires deliberate preview, preserves source privacy and shows the true model limitation',()=>{
  const link=vi.spyOn(api,'assetLink');
  const html=renderToStaticMarkup(createElement(VideoReferenceQuality,props));
  expect(link).not.toHaveBeenCalled();expect(html).not.toContain('<img');
  expect(html).toContain('About 50% of its area remains');
  expect(html).toContain('does not lock a face identity');
  expect(html).toContain('Preview opening frame');expect(html).toContain('Use 5-second motion test');
  expect(html).toContain('I checked this opening frame and accept the crop');
  expect(html).toContain('type="checkbox"');expect(html).toContain('disabled=""');
  expect(html).not.toContain('checked=""');
 });
 it('labels JPEG preview uncertainty without claiming a known crop percentage',()=>{
  const jpeg={...reference,mime_type:'image/jpeg'};
  const html=renderToStaticMarkup(createElement(VideoReferenceQuality,{...props,asset:jpeg}));
  expect(html).toContain('JPEG orientation metadata can change the crop');
  expect(html).toContain('upright PNG');expect(html).not.toContain('About 50%');
 });
 it('never represents a supplied approval as checked before the image has actually loaded',()=>{
  const html=renderToStaticMarkup(createElement(VideoReferenceQuality,{...props,approved:true}));
  expect(html).not.toContain('checked=""');expect(html).not.toContain('<img');
 });
 it('offers the short-test action only for longer durations and avoids an unnecessary approval for matching frames',()=>{
  const short=renderToStaticMarkup(createElement(VideoReferenceQuality,{...props,durationSeconds:5}));
  expect(short).not.toContain('Use 5-second motion test');expect(short).not.toContain('type="checkbox"');
  const aligned=renderToStaticMarkup(createElement(VideoReferenceQuality,{...props,asset:geometry(1536,1024)}));
  expect(aligned).toContain('reference matches');expect(aligned).not.toContain('type="checkbox"');
 });
 it('renders no framing claim for other profiles or missing geometry',()=>{
  expect(renderToStaticMarkup(createElement(VideoReferenceQuality,{...props,capability:{...capability,id:'video-wan22'}}))).toBe('');
  expect(renderToStaticMarkup(createElement(VideoReferenceQuality,{...props,asset:{...reference,technical:undefined}}))).toBe('');
 });
});
