import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it} from 'vitest';
import {SandboxCanaryNotice,CheckoutReconciliationNotice,checkoutAdmissionKey,clearVerifiedPackKey} from '../src/account/AccountCenter';

describe('bounded sandbox canary disclosure',()=>{
 it('distinguishes approved execution from completed qualification',()=>{
  const html=renderToStaticMarkup(createElement(SandboxCanaryNotice,{environment:'sandbox-canary'}));
  expect(html).toContain('role="status"');
  expect(html).toContain('Sandbox canary — unqualified');
  expect(html).toContain('not a real payment or completed vendor qualification');
  expect(html).not.toContain('<button');
 });
 it('does not relabel a qualified sandbox or fixture as a canary',()=>{
  for(const environment of ['sandbox','cpu-dev',undefined])expect(renderToStaticMarkup(createElement(SandboxCanaryNotice,{environment}))).toBe('');
 });
});


it('unknown session waits honestly for callback without inventing a recheck or another submit',()=>{
 const html=renderToStaticMarkup(createElement(CheckoutReconciliationNotice,{status:'reconciling'}));
 expect(html).toContain('waiting for a verified callback');
 expect(html).toContain('No new checkout will be sent');
 expect(html).not.toContain('<button');
 expect(renderToStaticMarkup(createElement(CheckoutReconciliationNotice,{status:'pending'}))).toBe('');
});


it('versions a genuinely fresh checkout key while preserving every existing unknown key',()=>{
 expect(checkoutAdmissionKey(null,()=> 'fresh_nonce_12345678')).toBe('checkout-v2:fresh_nonce_12345678');
 for(const existing of ['historical-unknown-key','checkout-v2:existing_original_nonce'])expect(checkoutAdmissionKey(existing,()=>{throw new Error('must not replace an existing intent');})).toBe(existing);
});

function pack(){
 const scope={userID:'alice',workspaceID:'alpha',productID:'pack_1000',key:'checkout-v2:original_pack_nonce_42',channel:'stripe',transactionID:'cs_test_original',receipt:'checkout_original'};
 const checkout={transaction_id:scope.transactionID,product_id:scope.productID,channel:scope.channel,status:'pending',receipt:scope.receipt,environment_profile:'payment-sandbox'};
 const canonical={id:'stripe:cs_test_original',transaction_id:'stripe:cs_test_original',product_id:'pack_1000',channel:'stripe',status:'verified',workspace_id:'alpha',credits_granted:1000};
 const own=`tulshe:checkout:${scope.userID}:${scope.workspaceID}:${scope.productID}`,other='tulshe:checkout:bob:beta:pack_1000';
 const values=new Map([[own,scope.key],[other,'other-account-key']]),removed:string[]=[];
 const storage={getItem:(key:string)=>values.get(key)??null,removeItem:(key:string)=>{removed.push(key);values.delete(key);}};
 return {scope,checkout,canonical,own,other,values,removed,storage,current:{userID:'alice',workspaceID:'alpha'}};
}

describe('resolved one-time pack checkout',()=>{
 it('clears only the exact verified own key and creates a next key only on explicit preparation',()=>{
  const value=pack();let generated=0;const nonce=()=>{generated++;return 'a_new_explicit_nonce_42';};
  expect(checkoutAdmissionKey(value.storage.getItem(value.own),nonce)).toBe(value.scope.key);
  expect(clearVerifiedPackKey(value.storage,value.scope,value.checkout,value.current,value.canonical,['pack_1000','pack_3000'])).toBe(true);
  expect(generated).toBe(0);expect(value.removed).toEqual([value.own]);expect(value.values.get(value.other)).toBe('other-account-key');
  expect(checkoutAdmissionKey(value.storage.getItem(value.own),nonce)).toBe('checkout-v2:a_new_explicit_nonce_42');expect(generated).toBe(1);
 });
 it.each(['pending','unknown','reconciling','failed','grace','refunded','revoked','expired'])('retains the key when canonical state is %s',status=>{
  const value=pack();expect(clearVerifiedPackKey(value.storage,value.scope,value.checkout,value.current,{...value.canonical,status},['pack_1000'])).toBe(false);expect(value.storage.getItem(value.own)).toBe(value.scope.key);expect(value.removed).toEqual([]);
 });
 it.each([
  {workspace_id:'beta'},{product_id:'pack_3000'},{channel:'fixture'},{user_id:'bob'},
  {id:'stripe:cs_test_other'},{transaction_id:'stripe:cs_test_other'},
  {credits_granted:0},{credits_granted:-1},{credits_granted:1.5},{credits_granted:'1000'},
 ])('does not reset a mismatched canonical purchase %o',change=>{
  const value=pack();expect(clearVerifiedPackKey(value.storage,value.scope,value.checkout,value.current,{...value.canonical,...change},['pack_1000'])).toBe(false);expect(value.removed).toEqual([]);
 });
 it.each([{userID:'bob',workspaceID:'alpha'},{userID:'alice',workspaceID:'beta'}])('retains keys after account/workspace changes %o',current=>{
  const value=pack();expect(clearVerifiedPackKey(value.storage,value.scope,value.checkout,current,value.canonical,['pack_1000'])).toBe(false);expect(value.values.size).toBe(2);expect(value.removed).toEqual([]);
 });
 it('does not erase a newer locally saved attempt using an older successful response',()=>{
  const value=pack();value.values.set(value.own,'checkout-v2:another_pending_nonce_42');
  expect(clearVerifiedPackKey(value.storage,value.scope,value.checkout,value.current,value.canonical,['pack_1000'])).toBe(false);expect(value.storage.getItem(value.own)).toBe('checkout-v2:another_pending_nonce_42');
 });
 it('retains unknown, missing, error and unrecorded legacy admission state',()=>{
  for(const result of [null,undefined,{error:{code:'legacy_checkout_reconciliation_required'}}]){const value=pack();expect(clearVerifiedPackKey(value.storage,value.scope,value.checkout,value.current,result,['pack_1000'])).toBe(false);expect(value.removed).toEqual([]);}
  const value=pack();expect(clearVerifiedPackKey(value.storage,null,value.checkout,value.current,value.canonical,['pack_1000'])).toBe(false);
  expect(clearVerifiedPackKey(value.storage,value.scope,{...value.checkout,status:'reconciling'},value.current,value.canonical,['pack_1000'])).toBe(false);
  value.scope.key='legacy-unrecorded-key';value.values.set(value.own,value.scope.key);expect(clearVerifiedPackKey(value.storage,value.scope,value.checkout,value.current,value.canonical,['pack_1000'])).toBe(false);
 });
 it('does not invent subscription or unregistered product reset policy',()=>{
  const value=pack();expect(clearVerifiedPackKey(value.storage,value.scope,value.checkout,value.current,value.canonical,[])).toBe(false);
  const subscription={...value.scope,productID:'plan_creator'};expect(clearVerifiedPackKey(value.storage,subscription,{...value.checkout,product_id:'plan_creator'},value.current,{...value.canonical,product_id:'plan_creator'},['plan_creator'])).toBe(false);expect(value.removed).toEqual([]);
 });
 it('also recognizes an exact server-verified fixture pack without a Stripe transaction prefix',()=>{
  const value=pack(),scope={...value.scope,channel:'fixture',transactionID:'purchase_original'},checkout={...value.checkout,channel:'fixture',transaction_id:'purchase_original',environment_profile:'cpu-dev'};
  expect(clearVerifiedPackKey(value.storage,scope,checkout,value.current,{...value.canonical,channel:'fixture',id:'purchase_original',transaction_id:'purchase_original'},['pack_1000'])).toBe(true);
 });
});
