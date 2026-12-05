import Darwin
import Foundation
import MacflowCore

enum RuntimeFiles {
    static let directory = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Macflow", isDirectory: true)
    static let token = directory.appendingPathComponent("api-token")
    static let port = directory.appendingPathComponent("port")
    static let permissionStatus = directory.appendingPathComponent("permission-status")
    static let draggedNotes = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Caches/Macflow/notes", isDirectory: true)

    /// Writes `note.dragText` to the note's own Markdown file for a drag, replacing the file from an earlier
    /// drag of the same note. Macflow never deletes these files.
    static func writeDraggedNote(_ note: Note) throws -> URL {
        let directory = draggedNotes.appendingPathComponent(note.markdownFolderName, isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let file = directory.appendingPathComponent(note.markdownFileName)
        try note.dragText.write(to: file, atomically: true, encoding: .utf8)
        return file
    }

    static func prepare(port: UInt16) throws -> String {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let tokenValue: String
        if let existing = try? String(contentsOf: token, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines),
           !existing.isEmpty {
            tokenValue = existing
        } else {
            tokenValue = UUID().uuidString + UUID().uuidString
            try tokenValue.write(to: token, atomically: true, encoding: .utf8)
        }
        try SecureFilePermissions.ensureOwnerReadWrite(token)
        try String(port).write(to: self.port, atomically: true, encoding: .utf8)
        try writePermissions()
        return tokenValue
    }

    static func writePermissions() throws {
        let status = PermissionService.status
        let text = [
            "accessibility=\(status.accessibility ? "granted" : "not granted")",
            "screen_recording=\(status.screenRecording ? "granted" : "not granted")",
            "notes_automation=\(status.notesAutomation.rawValue)",
        ].joined(separator: "\n") + "\n"
        try text.write(to: permissionStatus, atomically: true, encoding: .utf8)
    }
}
