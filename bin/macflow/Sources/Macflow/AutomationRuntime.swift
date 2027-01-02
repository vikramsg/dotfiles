import AppKit
import MacflowCore
import MacflowUI

@MainActor
final class AutomationRuntime {
    private let configurationURL: URL
    private let startupConfiguration: WorkflowConfiguration
    private let windows: WindowService
    private let screens: ScreenService
    private let hotKeys: HotKeyService
    private let overlay: ImageOverlayController
    private let automaticPreview: AutomaticPreviewController
    private let layout: LayoutController
    private let split: SplitSessionController
    private let shelves: ShelfPresenter
    private let capture: ScreenshotCaptureService
    private let server: HTTPServer

    init(
        configurationURL: URL = ConfigurationLoader.workflowURL(),
        token: String? = nil,
        hotKeys: HotKeyService = HotKeyService(),
        permissions: PermissionAccess = .live
    ) throws {
        let configuration = try ConfigurationLoader.loadWorkflow(from: configurationURL)
        try configuration.validate()
        let screenshotDirectory = configuration.screenshots.directory
        let theme = try BuiltInThemeCatalog.resolve(configuration.appearance.theme)
        let token = try token ?? RuntimeFiles.prepare(port: configuration.server.port)
        let profileBundleIDs = Set(configuration.applications.values.compactMap { application in
            application.userDataDir == nil ? nil : application.bundleID
        })
        let applications = ApplicationService(profileBundleIDs: profileBundleIDs)
        let windows = WindowService(applications: applications)
        let screens = ScreenService()
        let split = SplitSessionController(
            windows: windows, theme: theme, ratios: SplitRatioStore(url: configuration.state.url)
        )
        let overlay = ImageOverlayController(configuration: configuration.screenshots.preview, theme: theme)
        let automaticPreview = AutomaticPreviewController(
            directory: screenshotDirectory,
            configuration: configuration.screenshots,
            overlay: overlay
        )
        let layout = LayoutController(
            applications: configuration.applications,
            layouts: configuration.layouts,
            applicationService: applications,
            windows: windows,
            screens: screens,
            split: split
        )
        let notes = NotesService(pasteboard: .general)
        let shelves = ShelfPresenter(
            files: FileShelfController(windows: windows, screens: screens, hotKeys: hotKeys, theme: theme),
            notes: NotesShelfController(notes: notes, windows: windows, screens: screens, hotKeys: hotKeys, theme: theme)
        )
        let capture = ScreenshotCaptureService(defaultDirectory: screenshotDirectory)
        let server = HTTPServer(
            configuration: configuration.server,
            token: token,
            applications: applications,
            windows: windows,
            screens: screens,
            layout: layout,
            split: split,
            preview: overlay,
            screenshots: ScreenshotController(
                capture: capture, preview: overlay, watcher: automaticPreview,
                settleSeconds: configuration.screenshots.captureSettleSeconds
            ),
            shelves: shelves,
            notes: notes,
            hotKeyStatus: { hotKeys.status },
            permissions: permissions
        )
        self.configurationURL = configurationURL
        self.startupConfiguration = configuration
        self.windows = windows
        self.screens = screens
        self.hotKeys = hotKeys
        self.overlay = overlay
        self.automaticPreview = automaticPreview
        self.layout = layout
        self.split = split
        self.shelves = shelves
        self.capture = capture
        self.server = server
    }

    func start() throws {
        do {
            try hotKeys.start()
        } catch {
            NSLog("Global shortcuts unavailable: \(error.localizedDescription)")
        }
        for binding in startupConfiguration.hotkeys {
            do {
                try hotKeys.register(
                    modifiers: binding.modifiers,
                    key: binding.key,
                    scope: binding.scope
                ) { [weak self] in
                    self?.execute(binding.action)
                }
            } catch {
                NSLog("Could not register hotkey \(binding.modifiers)+\(binding.key): \(error.localizedDescription)")
            }
        }
        try automaticPreview.start()
        try server.start()
        NSLog("Macflow started on \(startupConfiguration.server.host):\(startupConfiguration.server.port)")
    }

    var httpPort: UInt16? { server.port }

    func stop() {
        server.stop()
        split.deactivate()
        automaticPreview.stop()
        hotKeys.stop()
    }

    func showFirstShelf() {
        guard let configuration = loadCurrentConfigurationOrReport() else { return }
        guard let name = configuration.shelves.keys.sorted().first,
              let shelfConfiguration = configuration.shelves[name]
        else {
            NSSound.beep()
            return
        }
        presentShelf(named: name, configuration: shelfConfiguration)
    }

    private func execute(_ action: WorkflowConfiguration.Action) {
        switch action.type {
        case .applyLayout:
            guard let identifier = action.layout else { return report("apply_layout requires layout") }
            Task {
                do {
                    try await layout.apply(layout: identifier)
                } catch {
                    report(error.localizedDescription)
                }
            }
        case .showFileShelf:
            guard let name = action.shelf else { return report("show_file_shelf requires shelf") }
            showShelf(named: name)
        case .showNotesShelf:
            showNotesShelf()
        }
    }

    private func showShelf(named name: String) {
        guard let workflow = loadCurrentConfigurationOrReport() else { return }
        guard let configuration = workflow.shelves[name] else {
            return report("Unknown shelf: \(name)")
        }
        presentShelf(named: name, configuration: configuration)
    }

    private func presentShelf(named name: String, configuration: WorkflowConfiguration.Shelf) {
        if shelves.showFiles(configuration: configuration) == nil {
            report("Could not show shelf: \(name)")
        }
    }

    private func showNotesShelf() {
        guard let workflow = loadCurrentConfigurationOrReport() else { return }
        guard let configuration = workflow.notesShelf else {
            return report("notes_shelf is not configured")
        }
        if shelves.showNotes(configuration: configuration) == nil {
            report("Could not show the notes shelf")
        }
    }

    private func loadCurrentConfigurationOrReport() -> WorkflowConfiguration? {
        do {
            let configuration = try ConfigurationLoader.loadWorkflow(from: configurationURL)
            try configuration.validate()
            return configuration
        } catch {
            report("Could not load configuration: \(error.localizedDescription)")
            return nil
        }
    }

    private func report(_ message: String) {
        NSLog("Macflow: \(message)")
        NSSound.beep()
    }
}
