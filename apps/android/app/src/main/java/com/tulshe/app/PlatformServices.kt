package com.tulshe.app

import android.app.Activity
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.browser.customtabs.CustomTabsIntent
import androidx.core.app.NotificationCompat
import androidx.core.content.FileProvider
import androidx.work.*
import com.android.billingclient.api.*
import com.android.billingclient.api.Purchase as StorePurchase
import kotlinx.coroutines.launch
import kotlinx.coroutines.cancel
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import com.tulshe.sdk.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.*
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import java.util.UUID

class IdentityBrowser(private val vault: SecureVault) {
    fun launch(activity: Activity, endpoint: String, clientID: String, redirect:String, scope:String, purpose:String, session:String) {
        val uri=Uri.parse(endpoint);require(uri.scheme=="https"&&uri.userInfo==null);require(redirect=="tulshe://auth/callback");require(purpose in setOf("sign_in","link","step_up"))
        fun random():String { val bytes=ByteArray(32);SecureRandom().nextBytes(bytes);return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes) }
        val verifier=random();val state=random();val nonce=random();mapOf("oidc_verifier" to verifier,"oidc_state" to state,"oidc_nonce" to nonce,"oidc_client" to clientID,"oidc_redirect" to redirect,"oidc_purpose" to purpose,"oidc_session" to session,"oidc_started" to System.currentTimeMillis().toString()).forEach{(key,value)->vault.put(key,value)}
        val challenge=Base64.getUrlEncoder().withoutPadding().encodeToString(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray()))
        val request=uri.buildUpon().appendQueryParameter("response_type","code").appendQueryParameter("client_id",clientID).appendQueryParameter("redirect_uri",redirect).appendQueryParameter("scope",scope).appendQueryParameter("code_challenge_method","S256").appendQueryParameter("code_challenge",challenge).appendQueryParameter("state",state).appendQueryParameter("nonce",nonce).apply{if(purpose=="step_up"){appendQueryParameter("prompt","login");appendQueryParameter("max_age","0")}}.build()
        CustomTabsIntent.Builder().build().launchUrl(activity,request)
    }
    fun consume(callback:Uri,api:TulsheAPI):Pair<String,JsonObject>{try{
        require(callback.scheme=="tulshe"&&callback.host=="auth"&&callback.path=="/callback")
        require(callback.getQueryParameter("state")==vault.get("oidc_state")&&vault.get("oidc_state")!=null)
        val started=vault.get("oidc_started")?.toLongOrNull()?:0;require(System.currentTimeMillis()-started in 0..300000)
        val purpose=requireNotNull(vault.get("oidc_purpose"));require(purpose=="sign_in"||vault.get("oidc_session")==api.token)
        val payload=buildJsonObject{put("code",requireNotNull(callback.getQueryParameter("code")));put("code_verifier",requireNotNull(vault.get("oidc_verifier")));put("nonce",requireNotNull(vault.get("oidc_nonce")));put("redirect_uri",requireNotNull(vault.get("oidc_redirect")));put("client_id",requireNotNull(vault.get("oidc_client")))}
        return purpose to payload
    }finally{listOf("oidc_state","oidc_verifier","oidc_nonce","oidc_client","oidc_redirect","oidc_purpose","oidc_session","oidc_started").forEach{vault.put(it,null)}}}
}
class AssetUploadWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val uri = inputData.getString("uri") ?: return@withContext Result.failure()
        val workspace = inputData.getString("workspace_id") ?: return@withContext Result.failure()
        val project = inputData.getString("project_id") ?: return@withContext Result.failure()
        val expectedUser = inputData.getString("user_id") ?: return@withContext Result.failure()
        val api = TulsheAPI(SecureVault(applicationContext)); api.workspaceID = workspace
        val local = File(applicationContext.filesDir, "upload-$id")
        val reservationFile = File(applicationContext.filesDir, "upload-$id.json")
        try {
            val session: SessionSnapshot = api.request("/v1/me")
            if (session.user.id != expectedUser || session.workspaces.none { it.id == workspace }) return@withContext Result.failure(workDataOf("error" to "Workspace access changed. Sign in and retry."))
            val limits: Capabilities = api.request("/v1/capabilities")
            val max = limits.uploads?.max_size_bytes ?: throw IllegalStateException("Upload settings are unavailable.")
            setProgress(workDataOf("status" to "Checking file"))
            if (!local.exists()) { val temporary=File(applicationContext.filesDir,"upload-$id.copying"); applicationContext.contentResolver.openInputStream(Uri.parse(uri))!!.use { input -> temporary.outputStream().use { out -> val buffer = ByteArray(65536); var size = 0L; while (true) { val n = input.read(buffer); if (n < 0) break; size += n; require(size <= max) { "Choose a file no larger than ${max/1024/1024} MiB." }; out.write(buffer,0,n) } } }; require(temporary.renameTo(local)) { "Could not save the local upload checkpoint." } }
            require(local.length() in 1..max) { "The file exceeds the current upload limit." }
            val sha = MessageDigest.getInstance("SHA-256"); local.inputStream().use { input -> val buffer = ByteArray(1024*1024); while (true) { val n=input.read(buffer); if(n<0)break; sha.update(buffer,0,n) } }
            val digest = sha.digest().joinToString("") { "%02x".format(it) }
            val name = inputData.getString("filename") ?: "upload"
            val rawMime = applicationContext.contentResolver.getType(Uri.parse(uri))
            val aliases = mapOf("audio/x-wav" to "audio/wav", "audio/wave" to "audio/wav", "audio/vnd.wave" to "audio/wav")
            val extensions = mapOf("wav" to "audio/wav", "mp3" to "audio/mpeg", "mp4" to "video/mp4", "png" to "image/png", "jpg" to "image/jpeg", "jpeg" to "image/jpeg", "txt" to "text/plain")
            val mime = aliases[rawMime] ?: rawMime ?: extensions[name.substringAfterLast('.').lowercase()] ?: "application/octet-stream"
            require(mime in limits.uploads!!.allowed_mime_types) { "This file type is unavailable in the current upload service." }
            val saved = if(reservationFile.exists()) runCatching { api.json.decodeFromString<UploadReservation>(reservationFile.readText()) }.getOrNull() else null
            val pending: PendingUploadList = api.request("/v1/assets/uploads")
            val forced = inputData.getString("resume_asset_id")
            val previous = pending.items.find { if(forced!=null) it.asset.id==forced else it.asset.project_id==project&&it.asset.sha256==digest&&it.asset.mime_type==mime&&it.asset.size_bytes==local.length() }
            if(forced!=null&&previous==null&&saved?.asset?.id!=forced)throw ApiFailure(410,"upload_expired","The requested upload is unavailable. Cancel it and add the file again.")
            if(previous!=null)require(previous.asset.project_id==project&&previous.asset.sha256==digest&&previous.asset.mime_type==mime&&previous.asset.size_bytes==local.length()) { "Choose the original file for this upload." }
            val reservation = saved ?: previous?.let { UploadReservation(asset=it.asset,upload_url="",expires_at=it.expires_at,method="PUT",multipart=MultipartUpload(it.upload_id,it.part_size_bytes,it.total_parts)) }
                ?: api.request<UploadReservation>("/v1/assets/uploads","POST",api.json.encodeToString(UploadRequest(multipart=true,project_id=project,filename=name,mime_type=mime,size_bytes=local.length(),sha256=digest)))
            reservationFile.writeText(api.json.encodeToString(reservation))
            setProgress(workDataOf("asset_id" to reservation.asset.id,"status" to "Uploading"))
            var manifest: UploadParts = api.request("/v1/assets/${reservation.asset.id}/parts")
            if(manifest.state!="completed")for(number in 1..manifest.total_parts) {
                val offset=(number-1)*manifest.part_size_bytes
                val expected=minOf(manifest.part_size_bytes,local.length()-offset)
                val confirmed=manifest.parts.find { it.part_number==number }
                if(confirmed!=null){require(confirmed.size_bytes==expected);continue}
                setProgress(workDataOf("asset_id" to reservation.asset.id,"status" to "Uploading part $number of ${manifest.total_parts}"))
                val target: PartURL = api.request("/v1/assets/${reservation.asset.id}/parts/$number/url","POST","{}")
                val connection=URL(target.url).openConnection() as HttpURLConnection
                try {
                    connection.requestMethod="PUT";connection.doOutput=true;connection.connectTimeout=15000;connection.readTimeout=60000
                    for((key,value)in target.headers)connection.setRequestProperty(key,(value as? JsonPrimitive)?.content.orEmpty())
                    connection.setFixedLengthStreamingMode(expected)
                    connection.outputStream.use { output -> java.io.RandomAccessFile(local,"r").use { input -> input.seek(offset);val buffer=ByteArray(65536);var left=expected;while(left>0){val n=input.read(buffer,0,minOf(buffer.size.toLong(),left).toInt());require(n>0);output.write(buffer,0,n);left-=n} } }
                    if(connection.responseCode !in 200..299)throw IllegalStateException("Upload paused. The next attempt renews the same part URL.")
                }finally{connection.disconnect()}
                manifest=api.request("/v1/assets/${reservation.asset.id}/parts")
            }
            setProgress(workDataOf("asset_id" to reservation.asset.id,"status" to "Scanning"))
            val asset: Asset = if(manifest.state=="completed")api.request("/v1/assets/${reservation.asset.id}")else api.request("/v1/assets/${reservation.asset.id}/complete","POST",api.json.encodeToString(CompleteUploadRequest(sha256=digest,parts=manifest.parts.sortedBy{it.part_number}.map{mapOf("part_number" to JsonPrimitive(it.part_number),"etag" to JsonPrimitive(it.etag))})))
            local.delete();reservationFile.delete();Result.success(workDataOf("asset" to api.json.encodeToString(asset)))
        }catch(error:Exception){
            if(error is ApiFailure&&error.status in setOf(401,403,404,410,413,422)||runAttemptCount>=4){local.delete();reservationFile.delete();Result.failure(workDataOf("error" to(error.message?:"Upload failed.")))}else Result.retry()
        }
    }
}
class PlayCommerce(context: Context, private val onStatus: (String) -> Unit, private val verify: suspend (StorePurchase,PlaySKU) -> PlayCanonicalState, private val registered:Map<String,PlaySKU>, private val workspaceID:String) : PurchasesUpdatedListener {
    private val completing=mutableSetOf<String>();private val completed=linkedSetOf<String>()
    private val scope = kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.SupervisorJob() + Dispatchers.Main)
    private val billing = BillingClient.newBuilder(context).setListener(this).enablePendingPurchases(PendingPurchasesParams.newBuilder().enableOneTimeProducts().build()).enableAutoServiceReconnection().build()
    fun connect(onReady:()->Unit={}) { billing.startConnection(object : BillingClientStateListener { override fun onBillingSetupFinished(result: BillingResult) { if (result.responseCode == BillingClient.BillingResponseCode.OK) {restore();onReady()} else onStatus("Store unavailable") }; override fun onBillingServiceDisconnected() { onStatus("Store connection interrupted") } }) }
    fun launch(activity: Activity, product: ProductDetails, offerToken: String?, ownerToken:String) {
        val item = BillingFlowParams.ProductDetailsParams.newBuilder().setProductDetails(product).apply { if (offerToken != null) setOfferToken(offerToken) }.build()
        billing.launchBillingFlow(activity, BillingFlowParams.newBuilder().setObfuscatedAccountId(ownerToken).setProductDetailsParamsList(listOf(item)).build())
    }
    fun products(ids:List<Pair<String,String>>,receive:(List<ProductDetails>)->Unit){for(kind in listOf(BillingClient.ProductType.INAPP,BillingClient.ProductType.SUBS)){val list=ids.filter{it.second==kind}.map{QueryProductDetailsParams.Product.newBuilder().setProductId(it.first).setProductType(kind).build()};if(list.isNotEmpty())billing.queryProductDetailsAsync(QueryProductDetailsParams.newBuilder().setProductList(list).build()){result,details->if(result.responseCode==BillingClient.BillingResponseCode.OK)receive(details.productDetailsList)}}}
    fun restore() { for (kind in listOf(BillingClient.ProductType.INAPP, BillingClient.ProductType.SUBS)) billing.queryPurchasesAsync(QueryPurchasesParams.newBuilder().setProductType(kind).build()) { result, purchases -> if (result.responseCode == BillingClient.BillingResponseCode.OK) process(purchases,kind) } }
    override fun onPurchasesUpdated(result: BillingResult, purchases: MutableList<StorePurchase>?) { when (result.responseCode) { BillingClient.BillingResponseCode.OK -> process(purchases.orEmpty()); BillingClient.BillingResponseCode.USER_CANCELED -> onStatus("Purchase cancelled"); else -> onStatus("Purchase could not be completed") } }
    private fun process(purchases: List<StorePurchase>,kind:String?=null) { for (purchase in purchases) if (purchase.purchaseState == StorePurchase.PurchaseState.PENDING) onStatus("Purchase pending") else if (purchase.purchaseState == StorePurchase.PurchaseState.PURCHASED) scope.launchVerify(purchase,kind) }
    private fun kotlinx.coroutines.CoroutineScope.launchVerify(purchase:StorePurchase,kind:String?) = launch {
        val identity=java.security.MessageDigest.getInstance("SHA-256").digest(purchase.purchaseToken.toByteArray()).joinToString(""){"%02x".format(it)}
        if(identity in completed || !completing.add(identity))return@launch
        try {
            val result=PlayCompletion.reconcile(PlayReceiptState(purchase.products,purchase.purchaseState==StorePurchase.PurchaseState.PURCHASED,purchase.isAcknowledged,kind),registered,workspaceID,{sku->verify(purchase,sku)},consume={
                kotlinx.coroutines.suspendCancellableCoroutine<Unit>{continuation->billing.consumeAsync(ConsumeParams.newBuilder().setPurchaseToken(purchase.purchaseToken).build()){response,_->if(continuation.isActive){if(response.responseCode==BillingClient.BillingResponseCode.OK)continuation.resumeWith(Result.success(Unit))else continuation.resumeWith(Result.failure(IllegalStateException("Store consumption needs retry.")))}}}
            },acknowledge={
                kotlinx.coroutines.suspendCancellableCoroutine<Unit>{continuation->billing.acknowledgePurchase(AcknowledgePurchaseParams.newBuilder().setPurchaseToken(purchase.purchaseToken).build()){response->if(continuation.isActive){if(response.responseCode==BillingClient.BillingResponseCode.OK)continuation.resumeWith(Result.success(Unit))else continuation.resumeWith(Result.failure(IllegalStateException("Store acknowledgement needs retry.")))}}}
            })
            if(result in setOf(PlayCompletionResult.CONSUMED,PlayCompletionResult.ACKNOWLEDGED,PlayCompletionResult.VERIFIED)){completed.add(identity);while(completed.size>128)completed.remove(completed.first());onStatus("Purchase verified and store completion reconciled. Refreshing server balance.")}else onStatus("Purchase pending or product unavailable; nothing was completed.")
        }catch(_:Exception){onStatus("Verification or store completion pending. Restore to retry the same purchase.")}finally{completing.remove(identity)}
    }
    fun close() { billing.endConnection(); scope.cancelScope() }
    private fun kotlinx.coroutines.CoroutineScope.cancelScope() { coroutineContext[kotlinx.coroutines.Job]?.cancel() }
}
