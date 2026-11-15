import {describe,it,expect} from 'vitest';
import {partRanges,canonicalMime} from '../src/uploads';
describe('multipart boundaries and upload envelope',()=>{
 it('covers a final partial part without gaps or duplication',()=>{expect(partRanges(6*1024*1024,5*1024*1024)).toEqual([{part_number:1,start:0,end:5242880},{part_number:2,start:5242880,end:6291456}]);});
 it('rejects an empty file and invalid part sizes',()=>{expect(()=>partRanges(0,5)).toThrow();expect(()=>partRanges(5,0)).toThrow();expect(()=>partRanges(2.5,2)).toThrow();});
 it('normalizes WAV metadata without overriding an explicitly different type',()=>{expect(canonicalMime({name:'voice.wav',type:'audio/x-wav'})).toBe('audio/wav');expect(canonicalMime({name:'image.png',type:''})).toBe('image/png');expect(canonicalMime({name:'image.png',type:'text/plain'})).toBe('text/plain');});
});
