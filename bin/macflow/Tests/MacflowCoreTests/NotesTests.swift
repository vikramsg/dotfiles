import Foundation
import Testing
@testable import MacflowCore

@Suite struct NotesTests {
    private let day = 86_400.0

    @Test func listingKeepsTheNewestNotesFirstUpToTheLimit() throws {
        let reply = listing(
            notes: [("old", 1), ("newest", 5), ("middle", 3), ("newer", 4)],
            deleted: []
        )

        let stamps = try NoteStamp.newest(fromListing: reply, limit: 3)

        #expect(stamps.map(\.id) == ["newest", "newer", "middle"])
    }

    @Test func listingLeavesOutRecentlyDeletedNotesEvenWhenTheyAreNewest() throws {
        let reply = listing(
            notes: [("kept", 1), ("deleted", 9), ("also kept", 2)],
            deleted: ["deleted"]
        )

        let stamps = try NoteStamp.newest(fromListing: reply, limit: 5)

        #expect(stamps.map(\.id) == ["also kept", "kept"])
    }

    @Test func listingWithMismatchedColumnsIsRejected() {
        let reply = NSAppleEventDescriptor.list()
        reply.insert(list(["a", "b"].map(NSAppleEventDescriptor.init(string:))), at: 0)
        reply.insert(list([NSAppleEventDescriptor(date: Date())]), at: 0)
        reply.insert(NSAppleEventDescriptor.list(), at: 0)

        #expect(throws: NotesReplyError.unexpectedShape("note listing")) {
            try NoteStamp.newest(fromListing: reply, limit: 5)
        }
    }

    @Test func detailsPairWithTheirIDsInOrder() throws {
        let second = Date(timeIntervalSince1970: 2 * day)
        let first = Date(timeIntervalSince1970: day)
        let reply = list([
            list([NSAppleEventDescriptor(string: "Second"), NSAppleEventDescriptor(string: "Second\nbody b"), NSAppleEventDescriptor(date: second)]),
            list([NSAppleEventDescriptor(string: "First"), NSAppleEventDescriptor(string: "First\nbody a"), NSAppleEventDescriptor(date: first)]),
        ])

        let notes = try Note.list(fromDetails: reply, ids: ["b", "a"])

        #expect(notes.map(\.id) == ["b", "a"])
        #expect(notes.map(\.title) == ["Second", "First"])
        #expect(notes.map(\.modified) == [second, first])
        #expect(notes.first?.bodyPreview == "body b")
    }

    @Test func draggedTextStartsWithTheTitleOnce() {
        let withTitle = Note(id: "1", title: "Plan", modified: Date(), text: "Plan\nstep one")
        let withoutTitle = Note(id: "2", title: "Plan", modified: Date(), text: "step one")

        let afterEmptyLine = Note(id: "3", title: "Plan", modified: Date(), text: "\nPlan\nstep one")
        #expect(withTitle.dragText == "Plan\nstep one")
        #expect(withoutTitle.dragText == "Plan\nstep one")
        #expect(afterEmptyLine.dragText == "Plan\nstep one")
        #expect(afterEmptyLine.bodyPreview == "step one")
    }

    @Test(arguments: [
        ("Plan: next/steps", "Plan- next-steps.md"),
        ("..hidden", "hidden.md"),
        ("", "Note.md"),
        (String(repeating: "x", count: 100), String(repeating: "x", count: 80) + ".md"),
    ])
    func markdownFileNameIsOneSafePathComponent(title: String, fileName: String) {
        let note = Note(id: "1", title: title, modified: Date(), text: title)

        #expect(note.markdownFileName == fileName)
    }

    @Test func notesWithTheSameTitleGetDifferentFolders() {
        let first = Note(id: "x-coredata://STORE/ICNote/p6", title: "Plan", modified: Date(), text: "Plan")
        let second = Note(id: "x-coredata://STORE/ICNote/p7", title: "Plan", modified: Date(), text: "Plan")

        #expect(first.markdownFileName == second.markdownFileName)
        #expect(first.markdownFolderName != second.markdownFolderName)
        #expect(!first.markdownFolderName.contains("/"))
    }

    private func listing(notes: [(String, Double)], deleted: [String]) -> NSAppleEventDescriptor {
        list([
            list(notes.map { NSAppleEventDescriptor(string: $0.0) }),
            list(notes.map { NSAppleEventDescriptor(date: Date(timeIntervalSince1970: $0.1 * day)) }),
            list(deleted.map(NSAppleEventDescriptor.init(string:))),
        ])
    }

    private func list(_ items: [NSAppleEventDescriptor]) -> NSAppleEventDescriptor {
        let list = NSAppleEventDescriptor.list()
        for item in items { list.insert(item, at: 0) }
        return list
    }
}
