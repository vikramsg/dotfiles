import Foundation

public enum NotesReplyError: LocalizedError, Equatable {
    case unexpectedShape(String)

    public var errorDescription: String? {
        switch self {
        case let .unexpectedShape(part): return "Notes returned an unexpected reply: \(part)"
        }
    }
}

/// A note's identity and last modification: enough to rank notes before fetching their text.
public struct NoteStamp: Equatable {
    public let id: String
    public let modified: Date

    public init(id: String, modified: Date) {
        self.id = id
        self.modified = modified
    }

    /// The newest `limit` notes from the listing script's reply `{ids, dates, deletedIDs}`.
    ///
    /// `ids` and `dates` cover every note Notes reports, in every account and folder at any depth;
    /// `deletedIDs` are the notes in the accounts' "Recently Deleted" folders, which are left out.
    public static func newest(fromListing reply: NSAppleEventDescriptor, limit: Int) throws -> [NoteStamp] {
        guard reply.numberOfItems == 3,
              let ids = reply.atIndex(1)?.strings,
              let dates = reply.atIndex(2)?.dates,
              let deleted = reply.atIndex(3)?.strings,
              ids.count == dates.count
        else { throw NotesReplyError.unexpectedShape("note listing") }
        let deletedIDs = Set(deleted)
        return zip(ids, dates)
            .filter { !deletedIDs.contains($0.0) }
            .map { NoteStamp(id: $0.0, modified: $0.1) }
            .sorted { $0.modified > $1.modified }
            .prefix(limit)
            .map { $0 }
    }
}

public struct Note: Equatable {
    public let id: String
    public let title: String
    public let modified: Date
    /// Notes' plain text of the body, which normally starts with the title line.
    public let text: String

    public init(id: String, title: String, modified: Date, text: String) {
        self.id = id
        self.title = title
        self.modified = modified
        self.text = text
    }

    /// The notes for `ids`, in their order, from the details script's reply: one
    /// `{name, plaintext, modification date}` per ID.
    public static func list(fromDetails reply: NSAppleEventDescriptor, ids: [String]) throws -> [Note] {
        let details = reply.items
        guard details.count == ids.count else { throw NotesReplyError.unexpectedShape("note details") }
        return try zip(ids, details).map { id, detail in
            guard detail.numberOfItems == 3,
                  let title = detail.atIndex(1)?.stringValue,
                  let text = detail.atIndex(2)?.stringValue,
                  let modified = detail.atIndex(3)?.dateValue
            else { throw NotesReplyError.unexpectedShape("note details") }
            return Note(id: id, title: title, modified: modified, text: text)
        }
    }

    /// The text a dragged or copied note carries: the title once, then the rest of the body.
    public var dragText: String {
        body.hasPrefix(title) ? body : title + "\n" + body
    }

    /// A file name for the note's Markdown file: the title with characters that are not allowed or that
    /// separate paths replaced by `-`, at most 80 characters, "Note" when nothing is left.
    public var markdownFileName: String {
        let unsafe = CharacterSet(charactersIn: "/:\\").union(.newlines).union(.controlCharacters)
        let cleaned = String(String.UnicodeScalarView(title.unicodeScalars.map { unsafe.contains($0) ? "-" : $0 }))
            .trimmingCharacters(in: .whitespaces.union(CharacterSet(charactersIn: ".")))
        return (cleaned.isEmpty ? "Note" : String(cleaned.prefix(80))) + ".md"
    }

    /// A folder name unique to this note: its ID with everything but letters and digits replaced by `-`.
    /// Keeping each note's Markdown file in its own folder stops notes with the same title sharing a file.
    public var markdownFolderName: String {
        String(String.UnicodeScalarView(id.unicodeScalars.map {
            CharacterSet.alphanumerics.contains($0) && $0.isASCII ? $0 : "-"
        }))
    }

    /// The body after the title line, for a card's preview.
    public var bodyPreview: String {
        let rest = body.hasPrefix(title) ? String(body.dropFirst(title.count)) : body
        return rest.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// `text` without the empty lines Notes keeps before the first line of text, which is the title.
    private var body: String {
        String(text.drop(while: \.isWhitespace))
    }

    public var json: [String: Any] {
        [
            "id": id,
            "title": title,
            "modified_at": ISO8601DateFormatter().string(from: modified),
            "text": text,
        ]
    }
}

private extension NSAppleEventDescriptor {
    var items: [NSAppleEventDescriptor] {
        guard numberOfItems > 0 else { return [] }
        return (1...numberOfItems).compactMap { atIndex($0) }
    }

    /// Nil unless every item is text.
    var strings: [String]? {
        let values = items.compactMap(\.stringValue)
        return values.count == numberOfItems ? values : nil
    }

    /// Nil unless every item is a date.
    var dates: [Date]? {
        let values = items.compactMap(\.dateValue)
        return values.count == numberOfItems ? values : nil
    }
}
