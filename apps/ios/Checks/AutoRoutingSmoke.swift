import Foundation

@main
struct AutoRoutingSmoke {
    static func main() throws {
        let folder = URL(fileURLWithPath: CommandLine.arguments[1])
        let decoder = JSONDecoder()
        let catalog = try decoder.decode(Capabilities.self, from: Data(contentsOf: folder.appendingPathComponent("capabilities.json")))
        let data = try Data(contentsOf: folder.appendingPathComponent("quote.json"))
        let quote = try decoder.decode(Quote.self, from: data)
        let standard = NativeCreateRules.preview(catalog: catalog, group: .text, difficulty: .standard, selectedID: "auto")
        precondition(standard.available && standard.capability?.id == "text-standard")
        let advanced = NativeCreateRules.preview(catalog: catalog, group: .text, difficulty: .advanced, selectedID: "auto")
        precondition(advanced.capability?.id == standard.capability?.id && !(advanced.limitation?.isEmpty ?? true))
        precondition(NativeCreateRules.preview(catalog: catalog, group: .music, difficulty: .standard, selectedID: "auto").capability?.id == "song-standard")
        precondition(NativeCreateRules.preview(catalog: catalog, group: .research, difficulty: .advanced, selectedID: "auto").capability?.id == "research-deep")
        precondition(NativeCreateRules.preview(catalog: catalog, group: .research, difficulty: .advanced, selectedID: "research-brief").capability?.id == "research-brief")
        precondition(!NativeCreateRules.preview(catalog: catalog, group: .text, difficulty: .standard, selectedID: "removed-model").available)
        let image = catalog.capabilities.first(where: { $0.mode == "image" })!
        precondition(CreateGroup.image.matches(image))
        precondition(!NativeCreateRules.supportsImageReferences(image))
        precondition(NativeCreateRules.parameterError(image, ["width": .integer(513)]) != nil)
        precondition(NativeCreateRules.parameterError(image, ["width": .integer(512), "seed": .integer(0)]) == nil)
        let visible = standard.terms!
        precondition(visible == CreateTerms(quote: quote))
        var changed = try JSONSerialization.jsonObject(with: data) as! [String: Any]; changed["max_credits"] = quote.max_credits + 1
        let changedPrice = try decoder.decode(Quote.self, from: JSONSerialization.data(withJSONObject: changed))
        precondition(visible != CreateTerms(quote: changedPrice))
        changed = try JSONSerialization.jsonObject(with: data) as! [String: Any]; changed["release_id"] = "unexpected-release"
        let changedRelease = try decoder.decode(Quote.self, from: JSONSerialization.data(withJSONObject: changed))
        precondition(visible != CreateTerms(quote: changedRelease))
        let file = """
        {"id":"image","workspace_id":"workspace_alpha","project_id":"p","filename":"test.png","mime_type":"image/png","size_bytes":100,"sha256":"abc","state":"ready"}
        """
        let asset = try decoder.decode(Asset.self, from: Data(file.utf8))
        let still = TimelineClip(asset_id: "image", offset_ms: 0, duration_ms: 3000, fade_in_ms: 0, fade_out_ms: 0)
        func timeline(_ clips: [TimelineClip], captions: [TimelineCaption] = []) -> Timeline { Timeline(clips: clips, captions: captions, master_asset_id: nil, master_offset_ms: 0, width: 1280, height: 720) }
        precondition(NativeEditorRules.error(timeline([still]), assets: [asset]) == nil)
        precondition(NativeEditorRules.error(timeline([TimelineClip(asset_id: "image", offset_ms: 100, duration_ms: 3000, fade_in_ms: 0, fade_out_ms: 0)]), assets: [asset]) != nil)
        precondition(NativeEditorRules.error(timeline([still], captions: [TimelineCaption(start_ms: 0, end_ms: 4000, text: "Caption")]), assets: [asset]) != nil)
        precondition(NativeEditorRules.error(timeline([still]), assets: []) != nil)
        let policy = try decoder.decode(NativePolicy.self, from: Data("{\"name\":\"Workspace\",\"spend_ceiling\":100,\"monthly_spend_ceiling\":1000,\"per_job_spend_ceiling\":50,\"retention_days\":null,\"provider_allowlist\":[],\"training_opt_in\":false}".utf8))
        precondition(policy.retention_days == nil && !policy.training_opt_in)
        let encodedPolicy = try JSONSerialization.jsonObject(with: JSONEncoder().encode(policy)) as! [String: Any]
        precondition(encodedPolicy["retention_days"] == nil)
        let auth = try decoder.decode(NativeAuthConfig.self, from: Data("{\"fixture_login_enabled\":false,\"oidc_enabled\":false,\"platforms\":{},\"step_up_methods\":[\"oidc\"]}".utf8))
        precondition(!auth.oidc_enabled && auth.platforms["ios"] == nil && auth.account_recovery_url == nil)
        print("PASS: 20 portable Swift routing, pinning and term-drift checks. Apple SDK execution remains separate.")
    }
}
