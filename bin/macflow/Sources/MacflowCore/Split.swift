import Darwin
import Foundation

public enum SplitRestoration: Equatable {
    case nativeFullScreen
    case maximize
}

public struct SplitParticipant: Codable, Equatable {
    public let alias: String
    public let pid: pid_t
    public var frame: Frame

    public init(alias: String, pid: pid_t, frame: Frame) {
        self.alias = alias
        self.pid = pid
        self.frame = frame
    }
}

public struct ActiveSplit: Codable, Equatable {
    public let layoutID: String
    public let screen: Frame
    public var left: SplitParticipant
    public var right: SplitParticipant
    public var ratio: Double
    public let gap: Double
    public let minPaneWidth: Double

    private enum CodingKeys: String, CodingKey {
        case layoutID = "layout_id"
        case screen, left, right, ratio, gap
        case minPaneWidth = "min_pane_width"
    }

    public init(
        layoutID: String,
        screen: Frame,
        left: SplitParticipant,
        right: SplitParticipant,
        ratio: Double,
        gap: Double,
        minPaneWidth: Double
    ) {
        self.layoutID = layoutID
        self.screen = screen
        self.left = left
        self.right = right
        self.ratio = ratio
        self.gap = gap
        self.minPaneWidth = minPaneWidth
    }

    public func resized(to ratio: Double) -> ActiveSplit {
        let frames = SplitGeometry.frames(for: self, ratio: ratio)
        var resized = self
        resized.ratio = ratio
        resized.left.frame = frames.left
        resized.right.frame = frames.right
        return resized
    }
}

public struct DraggingSplit: Equatable {
    public let split: ActiveSplit
    public let startPointerX: Double
    public let startRatio: Double

    public init(split: ActiveSplit, startPointerX: Double, startRatio: Double) {
        self.split = split
        self.startPointerX = startPointerX
        self.startRatio = startRatio
    }
}

public enum SplitState: Equatable {
    case inactive
    case active(ActiveSplit)
    case dragging(DraggingSplit)
    case suspended(ActiveSplit)

    public var split: ActiveSplit? {
        switch self {
        case .inactive: nil
        case let .active(split), let .suspended(split): split
        case let .dragging(drag): drag.split
        }
    }
}

public enum SplitGeometry {
    public static func dividerFrame(for split: ActiveSplit, hitWidth: Double) -> Frame {
        let seam = (split.left.frame.x + split.left.frame.width + split.right.frame.x) / 2
        return Frame(x: seam - hitWidth / 2, y: split.screen.y, width: hitWidth, height: split.screen.height)
    }

    public static func frames(for split: ActiveSplit, ratio: Double) -> (left: Frame, right: Frame) {
        let frames = LayoutGeometry.columns(in: split.screen, ratios: [ratio, 1 - ratio], gap: split.gap)
        return (frames[0], frames[1])
    }

    public static func clampedRatio(
        for split: ActiveSplit, pointerX: Double, startPointerX: Double, startRatio: Double
    ) -> Double {
        let usableWidth = split.screen.width - split.gap
        guard usableWidth >= 2 * split.minPaneWidth, usableWidth > 0 else { return 0.5 }
        let minimum = split.minPaneWidth / usableWidth
        let ratio = startRatio + (pointerX - startPointerX) / usableWidth
        return min(1 - minimum, max(minimum, ratio))
    }
}
