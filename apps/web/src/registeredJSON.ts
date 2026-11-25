/** Bounded display validation for the server's approved JSON schema subset. */
import type {FixedJSONOutputProfile} from '../../../sdk/typescript';

type RecordValue=Record<string,unknown>;
const own=(value:object,key:string)=>Object.hasOwn(value,key);
const record=(value:unknown):value is RecordValue=>!!value&&typeof value==='object'&&!Array.isArray(value);
const points=(value:string)=>Array.from(value);
const unicode=(value:string)=>points(value).every(point=>{const code=point.codePointAt(0)!;return code<0xd800||code>0xdfff;});
const bytes=(value:string)=>new TextEncoder().encode(value);
const safeNumber=(value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value)&&(!Number.isInteger(value)||Number.isSafeInteger(value));
const integer=(value:unknown):value is number=>typeof value==='number'&&Number.isSafeInteger(value);
const scalar=(value:unknown)=>value===null||typeof value==='boolean'||typeof value==='string'&&unicode(value)||safeNumber(value);
const kinds=new Set(['object','array','string','integer','number','boolean','null']);
const hashPattern=/^[a-f0-9]{64}$/;

// Hash the exact published UTF-8 schema bytes. Re-serializing parsed numbers
// would change Python's canonical 1.0 into JavaScript's 1.
export function sha256UTF8(value:string):string{
 const input=bytes(value),size=Math.ceil((input.length+9)/64)*64,padded=new Uint8Array(size);
 padded.set(input);padded[input.length]=0x80;
 const view=new DataView(padded.buffer);view.setUint32(size-8,Math.floor(input.length/0x20000000));view.setUint32(size-4,(input.length*8)>>>0);
 const state=[0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19];
 const constants=[0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
 const rotate=(value:number,n:number)=>(value>>>n)|(value<<(32-n)),words=new Uint32Array(64);
 for(let offset=0;offset<size;offset+=64){
  for(let i=0;i<16;i++)words[i]=view.getUint32(offset+i*4);
  for(let i=16;i<64;i++){const x=words[i-15],y=words[i-2];words[i]=(words[i-16]+(rotate(x,7)^rotate(x,18)^(x>>>3))+words[i-7]+(rotate(y,17)^rotate(y,19)^(y>>>10)))>>>0;}
  let [a,b,c,d,e,f,g,h]=state;
  for(let i=0;i<64;i++){const first=(h+(rotate(e,6)^rotate(e,11)^rotate(e,25))+((e&f)^(~e&g))+constants[i]+words[i])>>>0,second=((rotate(a,2)^rotate(a,13)^rotate(a,22))+((a&b)^(a&c)^(b&c)))>>>0;h=g;g=f;f=e;e=(d+first)>>>0;d=c;c=b;b=a;a=(first+second)>>>0;}
  for(const [i,value] of [a,b,c,d,e,f,g,h].entries())state[i]=(state[i]+value)>>>0;
 }
 return state.map(value=>value.toString(16).padStart(8,'0')).join('');
}

/** JSON.parse alone silently accepts duplicate schema keys. */
function parseSchema(text:string):unknown{
 let cursor=0,nodes=0;
 const fail=():never=>{throw new Error('Invalid approved schema');};
 const space=()=>{while(/[\x20\t\r\n]/.test(text[cursor]??'!'))cursor++;};
 function string():string{
  const token=/^"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[a-fA-F0-9]{4}))*"/.exec(text.slice(cursor));
  if(!token)return fail();cursor+=token[0].length;const value=JSON.parse(token[0]) as string;if(!unicode(value))return fail();return value;
 }
 function read(depth:number):unknown{
  space();if(depth>18||++nodes>16384)return fail();const char=text[cursor];
  if(char==='"')return string();
  if(char==='{'||char==='['){
   cursor++;space();const object=char==='{',value:RecordValue|unknown[]=object?Object.create(null):[],end=object?'}':']';
   if(text[cursor]===end){cursor++;return value;}
   while(true){
    if(object){space();const key=string();space();if(text[cursor++]!==':'||own(value,key))return fail();(value as RecordValue)[key]=read(depth+1);}
    else{(value as unknown[]).push(read(depth+1));if((value as unknown[]).length>1024)return fail();}
    space();const next=text[cursor++];if(next===end)return value;if(next!==',')return fail();
   }
  }
  for(const [literal,value] of [['true',true],['false',false],['null',null]] as const)if(text.startsWith(literal,cursor)){cursor+=literal.length;return value;}
  const token=/^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/.exec(text.slice(cursor));
  if(!token)return fail();cursor+=token[0].length;const value=Number(token[0]);if(!safeNumber(value))return fail();return value;
 }
 const value=read(0);space();if(cursor!==text.length)fail();return value;
}

function checkSchema(schema:unknown):schema is RecordValue{
 let nodes=0;
 function visit(value:unknown,depth:number):boolean{
  if(!record(value)||depth>8||++nodes>256)return false;
  const types=Array.isArray(value.type)?value.type:[value.type];
  if(types.length<1||types.length>2||new Set(types).size!==types.length||types.some(type=>typeof type!=='string'||!kinds.has(type))||types.length===2&&!types.includes('null'))return false;
  const kind=types.find(type=>type!=='null')??'null',allowed=['type','description','enum','const'];
  if(own(value,'description')&&(typeof value.description!=='string'||!unicode(value.description)||points(value.description).length>1024))return false;
  if(own(value,'enum')&&(!Array.isArray(value.enum)||!value.enum.length||value.enum.length>32||!value.enum.every(scalar)||bytes(JSON.stringify(value.enum)).length>4096))return false;
  if(own(value,'const')&&!scalar(value.const))return false;
  if(kind==='object'){
   allowed.push('properties','required','additionalProperties');
   if(!record(value.properties)||Object.keys(value.properties).length>64||value.additionalProperties!==false||!Array.isArray(value.required)||value.required.some(name=>typeof name!=='string')||new Set(value.required).size!==value.required.length||value.required.length!==Object.keys(value.properties).length)return false;
   if(!Object.entries(value.properties).every(([name,child])=>/^[A-Za-z_][A-Za-z0-9_-]{0,63}$/.test(name)&&(value.required as unknown[]).includes(name)&&visit(child,depth+1)))return false;
  }else if(kind==='array'){
   allowed.push('items','minItems','maxItems');const minimum=value.minItems??0;
   if(!integer(minimum)||!integer(value.maxItems)||minimum<0||minimum>value.maxItems||value.maxItems>64||!visit(value.items,depth+1))return false;
  }else if(kind==='string'){
   allowed.push('minLength','maxLength');const minimum=value.minLength??0;
   const maximum=value.maxLength??(Array.isArray(value.enum)&&value.enum.length&&value.enum.every(item=>typeof item==='string')?Math.max(...value.enum.map(item=>points(item as string).length)):undefined);
   if(!integer(minimum)||!integer(maximum)||minimum<0||minimum>maximum||maximum>4096)return false;
  }else if(kind==='integer'||kind==='number'){
   allowed.push('minimum','maximum');
   for(const key of ['minimum','maximum'])if(own(value,key)&&!safeNumber(value[key]))return false;
   if(kind==='integer'&&(!own(value,'minimum')||!own(value,'maximum')))return false;
   if(own(value,'minimum')&&own(value,'maximum')&&(value.minimum as number)>(value.maximum as number))return false;
  }
  return Object.keys(value).every(key=>allowed.includes(key));
 }
 return visit(schema,0)&&record(schema)&&schema.type==='object';
}

function validValue(value:unknown,schema:RecordValue,depth=0):boolean{
 if(depth>16)return false;
 const kind=value===null?'null':Array.isArray(value)?'array':typeof value==='number'?(Number.isInteger(value)?'integer':'number'):typeof value==='object'?'object':typeof value;
 const types=Array.isArray(schema.type)?schema.type:[schema.type];
 if(!types.includes(kind)&&!(kind==='integer'&&types.includes('number')))return false;
 if(own(schema,'const')&&value!==schema.const)return false;
 if(own(schema,'enum')&&!(schema.enum as unknown[]).includes(value))return false;
 if(kind==='object'){
  if(!record(value)||!record(schema.properties)||Object.keys(value).length!==Object.keys(schema.properties).length)return false;
  return Object.entries(value).every(([key,part])=>own(schema.properties as object,key)&&validValue(part,(schema.properties as Record<string,RecordValue>)[key],depth+1));
 }
 if(Array.isArray(value))return value.length>=(schema.minItems as number??0)&&value.length<=(schema.maxItems as number)&&value.every(part=>validValue(part,schema.items as RecordValue,depth+1));
 if(typeof value==='string'){
  const length=points(value).length,maximum=schema.maxLength??Math.max(...(schema.enum as unknown[]??[]).filter((part):part is string=>typeof part==='string').map(part=>points(part).length));
  return unicode(value)&&length>=(schema.minLength as number??0)&&length<=(maximum as number);
 }
 if(typeof value==='number')return safeNumber(value)&&(!own(schema,'minimum')||value>=(schema.minimum as number))&&(!own(schema,'maximum')||value<=(schema.maximum as number));
 return true;
}

export function validRegisteredOutput(profile:FixedJSONOutputProfile,value:unknown):boolean{
 try{
  if(profile.version!==2||typeof profile.format_sha256!=='string'||!hashPattern.test(profile.format_sha256)||profile.preset_id!=='registered-json-'+profile.format_sha256||typeof profile.schema_json!=='string'||!unicode(profile.schema_json)||bytes(profile.schema_json).length>32768||!hashPattern.test(profile.schema_sha256)||sha256UTF8(profile.schema_json)!==profile.schema_sha256)return false;
  const schema=parseSchema(profile.schema_json);
  return checkSchema(schema)&&record(value)&&bytes(JSON.stringify(value)).length<=262144&&validValue(value,schema);
 }catch{return false;}
}
