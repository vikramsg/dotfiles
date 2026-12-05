import AppKit

/// A shelf card: a click opens what it shows, a drag of at least 6 points carries `dragContent()` as a copy.
/// When `dragContent()` returns nil the drag does not start.
///
/// Cards accept the first click, because shelf panels never become key.
class ShelfCardView: NSView, NSDraggingSource {
    private let dragContent: () -> NSPasteboardWriting?
    private let onOpen: () -> Void
    private let onCompletedDrag: () -> Void
    private var mouseDownEvent: NSEvent?
    private var startedDrag = false

    init(
        frame: NSRect,
        theme: MacflowTheme,
        dragContent: @escaping () -> NSPasteboardWriting?,
        onOpen: @escaping () -> Void,
        onCompletedDrag: @escaping () -> Void
    ) {
        self.dragContent = dragContent
        self.onOpen = onOpen
        self.onCompletedDrag = onCompletedDrag
        super.init(frame: frame)
        wantsLayer = true
        layer?.backgroundColor = theme.raisedSurface.cgColor
        layer?.cornerRadius = theme.controlCornerRadius
        layer?.borderWidth = 1
        layer?.borderColor = theme.border.cgColor
    }

    required init?(coder: NSCoder) { nil }

    /// The image under the pointer while dragging: the card as it looks.
    var dragImage: NSImage {
        let image = NSImage(size: bounds.size)
        if let representation = bitmapImageRepForCachingDisplay(in: bounds) {
            cacheDisplay(in: bounds, to: representation)
            image.addRepresentation(representation)
        }
        return image
    }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func hitTest(_ point: NSPoint) -> NSView? {
        bounds.contains(convert(point, from: superview)) ? self : nil
    }

    override func mouseDown(with event: NSEvent) {
        mouseDownEvent = event
        startedDrag = false
    }

    override func mouseUp(with event: NSEvent) {
        guard !startedDrag else { return }
        onOpen()
    }

    override func mouseDragged(with event: NSEvent) {
        guard let initial = mouseDownEvent else { return }
        let dx = event.locationInWindow.x - initial.locationInWindow.x
        let dy = event.locationInWindow.y - initial.locationInWindow.y
        guard hypot(dx, dy) >= 6 else { return }
        mouseDownEvent = nil
        startedDrag = true
        guard let content = dragContent() else { return }
        let item = NSDraggingItem(pasteboardWriter: content)
        item.setDraggingFrame(bounds, contents: dragImage)
        beginDraggingSession(with: [item], event: event, source: self)
    }

    func draggingSession(_ session: NSDraggingSession, sourceOperationMaskFor context: NSDraggingContext) -> NSDragOperation {
        .copy
    }

    func ignoreModifierKeys(for session: NSDraggingSession) -> Bool { true }

    func draggingSession(_ session: NSDraggingSession, endedAt screenPoint: NSPoint, operation: NSDragOperation) {
        if !operation.isEmpty { onCompletedDrag() }
    }
}

/// A file card: a thumbnail and the file name. Dragging carries the file URL; right click reveals it in Finder.
final class FileThumbnailView: ShelfCardView {
    private let fileURL: URL
    private let image: NSImage

    init(
        frame: NSRect,
        fileURL: URL,
        image: NSImage,
        theme: MacflowTheme,
        onCompletedDrag: @escaping () -> Void
    ) {
        self.fileURL = fileURL
        self.image = image
        super.init(
            frame: frame,
            theme: theme,
            dragContent: { fileURL as NSURL },
            onOpen: { NSWorkspace.shared.open(fileURL) },
            onCompletedDrag: onCompletedDrag
        )

        let imageView = NSImageView(frame: NSRect(x: 8, y: 30, width: frame.width - 16, height: frame.height - 38))
        imageView.image = image
        imageView.imageScaling = .scaleProportionallyUpOrDown
        addSubview(imageView)

        let label = NSTextField(labelWithString: fileURL.lastPathComponent)
        label.frame = NSRect(x: 8, y: 7, width: frame.width - 16, height: 17)
        label.lineBreakMode = .byTruncatingMiddle
        label.font = .systemFont(ofSize: 11)
        label.textColor = theme.secondaryText
        addSubview(label)
    }

    required init?(coder: NSCoder) { nil }

    override var dragImage: NSImage { image }

    override func rightMouseUp(with event: NSEvent) {
        NSWorkspace.shared.activateFileViewerSelecting([fileURL])
    }
}
