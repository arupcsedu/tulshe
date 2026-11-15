import XCTest
@testable import Tulshe

final class CreateRulesTests: XCTestCase {
    private func data(_ name: String) throws -> Data {
        let url = try XCTUnwrap(Bundle(for: Self.self).url(forResource: name, withExtension: "json", subdirectory: "fixtures"))
        return try Data(contentsOf: url)
    }
    func testServerAutoPreviewAndExplicitPinning() throws {
        let catalog = try JSONDecoder().decode(Capabilities.self, from: data("capabilities"))
        let basic = NativeCreateRules.preview(catalog: catalog, group: .text, difficulty: .simple, selectedID: "auto")
        let advanced = NativeCreateRules.preview(catalog: catalog, group: .text, difficulty: .advanced, selectedID: "auto")
        XCTAssertEqual(basic.capability?.id, "text-standard")
        XCTAssertEqual(advanced.capability?.id, basic.capability?.id)
        XCTAssertFalse(advanced.limitation?.isEmpty ?? true)
        let explicit = NativeCreateRules.preview(catalog: catalog, group: .research, difficulty: .advanced, selectedID: "research-brief")
        XCTAssertEqual(explicit.capability?.id, "research-brief")
        XCTAssertFalse(NativeCreateRules.preview(catalog: catalog, group: .text, difficulty: .standard, selectedID: "missing-model").available)
    }
    func testPriceModelReleaseAndPolicyDriftRequireAnotherCreateAction() throws {
        let catalog = try JSONDecoder().decode(Capabilities.self, from: data("capabilities"))
        let visible = try XCTUnwrap(NativeCreateRules.preview(catalog: catalog, group: .text, difficulty: .standard, selectedID: "auto").terms)
        let quoteData = try data("quote")
        let quote = try JSONDecoder().decode(Quote.self, from: quoteData)
        XCTAssertEqual(visible, CreateTerms(quote: quote))
        for (key, value) in [("max_credits", 21 as Any), ("model_id", "other" as Any), ("release_id", "new-release" as Any), ("route", "other-provider" as Any), ("price_version", "new-price" as Any), ("cancel_terms", "Changed terms" as Any), ("data_handling_terms", "Changed data destination" as Any)] {
            var object = try XCTUnwrap(JSONSerialization.jsonObject(with: quoteData) as? [String: Any]); object[key] = value
            let changed = try JSONDecoder().decode(Quote.self, from: JSONSerialization.data(withJSONObject: object))
            XCTAssertNotEqual(visible, CreateTerms(quote: changed))
        }
    }
}
