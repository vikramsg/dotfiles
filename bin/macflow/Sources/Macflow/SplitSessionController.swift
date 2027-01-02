import AppKit
import ApplicationServices
import MacflowCore
import MacflowUI

@MainActor
protocol SplitDivider: AnyObject {
    var onDragStart: ((Double) -> Void)? { get set }
    var onDragMove: ((Double) -> Void)? { get set }
    var onDragEnd: ((Double) -> Void)? { get set }
    func show(at frame: NSRect)
    func hide()
}

extension SplitDividerPanel: SplitDivider {}

protocol SplitWindows {
    func window(matching window: WindowRecord) throws -> WindowRecord?
    func frame(of element: AXUIElement) throws -> CGRect
    func setFrame(_ frame: CGRect, for window: WindowRecord) throws
}

extension WindowService: SplitWindows {}

enum SplitSessionError: LocalizedError {
    case inactive
    case dragging
    case invalidRatio
    case geometryRejected

    var errorDescription: String? {
        switch self {
        case .inactive: "No split session"
        case .dragging: "The split divider is being dragged"
        case .invalidRatio: "Ratio must be between 0 and 1"
        case .geometryRejected: "A split window could not be placed at the requested frame"
        }
    }
}

enum SplitEvent {
    case applicationActivated(pid_t)
    case applicationHidden(pid_t)
    case applicationTerminated(pid_t)
    case spaceChanged
    case displaysChanged
    case windowClosed
    case windowMinimized
    case windowGeometryChanged
}

@MainActor
final class SplitSessionController {
    private struct ObservedWindows {
        let id: UUID
        let left: WindowRecord
        let right: WindowRecord
        let observation: AnyObject
    }

    private struct PreservedSession {
        let state: SplitState
        let windows: ObservedWindows
    }

    private(set) var state: SplitState = .inactive
    private(set) var closeGeneration = 0
    private let panel: any SplitDivider
    private let windows: any SplitWindows
    private let frontmostPID: () -> pid_t?
    private let observe: ([WindowRecord], @escaping @MainActor (SplitEvent) -> Void) throws -> AnyObject
    private var observedWindows: ObservedWindows?
    private var preservedSession: PreservedSession?

    init(
        windows: any SplitWindows,
        panel: any SplitDivider,
        frontmostPID: @escaping () -> pid_t? = { NSWorkspace.shared.frontmostApplication?.processIdentifier },
        observe: @escaping ([WindowRecord], @escaping @MainActor (SplitEvent) -> Void) throws -> AnyObject
    ) {
        self.panel = panel
        self.windows = windows
        self.frontmostPID = frontmostPID
        self.observe = observe
        panel.onDragStart = { [weak self] in self?.beginDrag(at: $0) }
        panel.onDragMove = { [weak self] in self?.updateDrag(at: $0) }
        panel.onDragEnd = { [weak self] in self?.endDrag(at: $0) }
    }

    convenience init(windows: WindowService, theme: MacflowTheme) {
        self.init(windows: windows, panel: SplitDividerPanel(theme: theme), observe: SplitObservation.init)
    }

    deinit {
        // The observation releases its registrations with the session; AppKit cleanup runs on the main actor.
        Task { @MainActor [panel] in panel.hide() }
    }

    func activate(_ split: ActiveSplit, left: WindowRecord, right: WindowRecord) throws {
        try verifyPlacement(split, left: left, right: right)
        let id = UUID()
        let observation = try observe([left, right]) { [weak self] event in
            guard let self, observedWindows?.id == id else { return }
            handle(event)
        }
        observedWindows = ObservedWindows(id: id, left: left, right: right, observation: observation)
        if bothVisible(split, left: left, right: right) {
            state = .active(split)
            showDivider(for: split)
        } else {
            state = .suspended(split)
            panel.hide()
        }
    }

    func deactivate() {
        closeGeneration += 1
        discardPreservedSession()
        clearSession()
    }

    func clearSession() {
        state = .inactive
        panel.hide()
        observedWindows = nil
    }

    func preserveSessionForReplacement() {
        preservedSession = observedWindows.map { PreservedSession(state: state.endingDrag(), windows: $0) }
        clearSession()
    }

    func discardPreservedSession() {
        preservedSession = nil
    }

    func restorePreservedSession() {
        guard let previous = preservedSession, let split = previous.state.split,
              let left = placedWindow(previous.windows.left, at: split.left.frame),
              let right = placedWindow(previous.windows.right, at: split.right.frame) else { return }

        observedWindows = previous.windows
        if case .active = previous.state, left.onScreen, right.onScreen,
           let pid = frontmostPID(), pid == left.pid || pid == right.pid {
            state = .active(split)
            showDivider(for: split)
        } else {
            state = .suspended(split)
        }
    }

    func verifyPlacement(_ split: ActiveSplit, left: WindowRecord, right: WindowRecord) throws {
        guard try framesMatch(split, left: left, right: right) else { throw SplitSessionError.geometryRejected }
    }

    func resize(ratio: Double) throws -> ActiveSplit {
        guard (0...1).contains(ratio) else { throw SplitSessionError.invalidRatio }
        switch state {
        case .inactive:
            throw SplitSessionError.inactive
        case .dragging:
            throw SplitSessionError.dragging
        case let .active(split):
            let updated = try apply(ratio: clamped(ratio, for: split), to: split)
            state = .active(updated)
            showDivider(for: updated)
            return updated
        case let .suspended(split):
            let updated = try apply(ratio: clamped(ratio, for: split), to: split)
            state = .suspended(updated)
            return updated
        }
    }

    private func clamped(_ ratio: Double, for split: ActiveSplit) -> Double {
        SplitGeometry.clampedRatio(for: split, pointerX: 0, startPointerX: 0, startRatio: ratio)
    }

    private func beginDrag(at x: Double) {
        state = state.beginningDrag(at: x)
    }

    private func updateDrag(at x: Double) {
        guard case var .dragging(drag) = state else { return }
        guard x != drag.startPointerX || drag.split.ratio != drag.startRatio else { return }
        let ratio = SplitGeometry.clampedRatio(
            for: drag.split, pointerX: x, startPointerX: drag.startPointerX, startRatio: drag.startRatio
        )
        guard ratio != drag.split.ratio else { return }
        do {
            drag.split = try apply(ratio: ratio, to: drag.split)
            state = .dragging(drag)
            showDivider(for: drag.split)
        } catch {
            // A window can enforce a wider minimum than the split. A later pointer move can still fit.
            if case .dragging = state { return }
            NSLog("Macflow split drag: \(error.localizedDescription)")
        }
    }

    private func endDrag(at x: Double) {
        updateDrag(at: x)
        state = state.endingDrag()
    }

    private func apply(ratio: Double, to split: ActiveSplit) throws -> ActiveSplit {
        guard let participants = observedWindows else { throw SplitSessionError.inactive }
        let (left, right) = (participants.left, participants.right)
        if ratio == split.ratio { return split }

        let frames = SplitGeometry.frames(for: split, ratio: ratio)
        var updated = split
        updated.ratio = ratio
        updated.left.frame = frames.left
        updated.right.frame = frames.right
        do {
            try windows.setFrame(frames.left.rect, for: left)
            try windows.setFrame(frames.right.rect, for: right)
            guard try framesMatch(updated, left: left, right: right) else { throw SplitSessionError.geometryRejected }
            return updated
        } catch {
            // AX frame writes aren't atomic. Restore both windows before keeping the old split.
            try? windows.setFrame(split.left.frame.rect, for: left)
            try? windows.setFrame(split.right.frame.rect, for: right)
            if (try? framesMatch(split, left: left, right: right)) != true { clearSession() }
            throw error
        }
    }

    private func handle(_ event: SplitEvent) {
        guard let split = state.split, let participants = observedWindows else { return }
        let (left, right) = (participants.left, participants.right)
        let pids = [split.left.pid, split.right.pid]
        switch event {
        case let .applicationActivated(pid):
            if pids.contains(pid) {
                guard case .suspended = state else { return }
                guard bothVisible(split, left: left, right: right) else { return clearSession() }
                state = .active(split)
                showDivider(for: split)
            } else {
                suspend()
            }
        case let .applicationHidden(pid):
            if pids.contains(pid) { suspend() }
        case let .applicationTerminated(pid):
            if pids.contains(pid) { clearSession() }
        case .spaceChanged:
            if let pid = frontmostPID(), pids.contains(pid), bothVisible(split, left: left, right: right) {
                state = .active(split)
                showDivider(for: split)
            } else {
                suspend()
            }
        case .displaysChanged, .windowClosed, .windowMinimized:
            clearSession()
        case .windowGeometryChanged:
            // Notifications from our own AX writes arrive after the new split is recorded.
            if (try? framesMatch(split, left: left, right: right)) != true { clearSession() }
        }
    }

    private func suspend() {
        state = state.suspending()
        panel.hide()
    }

    private func showDivider(for split: ActiveSplit) {
        let frame = SplitGeometry.dividerFrame(for: split, hitWidth: 10)
        panel.show(at: ScreenService.flipVerticalOrigin(frame.rect))
    }

    private func framesMatch(_ split: ActiveSplit, left: WindowRecord, right: WindowRecord) throws -> Bool {
        try windows.frame(of: left.element).matchesSplitFrame(split.left.frame)
            && windows.frame(of: right.element).matchesSplitFrame(split.right.frame)
    }

    private func bothVisible(_ split: ActiveSplit, left: WindowRecord, right: WindowRecord) -> Bool {
        placedWindow(left, at: split.left.frame)?.onScreen == true
            && placedWindow(right, at: split.right.frame)?.onScreen == true
    }

    private func placedWindow(_ window: WindowRecord, at frame: Frame) -> WindowRecord? {
        guard let current = try? windows.window(matching: window),
              !current.minimized, current.frame.matchesSplitFrame(frame) else { return nil }
        return current
    }
}

private extension CGRect {
    func matchesSplitFrame(_ frame: Frame) -> Bool {
        // Window servers and apps can round AX geometry to whole points.
        abs(minX - frame.x) <= 1 && abs(minY - frame.y) <= 1
            && abs(width - frame.width) <= 1 && abs(height - frame.height) <= 1
    }
}

// Registrations are installed on the main actor and released once ownership ends.
private final class SplitObservation: @unchecked Sendable {
    private let handle: @MainActor (SplitEvent) -> Void
    private var observers: [AXObserver] = []
    private var notifications: [(NotificationCenter, NSObjectProtocol)] = []

    @MainActor
    init(windows: [WindowRecord], handle: @escaping @MainActor (SplitEvent) -> Void) throws {
        self.handle = handle
        for (pid, participants) in Dictionary(grouping: windows, by: \.pid) {
            var observer: AXObserver?
            let result = AXObserverCreate(pid, { _, _, name, context in
                guard let context else { return }
                let observation = Unmanaged<SplitObservation>.fromOpaque(context).takeUnretainedValue()
                MainActor.assumeIsolated {
                    switch name as String {
                    case kAXUIElementDestroyedNotification:
                        observation.handle(.windowClosed)
                    case kAXWindowMiniaturizedNotification:
                        observation.handle(.windowMinimized)
                    case kAXWindowMovedNotification, kAXWindowResizedNotification:
                        observation.handle(.windowGeometryChanged)
                    default: break
                    }
                }
            }, &observer)
            guard let observer else { throw AutomationError.accessibility(result, "observe split windows") }
            for participant in participants {
                for name in [
                    kAXUIElementDestroyedNotification, kAXWindowMiniaturizedNotification,
                    kAXWindowMovedNotification, kAXWindowResizedNotification,
                ] {
                    let result = AXObserverAddNotification(
                        observer, participant.element, name as CFString, Unmanaged.passUnretained(self).toOpaque()
                    )
                    guard result == .success else { throw AutomationError.accessibility(result, name) }
                }
            }
            observers.append(observer)
            CFRunLoopAddSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .commonModes)
        }

        let workspace = NSWorkspace.shared.notificationCenter
        register(NSWorkspace.didActivateApplicationNotification, in: workspace) { .applicationActivated($0) }
        register(NSWorkspace.didHideApplicationNotification, in: workspace) { .applicationHidden($0) }
        register(NSWorkspace.didTerminateApplicationNotification, in: workspace) { .applicationTerminated($0) }
        notifications.append((workspace, workspace.addObserver(
            forName: NSWorkspace.activeSpaceDidChangeNotification, object: nil, queue: .main
        ) { [weak self] _ in MainActor.assumeIsolated { self?.handle(.spaceChanged) } }))
        let app = NotificationCenter.default
        notifications.append((app, app.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak self] _ in MainActor.assumeIsolated { self?.handle(.displaysChanged) } }))
    }

    @MainActor private func register(
        _ name: Notification.Name, in center: NotificationCenter, event: @escaping (pid_t) -> SplitEvent
    ) {
        let token = center.addObserver(forName: name, object: nil, queue: .main) { [weak self] notice in
            guard let app = notice.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication else { return }
            MainActor.assumeIsolated { self?.handle(event(app.processIdentifier)) }
        }
        notifications.append((center, token))
    }

    deinit {
        for (center, token) in notifications { center.removeObserver(token) }
        for observer in observers {
            CFRunLoopRemoveSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .commonModes)
        }
    }
}
