import XCTest

final class StudioUITests: XCTestCase {
    func testOneCreateUsesAutoWithoutAQuoteSheet() throws {
        let app = XCUIApplication()
        app.launchEnvironment["TULSHE_API_URL"] = ProcessInfo.processInfo.environment["TULSHE_API_URL"] ?? "http://localhost:8000"
        app.launch()
        if app.buttons["Alice · Alpha Studio"].waitForExistence(timeout: 5) { app.buttons["Alice · Alpha Studio"].tap() }
        let prompt = app.textViews["Creation prompt"]
        XCTAssertTrue(prompt.waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["Model"].exists || app.staticTexts["Auto"].exists)
        XCTAssertFalse(app.buttons["Review creation"].exists)
        prompt.tap(); prompt.typeText("Write a friendly studio welcome.")
        let create = app.buttons["create-generation"]
        XCTAssertTrue(create.isEnabled)
        create.tap()
        XCTAssertTrue(app.navigationBars["Creation"].waitForExistence(timeout: 15))
        XCTAssertFalse(app.navigationBars["Review creation"].exists)
    }
}
