import Foundation
import SwiftUI

@MainActor
final class WorkspaceStore: ObservableObject {
    let api = API()
    @Published var session: SessionSnapshot?
    @Published var workspaceID = ""
    @Published var catalog: Capabilities?
    @Published var capabilities: [Capability] = []
    @Published var projects: [Project] = []
    @Published var jobs: [Job] = []
    @Published var wallet: Credits?
    @Published var projectID = "" { didSet { invalidateDraft() } }
    @Published var modeGroup: CreateGroup = .text { didSet { if oldValue != modeGroup { capabilityID = "auto"; providerConsent = false; parameters = [:] }; invalidateDraft(); saveDraft() } }
    @Published var difficulty: CreateDifficulty = .standard { didSet { invalidateDraft(); saveDraft() } }
    @Published var capabilityID = "auto" { didSet { if oldValue != capabilityID { providerConsent = false; parameters = [:] }; invalidateDraft(); saveDraft() } }
    @Published var prompt = "" { didSet { invalidateDraft(); saveDraft() } }
    @Published var parameters: [String: JSONValue] = [:] { didSet { invalidateDraft(); saveDraft() } }
    @Published var inputAssets: [Asset] = [] { didSet { invalidateDraft() } }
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
    var inputError: String? { NativeCreateRules.parameterError(selectedCapability, parameters) ?? (modeGroup == .image ? NativeCreateRules.imageInputError(selectedCapability, inputAssets) : nil) }
    var canGenerate: Bool { if submissionAttempted { return !busy && session != nil }; return !busy && canCreate && !prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && inputAssets.allSatisfy { $0.state == "ready" } && preview.available && hasRequiredConsent && hasFunds && inputError == nil }
    private func pendingKey() -> String? { session.map { "pending:\($0.user.id):\(workspaceID)" } }
    private func invalidateDraft() {
        guard !suppressDraft, !submissionAttempted else { return }
        draftRevision += 1; quote = nil; idempotencyKey = ""; submissionAttempted = false; inlineNotice = ""
    }
    func handle(_ error: Error) {
        self.error = error.localizedDescription
        if let problem = error as? APIProblem, problem.status == 401 { clearPrivateViews(); session = nil; Keychain.write(nil, account: "session") }
    }
    func restore() async {
        guard let token = Keychain.read("session") else { return }; api.token = token
        do { session = try await api.request("/v1/me"); if let id = session?.workspaces.first?.id { await switchWorkspace(id) } } catch { handle(error) }
    }
    #if DEBUG
    func loginFixture(_ userID: String) async {
        busy = true; defer { busy = false }
        do {
            let value: Session = try await api.request("/v1/auth/dev-session", method: "POST", body: api.encoded(DevSessionRequest(user_id: userID)))
            api.token = value.token; Keychain.write(value.token, account: "session")
            session = SessionSnapshot(user: value.user, csrf_token: value.csrf_token, workspaces: value.workspaces)
            if let id = value.workspaces.first?.id { await switchWorkspace(id) }
        } catch { handle(error) }
    }
    #endif
    private func clearPrivateViews() {
        suppressDraft = true; defer { suppressDraft = false }
        scope = UUID(); draftRevision += 1; streamTask?.cancel(); pollTask?.cancel(); catalog = nil; parameters = [:]; projects = []; jobs = []; capabilities = []; wallet = nil; selectedJob = nil; streamedText = ""; quote = nil; inputAssets = []; prompt = ""; projectID = ""; capabilityID = "auto"; modeGroup = .text; difficulty = .standard; providerConsent = false; inlineNotice = ""; idempotencyKey = ""; pendingQuoteID = nil; submissionAttempted = false
    }
    func switchWorkspace(_ id: String) async {
        guard session?.workspaces.contains(where: { $0.id == id }) == true else { return }
        saveDraft(); clearPrivateViews(); workspaceID = id; api.workspaceID = id
        if let user = session?.user.id, let value = Keychain.read(DraftIdentity.key(userID: user, workspaceID: id)) {
            suppressDraft = true
            if let data = value.data(using: .utf8), let draft = try? JSONDecoder().decode(NativeDraft.self, from: data) { modeGroup = draft.group; difficulty = draft.difficulty; capabilityID = draft.capabilityID; prompt = draft.prompt; parameters = draft.parameters ?? [:] } else { prompt = value }
            suppressDraft = false
        }
        await refresh()
        if let key = pendingKey(), let saved = Keychain.read(key)?.data(using: .utf8), let pending = try? JSONDecoder().decode(PendingSubmission.self, from: saved) { pendingQuoteID = pending.quoteID; idempotencyKey = pending.key; submissionAttempted = true; inlineNotice = "Recovering the previous creation with its original quote."; await submitPending(quoteID: pending.quoteID, key: pending.key) }
        if let id = Keychain.read("pending_job") { Keychain.write(nil, account: "pending_job"); await observe(id) }
    }
    func saveDraft() {
        guard !suppressDraft, let user = session?.user.id, !workspaceID.isEmpty, let data = try? JSONEncoder().encode(NativeDraft(prompt: prompt, group: modeGroup, difficulty: difficulty, capabilityID: capabilityID, parameters: parameters)), let value = String(data: data, encoding: .utf8) else { return }
        Keychain.write(value, account: DraftIdentity.key(userID: user, workspaceID: workspaceID))
    }
    func refresh() async {
        let generation = scope
        do {
            async let c: Capabilities = api.request("/v1/capabilities")
            async let p: ProjectList = api.request("/v1/projects")
            async let j: JobList = api.request("/v1/jobs")
            async let w: Credits = api.request("/v1/billing/credits")
            let result = try await (c,p,j,w); guard generation == scope else { return }
            catalog = result.0; capabilities = result.0.capabilities; projects = result.1.items; jobs = result.2.items; wallet = result.3
            if projectID.isEmpty { suppressDraft = true; projectID = projects.first?.id ?? ""; suppressDraft = false }
            // An explicit model that disappears stays unavailable; never replace it silently.
            if let job = selectedJob { await observe(job.id) }
        } catch { if generation == scope { handle(error) } }
    }
    func createProject(_ name: String) async {
        guard !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        do { let project: Project = try await api.request("/v1/projects", method: "POST", body: api.encoded(ProjectCreate(name: name))); projects.insert(project, at: 0); projectID = project.id } catch { handle(error) }
    }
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
                projects.insert(project, at: 0); suppressDraft = true; projectID = project.id; suppressDraft = false
            }
            let input = JobInput(prompt: prompt, asset_ids: inputAssets.map(\.id), lyrics: nil, style: nil, master_asset_id: nil, master_offset_ms: nil)
            let capability = selectedCapability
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
    func logout() async {
        do { let _: EmptyResponse = try await api.request("/v1/auth/logout", method: "POST"); clearPrivateViews(); session = nil; api.token = ""; Keychain.write(nil, account: "session") } catch { handle(error) }
    }
}
