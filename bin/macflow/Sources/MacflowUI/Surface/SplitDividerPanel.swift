import AppKit

public final class SplitDividerPanel: FloatingSurfacePanel {
    private let handle: DividerView
    public var onDragStart: ((Double) -> Void)?
    public var onDragMove: ((Double) -> Void)?
    public var onDragEnd: ((Double) -> Void)?

    public init(theme: MacflowTheme) {
        handle = DividerView(theme: theme)
        super.init(contentRect: .zero, theme: theme)
        hasShadow = false
        collectionBehavior = [.moveToActiveSpace, .stationary, .ignoresCycle]
        handle.dispatch = { [weak self] event, x in
            switch event {
            case .leftMouseDown: self?.onDragStart?(x)
            case .leftMouseDragged: self?.onDragMove?(x)
            case .leftMouseUp: self?.onDragEnd?(x)
            default: break
            }
        }
        contentView = handle
    }

    /// The frame uses AppKit screen coordinates.
    public func show(at frame: NSRect) {
        setFrame(frame, display: true)
        if !isVisible { orderFrontRegardless() }
    }

    public func hide() {
        orderOut(nil)
        handle.setHighlighted(false)
    }
}

private final class DividerView: NSView {
    private let theme: MacflowTheme
    var dispatch: ((NSEvent.EventType, Double) -> Void)?
    private var highlighted = false

    init(theme: MacflowTheme) {
        self.theme = theme
        super.init(frame: .zero)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is unavailable") }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(
            rect: .zero, options: [.inVisibleRect, .activeAlways, .mouseEnteredAndExited],
            owner: self, userInfo: nil
        ))
    }

    override func mouseEntered(with event: NSEvent) { setHighlighted(true) }
    override func mouseExited(with event: NSEvent) { setHighlighted(false) }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) {
        setHighlighted(true)
        forward(event)
    }
    override func mouseDragged(with event: NSEvent) { forward(event) }
    override func mouseUp(with event: NSEvent) { forward(event) }

    func setHighlighted(_ value: Bool) {
        guard highlighted != value else { return }
        highlighted = value
        needsDisplay = true
        (value ? NSCursor.resizeLeftRight : NSCursor.arrow).set()
    }

    private func forward(_ event: NSEvent) {
        // Use the event's global location: the panel can move before a queued drag is delivered.
        guard let point = event.cgEvent?.location else { return }
        dispatch?(event.type, point.x)
    }

    override func draw(_ dirtyRect: NSRect) {
        theme.accent.withAlphaComponent(0.02).setFill()
        dirtyRect.fill()
        let handle = NSRect(x: bounds.midX - 1.5, y: bounds.midY - 18, width: 3, height: 36)
        let color = highlighted ? theme.accent : theme.mutedText.withAlphaComponent(0.45)
        color.setFill()
        NSBezierPath(roundedRect: handle, xRadius: 1.5, yRadius: 1.5).fill()
    }
}
