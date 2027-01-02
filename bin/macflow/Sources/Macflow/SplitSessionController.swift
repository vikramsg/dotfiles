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
    func isFullScreen(_ window: WindowRecord) -> Bool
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
    struct TrackedSession {
        fileprivate let id: UUID
        fileprivate var split: ActiveSplit
        fileprivate let left: WindowRecord
        fileprivate let right: WindowRecord
        fileprivate let focus: String
        fileprivate let restoration: SplitRestoration
        fileprivate let observation: AnyObject

        fileprivate var focusWindow: WindowRecord {
            focus == split.left.alias ? left : right
        }
    }

    private enum Suspension {
        case background
        case fullScreenDetour
    }

    private enum Session {
        case inactive
        case active(TrackedSession)
        case dragging(TrackedSession, startPointerX: Double, startRatio: Double)
        case suspended(TrackedSession, Suspension)

        var tracked: TrackedSession? {
            switch self {
            case .inactive: nil
            case let .active(tracked), let .dragging(tracked, _, _), let .suspended(tracked, _): tracked
            }
        }
    }

    enum Deactivation {
        case close
        case sessionOnly
    }

    var state: SplitState {
        switch session {
        case .inactive: .inactive
        case let .active(tracked): .active(tracked.split)
        case let .dragging(tracked, startPointerX, startRatio):
            .dragging(DraggingSplit(split: tracked.split, startPointerX: startPointerX, startRatio: startRatio))
        case let .suspended(tracked, _): .suspended(tracked.split)
        }
    }

    private(set) var closeGeneration = 0
    private let panel: any SplitDivider
    private let windows: any SplitWindows
    private let ratios: SplitRatioStore
    private let frontmostPID: () -> pid_t?
    private let observe: ([WindowRecord], @escaping @MainActor (SplitEvent) -> Void) throws -> AnyObject
    private var session: Session = .inactive {
        didSet {
            switch session {
            case let .active(tracked), let .dragging(tracked, _, _): showDivider(for: tracked.split)
            case .inactive, .suspended: panel.hide()
            }
        }
    }

    init(
        windows: any SplitWindows,
        panel: any SplitDivider,
        ratios: SplitRatioStore,
        frontmostPID: @escaping () -> pid_t? = { NSWorkspace.shared.frontmostApplication?.processIdentifier },
        observe: @escaping ([WindowRecord], @escaping @MainActor (SplitEvent) -> Void) throws -> AnyObject
    ) {
        self.panel = panel
        self.windows = windows
        self.ratios = ratios
        self.frontmostPID = frontmostPID
        self.observe = observe
        panel.onDragStart = { [weak self] in self?.beginDrag(at: $0) }
        panel.onDragMove = { [weak self] in self?.updateDrag(at: $0) }
        panel.onDragEnd = { [weak self] in self?.endDrag(at: $0) }
    }

    convenience init(windows: WindowService, theme: MacflowTheme, ratios: SplitRatioStore) {
        self.init(windows: windows, panel: SplitDividerPanel(theme: theme), ratios: ratios, observe: SplitObservation.init)
    }

    deinit {
        // The observation releases its registrations with the session; AppKit cleanup runs on the main actor.
        Task { @MainActor [panel] in panel.hide() }
    }

    func prepare(
        _ split: ActiveSplit, left: WindowRecord, right: WindowRecord, focus: String, restoration: SplitRestoration
    ) throws -> TrackedSession {
        let id = UUID()
        let observation = try observe([left, right]) { [weak self] event in
            guard let self, let tracked = session.tracked, tracked.id == id else { return }
            handle(event, in: tracked)
        }
        return TrackedSession(
            id: id, split: split, left: left, right: right, focus: focus, restoration: restoration, observation: observation
        )
    }

    func activeToggleTarget(layoutID: String, focus: String) -> (window: WindowRecord, restoration: SplitRestoration)? {
        guard case let .active(tracked) = session, tracked.split.layoutID == layoutID,
              tracked.focus == focus else { return nil }
        return (tracked.focusWindow, tracked.restoration)
    }

    func suspendedRestoration(for layoutID: String, focusWindow: WindowRecord) -> SplitRestoration? {
        guard case let .suspended(tracked, _) = session, tracked.split.layoutID == layoutID,
              CFEqual(tracked.focusWindow.element, focusWindow.element) else { return nil }
        return tracked.restoration
    }

    func restoringSavedRatio(in split: ActiveSplit) -> ActiveSplit {
        guard let ratio = ratios.ratio(for: split.layoutID) else { return split }
        return split.resized(to: clamped(ratio, for: split))
    }

    func activate(_ tracked: TrackedSession) {
        // A window can close or move while the layout waits between raise and focus.
        guard let left = try? windows.window(matching: tracked.left), !left.minimized,
              let right = try? windows.window(matching: tracked.right), !right.minimized else { return }
        if hasFullScreenWindow(tracked) {
            session = .suspended(tracked, .fullScreenDetour)
            return
        }
        guard left.frame.matchesSplitFrame(tracked.split.left.frame),
              right.frame.matchesSplitFrame(tracked.split.right.frame) else { return }
        session = left.onScreen && right.onScreen ? .active(tracked) : .suspended(tracked, .background)
    }

    func deactivate(_ reason: Deactivation = .close) {
        if reason == .close { closeGeneration += 1 }
        session = .inactive
    }

    func verifyPlacement(_ split: ActiveSplit, left: WindowRecord, right: WindowRecord) throws {
        guard try framesMatch(split, left: left, right: right) else { throw SplitSessionError.geometryRejected }
    }

    func resize(ratio: Double) throws -> ActiveSplit {
        guard (0...1).contains(ratio) else { throw SplitSessionError.invalidRatio }
        let updated: TrackedSession
        switch session {
        case .inactive:
            throw SplitSessionError.inactive
        case .dragging:
            throw SplitSessionError.dragging
        case let .active(tracked):
            updated = try apply(ratio: clamped(ratio, for: tracked.split), to: tracked)
            session = .active(updated)
        case .suspended(_, .fullScreenDetour):
            throw SplitSessionError.geometryRejected
        case let .suspended(tracked, .background):
            guard !hasFullScreenWindow(tracked) else { throw SplitSessionError.geometryRejected }
            updated = try apply(ratio: clamped(ratio, for: tracked.split), to: tracked)
            session = .suspended(updated, .background)
        }
        saveRatio(updated.split)
        return updated.split
    }

    private func clamped(_ ratio: Double, for split: ActiveSplit) -> Double {
        SplitGeometry.clampedRatio(for: split, pointerX: 0, startPointerX: 0, startRatio: ratio)
    }

    private func beginDrag(at x: Double) {
        guard case let .active(tracked) = session else { return }
        session = .dragging(tracked, startPointerX: x, startRatio: tracked.split.ratio)
    }

    private func updateDrag(at x: Double) {
        guard case let .dragging(tracked, startPointerX, startRatio) = session else { return }
        guard x != startPointerX || tracked.split.ratio != startRatio else { return }
        let ratio = SplitGeometry.clampedRatio(
            for: tracked.split, pointerX: x, startPointerX: startPointerX, startRatio: startRatio
        )
        guard ratio != tracked.split.ratio else { return }
        do {
            let updated = try apply(ratio: ratio, to: tracked)
            session = .dragging(updated, startPointerX: startPointerX, startRatio: startRatio)
        } catch {
            // A window can enforce a wider minimum than the split. A later pointer move can still fit.
            if case .inactive = session { NSLog("Macflow split drag: \(error.localizedDescription)") }
        }
    }

    private func endDrag(at x: Double) {
        updateDrag(at: x)
        guard case let .dragging(tracked, _, startRatio) = session else { return }
        session = .active(tracked)
        guard tracked.split.ratio != startRatio else { return }
        saveRatio(tracked.split)
    }

    private func saveRatio(_ split: ActiveSplit) {
        do {
            try ratios.save(split.ratio, for: split.layoutID)
        } catch {
            NSLog("Macflow save split ratio: \(error.localizedDescription)")
        }
    }

    private func apply(ratio: Double, to tracked: TrackedSession) throws -> TrackedSession {
        let (split, left, right) = (tracked.split, tracked.left, tracked.right)
        if ratio == split.ratio { return tracked }

        var updated = tracked
        updated.split = split.resized(to: ratio)
        do {
            try windows.setFrame(updated.split.left.frame.rect, for: left)
            try windows.setFrame(updated.split.right.frame.rect, for: right)
            try verifyPlacement(updated.split, left: left, right: right)
        } catch {
            // AX frame writes aren't atomic. Restore both windows before keeping the old split.
            try? windows.setFrame(split.left.frame.rect, for: left)
            try? windows.setFrame(split.right.frame.rect, for: right)
            if (try? framesMatch(split, left: left, right: right)) != true { deactivate(.sessionOnly) }
            throw error
        }
        return updated
    }

    private func handle(_ event: SplitEvent, in tracked: TrackedSession) {
        let pids = [tracked.left.pid, tracked.right.pid]
        switch event {
        case let .applicationActivated(pid) where !pids.contains(pid):
            suspendInBackground(tracked)
        case .applicationActivated:
            guard case .suspended = session else { return }
            updateVisibility(for: tracked)
        case let .applicationHidden(pid):
            if pids.contains(pid) { suspendInBackground(tracked) }
        case let .applicationTerminated(pid):
            if pids.contains(pid) { deactivate(.sessionOnly) }
        case .spaceChanged:
            updateVisibility(for: tracked)
        case .displaysChanged, .windowClosed, .windowMinimized:
            deactivate(.sessionOnly)
        case .windowGeometryChanged:
            updateGeometry(for: tracked)
        }
    }

    private func updateGeometry(for tracked: TrackedSession) {
        if hasFullScreenWindow(tracked) {
            session = .suspended(tracked, .fullScreenDetour)
            return
        }
        // Notifications from our own AX writes arrive after the new split is recorded.
        if (try? framesMatch(tracked.split, left: tracked.left, right: tracked.right)) == false {
            if case .suspended(_, .fullScreenDetour) = session { return }
            return deactivate(.sessionOnly)
        }
        guard case .suspended = session, isFrontmostAndVisible(tracked) else { return }
        session = .active(tracked)
    }

    private func updateVisibility(for tracked: TrackedSession) {
        if hasFullScreenWindow(tracked) {
            session = .suspended(tracked, .fullScreenDetour)
        } else if isFrontmostAndVisible(tracked) {
            session = .active(tracked)
        } else {
            suspendInBackground(tracked)
        }
    }

    private func suspendInBackground(_ tracked: TrackedSession) {
        if case .suspended(_, .fullScreenDetour) = session { return }
        session = .suspended(tracked, .background)
    }

    private func isFrontmostAndVisible(_ tracked: TrackedSession) -> Bool {
        let pid = frontmostPID()
        return (pid == tracked.left.pid || pid == tracked.right.pid)
            && bothVisible(tracked.split, left: tracked.left, right: tracked.right)
    }

    private func hasFullScreenWindow(_ tracked: TrackedSession) -> Bool {
        windows.isFullScreen(tracked.left) || windows.isFullScreen(tracked.right)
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
