import Foundation
import MacflowCore

/// Owns the rule that only one shelf is open at a time: showing one kind hides the other first.
final class ShelfPresenter {
    private let files: FileShelfController
    private let notes: NotesShelfController

    init(files: FileShelfController, notes: NotesShelfController) {
        self.files = files
        self.notes = notes
    }

    /// The shown file shelf's state, or nil when it could not be shown.
    func showFiles(configuration: WorkflowConfiguration.Shelf, allowsEmpty: Bool = true) -> [String: Any]? {
        notes.hide()
        return files.show(configuration: configuration, allowsEmpty: allowsEmpty) ? files.json : nil
    }

    /// The shown notes shelf's state, or nil when it could not be shown.
    func showNotes(configuration: WorkflowConfiguration.NotesShelf) -> [String: Any]? {
        files.hide()
        return notes.show(configuration: configuration) ? notes.json : nil
    }

    var json: [[String: Any]] { [files.json, notes.json] }

    /// Closes the shelf showing under `identifier`; false when no open shelf has it.
    func close(identifier: String) -> Bool {
        if files.identifier == identifier {
            files.hide()
        } else if notes.identifier == identifier {
            notes.hide()
        } else {
            return false
        }
        return true
    }
}
