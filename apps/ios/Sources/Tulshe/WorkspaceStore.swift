import Foundation
import SwiftUI

@MainActor
final class WorkspaceStore: ObservableObject {
    let api = API()
    @Published var session: SessionSnapshot?
    @Published var workspaceID = ""
    @Published var projects: [Project] = []
    @Published var capabilities: [Capability] = []
    @Published var jobs: [Job] = []
    @Published var wallet: Credits?
    @Published var projectID = ""
    @Published var capabilityID = "text-standard" { didSet { quote = nil } }
    @Published var prompt = "" { didSet { saveDraft(); quote = nil } }
    @Published var inputAssets: [Asset] = []
    @Published var quote: Quote?
    @Published var selectedJob: Job?
    @Published var streamedText = ""
    @Published var error: String?
    @Published var busy = false
    @Published var connectionMessage = ""
    @Published var cancellationPending = false
    private var idempotencyKey = ""
    private var suppressDraft = false
    private var scope = UUID()
    private var streamTask: Task<Void, Never>?
    private var pollTask: Task<Void, Never>?
    private var cursors: [String: String] = [:]
    var workspace: Workspace? { session?.workspaces.first { $0.id == workspaceID } }
    var canCreate: Bool { !["viewer", "billing_manager"].contains(workspace?.role ?? "viewer") }
    var selectedCapability: Capability? { capabilities.first { $0.id == capabilityID } }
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
        suppressDraft = true; defer { suppressDraft = false }; scope = UUID(); streamTask?.cancel(); pollTask?.cancel(); projects = []; jobs = []; capabilities = []; wallet = nil; selectedJob = nil; streamedText = ""; quote = nil; inputAssets = []; prompt = ""; projectID = ""
    }
    func switchWorkspace(_ id: String) async {
        guard session?.workspaces.contains(where: { $0.id == id }) == true else { return }
        saveDraft(); clearPrivateViews(); workspaceID = id; api.workspaceID = id
        if let user = session?.user.id { prompt = Keychain.read(DraftIdentity.key(userID: user, workspaceID: id)) ?? "" }
        await refresh()
        if let id = Keychain.read("pending_job") { Keychain.write(nil, account: "pending_job"); await observe(id) }
    }
    func saveDraft() {
        guard !suppressDraft, let user = session?.user.id, !workspaceID.isEmpty else { return }
        Keychain.write(prompt, account: DraftIdentity.key(userID: user, workspaceID: workspaceID))
    }
    func refresh() async {
        let generation = scope
        do {
            async let c: Capabilities = api.request("/v1/capabilities")
            async let p: ProjectList = api.request("/v1/projects")
            async let j: JobList = api.request("/v1/jobs")
            async let w: Credits = api.request("/v1/billing/credits")
            let result = try await (c,p,j,w); guard generation == scope else { return }
            capabilities = result.0.capabilities; projects = result.1.items; jobs = result.2.items; wallet = result.3
            if projectID.isEmpty { projectID = projects.first?.id ?? "" }
            if !capabilities.contains(where: { $0.id == capabilityID }) { capabilityID = capabilities.first?.id ?? "" }
            if let job = selectedJob { await observe(job.id) }
        } catch { if generation == scope { handle(error) } }
    }
    func createProject(_ name: String) async {
        guard !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        do { let project: Project = try await api.request("/v1/projects", method: "POST", body: api.encoded(ProjectCreate(name: name))); projects.insert(project, at: 0); projectID = project.id } catch { handle(error) }
    }
    func review() async {
        guard !prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, canCreate else { return }
        busy = true; defer { busy = false }
        do {
            if projectID.isEmpty { await createProject(String(prompt.prefix(60))) }; guard !projectID.isEmpty else { return }
            let input = JobInput(prompt: prompt, asset_ids: inputAssets.map(\.id), lyrics: nil, style: nil, master_asset_id: nil, master_offset_ms: nil)
            quote = try await api.request("/v1/quotes", method: "POST", body: api.encoded(QuoteRequest(project_id: projectID, capability_id: capabilityID, input: input, parameters: [:], consent: nil)))
            idempotencyKey = UUID().uuidString
        } catch { handle(error) }
    }
    func submit() async {
        guard let quote, !DraftIdentity.quoteExpired(quote) else { error = "This quote expired. Review again to refresh it."; return }
        busy = true; defer { busy = false }
        do {
            let job: Job = try await api.request("/v1/jobs", method: "POST", body: api.encoded(JobCreate(quote_id: quote.id)), idempotencyKey: idempotencyKey)
            self.quote = nil; selectedJob = job; await observe(job.id)
        } catch { handle(error) }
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
