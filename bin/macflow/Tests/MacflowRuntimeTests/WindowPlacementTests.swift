import CoreGraphics
import Testing
@testable import Macflow

struct WindowPlacementTests {
    @Test func shrinkingWidthRecoversHeightClampedAtTheOldOrigin() {
        var window = CGRect(x: 40, y: 56, width: 900, height: 850)
        let requested = CGRect(x: 860, y: 34, width: 851, height: 1073)
        var heights: [CGFloat] = []

        WindowService.applyFrameChanges(
            from: window.size, to: requested.size,
            setSize: {
                let height = min(requested.height, 1107 - window.minY)
                window.size = CGSize(width: requested.width, height: height)
                heights.append(height)
            },
            setPosition: {
                #expect(window.width == requested.width)
                window.origin = requested.origin
            }
        )

        #expect(heights == [1051, 1073])
        #expect(window == requested)
    }

    @Test func shrinkingOnlyHeightMakesRoomBeforeMoving() {
        var window = CGRect(x: 10, y: 34, width: 800, height: 900)
        let requested = CGRect(x: 10, y: 300, width: 850, height: 807)

        WindowService.applyFrameChanges(
            from: window.size, to: requested.size,
            setSize: { window.size = requested.size },
            setPosition: {
                #expect(window.height + requested.minY <= 1107)
                window.origin = requested.origin
            }
        )

        #expect(window == requested)
    }
}
