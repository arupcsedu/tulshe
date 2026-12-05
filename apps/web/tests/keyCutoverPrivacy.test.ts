import {afterEach,expect,it,vi} from 'vitest';
import {clearAccountStorage,storeAccountValue} from '../src/localPrivacy';
afterEach(()=>vi.unstubAllGlobals());
it('account erasure removes key-operation retry metadata and fences a delayed writer',()=>{
 const values:Record<string,string>={};Object.defineProperties(values,{setItem:{value:(key:string,value:string)=>{values[key]=value;}},getItem:{value:(key:string)=>values[key]??null},removeItem:{value:(key:string)=>{delete values[key];}}});vi.stubGlobal('sessionStorage',values);
 values['tulshe:key-cutover:key_operator:w']='original UUID';values['tulshe:key-cutover:other:w']='other original UUID';
 clearAccountStorage('key_operator');storeAccountValue('key_operator','tulshe:key-cutover:key_operator:w','late callback');
 expect(Object.keys(values)).toEqual(['tulshe:key-cutover:other:w']);
});
