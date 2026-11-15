package com.tulshe.app

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.tulshe.sdk.*
import kotlinx.coroutines.Job as CoroutineJob
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.jsonPrimitive
import java.util.UUID

data class StudioState(
    val session: SessionSnapshot? = null, val workspaceID: String = "", val projects: List<Project> = emptyList(), val capabilities: List<Capability> = emptyList(),
    val jobs: List<Job> = emptyList(), val wallet: Credits? = null, val projectID: String = "", val capabilityID: String = "text-standard", val prompt: String = "",
    val quote: Quote? = null, val selectedJob: Job? = null, val busy: Boolean = false, val error: String? = null, val connectionMessage: String = "", val cancellationPending: Boolean = false,
    val assets: List<Asset> = emptyList(), val uploadStatus: String = ""
) {
    val workspace get() = session?.workspaces?.find { it.id == workspaceID }
    val canCreate get() = workspace?.role in setOf("owner", "admin", "editor")
}
class WorkspaceViewModel(application: Application) : AndroidViewModel(application) {
    val vault = SecureVault(application)
    val api = TulsheAPI(vault)
    private val mutable = MutableStateFlow(StudioState())
    val state = mutable.asStateFlow()
    private var scope = UUID.randomUUID().toString()
    private var stream: CoroutineJob? = null
    private var polling: CoroutineJob? = null
    private var key = ""
    init { viewModelScope.launch { if (api.token.isNotEmpty()) try { val session: SessionSnapshot = api.request("/v1/me"); mutable.update { it.copy(session = session) }; session.workspaces.firstOrNull()?.id?.let { switchWorkspace(it) } } catch (error: Exception) { failure(error) } } }
    private fun failure(error: Exception) {
        if (error is CancellationException) return
        if (error is ApiFailure && error.status == 401) { stream?.cancel(); polling?.cancel(); vault.put("session", null); mutable.value = StudioState(error = "Your session ended. Sign in to continue."); return }
        mutable.update { it.copy(error = error.message ?: "Something interrupted this request.", busy = false) }
    }
    fun dismissError() { mutable.update { it.copy(error = null) } }
    fun login(userID: String) = viewModelScope.launch {
        if (!BuildConfig.DEBUG) return@launch
        mutable.update { it.copy(busy = true) }
        try { val session: Session = api.request("/v1/auth/dev-session", "POST", api.json.encodeToString(DevSessionRequest(userID))); api.token = session.token; vault.put("session", session.token); mutable.update { it.copy(session = SessionSnapshot(session.user, session.csrf_token, session.workspaces), busy = false) }; session.workspaces.firstOrNull()?.id?.let { switchWorkspace(it) } } catch (error: Exception) { failure(error) }
    }
    fun switchWorkspace(id: String) = viewModelScope.launch {
        val old = mutable.value; if (old.session?.workspaces?.none { it.id == id } != false) return@launch
        if (old.workspaceID.isNotEmpty()) vault.put(ClientRules.draftKey(old.session.user.id, old.workspaceID), old.prompt)
        scope = UUID.randomUUID().toString(); stream?.cancel(); polling?.cancel(); api.workspaceID = id
        mutable.value = StudioState(session = old.session, workspaceID = id, prompt = vault.get(ClientRules.draftKey(old.session.user.id, id)).orEmpty())
        refresh()
        vault.get("pending_link")?.let { raw -> vault.put("pending_link", null); deepLink(raw) }
        val pending = vault.get("pending:${old.session.user.id}:$id")?.split('|')
        if (pending?.size == 2) submitPending(pending[0], pending[1])
    }
    fun editPrompt(text: String) { mutable.update { it.copy(prompt = text, quote = null) }; val s = mutable.value; s.session?.let { vault.put(ClientRules.draftKey(it.user.id, s.workspaceID), text) } }
    fun selectCapability(id: String) { mutable.update { it.copy(capabilityID = id, quote = null) } }
    fun selectProject(id: String) { mutable.update { it.copy(projectID = id, quote = null) } }
    fun dismissQuote() { mutable.update { it.copy(quote = null) } }
    fun closeJob() { stream?.cancel(); polling?.cancel(); mutable.update { it.copy(selectedJob = null) } }
    fun refresh() = viewModelScope.launch {
        val generation = scope
        try {
            val c = async { api.request<Capabilities>("/v1/capabilities") }; val p = async { api.request<ProjectList>("/v1/projects") }; val j = async { api.request<JobList>("/v1/jobs") }; val w = async { api.request<Credits>("/v1/billing/credits") }
            val results = arrayOf(c.await(), p.await(), j.await(), w.await()); if (generation != scope) return@launch
            val capabilities = (results[0] as Capabilities).capabilities; val projects = (results[1] as ProjectList).items
            mutable.update { it.copy(capabilities = capabilities, projects = projects, jobs = (results[2] as JobList).items, wallet = results[3] as Credits, projectID = it.projectID.ifEmpty { projects.firstOrNull()?.id.orEmpty() }, capabilityID = if (capabilities.any { c -> c.id == it.capabilityID }) it.capabilityID else capabilities.firstOrNull()?.id.orEmpty()) }
        } catch (error: Exception) { if (scope == generation) failure(error) }
    }
    fun createProject(name: String) = viewModelScope.launch { try { createProjectAwait(name) } catch (error: Exception) { failure(error) } }
    private suspend fun createProjectAwait(name: String): String {
        val project: Project = api.request("/v1/projects", "POST", api.json.encodeToString(ProjectCreate(name.trim())))
        mutable.update { it.copy(projects = listOf(project) + it.projects, projectID = project.id) }; return project.id
    }
    fun review() = viewModelScope.launch {
        val s = mutable.value; if (!s.canCreate || s.prompt.isBlank()) return@launch; mutable.update { it.copy(busy = true) }
        try { val project = s.projectID.ifEmpty { createProjectAwait(s.prompt.take(60)) }; val quote: Quote = api.request("/v1/quotes", "POST", api.json.encodeToString(QuoteRequest(project, s.capabilityID, JobInput(s.prompt, s.assets.map { it.id }), emptyMap(), null))); key = UUID.randomUUID().toString(); mutable.update { it.copy(quote = quote, busy = false) } } catch (error: Exception) { failure(error) }
    }
    fun submit() = viewModelScope.launch {
        val s = mutable.value; val quote = s.quote ?: return@launch
        if (ClientRules.quoteExpired(quote.expires_at)) { mutable.update { it.copy(error = "This quote expired. Review again.") }; return@launch }
        s.session?.let { vault.put("pending:${it.user.id}:${s.workspaceID}", "${quote.id}|$key") }
        submitPending(quote.id, key)
    }
    private suspend fun submitPending(quoteID: String, idempotency: String) {
        mutable.update { it.copy(busy = true) }
        try { val job: Job = api.request("/v1/jobs", "POST", api.json.encodeToString(JobCreate(quoteID)), idempotency); val s = mutable.value; s.session?.let { vault.put("pending:${it.user.id}:${s.workspaceID}", null) }; mutable.update { it.copy(quote = null, selectedJob = job, busy = false, jobs = listOf(job) + it.jobs.filter { j -> j.id != job.id }) }; observe(job.id) } catch (error: Exception) { failure(error) }
    }
    fun observe(id: String) = viewModelScope.launch {
        stream?.cancel(); polling?.cancel(); val generation = scope
        try {
            val job: Job = api.request("/v1/jobs/$id"); if (generation != scope) return@launch
            mutable.update { it.copy(selectedJob = job, connectionMessage = "") }
            if (ClientRules.terminal(job.state)) { val credits: Credits = api.request("/v1/billing/credits"); mutable.update { it.copy(wallet = credits, cancellationPending = false) }; return@launch }
            stream = viewModelScope.launch {
                try { api.stream(job, job.event_cursor) { event -> if (generation == scope) mutable.update { state -> val current = state.selectedJob; if (current == null || !ClientRules.acceptEvent(current, event)) state else state.copy(selectedJob = current.copy(output_text = current.output_text + if (event.type == "token") (event.data["token"] ?: event.data["delta"] ?: event.data["text"])?.jsonPrimitive?.content.orEmpty() else "", event_cursor = event.id)) } } } catch (error: Exception) { if (error !is CancellationException && generation == scope) mutable.update { it.copy(connectionMessage = "Live updates paused. Recovering from job status.") } }
            }
            polling = viewModelScope.launch {
                while (isActive && generation == scope) {
                    delay(1500)
                    try { val next: Job = api.request("/v1/jobs/$id"); if (generation != scope) break; mutable.update { it.copy(selectedJob = next, jobs = listOf(next) + it.jobs.filter { j -> j.id != id }) }; if (ClientRules.terminal(next.state)) { stream?.cancel(); val credits: Credits = api.request("/v1/billing/credits"); mutable.update { it.copy(wallet = credits, cancellationPending = false) }; break } } catch (error: Exception) { failure(error); break }
                }
            }
        } catch (error: Exception) { failure(error) }
    }
    fun cancel() = viewModelScope.launch {
        val job = mutable.value.selectedJob ?: return@launch; mutable.update { it.copy(cancellationPending = true) }
        try { val action = if (job.mode == "text") "stop" else "cancel"; val result: Job = api.request("/v1/jobs/${job.id}/$action", "POST", "{}"); mutable.update { it.copy(selectedJob = result) }; observe(job.id) } catch (error: Exception) { failure(error); mutable.update { it.copy(cancellationPending = false) } }
    }
    fun logout() = viewModelScope.launch {
        try { api.request<kotlinx.serialization.json.JsonObject>("/v1/auth/logout", "POST", "{}"); stream?.cancel(); polling?.cancel(); scope = UUID.randomUUID().toString(); api.token = ""; vault.put("session", null); mutable.value = StudioState() } catch (error: Exception) { failure(error) }
    }
    fun deleteAccount() = viewModelScope.launch {
        try { api.request<kotlinx.serialization.json.JsonObject>("/v1/account", "DELETE"); stream?.cancel(); polling?.cancel(); scope = UUID.randomUUID().toString(); api.token = ""; vault.put("session", null); mutable.value = StudioState() } catch (error: Exception) { failure(error) }
    }
    fun deepLink(raw: String) { ClientRules.safeDeepLink(raw)?.let { if (mutable.value.session != null) observe(it.second) else vault.put("pending_link", raw) } }
    fun notifyError(message: String) { mutable.update { it.copy(error = message) } }
    fun upload(uri: android.net.Uri) = viewModelScope.launch {
        val initial = mutable.value; val user = initial.session?.user?.id ?: return@launch; val generation = scope
        try {
            val project = initial.projectID.ifEmpty { createProjectAwait("Untitled creation") }
            val resolver = getApplication<Application>().contentResolver
            var filename = "upload"
            resolver.query(uri, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor -> if (cursor.moveToFirst()) filename = cursor.getString(0) }
            val request = androidx.work.OneTimeWorkRequestBuilder<AssetUploadWorker>().setInputData(androidx.work.workDataOf("uri" to uri.toString(), "workspace_id" to initial.workspaceID, "project_id" to project, "user_id" to user, "filename" to filename)).setConstraints(androidx.work.Constraints.Builder().setRequiredNetworkType(androidx.work.NetworkType.CONNECTED).build()).setBackoffCriteria(androidx.work.BackoffPolicy.EXPONENTIAL, 15, java.util.concurrent.TimeUnit.SECONDS).build()
            val manager = androidx.work.WorkManager.getInstance(getApplication<Application>())
            manager.enqueueUniqueWork("upload:${initial.workspaceID}:${request.id}", androidx.work.ExistingWorkPolicy.KEEP, request)
            mutable.update { it.copy(uploadStatus = "Upload queued", quote = null) }
            manager.getWorkInfoByIdFlow(request.id).collect { info ->
                if (generation != scope) return@collect
                if (info?.state == androidx.work.WorkInfo.State.SUCCEEDED) {
                    val asset = api.json.decodeFromString<Asset>(info.outputData.getString("asset") ?: return@collect)
                    mutable.update { it.copy(assets = it.assets.filter { a -> a.id != asset.id } + asset, uploadStatus = "") }
                } else if (info?.state == androidx.work.WorkInfo.State.FAILED) mutable.update { it.copy(uploadStatus = "", error = info.outputData.getString("error") ?: "Upload failed. Retry this file.") }
                else mutable.update { it.copy(uploadStatus = info?.progress?.getString("status") ?: "Upload queued") }
            }
        } catch (error: Exception) { failure(error); mutable.update { it.copy(uploadStatus = "") } }
    }
    suspend fun download(manifest: ArtifactManifest, context: android.content.Context) {
        try {
            val link: AssetDownload = api.request("/v1/assets/${manifest.asset_id}/download")
            val file = withContext(Dispatchers.IO) {
                val folder = java.io.File(context.cacheDir, "exports").apply { mkdirs() }
                val extension = when (manifest.mime_type) { "video/mp4" -> "mp4"; "audio/wav" -> "wav"; "audio/mpeg" -> "mp3"; else -> "bin" }
                val output = java.io.File(folder, "${manifest.asset_id}.$extension")
                java.net.URL(link.url).openStream().use { input -> output.outputStream().use { input.copyTo(it) } }; output
            }
            val uri = androidx.core.content.FileProvider.getUriForFile(context, "${BuildConfig.APPLICATION_ID}.files", file)
            context.startActivity(android.content.Intent.createChooser(android.content.Intent(android.content.Intent.ACTION_SEND).setType(manifest.mime_type).putExtra(android.content.Intent.EXTRA_STREAM, uri).addFlags(android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION), "Save or share creation"))
        } catch (error: Exception) { failure(error) }
    }

}
