import AppKit
import MacflowCore
import Testing
@testable import Macflow

@Suite struct NotesBehaviorTests {
    @Test func copyReplacesThePasteboardWithTheNoteText() {
        let pasteboard = NSPasteboard.withUniqueName()
        defer { pasteboard.releaseGlobally() }
        pasteboard.clearContents()
        pasteboard.setString("earlier", forType: .string)
        let note = Note(id: "1", title: "Plan", modified: Date(), text: "step one")

        NotesService(pasteboard: pasteboard).copy(note)

        #expect(pasteboard.pasteboardItems?.count == 1)
        #expect(pasteboard.string(forType: .string) == note.dragText)
    }
}
