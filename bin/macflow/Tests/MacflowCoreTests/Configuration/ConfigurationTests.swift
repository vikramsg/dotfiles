import Foundation
import Testing
@testable import MacflowCore

@Suite struct ConfigurationTests {
    private var validConfigurationJSON: String {
        """
        {
          "server": {"host": "127.0.0.1", "port": 17421},
          "appearance": {"theme": "tokyo-night"},
          "applications": {"first": {"bundle_id": "example.first"}},
          "layouts": {
            "full": {
              "type": "maximize",
              "applications": ["first"],
              "focus": "first"
            }
          },
          "shelves": {
            "images": {
              "sources": [
                {
                  "id": "local",
                  "label": "Local",
                  "icon": "folder",
                  "directory": "/Users/Shared/Screenshots"
                }
              ],
              "extensions": ["png"],
              "height": 300,
              "thumbnail_width": 200,
              "spacing": 10,
              "margin": 20,
              "close_after_drag": true,
              "close_delay": 0.2,
              "restore_focus": true
            }
          },
          "hotkeys": [
            {
              "modifiers": ["cmd", "shift"],
              "key": "g",
              "scope": "global",
              "action": {"type": "apply_layout", "layout": "full"}
            }
          ],
          "screenshots": {
            "directory": "/Users/Shared/Screenshots",
            "extensions": ["png"],
            "debounce_seconds": 0.2,
            "capture_settle_seconds": 0.15,
            "preview": {
              "width": 360,
              "max_height": 260,
              "margin": 24,
              "timeout_seconds": 8,
              "corner_radius": 12
            }
          }
        }
        """
    }

    @Test func testXDGPaths() {
        let environment = ["HOME": "/Users/test", "XDG_CONFIG_HOME": "/custom/config"]
        #expect(ConfigurationLoader.workflowURL(environment: environment).path == "/custom/config/macflow/config.json")
    }

    @Test func testConfigurationDecodesExpectedValues() throws {
        let configuration = try decode(validConfigurationJSON)
        #expect(configuration.applications["first"]?.bundleID == "example.first")
        #expect(configuration.server.host == "127.0.0.1")
        #expect(configuration.appearance.theme == "tokyo-night")
        #expect(configuration.shelves["images"]?.sources.first?.directory == .path("/Users/Shared/Screenshots"))
        #expect(configuration.screenshots.directory == .path("/Users/Shared/Screenshots"))
        #expect(configuration.hotkeys.first?.action.layout == "full")
        #expect(configuration.hotkeys.first?.scope == .global)
    }

    @Test func testValidConfigurationPassesValidation() throws {
        try decode(validConfigurationJSON).validate()
    }

    @Test func omittedSplitStateUsesTheMacflowApplicationSupportDirectory() throws {
        let configuration = try decode(validConfigurationJSON)
        #expect(configuration.state.path == "~/Library/Application Support/Macflow/state.json")
        #expect(configuration.state.url == FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Macflow/state.json"))
    }

    @Test func configuredSplitStatePathSurvivesEncoding() throws {
        let path = "/Users/Shared/Split State.json"
        let text = validConfigurationJSON.replacingOccurrences(
            of: #""appearance":"#, with: #""state": {"path": "\#(path)"}, "appearance":"#
        )
        let configuration = try decode(text)
        try configuration.validate()
        let encoded = try JSONEncoder().encode(configuration)
        let decoded = try JSONDecoder().decode(WorkflowConfiguration.self, from: encoded)
        #expect(decoded.state.url.path == path)
    }

    @Test(arguments: ["", "   ", #"\t\n"#])
    func splitStateRejectsBlankPaths(path: String) throws {
        let text = validConfigurationJSON.replacingOccurrences(
            of: #""appearance":"#, with: #""state": {"path": "\#(path)"}, "appearance":"#
        )
        let configuration = try decode(text)
        #expect(throws: WorkflowValidationError.invalidStatePath) { try configuration.validate() }
    }

    @Test func profileIdentityExpandsTheDirectoryAndKeepsItInConfiguration() throws {
        let path = "~/Library/Application Support/Macflow/browser"
        let text = validConfigurationJSON.replacingOccurrences(
            of: #""bundle_id": "example.first""#,
            with: #""bundle_id": "example.first", "user_data_dir": "\#(path)""#
        )
        let configuration = try decode(text)
        try configuration.validate()
        let app = try #require(configuration.applications["first"])
        #expect(app.identity == .isolatedProfile(
            bundleID: "example.first",
            userDataDir: FileManager.default.homeDirectoryForCurrentUser.path + "/Library/Application Support/Macflow/browser"
        ))
        let encoded = try JSONEncoder().encode(configuration)
        #expect(try JSONDecoder().decode(WorkflowConfiguration.self, from: encoded).applications["first"]?.userDataDir == path)
        #expect(try decode(validConfigurationJSON).applications["first"]?.identity == .bundle("example.first"))
    }

    @Test(arguments: ["", "  "])
    func rejectsABlankProfileDirectory(_ path: String) throws {
        let text = validConfigurationJSON.replacingOccurrences(
            of: #""bundle_id": "example.first""#,
            with: #""bundle_id": "example.first", "user_data_dir": "\#(path)""#
        )
        let configuration = try decode(text)
        #expect(throws: WorkflowValidationError.invalidUserDataDir("first")) { try configuration.validate() }
    }

    @Test func testScreenshotFoldersAcceptTheMacOSScreenshotLocation() throws {
        let text = validConfigurationJSON.replacingOccurrences(
            of: "\"/Users/Shared/Screenshots\"",
            with: "{\"macos\": \"screenshot-location\"}"
        )
        let configuration = try decode(text)
        try configuration.validate()
        #expect(configuration.shelves["images"]?.sources.first?.directory == .macOSScreenshotLocation)
        #expect(configuration.screenshots.directory == .macOSScreenshotLocation)
    }

    @Test func testConfigurationRejectsBlankFolderPaths() throws {
        let text = validConfigurationJSON.replacingOccurrences(of: "\"/Users/Shared/Screenshots\"", with: "\"\"")
        do {
            try decode(text).validate()
            Issue.record("Expected blank folder paths to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidShelf("images"))
        }
        let screenshotsOnly = validConfigurationJSON.replacingOccurrences(
            of: "\"directory\": \"/Users/Shared/Screenshots\",",
            with: "\"directory\": \"\","
        )
        do {
            try decode(screenshotsOnly).validate()
            Issue.record("Expected a blank screenshots directory to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidScreenshotDirectory)
        }
    }

    @Test func testShelfDefaultsToFiveItemsWhenLimitIsOmitted() throws {
        let configuration = try decode(validConfigurationJSON)
        #expect(configuration.shelves["images"]?.maxItems == 5)
    }

    @Test func testShelfUsesConfiguredItemLimit() throws {
        let text = validConfigurationJSON.replacingOccurrences(
            of: "\"extensions\": [\"png\"]",
            with: "\"extensions\": [\"png\"], \"max_items\": 3"
        )
        let configuration = try decode(text)
        #expect(configuration.shelves["images"]?.maxItems == 3)
    }

    @Test func testConfigurationRejectsNonpositiveShelfItemLimit() throws {
        for limit in [0, -1] {
            let text = validConfigurationJSON.replacingOccurrences(
                of: "\"extensions\": [\"png\"]",
                with: "\"extensions\": [\"png\"], \"max_items\": \(limit)"
            )
            do {
                try decode(text).validate()
                Issue.record("Expected nonpositive shelf item limit to fail validation")
            } catch {
                #expect(error as? WorkflowValidationError == .invalidShelf("images"))
            }
        }
    }

    @Test func testConfigurationDefaultsToSystemThemeWhenAppearanceIsOmitted() throws {
        let text = validConfigurationJSON.replacingOccurrences(
            of: "\"appearance\": {\"theme\": \"tokyo-night\"},",
            with: ""
        )
        #expect(try decode(text).appearance.theme == "system")
    }

    @Test func testConfigurationRejectsEmptyThemeName() throws {
        let text = validConfigurationJSON.replacingOccurrences(of: "\"tokyo-night\"", with: "\"\"")
        do {
            try decode(text).validate()
            Issue.record("Expected empty theme name to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidTheme)
        }
    }

    @Test func testConfigurationRejectsDuplicateShelfSourceIdentifiers() throws {
        var object = try #require(
            JSONSerialization.jsonObject(with: Data(validConfigurationJSON.utf8)) as? [String: Any]
        )
        var shelves = try #require(object["shelves"] as? [String: Any])
        var images = try #require(shelves["images"] as? [String: Any])
        var sources = try #require(images["sources"] as? [[String: Any]])
        sources.append(sources[0])
        images["sources"] = sources
        shelves["images"] = images
        object["shelves"] = shelves
        let data = try JSONSerialization.data(withJSONObject: object)

        do {
            try JSONDecoder().decode(WorkflowConfiguration.self, from: data).validate()
            Issue.record("Expected duplicate shelf source identifiers to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidShelf("images"))
        }
    }

    @Test func testConfigurationRejectsUnknownLayoutAction() throws {
        let text = validConfigurationJSON.replacingOccurrences(
            of: "\"layout\": \"full\"",
            with: "\"layout\": \"missing\""
        )
        do {
            try decode(text).validate()
            Issue.record("Expected unknown layout action to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidAction(0))
        }
    }

    @Test func testConfigurationRejectsFocusOutsideLayoutParticipants() throws {
        let text = validConfigurationJSON
            .replacingOccurrences(
                of: "\"applications\": {\"first\": {\"bundle_id\": \"example.first\"}}",
                with: "\"applications\": {\"first\": {\"bundle_id\": \"example.first\"}, \"other\": {\"bundle_id\": \"example.other\"}}"
            )
            .replacingOccurrences(of: "\"focus\": \"first\"", with: "\"focus\": \"other\"")
        do {
            try decode(text).validate()
            Issue.record("Expected out-of-layout focus to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidLayout("full"))
        }
    }

    @Test func testConfigurationRejectsNonLoopbackServer() throws {
        let text = validConfigurationJSON.replacingOccurrences(of: "\"127.0.0.1\"", with: "\"0.0.0.0\"")
        do {
            try decode(text).validate()
            Issue.record("Expected non-loopback server to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidServerHost("0.0.0.0"))
        }
    }

    @Test func testConfigurationRejectsUnsupportedKey() throws {
        let text = validConfigurationJSON.replacingOccurrences(of: "\"key\": \"g\"", with: "\"key\": \"invalid\"")
        do {
            try decode(text).validate()
            Issue.record("Expected unsupported key to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidAction(0))
        }
    }

    @Test func testConfigurationRejectsUnsupportedModifier() throws {
        let text = validConfigurationJSON.replacingOccurrences(
            of: "\"modifiers\": [\"cmd\", \"shift\"]",
            with: "\"modifiers\": [\"hyper\"]"
        )
        do {
            try decode(text).validate()
            Issue.record("Expected unsupported modifier to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidAction(0))
        }
    }

    @Test func testConfigurationRequiresSupportedHotKeyScope() {
        let missing = validConfigurationJSON.replacingOccurrences(of: "\"scope\": \"global\",", with: "")
        #expect(throws: Error.self) {
            try decode(missing)
        }

        let unsupported = validConfigurationJSON.replacingOccurrences(
            of: "\"scope\": \"global\"",
            with: "\"scope\": \"application\""
        )
        #expect(throws: Error.self) {
            try decode(unsupported)
        }
    }

    @Test func testConfigurationRejectsDuplicateGlobalShortcut() throws {
        let duplicate = validConfigurationJSON.replacingOccurrences(
            of: """
            {
                  "modifiers": ["cmd", "shift"],
                  "key": "g",
                  "scope": "global",
                  "action": {"type": "apply_layout", "layout": "full"}
                }
            """,
            with: """
            {
                  "modifiers": ["cmd", "shift"],
                  "key": "g",
                  "scope": "global",
                  "action": {"type": "apply_layout", "layout": "full"}
                },
                {
                  "modifiers": ["command", "shift"],
                  "key": "g",
                  "scope": "global",
                  "action": {"type": "apply_layout", "layout": "full"}
                }
            """
        )
        do {
            try decode(duplicate).validate()
            Issue.record("Expected duplicate global shortcut to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .duplicateHotKey(1))
        }
    }

    @Test func testNotesShelfDecodesAndItsHotKeyResolves() throws {
        let configuration = try notesConfiguration(notesShelf: notesShelfObject)
        try configuration.validate()
        #expect(configuration.notesShelf?.maxItems == 5)
        #expect(configuration.notesShelf?.cardWidth == 220)
        #expect(configuration.hotkeys.first?.action.type == .showNotesShelf)
    }

    @Test(arguments: ["max_items", "card_width", "height"])
    func testNotesShelfRejectsNonPositiveSizes(key: String) throws {
        var shelf = notesShelfObject
        shelf[key] = 0
        do {
            try notesConfiguration(notesShelf: shelf).validate()
            Issue.record("Expected \(key) = 0 to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidNotesShelf)
        }
    }

    @Test func testNotesShelfHotKeyRequiresTheNotesShelf() throws {
        do {
            try notesConfiguration(notesShelf: nil).validate()
            Issue.record("Expected show_notes_shelf without notes_shelf to fail validation")
        } catch {
            #expect(error as? WorkflowValidationError == .invalidAction(0))
        }
    }

    private var notesShelfObject: [String: Any] {
        [
            "max_items": 5,
            "card_width": 220,
            "height": 250,
            "spacing": 8,
            "margin": 12,
            "close_after_drag": true,
            "close_delay": 0.2,
            "restore_focus": true,
        ]
    }

    private func notesConfiguration(notesShelf: [String: Any]?) throws -> WorkflowConfiguration {
        var object = try #require(
            JSONSerialization.jsonObject(with: Data(validConfigurationJSON.utf8)) as? [String: Any]
        )
        object["notes_shelf"] = notesShelf
        object["hotkeys"] = [[
            "modifiers": ["cmd", "shift"],
            "key": "k",
            "scope": "global",
            "action": ["type": "show_notes_shelf"],
        ]]
        return try JSONDecoder().decode(WorkflowConfiguration.self, from: JSONSerialization.data(withJSONObject: object))
    }

    private func decode(_ json: String) throws -> WorkflowConfiguration {
        try JSONDecoder().decode(WorkflowConfiguration.self, from: Data(json.utf8))
    }
}
