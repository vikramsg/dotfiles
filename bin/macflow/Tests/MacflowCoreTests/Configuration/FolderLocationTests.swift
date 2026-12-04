import Foundation
import Testing
@testable import MacflowCore

@Suite struct FolderLocationTests {
    private let home = FileManager.default.homeDirectoryForCurrentUser

    @Test func testDecodesPathAndMacOSScreenshotLocation() throws {
        #expect(try decode("\"/tmp/shots\"") == .path("/tmp/shots"))
        #expect(try decode("{\"macos\": \"screenshot-location\"}") == .macOSScreenshotLocation)
    }

    @Test func testRejectsUnknownSettings() {
        for json in ["{\"macos\": \"downloads\"}", "{\"other\": \"screenshot-location\"}", "[]", "3"] {
            #expect(throws: DecodingError.self) { try decode(json) }
        }
    }

    @Test func testEncodingRoundTrips() throws {
        for location in [FolderLocation.path("~/Pictures"), .macOSScreenshotLocation] {
            let data = try JSONEncoder().encode([location])
            #expect(try JSONDecoder().decode([FolderLocation].self, from: data) == [location])
        }
    }

    @Test func testPathExpandsTildeWithoutReadingMacOSSetting() {
        let url = FolderLocation.path("~/Pictures").url(screenshotLocation: {
            Issue.record("A path must not read the macOS setting")
            return nil
        })
        #expect(url.path == home.appendingPathComponent("Pictures").path)
    }

    @Test func testMacOSScreenshotLocationUsesTheSetting() {
        #expect(FolderLocation.macOSScreenshotLocation.url(screenshotLocation: { "/tmp/shots" }).path == "/tmp/shots")
        #expect(
            FolderLocation.macOSScreenshotLocation.url(screenshotLocation: { "~/Pictures/Shots" }).path
                == home.appendingPathComponent("Pictures/Shots").path
        )
    }

    @Test func testMacOSScreenshotLocationDefaultsToDesktopWhenUnset() {
        #expect(
            FolderLocation.macOSScreenshotLocation.url(screenshotLocation: { nil }).path
                == home.appendingPathComponent("Desktop").path
        )
    }

    private func decode(_ json: String) throws -> FolderLocation {
        try JSONDecoder().decode(FolderLocation.self, from: Data(json.utf8))
    }
}
