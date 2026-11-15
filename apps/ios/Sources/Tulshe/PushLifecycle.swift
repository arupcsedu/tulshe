import Foundation
import SwiftUI
import UserNotifications
import UIKit
import CryptoKit

@MainActor final class NativePushController: ObservableObject {
    static let shared = NativePushController()
    @Published var state: NativePushDeviceState { didSet { persist() } }
    @Published var configuration: PushConfiguration?
    @Published var permissionGranted = false
    private var api: API?
    private var syncTask: Task<Void, Never>?
    static var buildEnabled: Bool { Bundle.main.object(forInfoDictionaryKey: "TulshePushEnabled") as? Bool == true }
    var ready: Bool { Self.buildEnabled && configuration?.enabled == true && configuration?.consent_version == "push-job-status-v1" && configuration?.platforms.ios?.enabled == true && configuration?.platforms.ios?.app_ids.contains(Bundle.main.bundleIdentifier ?? "") == true }
    init() { if let data = Keychain.read("push_device_v1")?.data(using: .utf8), let saved = try? JSONDecoder().decode(NativePushDeviceState.self, from: data) { state = saved } else { state = NativePushDeviceState(installationID: UUID().uuidString.lowercased(), deviceSecret: SystemIdentity.random()) }; persist() }
    private func persist() { if let data = try? JSONEncoder().encode(state), let value = String(data: data, encoding: .utf8) { Keychain.write(value, account: "push_device_v1") } }
    private func fingerprint(_ token: String) -> String { SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined() }
    private func ticket(revision: Int64, workspace: String? = nil) -> NativePushRevocation? { guard let registration = state.registration else { return nil }; return NativePushRevocation(installation_id: registration.installation_id, binding_id: registration.binding_id, revocation_secret: state.revocationSecret, client_revision: revision, workspace_id: workspace) }
    func sessionChanged(api: API, session: SessionSnapshot?) {
        self.api = api
        guard let session else { state.revision += 1; if let value = ticket(revision: state.revision) { state.revocations.append(value) }; state.activeUserID = nil; state.sessionFingerprint = ""; state.registration = nil; state.pending = nil; state.status = "Notifications off"; UIApplication.shared.unregisterForRemoteNotifications(); UNUserNotificationCenter.current().removeAllDeliveredNotifications(); schedule(); return }
        let user = session.user.id; let scopes = state.scopes[user, default: []].filter { id in session.workspaces.contains { $0.id == id } }; let auth = fingerprint(api.token)
        let changed = state.activeUserID != user || state.sessionFingerprint != auth || scopes != state.scopes[user, default: []]
        if changed { state.revision += 1; state.pending = nil }
        if state.activeUserID != user || state.bindingID.isEmpty { if let previous = ticket(revision: state.revision) { state.revocations.append(previous); state.revision += 1 }; state.bindingID = UUID().uuidString.lowercased(); state.revocationSecret = SystemIdentity.random(); state.registration = nil; state.seen = [] }
        if scopes.isEmpty, state.registration != nil { if let previous = ticket(revision: state.revision) { state.revocations.append(previous) }; state.revision += 1; state.registration = nil; UNUserNotificationCenter.current().removeAllDeliveredNotifications() }
        state.ownerUserID = user; state.activeUserID = user; state.sessionFingerprint = auth; state.scopes[user] = scopes
        if !scopes.isEmpty || !state.revocations.isEmpty { schedule() }
    }
    func refresh() async {
        if let api { configuration = try? await api.request("/v1/push/config") }
        let settings = await UNUserNotificationCenter.current().notificationSettings(); permissionGranted = [.authorized, .provisional, .ephemeral].contains(settings.authorizationStatus)
        if !permissionGranted, state.registration != nil { state.revision += 1; if let value = ticket(revision: state.revision) { state.revocations.append(value) }; state.registration = nil; state.pending = nil; state.status = "Notification permission is off"; UIApplication.shared.unregisterForRemoteNotifications() }
        if let user = state.activeUserID, !state.scopes[user, default: []].isEmpty, ready, permissionGranted { UIApplication.shared.registerForRemoteNotifications() }
        if !state.revocations.isEmpty || state.activeUserID != nil { schedule() }
    }
    func consent(user: String, workspace: String, enabled: Bool) async {
        if enabled { guard ready else { return }; do { let granted = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .badge, .sound]); permissionGranted = granted; guard granted else { state.status = "Notification permission is off"; return } } catch { state.status = "Notification permission is unavailable"; return } }
        state.revision += 1; state.pending = nil; var scopes = Set(state.scopes[user, default: []]); if enabled { scopes.insert(workspace) } else { scopes.remove(workspace); if let value = ticket(revision: state.revision, workspace: workspace) { state.revocations.append(value) }; UNUserNotificationCenter.current().removeAllDeliveredNotifications() }; state.scopes[user] = scopes.sorted(); state.status = enabled ? "Registration pending" : "Notifications off"
        if enabled { UIApplication.shared.registerForRemoteNotifications() } else if scopes.isEmpty { UIApplication.shared.unregisterForRemoteNotifications(); state.token = nil }
        schedule()
    }
    func receivedToken(_ value: Data) { guard Self.buildEnabled else { return }; let token = value.map { String(format: "%02x", $0) }.joined(); if state.token != token { state.token = token; state.revision += 1; state.pending = nil }; schedule() }
    func registrationFailed() { state.status = "Notification registration is unavailable" }
    private func schedule() { syncTask?.cancel(); syncTask = Task { await synchronize() } }
    func synchronize() async {
        guard let api else { return }
        do {
            for value in state.revocations {
                let _: EmptyResponse = try await api.request("/v1/push/installations/\(value.installation_id)/revoke", method: "POST", body: api.encoded(value.wire))
                state.revocations.removeAll { $0.installation_id == value.installation_id && $0.client_revision == value.client_revision }
                if state.activeUserID != nil && state.revision <= value.client_revision { state.revision = value.client_revision + 1 }
            }
            guard ready, permissionGranted, let user = state.activeUserID, user == api.userID, !api.token.isEmpty, let token = state.token, let appID = Bundle.main.bundleIdentifier else { return }
            let revision = state.revision; let sessionToken = api.token
            let session: SessionSnapshot = try await api.request("/v1/me")
            guard state.revision == revision, state.activeUserID == user, session.user.id == user, api.token == sessionToken else { return }
            let scopes = state.scopes[user, default: []].filter { id in session.workspaces.contains { $0.id == id } }
            guard !scopes.isEmpty else { return }
            if scopes != state.scopes[user, default: []] { state.scopes[user] = scopes; state.revision += 1; state.pending = nil }
            if state.sessionFingerprint != fingerprint(api.token) { state.sessionFingerprint = fingerprint(api.token); state.revision += 1; state.pending = nil }
            let request = state.pending ?? PushRegistrationRequest(installation_id: state.installationID, device_secret: state.deviceSecret, binding_id: state.bindingID, revocation_secret: state.revocationSecret, client_revision: max(1, state.revision), platform: "ios", app_id: appID, token: token, workspace_ids: scopes, permission: "granted", consent_version: "push-job-status-v1")
            state.pending = request
            let response: PushRegistration = try await api.request("/v1/push/installations", method: "POST", body: api.encoded(request))
            guard state.revision == request.client_revision, state.activeUserID == user, api.token == sessionToken else { return }; state.registration = response; state.pending = nil; state.status = "Job notifications on"
        } catch is CancellationError { return } catch { state.status = "Notification registration paused; retry when connected" }
    }
    func foregroundPresentation(_ object: [AnyHashable: Any]) -> Bool { guard Self.buildEnabled, let value = NativeJobPushRules.envelope(object), NativeJobPushRules.shouldDisplay(value, state: state, sessionPresent: Keychain.read("session") != nil, permission: permissionGranted) else { return false }; state.seen = Array((state.seen + [value.event_id]).suffix(128)); return true }
    func notificationTarget(_ object: [AnyHashable: Any]) -> NativeJobPushTarget? { guard Self.buildEnabled, let value = NativeJobPushRules.envelope(object) else { return nil }; return NativeJobPushRules.target(value, state: state) }
}

struct NativeJobNotificationSettings: View {
    @EnvironmentObject var store: WorkspaceStore
    @ObservedObject var push = NativePushController.shared
    var body: some View { Section("Job notifications") { Text("Get a generic alert when jobs finish. Prompts, outputs and download links are never included.").font(.caption); Toggle("Notify me about this workspace", isOn: Binding(get: { push.state.scopes[store.session?.user.id ?? "", default: []].contains(store.workspaceID) }, set: { value in guard let user = store.session?.user.id else { return }; Task { await push.consent(user: user, workspace: store.workspaceID, enabled: value) } })).disabled(!push.ready && !push.state.scopes[store.session?.user.id ?? "", default: []].contains(store.workspaceID)); Text(push.ready ? push.state.status : "Notifications are unavailable in this build or environment.").font(.caption); if push.ready, !push.permissionGranted, let url = URL(string: UIApplication.openSettingsURLString) { Link("Open notification settings", destination: url) }; Button("Refresh notification status") { Task { await push.refresh() } } }.task { await push.refresh() } }
}
