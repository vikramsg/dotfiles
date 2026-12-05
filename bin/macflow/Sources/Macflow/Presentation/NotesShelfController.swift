import AppKit
import MacflowCore
import MacflowUI

final class NotesShelfController {
    /// The open shelf; its notes are empty until the list arrives.
    private struct ActiveShelf {
        let panel: NotesShelfPanel
        let identifier: String
        var noteIDs: [String] = []
    }

    private let theme: MacflowTheme
    private let notes: NotesService
    private let session: SurfaceSession
    private var active: ActiveShelf?

    var identifier: String? { active?.identifier }

    init(notes: NotesService, windows: WindowService, screens: ScreenService, hotKeys: HotKeyService, theme: MacflowTheme) {
        session = SurfaceSession(windows: windows, screens: screens, hotKeys: hotKeys)
        self.notes = notes
        self.theme = theme
    }

    /// Shows the shelf at once with a loading message, then fills it with the newest notes.
    @discardableResult
    func show(configuration: WorkflowConfiguration.NotesShelf) -> Bool {
        hide(restoreFocus: false, preserveFocus: true)
        let shown: NSPanel?
        do {
            shown = try session.show(
                width: ShelfStrip(notesShelf: configuration).panelWidth,
                height: configuration.height,
                margin: configuration.margin,
                onEscape: { [weak self] in self?.hide(restoreFocus: configuration.restoreFocus) }
            ) { [weak self] panelFrame in
                NotesShelfPanel(
                    contentRect: panelFrame,
                    configuration: configuration,
                    theme: self?.theme ?? BuiltInThemeCatalog.system,
                    onCreate: { [weak self] in self?.create() },
                    onOpen: { [weak self] note in self?.open(note) },
                    onCopy: { [weak self] note in self?.copy(note, restoreFocus: configuration.restoreFocus) },
                    dragFile: RuntimeFiles.writeDraggedNote,
                    onCompletedDrag: { [weak self] in
                        guard configuration.closeAfterDrag else { return }
                        self?.session.scheduleClose(after: configuration.closeDelay) { [weak self] in
                            self?.hide(restoreFocus: configuration.restoreFocus)
                        }
                    }
                )
            }
        } catch {
            NSLog("Could not show notes shelf: \(error.localizedDescription)")
            session.hide(restoreFocus: true)
            return false
        }
        guard let panel = shown as? NotesShelfPanel else {
            session.hide(restoreFocus: true)
            return false
        }
        let identifier = UUID().uuidString
        active = ActiveShelf(panel: panel, identifier: identifier)
        panel.display(message: "Loading notes…")
        notes.list(limit: configuration.maxItems) { [weak self] result in
            // A list that arrives after this shelf closed or was replaced belongs to no visible shelf.
            guard let self, self.active?.identifier == identifier else { return }
            switch result {
            case let .success(notes):
                self.active?.noteIDs = notes.map(\.id)
                panel.display(notes: notes)
            case let .failure(error):
                panel.display(message: error.localizedDescription)
            }
        }
        return true
    }

    func hide(restoreFocus: Bool = true, preserveFocus: Bool = false) {
        active = nil
        session.hide(restoreFocus: restoreFocus, preserveFocus: preserveFocus)
    }

    var json: [String: Any] {
        [
            "id": active?.identifier ?? NSNull(),
            "kind": "notes",
            "visible": session.isVisible,
            "note_ids": active?.noteIDs ?? [],
            "frame": session.frame.map { ["x": $0.minX, "y": $0.minY, "width": $0.width, "height": $0.height] } ?? NSNull(),
        ]
    }

    /// Copies the note and closes the shelf; with `restoreFocus` the previous app comes back to take the paste.
    private func copy(_ note: Note, restoreFocus: Bool) {
        notes.copy(note)
        hide(restoreFocus: restoreFocus)
    }

    // Opening and creating hand focus to Notes, so the shelf closes without restoring the previous app.

    private func open(_ note: Note) {
        hide(restoreFocus: false)
        notes.open(id: note.id) { result in
            if case let .failure(error) = result { Self.report("Could not open note: \(error.localizedDescription)") }
        }
    }

    private func create() {
        hide(restoreFocus: false)
        notes.create { result in
            if case let .failure(error) = result { Self.report("Could not create note: \(error.localizedDescription)") }
        }
    }

    private static func report(_ message: String) {
        NSLog("Macflow: \(message)")
        NSSound.beep()
    }
}
