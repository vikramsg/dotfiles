import AppKit
import MacflowCore

struct NotesScriptError: LocalizedError {
    let number: Int
    let message: String

    var errorDescription: String? {
        // -1743: the user denied Macflow control of Notes (errAEEventNotPermitted).
        number == -1743
            ? "Macflow may not control Notes. Allow it in System Settings > Privacy & Security > Automation."
            : "Notes script failed (\(number)): \(message)"
    }
}

/// Lists, creates and shows notes by scripting Notes.app over Apple Events, and copies a note's text to
/// `pasteboard`.
///
/// Scripts run one at a time on a private queue, because an Apple Event waits for Notes to answer and the
/// first one waits for the user's Automation consent. Completions run on the main queue.
final class NotesService {
    private let queue = DispatchQueue(label: "dev.vikramsingh.mac-workflow.notes")
    private let pasteboard: NSPasteboard

    init(pasteboard: NSPasteboard) {
        self.pasteboard = pasteboard
    }

    /// The newest `limit` notes in every account and folder, leaving out "Recently Deleted", newest first.
    func list(limit: Int, completion: @escaping (Result<[Note], Error>) -> Void) {
        perform(completion) {
            let stamps = try NoteStamp.newest(fromListing: Self.run(Self.listingScript), limit: limit)
            return try Self.notes(ids: stamps.map(\.id))
        }
    }

    /// Replaces the pasteboard's contents with the note's `dragText` as plain text.
    func copy(_ note: Note) {
        pasteboard.clearContents()
        pasteboard.setString(note.dragText, forType: .string)
    }

    /// Reads the note from Notes, then copies it like `copy(_:)`.
    func copy(id: String, completion: @escaping (Result<Note, Error>) -> Void) {
        perform({ [weak self] result in
            if case let .success(note) = result { self?.copy(note) }
            completion(result)
        }) {
            try Self.notes(ids: [id])[0]
        }
    }

    /// Creates an empty note in the default folder, shows it and brings Notes to the front.
    func create(completion: @escaping (Result<String, Error>) -> Void) {
        perform(completion) {
            guard let id = try Self.run(Self.createScript).stringValue else {
                throw NotesReplyError.unexpectedShape("new note id")
            }
            return id
        }
    }

    /// Shows the note and brings Notes to the front.
    func open(id: String, completion: @escaping (Result<Void, Error>) -> Void) {
        perform(completion) {
            _ = try Self.run(Self.openScript(id: id))
        }
    }

    private func perform<Value>(
        _ completion: @escaping (Result<Value, Error>) -> Void,
        _ work: @escaping () throws -> Value
    ) {
        queue.async {
            let result = Result(catching: work)
            DispatchQueue.main.async { completion(result) }
        }
    }

    /// The notes for `ids`, in their order.
    private static func notes(ids: [String]) throws -> [Note] {
        guard !ids.isEmpty else { return [] }
        return try Note.list(fromDetails: run(detailsScript(ids: ids)), ids: ids)
    }

    private static func run(_ source: String) throws -> NSAppleEventDescriptor {
        guard let script = NSAppleScript(source: source) else {
            throw NotesScriptError(number: 0, message: "could not compile the script")
        }
        var error: NSDictionary?
        let reply = script.executeAndReturnError(&error)
        if let error {
            throw NotesScriptError(
                number: error[NSAppleScript.errorNumber] as? Int ?? 0,
                message: error[NSAppleScript.errorMessage] as? String ?? "unknown error"
            )
        }
        return reply
    }

    // `notes` of the application covers every folder at any depth; "Recently Deleted" is a top-level
    // folder of each account, so its notes are listed separately and left out by `NoteStamp.newest`.
    private static let listingScript = """
    tell application "Notes"
        set deletedIDs to {}
        repeat with theAccount in accounts
            repeat with theFolder in (folders of theAccount whose name is "Recently Deleted")
                set deletedIDs to deletedIDs & (id of notes of theFolder)
            end repeat
        end repeat
        return {id of notes, modification date of notes, deletedIDs}
    end tell
    """

    // An empty `body` makes Notes write "New Note" as the first line; one empty HTML line leaves the note empty.
    private static let createScript = """
    tell application "Notes"
        set theNote to make new note at default folder of default account with properties {body:"<div><br></div>"}
        show theNote
        activate
        return id of theNote
    end tell
    """

    private static func detailsScript(ids: [String]) -> String {
        """
        tell application "Notes"
            set details to {}
            repeat with noteID in {\(ids.map(literal).joined(separator: ", "))}
                set theNote to note id (contents of noteID)
                set end of details to {name of theNote, plaintext of theNote, modification date of theNote}
            end repeat
            return details
        end tell
        """
    }

    private static func openScript(id: String) -> String {
        """
        tell application "Notes"
            show note id \(literal(id))
            activate
        end tell
        """
    }

    /// `value` as an AppleScript string literal.
    private static func literal(_ value: String) -> String {
        "\"" + value.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"") + "\""
    }
}
