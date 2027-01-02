import AppKit
import MacflowCore
import Testing
@testable import Macflow

@Suite(.serialized) @MainActor
struct LayoutBehaviorTests {
    @Test func windowsWithIdenticalFramesInDifferentSpacesAreNotVerifiedByFrame() {
        let frame = CGRect(x: 20, y: 40, width: 500, height: 600)
        #expect(WindowService.hasUnambiguousVisibleFrame(frame, windowFrames: [frame], visibleFrames: [frame]))
        #expect(!WindowService.hasUnambiguousVisibleFrame(frame, windowFrames: [frame, frame], visibleFrames: [frame]))
        #expect(!WindowService.hasUnambiguousVisibleFrame(frame, windowFrames: [frame], visibleFrames: []))
    }

    @Test func columnsArrangeParticipantsWithoutTouchingOtherWindows() async throws {
        let desktop = Desktop()
        let untouched = desktop.frames[3]
        let splitController = desktop.makeSplit()
        let controller = try desktop.layoutController(split: splitController)

        try await controller.apply(layout: "work/split")

        #expect(desktop.frames[1] == CGRect(x: 0, y: 25, width: 496, height: 775))
        #expect(desktop.frames[2] == CGRect(x: 504, y: 25, width: 496, height: 775))
        #expect(desktop.focusedWindow == 1)
        #expect(desktop.frames[3] == untouched)
        let split = try #require(splitController.state.split)
        #expect(split.layoutID == "work/split")
        #expect(split.left.pid == 10)
        #expect(split.right.pid == 20)
        let divider = try #require(desktop.divider.frame)
        #expect(divider.midX == 500)
        #expect(divider.minY == (NSScreen.screens.first?.frame.maxY ?? 0) - 800)
    }

    @Test(arguments: ["first", "browse"])
    func applyingAnActiveSplitMaximizesOnlyItsFocusWindow(focus: String) async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split, ratios: [3, 2], focus: focus)
        try await layout.apply(layout: "work/split")
        let focusWindow: Int32 = focus == "first" ? 1 : 2
        let backgroundWindow: Int32 = focus == "first" ? 2 : 1
        let backgroundFrame = desktop.frames[backgroundWindow]

        try await layout.apply(layout: "work/split")

        #expect(split.state == .inactive)
        #expect(desktop.divider.frame == nil)
        #expect(desktop.observation == nil)
        #expect(desktop.focusedWindow == focusWindow)
        #expect(desktop.frames[focusWindow] == desktop.screen.visibleFrame)
        #expect(desktop.frames[backgroundWindow] == backgroundFrame)
        #expect(desktop.windowCreations.isEmpty)
        #expect(desktop.fullScreenRequests.isEmpty)
        #expect(desktop.ratioStore.ratio(for: "work/split") == nil)
    }

    @Test func aFailedToggleKeepsTheSplitAndItsOriginalFrames() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        let active = split.state
        let frames = desktop.frames
        let divider = try #require(desktop.divider.frame)
        let observation = try #require(desktop.observation)
        desktop.refuseFocus = 1

        await #expect(throws: DesktopFailure.refused) { try await layout.apply(layout: "work/split") }
        observation.handle(.windowGeometryChanged)

        #expect(split.state == active)
        #expect(desktop.frames == frames)
        #expect(desktop.divider.frame == divider)
        #expect(desktop.observation === observation)
    }

    @Test func fullScreenFocusReturnsToTheDesktopBeforeChromeIsResolvedAndRestoresOnToggleOff() async throws {
        let desktop = Desktop()
        desktop.fullScreenWindows.insert(1)
        desktop.frames[1] = desktop.screen.frame
        desktop.currentSpaceWindows = [10: 1]
        desktop.onFullScreenExit = { _ in }
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)

        let applying = Task { try await layout.apply(layout: "work/split") }
        defer { applying.cancel() }
        try await eventually { desktop.fullScreenRequests.count == 1 }
        #expect(desktop.fullScreenRequests.first?.enabled == false)
        #expect(desktop.frameWrites == 0)
        #expect(desktop.windowCreations.isEmpty)

        desktop.fullScreenWindows.remove(1)
        desktop.currentSpaceWindows = [10: 4] // A different window appears before the original returns.
        desktop.frames[4] = CGRect(x: 40, y: 50, width: 400, height: 300)
        let lookups = desktop.matchingWindowLookups
        try await eventually { desktop.matchingWindowLookups > lookups }
        #expect(desktop.frameWrites == 0)
        #expect(desktop.windowCreations.isEmpty)

        desktop.currentSpaceWindows = [10: 1, 20: 2, 30: 3]
        try await applying.value

        #expect(desktop.focusedWindow == 1)
        #expect(desktop.frames[1] == CGRect(x: 0, y: 25, width: 496, height: 775))
        #expect(desktop.divider.frame != nil)
        #expect(desktop.windowCreations.isEmpty)
        let chromeFrame = desktop.frames[2]
        let frameWrites = desktop.frameWrites

        try await layout.apply(layout: "work/split")

        #expect(split.state == .inactive)
        #expect(desktop.divider.frame == nil)
        #expect(desktop.fullScreenRequests.map(\.window) == [1, 1])
        #expect(desktop.fullScreenRequests.map(\.enabled) == [false, true])
        #expect(desktop.fullScreenWindows == [1])
        #expect(desktop.frameWrites == frameWrites)
        #expect(desktop.frames[2] == chromeFrame)
    }

    @Test func reapplyingASuspendedSplitKeepsItsOriginalNativeFullScreenRestoration() async throws {
        let desktop = Desktop()
        desktop.fullScreenWindows.insert(1)
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        desktop.observation?.handle(.applicationActivated(30))
        try await layout.apply(layout: "work/split")

        #expect(desktop.divider.frame != nil)
        try await layout.apply(layout: "work/split")
        #expect(split.state == .inactive)
        #expect(desktop.fullScreenWindows == [1])
    }

    @Test func reapplyingOnAnotherDesktopDoesNotInheritTheOriginalWindowsFullScreenRestoration() async throws {
        let desktop = Desktop()
        desktop.fullScreenWindows.insert(1)
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        let original = try #require(split.state.split)
        desktop.createWindow(pid: 10)
        let newWindow = try #require(desktop.currentSpaceWindows[10])
        desktop.observation?.handle(.spaceChanged)
        #expect(split.state == .suspended(original))
        let originalFrame = desktop.frames[1]

        try await layout.apply(layout: "work/split")
        #expect(desktop.focusedWindow == newWindow)
        #expect(desktop.divider.frame != nil)
        try await layout.apply(layout: "work/split")

        #expect(split.state == .inactive)
        #expect(desktop.frames[newWindow] == desktop.screen.visibleFrame)
        #expect(desktop.frames[1] == originalFrame)
        #expect(desktop.fullScreenRequests.map(\.enabled) == [false])
    }

    @Test func reapplyingDuringAFullScreenDetourKeepsTheOriginalMaximizeRestoration() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        desktop.fullScreenWindows.insert(1)
        desktop.frames[1] = desktop.screen.frame
        desktop.observation?.handle(.windowGeometryChanged)
        try await layout.apply(layout: "work/split")

        #expect(desktop.divider.frame != nil)
        try await layout.apply(layout: "work/split")
        #expect(split.state == .inactive)
        #expect(desktop.fullScreenWindows.isEmpty)
        #expect(desktop.frames[1] == desktop.screen.visibleFrame)
    }

    @Test func aSavedRatioIsClampedOnTheCurrentScreen() async throws {
        let desktop = Desktop()
        try desktop.ratioStore.save(0.99, for: "work/split")
        let split = desktop.makeSplit()
        try await desktop.layoutController(split: split).apply(layout: "work/split")

        let active = try #require(split.state.split)
        #expect(abs(active.right.frame.width - active.minPaneWidth) < 0.001)
        #expect(abs((desktop.frames[2]?.width ?? 0) - active.minPaneWidth) < 0.001)
    }

    @Test func maximizeLeavesOtherApplicationsAlone() async throws {
        let desktop = Desktop()
        let otherFrames = [desktop.frames[2], desktop.frames[3]]
        try await desktop.layoutController().apply(layout: "full")
        #expect(desktop.frames[1] == desktop.screen.visibleFrame)
        #expect(desktop.focusedWindow == 1)
        #expect([desktop.frames[2], desktop.frames[3]] == otherFrames)
    }

    @Test func maximizeClosesTheDivider() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        try await layout.apply(layout: "full")
        #expect(split.state == .inactive)
        #expect(desktop.divider.frame == nil)
        #expect(desktop.observation == nil)
    }

    @Test func aReplacementThatCannotResolveItsAppKeepsTheWorkingSplit() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        let original = split.state
        let frames = desktop.frames
        let divider = try #require(desktop.divider.frame)
        let observation = try #require(desktop.observation)

        await #expect(throws: AutomationError.self) { try await layout.apply(layout: "unavailable") }

        #expect(split.state == original)
        #expect(desktop.divider.frame == divider)
        #expect(desktop.frames == frames)
        #expect(desktop.observation === observation)
    }

    @Test(arguments: [DesktopFailure.refused, .observerUnavailable])
    func failedReplacementRestoresThePreviousDividerAndItsObservers(failure: DesktopFailure) async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        let original = try #require(split.state.split)
        let frames = desktop.frames
        let divider = try #require(desktop.divider.frame)
        let observation = try #require(desktop.observation)
        if failure == .refused { desktop.refuseWindow = 2 } else { desktop.observationError = failure }

        await #expect(throws: failure) { try await layout.apply(layout: "alternate") }

        #expect(split.state == .active(original))
        #expect(desktop.frames == frames)
        #expect(desktop.divider.frame == divider)
        #expect(desktop.observation === observation)
        observation.handle(.applicationActivated(30))
        #expect(split.state == .suspended(original))
        #expect(desktop.divider.frame == nil)
    }

    @Test func explicitCloseWinsWhileReplacingAWorkingSplit() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        let original = desktop.frames[2]
        weak var previousObservation = desktop.observation

        let replacement = Task { try await layout.apply(layout: "alternate") }
        try await eventually { desktop.frames[2] != original && split.state == .inactive }
        #expect(previousObservation == nil)
        split.deactivate()
        try await replacement.value

        #expect(split.state == .inactive)
        #expect(desktop.divider.frame == nil)
        #expect(desktop.observation == nil)
    }

    @Test func missingCurrentSpaceWindowIsCreatedWithoutMovingAnotherSpacesWindow() async throws {
        let desktop = Desktop()
        desktop.currentSpaceWindows.removeValue(forKey: 10)
        let otherSpaceFrame = desktop.frames[1]

        try await desktop.layoutController().apply(layout: "full")

        let created = try #require(desktop.currentSpaceWindows[10])
        #expect(created != 1)
        #expect(desktop.frames[created] == desktop.screen.visibleFrame)
        #expect(desktop.frames[1] == otherSpaceFrame)
        #expect(desktop.focusedWindow == created)
    }

    @Test func anotherRunningInstanceProvidesTheCurrentSpaceWindow() async throws {
        let desktop = Desktop()
        desktop.identities.append((.bundle("example.first"), 11))
        desktop.runningPIDs.insert(11)
        desktop.currentSpaceWindows.removeValue(forKey: 10)
        desktop.currentSpaceWindows[11] = 4
        desktop.frames[4] = desktop.frames[1]
        let otherSpaceFrame = desktop.frames[1]

        try await desktop.layoutController().apply(layout: "full")

        #expect(desktop.frames[4] == desktop.screen.visibleFrame)
        #expect(desktop.focusedWindow == 4)
        #expect(desktop.frames[1] == otherSpaceFrame)
        #expect(desktop.windowCreations.isEmpty)
        #expect(desktop.launches.isEmpty)
    }

    @Test func activeInstanceOrderedFirstProvidesTheWindowWhenBothAreOnScreen() async throws {
        let desktop = Desktop()
        let activePID: pid_t = 11
        desktop.identities.insert((.bundle("example.first"), activePID), at: 0)
        desktop.runningPIDs.insert(activePID)
        desktop.currentSpaceWindows[activePID] = 4
        desktop.frames[4] = desktop.frames[1]
        let inactiveFrame = desktop.frames[1]

        try await desktop.layoutController().apply(layout: "full")

        #expect(desktop.frames[4] == desktop.screen.visibleFrame)
        #expect(desktop.focusedWindow == 4)
        #expect(desktop.frames[1] == inactiveFrame)
        #expect(desktop.windowCreations.isEmpty)
        #expect(desktop.launches.isEmpty)
    }

    @Test(arguments: [true, false])
    func stoppedApplicationIsLaunchedAndItsWindowArranged(launchCreatesWindow: Bool) async throws {
        let desktop = Desktop()
        if !launchCreatesWindow { desktop.launchWithoutWindow = 10 }
        desktop.runningPIDs.remove(10)
        desktop.currentSpaceWindows.removeValue(forKey: 10)
        try await desktop.layoutController().apply(layout: "full")
        let window = try #require(desktop.currentSpaceWindows[10])
        #expect(desktop.runningPIDs.contains(10))
        #expect(desktop.frames[window] == desktop.screen.visibleFrame)
        #expect(desktop.focusedWindow == window)
    }

    @Test func failedWindowMutationIsReportedWithoutStealingFocus() async throws {
        let desktop = Desktop()
        desktop.refuseWindow = 2
        let previousFocus = desktop.focusedWindow
        let previousFrames = desktop.frames
        let controller = try desktop.layoutController()
        await #expect(throws: DesktopFailure.refused) { try await controller.apply(layout: "work/split") }
        #expect(desktop.focusedWindow == previousFocus)
        #expect(desktop.frames == previousFrames)
    }

    @Test func silentlyClampedPlacementIsRejectedBeforeChangingFocus() async throws {
        let desktop = Desktop()
        desktop.frames[2]?.size.width = 650
        desktop.minimumWindowWidths[2] = 520
        let original = desktop.frames
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)

        await #expect(throws: SplitSessionError.geometryRejected) { try await layout.apply(layout: "work/split") }
        #expect(desktop.focusedWindow == 3)
        #expect(desktop.focusChanges.isEmpty)
        #expect(desktop.frames == original)
        #expect(split.state == .inactive)
    }

    @Test func observerSetupFailureRestoresFramesWithoutChangingFocus() async throws {
        let desktop = Desktop()
        desktop.observationError = .observerUnavailable
        let original = desktop.frames
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)

        await #expect(throws: DesktopFailure.observerUnavailable) { try await layout.apply(layout: "work/split") }
        #expect(desktop.focusChanges.isEmpty)
        #expect(desktop.focusedWindow == 3)
        #expect(desktop.frames == original)
        #expect(split.state == .inactive)
        #expect(desktop.divider.frame == nil)
    }

    @Test(arguments: [DesktopFailure.refused, .observerUnavailable])
    func failedSplitApplyReturnsTheFocusWindowToNativeFullScreen(failure: DesktopFailure) async throws {
        let desktop = Desktop()
        desktop.fullScreenWindows.insert(1)
        desktop.frames[1] = desktop.screen.frame
        let originalFrames = desktop.frames
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        if failure == .refused { desktop.refuseWindow = 2 } else { desktop.observationError = failure }

        await #expect(throws: failure) { try await layout.apply(layout: "work/split") }

        #expect(desktop.fullScreenRequests.map(\.window) == [1, 1])
        #expect(desktop.fullScreenRequests.map(\.enabled) == [false, true])
        #expect(desktop.fullScreenWindows == [1])
        #expect(desktop.frames == originalFrames)
        #expect(split.state == .inactive)
    }

    @Test func isolatedChromeCreatesItsWindowInTheMatchedPID() async throws {
        let desktop = Desktop()
        desktop.currentSpaceWindows.removeValue(forKey: 20)
        let personalFrame = desktop.frames[3]
        try await desktop.layoutController().apply(layout: "work/split")
        let id = try #require(desktop.currentSpaceWindows[20])
        #expect(id != 2)
        #expect(desktop.frames[id] == CGRect(x: 504, y: 25, width: 496, height: 775))
        #expect(desktop.frames[3] == personalFrame)
    }

    @Test func coldProfileLaunchUsesTheReturnedPID() async throws {
        let desktop = Desktop()
        desktop.runningPIDs.remove(20)
        desktop.currentSpaceWindows.removeValue(forKey: 20)
        let personalFrame = desktop.frames[3]
        try await desktop.layoutController().apply(layout: "work/split")
        let id = try #require(desktop.currentSpaceWindows[20])
        #expect(desktop.runningPIDs.contains(20))
        #expect(desktop.frames[id]?.minX == 504)
        #expect(desktop.frames[3] == personalFrame)
    }

    @Test func overlappingApplyCannotReplaceAnInProgressLayout() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        let first = Task { try await layout.apply(layout: "work/split") }
        try await eventually { desktop.frames[2]?.minX == 504 }
        await #expect(throws: LayoutError.self) { try await layout.apply(layout: "full") }
        try await first.value
        #expect(split.state.split?.layoutID == "work/split")
        #expect(desktop.frames[1]?.width == 496)
    }
}

enum DesktopFailure: Error { case refused, observerUnavailable, windowLookupUnavailable }

final class Desktop: LayoutApplications, LayoutWindows, LayoutScreens {
    var identities: [(ApplicationIdentity, pid_t)] = [
        (.bundle("example.first"), 10),
        (.isolatedProfile(bundleID: "com.google.Chrome", userDataDir: "/tmp/browse"), 20),
        (.bundle("com.google.Chrome"), 30),
    ]
    var runningPIDs: Set<pid_t> = [10, 20, 30]
    private(set) var launches: [ApplicationIdentity] = []
    private(set) var windowCreations: [pid_t] = []
    var launchWithoutWindow: pid_t?
    var delayedLaunchPID: pid_t?
    private(set) var pendingLaunch: CheckedContinuation<Void, Never>?
    var currentSpaceWindows: [pid_t: Int32] = [10: 1, 20: 2, 30: 3]
    var frames: [Int32: CGRect] = [
        1: CGRect(x: 40, y: 50, width: 400, height: 300),
        2: CGRect(x: 60, y: 70, width: 400, height: 300),
        3: CGRect(x: 80, y: 90, width: 400, height: 300),
    ]
    var focusedWindow: Int32 = 3
    private(set) var focusChanges: [Int32] = []
    var frontmostPID: pid_t? = 10
    var refuseWindow: Int32?
    var refuseFocus: Int32?
    var observationError: DesktopFailure?
    var windowLookupError: DesktopFailure?
    var minimumWindowWidths: [Int32: CGFloat] = [:]
    private(set) var frameWrites = 0
    var fullScreenWindows: Set<Int32> = []
    var onFullScreenExit: ((Int32) -> Void)?
    private(set) var fullScreenRequests: [(window: Int32, enabled: Bool)] = []
    private(set) var matchingWindowLookups = 0
    private let stateDirectory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    var ratioStore: SplitRatioStore { SplitRatioStore(url: stateDirectory.appendingPathComponent("state.json")) }
    let screen = ScreenRecord(
        id: 1, name: "Test", frame: CGRect(x: 0, y: 0, width: 1000, height: 800),
        visibleFrame: CGRect(x: 0, y: 25, width: 1000, height: 775), main: true
    )

    @MainActor let divider = TestDivider()
    @MainActor weak var observation: TestSplitObservation?
    @MainActor init() {}

    deinit { try? FileManager.default.removeItem(at: stateDirectory) }

    @MainActor func makeSplit() -> SplitSessionController {
        SplitSessionController(
            windows: self, panel: divider, ratios: ratioStore, frontmostPID: { [weak self] in self?.frontmostPID }
        ) { [weak self] _, handler in
            if let error = self?.observationError { throw error }
            let observation = TestSplitObservation(handle: handler)
            self?.observation = observation
            return observation
        }
    }

    @MainActor func layoutController(
        split: SplitSessionController? = nil, ratios: [Double] = [1, 1], focus: String = "first"
    ) throws -> LayoutController {
        let columns = WorkflowConfiguration.Layout(
            type: .columns, applications: ["first", "browse"], ratios: ratios, focus: focus, gap: 8
        )
        let alternate = WorkflowConfiguration.Layout(
            type: .columns, applications: ["first", "browse"], ratios: [3, 2], focus: "first", gap: 8
        )
        let full = WorkflowConfiguration.Layout(type: .maximize, applications: ["first"], focus: "first")
        let unavailable = WorkflowConfiguration.Layout(type: .maximize, applications: ["missing"], focus: "missing")
        let apps = try JSONDecoder().decode(
            [String: WorkflowConfiguration.Application].self,
            from: Data("""
                {
                  "first": {"bundle_id": "example.first"},
                  "browse": {"bundle_id": "com.google.Chrome", "user_data_dir": "/tmp/browse"},
                  "missing": {"bundle_id": "example.missing"}
                }
                """.utf8)
        )
        return LayoutController(
            applications: apps,
            layouts: ["work/split": columns, "alternate": alternate, "full": full, "unavailable": unavailable],
            applicationService: self, windows: self, screens: self, split: split ?? makeSplit()
        )
    }

    func running(_ identity: ApplicationIdentity) -> [pid_t] {
        identities.compactMap { match, pid in
            match == identity && runningPIDs.contains(pid) ? pid : nil
        }
    }

    @MainActor func launch(_ identity: ApplicationIdentity) async throws -> pid_t {
        launches.append(identity)
        guard let pid = identities.first(where: { $0.0 == identity })?.1 else {
            throw AutomationError.applicationNotFound(identity.bundleID)
        }
        if delayedLaunchPID == pid {
            await withCheckedContinuation { pendingLaunch = $0 }
        }
        if runningPIDs.insert(pid).inserted, launchWithoutWindow != pid { createWindow(pid: pid) }
        return pid
    }

    func finishPendingLaunch() {
        let finish = pendingLaunch
        pendingLaunch = nil
        finish?.resume()
    }

    func targetWindow(pid: pid_t) -> WindowRecord? {
        guard let id = currentSpaceWindows[pid] else { return nil }
        return record(pid: pid, id: id)
    }

    private func record(pid: pid_t, id: Int32) -> WindowRecord? {
        guard let frame = frames[id] else { return nil }
        return WindowRecord(
            pid: pid, index: 0, element: AXUIElementCreateApplication(id), title: "",
            frame: frame, minimized: false, standard: true,
            onScreen: currentSpaceWindows[pid] == id, main: focusedWindow == id
        )
    }

    func createWindow(pid: pid_t) {
        windowCreations.append(pid)
        let id = (frames.keys.max() ?? 0) + 1
        frames[id] = CGRect(x: 0, y: 25, width: 100, height: 100)
        currentSpaceWindows[pid] = id
    }

    func setFrame(_ frame: CGRect, for window: WindowRecord) throws {
        let id = windowKey(window.element)
        if refuseWindow == id || fullScreenWindows.contains(id) { throw DesktopFailure.refused }
        frameWrites += 1
        var frame = frame
        frame.size.width = max(frame.width, minimumWindowWidths[id, default: 0])
        frames[id] = frame
    }

    func frame(of element: AXUIElement) throws -> CGRect {
        guard let frame = frames[windowKey(element)] else { throw AutomationError.windowNotFound("test") }
        return frame
    }

    func window(matching window: WindowRecord) throws -> WindowRecord? {
        matchingWindowLookups += 1
        if let windowLookupError { throw windowLookupError }
        return record(pid: window.pid, id: windowKey(window.element))
    }

    func isFullScreen(_ window: WindowRecord) -> Bool {
        fullScreenWindows.contains(windowKey(window.element))
    }

    func setFullScreen(_ enabled: Bool, for window: WindowRecord) throws {
        let id = windowKey(window.element)
        fullScreenRequests.append((id, enabled))
        if enabled {
            fullScreenWindows.insert(id)
            frames[id] = screen.frame
        } else if let onFullScreenExit {
            onFullScreenExit(id)
        } else {
            fullScreenWindows.remove(id)
        }
    }

    private func windowKey(_ element: AXUIElement) -> Int32 {
        var id: pid_t = 0
        AXUIElementGetPid(element, &id)
        return id
    }

    func raise(_ window: WindowRecord) throws { try focus(window) }
    func focus(_ window: WindowRecord) throws {
        let id = windowKey(window.element)
        if refuseFocus == id { throw DesktopFailure.refused }
        focusedWindow = id
        focusChanges.append(focusedWindow)
    }
    func containing(_ frame: CGRect) -> ScreenRecord? { screen }
}

@MainActor
final class TestDivider: SplitDivider {
    var onDragStart: ((Double) -> Void)?
    var onDragMove: ((Double) -> Void)?
    var onDragEnd: ((Double) -> Void)?
    private(set) var frame: CGRect?

    func show(at frame: CGRect) { self.frame = frame }
    func hide() { frame = nil }
}

final class TestSplitObservation {
    let handle: @MainActor (SplitEvent) -> Void

    init(handle: @escaping @MainActor (SplitEvent) -> Void) { self.handle = handle }
}
