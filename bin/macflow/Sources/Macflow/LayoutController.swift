import AppKit
import MacflowCore

protocol LayoutApplications {
    func running(_ identity: ApplicationIdentity) -> [pid_t]
    @MainActor func launch(_ identity: ApplicationIdentity) async throws -> pid_t
}

protocol LayoutWindows: SplitWindows {
    func targetWindow(pid: pid_t) -> WindowRecord?
    func createWindow(pid: pid_t)
    func setFullScreen(_ enabled: Bool, for window: WindowRecord) throws
    func raise(_ window: WindowRecord) throws
    func focus(_ window: WindowRecord) throws
}

protocol LayoutScreens {
    func containing(_ frame: CGRect) -> ScreenRecord?
}

extension ApplicationService: LayoutApplications {}
extension WindowService: LayoutWindows {}
extension ScreenService: LayoutScreens {}

enum LayoutError: LocalizedError {
    case unknown(String)
    case inProgress(String)
    case fullScreenExitTimedOut(String)

    var errorDescription: String? {
        switch self {
        case let .unknown(identifier): "Unknown layout: \(identifier)"
        case let .inProgress(identifier): "Layout \(identifier) is already being applied"
        case let .fullScreenExitTimedOut(alias): "Window for \(alias) did not return from full-screen"
        }
    }
}

@MainActor
final class LayoutController {
    private let windows: any LayoutWindows
    private let screens: any LayoutScreens
    private let applicationService: any LayoutApplications
    private let applications: [String: WorkflowConfiguration.Application]
    private let layouts: [String: WorkflowConfiguration.Layout]
    private let split: SplitSessionController
    private var applyingLayout: String?

    init(
        applications: [String: WorkflowConfiguration.Application],
        layouts: [String: WorkflowConfiguration.Layout],
        applicationService: any LayoutApplications,
        windows: any LayoutWindows,
        screens: any LayoutScreens,
        split: SplitSessionController
    ) {
        self.applications = applications
        self.layouts = layouts
        self.applicationService = applicationService
        self.windows = windows
        self.screens = screens
        self.split = split
    }

    func apply(layout identifier: String) async throws {
        guard let layout = layouts[identifier] else { throw LayoutError.unknown(identifier) }
        if let applyingLayout { throw LayoutError.inProgress(applyingLayout) }
        applyingLayout = identifier
        defer { applyingLayout = nil }
        if layout.type == .columns, layout.applications.count == 2 {
            try await applySplit(identifier: identifier, layout: layout)
            return
        }
        let resolved = try await resolveWindows(for: layout.applications)
        let screen = try targetScreen(for: layout, windows: resolved)
        let plan = try LayoutPlanner.plan(layout: layout, screen: screen.visibleFrame.workflowFrame)
        split.deactivate()
        try await execute(plan.operations, windows: resolved)
    }

    private func applySplit(identifier: String, layout: WorkflowConfiguration.Layout) async throws {
        if let target = split.activeToggleTarget(layoutID: identifier, focus: layout.focus) {
            try restore(target.window, to: target.restoration)
            split.deactivate(.sessionOnly)
            return
        }

        let closeGeneration = split.closeGeneration
        let focus = try await resolveWindow(for: layout.focus)
        let suspendedRestoration = split.suspendedRestoration(for: identifier, focusWindow: focus)
        let desktopFocus = try await returnToDesktop(focus, alias: layout.focus)
        do {
            // Other Desktop windows aren't on-screen while the focus window owns a full-screen Space.
            var resolved = try await resolveWindows(for: layout.applications.filter { $0 != layout.focus })
            resolved[layout.focus] = desktopFocus.window
            try await arrangeSplit(
                identifier: identifier, layout: layout, windows: resolved,
                restoration: suspendedRestoration ?? desktopFocus.restoration, closeGeneration: closeGeneration
            )
        } catch {
            if desktopFocus.restoration == .nativeFullScreen {
                try? windows.setFullScreen(true, for: desktopFocus.window)
            }
            throw error
        }
    }

    private func returnToDesktop(
        _ window: WindowRecord, alias: String
    ) async throws -> (window: WindowRecord, restoration: SplitRestoration) {
        guard windows.isFullScreen(window) else { return (window, .maximize) }
        try windows.setFullScreen(false, for: window)
        guard let returned = try await pollForWindow(attempts: 30, find: {
            guard let current = try? windows.window(matching: window),
                  !windows.isFullScreen(current), current.onScreen else { return nil }
            return current
        }) else { throw LayoutError.fullScreenExitTimedOut(alias) }
        return (returned, .nativeFullScreen)
    }

    private func restore(_ window: WindowRecord, to restoration: SplitRestoration) throws {
        switch restoration {
        case .nativeFullScreen:
            try windows.setFullScreen(true, for: window)
        case .maximize:
            let originalFrame = try windows.frame(of: window.element)
            guard let screen = screens.containing(originalFrame) else {
                throw AutomationError.windowNotFound("screen")
            }
            do {
                try windows.setFrame(screen.visibleFrame, for: window)
                try windows.focus(window)
            } catch {
                try? windows.setFrame(originalFrame, for: window)
                throw error
            }
        }
    }

    private func resolveWindows(for aliases: [String]) async throws -> [String: WindowRecord] {
        var resolved: [String: WindowRecord] = [:]
        for alias in aliases {
            resolved[alias] = try await resolveWindow(for: alias)
        }
        return resolved
    }

    private func resolveWindow(for alias: String) async throws -> WindowRecord {
        guard let app = applications[alias] else {
            throw NSError(
                domain: "MacWorkflow.Layout", code: 2,
                userInfo: [NSLocalizedDescriptionKey: "Unknown application: \(alias)"]
            )
        }
        return try await ensureWindow(for: app.identity)
    }

    private func ensureWindow(for identity: ApplicationIdentity) async throws -> WindowRecord {
        let running = applicationService.running(identity)
        let pid: pid_t
        if let first = running.first {
            for candidate in running {
                if let window = windows.targetWindow(pid: candidate) { return window }
            }
            pid = first
        } else {
            pid = try await applicationService.launch(identity)
            if let window = try await pollForWindow(attempts: 10, find: { windows.targetWindow(pid: pid) }) { return window }
        }
        windows.createWindow(pid: pid)
        guard let window = try await pollForWindow(attempts: 40, find: { windows.targetWindow(pid: pid) }) else {
            throw AutomationError.windowNotFound("PID \(pid)")
        }
        return window
    }

    private func pollForWindow(attempts: Int, find: () -> WindowRecord?) async throws -> WindowRecord? {
        for attempt in 0...attempts {
            try Task.checkCancellation()
            if let window = find() { return window }
            if attempt < attempts { try await Task.sleep(for: .milliseconds(100)) }
        }
        return nil
    }

    private func targetScreen(
        for layout: WorkflowConfiguration.Layout, windows resolved: [String: WindowRecord]
    ) throws -> ScreenRecord {
        guard let firstAlias = layout.applications.first, let firstWindow = resolved[firstAlias] else {
            throw AutomationError.windowNotFound("layout")
        }
        let targetAlias = layout.targetScreenApplication ?? firstAlias
        let targetWindow = resolved[targetAlias] ?? firstWindow
        guard let screen = screens.containing(targetWindow.frame) else {
            throw AutomationError.windowNotFound("screen")
        }
        return screen
    }

    private func arrangeSplit(
        identifier: String,
        layout: WorkflowConfiguration.Layout,
        windows resolved: [String: WindowRecord],
        restoration: SplitRestoration,
        closeGeneration: Int
    ) async throws {
        let bounds = try targetScreen(for: layout, windows: resolved).visibleFrame.workflowFrame
        let plan = try LayoutPlanner.plan(layout: layout, screen: bounds)
        let columns: [(SplitParticipant, WindowRecord)] = plan.operations.compactMap { operation in
            guard case let .setFrame(alias, frame) = operation, let window = resolved[alias] else { return nil }
            return (SplitParticipant(alias: alias, pid: window.pid, frame: frame), window)
        }
        let (left, leftWindow) = columns[0]
        let (right, rightWindow) = columns[1]
        let usableWidth = left.frame.width + right.frame.width
        guard usableWidth > 0, !CFEqual(leftWindow.element, rightWindow.element) else {
            throw SplitSessionError.geometryRejected
        }
        let session = split.restoringSavedRatio(in: ActiveSplit(
            layoutID: identifier, screen: bounds, left: left, right: right,
            ratio: left.frame.width / usableWidth, gap: layout.gap ?? 0, minPaneWidth: 320
        ))
        let originalLeft = try windows.frame(of: leftWindow.element)
        let originalRight = try windows.frame(of: rightWindow.element)
        try Task.checkCancellation()
        let prepared: SplitSessionController.TrackedSession?
        // Keep the current split until the replacement's frames and observers are ready.
        do {
            try windows.setFrame(session.left.frame.rect, for: leftWindow)
            try windows.setFrame(session.right.frame.rect, for: rightWindow)
            try split.verifyPlacement(session, left: leftWindow, right: rightWindow)
            prepared = split.closeGeneration == closeGeneration
                ? try split.prepare(session, left: leftWindow, right: rightWindow, focus: layout.focus, restoration: restoration)
                : nil
        } catch {
            try? windows.setFrame(originalLeft, for: leftWindow)
            try? windows.setFrame(originalRight, for: rightWindow)
            throw error
        }
        split.deactivate(.sessionOnly)
        try await execute(plan.operations.dropFirst(columns.count), windows: resolved)
        if let prepared, split.closeGeneration == closeGeneration {
            split.activate(prepared)
        }
    }

    private func execute(
        _ operations: some Sequence<LayoutOperation>,
        windows resolved: [String: WindowRecord]
    ) async throws {
        for operation in operations {
            try Task.checkCancellation()
            switch operation {
            case let .setFrame(alias, frame):
                guard let window = resolved[alias] else {
                    throw AutomationError.windowNotFound(alias)
                }
                try windows.setFrame(frame.rect, for: window)
            case let .raise(alias):
                guard let window = resolved[alias] else {
                    throw AutomationError.windowNotFound(alias)
                }
                try windows.raise(window)
            case let .wait(seconds):
                try await Task.sleep(for: .seconds(seconds))
            case let .focus(alias):
                guard let window = resolved[alias] else {
                    throw AutomationError.windowNotFound(alias)
                }
                try windows.focus(window)
            }
        }
    }
}
