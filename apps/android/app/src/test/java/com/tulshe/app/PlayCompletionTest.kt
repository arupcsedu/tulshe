package com.tulshe.app
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
class PlayCompletionTest {
 private val sku=PlaySKU("credits.pack","pack_100",PlayKind.CONSUMABLE)
 private fun canonical(product:String=sku.productID,workspace:String="workspace_alpha",verified:Boolean=true)=PlayCanonicalState(verified,"google",product,workspace)
 @Test fun pendingUnknownAndEmptyProductsNeverVerifyOrFinish()=runBlocking{for(receipt in listOf(PlayReceiptState(listOf(sku.storeID),false,false),PlayReceiptState(emptyList(),true,false),PlayReceiptState(listOf("unknown"),true,false),PlayReceiptState(listOf(sku.storeID,"other"),true,false))){PlayCompletion.reconcile(receipt,mapOf(sku.storeID to sku),"workspace_alpha",{error("Must not verify")},{error("Must not consume")},{error("Must not acknowledge")})};Unit}
 @Test fun unverifiedWrongOwnerAndWrongProductNeverFinalize()=runBlocking{for(value in listOf(canonical(verified=false),canonical(workspace="workspace_beta"),canonical(product="plan_pro"))){var calls=0;assertTrue(runCatching{PlayCompletion.reconcile(PlayReceiptState(listOf(sku.storeID),true,false),mapOf(sku.storeID to sku),"workspace_alpha",{value},{calls++},{calls++})}.isFailure);assertEquals(0,calls)};Unit}
 @Test fun verifiedConsumableConsumesAndNeverAcknowledges()=runBlocking{var consumed=0;val result=PlayCompletion.reconcile(PlayReceiptState(listOf(sku.storeID),true,false,"inapp"),mapOf(sku.storeID to sku),"workspace_alpha",{canonical()},{consumed++},{error("Consumable must not acknowledge")});assertEquals(PlayCompletionResult.CONSUMED,result);assertEquals(1,consumed)}
 @Test fun subscriptionsAcknowledgeAndNeverConsume()=runBlocking{val sub=sku.copy(productID="plan_pro",kind=PlayKind.SUBSCRIPTION);var acknowledged=0;PlayCompletion.reconcile(PlayReceiptState(listOf(sub.storeID),true,false,"subs"),mapOf(sub.storeID to sub),"workspace_alpha",{canonical(product=sub.productID)},{error("Subscription must not consume")},{acknowledged++});assertEquals(1,acknowledged)}
 @Test fun restoredAcknowledgedSubscriptionOnlyRechecksCanonicalState()=runBlocking{val sub=sku.copy(productID="plan_pro",kind=PlayKind.SUBSCRIPTION);assertEquals(PlayCompletionResult.VERIFIED,PlayCompletion.reconcile(PlayReceiptState(listOf(sub.storeID),true,true,"subs"),mapOf(sub.storeID to sub),"workspace_alpha",{canonical(product=sub.productID)},{error("Must not consume")},{error("Already acknowledged")}))}
 @Test fun wrongStoreTypeRejectedBeforeVerification()=runBlocking{assertEquals(PlayCompletionResult.UNAVAILABLE,PlayCompletion.reconcile(PlayReceiptState(listOf(sku.storeID),true,false,"subs"),mapOf(sku.storeID to sku),"workspace_alpha",{error("Wrong type")},{error("Wrong type")},{error("Wrong type")}))}
 @Test fun lostCompletionAckRestoresThroughVerificationAndRetriesSameReceipt()=runBlocking {
  var verified=0;var attempts=0
  suspend fun reconcile():PlayCompletionResult {
   return PlayCompletion.reconcile(PlayReceiptState(listOf(sku.storeID),true,false),mapOf(sku.storeID to sku),"workspace_alpha",{verified++;canonical()},{attempts++;if(attempts==1)error("Simulated lost store acknowledgement")},{error("Wrong operation")})
  }
  assertTrue(runCatching{reconcile()}.isFailure)
  assertEquals(PlayCompletionResult.CONSUMED,reconcile());assertEquals(2,verified);assertEquals(2,attempts)
 }
}
