import XCTest
@testable import Tulshe

final class ClientRulesTests: XCTestCase {
    func testDraftKeysKeepAccountsAndWorkspacesSeparate() {
        XCTAssertNotEqual(DraftIdentity.key(userID: "alice", workspaceID: "alpha"), DraftIdentity.key(userID: "alice", workspaceID: "beta"))
        XCTAssertNotEqual(DraftIdentity.key(userID: "alice", workspaceID: "alpha"), DraftIdentity.key(userID: "bob", workspaceID: "alpha"))
    }
    func testTerminalStatesAreFinal() {
        for state in ["completed", "partial", "failed", "cancelled"] { XCTAssertTrue(DraftIdentity.terminal(state)) }
        for state in ["queued", "processing", "validating"] { XCTAssertFalse(DraftIdentity.terminal(state)) }
    }
    func testGeneratedMoneyIsInt64AndAdditionalFieldsAreCompatible() throws {
        let data = Data("{\"workspace_id\":\"alpha\",\"plan\":\"creator\",\"price_version\":\"v1\",\"available_credits\":9007199254740991,\"held_credits\":20,\"allowance_credits\":100,\"paid_credits\":50,\"lots\":[],\"transactions\":[],\"future_field\":true}".utf8)
        let credits = try JSONDecoder().decode(Credits.self, from: data)
        XCTAssertEqual(credits.available_credits, 9_007_199_254_740_991)
        let roundtrip = try JSONDecoder().decode(Credits.self, from: JSONEncoder().encode(credits))
        XCTAssertEqual(roundtrip.held_credits, 20)
    }
}
