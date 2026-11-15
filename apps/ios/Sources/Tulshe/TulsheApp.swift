import SwiftUI
import AVKit
import UniformTypeIdentifiers

private let ink = Color(red: 0.16, green: 0.18, blue: 0.14)
private let sage = Color(red: 0.35, green: 0.43, blue: 0.27)
private let paper = Color(red: 0.97, green: 0.97, blue: 0.94)

@main
struct TulsheApp: App {
    @StateObject private var store = WorkspaceStore()
    @UIApplicationDelegateAdaptor(NotificationBridge.self) private var appDelegate
    @Environment(\.scenePhase) private var scenePhase
    var body: some Scene {
        WindowGroup {
            RootView().environmentObject(store).tint(sage).task { await store.restore(); await NativePushController.shared.refresh() }
                .onChange(of: scenePhase) { _, phase in if phase == .active, store.session != nil { Task { await store.refresh(); await store.resumeUploads(); await NativePushController.shared.refresh() } } }
                .onOpenURL { url in
                    if let target = NativeJobPushRules.parseLink(url) { Task { await store.openPush(target) }; return }
                    guard url.scheme == "tulshe", url.host == "job", url.pathComponents.count == 2, let id = url.pathComponents.last, id.range(of: "^[A-Za-z0-9_\\-]+$", options: .regularExpression) != nil else { return }
                    if store.session == nil { Keychain.write(id, account: "pending_job") } else { Task { await store.observe(id) } }
                }
        }
    }
}
struct RootView: View {
    @EnvironmentObject var store: WorkspaceStore
    @State private var section = 0
    @Environment(\.horizontalSizeClass) private var size
    var body: some View {
        Group {
            if store.session == nil { SignInView() }
            else if size == .regular {
                NavigationSplitView {
                    List(selection: $section) { Label("Create", systemImage: "sparkles").tag(0); Label("Projects", systemImage: "folder").tag(1); Label("Jobs", systemImage: "list.bullet.rectangle").tag(2); Label("Account", systemImage: "person.crop.circle").tag(3) }.navigationTitle("tulshe.")
                } detail: { NavigationStack { page(section).toolbar { workspacePicker } } }
            } else {
                TabView(selection: $section) {
                    NavigationStack { CreateView().toolbar { workspacePicker } }.tabItem { Label("Create", systemImage: "sparkles") }.tag(0)
                    NavigationStack { ProjectsView().toolbar { workspacePicker } }.tabItem { Label("Projects", systemImage: "folder") }.tag(1)
                    NavigationStack { JobsView().toolbar { workspacePicker } }.tabItem { Label("Jobs", systemImage: "list.bullet.rectangle") }.tag(2)
                    NavigationStack { AccountWorkspaceView().id("\(store.session?.user.id ?? ""):\(store.workspaceID)").toolbar { workspacePicker } }.tabItem { Label("Account", systemImage: "person.crop.circle") }.tag(3)
                }
            }
        }.id("\(store.session?.user.id ?? ""):\(store.workspaceID)").foregroundStyle(ink).background(paper)
            .alert("A little interruption", isPresented: Binding(get: { store.error != nil }, set: { if !$0 { store.error = nil } })) { Button("OK") { store.error = nil } } message: { Text(store.error ?? "") }
            .sheet(item: Binding(get: { store.selectedJob.map(JobPresentation.init) }, set: { if $0 == nil { store.selectedJob = nil } })) { item in NavigationStack { JobView().toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { store.selectedJob = nil } } } }.environmentObject(store).id(item.id) }
    }
    @ViewBuilder func page(_ index: Int) -> some View { switch index { case 1: ProjectsView(); case 2: JobsView(); case 3: AccountWorkspaceView().id("\(store.session?.user.id ?? ""):\(store.workspaceID)"); default: CreateView() } }
    @ToolbarContentBuilder var workspacePicker: some ToolbarContent {
        ToolbarItem(placement: .topBarTrailing) {
            Menu { ForEach(store.session?.workspaces ?? [], id: \.id) { workspace in Button(workspace.name) { Task { await store.switchWorkspace(workspace.id) } } } } label: { Label(store.workspace?.name ?? "Workspace", systemImage: "square.stack.3d.up") }.accessibilityLabel("Switch workspace")
        }
    }
}
struct JobPresentation: Identifiable { let id: String; init(_ job: Job) { id = job.id } }
struct SignInView: View {
    @EnvironmentObject var store: WorkspaceStore
    @State private var fixtureAllowed = false
    var body: some View {
        VStack(alignment: .leading, spacing: 25) {
            Text("tulshe.").font(.system(.largeTitle, design: .serif).bold())
            Spacer()
            Image(systemName: "sparkles").font(.largeTitle).foregroundStyle(sage)
            Text("A little space\nfor big ideas.").font(.system(size: 48, weight: .regular, design: .serif)).minimumScaleFactor(0.7)
            Text("Words, sound, moving images. Your work, together in one private workspace.").font(.body).foregroundStyle(.secondary)
            RegisteredIdentityButton()
            #if DEBUG
            if fixtureAllowed {
            Text("LOCAL DEVELOPMENT ACCOUNTS").font(.caption).foregroundStyle(sage)
            ForEach([("user_alice", "Alice · Alpha Studio"), ("user_bob", "Bob · Beta Studio"), ("user_viewer", "Viewer · Alpha Studio")], id: \.0) { user in Button(user.1) { Task { await store.loginFixture(user.0) } }.buttonStyle(.borderedProminent).disabled(store.busy || store.submissionPending) }
            }
            #else
            Text("Sign-in is unavailable until this build has a qualified identity provider.").font(.body)
            #endif
            Spacer()
            Text("Private by default. Your work is excluded from training.").font(.footnote).foregroundStyle(.secondary)
        }.padding(30).frame(maxWidth: 620, maxHeight: .infinity, alignment: .leading).background(paper).task { if let config: NativeAuthConfig = try? await store.api.request("/v1/auth/config") { fixtureAllowed = config.fixture_login_enabled } }
    }
}
struct CreateView: View {
    @EnvironmentObject var store: WorkspaceStore
    @State private var importing = false
    @State private var uploadStatus = ""
    @State private var activeUploadID: String?
    @State private var uploadCancelled = false
    @State private var expectedUploadID: String?
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                Text("WHAT WILL YOU MAKE TODAY?").font(.caption).tracking(2).foregroundStyle(sage)
                Text("Give an idea\nsomewhere to go.").font(.system(.largeTitle, design: .serif))
                Picker("Create", selection: $store.modeGroup) { ForEach(CreateGroup.allCases, id: \.self) { Text($0.label).tag($0) } }.pickerStyle(.menu).disabled(store.busy || store.submissionPending)
                Picker("Task difficulty", selection: $store.difficulty) { ForEach(CreateDifficulty.allCases, id: \.self) { Text($0.label).tag($0) } }.pickerStyle(.menu).disabled(store.busy || store.submissionPending)
                if let detail = store.catalog?.routing?.difficulty_levels.first(where: { $0.id == store.difficulty.rawValue }) { Text(detail.description).font(.footnote).foregroundStyle(.secondary) }
                Picker("Model", selection: $store.capabilityID) {
                    Text("Auto").tag("auto")
                    ForEach(store.capabilities.filter { store.modeGroup.matches($0) }, id: \.id) { capability in Text(capability.name + (capability.available == false || capability.readiness == "blocked" ? " · unavailable" : "")).tag(capability.id).disabled(capability.available == false || capability.readiness == "blocked") }
                    if store.capabilityID != "auto", !store.capabilities.contains(where: { $0.id == store.capabilityID }) { Text("Selected model unavailable").tag(store.capabilityID).disabled(true) }
                }.pickerStyle(.menu).disabled(store.busy || store.submissionPending)
                TextEditor(text: $store.prompt).frame(minHeight: 170).padding(10).scrollContentBackground(.hidden).background(.white.opacity(0.7), in: RoundedRectangle(cornerRadius: 12)).overlay(RoundedRectangle(cornerRadius: 12).stroke(.quaternary)).accessibilityLabel("Creation prompt").disabled(store.busy || store.submissionPending)
                if !store.projects.isEmpty { Picker("Save to project", selection: $store.projectID) { ForEach(store.projects, id: \.id) { Text($0.name).tag($0.id) } }.disabled(store.busy || store.submissionPending) }
                if store.selectedCapability?.inputs?.contains("lyrics") == true { TextField("Lyrics(optional; blank creates instrumental)", text: $store.lyrics, axis: .vertical).lineLimit(3...10).disabled(store.busy || store.submissionPending); Text(store.lyrics.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "Blank lyrics creates instrumental music." : "Your lyrics will be sent to this music model.").font(.caption) }
                if store.selectedCapability?.inputs?.contains("style") == true { TextField("Musical style(optional)", text: $store.style).disabled(store.busy || store.submissionPending) }
                if store.modeGroup == .music, (!store.lyrics.isEmpty || !store.style.isEmpty), store.selectedCapability?.inputs?.contains("lyrics") != true, store.selectedCapability?.inputs?.contains("style") != true { Text("This model uses your prompt. Saved lyrics/style are retained for compatible models and excluded here.").font(.caption) }
                if store.modeGroup != .image || NativeCreateRules.supportsImageReferences(store.selectedCapability) { HStack { Button { importing = true } label: { Label("Attach file", systemImage: "paperclip") }.disabled(store.busy || store.submissionPending || !store.canCreate); Spacer(); Text(uploadStatus).font(.caption).accessibilityAddTraits(.updatesFrequently); if let activeUploadID { Button("Cancel upload") { uploadCancelled = true; Task { do { try await BackgroundUploads.shared.abort(assetID: activeUploadID, api: store.api); store.inputAssets.removeAll { $0.id == activeUploadID }; await store.refresh() } catch { store.handle(error) } } } } } }
                ForEach(store.inputAssets, id: \.id) { asset in HStack { Label("\(asset.filename) · \(asset.state)\(asset.rejection_reason.map { " · " + $0 } ?? "")", systemImage: asset.state == "ready" ? "checkmark.circle" : "clock").font(.footnote); Button("Remove") { Task { await store.removeAttachment(asset) } }.disabled(store.busy || store.submissionPending) } }
                ForEach(store.unavailableAssetIDs, id: \.self) { id in HStack { Text("A saved attachment is unavailable.").font(.footnote); Button("Remove missing attachment") { store.removeMissingAttachment(id) } } }
                ForEach(store.pendingUploads, id: \.asset.id) { pending in HStack { Text("\(pending.asset.filename) · upload paused").font(.footnote); Button("Resume") { store.projectID = pending.asset.project_id; expectedUploadID = pending.asset.id; importing = true }; Button("Cancel upload") { Task { do { try await BackgroundUploads.shared.abort(assetID: pending.asset.id, api: store.api); await store.refresh() } catch { store.handle(error) } } } }.disabled(store.busy || store.submissionPending || !store.canCreate) }
                if !NativeCreateRules.controls(store.selectedCapability).isEmpty { NativeGenerationSettings().environmentObject(store) }
                if let error = store.inputError { Text(error).font(.footnote).foregroundStyle(.red) }
                VStack(alignment: .leading, spacing: 9) {
                    Text(store.displayedModel).font(.headline)
                    if let terms = store.displayedTerms {
                        Text("Maximum \(terms.maxCredits) credits").font(.subheadline.weight(.semibold))
                        Text("Route: \(terms.route) · Release: \(terms.releaseID)").font(.caption).foregroundStyle(.secondary)
                        Text(terms.cancelTerms).font(.footnote).foregroundStyle(.secondary)
                        Text(terms.partialTerms).font(.footnote).foregroundStyle(.secondary)
                        if !terms.dataHandlingTerms.isEmpty { Text(terms.dataHandlingTerms).font(.footnote) }
                        if !store.hasFunds { Text("Insufficient eligible credits. Your draft stays saved.").font(.footnote).foregroundStyle(.red) }
                    }
                    if let limitation = store.selectedCapability?.limitation { Text(limitation).font(.footnote) }
                    Text(store.preview.reason).font(.footnote)
                    if let limitation = store.preview.limitation { Text(limitation).font(.footnote).foregroundStyle(.secondary) }
                    if let capability = store.selectedCapability, !capability.qualified { Text(capability.route.contains("fixture") ? "Local development fixture · AI model quality is unqualified." : "Unqualified route · model quality acceptance is pending.").font(.caption).foregroundStyle(.secondary) }
                    if !store.inlineNotice.isEmpty { Text(store.inlineNotice).font(.footnote).foregroundStyle(sage).accessibilityAddTraits(.updatesFrequently) }
                }
                if store.selectedCapability?.external == true {
                    VStack(alignment: .leading, spacing: 9) {
                        Text("Provider handling").font(.headline)
                        Text("\(NativeCreateRules.providerField(store.selectedCapability, "name")) · \(NativeCreateRules.providerField(store.selectedCapability, "region"))").font(.footnote)
                        Text(NativeCreateRules.providerField(store.selectedCapability, "retention")).font(.footnote)
                        Toggle("Allow this provider to receive the prompt and approved assets for this job.", isOn: $store.providerConsent).disabled(store.busy || store.submissionPending || !NativeCreateRules.providerTermsReady(store.selectedCapability))
                    }
                }
                Button { Task { await store.generate() } } label: { HStack { Text(store.busy ? "Creating…" : "Create"); Spacer(); Image(systemName: "arrow.right") }.padding(9) }.buttonStyle(.borderedProminent).disabled(!store.canGenerate || !uploadStatus.isEmpty()).accessibilityIdentifier("create-generation")
            }.padding(24).frame(maxWidth: 820)
        }.navigationTitle("Create").background(paper)
        .task(id: store.inputAssets.filter { ["uploading", "scanning"].contains($0.state) }.map(\.id).joined(separator: ":")) { while !Task.isCancelled && store.inputAssets.contains(where: { ["uploading", "scanning"].contains($0.state) }) { try? await Task.sleep(for: .seconds(2)); if !Task.isCancelled { await store.refreshInputAssets() } } }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.plainText, .image, .audio, .movie]) { result in if case .success(let url) = result { Task { await upload(url) } } }
    }
    private func upload(_ url: URL) async {
        let workspaceID = store.workspaceID
        defer { expectedUploadID = nil; activeUploadID = nil; uploadStatus = "" }
        uploadCancelled = false
        guard url.startAccessingSecurityScopedResource() else { return }; defer { url.stopAccessingSecurityScopedResource() }
        do {
            if store.projectID.isEmpty { await store.createProject("Untitled creation") }
            uploadStatus = "Uploading"
            guard let limits = store.catalog?.uploads else { throw APIProblem(status: 503, code: "upload_unavailable", message: "Upload settings are loading. Try again shortly.") }
            let asset = try await BackgroundUploads.shared.upload(file: url, projectID: store.projectID, api: store.api, maxSizeBytes: limits.max_size_bytes, allowedTypes: limits.allowed_mime_types, expectedAssetID: expectedUploadID, onReserved: { asset in activeUploadID = asset.id; store.inputAssets.removeAll { $0.id == asset.id }; store.inputAssets.append(asset) })
            guard store.workspaceID == workspaceID, !uploadCancelled else { return }
            store.inputAssets.removeAll { $0.id == asset.id }; store.inputAssets.append(asset); uploadStatus = asset.state == "ready" ? "" : "Awaiting validation"
        } catch { if !uploadCancelled { store.handle(error) }; uploadStatus = "" }
    }
}
struct ProjectsView: View {
    @EnvironmentObject var store: WorkspaceStore
    @State private var name = ""
    var body: some View {
        List {
            Section { HStack { TextField("New project name", text: $name); Button("Create") { Task { await store.createProject(name); name = "" } }.disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !store.canCreate) } }
            Section("Your projects") { ForEach(store.projects, id: \.id) { project in NavigationLink { ProjectWorkspaceView(project: project) } label: { VStack(alignment: .leading) { Text(project.name).font(.headline); Text("Version \(project.revision)\(project.is_archived == true ? " · Archived" : "")").font(.caption).foregroundStyle(.secondary) } } } }
        }.navigationTitle("Projects").refreshable { await store.refresh() }
    }
}
struct JobsView: View {
    @EnvironmentObject var store: WorkspaceStore
    var body: some View {
        List {
            if store.jobs.isEmpty { ContentUnavailableView("A little quiet here", systemImage: "sparkles", description: Text("Your creations will arrive here, whichever device starts them.")) }
            ForEach(store.jobs, id: \.id) { job in Button { Task { await store.observe(job.id) } } label: { VStack(alignment: .leading, spacing: 7) { HStack { Text(job.mode.replacingOccurrences(of: "_", with: " ")).font(.headline); Spacer(); Text(job.reconciling ? "Reconciling" : job.state).font(.caption) }; Text("\(job.charged_credits) spent · \(job.released_credits) released").font(.caption).foregroundStyle(.secondary) } }.padding(.vertical, 6) }
        }.navigationTitle("Jobs").refreshable { await store.refresh() }
    }
}
struct JobView: View {
    @EnvironmentObject var store: WorkspaceStore
    @State private var selectedSource: Source?
    var body: some View {
        ScrollView {
            if let job = store.selectedJob {
                VStack(alignment: .leading, spacing: 20) {
                    Text(job.reconciling ? "Awaiting provider reconciliation" : job.state.capitalized).font(.system(.largeTitle, design: .serif)).accessibilityAddTraits(.isHeader)
                    Text("\(job.max_credits) reserved · \(job.charged_credits) spent · \(job.released_credits) released").font(.footnote)
                    if !store.connectionMessage.isEmpty { Text(store.connectionMessage).font(.footnote).foregroundStyle(.secondary) }
                    if !DraftIdentity.terminal(job.state) { Button(store.cancellationPending ? "Request pending…" : job.mode == "text" ? "Stop and save" : "Cancel job") { Task { await store.cancel() } }.disabled(store.cancellationPending) }
                    if !store.streamedText.isEmpty { Text(store.streamedText).textSelection(.enabled).font(.body).accessibilityLabel("Generated text"); ShareLink(item: store.streamedText) { Label("Share text", systemImage: "square.and.arrow.up") } }
                    if let error = job.error { Text(error.message).foregroundStyle(.red) }
                    if let report = job.result?.report {
                        Text(report.title).font(.title2); Text(report.summary)
                        if report.coverage != "complete" { Label("Incomplete report · \(report.completion_reason.replacingOccurrences(of: "_", with: " "))", systemImage: "info.circle").font(.footnote) }
                        ForEach(report.claims, id: \.id) { claim in VStack(alignment: .leading, spacing: 9) { Text(claim.text); if claim.conflict == true { Text("Possible source disagreement").font(.caption) }; ForEach(claim.source_ids, id: \.self) { id in if let source = report.sources.first(where: { $0.id == id }) { Button { selectedSource = source } label: { Label(source.title, systemImage: "doc.text.magnifyingglass").font(.footnote) } } } }.padding(.vertical, 8) }
                        if !report.unresolved_questions.isEmpty { Text("Open questions").font(.headline); ForEach(report.unresolved_questions, id: \.self) { Text($0).font(.footnote) } }
                        if let data = try? JSONEncoder().encode(report), let text = String(data: data, encoding: .utf8) { ShareLink("Export research evidence", item: text) }
                    }
                    ForEach(job.result?.assets ?? [], id: \.asset_id) { manifest in MediaResult(manifest: manifest) }
                    NativeResourceReport(resourceID: job.id)
                    Text("Pinned release: \(job.release_id)").font(.caption2).foregroundStyle(.secondary)
                }.padding(24)
            }
        }.navigationTitle("Creation").background(paper)
            .sheet(item: Binding(get: { selectedSource.map(SourcePresentation.init) }, set: { if $0 == nil { selectedSource = nil } })) { _ in if let source = selectedSource { NavigationStack { ScrollView { VStack(alignment: .leading, spacing: 18) { Text(source.title).font(.title2); Text(source.passage).textSelection(.enabled); Text("Retrieved: \(source.retrieved_at)").font(.caption); if let date = source.published_at { Text("Published: \(date)").font(.caption) }; if let url = URL(string: source.url), ["https", "http"].contains(url.scheme ?? "") { Link("Open original source", destination: url) }; Text(source.digest).font(.caption2).textSelection(.enabled) }.padding(24) }.navigationTitle("Source evidence").toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { selectedSource = nil } } } } } }
    }
}
struct SourcePresentation: Identifiable { let id: String; init(_ source: Source) { id = source.id } }
struct NativeGenerationSettings: View {
    @EnvironmentObject var store: WorkspaceStore
    var body: some View {
        DisclosureGroup(store.modeGroup == .image ? "Image settings" : "Generation settings") {
            VStack(alignment: .leading, spacing: 12) {
                ForEach(NativeCreateRules.controls(store.selectedCapability)) { control in
                    if control.options.isEmpty {
                        TextField(control.title, text: Binding(get: { NativeCreateRules.display(store.parameters[control.id] ?? control.defaultValue) }, set: { raw in if let value = Int64(raw), control.type == "integer" { store.parameters[control.id] = .integer(value) } else if let value = Double(raw), control.type == "number" { store.parameters[control.id] = .number(value) } else { store.parameters[control.id] = .string(raw) } })).textFieldStyle(.roundedBorder).keyboardType(control.type == "integer" ? .numberPad : .default).accessibilityLabel(control.title)
                    } else {
                        Picker(control.title, selection: Binding(get: { NativeCreateRules.display(store.parameters[control.id] ?? control.defaultValue) }, set: { raw in store.parameters[control.id] = control.type == "integer" ? .integer(Int64(raw) ?? 0) : .string(raw) })) { ForEach(control.options, id: \.self) { Text($0).tag($0) } }
                    }
                }
            }.padding(.top, 12).disabled(store.busy || store.submissionPending)
        }
    }
}
struct MediaResult: View {
    let manifest: ArtifactManifest
    @EnvironmentObject var store: WorkspaceStore
    @State private var url: URL?
    @State private var player: AVPlayer?
    @State private var localExport: URL?
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if manifest.mime_type.hasPrefix("image/"), let url {
                AsyncImage(url: url) { phase in
                    switch phase { case .success(let image): image.resizable().scaledToFit().accessibilityLabel("Generated image result"); case .failure: Text("The image preview could not load. Refresh its link to try again.").font(.footnote); default: ProgressView("Loading image") }
                }.frame(maxHeight: 600)
                Text("\(manifest.mime_type) · \(manifest.width ?? 0) × \(manifest.height ?? 0)").font(.footnote)
            } else {
                if let player { VideoPlayer(player: player).frame(minHeight: manifest.mime_type.hasPrefix("video/") ? 230 : 70).accessibilityLabel("Generated media preview") }
                Text("\(manifest.mime_type) · \((manifest.duration_ms ?? 0) / 1000) seconds").font(.footnote)
            }
            Text(manifest.synthetic ? "Synthetic development fixture" : "Model output").font(.caption)
            if let localExport { ShareLink(item: localExport) { Label("Share or save original", systemImage: "square.and.arrow.up") } }
            Button("Download original") { Task { await downloadOriginal() } }
            Button("Refresh preview link") { Task { await refreshLink() } }
        }.task { await refreshLink() }.onDisappear { player?.pause() }
    }
    func refreshLink() async {
        do { let link: AssetDownload = try await store.api.request("/v1/assets/\(manifest.asset_id)/download"); if let value = URL(string: link.url) { url = value; if manifest.mime_type.hasPrefix("audio/") || manifest.mime_type.hasPrefix("video/") { player = AVPlayer(url: value) } } } catch { url = nil; player = nil; store.handle(error) }
    }
    func downloadOriginal() async {
        do {
            let link: AssetDownload = try await store.api.request("/v1/assets/\(manifest.asset_id)/download")
            guard let remote = URL(string: link.url) else { throw URLError(.badURL) }
            let (temporary, response) = try await URLSession.shared.download(from: remote)
            guard let response = response as? HTTPURLResponse, response.statusCode == 200 else { throw URLError(.badServerResponse) }
            let ext = manifest.mime_type == "image/png" ? "png" : manifest.mime_type == "image/jpeg" ? "jpg" : manifest.mime_type == "video/mp4" ? "mp4" : manifest.mime_type == "audio/wav" ? "wav" : manifest.mime_type == "audio/mpeg" ? "mp3" : manifest.mime_type == "text/html" ? "html" : manifest.mime_type == "text/markdown" ? "md" : manifest.mime_type == "application/pdf" ? "pdf" : "bin"
            let output = FileManager.default.temporaryDirectory.appendingPathComponent("\(manifest.asset_id).\(ext)")
            if FileManager.default.fileExists(atPath: output.path) { try FileManager.default.removeItem(at: output) }
            try FileManager.default.moveItem(at: temporary, to: output); localExport = output
        } catch { store.handle(error) }
    }
}
