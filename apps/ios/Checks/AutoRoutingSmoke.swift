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
        print("PASS: 13 portable Swift routing, pinning and term-drift checks. Apple SDK execution remains separate.")
    }
}
