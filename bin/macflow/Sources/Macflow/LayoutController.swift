import AppKit
import MacflowCore

protocol LayoutApplications {
    func running(_ identity: ApplicationIdentity) -> [pid_t]
    @MainActor func launch(_ identity: ApplicationIdentity) async throws -> pid_t
}

protocol LayoutWindows {
    func targetWindow(pid: pid_t) -> WindowRecord?
    func createWindow(pid: pid_t)
    func frame(of element: AXUIElement) throws -> CGRect
    func setFrame(_ frame: CGRect, for window: WindowRecord) throws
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

    var errorDescription: String? {
        switch self {
        case let .unknown(identifier): "Unknown layout: \(identifier)"
        case let .inProgress(identifier): "Layout \(identifier) is already being applied"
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
        let closeGeneration = split.closeGeneration
        let resolved = try await resolveWindows(for: layout.applications)
        try await arrange(identifier: identifier, layout: layout, windows: resolved, closeGeneration: closeGeneration)
    }

    private func resolveWindows(for aliases: [String]) async throws -> [String: WindowRecord] {
        var resolved: [String: WindowRecord] = [:]
        for alias in aliases {
            guard let app = applications[alias] else {
                throw NSError(
                    domain: "MacWorkflow.Layout", code: 2,
                    userInfo: [NSLocalizedDescriptionKey: "Unknown application: \(alias)"]
                )
            }
            resolved[alias] = try await ensureWindow(for: app.identity)
        }
        return resolved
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
            if let window = try await pollForWindow(pid: pid, attempts: 10) { return window }
        }
        windows.createWindow(pid: pid)
        guard let window = try await pollForWindow(pid: pid, attempts: 40) else {
            throw AutomationError.windowNotFound("PID \(pid)")
        }
        return window
    }

    private func pollForWindow(pid: pid_t, attempts: Int) async throws -> WindowRecord? {
        for attempt in 0...attempts {
            try Task.checkCancellation()
            if let window = windows.targetWindow(pid: pid) { return window }
            if attempt < attempts { try await Task.sleep(for: .milliseconds(100)) }
        }
        return nil
    }

    private func arrange(
        identifier: String,
        layout: WorkflowConfiguration.Layout,
        windows resolved: [String: WindowRecord],
        closeGeneration: Int
    ) async throws {
        guard let firstAlias = layout.applications.first, let firstWindow = resolved[firstAlias] else {
            throw AutomationError.windowNotFound("layout")
        }
        let targetAlias = layout.targetScreenApplication ?? firstAlias
        let targetWindow = resolved[targetAlias] ?? firstWindow
        guard let screen = screens.containing(targetWindow.frame) else {
            throw AutomationError.windowNotFound("screen")
        }

        let bounds = screen.visibleFrame.workflowFrame
        let plan = try LayoutPlanner.plan(layout: layout, screen: bounds)
        guard layout.type == .columns, layout.applications.count == 2 else {
            split.deactivate()
            try await execute(plan.operations, windows: resolved)
            return
        }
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
        let session = ActiveSplit(
            layoutID: identifier, screen: bounds, left: left, right: right,
            ratio: left.frame.width / usableWidth, gap: layout.gap ?? 0, minPaneWidth: 320
        )
        let originalLeft = try windows.frame(of: leftWindow.element)
        let originalRight = try windows.frame(of: rightWindow.element)
        try Task.checkCancellation()
        let prepared: SplitSessionController.TrackedSession?
        // Keep the current split until the replacement's frames and observers are ready.
        do {
            try windows.setFrame(left.frame.rect, for: leftWindow)
            try windows.setFrame(right.frame.rect, for: rightWindow)
            try split.verifyPlacement(session, left: leftWindow, right: rightWindow)
            prepared = split.closeGeneration == closeGeneration
                ? try split.prepare(session, left: leftWindow, right: rightWindow)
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
