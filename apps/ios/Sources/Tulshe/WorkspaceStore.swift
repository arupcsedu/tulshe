import Foundation
import SwiftUI

@MainActor
final class WorkspaceStore: ObservableObject {
    let api = API()
    @Published var session: SessionSnapshot?
    @Published var workspaceID = ""
    @Published var catalog: Capabilities?
    @Published var capabilities: [Capability] = []
    @Published var pendingUploads: [PendingUpload] = []
    @Published var unavailableAssetIDs: [String] = []
    @Published var projects: [Project] = []
    @Published var jobs: [Job] = []
    @Published var wallet: Credits?
    @Published var projectID = "" { didSet { invalidateDraft(); saveDraft() } }
    @Published var modeGroup: CreateGroup = .text { didSet { if oldValue != modeGroup { capabilityID = "auto"; providerConsent = false; parameters = [:] }; invalidateDraft(); saveDraft() } }
    @Published var difficulty: CreateDifficulty = .standard { didSet { invalidateDraft(); saveDraft() } }
    @Published var capabilityID = "auto" { didSet { if oldValue != capabilityID { providerConsent = false; parameters = [:] }; invalidateDraft(); saveDraft() } }
    @Published var prompt = "" { didSet { invalidateDraft(); saveDraft() } }
    @Published var lyrics = "" { didSet { invalidateDraft(); saveDraft() } }
    @Published var style = "" { didSet { invalidateDraft(); saveDraft() } }
    @Published var parameters: [String: JSONValue] = [:] { didSet { invalidateDraft(); saveDraft() } }
    @Published var inputAssets: [Asset] = [] { didSet { invalidateDraft(); saveDraft() } }
    @Published var providerConsent = false { didSet { invalidateDraft() } }
    @Published var quote: Quote?
    @Published var inlineNotice = ""
    @Published var selectedJob: Job?
    @Published var streamedText = ""
    @Published var error: String?
    @Published var busy = false
    @Published var connectionMessage = ""
    @Published var cancellationPending = false
    private var idempotencyKey = ""
    private var pendingQuoteID: String?
    private var submissionAttempted = false
    private var suppressDraft = false
    private var draftRevision = 0
    private var scope = UUID()
    private var streamTask: Task<Void, Never>?
    private var pollTask: Task<Void, Never>?
    private var cursors: [String: String] = [:]
    var workspace: Workspace? { session?.workspaces.first { $0.id == workspaceID } }
    var canCreate: Bool { ["owner", "admin", "editor"].contains(workspace?.role ?? "") }
    var preview: CreatePreview { NativeCreateRules.preview(catalog: catalog, group: modeGroup, difficulty: difficulty, selectedID: capabilityID) }
    var selectedCapability: Capability? { preview.capability }
    var displayedTerms: CreateTerms? { quote.map { CreateTerms(quote: $0) } ?? preview.terms }
    var displayedModel: String { capabilities.first { $0.id == displayedTerms?.capabilityID }?.name ?? displayedTerms?.modelID ?? "Checking available models" }
    var hasRequiredConsent: Bool { selectedCapability?.external != true || (providerConsent && NativeCreateRules.providerTermsReady(selectedCapability)) }
    var submissionPending: Bool { submissionAttempted }
    var hasFunds: Bool { if submissionAttempted { return true }; guard let terms = displayedTerms else { return false }; return (selectedCapability?.external == true ? wallet?.paid_credits ?? 0 : wallet?.available_credits ?? 0) >= terms.maxCredits }
    var inputError: String? { if inputAssets.contains(where: { $0.project_id != projectID }) { return "An attachment belongs to a different project. Return to its project or remove it." }; return NativeCreateRules.parameterError(selectedCapability, parameters) ?? (modeGroup == .image ? NativeCreateRules.imageInputError(selectedCapability, inputAssets) : nil) }
    var canGenerate: Bool { if submissionAttempted { return !busy && session != nil }; return !busy && canCreate && !prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && inputAssets.allSatisfy { $0.state == "ready" } && unavailableAssetIDs.isEmpty && preview.available && hasRequiredConsent && hasFunds && inputError == nil }
    private func pendingKey() -> String? { session.map { "pending:\($0.user.id):\(workspaceID)" } }
    private func invalidateDraft() {
        guard !suppressDraft, !submissionAttempted else { return }
        draftRevision += 1; quote = nil; idempotencyKey = ""; submissionAttempted = false; inlineNotice = ""
    }
    func handle(_ error: Error) {
        if let problem = error as? APIProblem, problem.code == "workspace_access_removed" {
            clearPrivateViews(); workspaceID = ""; api.workspaceID = ""; self.error = "Workspace access was removed. Choose another workspace."
            Task { do { try await reloadIdentity(); if let id = session?.workspaces.first?.id { await switchWorkspace(id) } } catch { handle(error) } }; return
        }
        self.error = error.localizedDescription
        if let problem = error as? APIProblem, problem.status == 401 { endSession() }
    }
    func restore() async {
        guard let token = Keychain.read("session") else { return }; api.token = token
        do { session = try await api.request("/v1/me"); api.userID = session?.user.id ?? ""; if let id = session?.workspaces.first?.id { await switchWorkspace(id) } } catch { handle(error) }
    }
    func acceptIdentitySession(_ value: Session) async { api.token = value.token; api.userID = value.user.id; Keychain.write(value.token, account: "session"); session = SessionSnapshot(user: value.user, csrf_token: value.csrf_token, workspaces: value.workspaces); if let id = value.workspaces.first?.id { await switchWorkspace(id) } }
    func reloadIdentity() async throws { let value: SessionSnapshot = try await api.request("/v1/me"); session = value; api.userID = value.user.id; NativePushController.shared.sessionChanged(api: api, session: value) }
    #if DEBUG
    func loginFixture(_ userID: String) async {
        busy = true; defer { busy = false }
        do {
            let value: Session = try await api.request("/v1/auth/dev-session", method: "POST", body: api.encoded(DevSessionRequest(user_id: userID)))
            api.token = value.token; api.userID = value.user.id; Keychain.write(value.token, account: "session")
            session = SessionSnapshot(user: value.user, csrf_token: value.csrf_token, workspaces: value.workspaces)
            if let id = value.workspaces.first?.id { await switchWorkspace(id) }
        } catch { handle(error) }
    }
    #endif
    private func clearPrivateViews() {
        suppressDraft = true; defer { suppressDraft = false }
        scope = UUID(); draftRevision += 1; streamTask?.cancel(); pollTask?.cancel(); catalog = nil; lyrics = ""; style = ""; parameters = [:]; pendingUploads = []; unavailableAssetIDs = []; projects = []; jobs = []; capabilities = []; wallet = nil; selectedJob = nil; streamedText = ""; quote = nil; inputAssets = []; prompt = ""; projectID = ""; capabilityID = "auto"; modeGroup = .text; difficulty = .standard; providerConsent = false; inlineNotice = ""; idempotencyKey = ""; pendingQuoteID = nil; submissionAttempted = false
    }
    func switchWorkspace(_ id: String) async {
        guard session?.workspaces.contains(where: { $0.id == id }) == true else { return }
        NativePushController.shared.sessionChanged(api: api, session: session)
        saveDraft(); clearPrivateViews(); workspaceID = id; api.workspaceID = id
        var savedAssets: [String] = []
        if let user = session?.user.id, let value = Keychain.read(DraftIdentity.key(userID: user, workspaceID: id)) {
            suppressDraft = true
            if let data = value.data(using: .utf8), let draft = try? JSONDecoder().decode(NativeDraft.self, from: data) { modeGroup = draft.group; difficulty = draft.difficulty; capabilityID = draft.capabilityID; prompt = draft.prompt; lyrics = draft.lyrics ?? ""; style = draft.style ?? ""; parameters = draft.parameters ?? [:]; projectID = draft.projectID ?? ""; savedAssets = draft.assetIDs ?? [] } else { prompt = value }
            suppressDraft = false
        }
        let generation = scope
        await refresh()
        guard generation == scope, session != nil else { return }
        var restored: [Asset] = []; var missing: [String] = []
        for id in savedAssets.prefix(20) { do { let asset: Asset = try await api.request("/v1/assets/\(id)"); restored.append(asset) } catch { missing.append(id) } }
        if generation == scope { suppressDraft = true; inputAssets = restored; unavailableAssetIDs = missing; suppressDraft = false; saveDraft(); Task { await self.resumeUploads() } }
        if let key = pendingKey(), let saved = Keychain.read(key)?.data(using: .utf8), let pending = try? JSONDecoder().decode(PendingSubmission.self, from: saved) { pendingQuoteID = pending.quoteID; idempotencyKey = pending.key; submissionAttempted = true; inlineNotice = "Recovering the previous creation with its original quote."; await submitPending(quoteID: pending.quoteID, key: pending.key) }
        if let data = Keychain.read("pending_push")?.data(using: .utf8), let target = try? JSONDecoder().decode(NativeJobPushTarget.self, from: data) { Keychain.write(nil, account: "pending_push"); await openPush(target) }
        if let id = Keychain.read("pending_job") { Keychain.write(nil, account: "pending_job"); await observe(id) }
    }
    func refreshInputAssets() async { let generation = scope; var updated: [Asset] = []; for asset in inputAssets where ["uploading", "scanning"].contains(asset.state) { do { let value: Asset = try await api.request("/v1/assets/\(asset.id)"); updated.append(value) } catch { if generation == scope { handle(error) } } }; guard generation == scope else { return }; if !updated.isEmpty { suppressDraft = true; inputAssets = inputAssets.map { old in updated.first { $0.id == old.id } ?? old }; suppressDraft = false; saveDraft() } }
    func saveDraft() {
        guard !suppressDraft, let user = session?.user.id, !workspaceID.isEmpty, let data = try? JSONEncoder().encode(NativeDraft(prompt: prompt, group: modeGroup, difficulty: difficulty, capabilityID: capabilityID, parameters: parameters, projectID: projectID, assetIDs: inputAssets.map(\.id) + unavailableAssetIDs, lyrics: lyrics, style: style)), let value = String(data: data, encoding: .utf8) else { return }
        Keychain.write(value, account: DraftIdentity.key(userID: user, workspaceID: workspaceID))
    }
    func refresh() async {
        let generation = scope
        do {
            async let c: Capabilities = api.request("/v1/capabilities")
            async let p: ProjectList = api.allProjects()
            async let j: JobList = api.allJobs()
            async let w: Credits = api.request("/v1/billing/credits")
            async let uploads: PendingUploadList = api.request("/v1/assets/uploads")
            let result = try await (c,p,j,w,uploads); guard generation == scope else { return }
            catalog = result.0; capabilities = result.0.capabilities; projects = result.1.items; jobs = result.2.items; wallet = result.3; pendingUploads = result.4.items
            if projectID.isEmpty { suppressDraft = true; projectID = projects.first { $0.is_archived != true }?.id ?? ""; suppressDraft = false }
            // An explicit model that disappears stays unavailable; never replace it silently.
            if let job = selectedJob { await observe(job.id) }
        } catch { if generation == scope { handle(error) } }
    }
    func createProject(_ name: String) async {
        guard !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        do { let project: Project = try await api.request("/v1/projects", method: "POST", body: api.encoded(ProjectCreate(name: name))); projects.insert(project, at: 0); projectID = project.id } catch { handle(error) }
    }
    func resumeUploads() async {
        let generation = scope
        let recovered = await BackgroundUploads.shared.recover(api: api)
        guard generation == scope else { return }
        for asset in recovered where asset.project_id == projectID { inputAssets.removeAll { $0.id == asset.id }; inputAssets.append(asset) }
        await refresh()
    }
    func removeAttachment(_ asset: Asset) async {
        do {
            if asset.state == "uploading" { try await BackgroundUploads.shared.abort(assetID: asset.id, api: api) }
            inputAssets.removeAll { $0.id == asset.id }; pendingUploads.removeAll { $0.asset.id == asset.id }
        } catch { handle(error) }
    }
    func removeMissingAttachment(_ id: String) { unavailableAssetIDs.removeAll { $0 == id }; saveDraft() }
    func generate() async {
        guard canGenerate else { return }
        busy = true; defer { busy = false }
        // Recover prior intent before requiring a current model, catalog or editable draft.
        if submissionAttempted, let pendingQuoteID { await submitPending(quoteID: pendingQuoteID, key: idempotencyKey); return }
        guard let visibleTerms = displayedTerms else { return }
        let generation = scope, revision = draftRevision
        if let prepared = quote, !DraftIdentity.quoteExpired(prepared) { await submitPrepared(prepared); return }
        let refreshingExpired = quote != nil
        do {
            if projectID.isEmpty {
                let project: Project = try await api.request("/v1/projects", method: "POST", body: api.encoded(ProjectCreate(name: String(prompt.prefix(60)))))
                guard generation == scope, revision == draftRevision else { return }
                projects.insert(project, at: 0); suppressDraft = true; projectID = project.id; suppressDraft = false; saveDraft()
            }
            let capability = selectedCapability
            let input = JobInput(prompt: prompt, asset_ids: inputAssets.map(\.id), lyrics: capability?.inputs?.contains("lyrics") == true ? lyrics : nil, style: capability?.inputs?.contains("style") == true ? style : nil, master_asset_id: nil, master_offset_ms: nil)
            let consent = capability?.external == true ? Consent(accepted: providerConsent, provider: capability?.provider ?? "", region: NativeCreateRules.providerField(capability, "region"), retention_policy: NativeCreateRules.providerField(capability, "retention"), policy_version: NativeCreateRules.providerField(capability, "policy_version"), accepted_at: ISO8601DateFormatter().string(from: Date())) : nil
            let request = QuoteRequest(project_id: projectID, capability_id: capabilityID, mode_group: modeGroup.rawValue, task_type: capability.map { ["research_brief", "deep_research"].contains($0.mode) ? "research" : $0.mode } ?? modeGroup.task, difficulty: difficulty.rawValue, selection: capabilityID == "auto" ? "auto" : "explicit", input: input, parameters: parameters, consent: consent)
            let prepared: Quote = try await api.request("/v1/quotes", method: "POST", body: api.encoded(request))
            guard generation == scope, revision == draftRevision else { return }
            if capabilityID != "auto", prepared.capability_id != capabilityID || prepared.model_id != visibleTerms.modelID { inlineNotice = "The selected model is unavailable. Choose a model explicitly; no job was submitted."; return }
            if capability?.external == true, CreateTerms(quote: prepared) != visibleTerms { providerConsent = false; inlineNotice = "Provider terms changed. Reloading the inline terms; accept the provider scope again before creating."; await refresh(); return }
            quote = prepared; idempotencyKey = UUID().uuidString; submissionAttempted = false
            if refreshingExpired || CreateTerms(quote: prepared) != visibleTerms {
                inlineNotice = refreshingExpired ? "The previous price expired. Current terms are shown below. Tap Create to use them." : "The model or terms changed. Current terms are shown below. Tap Create to use them."
                return
            }
            await submitPrepared(prepared)
        } catch { if generation == scope { handle(error) } }
    }
    private func submitPrepared(_ prepared: Quote) async {
        guard !DraftIdentity.quoteExpired(prepared) else { inlineNotice = "The price expired. Tap Create to refresh the terms."; return }
        submissionAttempted = true; pendingQuoteID = prepared.id
        if let key = pendingKey(), let data = try? JSONEncoder().encode(PendingSubmission(quoteID: prepared.id, key: idempotencyKey)) { Keychain.write(String(data: data, encoding: .utf8), account: key) }
        await submitPending(quoteID: prepared.id, key: idempotencyKey)
    }
    private func submitPending(quoteID: String, key: String) async {
        let generation = scope
        let priorBusy = busy; busy = true; defer { busy = priorBusy }
        do {
            let job: Job = try await api.request("/v1/jobs", method: "POST", body: api.encoded(JobCreate(quote_id: quoteID)), idempotencyKey: key)
            guard generation == scope else { return }
            if let key = pendingKey() { Keychain.write(nil, account: key) }
            quote = nil; submissionAttempted = false; pendingQuoteID = nil; selectedJob = job; await observe(job.id)
        } catch {
            guard generation == scope else { return }
            if let problem = error as? APIProblem, problem.code == "stale_quote" {
                if let key = pendingKey() { Keychain.write(nil, account: key) }
                quote = nil; submissionAttempted = false; pendingQuoteID = nil; idempotencyKey = ""; inlineNotice = "The previous price expired. Check the current model and maximum credits, then tap Create again."; await refresh()
            } else { handle(error) }
        }
    }
    func observe(_ id: String) async {
        streamTask?.cancel(); pollTask?.cancel(); let generation = scope
        do { let job: Job = try await api.request("/v1/jobs/\(id)"); guard generation == scope else { return }; selectedJob = job; streamedText = job.output_text; cursors[id] = job.event_cursor; if DraftIdentity.terminal(job.state) { wallet = try await api.request("/v1/billing/credits"); cancellationPending = false; return } } catch { handle(error); return }
        streamTask = Task { [weak self] in
            guard let self else { return }
            do { try await api.stream(jobID: id, cursor: cursors[id] ?? "") { [weak self] event in
                guard let self, self.scope == generation, event.job_id == id else { return }
                let prior = Int64(self.cursors[id]?.split(separator: ":").last ?? "0") ?? 0
                guard event.sequence > prior else { return }; self.cursors[id] = event.id
                if event.type == "token", let value = event.data["token"] ?? event.data["delta"] ?? event.data["text"], case .string(let token) = value { self.streamedText += token }
            } } catch { if !Task.isCancelled, generation == scope { connectionMessage = "Live updates paused. Recovering from job status." } }
        }
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(1500)); guard let self, self.scope == generation, !Task.isCancelled else { return }
                do { let job: Job = try await api.request("/v1/jobs/\(id)"); guard generation == scope else { return }; selectedJob = job; streamedText = job.output_text; cursors[id] = job.event_cursor; jobs.removeAll { $0.id == id }; jobs.insert(job, at: 0)
                    if DraftIdentity.terminal(job.state) { streamTask?.cancel(); cancellationPending = false; wallet = try await api.request("/v1/billing/credits"); return }
                } catch { handle(error); return }
            }
        }
    }
    func cancel() async {
        guard let job = selectedJob else { return }; cancellationPending = true
        do { let action = job.mode == "text" ? "stop" : "cancel"; selectedJob = try await api.request("/v1/jobs/\(job.id)/\(action)", method: "POST", body: Data("{}".utf8)); await observe(job.id) } catch { cancellationPending = false; handle(error) }
    }
    func endSession() { NativePushController.shared.sessionChanged(api: api, session: nil); clearPrivateViews(); session = nil; api.token = ""; api.userID = ""; Keychain.write(nil, account: "session") }
    func openPush(_ target: NativeJobPushTarget) async { guard let session else { if let data = try? JSONEncoder().encode(target), let raw = String(data: data, encoding: .utf8) { Keychain.write(raw, account: "pending_push") }; return }; guard session.user.id == target.expected_user_id, session.workspaces.contains(where: { $0.id == target.workspace_id }) else { error = "This notification is unavailable for the signed-in account."; return }; Keychain.write(nil, account: "pending_push"); if workspaceID != target.workspace_id { await switchWorkspace(target.workspace_id) }; guard self.session?.user.id == target.expected_user_id, workspaceID == target.workspace_id else { return }; await observe(target.job_id) }
    func logout() async { let retiring = API(baseURL: api.baseURL); retiring.token = api.token; retiring.workspaceID = api.workspaceID; endSession(); do { let _: EmptyResponse = try await retiring.request("/v1/auth/logout", method: "POST") } catch { /* Local signout and persisted push revocation remain effective offline. */ } }

}
