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
    fun launch(activity: Activity, endpoint: String, clientID: String) {
        val uri = Uri.parse(endpoint); require(uri.scheme == "https")
        fun random(): String { val bytes = ByteArray(32); SecureRandom().nextBytes(bytes); return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes) }
        val verifier = random(); val state = random(); val nonce = random()
        vault.put("oidc_verifier", verifier); vault.put("oidc_state", state); vault.put("oidc_nonce", nonce)
        val challenge = Base64.getUrlEncoder().withoutPadding().encodeToString(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray()))
        val request = uri.buildUpon().appendQueryParameter("response_type", "code").appendQueryParameter("client_id", clientID).appendQueryParameter("redirect_uri", "tulshe://auth/callback").appendQueryParameter("scope", "openid profile email").appendQueryParameter("code_challenge_method", "S256").appendQueryParameter("code_challenge", challenge).appendQueryParameter("state", state).appendQueryParameter("nonce", nonce).build()
        CustomTabsIntent.Builder().build().launchUrl(activity, request)
    }
    suspend fun exchange(callback: Uri, clientID: String, api: TulsheAPI): Session {
        require(callback.scheme == "tulshe" && callback.host == "auth" && callback.path == "/callback")
        require(callback.getQueryParameter("state") == vault.get("oidc_state"))
        val payload = buildJsonObject { put("code", requireNotNull(callback.getQueryParameter("code"))); put("code_verifier", requireNotNull(vault.get("oidc_verifier"))); put("nonce", requireNotNull(vault.get("oidc_nonce"))); put("redirect_uri", "tulshe://auth/callback"); put("client_id", clientID) }
        try { return api.request("/v1/auth/oidc/exchange", "POST", payload.toString()) }
        finally { for (name in listOf("oidc_state", "oidc_verifier", "oidc_nonce")) vault.put(name, null) }
    }
}
class AssetUploadWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val uri = inputData.getString("uri") ?: return@withContext Result.failure()
        val workspace = inputData.getString("workspace_id") ?: return@withContext Result.failure()
        val project = inputData.getString("project_id") ?: return@withContext Result.failure()
        val expectedUser = inputData.getString("user_id") ?: return@withContext Result.failure()
        val api = TulsheAPI(SecureVault(applicationContext)); api.workspaceID = workspace
        val local = File(applicationContext.cacheDir, "upload-$id")
        try {
            val session: SessionSnapshot = api.request("/v1/me")
            if (session.user.id != expectedUser || session.workspaces.none { it.id == workspace }) return@withContext Result.failure(workDataOf("error" to "Workspace access changed. Sign in and retry."))
            setProgress(workDataOf("status" to "Checking file"))
            if (!local.exists()) applicationContext.contentResolver.openInputStream(Uri.parse(uri))!!.use { input -> local.outputStream().use { out -> val buffer = ByteArray(64 * 1024); var size = 0L; while (true) { val n = input.read(buffer); if (n < 0) break; size += n; require(size <= (inputData.getLong("max_size_bytes", 0))) { "The file exceeds the current server upload limit." }; out.write(buffer, 0, n) } } }
            val sha = MessageDigest.getInstance("SHA-256"); local.inputStream().use { input -> val buffer = ByteArray(1024 * 1024); while (true) { val n = input.read(buffer); if (n < 0) break; sha.update(buffer, 0, n) } }
            val digest = sha.digest().joinToString("") { "%02x".format(it) }
            val mime = applicationContext.contentResolver.getType(Uri.parse(uri)) ?: "application/octet-stream"
            require(mime in inputData.getStringArray("allowed_mime_types").orEmpty()) { "This file type is unavailable in the current upload service." }
            val name = inputData.getString("filename") ?: "upload"
            val reservationFile = File(applicationContext.cacheDir, "upload-$id.json")
            val prior = if (reservationFile.exists()) runCatching { api.json.decodeFromString<UploadReservation>(reservationFile.readText()) }.getOrNull() else null
            val reservation = if (prior != null && !ClientRules.quoteExpired(prior.expires_at)) prior else api.request<UploadReservation>("/v1/assets/uploads", "POST", api.json.encodeToString(UploadRequest(project, name, mime, local.length(), digest))).also { reservationFile.writeText(api.json.encodeToString(it)) }
            setProgress(workDataOf("status" to "Uploading"))
            val connection = URL(reservation.upload_url).openConnection() as HttpURLConnection
            try { connection.requestMethod = "PUT"; connection.doOutput = true; connection.connectTimeout = 15000; connection.readTimeout = 60000; connection.setRequestProperty("Content-Type", mime); connection.setFixedLengthStreamingMode(local.length()); connection.outputStream.use { out -> local.inputStream().use { it.copyTo(out) } }; if (connection.responseCode !in 200..299) throw IllegalStateException("Upload interrupted. Retry this file.") } finally { connection.disconnect() }
            setProgress(workDataOf("status" to "Scanning"))
            val asset: Asset = api.request("/v1/assets/${reservation.asset.id}/complete", "POST", "{}")
            local.delete(); reservationFile.delete()
            Result.success(workDataOf("asset" to api.json.encodeToString(asset)))
        } catch (error: Exception) {
            if (error is ApiFailure && error.status in setOf(401,403,404,422) || runAttemptCount >= 4) { local.delete(); Result.failure(workDataOf("error" to (error.message ?: "Upload failed."))) } else Result.retry()
        }
    }
}
class PlayCommerce(context: Context, private val onStatus: (String) -> Unit, private val verify: suspend (StorePurchase) -> Unit) : PurchasesUpdatedListener {
    private val scope = kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.SupervisorJob() + Dispatchers.Main)
    private val billing = BillingClient.newBuilder(context).setListener(this).enablePendingPurchases(PendingPurchasesParams.newBuilder().enableOneTimeProducts().build()).enableAutoServiceReconnection().build()
    fun connect() { billing.startConnection(object : BillingClientStateListener { override fun onBillingSetupFinished(result: BillingResult) { if (result.responseCode == BillingClient.BillingResponseCode.OK) restore() else onStatus("Store unavailable") }; override fun onBillingServiceDisconnected() { onStatus("Store connection interrupted") } }) }
    fun launch(activity: Activity, product: ProductDetails, offerToken: String?) {
        val item = BillingFlowParams.ProductDetailsParams.newBuilder().setProductDetails(product).apply { if (offerToken != null) setOfferToken(offerToken) }.build()
        billing.launchBillingFlow(activity, BillingFlowParams.newBuilder().setProductDetailsParamsList(listOf(item)).build())
    }
    fun restore() { for (kind in listOf(BillingClient.ProductType.INAPP, BillingClient.ProductType.SUBS)) billing.queryPurchasesAsync(QueryPurchasesParams.newBuilder().setProductType(kind).build()) { result, purchases -> if (result.responseCode == BillingClient.BillingResponseCode.OK) process(purchases) } }
    override fun onPurchasesUpdated(result: BillingResult, purchases: MutableList<StorePurchase>?) { when (result.responseCode) { BillingClient.BillingResponseCode.OK -> process(purchases.orEmpty()); BillingClient.BillingResponseCode.USER_CANCELED -> onStatus("Purchase cancelled"); else -> onStatus("Purchase could not be completed") } }
    private fun process(purchases: List<StorePurchase>) { for (purchase in purchases) if (purchase.purchaseState == StorePurchase.PurchaseState.PENDING) onStatus("Purchase pending") else if (purchase.purchaseState == StorePurchase.PurchaseState.PURCHASED) scope.launchVerify(purchase) }
    private fun kotlinx.coroutines.CoroutineScope.launchVerify(purchase: StorePurchase) = launch { try { verify(purchase); onStatus("Purchase verification received. Refreshing server balance.") } catch (_: Exception) { onStatus("Verification pending. Restore to retry.") } }
    fun close() { billing.endConnection(); scope.cancelScope() }
    private fun kotlinx.coroutines.CoroutineScope.cancelScope() { coroutineContext[kotlinx.coroutines.Job]?.cancel() }
}
class TulsheMessagingService : FirebaseMessagingService() {
    override fun onNewToken(token: String) { /* Push profile disabled; never log token or infer user consent. */ }
    override fun onMessageReceived(message: RemoteMessage) {
        if (!BuildConfig.PUSH_ENABLED) return
        val id = message.data["job_id"] ?: return
        if (!id.matches(Regex("[A-Za-z0-9_-]+"))) return
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("jobs", "Creation updates", NotificationManager.IMPORTANCE_DEFAULT))
        val intent = Intent(this, MainActivity::class.java).setData(Uri.parse("tulshe://job/$id"))
        val action = PendingIntent.getActivity(this, id.hashCode(), intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val notification = NotificationCompat.Builder(this, "jobs").setSmallIcon(android.R.drawable.ic_dialog_info).setContentTitle("Your creation has an update").setContentText("Open your workspace to view it.").setContentIntent(action).setAutoCancel(true).build()
        if (androidx.core.content.ContextCompat.checkSelfPermission(this, android.Manifest.permission.POST_NOTIFICATIONS) == android.content.pm.PackageManager.PERMISSION_GRANTED) manager.notify(id.hashCode(), notification)
    }
}
