import AppKit
import MacflowCore
import MacflowUI
import Testing
@testable import Macflow

@MainActor
struct SplitBehaviorTests {
    @Test func draggingMovesBothWindowsAndKeepsTheSameGrabPoint() async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        let start = try #require(desktop.divider.frame?.midX)
        desktop.divider.onDragStart?(start + 2)
        guard case .dragging = split.state else { Issue.record("Expected a drag"); return }

        desktop.divider.onDragMove?(start + 102)
        guard case let .dragging(drag) = split.state else { Issue.record("Expected the same drag"); return }
        #expect(drag.startPointerX == Double(start) + 2)
        #expect(drag.startRatio == 0.5)
        #expect(desktop.frames[1]?.width == 596)
        #expect(desktop.frames[2]?.minX == 604)
        #expect(desktop.divider.frame?.midX == start + 100)
        #expect(desktop.ratioStore.ratio(for: "work/split") == nil)
        desktop.observation?.handle(.windowGeometryChanged)
        desktop.divider.onDragEnd?(start + 52)

        guard case let .active(session) = split.state else { Issue.record("Expected an active split"); return }
        #expect(session.left.frame.width == 546)
        #expect(session.right.frame.x == 554)
        #expect(desktop.divider.frame?.midX == start + 50)
        #expect(desktop.ratioStore.ratio(for: "work/split") == session.ratio)
    }

    @Test func unrelatedFocusSuspendsTheDragAndParticipantFocusRestoresTheSeam() async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        let before = split.state.split
        desktop.divider.onDragStart?(500)
        desktop.observation?.handle(.applicationActivated(30))
        #expect(split.state.split == before)
        guard case .suspended = split.state else { Issue.record("Expected a suspended split"); return }
        #expect(desktop.divider.frame == nil)
        #expect(desktop.observation != nil)
        desktop.divider.onDragEnd?(650)
        #expect(split.state.split == before)

        desktop.observation?.handle(.applicationActivated(20))
        #expect(split.state == before.map(SplitState.active))
        #expect(desktop.divider.frame?.midX == 500)
    }

    @Test func anotherSpacesWindowCannotReplaceTheSplitParticipant() async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        let original = try #require(split.state.split)
        desktop.createWindow(pid: 20)
        desktop.observation?.handle(.spaceChanged)
        #expect(desktop.divider.frame == nil)
        desktop.observation?.handle(.applicationActivated(10))
        #expect(split.state == .suspended(original))
        #expect(desktop.divider.frame == nil)
    }

    @Test(arguments: [SplitEvent.windowGeometryChanged, .spaceChanged, .applicationActivated(10)])
    func aFullScreenDetourResumesTheSameSplitWhenTheOriginalPanesReturn(event: SplitEvent) async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        let original = try #require(split.state.split)
        let seam = try #require(desktop.divider.frame)
        let rexFrame = try #require(desktop.frames[1])
        let observation = try #require(desktop.observation)
        desktop.fullScreenWindows.insert(1)
        desktop.frames[1] = desktop.screen.frame
        observation.handle(.windowGeometryChanged)

        #expect(split.state == .suspended(original))
        #expect(desktop.divider.frame == nil)
        observation.handle(.spaceChanged)
        observation.handle(.applicationActivated(10))
        #expect(split.state == .suspended(original))
        #expect(desktop.divider.frame == nil)

        desktop.fullScreenWindows.remove(1)
        desktop.frames[1] = rexFrame
        observation.handle(event)

        #expect(split.state == .active(original))
        #expect(desktop.divider.frame == seam)
        #expect(desktop.observation === observation)
    }

    @Test func aFullScreenDetourDoesNotShowTheDividerUntilThePairIsVisibleAndFrontmost() async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        let original = try #require(split.state.split)
        desktop.fullScreenWindows.insert(2)
        desktop.observation?.handle(.windowGeometryChanged)
        desktop.currentSpaceWindows.removeValue(forKey: 20)
        desktop.fullScreenWindows.remove(2)
        desktop.observation?.handle(.windowGeometryChanged)
        #expect(split.state == .suspended(original))
        #expect(desktop.divider.frame == nil)

        desktop.currentSpaceWindows[20] = 2
        desktop.frontmostPID = 30
        desktop.observation?.handle(.windowGeometryChanged)
        #expect(split.state == .suspended(original))
        #expect(desktop.divider.frame == nil)

        desktop.frontmostPID = 20
        desktop.observation?.handle(.applicationActivated(20))
        #expect(split.state == .active(original))
        #expect(desktop.divider.frame != nil)
    }

    @Test func aTemporaryGeometryReadFailureDuringFullScreenExitKeepsTheSplit() async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        let original = try #require(split.state.split)
        desktop.fullScreenWindows.insert(1)
        desktop.observation?.handle(.windowGeometryChanged)

        desktop.fullScreenWindows.remove(1)
        let frame = desktop.frames.removeValue(forKey: 1)
        desktop.observation?.handle(.windowGeometryChanged)
        #expect(split.state == .suspended(original))

        desktop.frames[1] = frame
        desktop.observation?.handle(.windowGeometryChanged)
        #expect(split.state == .active(original))
        #expect(desktop.divider.frame != nil)
    }

    @Test(arguments: [false, true], [false, true])
    func aFullScreenDetourRecoversRegardlessOfGeometryAndAttributeOrdering(
        entryAttributeFirst: Bool, exitAttributeFirst: Bool
    ) async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        let original = try #require(split.state.split)
        let frame = try #require(desktop.frames[1])
        let divider = try #require(desktop.divider.frame)
        let observation = try #require(desktop.observation)
        if entryAttributeFirst {
            desktop.fullScreenWindows.insert(1)
            observation.handle(.windowGeometryChanged)
            #expect(split.state == .suspended(original))
        }
        desktop.frames[1] = desktop.screen.frame
        observation.handle(.windowGeometryChanged)
        #expect(split.state == .suspended(original))
        #expect(desktop.divider.frame == nil)
        if !entryAttributeFirst {
            desktop.fullScreenWindows.insert(1)
            observation.handle(.windowGeometryChanged)
        }

        if exitAttributeFirst {
            desktop.fullScreenWindows.remove(1)
        } else {
            desktop.frames[1] = frame
        }
        observation.handle(.windowGeometryChanged)
        #expect(split.state == .suspended(original))
        #expect(desktop.divider.frame == nil)
        #expect(desktop.observation === observation)

        desktop.frames[1] = frame
        desktop.fullScreenWindows.remove(1)
        observation.handle(.windowGeometryChanged)
        #expect(split.state == .active(original))
        #expect(desktop.divider.frame == divider)
    }

    @Test(arguments: [false, true])
    func closingChromeClearsTheSplitAndTheNextApplyUsesTheSavedRatio(duringFullScreen: Bool) async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        let resized = try split.resize(ratio: 0.6)
        if duringFullScreen {
            desktop.fullScreenWindows.insert(1)
            desktop.observation?.handle(.windowGeometryChanged)
            #expect(split.state == .suspended(resized))
        }

        desktop.frames.removeValue(forKey: 2)
        desktop.currentSpaceWindows.removeValue(forKey: 20)
        desktop.observation?.handle(.windowClosed)
        #expect(split.state == .inactive)
        #expect(desktop.divider.frame == nil)
        #expect(desktop.observation == nil)
        desktop.fullScreenWindows.remove(1)

        try await layout.apply(layout: "work/split")

        #expect(desktop.windowCreations == [20])
        #expect(split.state == .active(resized))
        #expect(abs((desktop.divider.frame?.midX ?? 0) - 599.2) < 0.001)
    }

    @Test(arguments: [false, true])
    func spaceChangesHideAndRestoreTheDividerWithoutAppActivation(panesStayVisible: Bool) async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        let session = try #require(split.state.split)
        if panesStayVisible {
            desktop.frontmostPID = 30
        } else {
            desktop.currentSpaceWindows.removeValue(forKey: 20)
        }
        desktop.observation?.handle(.spaceChanged)
        #expect(split.state == .suspended(session))
        #expect(desktop.divider.frame == nil)
        desktop.frontmostPID = 10
        desktop.currentSpaceWindows[20] = 2
        desktop.observation?.handle(.spaceChanged)
        #expect(split.state == .active(session))
        #expect(desktop.divider.frame?.midX == 500)
    }

    @Test func clickingWithoutMovingAndTogglingPreserveTheConfiguredAsymmetricSplit() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split, ratios: [1, 3])
        try await layout.apply(layout: "work/split")
        let session = try #require(split.state.split)
        #expect(session.left.frame.width < session.minPaneWidth)
        let start = try #require(desktop.divider.frame?.midX)
        let frameWrites = desktop.frameWrites

        desktop.divider.onDragStart?(start)
        desktop.divider.onDragMove?(start)
        desktop.divider.onDragEnd?(start)

        #expect(desktop.frameWrites == frameWrites)
        #expect(split.state == .active(session))
        #expect(desktop.divider.frame?.midX == start)
        #expect(desktop.ratioStore.ratio(for: "work/split") == nil)

        try await layout.apply(layout: "work/split")
        #expect(split.state == .inactive)
        try await layout.apply(layout: "work/split")
        #expect(split.state == .active(session))
        #expect(desktop.divider.frame?.midX == start)
        #expect(desktop.ratioStore.ratio(for: "work/split") == nil)
    }

    @Test(arguments: [SplitEvent.windowClosed, .windowMinimized, .displaysChanged, .applicationTerminated(20)])
    func losingAParticipantOrTheDisplayClosesTheSplit(event: SplitEvent) async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        desktop.observation?.handle(event)
        #expect(split.state == .inactive)
        #expect(desktop.divider.frame == nil)
        #expect(desktop.observation == nil)
    }

    @Test func aManualWindowMoveHidesTheDividerUntilTheLayoutIsReapplied() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        let original = try #require(split.state.split)
        let divider = try #require(desktop.divider.frame)
        let observation = try #require(desktop.observation)

        desktop.frames[1]?.origin.x += 20
        observation.handle(.windowGeometryChanged)
        #expect(split.state == .suspended(original))
        #expect(desktop.divider.frame == nil)
        #expect(desktop.observation === observation)

        try await layout.apply(layout: "work/split")
        #expect(split.state == .active(original))
        #expect(desktop.frames[1] == original.left.frame.rect)
        #expect(desktop.divider.frame == divider)
    }

    @Test func programmaticResizeWorksWhileSuspendedWithoutShowingThePanel() async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        desktop.observation?.handle(.applicationHidden(20))
        let resized = try split.resize(ratio: 1)
        #expect(split.state == .suspended(resized))
        #expect(desktop.divider.frame == nil)
        #expect(abs((desktop.frames[2]?.width ?? 0) - 320) < 0.001)
    }

    @Test func resizingDuringAFullScreenDetourLeavesTheSplitSuspended() async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        let original = try #require(split.state.split)
        desktop.fullScreenWindows.insert(1)
        desktop.frames[1] = desktop.screen.frame
        desktop.observation?.handle(.windowGeometryChanged)
        let frameWrites = desktop.frameWrites

        #expect(throws: SplitSessionError.self) { try split.resize(ratio: 0.6) }
        #expect(split.state == .suspended(original))
        #expect(desktop.frameWrites == frameWrites)
        #expect(desktop.ratioStore.ratio(for: "work/split") == nil)
    }

    @Test func failedResizeRestoresBothFramesAndKeepsTheLastUsableSeam() async throws {
        let desktop = Desktop()
        let split = try await activate(on: desktop)
        let frames = desktop.frames
        let state = split.state
        let divider = desktop.divider.frame
        desktop.refuseWindow = 2

        #expect(throws: DesktopFailure.refused) { try split.resize(ratio: 0.6) }
        #expect(desktop.frames == frames)
        #expect(split.state == state)
        #expect(desktop.divider.frame == divider)
        #expect(desktop.ratioStore.ratio(for: "work/split") == nil)
    }

    @Test func releasingAnActiveSessionRemovesTheObserversAndPanel() async throws {
        let desktop = Desktop()
        var split: SplitSessionController? = try await activate(on: desktop)
        weak var released = split
        #expect(split?.state.split != nil)
        split = nil
        #expect(released == nil)
        #expect(desktop.observation == nil)
        try await eventually { desktop.divider.frame == nil }
    }

    private func activate(on desktop: Desktop) async throws -> SplitSessionController {
        let split = desktop.makeSplit()
        try await desktop.layoutController(split: split).apply(layout: "work/split")
        return split
    }
}

@MainActor
struct SplitHTTPTests {
    @Test func layoutApplyAndSplitCommandsOperateOnTheSameSession() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let server = try server(layout: desktop.layoutController(split: split), split: split)
        defer { server.stop() }
        try await eventually { (server.port ?? 0) != 0 }
        let port = try #require(server.port)

        let initial = try await request(port: port, path: "/v1/split")
        #expect(initial.status == 200)
        #expect(initial.body["state"] as? String == "inactive")
        let applied = try await request(port: port, method: "POST", path: "/v1/layouts/work%2Fsplit/apply")
        #expect(applied.status == 200)
        #expect(applied.body["layout_id"] as? String == "work/split")
        let active = try await request(port: port, path: "/v1/split")
        #expect(active.body["state"] as? String == "active")
        let participants = try #require(active.body["split"] as? [String: Any])
        #expect((participants["right"] as? [String: Any])?["pid"] as? Int == 20)

        let resized = try await request(port: port, method: "PUT", path: "/v1/split/ratio", body: ["ratio": 0.6])
        #expect(resized.status == 200)
        #expect((resized.body["split"] as? [String: Any])?["ratio"] as? Double == 0.6)
        let resizedFrame = try #require(desktop.frames[2])
        #expect(abs(resizedFrame.minX - 603.2) < 0.001)
        let closed = try await request(port: port, method: "DELETE", path: "/v1/split")
        #expect(closed.status == 200)
        #expect(closed.body["state"] as? String == "inactive")
        #expect(closed.body["split"] == nil)
        #expect(desktop.frames[2] == resizedFrame)
    }

    @Test func closingWhileALayoutIsApplyingPreventsItFromOpeningTheDivider() async throws {
        let desktop = Desktop()
        desktop.runningPIDs.remove(20)
        desktop.currentSpaceWindows.removeValue(forKey: 20)
        desktop.delayedLaunchPID = 20
        let split = desktop.makeSplit()
        let server = try server(layout: desktop.layoutController(split: split), split: split)
        defer { server.stop() }
        try await eventually { (server.port ?? 0) != 0 }
        let port = try #require(server.port)
        let applying = Task { try await request(port: port, method: "POST", path: "/v1/layouts/work%2Fsplit/apply") }
        defer { desktop.finishPendingLaunch() }
        try await eventually { desktop.pendingLaunch != nil }

        let closed = try await request(port: port, method: "DELETE", path: "/v1/split")
        #expect(closed.status == 200)
        #expect(closed.body["state"] as? String == "inactive")
        desktop.finishPendingLaunch()
        #expect(try await applying.value.status == 200)
        let afterApply = try await request(port: port, path: "/v1/split")
        #expect(afterApply.body["state"] as? String == "inactive")
        #expect(desktop.frames[1]?.width == 496)
        #expect(desktop.divider.frame == nil)
        #expect(desktop.observation == nil)

        let reapplied = try await request(port: port, method: "POST", path: "/v1/layouts/work%2Fsplit/apply")
        #expect(reapplied.status == 200)
        #expect(desktop.divider.frame != nil)
    }

    @Test func statusAndResizeReturnCommittedFramesWhenWindowLookupFails() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let layout = try desktop.layoutController(split: split)
        try await layout.apply(layout: "work/split")
        let server = try server(layout: layout, split: split)
        defer { server.stop() }
        try await eventually { (server.port ?? 0) != 0 }
        let port = try #require(server.port)

        desktop.windowLookupError = .windowLookupUnavailable
        let resized = try await request(port: port, method: "PUT", path: "/v1/split/ratio", body: ["ratio": 0.6])
        #expect(resized.status == 200)
        let status = try await request(port: port, path: "/v1/split")
        #expect(status.status == 200)
        #expect(NSDictionary(dictionary: status.body).isEqual(to: resized.body))
        let reported = try #require(status.body["split"] as? [String: Any])
        #expect(reported["ratio"] as? Double == 0.6)
        let right = try #require(reported["right"] as? [String: Any])
        #expect(Set(right.keys) == ["alias", "pid", "frame"])
        let rightFrame = try #require(desktop.frames[2])
        let reportedFrame = try #require(right["frame"] as? [String: Double])
        #expect(reportedFrame == rightFrame.dictionary)
    }

    @Test func invalidRequestsDoNotApplyLayoutsOrCreateSplits() async throws {
        let desktop = Desktop()
        let split = desktop.makeSplit()
        let server = try server(layout: desktop.layoutController(split: split), split: split)
        defer { server.stop() }
        try await eventually { (server.port ?? 0) != 0 }
        let port = try #require(server.port)
        let original = desktop.frames

        let unknown = try await request(port: port, method: "POST", path: "/v1/layouts/unknown/apply")
        #expect(unknown.status == 404)
        let invalid = try await request(port: port, method: "PUT", path: "/v1/split/ratio", body: ["ratio": true])
        #expect(invalid.status == 400)
        let outside = try await request(port: port, method: "PUT", path: "/v1/split/ratio", body: ["ratio": 1.25])
        #expect(outside.status == 400)
        let inactive = try await request(port: port, method: "PUT", path: "/v1/split/ratio", body: ["ratio": 0.6])
        #expect(inactive.status == 422)
        #expect(desktop.frames == original)
        #expect(split.state == .inactive)
    }

    private func server(layout: LayoutController, split: SplitSessionController) throws -> HTTPServer {
        let configuration = try runtimeConfiguration(directory: testDirectory())
        let applications = ApplicationService()
        let windows = WindowService(applications: applications)
        let screens = ScreenService()
        let hotKeys = HotKeyService()
        let theme = BuiltInThemeCatalog.system
        let notes = NotesService(pasteboard: .general)
        let overlay = ImageOverlayController(configuration: configuration.screenshots.preview, theme: theme)
        let folder = configuration.screenshots.directory
        let server = HTTPServer(
            configuration: configuration.server, token: "test-token", applications: applications,
            windows: windows, screens: screens, layout: layout, split: split, preview: overlay,
            screenshots: ScreenshotController(
                capture: ScreenshotCaptureService(defaultDirectory: folder), preview: overlay,
                watcher: AutomaticPreviewController(directory: folder, configuration: configuration.screenshots, overlay: overlay),
                settleSeconds: configuration.screenshots.captureSettleSeconds
            ),
            shelves: ShelfPresenter(
                files: FileShelfController(windows: windows, screens: screens, hotKeys: hotKeys, theme: theme),
                notes: NotesShelfController(notes: notes, windows: windows, screens: screens, hotKeys: hotKeys, theme: theme)
            ),
            notes: notes,
            hotKeyStatus: { hotKeys.status }
        )
        try server.start()
        return server
    }
}
