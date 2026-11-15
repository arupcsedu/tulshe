package com.tulshe.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import com.tulshe.sdk.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.net.HttpURLConnection
import java.net.URL
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class ApiFailure(val status: Int, val code: String, override val message: String) : Exception(message)
class SecureVault(context: Context) {
    private val preferences = context.getSharedPreferences("tulshe_secure", Context.MODE_PRIVATE)
    private val key: SecretKey get() {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey("tulshe.v1", null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder("tulshe.v1", KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT).setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        }.generateKey()
    }
    fun put(name: String, value: String?) {
        if (value == null) { preferences.edit().remove(name).apply(); return }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key) }
        preferences.edit().putString(name, Base64.encodeToString(cipher.iv + cipher.doFinal(value.toByteArray()), Base64.NO_WRAP)).apply()
    }
    fun get(name: String): String? = runCatching {
        val bytes = Base64.decode(preferences.getString(name, null) ?: return null, Base64.NO_WRAP)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, bytes.copyOfRange(0, 12))) }
        String(cipher.doFinal(bytes.copyOfRange(12, bytes.size)))
    }.getOrNull()
}
class TulsheAPI(private val vault: SecureVault) {
    var workspaceID = ""
    var token = vault.get("session") ?: ""
    internal val json = Json { ignoreUnknownKeys = true; explicitNulls = false }
    suspend fun downloadAccountArchive(context: Context): java.io.File = withContext(Dispatchers.IO) {
        val identity=token;val workspace=workspaceID
        val file=java.io.File(java.io.File(context.cacheDir,"exports").apply{mkdirs()},"tulshe-account-${java.util.UUID.randomUUID()}.zip")
        val connection=URL(BuildConfig.API_BASE_URL+"/v1/account/export/archive").openConnection() as HttpURLConnection
        try {
            connection.connectTimeout=15000;connection.readTimeout=150000;connection.useCaches=false
            connection.setRequestProperty("Authorization","Bearer $identity");connection.setRequestProperty("X-Workspace-ID",workspace)
            val status=connection.responseCode
            if(status!=200){val raw=connection.errorStream?.bufferedReader()?.use{reader->val chars=CharArray(65536);val count=reader.read(chars);if(count>0)String(chars,0,count)else ""}.orEmpty();val error=runCatching{json.decodeFromString<ErrorResponse>(raw).error}.getOrNull();throw ApiFailure(status,error?.code?:"export_failed",error?.message?:"Account archive could not be downloaded.")}
            check(connection.contentType?.substringBefore(';')=="application/zip"){"Unexpected archive format."}
            var total=0L
            connection.inputStream.use{source->file.outputStream().use{output->val buffer=ByteArray(65536);while(true){kotlin.coroutines.coroutineContext.ensureActive();check(identity==token&&workspace==workspaceID){"Account or workspace changed during export."};val count=source.read(buffer);if(count<0)break;total+=count;check(total<=512L*1024*1024){"Account archive exceeds its limit."};output.write(buffer,0,count)}}}
            check(total>0&&identity==token&&workspace==workspaceID){"Account or workspace changed during export."};file
        }catch(error:Exception){file.delete();throw error}finally{connection.disconnect()}
    }
    internal suspend inline fun <reified T> request(path: String, method: String = "GET", body: String? = null, key: String? = null): T = withContext(Dispatchers.IO) {
        val identity=token;val workspace=workspaceID
        val connection = URL(BuildConfig.API_BASE_URL + path).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = method; connection.connectTimeout = 15_000; connection.readTimeout = 30_000; connection.useCaches = false
            connection.setRequestProperty("Content-Type", "application/json")
            if (token.isNotEmpty()) connection.setRequestProperty("Authorization", "Bearer $token")
            if (workspaceID.isNotEmpty()) connection.setRequestProperty("X-Workspace-ID", workspaceID)
            if (key != null) connection.setRequestProperty("Idempotency-Key", key)
            if (body != null) { connection.doOutput = true; connection.outputStream.use { it.write(body.toByteArray()) } }
            val status = connection.responseCode
            val text = (if (status in 200..299) connection.inputStream else connection.errorStream)?.bufferedReader()?.use { it.readText() }.orEmpty()
            check(identity==token&&workspace==workspaceID){"The account or workspace changed during this request."}
            if (status !in 200..299) {
                val error = runCatching { json.decodeFromString<ErrorResponse>(text).error }.getOrNull()
                throw ApiFailure(status, error?.code ?: "request_failed", error?.message ?: "The request could not be completed.")
            }
            json.decodeFromString<T>(if (text.isEmpty()) "{}" else text)
        } finally { connection.disconnect() }
    }
    suspend fun allProjects():ProjectList { val workspace=workspaceID;val identity=token;val items=mutableListOf<Project>();var cursor:String?=null;val seen=mutableSetOf<String>();do{val page=request<ProjectList>("/v1/projects?include_archived=true&limit=100"+(cursor?.let{"&cursor="+java.net.URLEncoder.encode(it,"UTF-8")}?:""));check(workspace==workspaceID&&identity==token);items+=page.items;cursor=page.next_cursor;check(cursor==null||seen.add(cursor))}while(cursor!=null);return ProjectList(items,null) }
    suspend fun allJobs():JobList { val workspace=workspaceID;val identity=token;val items=mutableListOf<Job>();var cursor:String?=null;val seen=mutableSetOf<String>();do{val page=request<JobList>("/v1/jobs?limit=100"+(cursor?.let{"&cursor="+java.net.URLEncoder.encode(it,"UTF-8")}?:""));check(workspace==workspaceID&&identity==token);items+=page.items;cursor=page.next_cursor;check(cursor==null||seen.add(cursor))}while(cursor!=null);return JobList(items,null) }
    suspend fun stream(job: Job, cursor: String, receive: suspend (JobEvent) -> Unit) = withContext(Dispatchers.IO) {
        val connection = URL("${BuildConfig.API_BASE_URL}/v1/jobs/${job.id}/events").openConnection() as HttpURLConnection
        try {
            connection.setRequestProperty("Authorization", "Bearer $token"); connection.setRequestProperty("X-Workspace-ID", workspaceID)
            if (cursor.isNotEmpty()) connection.setRequestProperty("Last-Event-ID", cursor)
            connection.connectTimeout = 15_000; connection.readTimeout = 35_000
            if (connection.responseCode != 200) throw ApiFailure(connection.responseCode, "stream_gap", "Live updates paused. Recovering from job status.")
            connection.inputStream.bufferedReader().use { reader ->
                val data = mutableListOf<String>()
                while (true) {
                    ensureActive(); val line = reader.readLine() ?: break
                    if (line.isEmpty()) {
                        runCatching { json.decodeFromString<JobEvent>(data.joinToString("\n")) }.getOrNull()?.let { event -> withContext(Dispatchers.Main) { receive(event) } }
                        data.clear()
                    } else if (line.startsWith("data:")) data.add(line.removePrefix("data:").trimStart())
                }
            }
        } finally { connection.disconnect() }
    }
}
object ClientRules {
    fun terminal(state: String) = state in setOf("completed", "partial", "failed", "cancelled")
    fun quoteExpired(value: String, now: java.time.Instant = java.time.Instant.now()) = runCatching { !java.time.Instant.parse(value).isAfter(now) }.getOrDefault(true)
    fun safeDeepLink(raw: String): Pair<String, String>? = runCatching {
        val uri = java.net.URI(raw)
        if (uri.scheme != "tulshe" || uri.host != "job") return null
        val id = uri.path.removePrefix("/")
        if (!id.matches(Regex("[A-Za-z0-9_-]+"))) return null
        "job" to id
    }.getOrNull()
    fun draftKey(user: String, workspace: String) = "draft:$user:$workspace"
    fun acceptEvent(job: Job, event: JobEvent) = event.job_id == job.id && event.sequence > (job.event_cursor.substringAfterLast(':').toLongOrNull() ?: 0) && !terminal(job.state)
}
