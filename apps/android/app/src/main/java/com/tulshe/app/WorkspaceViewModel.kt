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
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.*
import kotlinx.serialization.json.jsonPrimitive
import java.util.UUID

@Serializable
data class NativeDraftState(val prompt: String, val modeGroup: String = "text", val difficulty: String = "standard", val capabilityID: String = "auto", val parameters: Map<String, kotlinx.serialization.json.JsonElement> = emptyMap(), val projectID:String="", val assetIDs:List<String> = emptyList(),val lyrics:String="",val style:String="")
data class StudioState(
    val lyrics:String="",val style:String="",
    val session: SessionSnapshot? = null, val workspaceID: String = "", val catalog: Capabilities? = null,
    val projects: List<Project> = emptyList(), val capabilities: List<Capability> = emptyList(), val jobs: List<Job> = emptyList(), val wallet: Credits? = null,
    val projectID: String = "", val capabilityID: String = "auto", val modeGroup: String = "text", val difficulty: String = "standard", val prompt: String = "",
    val parameters: Map<String, kotlinx.serialization.json.JsonElement> = emptyMap(), val quote: Quote? = null, val providerConsent: Boolean = false, val inlineNotice: String = "", val submissionAttempted: Boolean = false,
    val selectedJob: Job? = null, val busy: Boolean = false, val error: String? = null, val connectionMessage: String = "", val cancellationPending: Boolean = false,
    val pendingUploads: List<PendingUpload> = emptyList(), val unavailableAssetIDs: List<String> = emptyList(), val assets: List<Asset> = emptyList(), val uploadStatus: String = ""
) {
    val workspace get() = session?.workspaces?.find { it.id == workspaceID }
    val canCreate get() = workspace?.role in setOf("owner", "admin", "editor")
    val preview get() = NativeCreateRules.preview(catalog, modeGroup, difficulty, capabilityID)
    val shownTerms get() = quote?.let(CreateTerms::from) ?: preview.terms
    val shownModel get() = capabilities.find { it.id == shownTerms?.capabilityID }?.name ?: shownTerms?.modelID ?: "Checking available models"
    val hasConsent get() = preview.capability?.external != true || providerConsent && NativeCreateRules.providerTermsReady(preview.capability)
    val hasFunds get() = submissionAttempted || shownTerms?.let { (if (preview.capability?.external == true) wallet?.paid_credits ?: 0 else wallet?.available_credits ?: 0) >= it.maxCredits } == true
    val inputError get() = if(assets.any{it.project_id!=projectID}) "An attachment belongs to a different project. Return to its project or remove it." else GenerationSettings.error(preview.capability, parameters) ?: if (modeGroup == "image") GenerationSettings.imageInputError(preview.capability, assets) else null
    val canGenerate get() = !busy && if (submissionAttempted) session != null else canCreate && prompt.isNotBlank() && assets.all { it.state == "ready" } && unavailableAssetIDs.isEmpty() && uploadStatus.isEmpty() && preview.available && hasConsent && hasFunds && inputError == null
}
class WorkspaceViewModel(application: Application) : AndroidViewModel(application) {
    val vault = SecureVault(application)
    val api = TulsheAPI(vault)
    private val mutable = MutableStateFlow(StudioState())
    val state = mutable.asStateFlow()
    private var scope = UUID.randomUUID().toString()
    private var stream: CoroutineJob? = null
    private var polling: CoroutineJob? = null
    private var assetPolling:CoroutineJob?=null
    private var key = ""
    private var pendingQuoteID: String? = null
    private var revision = 0
    init { viewModelScope.launch { if (api.token.isNotEmpty()) try { val session: SessionSnapshot = api.request("/v1/me"); mutable.update { it.copy(session = session) }; session.workspaces.firstOrNull()?.id?.let { switchWorkspace(it) } } catch (error: Exception) { failure(error) } } }
    private fun failure(error: Exception) {
        if (error is CancellationException) return
        if(error is ApiFailure&&error.code=="workspace_access_removed"){val session=mutable.value.session;scope=UUID.randomUUID().toString();stream?.cancel();polling?.cancel();api.workspaceID="";mutable.value=StudioState(session=session,error="Workspace access was removed. Choose another workspace.");viewModelScope.launch{try{reloadIdentity();mutable.value.session?.workspaces?.firstOrNull()?.id?.let{switchWorkspace(it)}}catch(error:Exception){failure(error)}};return}
        if (error is ApiFailure && error.status == 401) { scope = UUID.randomUUID().toString(); stream?.cancel(); polling?.cancel(); PushPreferences.session(getApplication<Application>(),null,"");vault.put("session", null); mutable.value = StudioState(error = "Your session ended. Sign in to continue."); return }
        mutable.update { it.copy(error = error.message ?: "Something interrupted this request.", busy = false) }
    }
    fun handleError(error:Exception)=failure(error)
    fun dismissError() { mutable.update { it.copy(error = null) } }
    fun login(userID: String) = viewModelScope.launch {
        if (!BuildConfig.DEBUG) return@launch
        mutable.update { it.copy(busy = true) }
        try { val session: Session = api.request("/v1/auth/dev-session", "POST", api.json.encodeToString(DevSessionRequest(userID))); api.token = session.token; vault.put("session", session.token); mutable.update { it.copy(session = SessionSnapshot(session.user, session.csrf_token, session.workspaces), busy = false) }; session.workspaces.firstOrNull()?.id?.let { switchWorkspace(it) } } catch (error: Exception) { failure(error) }
    }
    private fun saveDraft() {
        val s = mutable.value; val user = s.session?.user?.id ?: return
        if (s.workspaceID.isNotEmpty()) vault.put(ClientRules.draftKey(user, s.workspaceID), api.json.encodeToString(NativeDraftState(s.prompt, s.modeGroup, s.difficulty, s.capabilityID, s.parameters,s.projectID,s.assets.map{it.id}+s.unavailableAssetIDs,s.lyrics,s.style)))
    }
    fun switchWorkspace(id: String):CoroutineJob = viewModelScope.launch {
        val old = mutable.value; if (old.session?.workspaces?.none { it.id == id } != false) return@launch
        PushPreferences.session(getApplication<Application>(),old.session.user.id,api.token,old.session.workspaces.map{it.id})
        saveDraft(); pendingQuoteID = null; key = ""; scope = UUID.randomUUID().toString(); revision += 1; stream?.cancel(); polling?.cancel();assetPolling?.cancel(); api.workspaceID = id
        val saved = vault.get(ClientRules.draftKey(old.session.user.id, id)).orEmpty()
        val draft = runCatching { api.json.decodeFromString<NativeDraftState>(saved) }.getOrElse { NativeDraftState(saved) }
        mutable.value = StudioState(session = old.session, workspaceID = id, prompt = draft.prompt, modeGroup = draft.modeGroup, difficulty = draft.difficulty, capabilityID = draft.capabilityID, parameters = draft.parameters,projectID=draft.projectID,lyrics=draft.lyrics,style=draft.style)
        val generation=scope
        refresh().join()
        if(scope!=generation||mutable.value.session==null)return@launch
        val restored=mutableListOf<Asset>();val missing=mutableListOf<String>()
        for(id in draft.assetIDs.take(20))try{restored.add(api.request("/v1/assets/$id"))}catch(_:Exception){missing.add(id)}
        if(scope==generation){mutable.update{it.copy(assets=restored,unavailableAssetIDs=missing)};try{restoreUploadReferences(generation)}catch(error:Exception){if(error is CancellationException)throw error;failure(error)};startAssetPolling()}
        vault.get("pending_push")?.let{raw->vault.put("pending_push",null);runCatching{api.json.decodeFromString<JobPushTarget>(raw)}.getOrNull()?.let(::openPushTarget)}
        vault.get("pending_link")?.let { raw -> vault.put("pending_link", null); deepLink(raw) }
        val pending = vault.get("pending:${old.session.user.id}:$id")?.split('|')
        if (pending?.size == 2) { key = pending[1]; pendingQuoteID = pending[0]; mutable.update { it.copy(submissionAttempted = true, inlineNotice = "Recovering the previous creation with its original quote.") }; submitPending(pending[0], pending[1]) }
    }
    private fun edit(transform: (StudioState) -> StudioState) {
        if (mutable.value.busy || mutable.value.submissionAttempted) return
        revision += 1; key = ""; mutable.update { transform(it).copy(quote = null, inlineNotice = "", submissionAttempted = false) }; saveDraft()
    }
    fun editPrompt(text: String) = edit { it.copy(prompt = text) }
    fun selectGroup(group: String) { if (group in CreateChoices.groups) edit { it.copy(modeGroup = group, capabilityID = "auto", providerConsent = false, parameters = emptyMap()) } }
    fun selectDifficulty(difficulty: String) { if (difficulty in CreateChoices.difficulties) edit { it.copy(difficulty = difficulty) } }
    fun selectCapability(id: String) = edit { it.copy(capabilityID = id, providerConsent = false, parameters = emptyMap()) }
    fun parameter(name: String, value: kotlinx.serialization.json.JsonElement) = edit { it.copy(parameters = it.parameters + (name to value)) }
    fun removeAsset(id: String) { if(mutable.value.assets.find{it.id==id}?.state=="uploading")abortUpload(id)else edit { it.copy(assets = it.assets.filter { asset -> asset.id != id }) } }
    fun removeMissingAsset(id:String)=edit{it.copy(unavailableAssetIDs=it.unavailableAssetIDs.filter{item->item!=id})}
    fun selectProject(id: String) = edit { it.copy(projectID = id) }
    fun lyrics(value:String)=edit{it.copy(lyrics=value.take(8000))}
    fun style(value:String)=edit{it.copy(style=value.take(500))}
    fun consent(accepted: Boolean) = edit { it.copy(providerConsent = accepted) }
    fun closeJob() { stream?.cancel(); polling?.cancel(); mutable.update { it.copy(selectedJob = null) } }
    fun refresh() = viewModelScope.launch {
        val generation = scope
        try {
            val c = async { api.request<Capabilities>("/v1/capabilities") }; val p = async { api.allProjects() }; val j = async { api.allJobs() }; val w = async { api.request<Credits>("/v1/billing/credits") };val uploads=async{api.request<PendingUploadList>("/v1/assets/uploads")}
            val results = arrayOf(c.await(), p.await(), j.await(), w.await(),uploads.await()); if (generation != scope) return@launch
            val catalog = results[0] as Capabilities; val projects = (results[1] as ProjectList).items
            mutable.update { it.copy(catalog = catalog, capabilities = catalog.capabilities, projects = projects, jobs = (results[2] as JobList).items, wallet = results[3] as Credits,pendingUploads=(results[4] as PendingUploadList).items, projectID = it.projectID.ifEmpty { projects.firstOrNull{it.is_archived!=true}?.id.orEmpty() }) }
            val updates=mutable.value.assets.filter{it.state in setOf("uploading","scanning")}.map{asset->async{runCatching{api.request<Asset>("/v1/assets/${asset.id}")}.getOrNull()}}.mapNotNull{it.await()}
            if(generation==scope)mutable.update{current->current.copy(assets=current.assets.map{old->updates.find{it.id==old.id}?:old})}
            startAssetPolling()
            // Preserve explicit IDs even when unavailable; never silently replace a selection.
        } catch (error: Exception) { if (scope == generation) failure(error) }
    }
    private suspend fun restoreUploadReferences(generation:String){
        val current=mutable.value;val user=current.session?.user?.id?:return
        val manager=androidx.work.WorkManager.getInstance(getApplication<Application>())
        val work=withContext(Dispatchers.IO){manager.getWorkInfosByTag("tulshe:uploads:$user:${current.workspaceID}").get()}
        for(info in work){if(generation!=scope)return;val checkpoint="upload-seen:$user:${current.workspaceID}:${info.id}";if(vault.get(checkpoint)!=null||info.state==androidx.work.WorkInfo.State.CANCELLED)continue
            val asset=if(info.state==androidx.work.WorkInfo.State.SUCCEEDED)info.outputData.getString("asset")?.let{runCatching{api.json.decodeFromString<Asset>(it)}.getOrNull()} else info.progress.getString("asset_id")?.let{id->runCatching{api.request<Asset>("/v1/assets/$id")}.getOrNull()}
            if(asset!=null&&asset.project_id==mutable.value.projectID&&generation==scope){mutable.update{it.copy(assets=it.assets.filter{old->old.id!=asset.id}+asset)};saveDraft();if(info.state==androidx.work.WorkInfo.State.SUCCEEDED)vault.put(checkpoint,"true")}
        }
    }
    private fun startAssetPolling(){if(assetPolling?.isActive==true||mutable.value.assets.none{it.state in setOf("uploading","scanning")})return;val generation=scope;assetPolling=viewModelScope.launch{while(generation==scope&&mutable.value.session!=null&&mutable.value.assets.any{it.state in setOf("uploading","scanning")}){delay(2000);val values=mutable.value.assets.filter{it.state in setOf("uploading","scanning")}.mapNotNull{asset->try{api.request<Asset>("/v1/assets/${asset.id}")}catch(error:Exception){if(error is ApiFailure&&error.status==401)failure(error);null}};if(generation==scope)mutable.update{current->current.copy(assets=current.assets.map{old->values.find{it.id==old.id}?:old})}}}}
    fun createProject(name: String) = viewModelScope.launch { try { createProjectAwait(name) } catch (error: Exception) { failure(error) } }
    private suspend fun createProjectAwait(name: String): String {
        val generation = scope
        val project: Project = api.request("/v1/projects", "POST", api.json.encodeToString(ProjectCreate(name.trim())))
        if (generation != scope) throw CancellationException("Workspace changed")
        mutable.update { it.copy(projects = listOf(project) + it.projects, projectID = project.id) }; saveDraft(); return project.id
    }
    fun generate() = viewModelScope.launch {
        val s = mutable.value
        if (!s.canGenerate) return@launch
        // Existing admitted intent is reconciled before consulting a fresh catalog or draft.
        if (s.submissionAttempted) { pendingQuoteID?.let { submitPending(it, key) }; return@launch }
        val shown = s.shownTerms ?: return@launch
        val generation = scope; val inputRevision = revision; mutable.update { it.copy(busy = true, error = null) }
        if (s.quote != null && !ClientRules.quoteExpired(s.quote.expires_at)) { submitPrepared(s.quote); return@launch }
        val refreshing = s.quote != null
        try {
            val project = s.projectID.ifEmpty { createProjectAwait(s.prompt.take(60)) }
            if (generation != scope || revision != inputRevision) return@launch
            val capability = s.preview.capability
            val consent = if (capability?.external == true) Consent(accepted = s.providerConsent, provider = capability.provider.orEmpty(), region = NativeCreateRules.providerField(capability, "region"), retention_policy = NativeCreateRules.providerField(capability, "retention"), policy_version = NativeCreateRules.providerField(capability, "policy_version"), accepted_at = java.time.Instant.now().toString()) else null
            val request = QuoteRequest(project_id = project, capability_id = s.capabilityID, mode_group = s.modeGroup, task_type = if (s.capabilityID == "auto") CreateChoices.task(s.modeGroup) else capability?.let(CreateChoices::taskFor), difficulty = s.difficulty, selection = if (s.capabilityID == "auto") "auto" else "explicit", input = JobInput(prompt=s.prompt,asset_ids=s.assets.map { it.id },lyrics=s.lyrics.takeIf{capability?.inputs?.contains("lyrics")==true},style=s.style.takeIf{capability?.inputs?.contains("style")==true}), parameters = s.parameters, consent = consent)
            val quote: Quote = api.request("/v1/quotes", "POST", api.json.encodeToString(request))
            if (generation != scope || revision != inputRevision) return@launch
            if (s.capabilityID != "auto" && (quote.capability_id != s.capabilityID || quote.model_id != shown.modelID)) { mutable.update { it.copy(inlineNotice = "The selected model is unavailable. Choose a model explicitly; no job was submitted.", busy = false) }; return@launch }
            if (capability?.external == true && !shown.matches(quote)) { mutable.update { it.copy(providerConsent = false, inlineNotice = "Provider terms changed. Accept the updated inline provider scope before creating.", busy = false) }; refresh(); return@launch }
            key = UUID.randomUUID().toString(); mutable.update { it.copy(quote = quote, submissionAttempted = false) }
            if (refreshing || !shown.matches(quote)) { mutable.update { it.copy(busy = false, inlineNotice = if (refreshing) "The previous price expired. Current terms are shown below. Tap Create to use them." else "The model or terms changed. Current terms are shown below. Tap Create to use them.") }; return@launch }
            submitPrepared(quote)
        } catch (error: Exception) { if (scope == generation) failure(error) }
        finally { if (scope == generation) mutable.update { it.copy(busy = false) } }
    }
    private suspend fun submitPrepared(quote: Quote) {
        if (ClientRules.quoteExpired(quote.expires_at)) { mutable.update { it.copy(busy = false, inlineNotice = "The price expired. Tap Create to refresh the inline terms.") }; return }
        val s = mutable.value
        s.session?.let { vault.put("pending:${it.user.id}:${s.workspaceID}", "${quote.id}|$key") }
        pendingQuoteID = quote.id; mutable.update { it.copy(submissionAttempted = true) }; submitPending(quote.id, key)
    }
    private suspend fun submitPending(quoteID: String, idempotency: String) {
        val generation = scope; mutable.update { it.copy(busy = true) }
        try {
            val job: Job = api.request("/v1/jobs", "POST", api.json.encodeToString(JobCreate(quoteID)), idempotency)
            if (generation != scope) return
            val s = mutable.value; s.session?.let { vault.put("pending:${it.user.id}:${s.workspaceID}", null) }; pendingQuoteID = null
            mutable.update { it.copy(quote = null, selectedJob = job, busy = false, submissionAttempted = false, inlineNotice = "", jobs = listOf(job) + it.jobs.filter { j -> j.id != job.id }) }; observe(job.id)
        } catch (error: Exception) {
            if (generation != scope) return
            if (error is ApiFailure && error.code == "stale_quote") {
                val s = mutable.value; s.session?.let { vault.put("pending:${it.user.id}:${s.workspaceID}", null) }; key = ""; pendingQuoteID = null
                mutable.update { it.copy(quote = null, submissionAttempted = false, busy = false, inlineNotice = "The previous price expired. Check the current model and maximum credits, then tap Create again.") }; refresh()
            } else failure(error)
        }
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
    fun endSession(){PushPreferences.session(getApplication<Application>(),null,"");stream?.cancel();polling?.cancel();assetPolling?.cancel();scope=UUID.randomUUID().toString();api.token="";vault.put("session",null);mutable.value=StudioState()}
    fun logout()=viewModelScope.launch{val retiring=TulsheAPI(vault);retiring.workspaceID=api.workspaceID;endSession();try{retiring.request<kotlinx.serialization.json.JsonObject>("/v1/auth/logout","POST","{}")}catch(_:Exception){/* Local signout and durable push revocation already completed. */}}

    fun deleteAccount() = viewModelScope.launch {
        try { api.request<kotlinx.serialization.json.JsonObject>("/v1/account", "DELETE"); endSession() } catch (error: Exception) { failure(error) }
    }
    fun deepLink(raw:String){JobPushRules.parseLink(raw)?.let{openPushTarget(it);return};val uri=android.net.Uri.parse(raw);if(uri.scheme=="tulshe"&&uri.host=="auth"){viewModelScope.launch{try{val (purpose,payload)=IdentityBrowser(vault).consume(uri,api);if(purpose=="sign_in"){val value=api.request<Session>("/v1/auth/oidc/exchange","POST",payload.toString());acceptIdentity(value)}else{api.request<kotlinx.serialization.json.JsonObject>(if(purpose=="link")"/v1/auth/oidc/link" else "/v1/auth/step-up/oidc","POST",payload.toString());reloadIdentity();notifyError(if(purpose=="link")"Identity linked." else "Identity verified. Repeat the sensitive action.")}}catch(error:Exception){failure(error)}};return};ClientRules.safeDeepLink(raw)?.let{if(mutable.value.session!=null)observe(it.second) else vault.put("pending_link",raw)}}
    suspend fun acceptIdentity(value:Session){api.token=value.token;vault.put("session",value.token);mutable.update{it.copy(session=SessionSnapshot(value.user,value.csrf_token,value.workspaces),busy=false)};value.workspaces.firstOrNull()?.id?.let{switchWorkspace(it).join()}}
    suspend fun reloadIdentity(){val value=api.request<SessionSnapshot>("/v1/me");mutable.update{it.copy(session=value)};PushPreferences.session(getApplication<Application>(),value.user.id,api.token,value.workspaces.map{it.id})}
    fun identity(activity:android.app.Activity,purpose:String)=viewModelScope.launch{try{val config=api.request<kotlinx.serialization.json.JsonObject>("/v1/auth/config");val platform=config["platforms"]?.jsonObject?.get("android")?.jsonObject?:throw IllegalStateException("A registered Android identity provider is unavailable.");check(config["oidc_enabled"]?.jsonPrimitive?.booleanOrNull==true);IdentityBrowser(vault).launch(activity,platform.getValue("authorization_endpoint").jsonPrimitive.content,platform.getValue("client_id").jsonPrimitive.content,platform.getValue("redirect_uri").jsonPrimitive.content,platform.getValue("scope").jsonPrimitive.content,purpose,api.token)}catch(error:Exception){failure(error)}}

    fun openPushTarget(target:JobPushTarget):CoroutineJob=viewModelScope.launch{
        val session=mutable.value.session
        if(session==null){vault.put("pending_push",api.json.encodeToString(target));return@launch}
        if(session.user.id!=target.expected_user_id||session.workspaces.none{it.id==target.workspace_id}){notifyError("This notification is unavailable for the signed-in account.");return@launch}
        if(mutable.value.workspaceID!=target.workspace_id)switchWorkspace(target.workspace_id).join()
        if(mutable.value.session?.user?.id==target.expected_user_id&&mutable.value.workspaceID==target.workspace_id)observe(target.job_id)
    }
    fun notifyError(message: String) { mutable.update { it.copy(error = message) } }
    fun upload(uri: android.net.Uri,resumeAssetID:String?=null) = viewModelScope.launch {
        val initial = mutable.value; val user = initial.session?.user?.id ?: return@launch; val generation = scope
        try {
            val limits = initial.catalog?.uploads ?: throw IllegalStateException("Upload settings are loading. Try again shortly.")
            val project = initial.projectID.ifEmpty { createProjectAwait("Untitled creation") }
            val resolver = getApplication<Application>().contentResolver
            var filename = "upload"
            resolver.query(uri, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor -> if (cursor.moveToFirst()) filename = cursor.getString(0) }
            val request = androidx.work.OneTimeWorkRequestBuilder<AssetUploadWorker>().setInputData(androidx.work.workDataOf("uri" to uri.toString(), "workspace_id" to initial.workspaceID, "project_id" to project, "user_id" to user, "filename" to filename, "max_size_bytes" to limits.max_size_bytes, "allowed_mime_types" to limits.allowed_mime_types.toTypedArray(),"resume_asset_id" to resumeAssetID)).addTag("tulshe:uploads:$user:${initial.workspaceID}").setConstraints(androidx.work.Constraints.Builder().setRequiredNetworkType(androidx.work.NetworkType.CONNECTED).build()).setBackoffCriteria(androidx.work.BackoffPolicy.EXPONENTIAL, 15, java.util.concurrent.TimeUnit.SECONDS).build()
            val manager = androidx.work.WorkManager.getInstance(getApplication<Application>())
            manager.enqueueUniqueWork("upload:${initial.workspaceID}:${request.id}", androidx.work.ExistingWorkPolicy.KEEP, request)
            mutable.update { it.copy(uploadStatus = "Upload queued", quote = null) }
            manager.getWorkInfoByIdFlow(request.id).collect { info ->
                if (generation != scope) return@collect
                if (info?.state == androidx.work.WorkInfo.State.SUCCEEDED) {
                    val asset = api.json.decodeFromString<Asset>(info.outputData.getString("asset") ?: return@collect)
                    revision += 1; mutable.update { it.copy(assets = it.assets.filter { a -> a.id != asset.id } + asset, uploadStatus = "", quote = null, inlineNotice = "") };vault.put("upload-seen:$user:${initial.workspaceID}:${request.id}","true");saveDraft();refresh()
                } else if (info?.state == androidx.work.WorkInfo.State.FAILED) mutable.update { it.copy(uploadStatus = "", error = info.outputData.getString("error") ?: "Upload failed. Retry this file.") }
                else if(info?.state==androidx.work.WorkInfo.State.CANCELLED){val cancelledID=info.progress.getString("asset_id");mutable.update{it.copy(uploadStatus="",assets=it.assets.filter{asset->asset.id!=cancelledID})};saveDraft();refresh()}
                else {mutable.update { it.copy(uploadStatus = info?.progress?.getString("status") ?: "Upload queued") }
                    val assetID=info?.progress?.getString("asset_id")
                    if(assetID!=null&&mutable.value.assets.none{it.id==assetID}){val asset:Asset=api.request("/v1/assets/$assetID");if(scope==generation){mutable.update{it.copy(assets=it.assets+asset)};saveDraft()}}
                }
            }
        } catch (error: Exception) { if(generation==scope){failure(error); mutable.update { it.copy(uploadStatus = "") }} }
    }
    fun abortUpload(id:String)=viewModelScope.launch{
        val initial=mutable.value
        try{
            val manager=androidx.work.WorkManager.getInstance(getApplication<Application>())
            val jobs=withContext(Dispatchers.IO){manager.getWorkInfosByTag("tulshe:uploads:${initial.session?.user?.id}:${initial.workspaceID}").get()}
            jobs.filter{it.progress.getString("asset_id")==id}.forEach{manager.cancelWorkById(it.id)}
            api.request<AbortUpload>("/v1/assets/$id/abort","POST","{}")
            edit{it.copy(assets=it.assets.filter{asset->asset.id!=id},pendingUploads=it.pendingUploads.filter{upload->upload.asset.id!=id},uploadStatus="")};refresh()
        }catch(error:Exception){failure(error)}
    }
    suspend fun download(manifest:ArtifactManifest,context:android.content.Context)=downloadAsset(manifest.asset_id,manifest.mime_type,context)
    suspend fun downloadAsset(assetID:String,mime:String,context:android.content.Context){
        val generation=scope
        try{val link=api.request<AssetDownload>("/v1/assets/$assetID/download");val file=withContext(Dispatchers.IO){val folder=java.io.File(context.cacheDir,"exports").apply{mkdirs()};val extension=when(mime){"image/png"->"png";"image/jpeg"->"jpg";"video/mp4"->"mp4";"audio/wav"->"wav";"audio/mpeg"->"mp3";"text/html"->"html";"text/markdown"->"md";"application/pdf"->"pdf";"text/plain"->"txt";else->"bin"};val output=java.io.File(folder,"$assetID.$extension");val connection=java.net.URL(link.url).openConnection().apply{connectTimeout=15000;readTimeout=30000};connection.getInputStream().use{input->output.outputStream().use{out->val buffer=ByteArray(65536);var size=0L;while(true){val n=input.read(buffer);if(n<0)break;size+=n;check(size<=134217728){"Download exceeds the local file limit."};out.write(buffer,0,n)}}};output};if(generation!=scope)return;val uri=androidx.core.content.FileProvider.getUriForFile(context,"${BuildConfig.APPLICATION_ID}.files",file);context.startActivity(android.content.Intent.createChooser(android.content.Intent(android.content.Intent.ACTION_SEND).setType(mime).putExtra(android.content.Intent.EXTRA_STREAM,uri).addFlags(android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION),"Save or share creation"))}catch(error:Exception){if(generation==scope)failure(error)}
    }

}
