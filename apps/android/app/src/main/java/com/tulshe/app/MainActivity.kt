package com.tulshe.app

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.viewModels
import androidx.compose.foundation.background
import androidx.compose.foundation.Image
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.media3.common.MediaItem
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import com.tulshe.sdk.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.launch
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive
import java.time.Instant

private val Sage = Color(0xFF5F6E4D)
private val Paper = Color(0xFFF6F5F1)
private val Ink = Color(0xFF262923)
class MainActivity : ComponentActivity() {
    private val model: WorkspaceViewModel by viewModels()
    override fun onCreate(savedInstanceState: Bundle?) { super.onCreate(savedInstanceState); intent?.dataString?.let(model::deepLink); setContent { TulsheTheme { Studio(model) } } }
    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); intent.dataString?.let(model::deepLink) }
}
@Composable fun TulsheTheme(content: @Composable () -> Unit) { MaterialTheme(colorScheme = lightColorScheme(primary = Sage, onPrimary = Color.White, secondary = Sage, background = Paper, onBackground = Ink, surface = Paper, onSurface = Ink, surfaceVariant = Color(0xFFE8ECDD), onSurfaceVariant = Color(0xFF536144)), content = content) }
@OptIn(ExperimentalMaterial3Api::class)
@Composable fun Studio(model: WorkspaceViewModel) {
    val state by model.state.collectAsStateWithLifecycle()
    var section by rememberSaveable { mutableIntStateOf(0) }
    var source by remember { mutableStateOf<Source?>(null) }
    LaunchedEffect(state.session?.user?.id){section=0};LaunchedEffect(state.session?.user?.id,state.workspaceID){source=null}
    val lifecycle = LocalLifecycleOwner.current
    DisposableEffect(lifecycle, state.session?.user?.id) { val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_RESUME && state.session != null) { model.refresh();PushPreferences.foreground(model.getApplication()) } }; lifecycle.lifecycle.addObserver(observer); onDispose { lifecycle.lifecycle.removeObserver(observer) } }
    BoxWithConstraints(Modifier.fillMaxSize().background(Paper)) {
        val large = maxWidth >= 700.dp
        Row(Modifier.fillMaxSize()) {
            if (large && state.session != null) NavigationRail { Spacer(Modifier.height(20.dp)); Text("t.", fontFamily = FontFamily.Serif, fontSize = 30.sp); Spacer(Modifier.height(35.dp)); NavigationItems(section) { section = it } }
            Scaffold(Modifier.weight(1f), containerColor = Paper, topBar = {
                TopAppBar(title = { Text("tulshe.", fontFamily = FontFamily.Serif, fontSize = 28.sp) }, actions = { if (state.session != null) WorkspaceMenu(state, model) }, colors = TopAppBarDefaults.topAppBarColors(containerColor = Paper))
            }, bottomBar = { if (!large && state.session != null) NavigationBar(containerColor = Paper) { BottomItems(section) { section = it } } }) { inset ->
                if (state.session == null) SignIn(state, model, Modifier.padding(inset))
                else when (section) { 0 -> Create(state, model, Modifier.padding(inset)); 1 -> Projects(state, model, Modifier.padding(inset)); 2 -> Jobs(state, model, Modifier.padding(inset)); else -> AccountWorkspace(state, model, Modifier.padding(inset)) }
            }
        }
    }
    state.error?.let { AlertDialog(onDismissRequest = model::dismissError, title = { Text("A little interruption") }, text = { Text(it) }, confirmButton = { TextButton(onClick = model::dismissError) { Text("OK") } }) }
    state.selectedJob?.let { job -> ModalBottomSheet(onDismissRequest = model::closeJob) { JobResult(job, state, model, onSource = { source = it }) } }
    source?.let { evidence -> SourceDialog(evidence) { source = null } }
}
private val sections = listOf("Create", "Projects", "Jobs", "Account")
private val sectionIcons = listOf(Icons.Outlined.AutoAwesome, Icons.Outlined.FolderOpen, Icons.Outlined.ListAlt, Icons.Outlined.AccountCircle)
@Composable private fun ColumnScope.NavigationItems(selected: Int, onSelect: (Int) -> Unit) { sections.forEachIndexed { i, name -> NavigationRailItem(selected == i, { onSelect(i) }, modifier=Modifier.testTag("nav-"+name.lowercase()), icon = { Icon(sectionIcons[i], contentDescription = name) }, label = { Text(name) }) } }
@Composable private fun RowScope.BottomItems(selected: Int, onSelect: (Int) -> Unit) { sections.forEachIndexed { i, name -> NavigationBarItem(selected == i, { onSelect(i) }, modifier=Modifier.testTag("nav-"+name.lowercase()), icon = { Icon(sectionIcons[i], contentDescription = name) }, label = { Text(name) }) } }
@Composable private fun WorkspaceMenu(state: StudioState, model: WorkspaceViewModel) { var expanded by remember { mutableStateOf(false) }; Box { TextButton(onClick = { expanded = true }) { Text(state.workspace?.name ?: "Workspace"); Icon(Icons.Outlined.ExpandMore, contentDescription = "Switch workspace") }; DropdownMenu(expanded, { expanded = false }) { state.session?.workspaces?.forEach { workspace -> DropdownMenuItem(text = { Text(workspace.name) }, onClick = { expanded = false; model.switchWorkspace(workspace.id) }) } } } }
@Composable private fun SignIn(state: StudioState, model: WorkspaceViewModel, modifier: Modifier) {
    var fixtureAllowed by remember{mutableStateOf(false)}
    LaunchedEffect(Unit){runCatching{model.api.request<kotlinx.serialization.json.JsonObject>("/v1/auth/config")}.getOrNull()?.let{fixtureAllowed=(it["fixture_login_enabled"] as? JsonPrimitive)?.content=="true"}}
    Column(modifier.fillMaxSize().padding(28.dp), verticalArrangement = Arrangement.spacedBy(20.dp)) {
        Spacer(Modifier.weight(1f)); Icon(Icons.Outlined.AutoAwesome, contentDescription = null, tint = Sage, modifier = Modifier.size(42.dp)); Text("A little space\nfor big ideas.", fontFamily = FontFamily.Serif, fontSize = 43.sp, lineHeight = 49.sp, modifier = Modifier.semantics { heading() }); Text("Words, sound, moving images. A place to bring it all together.", style = MaterialTheme.typography.bodyLarge)
        RegisteredAndroidIdentity(model)
        if (BuildConfig.DEBUG&&fixtureAllowed) { Text("LOCAL DEVELOPMENT ACCOUNTS", style = MaterialTheme.typography.labelSmall); listOf("user_alice" to "Alice · Alpha Studio", "user_bob" to "Bob · Beta Studio", "user_viewer" to "Viewer · Alpha Studio").forEach { (id, name) -> Button(onClick = { model.login(id) }, enabled = !state.busy, modifier = Modifier.fillMaxWidth()) { Text(name) } } } else Text("Sign-in is unavailable until this build has a qualified identity provider.")
        Spacer(Modifier.weight(1f)); Text("Private by default. Excluded from model training.", style = MaterialTheme.typography.bodySmall)
    }
}
@Composable private fun PageHeading(eyebrow: String, title: String, subtitle: String) { Column(verticalArrangement = Arrangement.spacedBy(12.dp)) { Text(eyebrow, style = MaterialTheme.typography.labelSmall, color = Sage); Text(title, fontFamily = FontFamily.Serif, fontSize = 35.sp, lineHeight = 41.sp, modifier = Modifier.semantics { heading() }); Text(subtitle, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant) } }
@Composable private fun Create(state: StudioState, model: WorkspaceViewModel, modifier: Modifier) {
    var modelsExpanded by remember { mutableStateOf(false) }
    var projectsExpanded by remember { mutableStateOf(false) }
    val context = LocalContext.current
    var expectedUploadID by remember { mutableStateOf<String?>(null) }
    val editable = !state.busy && !state.submissionAttempted
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri -> uri?.let { context.contentResolver.takePersistableUriPermission(it, Intent.FLAG_GRANT_READ_URI_PERMISSION); model.upload(it,expectedUploadID);expectedUploadID=null } }
    LazyColumn(modifier.testTag("create-list").fillMaxSize().padding(horizontal = 24.dp), verticalArrangement = Arrangement.spacedBy(18.dp), contentPadding = PaddingValues(top = 20.dp, bottom = 35.dp)) {
        item { PageHeading("A LITTLE SPACE FOR BIG IDEAS", "What will you\nmake today?", "Choose a task, add an idea, and create.") }
        item { CreateMenu("Create", CreateChoices.groups[state.modeGroup].orEmpty(), CreateChoices.groups, editable, model::selectGroup) }
        item { CreateMenu("Task difficulty", CreateChoices.difficulties[state.difficulty].orEmpty(), CreateChoices.difficulties, editable, model::selectDifficulty) }
        state.catalog?.routing?.difficulty_levels?.find { it.id == state.difficulty }?.let { detail -> item { Text(detail.description, style = MaterialTheme.typography.bodySmall) } }
        item {
            Box {
                OutlinedButton(onClick = { modelsExpanded = true }, enabled = editable, modifier = Modifier.fillMaxWidth()) {
                    Icon(Icons.Outlined.AutoAwesome, null); Spacer(Modifier.width(10.dp)); Text("Model: ${if (state.capabilityID == "auto") "Auto" else state.capabilities.find { it.id == state.capabilityID }?.name ?: "Selected model unavailable"}"); Spacer(Modifier.weight(1f)); Icon(Icons.Outlined.ExpandMore, null)
                }
                DropdownMenu(modelsExpanded, { modelsExpanded = false }) {
                    DropdownMenuItem(text = { Text("Auto") }, onClick = { model.selectCapability("auto"); modelsExpanded = false })
                    state.capabilities.filter { CreateChoices.matchesGroup(it, state.modeGroup) }.forEach { capability ->
                        DropdownMenuItem(text = { Text(capability.name + if (capability.available == false || capability.readiness == "blocked") " · unavailable" else "") }, enabled = capability.available != false && capability.readiness != "blocked", onClick = { model.selectCapability(capability.id); modelsExpanded = false })
                    }
                }
            }
        }
        item { OutlinedTextField(value = state.prompt, onValueChange = model::editPrompt, label = { Text("Creation prompt") }, placeholder = { Text("A story, a song, a question. What’s on your mind?") }, minLines = 7, enabled = editable, modifier = Modifier.fillMaxWidth()) }
        if (state.modeGroup != "image" || GenerationSettings.supportsImageReferences(state.preview.capability)) item { Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) { TextButton(onClick = { picker.launch(arrayOf("text/plain", "image/*", "audio/*", "video/mp4")) }, enabled = editable && state.canCreate && state.uploadStatus.isEmpty()) { Icon(Icons.Outlined.AttachFile, null); Text("Attach file") }; Spacer(Modifier.weight(1f)); Text(state.uploadStatus, style = MaterialTheme.typography.bodySmall) } }
        if(state.preview.capability?.inputs?.contains("lyrics")==true)item{OutlinedTextField(state.lyrics,model::lyrics,label={Text("Lyrics(optional; blank creates instrumental)")},enabled=editable,modifier=Modifier.fillMaxWidth());Text(if(state.lyrics.isBlank())"Blank lyrics creates instrumental music." else "Your lyrics will be sent to this music model.",style=MaterialTheme.typography.bodySmall)}
        if(state.preview.capability?.inputs?.contains("style")==true)item{OutlinedTextField(state.style,model::style,label={Text("Musical style(optional)")},enabled=editable,modifier=Modifier.fillMaxWidth())}
        if(state.modeGroup=="music"&&(state.lyrics.isNotEmpty()||state.style.isNotEmpty())&&state.preview.capability?.inputs?.contains("lyrics")!=true&&state.preview.capability?.inputs?.contains("style")!=true)item{Text("This model uses your prompt. Saved lyrics/style are retained for compatible models and excluded here.",style=MaterialTheme.typography.bodySmall)}
        items(state.assets, key = { it.id }) { asset -> Row(verticalAlignment = Alignment.CenterVertically) { Text("${asset.filename} · ${asset.state}${asset.rejection_reason?.let{" · $it"}.orEmpty()}", style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f)); TextButton(onClick = { model.removeAsset(asset.id) }, enabled = editable) { Text("Remove") } } }
        items(state.unavailableAssetIDs,key={it}){id->Row{Text("A saved attachment is unavailable.",modifier=Modifier.weight(1f));TextButton(onClick={model.removeMissingAsset(id)},enabled=editable){Text("Remove")}}}
        items(state.pendingUploads,key={it.asset.id}){pending->Column{Text("${pending.asset.filename} · upload paused",style=MaterialTheme.typography.bodySmall);Row{TextButton(onClick={model.selectProject(pending.asset.project_id);expectedUploadID=pending.asset.id;picker.launch(arrayOf(pending.asset.mime_type))},enabled=editable&&state.canCreate){Text("Choose original file to resume")};TextButton(onClick={model.abortUpload(pending.asset.id)},enabled=editable&&state.canCreate){Text("Cancel upload")}}}}
        if (GenerationSettings.controls(state.preview.capability).isNotEmpty()) item { NativeGenerationSettings(state, model, editable) }
        state.inputError?.let { error -> item { Text(error, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) } }
        if (state.projects.isNotEmpty()) item {
            Box {
                TextButton(onClick = { projectsExpanded = true }, enabled = editable) { Icon(Icons.Outlined.FolderOpen, null); Spacer(Modifier.width(8.dp)); Text(state.projects.find { it.id == state.projectID }?.name ?: "New project") }
                DropdownMenu(projectsExpanded, { projectsExpanded = false }) { state.projects.filter{it.is_archived!=true}.forEach { project -> DropdownMenuItem(text = { Text(project.name) }, onClick = { model.selectProject(project.id); projectsExpanded = false }) } }
            }
        }
        item {
            Column(verticalArrangement = Arrangement.spacedBy(9.dp)) {
                Text(state.shownModel, style = MaterialTheme.typography.titleMedium)
                state.shownTerms?.let { terms ->
                    Text("Maximum ${terms.maxCredits} credits", style = MaterialTheme.typography.titleSmall)
                    Text("Route: ${terms.route} · Release: ${terms.releaseID}", style = MaterialTheme.typography.bodySmall)
                    Text(terms.cancelTerms, style = MaterialTheme.typography.bodySmall)
                    if(terms.dataHandlingTerms.isNotEmpty())Text(terms.dataHandlingTerms)
                Text(terms.partialTerms, style = MaterialTheme.typography.bodySmall)
                    if (!state.hasFunds) Text("Insufficient eligible credits. Your draft stays saved.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                }
                state.preview.capability?.limitation?.let{Text(it,style=MaterialTheme.typography.bodySmall)}
                Text(state.preview.reason, style = MaterialTheme.typography.bodySmall)
                state.preview.limitation?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                if (state.preview.capability?.qualified == false) Text(if (state.preview.capability?.route?.contains("fixture") == true) "Local development fixture · AI model quality is unqualified." else "Unqualified route · model quality acceptance is pending.", style = MaterialTheme.typography.bodySmall)
                if (state.inlineNotice.isNotEmpty()) Text(state.inlineNotice, style = MaterialTheme.typography.bodySmall, color = Sage)
            }
        }
        if (state.preview.capability?.external == true) item {
            Column(verticalArrangement = Arrangement.spacedBy(9.dp)) {
                Text("Provider handling", style = MaterialTheme.typography.titleSmall)
                Text("${NativeCreateRules.providerField(state.preview.capability, "name")} · ${NativeCreateRules.providerField(state.preview.capability, "region")}", style = MaterialTheme.typography.bodySmall)
                Text(NativeCreateRules.providerField(state.preview.capability, "retention"), style = MaterialTheme.typography.bodySmall)
                Row(verticalAlignment = Alignment.CenterVertically) { Checkbox(checked = state.providerConsent, onCheckedChange = model::consent, enabled = editable && NativeCreateRules.providerTermsReady(state.preview.capability)); Text("Allow this provider to receive the prompt and approved assets for this job.", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f)) }
            }
        }
        item { Button(onClick = { model.generate() }, modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp).testTag("create-generation"), enabled = state.canGenerate) { Text(if (state.busy) "Creating…" else "Create"); Spacer(Modifier.weight(1f)); Icon(Icons.Outlined.ArrowForward, null) } }
        item { HorizontalDivider(); Spacer(Modifier.height(20.dp)); Text("From the first thought to the final take.", fontFamily = FontFamily.Serif, color = Sage) }
    }
}
@Composable private fun CreateMenu(label: String, selected: String, options: Map<String, String>, enabled: Boolean, select: (String) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Box {
        OutlinedButton(onClick = { expanded = true }, enabled = enabled, modifier = Modifier.fillMaxWidth()) { Text("$label: $selected"); Spacer(Modifier.weight(1f)); Icon(Icons.Outlined.ExpandMore, null) }
        DropdownMenu(expanded, { expanded = false }) { options.forEach { (id, title) -> DropdownMenuItem(text = { Text(title) }, onClick = { select(id); expanded = false }) } }
    }
}
@Composable private fun Projects(state: StudioState, model: WorkspaceViewModel, modifier: Modifier) {
    var selected by rememberSaveable(state.workspaceID) { mutableStateOf<String?>(null) }
    state.projects.find { it.id == selected }?.let { project -> ProjectWorkspace(state, model, project, { selected = null }, modifier); return }
    var name by rememberSaveable { mutableStateOf("") }
    LazyColumn(modifier.fillMaxSize().padding(horizontal = 24.dp), contentPadding = PaddingValues(top = 20.dp, bottom = 30.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
        item { PageHeading("YOUR CREATIVE SHELF", "All your beginnings.", "Drafts, takes and finished work, together.") }
        item { OutlinedTextField(name, { name = it }, label = { Text("New project name") }, modifier = Modifier.fillMaxWidth()); Button(onClick = { model.createProject(name); name = "" }, enabled = name.isNotBlank() && state.canCreate) { Text("Create project") } }
        items(state.projects, key = { it.id }) { p -> Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) { Icon(Icons.Outlined.FolderOpen, null); Text(p.name, style = MaterialTheme.typography.titleMedium); Text("Version ${p.revision}${if(p.is_archived==true) " · Archived" else ""}", style = MaterialTheme.typography.bodySmall); TextButton(onClick={selected=p.id}){Text("Open project / editor")}; state.jobs.filter { it.project_id == p.id }.forEach { j -> TextButton(onClick = { model.observe(j.id) }) { Text("${j.mode} · ${j.state}") } } } } }
    }
}
@Composable private fun Jobs(state: StudioState, model: WorkspaceViewModel, modifier: Modifier) {
    LazyColumn(modifier.fillMaxSize().padding(horizontal = 24.dp), contentPadding = PaddingValues(top = 20.dp, bottom = 30.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
        item { PageHeading("IN MOTION & IN THE MAKING", "See how it’s coming.", "Your job continues when you leave the app.") }
        if (state.jobs.isEmpty()) item { Text("A little quiet here. Your creations will arrive here, whichever device starts them.") }
        items(state.jobs, key = { it.id }) { job -> OutlinedCard(onClick = { model.observe(job.id) }, modifier = Modifier.fillMaxWidth()) { Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) { Text(state.projects.find { it.id == job.project_id }?.name ?: job.mode, style = MaterialTheme.typography.titleMedium); Text(if (job.reconciling) "Awaiting provider reconciliation" else job.state, color = Sage); Text("${job.charged_credits} credits spent · ${job.released_credits} released", style = MaterialTheme.typography.bodySmall) } } }
    }
}
@Composable private fun JobResult(job: Job, state: StudioState, model: WorkspaceViewModel, onSource: (Source) -> Unit) {
    LazyColumn(Modifier.fillMaxWidth().fillMaxHeight(.9f).padding(horizontal = 24.dp), verticalArrangement = Arrangement.spacedBy(18.dp), contentPadding = PaddingValues(bottom = 30.dp)) {
        item { PageHeading(job.mode.uppercase(), if (job.reconciling) "Awaiting reconciliation" else job.state.replaceFirstChar(Char::uppercase), "${job.max_credits} reserved · ${job.charged_credits} spent · ${job.released_credits} released") }
        if (state.connectionMessage.isNotEmpty()) item { Text(state.connectionMessage, style = MaterialTheme.typography.bodySmall) }
        if (!ClientRules.terminal(job.state)) item { OutlinedButton(onClick = { model.cancel() }, enabled = !state.cancellationPending) { Text(if (state.cancellationPending) "Request pending…" else if (job.mode == "text") "Stop and save" else "Cancel job") } }
        if (job.output_text.isNotEmpty()) item { SelectionContainer { Text(job.output_text, style = MaterialTheme.typography.bodyLarge) } }
        job.error?.let { item { Text(it.message, color = MaterialTheme.colorScheme.error) } }
        job.result?.report?.let { report ->
            item { Text(report.title, style = MaterialTheme.typography.headlineSmall); Text(report.summary); if (report.coverage != "complete") Text("Incomplete report: ${report.completion_reason.replace('_', ' ')}", color = Sage) }
            items(report.claims, key = { it.id }) { claim -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) { Text(claim.text); if (claim.conflict == true) Text("Possible source disagreement", style = MaterialTheme.typography.labelSmall); claim.source_ids.forEach { id -> report.sources.find { it.id == id }?.let { s -> TextButton(onClick = { onSource(s) }) { Icon(Icons.Outlined.FindInPage, null); Spacer(Modifier.width(8.dp)); Text(s.title) } } } } }
            if (report.unresolved_questions.isNotEmpty()) item { Text("Open questions", style = MaterialTheme.typography.titleMedium); report.unresolved_questions.forEach { Text(it) } }
        }
        items(job.result?.assets.orEmpty(), key = { it.asset_id }) { asset -> MediaPreview(asset, model) }
        item { ResourceReport(job.id,model);Text("Pinned release: ${job.release_id}", style = MaterialTheme.typography.bodySmall) }
    }
}
@Composable private fun SourceDialog(source: Source, close: () -> Unit) {
    val context = LocalContext.current
    AlertDialog(onDismissRequest = close, title = { Text(source.title) }, text = { Column(verticalArrangement = Arrangement.spacedBy(15.dp)) { SelectionContainer { Text(source.passage) }; source.published_at?.let { Text("Published: $it", style = MaterialTheme.typography.bodySmall) }; Text("Retrieved: ${source.retrieved_at}", style = MaterialTheme.typography.bodySmall); Text(source.digest, style = MaterialTheme.typography.labelSmall) } }, confirmButton = { TextButton(onClick = close) { Text("Done") } }, dismissButton = { TextButton(onClick = { val url = runCatching { java.net.URI(source.url) }.getOrNull(); if (url?.scheme in setOf("http", "https") && url?.userInfo == null) context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(source.url))) }) { Text("Open source") } })
}
@Composable private fun NativeGenerationSettings(state: StudioState, model: WorkspaceViewModel, enabled: Boolean) {
    var expanded by remember { mutableStateOf(false) }
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        TextButton(onClick = { expanded = !expanded }) { Text(if (state.modeGroup == "image") "Image settings" else "Generation settings"); Icon(Icons.Outlined.ExpandMore, null) }
        if (expanded) GenerationSettings.controls(state.preview.capability).forEach { control ->
            val value = (state.parameters[control.id] ?: control.defaultValue)?.let { (it as? JsonPrimitive)?.content }.orEmpty()
            if (control.options.isNotEmpty()) CreateMenu(control.title, value, control.options.associateWith { it }, enabled) { raw -> model.parameter(control.id, if (control.type == "integer") JsonPrimitive(raw.toLongOrNull() ?: 0) else JsonPrimitive(raw)) }
            else OutlinedTextField(value = value, onValueChange = { raw -> model.parameter(control.id, if (control.type == "integer" && raw.toLongOrNull() != null) JsonPrimitive(raw.toLong()) else JsonPrimitive(raw)) }, label = { Text(control.title) }, enabled = enabled, keyboardOptions = KeyboardOptions(keyboardType = if (control.type == "integer") KeyboardType.Number else KeyboardType.Text), modifier = Modifier.fillMaxWidth())
        }
    }
}
@Composable private fun MediaPreview(manifest: ArtifactManifest, model: WorkspaceViewModel) {
    val context = LocalContext.current
    var url by remember(manifest.asset_id) { mutableStateOf<String?>(null) }
    var bitmap by remember(manifest.asset_id) { mutableStateOf<android.graphics.Bitmap?>(null) }
    val scope = rememberCoroutineScope()
    suspend fun refresh() { try { val link: AssetDownload = model.api.request("/v1/assets/${manifest.asset_id}/download"); url = link.url } catch (e: Exception) { url = null; bitmap = null; model.notifyError(e.message ?: "Preview link expired. Refresh to try again.") } }
    LaunchedEffect(manifest.asset_id) { refresh() }
    LaunchedEffect(url) {
        val imageURL = url
        if (manifest.mime_type.startsWith("image/") && imageURL != null) {
            try {
                bitmap = withContext(Dispatchers.IO) {
                    val data = java.net.URL(imageURL).openStream().use { input -> val output = java.io.ByteArrayOutputStream(); val buffer = ByteArray(65536); while (true) { val count = input.read(buffer); if (count < 0) break; require(output.size() + count <= 25_000_000) { "Image preview exceeds the device decode limit." }; output.write(buffer,0,count) }; output.toByteArray() }
                    val bounds = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
                    android.graphics.BitmapFactory.decodeByteArray(data,0,data.size,bounds)
                    require(bounds.outWidth > 0 && bounds.outHeight > 0 && bounds.outWidth.toLong()*bounds.outHeight <= 25_000_000) { "Image dimensions exceed the preview limit." }
                    val options = android.graphics.BitmapFactory.Options(); var sample = 1; while (bounds.outWidth/sample > 2048 || bounds.outHeight/sample > 2048) sample *= 2; options.inSampleSize = sample
                    requireNotNull(android.graphics.BitmapFactory.decodeByteArray(data,0,data.size,options))
                }
            } catch (e: Exception) { model.notifyError(e.message ?: "Image preview could not load.") }
        }
    }
    val player = remember(url) { if (!manifest.mime_type.startsWith("audio/")&&!manifest.mime_type.startsWith("video/")) null else url?.let { ExoPlayer.Builder(context).build().apply { setMediaItem(MediaItem.fromUri(it)); prepare() } } }
    DisposableEffect(player) { onDispose { player?.release() } }
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        bitmap?.let { Image(bitmap = it.asImageBitmap(), contentDescription = "Generated image result", contentScale = ContentScale.Fit, modifier = Modifier.fillMaxWidth().heightIn(max = 600.dp)) }
        player?.let { AndroidView(factory = { PlayerView(it).apply { this.player = player; useController = true } }, update = { it.player = player }, modifier = Modifier.fillMaxWidth().height(if (manifest.mime_type.startsWith("video/")) 230.dp else 100.dp)) }
        Text(if (manifest.mime_type.startsWith("image/")) "${manifest.mime_type} · ${manifest.width ?: 0} × ${manifest.height ?: 0}" else "${manifest.mime_type} · ${(manifest.duration_ms ?: 0) / 1000} seconds", style = MaterialTheme.typography.bodySmall)
        Text(if (manifest.synthetic) "Synthetic development fixture" else "Model output", style = MaterialTheme.typography.bodySmall)
        Row { TextButton(onClick = { scope.launch { refresh() } }) { Text("Refresh preview") }; TextButton(onClick = { scope.launch { model.download(manifest, context) } }) { Icon(Icons.Outlined.Download, null); Text("Download / share") } }
    }
}
