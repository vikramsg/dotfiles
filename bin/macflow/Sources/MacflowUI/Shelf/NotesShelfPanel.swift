import AppKit
import MacflowCore

/// The notes shelf: a `+` tile that creates a note, then one card per note.
public final class NotesShelfPanel: FloatingSurfacePanel {
    private let notesContent: NotesShelfContentView

    public init(
        contentRect: NSRect,
        configuration: WorkflowConfiguration.NotesShelf,
        theme: MacflowTheme,
        onCreate: @escaping () -> Void,
        onOpen: @escaping (Note) -> Void,
        onCopy: @escaping (Note) -> Void,
        dragFile: @escaping (Note) throws -> URL,
        onCompletedDrag: @escaping () -> Void
    ) {
        notesContent = NotesShelfContentView(
            frame: NSRect(origin: .zero, size: contentRect.size),
            strip: ShelfStrip(notesShelf: configuration),
            theme: theme,
            onCreate: onCreate,
            onOpen: onOpen,
            onCopy: onCopy,
            dragFile: dragFile,
            onCompletedDrag: onCompletedDrag
        )
        super.init(contentRect: contentRect, theme: theme)
        contentView = notesContent
    }

    public func display(notes: [Note]) {
        notesContent.display(notes: notes)
    }

    public func display(message: String) {
        notesContent.display(message: message)
    }
}

private final class NotesShelfContentView: ShelfContentView {
    private let strip: ShelfStrip
    private let addButton: ShelfSymbolButton
    private let onOpen: (Note) -> Void
    private let onCopy: (Note) -> Void
    private let dragFile: (Note) throws -> URL
    private let onCompletedDrag: () -> Void

    init(
        frame frameRect: NSRect,
        strip: ShelfStrip,
        theme: MacflowTheme,
        onCreate: @escaping () -> Void,
        onOpen: @escaping (Note) -> Void,
        onCopy: @escaping (Note) -> Void,
        dragFile: @escaping (Note) throws -> URL,
        onCompletedDrag: @escaping () -> Void
    ) {
        guard let tileFrame = strip.leadingFrame(height: frameRect.height) else {
            preconditionFailure("The notes strip always has a leading tile")
        }
        self.strip = strip
        self.onOpen = onOpen
        self.onCopy = onCopy
        self.dragFile = dragFile
        self.onCompletedDrag = onCompletedDrag
        addButton = ShelfSymbolButton(
            frame: tileFrame, symbol: "plus", label: "New note", pointSize: 18, theme: theme, action: onCreate
        )
        super.init(frame: frameRect, theme: theme)
        scroll.frame = bounds
    }

    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        scroll.frame = bounds
    }

    func display(notes: [Note]) {
        guard !notes.isEmpty else { return display(message: "No notes") }
        let cards = notes.enumerated().map { index, note in
            NoteCardView(
                frame: strip.cardFrame(at: index, height: bounds.height),
                note: note,
                theme: theme,
                onOpen: { [weak self] in self?.onOpen(note) },
                onCopy: { [weak self] in self?.onCopy(note) },
                dragFile: { [dragFile] in try dragFile(note) },
                onCompletedDrag: onCompletedDrag
            )
        }
        showStrip([addButton] + cards, width: strip.panelWidth)
    }

    func display(message: String) {
        let first = strip.cardFrame(at: 0, height: bounds.height)
        let area = NSRect(x: first.minX, y: first.minY, width: strip.panelWidth - first.minX - strip.margin, height: first.height)
        showStrip([addButton, messageLabel(message, in: area)], width: strip.panelWidth)
    }
}

/// A note card: title, modification time, the start of the body and a copy icon in the top-right corner.
///
/// A click on the copy icon calls `onCopy`; it neither opens the note nor starts a drag.
///
/// Dragging carries the note twice on one pasteboard item: as plain text, and as the URL of a Markdown file
/// with the same text that `dragFile` writes when the drag starts. Apps that take text use the text; apps
/// that take only files, such as Herdr, use the file. If the file cannot be written the drag does not start.
final class NoteCardView: ShelfCardView {
    let copyButton: ShelfSymbolButton

    init(
        frame: NSRect,
        note: Note,
        theme: MacflowTheme,
        onOpen: @escaping () -> Void,
        onCopy: @escaping () -> Void,
        dragFile: @escaping () throws -> URL,
        onCompletedDrag: @escaping () -> Void
    ) {
        let copySize: CGFloat = 22
        copyButton = ShelfSymbolButton(
            frame: NSRect(x: frame.width - 6 - copySize, y: frame.height - 6 - copySize, width: copySize, height: copySize),
            symbol: "doc.on.doc", label: "Copy note", pointSize: 11, theme: theme, action: onCopy
        )
        super.init(
            frame: frame,
            theme: theme,
            dragContent: {
                let file: URL
                do {
                    file = try dragFile()
                } catch {
                    NSLog("Macflow: could not write the dragged note: \(error.localizedDescription)")
                    NSSound.beep()
                    return nil
                }
                let item = NSPasteboardItem()
                item.setString(note.dragText, forType: .string)
                item.setString(file.absoluteString, forType: .fileURL)
                return item
            },
            onOpen: onOpen,
            onCompletedDrag: onCompletedDrag
        )
        let inset: CGFloat = 10
        let width = frame.width - inset * 2

        let title = NSTextField(labelWithString: note.title.isEmpty ? "New Note" : note.title)
        title.font = .systemFont(ofSize: 13, weight: .semibold)
        title.textColor = theme.primaryText
        title.lineBreakMode = .byTruncatingTail
        title.frame = NSRect(x: inset, y: frame.height - inset - 18, width: copyButton.frame.minX - 4 - inset, height: 18)
        addSubview(title)

        let formatter = DateFormatter()
        formatter.dateStyle = .medium
        formatter.timeStyle = .short
        formatter.doesRelativeDateFormatting = true
        let date = NSTextField(labelWithString: formatter.string(from: note.modified))
        date.font = .systemFont(ofSize: 11)
        date.textColor = theme.mutedText
        date.frame = NSRect(x: inset, y: title.frame.minY - 18, width: width, height: 15)
        addSubview(date)

        let body = NSTextField(wrappingLabelWithString: note.bodyPreview)
        body.font = .systemFont(ofSize: 12)
        body.textColor = theme.secondaryText
        body.maximumNumberOfLines = 0
        body.lineBreakMode = .byTruncatingTail
        body.cell?.truncatesLastVisibleLine = true
        body.frame = NSRect(x: inset, y: inset, width: width, height: date.frame.minY - 6 - inset)
        addSubview(body)
        addSubview(copyButton)
    }

    required init?(coder: NSCoder) { nil }

    /// The copy icon takes its own clicks; the rest of the card is one target, as `ShelfCardView` makes it.
    override func hitTest(_ point: NSPoint) -> NSView? {
        copyButton.frame.contains(convert(point, from: superview)) ? copyButton : super.hitTest(point)
    }
}

/// A button showing one SF Symbol: the `+` tile and a card's copy icon. Like the cards, it takes the first click,
/// because the panel never becomes key.
final class ShelfSymbolButton: NSButton {
    private let onPress: () -> Void

    init(
        frame: NSRect,
        symbol: String,
        label: String,
        pointSize: CGFloat,
        theme: MacflowTheme,
        action onPress: @escaping () -> Void
    ) {
        self.onPress = onPress
        super.init(frame: frame)
        title = ""
        isBordered = false
        image = NSImage(systemSymbolName: symbol, accessibilityDescription: label)
        symbolConfiguration = NSImage.SymbolConfiguration(pointSize: pointSize, weight: .medium)
        contentTintColor = theme.accent
        imagePosition = .imageOnly
        wantsLayer = true
        layer?.backgroundColor = theme.raisedSurface.cgColor
        layer?.cornerRadius = theme.controlCornerRadius
        layer?.borderWidth = 1
        layer?.borderColor = theme.border.cgColor
        setAccessibilityLabel(label)
        target = self
        action = #selector(press)
    }

    required init?(coder: NSCoder) { nil }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    @objc private func press() { onPress() }
}
