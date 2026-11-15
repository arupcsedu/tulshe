import XCTest

final class StudioUITests: XCTestCase {
    func testNativeCreateQuoteAndRecovery() throws {
        let app = XCUIApplication()
        app.launchEnvironment["TULSHE_API_URL"] = ProcessInfo.processInfo.environment["TULSHE_API_URL"] ?? "http://localhost:8000"
        app.launch()
        if app.buttons["Alice · Alpha Studio"].waitForExistence(timeout: 5) { app.buttons["Alice · Alpha Studio"].tap() }
        let prompt = app.textViews["Creation prompt"]
        XCTAssertTrue(prompt.waitForExistence(timeout: 15))
        prompt.tap(); prompt.typeText("Write a friendly studio welcome.")
        app.buttons["Review creation"].tap()
        XCTAssertTrue(app.navigationBars["Review creation"].waitForExistence(timeout: 10))
        app.buttons["Keep editing"].tap()
        XCTAssertTrue(prompt.value as? String == "Write a friendly studio welcome.")
    }
}
