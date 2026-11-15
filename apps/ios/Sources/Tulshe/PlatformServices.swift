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
    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor { UIApplication.shared.connectedScenes.compactMap { ($0 as? UIWindowScene)?.keyWindow }.first ?? ASPresentationAnchor() }
    func authorize(authorizationEndpoint: URL, clientID: String, redirect: String, scope: String, stepUp: Bool = false) async throws -> [String: String] {
        guard let redirectURL = URL(string: redirect), redirectURL.scheme == "tulshe", redirectURL.host == "auth", redirectURL.path == "/callback" else { throw URLError(.unsupportedURL) }
        guard authorizationEndpoint.scheme == "https" else { throw URLError(.secureConnectionFailed) }
        state = Self.random(); verifier = Self.random(); nonce = Self.random()
        defer { verifier = ""; state = ""; nonce = ""; browser = nil }
        let challenge = Data(SHA256.hash(data: Data(verifier.utf8))).base64URLEncodedString()
        var components = URLComponents(url: authorizationEndpoint, resolvingAgainstBaseURL: false)!
        components.queryItems = (components.queryItems ?? []) + [URLQueryItem(name: "response_type", value: "code"), URLQueryItem(name: "client_id", value: clientID), URLQueryItem(name: "redirect_uri", value: redirect), URLQueryItem(name: "scope", value: scope), URLQueryItem(name: "state", value: state), URLQueryItem(name: "nonce", value: nonce), URLQueryItem(name: "code_challenge", value: challenge), URLQueryItem(name: "code_challenge_method", value: "S256")]
        if stepUp { components.queryItems?.append(contentsOf: [URLQueryItem(name: "prompt", value: "login"), URLQueryItem(name: "max_age", value: "0")]) }
        let callback: URL = try await withCheckedThrowingContinuation { continuation in
            browser = ASWebAuthenticationSession(url: components.url!, callbackURLScheme: "tulshe") { url, error in
                if let error { continuation.resume(throwing: error) } else if let url { continuation.resume(returning: url) } else { continuation.resume(throwing: URLError(.cancelled)) }
            }
            browser?.presentationContextProvider = self; browser?.prefersEphemeralWebBrowserSession = true
            if browser?.start() != true { continuation.resume(throwing: URLError(.cannotConnectToHost)) }
        }
        guard callback.scheme == "tulshe", callback.host == "auth", callback.path == "/callback", let values = URLComponents(url: callback, resolvingAgainstBaseURL: false)?.queryItems, values.first(where: { $0.name == "state" })?.value == state, let code = values.first(where: { $0.name == "code" })?.value else { throw APIProblem(status: 401, code: "invalid_oidc_callback", message: "Sign-in could not be verified. Your draft is saved.") }
        let payload: [String: String] = ["code": code, "code_verifier": verifier, "redirect_uri": redirect, "nonce": nonce, "client_id": clientID]
        return payload
    }
    static func random() -> String { var bytes = [UInt8](repeating: 0, count: 32); precondition(SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess); return Data(bytes).base64URLEncodedString() }
}
extension Data { func base64URLEncodedString() -> String { base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "") } }

enum PurchaseOutcome { case verified, pending, cancelled }
@MainActor
enum NativeCommerce {
    static func purchase(_ product: StoreKit.Product, productID: String, ownerToken: UUID, api: API) async throws -> PurchaseOutcome {
        switch try await product.purchase(options: [.appAccountToken(ownerToken)]) {
        case .pending: return .pending
        case .userCancelled: return .cancelled
        case .success(let result):
            guard case .verified(let transaction) = result else { throw APIProblem(status: 422, code: "store_unverified", message: "The store could not verify this purchase.") }
            let status: Purchase = try await api.request("/v1/purchases/verify", method: "POST", body: api.encoded(PurchaseVerifyRequest(channel: "apple", transaction_id: String(transaction.id), product_id: productID, receipt: result.jwsRepresentation)))
            guard status.status == "verified", status.channel == "apple", status.product_id == productID, status.workspace_id == api.workspaceID else { return .pending }
            await transaction.finish(); return .verified
        @unknown default: return .pending
        }
    }
    static func restore(api: API, products: [NativeStoreProduct]) async throws {
        try await AppStore.sync()
        var verified = Set<UInt64>()
        func reconcile(_ result: StoreKit.VerificationResult<StoreKit.Transaction>, finish: Bool) async throws {
            guard case .verified(let transaction) = result, !verified.contains(transaction.id), let product = products.first(where: { $0.store_product_id == transaction.productID }) else { return }
            let status: Purchase = try await api.request("/v1/purchases/verify", method: "POST", body: api.encoded(PurchaseVerifyRequest(channel: "apple", transaction_id: String(transaction.id), product_id: product.product_id, receipt: result.jwsRepresentation)))
            guard status.status == "verified", status.channel == "apple", status.product_id == product.product_id, status.workspace_id == api.workspaceID else { return }
            verified.insert(transaction.id); if finish { await transaction.finish() }
        }
        for await result in StoreKit.Transaction.unfinished { try await reconcile(result, finish: true) }
        for await result in StoreKit.Transaction.currentEntitlements { try await reconcile(result, finish: false) }
    }

}

@MainActor final class NotificationBridge: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool { UNUserNotificationCenter.current().delegate = self; return true }
    func application(_ application: UIApplication, handleEventsForBackgroundURLSession identifier: String, completionHandler: @escaping () -> Void) { BackgroundUploads.shared.receiveBackgroundEvents(completionHandler) }
    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) { NativePushController.shared.receivedToken(deviceToken) }
    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) { NativePushController.shared.registrationFailed() }
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification) async -> UNNotificationPresentationOptions { NativePushController.shared.foregroundPresentation(notification.request.content.userInfo) ? [.banner, .sound] : [] }
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse) async {
        guard let target = NativePushController.shared.notificationTarget(response.notification.request.content.userInfo), let url = NativeJobPushRules.link(target), let data = try? JSONEncoder().encode(target), let raw = String(data: data, encoding: .utf8) else { return }
        Keychain.write(raw, account: "pending_push"); UIApplication.shared.open(url)
    }
}
