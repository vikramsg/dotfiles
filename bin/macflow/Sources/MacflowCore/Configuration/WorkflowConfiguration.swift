import Foundation

public enum ApplicationIdentity: Equatable {
    case bundle(String)
    case isolatedProfile(bundleID: String, userDataDir: String)

    public var bundleID: String {
        switch self {
        case let .bundle(bundleID), let .isolatedProfile(bundleID, _): bundleID
        }
    }
}

/// A configured folder: a path, or wherever macOS saves screenshots.
/// JSON: `"~/Pictures"` or `{"macos": "screenshot-location"}`.
public enum FolderLocation: Codable, Equatable {
    case path(String)
    case macOSScreenshotLocation

    private struct MacOSSetting: Codable {
        enum Name: String, Codable {
            case screenshotLocation = "screenshot-location"
        }

        let macos: Name
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if let path = try? container.decode(String.self) {
            self = .path(path)
        } else {
            _ = try container.decode(MacOSSetting.self)
            self = .macOSScreenshotLocation
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case let .path(path): try container.encode(path)
        case .macOSScreenshotLocation: try container.encode(MacOSSetting(macos: .screenshotLocation))
        }
    }

    public var isBlankPath: Bool {
        if case let .path(path) = self { return path.isEmpty }
        return false
    }

    /// The `location` preference of `com.apple.screencapture`; nil when the user never changed it.
    public static func systemScreenshotLocation() -> String? {
        CFPreferencesCopyAppValue("location" as CFString, "com.apple.screencapture" as CFString) as? String
    }

    /// Resolved at each call, so a changed macOS setting applies without restarting.
    public func url(screenshotLocation: () -> String? = FolderLocation.systemScreenshotLocation) -> URL {
        let path: String
        switch self {
        case let .path(configured): path = configured
        case .macOSScreenshotLocation: path = screenshotLocation() ?? "~/Desktop"
        }
        return URL(fileURLWithPath: NSString(string: path).expandingTildeInPath, isDirectory: true)
    }
}

public struct WorkflowConfiguration: Codable, Equatable {
    public struct Appearance: Codable, Equatable {
        public let theme: String

        public init(theme: String = "system") {
            self.theme = theme
        }
    }

    public struct Server: Codable, Equatable {
        public let host: String
        public let port: UInt16
    }

    public struct State: Codable, Equatable {
        public let path: String

        public init(path: String = "~/Library/Application Support/Macflow/state.json") {
            self.path = path
        }

        public var url: URL {
            URL(fileURLWithPath: NSString(string: path).expandingTildeInPath, isDirectory: false)
        }
    }

    public struct Application: Codable, Equatable {
        public let bundleID: String
        public let userDataDir: String?

        public var identity: ApplicationIdentity {
            guard let userDataDir else { return .bundle(bundleID) }
            let expanded = NSString(string: userDataDir).expandingTildeInPath
            let path = URL(fileURLWithPath: expanded, isDirectory: true).standardizedFileURL.path
            return .isolatedProfile(bundleID: bundleID, userDataDir: path)
        }

        enum CodingKeys: String, CodingKey {
            case bundleID = "bundle_id"
            case userDataDir = "user_data_dir"
        }
    }

    public struct Layout: Codable, Equatable {
        public let type: LayoutType
        public let applications: [String]
        public let ratios: [Double]?
        public let targetScreenApplication: String?
        public let focus: String
        public let gap: Double?

        enum CodingKeys: String, CodingKey {
            case type, applications, ratios, focus, gap
            case targetScreenApplication = "target_screen_application"
        }

        public init(
            type: LayoutType,
            applications: [String],
            ratios: [Double]? = nil,
            targetScreenApplication: String? = nil,
            focus: String,
            gap: Double? = nil
        ) {
            self.type = type
            self.applications = applications
            self.ratios = ratios
            self.targetScreenApplication = targetScreenApplication
            self.focus = focus
            self.gap = gap
        }
    }

    public struct Shelf: Codable, Equatable {
        public static let defaultMaxItems = 5

        public struct Source: Codable, Equatable {
            public let id: String
            public let label: String
            public let icon: String
            public let directory: FolderLocation

            public init(id: String, label: String, icon: String, directory: FolderLocation) {
                self.id = id
                self.label = label
                self.icon = icon
                self.directory = directory
            }
        }

        public let sources: [Source]
        public let extensions: [String]
        public let height: Double
        public let thumbnailWidth: Double
        public let spacing: Double
        public let margin: Double
        public let closeAfterDrag: Bool
        public let closeDelay: Double
        public let restoreFocus: Bool
        public let maxItems: Int

        enum CodingKeys: String, CodingKey {
            case sources, extensions, height, spacing, margin
            case thumbnailWidth = "thumbnail_width"
            case closeAfterDrag = "close_after_drag"
            case closeDelay = "close_delay"
            case restoreFocus = "restore_focus"
            case maxItems = "max_items"
        }

        public init(
            sources: [Source],
            extensions: [String],
            height: Double,
            thumbnailWidth: Double,
            spacing: Double,
            margin: Double,
            closeAfterDrag: Bool,
            closeDelay: Double,
            restoreFocus: Bool,
            maxItems: Int = defaultMaxItems
        ) {
            self.sources = sources
            self.extensions = extensions
            self.height = height
            self.thumbnailWidth = thumbnailWidth
            self.spacing = spacing
            self.margin = margin
            self.closeAfterDrag = closeAfterDrag
            self.closeDelay = closeDelay
            self.restoreFocus = restoreFocus
            self.maxItems = maxItems
        }

        public init(from decoder: Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            sources = try container.decode([Source].self, forKey: .sources)
            extensions = try container.decode([String].self, forKey: .extensions)
            height = try container.decode(Double.self, forKey: .height)
            thumbnailWidth = try container.decode(Double.self, forKey: .thumbnailWidth)
            spacing = try container.decode(Double.self, forKey: .spacing)
            margin = try container.decode(Double.self, forKey: .margin)
            closeAfterDrag = try container.decode(Bool.self, forKey: .closeAfterDrag)
            closeDelay = try container.decode(Double.self, forKey: .closeDelay)
            restoreFocus = try container.decode(Bool.self, forKey: .restoreFocus)
            maxItems = try container.decodeIfPresent(Int.self, forKey: .maxItems) ?? Self.defaultMaxItems
        }
    }

    public struct NotesShelf: Codable, Equatable {
        public let maxItems: Int
        public let cardWidth: Double
        public let height: Double
        public let spacing: Double
        public let margin: Double
        public let closeAfterDrag: Bool
        public let closeDelay: Double
        public let restoreFocus: Bool

        enum CodingKeys: String, CodingKey {
            case height, spacing, margin
            case maxItems = "max_items"
            case cardWidth = "card_width"
            case closeAfterDrag = "close_after_drag"
            case closeDelay = "close_delay"
            case restoreFocus = "restore_focus"
        }

        public init(
            maxItems: Int,
            cardWidth: Double,
            height: Double,
            spacing: Double,
            margin: Double,
            closeAfterDrag: Bool,
            closeDelay: Double,
            restoreFocus: Bool
        ) {
            self.maxItems = maxItems
            self.cardWidth = cardWidth
            self.height = height
            self.spacing = spacing
            self.margin = margin
            self.closeAfterDrag = closeAfterDrag
            self.closeDelay = closeDelay
            self.restoreFocus = restoreFocus
        }

        var isValid: Bool {
            maxItems > 0 && cardWidth > 0 && height > 0 && spacing >= 0 && margin >= 0 && closeDelay >= 0
        }
    }

    public struct Action: Codable, Equatable {
        public let type: AutomationActionType
        public let layout: String?
        public let shelf: String?
    }

    public struct HotKey: Codable, Equatable {
        public let modifiers: [String]
        public let key: String
        public let scope: HotKeyScope
        public let action: Action
    }

    public struct Screenshots: Codable, Equatable {
        public struct Preview: Codable, Equatable {
            public let width: Double
            public let maxHeight: Double
            public let margin: Double
            public let timeoutSeconds: Double
            public let cornerRadius: Double

            enum CodingKeys: String, CodingKey {
                case width, margin
                case maxHeight = "max_height"
                case timeoutSeconds = "timeout_seconds"
                case cornerRadius = "corner_radius"
            }
        }

        public let directory: FolderLocation
        public let extensions: [String]
        public let debounceSeconds: Double
        public let captureSettleSeconds: Double
        public let preview: Preview

        enum CodingKeys: String, CodingKey {
            case directory
            case extensions
            case debounceSeconds = "debounce_seconds"
            case captureSettleSeconds = "capture_settle_seconds"
            case preview
        }
    }

    public let server: Server
    public let appearance: Appearance
    public let state: State
    public let applications: [String: Application]
    public let layouts: [String: Layout]
    public let shelves: [String: Shelf]
    public let notesShelf: NotesShelf?
    public let hotkeys: [HotKey]
    public let screenshots: Screenshots

    enum CodingKeys: String, CodingKey {
        case server, appearance, state, applications, layouts, shelves, hotkeys, screenshots
        case notesShelf = "notes_shelf"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        server = try container.decode(Server.self, forKey: .server)
        appearance = try container.decodeIfPresent(Appearance.self, forKey: .appearance) ?? Appearance()
        state = try container.decodeIfPresent(State.self, forKey: .state) ?? State()
        applications = try container.decode([String: Application].self, forKey: .applications)
        layouts = try container.decode([String: Layout].self, forKey: .layouts)
        shelves = try container.decode([String: Shelf].self, forKey: .shelves)
        notesShelf = try container.decodeIfPresent(NotesShelf.self, forKey: .notesShelf)
        hotkeys = try container.decode([HotKey].self, forKey: .hotkeys)
        screenshots = try container.decode(Screenshots.self, forKey: .screenshots)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(server, forKey: .server)
        try container.encode(appearance, forKey: .appearance)
        try container.encode(state, forKey: .state)
        try container.encode(applications, forKey: .applications)
        try container.encode(layouts, forKey: .layouts)
        try container.encode(shelves, forKey: .shelves)
        try container.encodeIfPresent(notesShelf, forKey: .notesShelf)
        try container.encode(hotkeys, forKey: .hotkeys)
        try container.encode(screenshots, forKey: .screenshots)
    }

    public func validate() throws {
        guard ["127.0.0.1", "::1", "localhost"].contains(server.host.lowercased()) else {
            throw WorkflowValidationError.invalidServerHost(server.host)
        }
        guard !appearance.theme.isEmpty else {
            throw WorkflowValidationError.invalidTheme
        }
        guard !state.path.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw WorkflowValidationError.invalidStatePath
        }
        for (name, application) in applications {
            if let path = application.userDataDir, path.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                throw WorkflowValidationError.invalidUserDataDir(name)
            }
        }
        for (name, layout) in layouts {
            let applicationsExist = !layout.applications.isEmpty
                && layout.applications.allSatisfy { applications[$0] != nil }
                && layout.applications.contains(layout.focus)
                && layout.targetScreenApplication.map { applications[$0] != nil } != false
            let geometryIsValid: Bool
            switch layout.type {
            case .maximize:
                geometryIsValid = layout.applications.count == 1
            case .columns:
                geometryIsValid = layout.ratios?.count == layout.applications.count
                    && layout.ratios?.allSatisfy { $0 > 0 } == true
                    && (layout.gap ?? 0) >= 0
            }
            if !applicationsExist || !geometryIsValid {
                throw WorkflowValidationError.invalidLayout(name)
            }
        }

        var chords = Set<HotKeyChord>()
        for (index, hotkey) in hotkeys.enumerated() {
            let valid: Bool
            switch hotkey.action.type {
            case .applyLayout:
                valid = hotkey.action.layout.map { layouts[$0] != nil } == true
            case .showFileShelf:
                valid = hotkey.action.shelf.map { shelves[$0] != nil } == true
            case .showNotesShelf:
                valid = notesShelf != nil
            }
            let modifiersAreValid = hotkey.modifiers.allSatisfy {
                KeyCodeResolver.supportedModifiers.contains($0.lowercased())
            }
            guard let chord = HotKeyChord(modifiers: hotkey.modifiers, key: hotkey.key),
                  modifiersAreValid,
                  valid
            else {
                throw WorkflowValidationError.invalidAction(index)
            }
            if !chords.insert(chord).inserted {
                throw WorkflowValidationError.duplicateHotKey(index)
            }
        }

        for (name, shelf) in shelves {
            let identifiers = shelf.sources.map(\.id)
            let sourcesAreValid = !shelf.sources.isEmpty
                && Set(identifiers).count == identifiers.count
                && shelf.sources.allSatisfy {
                    !$0.id.isEmpty && !$0.label.isEmpty && !$0.icon.isEmpty && !$0.directory.isBlankPath
                }
            guard sourcesAreValid,
                  !shelf.extensions.isEmpty,
                  shelf.height > 0,
                  shelf.thumbnailWidth > 0,
                  shelf.closeDelay >= 0,
                  shelf.maxItems > 0
            else {
                throw WorkflowValidationError.invalidShelf(name)
            }
        }
        if let notesShelf, !notesShelf.isValid {
            throw WorkflowValidationError.invalidNotesShelf
        }
        guard !screenshots.directory.isBlankPath else {
            throw WorkflowValidationError.invalidScreenshotDirectory
        }
    }
}

public enum ConfigurationLoader {
    public static func xdgConfigHome(environment: [String: String] = ProcessInfo.processInfo.environment) -> URL {
        if let configured = environment["XDG_CONFIG_HOME"], !configured.isEmpty {
            return URL(fileURLWithPath: configured, isDirectory: true)
        }
        let home = environment["HOME"] ?? FileManager.default.homeDirectoryForCurrentUser.path
        return URL(fileURLWithPath: home, isDirectory: true).appendingPathComponent(".config", isDirectory: true)
    }

    public static func workflowURL(environment: [String: String] = ProcessInfo.processInfo.environment) -> URL {
        xdgConfigHome(environment: environment)
            .appendingPathComponent("macflow", isDirectory: true)
            .appendingPathComponent("config.json")
    }

    public static func loadWorkflow(from url: URL? = nil) throws -> WorkflowConfiguration {
        try decode(WorkflowConfiguration.self, from: url ?? workflowURL())
    }

    private static func decode<T: Decodable>(_ type: T.Type, from url: URL) throws -> T {
        try JSONDecoder().decode(type, from: Data(contentsOf: url))
    }
}
