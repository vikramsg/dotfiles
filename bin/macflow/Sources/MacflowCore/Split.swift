import Darwin
import Foundation

public struct SplitParticipant: Codable, Equatable {
    public let alias: String
    public let pid: pid_t
    public var windowID: String
    public var frame: Frame

    private enum CodingKeys: String, CodingKey {
        case alias, pid, frame
        case windowID = "window_id"
    }

    public init(alias: String, pid: pid_t, windowID: String, frame: Frame) {
        self.alias = alias
        self.pid = pid
        self.windowID = windowID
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
}

public struct DraggingSplit: Equatable {
    public var split: ActiveSplit
    public let startPointerX: Double
    public let startRatio: Double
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

    public func beginningDrag(at pointerX: Double) -> Self {
        guard case let .active(split) = self else { return self }
        return .dragging(DraggingSplit(split: split, startPointerX: pointerX, startRatio: split.ratio))
    }

    public func endingDrag() -> Self {
        guard case let .dragging(drag) = self else { return self }
        return .active(drag.split)
    }

    public func suspending() -> Self {
        guard let split else { return self }
        return .suspended(split)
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
