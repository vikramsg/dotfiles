import AppKit
import MacflowCore
import Testing
@testable import MacflowUI

@Suite(.serialized)
@MainActor
struct NotesShelfPanelTests {
    @Test
    func narrowedShelfScrollsToEveryNote() throws {
        let configuration = WorkflowConfiguration.NotesShelf(
            maxItems: 5, cardWidth: 220, height: 250, spacing: 8, margin: 12,
            closeAfterDrag: true, closeDelay: 0.2, restoreFocus: true
        )
        let panel = NotesShelfPanel(
            contentRect: NSRect(x: 0, y: 0, width: 800, height: 250),
            configuration: configuration,
            theme: BuiltInThemeCatalog.system,
            onCreate: {},
            onOpen: { _ in },
            dragFile: { _ in URL(fileURLWithPath: "/tmp/note.md") },
            onCompletedDrag: {}
        )
        defer { panel.close() }

        panel.display(notes: (1...5).map { Note(id: "\($0)", title: "Note \($0)", modified: Date(), text: "Note \($0)") })

        let content = try #require(panel.contentView)
        let scroll = try #require(descendants(of: content).compactMap { $0 as? NSScrollView }.first)
        let document = try #require(scroll.documentView)
        let cards = document.subviews.compactMap { $0 as? NoteCardView }
        #expect(cards.count == 5)
        #expect(scroll.frame.width == 800)
        #expect(cards.allSatisfy { document.bounds.contains($0.frame) })
    }

    private func descendants(of view: NSView) -> [NSView] {
        view.subviews + view.subviews.flatMap(descendants)
    }
}
