import AppKit
import MacflowCore

protocol LayoutApplications {
    func running(_ identity: ApplicationIdentity) -> pid_t?
    func launch(_ identity: ApplicationIdentity, completion: @escaping (Result<pid_t, Error>) -> Void)
}

protocol LayoutWindows {
    func targetWindow(pid: pid_t) -> WindowRecord?
    func createWindow(pid: pid_t)
    func frame(of element: AXUIElement) throws -> CGRect
    func setFrame(_ frame: CGRect, for window: WindowRecord) throws
    func raise(_ window: WindowRecord) throws
    func focus(_ window: WindowRecord) throws
    func captureFocus() -> FocusSnapshot?
    func restoreFocus(_ snapshot: FocusSnapshot?)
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
        let pid: pid_t
        if let running = applicationService.running(identity) {
            pid = running
            if let window = windows.targetWindow(pid: pid) { return window }
        } else {
            pid = try await withCheckedThrowingContinuation { continuation in
                applicationService.launch(identity) { continuation.resume(with: $0) }
            }
            do {
                return try await pollForWindow(pid: pid, attempts: 10)
            } catch AutomationError.windowNotFound {
                // Some applications launch without creating a window.
            }
        }
        windows.createWindow(pid: pid)
        return try await pollForWindow(pid: pid, attempts: 40)
    }

    private func pollForWindow(pid: pid_t, attempts: Int) async throws -> WindowRecord {
        for attempt in 0...attempts {
            try Task.checkCancellation()
            if let window = windows.targetWindow(pid: pid) { return window }
            if attempt < attempts { try await Task.sleep(for: .milliseconds(100)) }
        }
        throw AutomationError.windowNotFound("PID \(pid)")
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
            split.clearSession()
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
        split.preserveSessionForReplacement()
        defer { split.discardPreservedSession() }
        var previousFocus: FocusSnapshot?
        do {
            let (placement, focus) = (plan.operations.prefix(columns.count), plan.operations.dropFirst(columns.count))
            try await execute(placement, windows: resolved)
            try split.verifyPlacement(session, left: leftWindow, right: rightWindow)
            previousFocus = windows.captureFocus()
            try await execute(focus, windows: resolved)
            // Closing the split while layout work was suspended cancels only the divider.
            if split.closeGeneration == closeGeneration {
                try split.activate(session, left: leftWindow, right: rightWindow)
            }
        } catch {
            try? windows.setFrame(originalLeft, for: leftWindow)
            try? windows.setFrame(originalRight, for: rightWindow)
            split.restorePreservedSession()
            if let previousFocus {
                windows.restoreFocus(previousFocus)
            }
            throw error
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
