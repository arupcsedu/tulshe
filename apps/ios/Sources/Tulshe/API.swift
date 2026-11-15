import Foundation
import Security
import CryptoKit

struct APIProblem: Error, LocalizedError {
    let status: Int
    let code: String
    let message: String
    var errorDescription: String? { message }
}

@MainActor
final class API {
    let baseURL: URL
    var token = ""
    var userID = ""
    var workspaceID = ""
    init(baseURL: URL = URL(string: ProcessInfo.processInfo.environment["TULSHE_API_URL"] ?? "http://localhost:8000")!) { self.baseURL = baseURL }
    func url(_ path: String) -> URL { URL(string: path, relativeTo: baseURL)!.absoluteURL }
    func request<T: Decodable>(_ path: String, method: String = "GET", body: Data? = nil, idempotencyKey: String? = nil) async throws -> T {
        let identity = token; let workspace = workspaceID
        var request = URLRequest(url: url(path)); request.httpMethod = method; request.httpBody = body
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if !token.isEmpty { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        if !workspaceID.isEmpty { request.setValue(workspaceID, forHTTPHeaderField: "X-Workspace-ID") }
        if let key = idempotencyKey { request.setValue(key, forHTTPHeaderField: "Idempotency-Key") }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard identity == token, workspace == workspaceID else { throw URLError(.cancelled) }
        guard let http = response as? HTTPURLResponse else { throw URLError(.badServerResponse) }
        guard (200..<300).contains(http.statusCode) else {
            let problem = try? JSONDecoder().decode(ErrorResponse.self, from: data)
            throw APIProblem(status: http.statusCode, code: problem?.error.code ?? "request_failed", message: problem?.error.message ?? "The request could not be completed.")
        }
        if T.self == EmptyResponse.self, data.isEmpty { return EmptyResponse() as! T }
        return try JSONDecoder().decode(T.self, from: data)
    }
    func downloadAccountArchive() async throws -> URL {
        let identity = token; let workspace = workspaceID
        var request = URLRequest(url: url("/v1/account/export/archive")); request.timeoutInterval = 150; request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("Bearer \(identity)", forHTTPHeaderField: "Authorization"); request.setValue(workspace, forHTTPHeaderField: "X-Workspace-ID")
        let (temporary, response) = try await URLSession.shared.download(for: request)
        var moved = false; defer { if !moved { try? FileManager.default.removeItem(at: temporary) } }
        guard identity == token, workspace == workspaceID else { throw URLError(.cancelled) }
        guard let http = response as? HTTPURLResponse else { throw URLError(.badServerResponse) }
        guard http.statusCode == 200 else { let handle = try FileHandle(forReadingFrom: temporary); defer { try? handle.close() }; let data = try handle.read(upToCount: 65536) ?? Data(); let problem = try? JSONDecoder().decode(ErrorResponse.self, from: data); throw APIProblem(status: http.statusCode, code: problem?.error.code ?? "export_failed", message: problem?.error.message ?? "Account archive could not be downloaded.") }
        let size = (try FileManager.default.attributesOfItem(atPath: temporary.path)[.size] as? NSNumber)?.int64Value ?? 0
        guard http.mimeType == "application/zip", size > 0, size <= 512 * 1024 * 1024 else { throw URLError(.cannotParseResponse) }
        let output = FileManager.default.temporaryDirectory.appendingPathComponent("tulshe-account-\(UUID().uuidString).zip")
        try FileManager.default.moveItem(at: temporary, to: output); moved = true; return output
    }
    func allProjects() async throws -> ProjectList { let user = userID; let workspace = workspaceID; var items: [Project] = []; var cursor: String? = nil; var seen = Set<String>(); repeat { let page: ProjectList = try await request("/v1/projects?include_archived=true&limit=100" + (cursor.map { "&cursor=\($0.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? "")" } ?? "")); guard userID == user, workspaceID == workspace else { throw URLError(.cancelled) }; items.append(contentsOf: page.items); cursor = page.next_cursor; if let cursor, !seen.insert(cursor).inserted { throw URLError(.cannotParseResponse) } } while cursor != nil; return ProjectList(items: items, next_cursor: nil) }
    func allJobs() async throws -> JobList { let user = userID; let workspace = workspaceID; var items: [Job] = []; var cursor: String? = nil; var seen = Set<String>(); repeat { let page: JobList = try await request("/v1/jobs?limit=100" + (cursor.map { "&cursor=\($0.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? "")" } ?? "")); guard userID == user, workspaceID == workspace else { throw URLError(.cancelled) }; items.append(contentsOf: page.items); cursor = page.next_cursor; if let cursor, !seen.insert(cursor).inserted { throw URLError(.cannotParseResponse) } } while cursor != nil; return JobList(items: items, next_cursor: nil) }
    func encoded<T: Encodable>(_ value: T) throws -> Data { try JSONEncoder().encode(value) }
    func stream(jobID: String, cursor: String, receive: @escaping @MainActor (JobEvent) async -> Void) async throws {
        var request = URLRequest(url: url("/v1/jobs/\(jobID)/events")); request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization"); request.setValue(workspaceID, forHTTPHeaderField: "X-Workspace-ID")
        if !cursor.isEmpty { request.setValue(cursor, forHTTPHeaderField: "Last-Event-ID") }
        let (bytes, response) = try await URLSession.shared.bytes(for: request)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else { throw URLError(.cannotParseResponse) }
        var dataLines: [String] = []
        for try await line in bytes.lines {
            try Task.checkCancellation()
            if line.isEmpty {
                if let data = dataLines.joined(separator: "\n").data(using: .utf8), let event = try? JSONDecoder().decode(JobEvent.self, from: data) { await receive(event) }
                dataLines.removeAll()
            } else if line.hasPrefix("data:") { dataLines.append(String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces)) }
        }
    }
}
struct EmptyResponse: Codable {}

struct Keychain {
    static func read(_ account: String) -> String? {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "com.tulshe.app", kSecAttrAccount as String: account, kSecReturnData as String: true]
        var result: CFTypeRef?; guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess, let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }
    static func write(_ value: String?, account: String) {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "com.tulshe.app", kSecAttrAccount as String: account]
        SecItemDelete(query as CFDictionary)
        guard let value else { return }
        var attributes = query; attributes[kSecValueData as String] = value.data(using: .utf8); attributes[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(attributes as CFDictionary, nil)
    }
}

struct DraftIdentity {
    static func key(userID: String, workspaceID: String) -> String { "draft:\(userID):\(workspaceID)" }
    static func quoteExpired(_ quote: Quote, now: Date = Date()) -> Bool {
        let formatter = ISO8601DateFormatter(); formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let expiry = formatter.date(from: quote.expires_at) ?? ISO8601DateFormatter().date(from: quote.expires_at)
        return expiry.map { $0 <= now } ?? true
    }
    static func terminal(_ state: String) -> Bool { ["completed", "partial", "failed", "cancelled"].contains(state) }
}
