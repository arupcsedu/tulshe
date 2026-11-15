import Foundation

enum CreateGroup: String, CaseIterable, Codable {
    case text, music, image, video, research
    var label: String { switch self { case .text: "Texts"; case .music: "Music"; case .image: "Images"; case .video: "Videos"; case .research: "Research" } }
    var task: String { switch self { case .text: "text"; case .music: "song"; case .image: "image"; case .video: "video"; case .research: "research" } }
    func matches(_ capability: Capability) -> Bool {
        switch self { case .text: capability.mode == "text"; case .music: ["song", "speech", "effects"].contains(capability.mode); case .image: capability.mode == "image"; case .video: capability.mode == "video"; case .research: ["research_brief", "deep_research"].contains(capability.mode) }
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
    let dataHandlingTerms: String
    init(capability: Capability, catalog: Capabilities) {
        capabilityID = capability.id; modelID = capability.model_id; releaseID = capability.release_id; route = capability.route; maxCredits = capability.price_credits; priceVersion = catalog.price_version ?? ""; routingVersion = catalog.routing?.version ?? ""; cancelTerms = capability.cancel_terms ?? ""; partialTerms = capability.partial_terms ?? ""; dataHandlingTerms = capability.data_handling_terms ?? ""
    }
    init(quote: Quote) {
        capabilityID = quote.capability_id; modelID = quote.model_id; releaseID = quote.release_id; route = quote.route; maxCredits = quote.max_credits; priceVersion = quote.price_version; routingVersion = quote.routing?.version ?? ""; cancelTerms = quote.cancel_terms ?? ""; partialTerms = quote.partial_terms ?? ""; dataHandlingTerms = quote.data_handling_terms ?? ""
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
            limitation: automatic ? row?.limitation : (capability?.qualified == false ? "Model quality for this route and difficulty has not been qualified." : nil))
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
    let parameters: [String: JSONValue]?
    let projectID: String?
    let assetIDs: [String]?
    let lyrics: String?
    let style: String?
}
struct PendingSubmission: Codable {
    let quoteID: String
    let key: String
}

struct GenerationParameter: Identifiable {
    let id: String
    let title: String
    let type: String
    let minimum: Double?
    let maximum: Double?
    let multiple: Double?
    let options: [String]
    let defaultValue: JSONValue?
}
extension NativeCreateRules {
    static func display(_ value: JSONValue?) -> String {
        switch value { case .string(let value): value; case .integer(let value): String(value); case .number(let value): String(value); case .bool(let value): String(value); default: "" }
    }
    static func number(_ value: JSONValue?) -> Double? {
        switch value { case .integer(let value): Double(value); case .number(let value): value; default: nil }
    }
    static func controls(_ capability: Capability?) -> [GenerationParameter] {
        (capability?.parameters ?? [:]).keys.sorted().compactMap { key in
            guard case .object(let schema) = capability?.parameters[key] else { return nil }
            let options: [String]; if case .array(let values) = schema["enum"] { options = values.map { display($0) } } else { options = [] }
            return GenerationParameter(id: key, title: display(schema["title"]).isEmpty ? key.replacingOccurrences(of: "_", with: " ") : display(schema["title"]), type: display(schema["type"]), minimum: number(schema["minimum"]), maximum: number(schema["maximum"]), multiple: number(schema["multipleOf"]), options: options, defaultValue: schema["default"])
        }
    }
    static func parameterError(_ capability: Capability?, _ values: [String: JSONValue]) -> String? {
        for (key, value) in values {
            guard let control = controls(capability).first(where: { $0.id == key }) else { return "The selected model does not support \(key)." }
            if !control.options.isEmpty && !control.options.contains(display(value)) { return "Choose an allowed \(control.title.lowercased())." }
            if ["integer", "number"].contains(control.type) {
                guard let value = number(value), value.isFinite, control.type != "integer" || value.rounded() == value else { return "\(control.title) must be a whole number." }
                if let min = control.minimum, value < min { return "\(control.title) must be at least \(Int64(min))." }
                if let max = control.maximum, value > max { return "\(control.title) must be at most \(Int64(max))." }
                if let multiple = control.multiple, abs(value / multiple - (value / multiple).rounded()) > 0.00000001 { return "\(control.title) must be a multiple of \(Int64(multiple))." }
            }
        }
        return nil
    }
    static func supportsImageReferences(_ capability: Capability?) -> Bool { capability?.supports_reference_images == true && capability?.inputs?.contains("image") == true }
    static func imageInputError(_ capability: Capability?, _ assets: [Asset]) -> String? {
        guard !assets.isEmpty else { return nil }
        guard supportsImageReferences(capability) else { return "This image model supports text prompts only. Remove attached files to create an image." }
        if assets.contains(where: { !["image/png", "image/jpeg"].contains($0.mime_type) }) { return "Choose a supported PNG or JPEG reference image." }
        return nil
    }
}
