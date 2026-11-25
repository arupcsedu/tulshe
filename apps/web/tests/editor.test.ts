import {describe,it,expect} from 'vitest';
import {normalizedTimeline,reorder,validateTimeline} from '../src/project/editor';
import type {Asset,Timeline} from '../../../sdk/typescript';
const audio={id:'audio',mime_type:'audio/wav',state:'ready',technical:{duration_ms:6000}} as Asset;
const image={id:'image',mime_type:'image/png',state:'ready'} as Asset;
const video={...audio,id:'video',mime_type:'video/mp4'} as Asset;
const value:Timeline={...normalizedTimeline({}),clips:[{asset_id:'audio',duration_ms:5000,offset_ms:1000,fade_in_ms:500,fade_out_ms:500}]};
describe('timeline integrity',()=>{
 it('preserves source offsets and rejects trims beyond decoded duration',()=>{expect(validateTimeline(value,[audio])).toBeNull();expect(validateTimeline({...value,clips:[{asset_id:'audio',duration_ms:5000,offset_ms:1100}]},[audio])).toContain('trim');});
 it('rejects overlapping fades, out-of-timeline captions and incomplete master excerpts',()=>{expect(validateTimeline({...value,clips:[{asset_id:'audio',duration_ms:1000,fade_in_ms:700,fade_out_ms:500}]},[audio])).toContain('Fades');expect(validateTimeline({...value,captions:[{start_ms:0,end_ms:6000,text:'Caption'}]},[audio])).toContain('Caption');expect(validateTimeline({...value,master_asset_id:'audio',master_offset_ms:2000},[audio])).toContain('master');});
 it('supports still image duration without media offsets and bounds export dimensions',()=>{expect(validateTimeline({...value,clips:[{asset_id:'image',duration_ms:3000}]},[image])).toBeNull();expect(validateTimeline({...value,width:1920,height:1920},[audio])).toContain('dimensions');});
 it('moves clips by accessible actions without mutating the source order',()=>{const items=['one','two','three'];expect(reorder(items,2,-1)).toEqual(['one','three','two']);expect(items).toEqual(['one','two','three']);expect(reorder(items,0,-1)).toEqual(items);});
 it('preserves absent framing in old drafts and accepts image/video anchor boundaries',()=>{
  const legacy={clips:[{asset_id:'image',duration_ms:1000}]};
  expect(JSON.parse(JSON.stringify(normalizedTimeline(legacy))).clips[0]).not.toHaveProperty('framing');
  for(const asset of [image,video])for(const framing of [{x:0,y:1000},{x:500,y:500},{x:1000,y:0}]){
   expect(validateTimeline({...value,clips:[{asset_id:asset.id,duration_ms:1000,framing}]},[asset])).toBeNull();
  }
 });
 it.each([null,true,{}, {x:500}, {x:500,y:500,zoom:2}, {x:-1,y:500}, {x:500,y:1001}, {x:true,y:500}, {x:'0',y:500}, {x:0.5,y:500}, {x:NaN,y:500}, {x:500,y:Infinity}])('rejects malformed framing restored from browser storage: %j',framing=>{
  const restored={...value,clips:[{asset_id:'image',duration_ms:1000,framing}]} as unknown as Timeline;
  expect(validateTimeline(restored,[image])).toContain('framing');
 });
 it('rejects framing on an audio-only clip without changing its valid trim',()=>{
  expect(validateTimeline({...value,clips:[{...value.clips![0],framing:{x:500,y:500}}]},[audio])).toContain('image and video');
  expect(validateTimeline(value,[audio])).toBeNull();
 });
});
