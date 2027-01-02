import AppKit
import MacflowUI
import Testing

@MainActor
struct SplitDividerPanelTests {
    @Test func dividerCanReceiveTheFirstClickWithoutBecomingKeyOrMain() throws {
        _ = NSApplication.shared
        let panel = SplitDividerPanel(theme: BuiltInThemeCatalog.tokyoNight)
        let view = try #require(panel.contentView)
        #expect(panel.styleMask.contains(.nonactivatingPanel))
        #expect(!panel.canBecomeKey)
        #expect(!panel.canBecomeMain)
        #expect(!panel.hasShadow)
        #expect(!panel.ignoresMouseEvents)
        #expect(view.acceptsFirstMouse(for: nil))
        #expect(!panel.collectionBehavior.contains(.canJoinAllSpaces))
    }

    @Test func dividerMovesAndForwardsGlobalDragCoordinates() throws {
        _ = NSApplication.shared
        let panel = SplitDividerPanel(theme: BuiltInThemeCatalog.system)
        defer { panel.hide() }
        var phases: [String] = []
        var positions: [Double] = []
        panel.onDragStart = { phases.append("start"); positions.append($0) }
        panel.onDragMove = { phases.append("move"); positions.append($0) }
        panel.onDragEnd = { phases.append("end"); positions.append($0) }
        let view = try #require(panel.contentView)
        panel.show(at: CGRect(x: 140, y: 80, width: 10, height: 260))
        view.mouseDown(with: try mouse(.leftMouseDown, x: 146))
        panel.show(at: CGRect(x: 200, y: 120, width: 10, height: 360))
        view.mouseDragged(with: try mouse(.leftMouseDragged, x: 209))
        view.mouseUp(with: try mouse(.leftMouseUp, x: 208))
        #expect(panel.frame == CGRect(x: 200, y: 120, width: 10, height: 360))
        #expect(phases == ["start", "move", "end"])
        #expect(positions == [146, 209, 208])
        #expect(!panel.isKeyWindow)
        panel.hide()
        #expect(!panel.isVisible)
    }

    private func mouse(_ type: CGEventType, x: CGFloat) throws -> NSEvent {
        let event = try #require(CGEvent(
            mouseEventSource: nil, mouseType: type, mouseCursorPosition: CGPoint(x: x, y: 20), mouseButton: .left
        ))
        return try #require(NSEvent(cgEvent: event))
    }
}
