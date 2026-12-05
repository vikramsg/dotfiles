import AppKit

open class FloatingSurfacePanel: NSPanel {
    public init(contentRect: NSRect, theme: MacflowTheme) {
        super.init(
            contentRect: contentRect,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        appearance = theme.appearance
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        level = .floating
        hidesOnDeactivate = false
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
    }

    public override var canBecomeKey: Bool { false }
    public override var canBecomeMain: Bool { false }
}
