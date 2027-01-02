import AppKit
import ApplicationServices
import CoreGraphics
import Foundation
import MacflowCore

enum AutomationError: LocalizedError {
    case applicationNotFound(String)
    case applicationNotRunning(String)
    case applicationIdentityMismatch(String)
    case accessibilityRequired
    case windowNotFound(String)
    case accessibility(AXError, String)
    case invalidFrame

    var errorDescription: String? {
        switch self {
        case let .applicationNotFound(bundleID): return "Application is not installed: \(bundleID)"
        case let .applicationNotRunning(bundleID): return "Application is not running: \(bundleID)"
        case let .applicationIdentityMismatch(bundleID): return "Could not verify the launched application instance: \(bundleID)"
        case .accessibilityRequired: return "Accessibility permission is required"
        case let .windowNotFound(identifier): return "Window not found: \(identifier)"
        case let .accessibility(error, operation): return "Accessibility operation \(operation) failed: \(error.rawValue)"
        case .invalidFrame: return "Frame must have positive width and height"
        }
    }
}

struct WindowRecord {
    let pid: pid_t
    let index: Int
    let element: AXUIElement
    let title: String
    let frame: CGRect
    let minimized: Bool
    let standard: Bool
    let onScreen: Bool
    let main: Bool

    var identifier: String { "\(pid):\(index)" }

    var json: [String: Any] {
        [
            "id": identifier,
            "pid": pid,
            "index": index,
            "title": title,
            "frame": frame.dictionary,
            "minimized": minimized,
            "standard": standard,
            "on_screen": onScreen,
            "main": main,
        ]
    }
}

struct FocusSnapshot {
    let application: NSRunningApplication
    let window: AXUIElement?
    let frame: CGRect?
}

final class WindowService {
    private let applications: ApplicationService

    init(applications: ApplicationService) {
        self.applications = applications
    }

    func windows(bundleID: String) throws -> [WindowRecord] {
        guard PermissionService.accessibility() else { throw AutomationError.accessibilityRequired }
        let pids = applications.running(.bundle(bundleID))
        guard !pids.isEmpty else {
            throw AutomationError.applicationNotRunning(bundleID)
        }
        return try Self.windows(pids: pids, lookup: windows(pid:))
    }

    static func windows(pids: [pid_t], lookup: (pid_t) throws -> [WindowRecord]) throws -> [WindowRecord] {
        var windows: [WindowRecord] = []
        var succeeded = false
        var firstError: Error?
        for pid in pids {
            do {
                windows.append(contentsOf: try lookup(pid))
                succeeded = true
            } catch {
                firstError = firstError ?? error
            }
        }
        if !succeeded, let firstError { throw firstError }
        return windows
    }

    func windows(pid: pid_t) throws -> [WindowRecord] {
        let application = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(application, 2)
        let elements: [AXUIElement] = try copy(application, kAXWindowsAttribute as CFString)
        let mainWindow: AXUIElement? = try? copy(application, kAXMainWindowAttribute as CFString)
        let visibleWindows = onScreenWindows()

        let geometry = elements.enumerated().compactMap { index, element
            -> (index: Int, element: AXUIElement, frame: CGRect, minimized: Bool)? in
            guard let frame = try? frame(of: element) else { return nil }
            let minimized: Bool = (try? copy(element, kAXMinimizedAttribute as CFString)) ?? false
            return (index, element, frame, minimized)
        }
        let nonMinimizedFrames = geometry.filter { !$0.minimized }.map(\.frame)
        return geometry.map { index, element, frame, minimized in
            let role: String = (try? copy(element, kAXRoleAttribute as CFString)) ?? ""
            let subrole: String = (try? copy(element, kAXSubroleAttribute as CFString)) ?? ""
            let title: String = (try? copy(element, kAXTitleAttribute as CFString)) ?? ""
            let number: NSNumber? = try? copy(element, "AXWindowNumber" as CFString)
            let onScreen = number.map { visibleWindows.ids.contains(CGWindowID($0.uint32Value)) }
                ?? (!minimized && Self.hasUnambiguousVisibleFrame(
                    frame, windowFrames: nonMinimizedFrames, visibleFrames: visibleWindows.framesByPID[pid, default: []]
                ))
            return WindowRecord(
                pid: pid,
                index: index,
                element: element,
                title: title,
                frame: frame,
                minimized: minimized,
                standard: role == (kAXWindowRole as String) && subrole == (kAXStandardWindowSubrole as String),
                onScreen: onScreen,
                main: mainWindow.map { CFEqual($0, element) } ?? false
            )
        }
    }

    func window(identifier: String) throws -> WindowRecord {
        let parts = identifier.split(separator: ":")
        guard parts.count == 2, let pid = pid_t(parts[0]), let index = Int(parts[1]) else {
            throw AutomationError.windowNotFound(identifier)
        }
        guard let window = try windows(pid: pid).first(where: { $0.index == index }) else {
            throw AutomationError.windowNotFound(identifier)
        }
        return window
    }

    func targetWindow(pid: pid_t) -> WindowRecord? {
        guard let windows = try? windows(pid: pid) else { return nil }
        let candidates = windows.filter { $0.standard && !$0.minimized && $0.onScreen }
        return candidates.first(where: \.main) ?? candidates.first
    }

    func window(matching window: WindowRecord) throws -> WindowRecord? {
        try windows(pid: window.pid).first { CFEqual($0.element, window.element) }
    }

    func isFullScreen(_ window: WindowRecord) -> Bool {
        (try? copy(window.element, "AXFullScreen" as CFString)) ?? false
    }

    func setFullScreen(_ enabled: Bool, for window: WindowRecord) throws {
        try set(window.element, "AXFullScreen" as CFString, enabled ? kCFBooleanTrue : kCFBooleanFalse)
    }

    func setFrame(_ frame: CGRect, for window: WindowRecord) throws {
        guard frame.width > 0, frame.height > 0 else { throw AutomationError.invalidFrame }
        var origin = frame.origin
        var size = frame.size
        guard let position = AXValueCreate(.cgPoint, &origin),
              let dimensions = AXValueCreate(.cgSize, &size)
        else { throw AutomationError.invalidFrame }
        let currentSize = try self.frame(of: window.element).size
        try Self.applyFrameChanges(
            from: currentSize, to: frame.size,
            setSize: { try set(window.element, kAXSizeAttribute as CFString, dimensions) },
            setPosition: { try set(window.element, kAXPositionAttribute as CFString, position) }
        )
    }

    static func applyFrameChanges(
        from current: CGSize, to target: CGSize,
        setSize: () throws -> Void, setPosition: () throws -> Void
    ) rethrows {
        if target.width < current.width || target.height < current.height {
            try setSize()
        }
        try setPosition()
        // The first size write can be clamped at the old origin.
        try setSize()
    }

    func raise(_ window: WindowRecord) throws {
        if window.minimized {
            try unminimize(window)
        }
        if let app = NSRunningApplication(processIdentifier: window.pid) {
            app.activate()
        }
        let application = AXUIElementCreateApplication(window.pid)
        try set(application, kAXFrontmostAttribute as CFString, kCFBooleanTrue)
        let result = AXUIElementPerformAction(window.element, kAXRaiseAction as CFString)
        if result != .success { throw AutomationError.accessibility(result, "raise") }
    }

    func focus(_ window: WindowRecord) throws {
        try raise(window)
        try set(window.element, kAXFocusedAttribute as CFString, kCFBooleanTrue)
    }

    func unminimize(_ window: WindowRecord) throws {
        try set(window.element, kAXMinimizedAttribute as CFString, kCFBooleanFalse)
    }

    func createWindow(pid: pid_t) {
        guard let app = NSRunningApplication(processIdentifier: pid) else { return }
        app.activate()
        let source = CGEventSource(stateID: .combinedSessionState)
        let down = CGEvent(keyboardEventSource: source, virtualKey: 45, keyDown: true)
        let up = CGEvent(keyboardEventSource: source, virtualKey: 45, keyDown: false)
        down?.flags = .maskCommand
        up?.flags = .maskCommand
        down?.postToPid(pid)
        up?.postToPid(pid)
    }

    func captureFocus() -> FocusSnapshot? {
        guard let application = NSWorkspace.shared.frontmostApplication else { return nil }
        let appElement = AXUIElementCreateApplication(application.processIdentifier)
        let window: AXUIElement? = try? copy(appElement, kAXFocusedWindowAttribute as CFString)
        return FocusSnapshot(
            application: application,
            window: window,
            frame: window.flatMap { try? frame(of: $0) }
        )
    }

    func restoreFocus(_ snapshot: FocusSnapshot?) {
        guard let snapshot else { return }
        snapshot.application.activate()
        let application = AXUIElementCreateApplication(snapshot.application.processIdentifier)
        try? set(application, kAXFrontmostAttribute as CFString, kCFBooleanTrue)
        if let window = snapshot.window {
            AXUIElementPerformAction(window, kAXRaiseAction as CFString)
            try? set(window, kAXFocusedAttribute as CFString, kCFBooleanTrue)
        }
    }

    func frame(of element: AXUIElement) throws -> CGRect {
        let position: AXValue = try copy(element, kAXPositionAttribute as CFString)
        let size: AXValue = try copy(element, kAXSizeAttribute as CFString)
        var point = CGPoint.zero
        var dimensions = CGSize.zero
        guard AXValueGetValue(position, .cgPoint, &point), AXValueGetValue(size, .cgSize, &dimensions) else {
            throw AutomationError.invalidFrame
        }
        return CGRect(origin: point, size: dimensions)
    }

    private func copy<T>(_ element: AXUIElement, _ attribute: CFString) throws -> T {
        var value: CFTypeRef?
        let result = AXUIElementCopyAttributeValue(element, attribute, &value)
        guard result == .success else { throw AutomationError.accessibility(result, attribute as String) }
        guard let typed = value as? T else { throw AutomationError.accessibility(.failure, attribute as String) }
        return typed
    }

    private func set(_ element: AXUIElement, _ attribute: CFString, _ value: CFTypeRef) throws {
        let result = AXUIElementSetAttributeValue(element, attribute, value)
        guard result == .success else { throw AutomationError.accessibility(result, attribute as String) }
    }

    static func hasUnambiguousVisibleFrame(_ frame: CGRect, windowFrames: [CGRect], visibleFrames: [CGRect]) -> Bool {
        // Without a window number, an identical frame in another Space cannot establish identity.
        windowFrames.filter { approximatelyEqual($0, frame) }.count == 1
            && visibleFrames.filter { approximatelyEqual($0, frame) }.count == 1
    }

    private static func approximatelyEqual(_ left: CGRect, _ right: CGRect) -> Bool {
        abs(left.minX - right.minX) < 2
            && abs(left.minY - right.minY) < 2
            && abs(left.width - right.width) < 2
            && abs(left.height - right.height) < 2
    }

    private func onScreenWindows() -> (ids: Set<CGWindowID>, framesByPID: [pid_t: [CGRect]]) {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        guard let windows = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
            return ([], [:])
        }
        let ids = Set(windows.compactMap {
            ($0[kCGWindowNumber as String] as? NSNumber).map { CGWindowID($0.uint32Value) }
        })
        var framesByPID: [pid_t: [CGRect]] = [:]
        for window in windows {
            guard let ownerPID = window[kCGWindowOwnerPID as String] as? NSNumber,
                  let bounds = window[kCGWindowBounds as String] as? [String: Any],
                  let x = bounds["X"] as? Double,
                  let y = bounds["Y"] as? Double,
                  let width = bounds["Width"] as? Double,
                  let height = bounds["Height"] as? Double
            else { continue }
            framesByPID[pid_t(ownerPID.int32Value), default: []].append(
                CGRect(x: x, y: y, width: width, height: height)
            )
        }
        return (ids, framesByPID)
    }
}
