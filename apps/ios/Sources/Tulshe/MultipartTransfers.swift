import Foundation
import CryptoKit
import UniformTypeIdentifiers

struct StoredMultipartUpload: Codable {
    let userID: String
    let reservation: UploadReservation
    let localPath: String
}

@MainActor
final class BackgroundUploads: NSObject, URLSessionDataDelegate {
    static let shared = BackgroundUploads()
    private var active: [String: Task<Asset, Error>] = [:]
    private var continuations: [Int: CheckedContinuation<Void, Error>] = [:]
    var didFinishBackgroundEvents: (() -> Void)?
    private lazy var session: URLSession = {
        let configuration = URLSessionConfiguration.background(withIdentifier: "com.tulshe.uploads.v2")
        configuration.sessionSendsLaunchEvents = true; configuration.isDiscretionary = false; configuration.httpCookieStorage = nil; configuration.httpShouldSetCookies = false; configuration.urlCredentialStorage = nil
        return URLSession(configuration: configuration, delegate: self, delegateQueue: .main)
    }()
    private func folder() throws -> URL {
        let directory = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true).appendingPathComponent("MultipartUploads", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        var values = URLResourceValues(); values.isExcludedFromBackup = true; var writable = directory; try writable.setResourceValues(values)
        return directory
    }
    private func check(_ saved: StoredMultipartUpload, api: API) throws {
        guard api.userID == saved.userID, api.workspaceID == saved.reservation.asset.workspace_id, !api.token.isEmpty else { throw APIProblem(status: 409, code: "upload_scope_changed", message: "Upload paused after the account or workspace changed. Return to its workspace to resume.") }
    }
    func pending(userID: String, workspaceID: String) -> [StoredMultipartUpload] {
        guard let directory = try? folder(), let files = try? FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil) else { return [] }
        return files.filter { $0.pathExtension == "json" }.compactMap { file in guard let data = try? Data(contentsOf: file), let saved = try? JSONDecoder().decode(StoredMultipartUpload.self, from: data), saved.userID == userID, saved.reservation.asset.workspace_id == workspaceID else { return nil }; return saved }
    }
    private func save(_ value: StoredMultipartUpload) throws {
        let target = try folder().appendingPathComponent(value.reservation.asset.id).appendingPathExtension("json")
        try JSONEncoder().encode(value).write(to: target, options: .completeFileProtectionUntilFirstUserAuthentication)
    }
    private func discard(_ value: StoredMultipartUpload) {
        if let folder = try? folder(), let files = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil) { for file in files where file.lastPathComponent.hasPrefix(value.reservation.asset.id + ".part") { try? FileManager.default.removeItem(at: file) } }
        try? FileManager.default.removeItem(atPath: value.localPath)
        if let metadata = try? folder().appendingPathComponent(value.reservation.asset.id).appendingPathExtension("json") { try? FileManager.default.removeItem(at: metadata) }
    }
    func recover(api: API) async -> [Asset] {
        let saved = pending(userID: api.userID, workspaceID: api.workspaceID)
        var assets: [Asset] = []
        for value in saved {
            do { assets.append(try await run(value, api: api)) }
            catch { if pending(userID: api.userID, workspaceID: api.workspaceID).contains(where: { $0.reservation.asset.id == value.reservation.asset.id }) { assets.append(value.reservation.asset) } }
        }
        return assets
    }
    func abort(assetID: String, api: API) async throws {
        let value = pending(userID: api.userID, workspaceID: api.workspaceID).first(where: { $0.reservation.asset.id == assetID })
        if let value { try check(value, api: api) }
        for task in await session.allTasks where task.taskDescription?.hasPrefix(assetID + ":") == true { task.cancel() }
        let _: AbortUpload = try await api.request("/v1/assets/\(assetID)/abort", method: "POST", body: Data("{}".utf8))
        if let value { discard(value) }
    }
    func upload(file: URL, projectID: String, api: API, maxSizeBytes: Int64, allowedTypes: [String], expectedAssetID: String? = nil, onReserved: (Asset) -> Void = { _ in }) async throws -> Asset {
        let userID = api.userID, workspaceID = api.workspaceID
        let info = try file.resourceValues(forKeys: [.fileSizeKey]); guard let size = info.fileSize, size > 0, Int64(size) <= maxSizeBytes else { throw APIProblem(status: 422, code: "file_size", message: "Choose a file no larger than \(maxSizeBytes / 1024 / 1024) MiB.") }
        let aliases = ["wav":"audio/wav", "mp3":"audio/mpeg", "mp4":"video/mp4", "png":"image/png", "jpg":"image/jpeg", "jpeg":"image/jpeg", "txt":"text/plain"]
        let mime = aliases[file.pathExtension.lowercased()] ?? UTType(filenameExtension: file.pathExtension)?.preferredMIMEType ?? "application/octet-stream"
        guard allowedTypes.contains(mime) else { throw APIProblem(status: 422, code: "unsupported_file", message: "This file type is not supported by the current upload service.") }
        let handle = try FileHandle(forReadingFrom: file); defer { try? handle.close() }
        var hasher = SHA256(); while let data = try handle.read(upToCount: 1024 * 1024), !data.isEmpty { hasher.update(data: data) }
        let digest = hasher.finalize().map { String(format: "%02x", $0) }.joined()
        if let value = pending(userID: userID, workspaceID: workspaceID).first(where: { (expectedAssetID == nil || $0.reservation.asset.id == expectedAssetID) && $0.reservation.asset.sha256 == digest && $0.reservation.asset.project_id == projectID && $0.reservation.asset.mime_type == mime }) { onReserved(value.reservation.asset); return try await run(value, api: api) }
        let server: PendingUploadList = try await api.request("/v1/assets/uploads")
        if let expectedAssetID, !server.items.contains(where: { $0.asset.id == expectedAssetID && $0.asset.sha256 == digest && $0.asset.size_bytes == Int64(size) && $0.asset.project_id == projectID && $0.asset.mime_type == mime }) { throw APIProblem(status: 409, code: "wrong_resume_file", message: "Choose the original file for this upload.") }
        let reservation: UploadReservation
        if let previous = server.items.first(where: { (expectedAssetID == nil || $0.asset.id == expectedAssetID) && $0.asset.sha256 == digest && $0.asset.project_id == projectID && $0.asset.mime_type == mime && $0.asset.size_bytes == Int64(size) }) {
            reservation = UploadReservation(asset: previous.asset, upload_url: "", expires_at: previous.expires_at, method: "PUT", headers: nil, multipart: MultipartUpload(upload_id: previous.upload_id, part_size_bytes: previous.part_size_bytes, total_parts: previous.total_parts))
        } else {
            reservation = try await api.request("/v1/assets/uploads", method: "POST", body: api.encoded(UploadRequest(multipart: true, project_id: projectID, filename: file.lastPathComponent, mime_type: mime, size_bytes: Int64(size), sha256: digest)))
        }
        guard api.userID == userID, api.workspaceID == workspaceID else { throw URLError(.cancelled) }
        let local = try folder().appendingPathComponent(reservation.asset.id)
        if FileManager.default.fileExists(atPath: local.path) { try FileManager.default.removeItem(at: local) }
        try FileManager.default.copyItem(at: file, to: local)
        try FileManager.default.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication], ofItemAtPath: local.path)
        let saved = StoredMultipartUpload(userID: userID, reservation: reservation, localPath: local.path); try save(saved); onReserved(reservation.asset)
        return try await run(saved, api: api)
    }
    private func run(_ saved: StoredMultipartUpload, api: API) async throws -> Asset {
        let id = saved.reservation.asset.id
        if let task = active[id] { return try await task.value }
        let task = Task { try await self.process(saved, api: api) }; active[id] = task
        defer { active[id] = nil }
        return try await task.value
    }
    private func process(_ saved: StoredMultipartUpload, api: API) async throws -> Asset {
        try check(saved, api: api)
        let assetID = saved.reservation.asset.id
        var manifest: UploadParts = try await api.request("/v1/assets/\(assetID)/parts")
        try check(saved, api: api)
        if manifest.state == "completed" {
            let asset: Asset = try await api.request("/v1/assets/\(assetID)"); try check(saved, api: api); discard(saved); return asset
        }
        let source = try FileHandle(forReadingFrom: URL(fileURLWithPath: saved.localPath)); defer { try? source.close() }
        for number in 1...manifest.total_parts {
            try check(saved, api: api)
            let expected = min(manifest.part_size_bytes, saved.reservation.asset.size_bytes - (number - 1) * manifest.part_size_bytes)
            if let confirmed = manifest.parts.first(where: { $0.part_number == number }) { guard confirmed.size_bytes == expected else { throw URLError(.cannotParseResponse) }; continue }
            if let running = await session.allTasks.first(where: { $0.taskDescription == "\(assetID):\(number)" }) {
                try await withCheckedThrowingContinuation { continuation in continuations[running.taskIdentifier] = continuation; running.resume() }
            } else {
                let url: PartURL = try await api.request("/v1/assets/\(assetID)/parts/\(number)/url", method: "POST", body: Data("{}".utf8)); try check(saved, api: api)
                try source.seek(toOffset: UInt64((number - 1) * manifest.part_size_bytes))
                guard let bytes = try source.read(upToCount: Int(expected)), bytes.count == Int(expected) else { throw URLError(.cannotOpenFile) }
                let partFile = try folder().appendingPathComponent("\(assetID).part\(number)"); try bytes.write(to: partFile, options: .completeFileProtectionUntilFirstUserAuthentication)
                guard let target = URL(string: url.url, relativeTo: api.baseURL) else { throw URLError(.badURL) }; var request = URLRequest(url: target); request.httpMethod = "PUT"; request.httpShouldHandleCookies = false
                for (key, value) in url.headers { request.setValue(NativeCreateRules.display(value), forHTTPHeaderField: key) }
                try await withCheckedThrowingContinuation { continuation in let task = session.uploadTask(with: request, fromFile: partFile); task.taskDescription = "\(assetID):\(number)"; continuations[task.taskIdentifier] = continuation; task.resume() }
                try? FileManager.default.removeItem(at: partFile)
            }
            try check(saved, api: api)
            manifest = try await api.request("/v1/assets/\(assetID)/parts")
        }
        let parts = manifest.parts.sorted { $0.part_number < $1.part_number }.map { ["part_number": JSONValue.integer($0.part_number), "etag": JSONValue.string($0.etag)] }
        let asset: Asset = try await api.request("/v1/assets/\(assetID)/complete", method: "POST", body: api.encoded(CompleteUploadRequest(sha256: saved.reservation.asset.sha256, parts: parts)))
        try check(saved, api: api); discard(saved); return asset
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard let continuation = continuations.removeValue(forKey: task.taskIdentifier) else { return }
        if let error { continuation.resume(throwing: error) }
        else if let response = task.response as? HTTPURLResponse, !(200..<300).contains(response.statusCode) { continuation.resume(throwing: APIProblem(status: response.statusCode, code: "upload_paused", message: "Upload paused. Resume it to renew its part URL.")) }
        else { continuation.resume(returning: ()) }
    }
    func receiveBackgroundEvents(_ completion: @escaping () -> Void) { didFinishBackgroundEvents = completion; _ = session }
    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) { didFinishBackgroundEvents?(); didFinishBackgroundEvents = nil }
}
