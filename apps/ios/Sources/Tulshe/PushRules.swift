import Foundation

typealias NativeJobPushEnvelope = JobPushPayload
struct NativeJobPushTarget: Codable, Equatable { let job_id: String; let workspace_id: String; let expected_user_id: String }
struct NativePushRevocation: Codable, CustomStringConvertible {
    let installation_id: String
    let binding_id: String
    let revocation_secret: String
    let client_revision: Int64
    let workspace_id: String?
    var description: String { "NativePushRevocation(redacted)" }
    var wire: PushRevokeRequest { PushRevokeRequest(binding_id: binding_id, revocation_secret: revocation_secret, client_revision: client_revision, workspace_id: workspace_id) }
}
struct NativePushDeviceState: Codable, CustomStringConvertible {
    let installationID: String
    let deviceSecret: String
    var revision: Int64 = 0
    var ownerUserID: String?
    var activeUserID: String?
    var sessionFingerprint = ""
    var bindingID = ""
    var revocationSecret = ""
    var token: String?
    var scopes: [String: [String]] = [:]
    var pending: PushRegistrationRequest?
    var registration: PushRegistration?
    var revocations: [NativePushRevocation] = []
    var seen: [String] = []
    var status = "Notifications off"
    var description: String { "NativePushDeviceState(redacted)" }
}
enum NativeJobPushRules {
    static func opaque(_ value: String) -> Bool { value.range(of: "^[A-Za-z0-9_-]{1,128}$", options: .regularExpression) != nil }
    static func uuid(_ value: String) -> Bool { UUID(uuidString: value)?.uuidString.lowercased() == value.lowercased() }
    static func valid(_ value: NativeJobPushEnvelope) -> Bool { value.version == "1" && [value.event_id, value.installation_id, value.binding_id].allSatisfy(uuid) && [value.job_id, value.workspace_id].allSatisfy(opaque) && ["completed", "partial", "failed", "cancelled"].contains(value.state) }
    static func envelope(_ object: [AnyHashable: Any]) -> NativeJobPushEnvelope? { guard let fields = object["tulshe"] as? [String: Any], JSONSerialization.isValidJSONObject(fields), let data = try? JSONSerialization.data(withJSONObject: fields), let value = try? JSONDecoder().decode(NativeJobPushEnvelope.self, from: data), valid(value) else { return nil }; return value }
    static func shouldDisplay(_ value: NativeJobPushEnvelope, state: NativePushDeviceState, sessionPresent: Bool, permission: Bool) -> Bool { valid(value) && permission && sessionPresent && state.activeUserID != nil && state.activeUserID == state.ownerUserID && value.installation_id.lowercased() == state.installationID.lowercased() && value.binding_id.lowercased() == state.bindingID.lowercased() && state.scopes[state.activeUserID ?? "", default: []].contains(value.workspace_id) && !state.seen.contains(value.event_id) }
    static func target(_ value: NativeJobPushEnvelope, state: NativePushDeviceState) -> NativeJobPushTarget? { guard valid(value), let owner = state.ownerUserID, value.installation_id.lowercased() == state.installationID.lowercased(), value.binding_id.lowercased() == state.bindingID.lowercased(), state.scopes[owner, default: []].contains(value.workspace_id) else { return nil }; return NativeJobPushTarget(job_id: value.job_id, workspace_id: value.workspace_id, expected_user_id: owner) }
    static func link(_ target: NativeJobPushTarget) -> URL? { var url = URLComponents(); url.scheme = "tulshe"; url.host = "job"; url.path = "/" + target.job_id; url.queryItems = [URLQueryItem(name: "workspace_id", value: target.workspace_id), URLQueryItem(name: "expected_user_id", value: target.expected_user_id)]; return url.url }
    static func parseLink(_ url: URL) -> NativeJobPushTarget? { guard url.scheme == "tulshe", url.host == "job", url.user == nil, url.password == nil, url.pathComponents.count == 2, let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems, let workspace = items.first(where: { $0.name == "workspace_id" })?.value, let user = items.first(where: { $0.name == "expected_user_id" })?.value, let job = url.pathComponents.last, [workspace, user, job].allSatisfy(opaque) else { return nil }; return NativeJobPushTarget(job_id: job, workspace_id: workspace, expected_user_id: user) }
}
