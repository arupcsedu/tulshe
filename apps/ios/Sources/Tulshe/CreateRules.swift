import Foundation

enum CreateGroup: String, CaseIterable, Codable {
    case text, music, video, research
    var label: String { switch self { case .text: "Texts"; case .music: "Music"; case .video: "Videos"; case .research: "Research" } }
    var task: String { switch self { case .text: "text"; case .music: "song"; case .video: "video"; case .research: "research" } }
    func matches(_ capability: Capability) -> Bool {
        switch self { case .text: capability.mode == "text"; case .music: ["song", "speech", "effects"].contains(capability.mode); case .video: capability.mode == "video"; case .research: ["research_brief", "deep_research"].contains(capability.mode) }
    }
}
enum CreateDifficulty: String, CaseIterable, Codable {
    case simple, standard, advanced
    var label: String { rawValue.capitalized }
}
struct CreateTerms: Equatable {
    let capabilityID: String
    let modelID: String
    let releaseID: String
    let route: String
    let maxCredits: Int64
    let priceVersion: String
    let routingVersion: String
    let cancelTerms: String
    let partialTerms: String
    init(capability: Capability, catalog: Capabilities) {
        capabilityID = capability.id; modelID = capability.model_id; releaseID = capability.release_id; route = capability.route; maxCredits = capability.price_credits; priceVersion = catalog.price_version ?? ""; routingVersion = catalog.routing?.version ?? ""; cancelTerms = capability.cancel_terms ?? ""; partialTerms = capability.partial_terms ?? ""
    }
    init(quote: Quote) {
        capabilityID = quote.capability_id; modelID = quote.model_id; releaseID = quote.release_id; route = quote.route; maxCredits = quote.max_credits; priceVersion = quote.price_version; routingVersion = quote.routing?.version ?? ""; cancelTerms = quote.cancel_terms ?? ""; partialTerms = quote.partial_terms ?? ""
    }
}
struct CreatePreview {
    let capability: Capability?
    let terms: CreateTerms?
    let available: Bool
    let reason: String
    let limitation: String?
}
enum NativeCreateRules {
    static func preview(catalog: Capabilities?, group: CreateGroup, difficulty: CreateDifficulty, selectedID: String) -> CreatePreview {
        guard let catalog else { return CreatePreview(capability: nil, terms: nil, available: false, reason: "Loading available models and maximum credits.", limitation: nil) }
        let automatic = selectedID == "auto"
        let row = catalog.routing?.auto_routes.first { $0.mode_group == group.rawValue && $0.task_type == group.task && $0.difficulty == difficulty.rawValue }
        let id = automatic ? row?.capability_id : selectedID
        let capability = catalog.capabilities.first { $0.id == id && group.matches($0) }
        let eligible = capability.map { $0.available != false && $0.readiness != "blocked" && (!automatic || (row?.available == true && $0.external != true)) } ?? false
        return CreatePreview(capability: capability, terms: capability.map { CreateTerms(capability: $0, catalog: catalog) }, available: eligible,
            reason: automatic ? (row?.reason ?? "Auto routing is unavailable. Choose an available model.") : (capability?.unavailable_reason ?? "Your selected model stays pinned."),
            limitation: automatic ? row?.limitation : (capability?.qualified == false ? "This development fixture does not establish model quality for this difficulty." : nil))
    }
    static func providerField(_ capability: Capability?, _ key: String) -> String {
        if case .string(let value) = capability?.provider_details?[key] { return value }; return ""
    }
    static func providerTermsReady(_ capability: Capability?) -> Bool {
        guard capability?.external == true else { return true }
        return !(capability?.provider ?? "").isEmpty && ["region", "policy_version", "retention"].allSatisfy { !providerField(capability, $0).isEmpty }
    }
}
struct NativeDraft: Codable {
    let prompt: String
    let group: CreateGroup
    let difficulty: CreateDifficulty
    let capabilityID: String
}
struct PendingSubmission: Codable {
    let quoteID: String
    let key: String
}
