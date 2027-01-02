import Foundation
import Testing
@testable import MacflowCore

struct SplitTests {
    @Test func splitSerializesWithTheDocumentedJSONKeys() throws {
        let split = makeSplit()
        let data = try JSONEncoder().encode(split)
        let object = try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
        let left = try #require(object["left"] as? [String: Any])
        let right = try #require(object["right"] as? [String: Any])

        #expect(Set(object.keys) == ["layout_id", "screen", "left", "right", "ratio", "gap", "min_pane_width"])
        #expect(object["layout_id"] as? String == "test")
        #expect(object["min_pane_width"] as? Double == 320)
        #expect(Set(left.keys) == ["alias", "pid", "window_id", "frame"])
        #expect(Set(right.keys) == ["alias", "pid", "window_id", "frame"])
        #expect(left["window_id"] as? String == "1:0")
        #expect(right["window_id"] as? String == "2:0")
        #expect(try JSONDecoder().decode(ActiveSplit.self, from: data) == split)
    }

    @Test func framesTileTheUsableScreenAndTheDividerCentersOverTheGap() {
        let split = makeSplit()
        let frames = SplitGeometry.frames(for: split, ratio: 0.4)
        #expect(frames.left == Frame(x: -1200, y: -80, width: 400, height: 750))
        #expect(frames.right == Frame(x: -792, y: -80, width: 600, height: 750))
        let divider = SplitGeometry.dividerFrame(for: split, hitWidth: 10)
        #expect(divider == Frame(x: -701, y: -80, width: 10, height: 750))
    }

    @Test func dragUsesThePointerDeltaFromTheGrabPoint() {
        let split = makeSplit()
        #expect(SplitGeometry.clampedRatio(
            for: split, pointerX: -600, startPointerX: -700, startRatio: 0.5
        ) == 0.6)
    }

    @Test(arguments: [(-10_000.0, 0.32), (10_000.0, 0.68)])
    func dragClampsBothPanesToTheirMinimum(pointerX: Double, ratio: Double) {
        let split = makeSplit()
        let clamped = SplitGeometry.clampedRatio(for: split, pointerX: pointerX, startPointerX: 0, startRatio: 0.5)
        #expect(abs(clamped - ratio) < 0.0001)
    }

    @Test func aNarrowScreenSplitsItsAvailableWidthEvenly() {
        let split = makeSplit(width: 600)
        let ratio = SplitGeometry.clampedRatio(for: split, pointerX: 300, startPointerX: 0, startRatio: 0.6)
        #expect(ratio == 0.5)
        let frames = SplitGeometry.frames(for: split, ratio: ratio)
        #expect(frames.left.width == 296)
        #expect(frames.right.width == 296)
    }

    @Test func dragKeepsItsStartGeometryUntilItEndsOrIsSuspended() {
        let split = makeSplit()
        let active = SplitState.active(split)
        let started = active.beginningDrag(at: -701)
        guard case var .dragging(drag) = started else { Issue.record("Expected a drag"); return }
        #expect(drag.startPointerX == -701)
        #expect(drag.startRatio == 0.5)
        drag.split.ratio = 0.6
        let dragged = SplitState.dragging(drag)
        #expect(dragged.endingDrag() == .active(drag.split))
        #expect(dragged.suspending() == .suspended(drag.split))
        #expect(dragged.suspending().beginningDrag(at: 0) == .suspended(drag.split))
        #expect(SplitState.inactive.beginningDrag(at: 0) == .inactive)
    }

    private func makeSplit(width: Double = 1008) -> ActiveSplit {
        let screen = Frame(x: -1200, y: -80, width: width, height: 750)
        let frames = LayoutGeometry.columns(in: screen, ratios: [1, 1], gap: 8)
        return ActiveSplit(
            layoutID: "test", screen: screen,
            left: SplitParticipant(alias: "left", pid: 1, windowID: "1:0", frame: frames[0]),
            right: SplitParticipant(alias: "right", pid: 2, windowID: "2:0", frame: frames[1]),
            ratio: 0.5, gap: 8, minPaneWidth: 320
        )
    }
}
