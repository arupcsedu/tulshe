import Foundation
import AuthenticationServices
import CryptoKit
import StoreKit
import UIKit
import UserNotifications
import UniformTypeIdentifiers

/// The identity server must validate issuer, audience, signature and nonce before returning a Tulshe session.
@MainActor
final class SystemIdentity: NSObject, ASWebAuthenticationPresentationContextProviding {
    private var browser: ASWebAuthenticationSession?
    private var state = ""
    private var verifier = ""
    private var nonce = ""
    private let redirect = "tulshe://auth/callback"
    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor { UIApplication.shared.connectedScenes.compactMap { ($0 as? UIWindowScene)?.keyWindow }.first ?? ASPresentationAnchor() }
    func signIn(authorizationEndpoint: URL, clientID: String, api: API) async throws -> Session {
        guard authorizationEndpoint.scheme == "https" else { throw URLError(.secureConnectionFailed) }
        state = Self.random(); verifier = Self.random(); nonce = Self.random()
        let challenge = Data(SHA256.hash(data: Data(verifier.utf8))).base64URLEncodedString()
        var components = URLComponents(url: authorizationEndpoint, resolvingAgainstBaseURL: false)!
        components.queryItems = (components.queryItems ?? []) + [URLQueryItem(name: "response_type", value: "code"), URLQueryItem(name: "client_id", value: clientID), URLQueryItem(name: "redirect_uri", value: redirect), URLQueryItem(name: "scope", value: "openid profile email"), URLQueryItem(name: "state", value: state), URLQueryItem(name: "nonce", value: nonce), URLQueryItem(name: "code_challenge", value: challenge), URLQueryItem(name: "code_challenge_method", value: "S256")]
        let callback: URL = try await withCheckedThrowingContinuation { continuation in
            browser = ASWebAuthenticationSession(url: components.url!, callbackURLScheme: "tulshe") { url, error in
                if let error { continuation.resume(throwing: error) } else if let url { continuation.resume(returning: url) } else { continuation.resume(throwing: URLError(.cancelled)) }
            }
            browser?.presentationContextProvider = self; browser?.prefersEphemeralWebBrowserSession = true
            if browser?.start() != true { continuation.resume(throwing: URLError(.cannotConnectToHost)) }
        }
        guard callback.scheme == "tulshe", callback.host == "auth", callback.path == "/callback", let values = URLComponents(url: callback, resolvingAgainstBaseURL: false)?.queryItems, values.first(where: { $0.name == "state" })?.value == state, let code = values.first(where: { $0.name == "code" })?.value else { throw APIProblem(status: 401, code: "invalid_oidc_callback", message: "Sign-in could not be verified. Your draft is saved.") }
        let payload: [String: String] = ["code": code, "code_verifier": verifier, "redirect_uri": redirect, "nonce": nonce, "client_id": clientID]
        defer { verifier = ""; state = ""; nonce = ""; browser = nil }
        return try await api.request("/v1/auth/oidc/exchange", method: "POST", body: JSONEncoder().encode(payload))
    }
    static func random() -> String { var bytes = [UInt8](repeating: 0, count: 32); precondition(SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess); return Data(bytes).base64URLEncodedString() }
}
extension Data { func base64URLEncodedString() -> String { base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "") } }

@MainActor
final class BackgroundUploads: NSObject, URLSessionDataDelegate {
    static let shared = BackgroundUploads()
    private var continuations: [Int: CheckedContinuation<Data, Error>] = [:]
    private var responseData: [Int: Data] = [:]
    var didFinishBackgroundEvents: (() -> Void)?
    private lazy var session: URLSession = {
        let config = URLSessionConfiguration.background(withIdentifier: "com.tulshe.uploads.v1")
        config.sessionSendsLaunchEvents = true; config.isDiscretionary = false
        return URLSession(configuration: config, delegate: self, delegateQueue: .main)
    }()
    func upload(file: URL, projectID: String, api: API, maxSizeBytes: Int64, allowedTypes: [String]) async throws -> Asset {
        let info = try file.resourceValues(forKeys: [.fileSizeKey]); guard let size = info.fileSize, size > 0, Int64(size) <= maxSizeBytes else { throw APIProblem(status: 422, code: "file_size", message: "Choose a file no larger than \(maxSizeBytes / 1024 / 1024) MiB.") }
        let handle = try FileHandle(forReadingFrom: file); defer { try? handle.close() }
        var hasher = SHA256(); while let data = try handle.read(upToCount: 1024 * 1024), !data.isEmpty { hasher.update(data: data) }
        let digest = hasher.finalize().map { String(format: "%02x", $0) }.joined()
        let mime = UTType(filenameExtension: file.pathExtension)?.preferredMIMEType ?? "application/octet-stream"
        let allowed = allowedTypes
        guard allowed.contains(mime) else { throw APIProblem(status: 422, code: "unsupported_file", message: "This file type is not supported by the upload contract.") }
        let input = UploadRequest(project_id: projectID, filename: file.lastPathComponent, mime_type: mime, size_bytes: Int64(size), sha256: digest)
        let reservation: UploadReservation = try await api.request("/v1/assets/uploads", method: "POST", body: api.encoded(input))
        let folder = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true).appendingPathComponent("Uploads", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let local = folder.appendingPathComponent(reservation.asset.id)
        try FileManager.default.copyItem(at: file, to: local)
        try (try JSONEncoder().encode(reservation)).write(to: local.appendingPathExtension("json"), options: .completeFileProtectionUnlessOpen)
        var request = URLRequest(url: URL(string: reservation.upload_url)!); request.httpMethod = "PUT"; request.setValue(mime, forHTTPHeaderField: "Content-Type")
        let _: Data = try await withCheckedThrowingContinuation { continuation in let task = session.uploadTask(with: request, fromFile: local); continuations[task.taskIdentifier] = continuation; task.taskDescription = reservation.asset.id; task.resume() }
        let asset: Asset = try await api.request("/v1/assets/\(reservation.asset.id)/complete", method: "POST", body: Data("{}".utf8))
        try? FileManager.default.removeItem(at: local); try? FileManager.default.removeItem(at: local.appendingPathExtension("json")); return asset
    }
    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) { responseData[dataTask.taskIdentifier, default: Data()].append(data) }
    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard let continuation = continuations.removeValue(forKey: task.taskIdentifier) else { return }
        let data = responseData.removeValue(forKey: task.taskIdentifier) ?? Data()
        if let error { continuation.resume(throwing: error) }
        else if let response = task.response as? HTTPURLResponse, !(200..<300).contains(response.statusCode) { continuation.resume(throwing: URLError(.badServerResponse)) }
        else { continuation.resume(returning: data) }
    }
    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) { didFinishBackgroundEvents?(); didFinishBackgroundEvents = nil }
}

enum PurchaseOutcome { case verified, pending, cancelled }
@MainActor
enum NativeCommerce {
    static func purchase(_ product: StoreKit.Product, api: API) async throws -> PurchaseOutcome {
        switch try await product.purchase() {
        case .pending: return .pending
        case .userCancelled: return .cancelled
        case .success(let result):
            guard case .verified(let transaction) = result else { throw APIProblem(status: 422, code: "store_unverified", message: "The store could not verify this purchase.") }
            let status: Purchase = try await api.request("/v1/purchases/verify", method: "POST", body: api.encoded(PurchaseVerifyRequest(channel: "apple", transaction_id: String(transaction.id), product_id: transaction.productID, receipt: result.jwsRepresentation)))
            guard status.status == "verified" else { return .pending }
            await transaction.finish(); return .verified
        @unknown default: return .pending
        }
    }
    static func restore(api: API) async throws {
        try await AppStore.sync()
        for await result in StoreKit.Transaction.currentEntitlements {
            guard case .verified(let transaction) = result else { continue }
            let _: Purchase = try await api.request("/v1/purchases/verify", method: "POST", body: api.encoded(PurchaseVerifyRequest(channel: "apple", transaction_id: String(transaction.id), product_id: transaction.productID, receipt: result.jwsRepresentation)))
        }
    }
}

final class NotificationBridge: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication, handleEventsForBackgroundURLSession identifier: String, completionHandler: @escaping () -> Void) { Task { @MainActor in BackgroundUploads.shared.didFinishBackgroundEvents = completionHandler } }
    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) { /* Register only through an enabled push profile. Do not log the token. */ }
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse) async {
        guard let id = response.notification.request.content.userInfo["job_id"] as? String, id.range(of: "^[A-Za-z0-9_\\-]+$", options: .regularExpression) != nil, let url = URL(string: "tulshe://job/\(id)") else { return }
        await MainActor.run { UIApplication.shared.open(url) }
    }
}
