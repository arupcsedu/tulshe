package com.tulshe.app

/** Finalization follows canonical verification, never the local purchase callback alone. */
enum class PlayKind { CONSUMABLE, ONE_TIME, SUBSCRIPTION }
data class PlaySKU(val storeID:String,val productID:String,val kind:PlayKind)
data class PlayReceiptState(val products:List<String>,val purchased:Boolean,val acknowledged:Boolean,val observedType:String?=null)
data class PlayCanonicalState(val verified:Boolean,val channel:String,val productID:String,val workspaceID:String)
enum class PlayCompletionResult { PENDING, UNAVAILABLE, VERIFIED, CONSUMED, ACKNOWLEDGED }
object PlayCompletion {
 suspend fun reconcile(receipt:PlayReceiptState,registered:Map<String,PlaySKU>,workspaceID:String,verify:suspend(PlaySKU)->PlayCanonicalState,consume:suspend()->Unit,acknowledge:suspend()->Unit):PlayCompletionResult {
  if(!receipt.purchased)return PlayCompletionResult.PENDING
  val sku=receipt.products.singleOrNull()?.let{registered[it]}?:return PlayCompletionResult.UNAVAILABLE
  if(receipt.observedType!=null&&((receipt.observedType=="subs")!=(sku.kind==PlayKind.SUBSCRIPTION)))return PlayCompletionResult.UNAVAILABLE
  val canonical=verify(sku)
  check(canonical.verified&&canonical.channel=="google"&&canonical.productID==sku.productID&&canonical.workspaceID==workspaceID){"Canonical verification is pending or belongs to another purchase scope."}
  return when { sku.kind==PlayKind.CONSUMABLE->{consume();PlayCompletionResult.CONSUMED};!receipt.acknowledged->{acknowledge();PlayCompletionResult.ACKNOWLEDGED};else->PlayCompletionResult.VERIFIED }
 }
}
